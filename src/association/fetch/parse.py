"""Parse raw ESPN JSON payloads into flat row dicts, one function per source shape.

Stat keys/names from ESPN follow a "madeThing-attemptedThing" convention for
compound stats (e.g. "fieldGoalsMade-fieldGoalsAttempted" / "44-88"). We split
those generically by splitting both the key and the value on "-", rather than
hardcoding a stat list, so the parser tracks whatever ESPN exposes.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Iterable
from datetime import date as _date
from datetime import datetime as _datetime
from datetime import timedelta as _timedelta
from typing import Any

from association.nba.netpoints import FINGERPRINT_CATEGORIES
from association.nba.season import eastern_date

TEAM_REF_RE = re.compile(r"/teams/(\d+)")

# Raw ESPN response payload (or a nested dict within one) - a plain Row, since
# these are decoded straight from JSON and we index into them dynamically.
JSON = dict[str, Any]

# One flattened output row, ready for Parquet. Distinct from JSON above, which
# is what ESPN sent us; this is what we write.
Row = dict[str, Any]


def _num(value: Any) -> int | float | str | None:
    if value is None:
        return None
    s = str(value).strip()
    if s in ("", "--", "-", "N/A"):
        return None
    try:
        if "." in s:
            return float(s)
        return int(s)
    except ValueError:
        try:
            return float(s)
        except ValueError:
            return s


def _assign_stat(row: dict[str, Any], name: str | None, value: Any) -> None:
    if not name:
        return
    if "-" in name:
        n1, _, n2 = name.partition("-")
        v1, _, v2 = str(value).partition("-") if value is not None else ("", "", "")
        row[n1] = _num(v1)
        row[n2] = _num(v2)
    else:
        row[name] = _num(value)


def _glossary_rows(
    names: Iterable[str] | None,
    labels: Iterable[str | None] | None,
    descriptions: Iterable[str | None] | None,
    source: str,
) -> list[Row]:
    labels = list(labels or [])
    descriptions = list(descriptions or [])
    rows = []
    for i, name in enumerate(names or []):
        rows.append(
            {
                "stat_key": name,
                "label": labels[i] if i < len(labels) else None,
                "description": descriptions[i] if i < len(descriptions) else None,
                "source": source,
            }
        )
    return rows


def parse_teams(data: JSON | None) -> list[Row]:
    """Flatten the teams response into one row per team."""
    rows: list[Row] = []
    if not data:
        return rows
    for sport in data.get("sports") or []:
        for league in sport.get("leagues") or []:
            for t in league.get("teams") or []:
                team = t.get("team") or {}
                logos = team.get("logos") or []
                rows.append(
                    {
                        "team_id": team.get("id"),
                        "uid": team.get("uid"),
                        "abbreviation": team.get("abbreviation"),
                        "location": team.get("location"),
                        "name": team.get("name"),
                        "nickname": team.get("nickname"),
                        "display_name": team.get("displayName"),
                        "short_display_name": team.get("shortDisplayName"),
                        "slug": team.get("slug"),
                        "color": team.get("color"),
                        "alternate_color": team.get("alternateColor"),
                        "logo_url": logos[0].get("href") if logos else None,
                        "is_active": team.get("isActive"),
                        "is_all_star": team.get("isAllStar"),
                    }
                )
    return rows


def parse_schedule_event_ids(data: JSON | None) -> list[str]:
    """Game ids from a team schedule, filtered to one season and season type."""
    if not data:
        return []
    return [e.get("id") for e in data.get("events") or [] if e.get("id")]


def parse_schedule_tips(data: JSON | None) -> dict[str, str]:
    """Each scheduled game's tip time as ESPN states it (a UTC stamp, ``2027-01-16T17:30Z``), by game id.

    A game with no stamp is left out, so a caller that skips games not yet
    tipped still asks for it.

    .. versionadded:: 7.0.0
    """
    if not data:
        return {}
    return {e["id"]: e["date"] for e in data.get("events") or [] if e.get("id") and e.get("date")}


def parse_scoreboard_events(data: JSON | None) -> list[tuple[str, int, int]]:
    """``(event_id, season, season_type)`` for every game on one scoreboard date.

    The season and season type come from **each event's own** ``season`` block,
    never from the response's ``leagues[].season``. That distinction is not
    cosmetic: probed live, 2000-06-07 - Game 1 of the LAL-IND Final - returns a
    league block reading ``type: 2`` beside an event block reading ``type: 3``,
    so reading the league's would file six Finals games as regular-season ones.

    An event missing an id, a year or a type is skipped rather than guessed at:
    this feeds :meth:`association.fetch.pipeline.Pipeline.fetch_game`, which
    writes the season it is handed into every row of every table the game
    yields.

    .. versionadded:: 2.2.0
    """
    if not data:
        return []
    events: list[tuple[str, int, int]] = []
    for event in data.get("events") or []:
        season = event.get("season") or {}
        event_id, year, season_type = event.get("id"), season.get("year"), season.get("type")
        if event_id and isinstance(year, int) and isinstance(season_type, int):
            events.append((str(event_id), year, season_type))
    return events


def _parse_game_summary_linescore(c: dict[str, Any]) -> str:
    """Period-by-period scores as a compact string, since the row is otherwise
    one column per period of a variable-length game."""
    return ",".join(str(x.get("displayValue", "")) for x in (c.get("linescores") or []))


def _parse_game_summary_competitor(competitors: list[dict[str, Any]], home_away: str) -> dict[str, Any]:
    """The home or away half of a competition's ``competitors`` list."""
    return next((c for c in competitors if c.get("homeAway") == home_away), {})


def _parse_game_summary_winner_team_id(home: dict[str, Any], away: dict[str, Any], home_team_id: Any, away_team_id: Any) -> Any:
    """Which team's ``winner`` flag is set, home checked first - matches the
    original if/elif priority exactly (both set is not a real ESPN shape)."""
    if home.get("winner"):
        return home_team_id
    if away.get("winner"):
        return away_team_id
    return None


def _parse_game_summary_series_game(comp: dict[str, Any]) -> int | None:
    """Which game of its playoff series this is, by ESPN's own count: the
    ``playoff`` series object's competitors' wins, summed - each summary's
    series is as of that game ("NY leads series 3-2" on the night of Game
    5), so the wins it reports are the games played so far, this one
    included. ESPN serves the object on every postseason summary from the
    1989 playoffs on and none on a regular-season one (``DATA.md``, "The
    playoff round and the series' game number"), so this is None off the
    postseason and wherever a count is missing.

    .. versionadded:: 7.0.0
    """
    for series in comp.get("series") or []:
        if not isinstance(series, dict) or series.get("type") != "playoff":
            continue
        wins = [competitor.get("wins") for competitor in series.get("competitors") or []]
        if len(wins) == 2 and all(isinstance(w, int) for w in wins):
            return sum(wins) or None
    return None


def _parse_game_summary_game_row(
    event_id: Any,
    season: int,
    season_type: int,
    comp: dict[str, Any],
    home: dict[str, Any],
    away: dict[str, Any],
    home_team_id: Any,
    away_team_id: Any,
    winner_team_id: Any,
    venue: dict[str, Any],
    game_info: dict[str, Any],
    status: dict[str, Any],
    note: Any = None,
) -> Row:
    """The single ``games`` row: header, competitor, venue and status fields
    flattened together, and a playoff game's place in its series - ESPN's
    count of it (``series_game``) and the header's note naming the round
    ("West 1st Round - Game 1", from the 2009 playoffs on; 2004-2008 say
    only "PLAYOFFS" or "FINALS"), kept as served."""
    return {
        "event_id": event_id,
        "season": season,
        "season_type": season_type,
        "date": comp.get("date"),
        "home_team_id": home_team_id,
        "away_team_id": away_team_id,
        "home_score": _num(home.get("score")),
        "away_score": _num(away.get("score")),
        "winner_team_id": winner_team_id,
        "home_linescores": _parse_game_summary_linescore(home),
        "away_linescores": _parse_game_summary_linescore(away),
        "neutral_site": comp.get("neutralSite"),
        "conference_game": comp.get("conferenceCompetition"),
        "venue_id": venue.get("id"),
        "venue_name": venue.get("fullName"),
        "venue_city": (venue.get("address") or {}).get("city"),
        "venue_state": (venue.get("address") or {}).get("state"),
        "attendance": _num(game_info.get("attendance")),
        "status": status.get("name"),
        "status_completed": bool(status.get("completed")),
        "status_state": status.get("state"),  # 'pre' | 'in' | 'post' - 'post' + not completed = postponed/canceled, not pending
        "series_game": _parse_game_summary_series_game(comp),
        "series_note": note if isinstance(note, str) and note.strip() else None,
    }


def _parse_game_summary_team_box(boxscore: JSON, event_id: Any, season: int, season_type: int, opponent_of: dict[Any, Any]) -> list[Row]:
    """One row per team from ``boxscore['teams']``."""
    rows: list[Row] = []
    for t in boxscore.get("teams") or []:
        team_id = (t.get("team") or {}).get("id")
        row = {
            "event_id": event_id,
            "season": season,
            "season_type": season_type,
            "team_id": team_id,
            "opponent_team_id": opponent_of.get(team_id),
            "home_away": t.get("homeAway"),
        }
        for stat in t.get("statistics") or []:
            _assign_stat(row, stat.get("name"), stat.get("displayValue"))
        rows.append(row)
    return rows


def _parse_game_summary_player_box(boxscore: JSON, event_id: Any, season: int, season_type: int, opponent_of: dict[Any, Any]) -> tuple[list[Row], dict[Any, Row], list[Row]]:
    """Player box rows, ``players_seen`` bios and glossary rows - built together
    since they share one pass over ``boxscore['players']``."""
    player_box: list[Row] = []
    players_seen: dict[Any, Row] = {}
    glossary: list[Row] = []
    for team_block in boxscore.get("players") or []:
        team_id = (team_block.get("team") or {}).get("id")
        stat_groups = team_block.get("statistics") or []
        if not stat_groups:
            continue
        sg = stat_groups[0]
        keys = sg.get("keys") or sg.get("names") or []
        glossary.extend(_glossary_rows(keys, sg.get("labels"), sg.get("descriptions"), "player_box_stats"))
        for ath in sg.get("athletes") or []:
            athlete = ath.get("athlete") or {}
            athlete_id = athlete.get("id")
            if athlete_id is None:
                continue
            row = {
                "event_id": event_id,
                "season": season,
                "season_type": season_type,
                "team_id": team_id,
                "opponent_team_id": opponent_of.get(team_id),
                "athlete_id": athlete_id,
                "starter": ath.get("starter", False),
                "did_not_play": ath.get("didNotPlay", False),
                "dnp_reason": ath.get("reason"),
                "ejected": ath.get("ejected", False),
            }
            # stats can be shorter than keys (e.g. empty for a DNP player) - truncate, don't error
            for k, v in zip(keys, ath.get("stats") or [], strict=False):
                _assign_stat(row, k, v)
            player_box.append(row)

            pos = athlete.get("position") or {}
            players_seen[athlete_id] = {
                "athlete_id": athlete_id,
                "display_name": athlete.get("displayName"),
                "short_name": athlete.get("shortName"),
                "jersey": athlete.get("jersey"),
                "position_abbr": pos.get("abbreviation"),
                "position_name": pos.get("name"),
                "headshot_url": (athlete.get("headshot") or {}).get("href"),
            }
    return player_box, players_seen, glossary


def _parse_game_summary_shot_coordinate(play: JSON) -> tuple[Any, Any]:
    """A shooting play's court position, or ``(None, None)``.

    Free throws (and occasionally other plays) carry an ESPN sentinel "no real
    coordinate" value instead of a court position; null it out rather than
    passing along garbage magnitudes.
    """
    coord = play.get("coordinate") or {}
    cx, cy = coord.get("x"), coord.get("y")
    if cx is None or cy is None or abs(cx) > 500 or abs(cy) > 500:
        return None, None
    return cx, cy


def _parse_game_summary_plays_and_shots(data: JSON, event_id: Any, season: int, season_type: int) -> tuple[list[Row], list[Row]]:
    """Play-by-play rows, plus the shot-chart subset of them (shooting plays
    only, with a sentinel-free coordinate)."""
    plays: list[Row] = []
    shot_chart: list[Row] = []
    for p in data.get("plays") or []:
        play_id = p.get("id")
        period = (p.get("period") or {}).get("number")
        clock = (p.get("clock") or {}).get("displayValue")
        team_id = (p.get("team") or {}).get("id")
        participants = p.get("participants") or []
        athlete_ids = [str(pp["athlete"]["id"]) for pp in participants if pp.get("athlete", {}).get("id")]
        primary_athlete_id = athlete_ids[0] if athlete_ids else None

        plays.append(
            {
                "event_id": event_id,
                "play_id": play_id,
                "season": season,
                "season_type": season_type,
                "period": period,
                "clock": clock,
                "team_id": team_id,
                "athlete_id": primary_athlete_id,
                "participant_athlete_ids": ",".join(athlete_ids) or None,
                "type": (p.get("type") or {}).get("text"),
                "text": p.get("text"),
                "home_score": p.get("homeScore"),
                "away_score": p.get("awayScore"),
                "scoring_play": p.get("scoringPlay"),
            }
        )

        if p.get("shootingPlay"):
            cx, cy = _parse_game_summary_shot_coordinate(p)
            shot_chart.append(
                {
                    "event_id": event_id,
                    "play_id": play_id,
                    "season": season,
                    "season_type": season_type,
                    "athlete_id": primary_athlete_id,
                    "participant_athlete_ids": ",".join(athlete_ids) or None,
                    "team_id": team_id,
                    "period": period,
                    "clock": clock,
                    "made": bool(p.get("scoringPlay")),
                    "shot_type": (p.get("type") or {}).get("text"),
                    "points_attempted": p.get("pointsAttempted"),
                    "coordinate_x": cx,
                    "coordinate_y": cy,
                    "description": p.get("text"),
                }
            )
    return plays, shot_chart


def _parse_game_summary_win_probability(data: JSON, event_id: Any, season: int, season_type: int) -> list[Row]:
    """One row per recorded win-probability sample."""
    return [
        {
            "event_id": event_id,
            "play_id": wp.get("playId"),
            "season": season,
            "season_type": season_type,
            "home_win_pct": wp.get("homeWinPercentage"),
            "tie_pct": wp.get("tiePercentage"),
        }
        for wp in data.get("winprobability") or []
    ]


def parse_game_summary(data: JSON | None, season: int, season_type: int) -> dict[str, Any]:
    """Returns dict with: game (dict|None), player_box, team_box, plays,
    shot_chart, win_probability (lists of Row), players_seen (athlete_id -> bio Row),
    glossary (list of Row)."""
    result: dict[str, Any] = {
        "game": None,
        "player_box": [],
        "team_box": [],
        "plays": [],
        "shot_chart": [],
        "win_probability": [],
        "players_seen": {},
        "glossary": [],
    }
    if not data:
        return result

    header = data.get("header") or {}
    event_id = header.get("id")
    comp = (header.get("competitions") or [{}])[0]
    competitors = comp.get("competitors") or []
    game_info = data.get("gameInfo") or {}
    venue = game_info.get("venue") or {}
    status = (comp.get("status") or {}).get("type") or {}

    home = _parse_game_summary_competitor(competitors, "home")
    away = _parse_game_summary_competitor(competitors, "away")
    home_team_id = (home.get("team") or {}).get("id")
    away_team_id = (away.get("team") or {}).get("id")
    opponent_of = {home_team_id: away_team_id, away_team_id: home_team_id}
    winner_team_id = _parse_game_summary_winner_team_id(home, away, home_team_id, away_team_id)

    result["game"] = _parse_game_summary_game_row(event_id, season, season_type, comp, home, away, home_team_id, away_team_id, winner_team_id, venue, game_info, status, header.get("gameNote"))

    boxscore = data.get("boxscore") or {}
    result["team_box"] = _parse_game_summary_team_box(boxscore, event_id, season, season_type, opponent_of)
    result["player_box"], result["players_seen"], result["glossary"] = _parse_game_summary_player_box(boxscore, event_id, season, season_type, opponent_of)
    result["plays"], result["shot_chart"] = _parse_game_summary_plays_and_shots(data, event_id, season, season_type)
    result["win_probability"] = _parse_game_summary_win_probability(data, event_id, season, season_type)

    return result


def parse_standings(data: JSON | None, season: int) -> tuple[list[Row], list[Row]]:
    """One row per team: wins, losses, streak, seed and the rest of the standings."""
    seen: dict[str, Row] = {}
    glossary: list[Row] = []

    def walk(node: JSON | None) -> None:
        """Recurse ESPN's nested stat groups, flattening leaves into ``out``."""
        standings = (node or {}).get("standings") or {}
        for entry in standings.get("entries") or []:
            team = entry.get("team") or {}
            team_id = team.get("id")
            if team_id is None or team_id in seen:
                continue
            row = {"season": season, "team_id": team_id}
            names, labels, descs = [], [], []
            for stat in entry.get("stats") or []:
                name = stat.get("name")
                if not name:
                    continue
                row[name] = _num(stat.get("value", stat.get("displayValue")))
                names.append(name)
                labels.append(stat.get("displayName"))
                descs.append(stat.get("description"))
            if names:
                glossary.extend(_glossary_rows(names, labels, descs, "standings"))
            seen[team_id] = row
        for child in (node or {}).get("children") or []:
            walk(child)

    if data:
        walk(data)
    return list(seen.values()), glossary


def parse_team_alignment(data: JSON | None, season: int) -> list[Row]:
    """One row per team: the conference and division ESPN's standings grouped
    it under for ``season``.

    A second, separate read of the standings response - :func:`parse_standings`
    above walks the same ``children`` tree purely to reach the entries and
    throws the group name away (its own test says so). This one keeps it, but
    over a request at ``&level=3`` rather than the default one
    ``fetch_standings`` makes: probed live across the table's floor (1988,
    1990, 1994, 2000, 2003, 2004, 2005, 2015, 2026), the default request's
    ``children`` are the two conferences THEMSELVES holding every team's entry
    directly - no division level at all - while ``&level=3`` nests a division
    level beneath each conference, with the entries there instead. Reusing
    ``fetch_standings``'s own request would cost the division; a second
    request costs one more call a season, which stays cheap the same way the
    first already is.

    That second request is not read for anything else on purpose. Probed
    against the same team, same season, the two requests' ``stats`` lists
    differ in exactly one field, otherwise identical: the level-3 response's
    ``gamesBehind`` is the team's games behind its DIVISION leader where the
    default response's is behind its CONFERENCE leader, and the field ESPN
    names the aggregate "record" stat changes from ``overall`` to ``Division
    Standings``. A team's record already reads ``gamesBehind`` off the default
    request as "games back" in a conference sense
    (``query/standings.py``), so folding the two reads into one would
    silently change what an existing answer's "games back" means. Kept apart,
    ``standings`` and its callers see nothing new at all.

    The tree has three shapes across this table's floor, walked the same way
    regardless: two conferences, each with divisions beneath it (four before
    the 2004-05 realignment - Atlantic, Central, Midwest, Pacific; six from
    2004-05 on - Atlantic, Central, Southeast, Northwest, Pacific, Southwest).
    A transitional season (``season=2004``, the last old-alignment year) can
    carry an extra, empty division shell in the tree (an empty "Southeast"
    beside the four real ones) - it contributes no rows, since nothing is
    entered under it, so it needs no special case.

    Every conference node ESPN returns sets ``isConference: true``; every
    division node (and the root) sets it false. That flag, not depth, is what
    tells a conference from a division while walking, since a division's own
    children (there are none) would otherwise be indistinguishable from a
    conference's in a deeper level not requested here.

    .. versionadded:: 4.4.0
    """
    seen: dict[str, Row] = {}

    def walk(node: JSON | None, conference: str | None, division: str | None) -> None:
        """Recurse the standings tree, carrying the conference/division name
        resolved so far down to the leaves that hold entries."""
        standings = (node or {}).get("standings") or {}
        for entry in standings.get("entries") or []:
            team = entry.get("team") or {}
            team_id = team.get("id")
            if team_id is None or team_id in seen:
                continue
            seen[team_id] = {"season": season, "team_id": team_id, "conference": conference, "division": division}
        for child in (node or {}).get("children") or []:
            if child.get("isConference"):
                walk(child, child.get("name"), None)
            else:
                walk(child, conference, child.get("name"))

    if data:
        walk(data, None, None)
    return list(seen.values())


def parse_player_career_stats(data: JSON | None, athlete_id: str, season_type: int) -> tuple[list[Row], list[Row]]:
    """A player's season-by-season totals and averages, one row per season and
    season type."""
    rows: dict[tuple, Row] = {}
    glossary: list[Row] = []
    if not data:
        return [], []
    for cat in data.get("categories") or []:
        names = cat.get("names") or []
        glossary.extend(_glossary_rows(names, cat.get("displayNames"), cat.get("descriptions"), "player_season_stats"))
        for entry in cat.get("statistics") or []:
            season_year = (entry.get("season") or {}).get("year")
            team_id = entry.get("teamId")
            key = (season_year, team_id)
            row = rows.setdefault(
                key,
                {
                    "athlete_id": athlete_id,
                    "season": season_year,
                    "season_type": season_type,
                    "team_id": team_id,
                    "position": entry.get("position"),
                },
            )
            for name, val in zip(names, entry.get("stats") or [], strict=False):
                _assign_stat(row, name, val)
    return list(rows.values()), glossary


SEASON_TOTAL_STAT_NAMES: frozenset[str] = frozenset(
    {
        "fieldGoalsMade",
        "fieldGoalsAttempted",
        "fieldGoalPct",
        "threePointFieldGoalsMade",
        "threePointFieldGoalsAttempted",
        "threePointFieldGoalPct",
        "freeThrowsMade",
        "freeThrowsAttempted",
        "freeThrowPct",
        "offensiveRebounds",
        "defensiveRebounds",
        "totalRebounds",
        "assists",
        "blocks",
        "steals",
        "fouls",
        "turnovers",
        "points",
        "doubleDouble",
        "tripleDouble",
        "disqualifications",
        "ejections",
        "technicalFouls",
        "flagrantFouls",
        "assistTurnoverRatio",
        "stealTurnoverRatio",
        "scoringEfficiency",
        "shootingEfficiency",
    }
)
"""Every column a season line gets from the career endpoint's ``totals`` and
``miscellaneous`` categories, after the compound names are split.

Written out rather than derived from a payload because it is the list of
columns a repair is allowed to touch: the ``averages`` half of a line is
per-stint and must never be overwritten with a season-combined figure.

.. versionadded:: 2.2.0
"""


def parse_player_season_totals(data: JSON | None) -> tuple[Row, list[Row]]:
    """One player-season's totals, from the core per-season statistics endpoint.

    Flattens every category into one row, keeping the counting totals in
    :data:`SEASON_TOTAL_STAT_NAMES` plus ``gamesPlayed``, which is what a caller
    matches on before trusting any of it. The endpoint also publishes PER, RPM,
    VORP, WARP and a whole per-48-minute family - 112 stat names against the 51
    columns stored here - and those are deliberately dropped rather than
    silently widening the table.

    Reads ``displayValue`` in preference to ``value``, which is the opposite of
    every other parser here and is load-bearing: ``value`` is a float for every
    stat (``942.0``), and writing that into a ``points`` column the career
    endpoint fills with ints would leave one Parquet file disagreeing with
    every other about the column's type. ``displayValue`` is the same string
    shape the career endpoint serves (``"942"``, ``"1.9"``), so ``_num`` types
    it identically. Confirmed live: no ``displayValue`` here carries a thousands
    separator, which is the one thing that would make it unparsable.

    Returns:
        The flattened row (empty when ESPN has no such season), and glossary
        rows for the names kept.

    .. versionadded:: 2.2.0
    """
    row: Row = {}
    glossary: list[Row] = []
    if not data:
        return row, glossary
    wanted = SEASON_TOTAL_STAT_NAMES | {"gamesPlayed"}
    names, labels, descs = [], [], []
    for cat in ((data.get("splits") or {}).get("categories")) or []:
        for stat in cat.get("stats") or []:
            name = stat.get("name")
            if not name or name not in wanted:
                continue
            row[name] = _num(stat.get("displayValue", stat.get("value")))
            names.append(name)
            labels.append(stat.get("displayName"))
            descs.append(stat.get("description"))
    if names:
        glossary.extend(_glossary_rows(names, labels, descs, "player_season_stats"))
    return row, glossary


def seasons_missing_totals(rows: list[Row]) -> list[int]:
    """Which seasons in a parsed career need their totals fetched separately.

    ``points`` is the sentinel for the whole totals half of a line: ESPN's
    career endpoint either carries a season in its ``totals`` category or it
    does not, so one NULL counting stat means all of them are.

    A line with no games played is skipped, not because it is complete but
    because nothing can repair it: it cannot be matched on games, and the core
    endpoint answers 404 for every one of them (measured - the six all-NULL
    combined rows from 1977-1983).

    .. versionadded:: 2.2.0
    """
    seasons = set()
    for row in rows:
        season, games = row.get("season"), row.get("gamesPlayed")
        if row.get("points") is None and isinstance(season, int) and isinstance(games, (int, float)) and games > 0:
            seasons.add(season)
    return sorted(seasons)


def fill_missing_season_totals(rows: list[Row], season: int, totals: Row) -> int:
    """Fill one season's missing totals from a core-endpoint row, or refuse.

    The core endpoint has no team dimension, so ``totals`` is the player's
    COMBINED season however many teams he played for. Exactly one row of that
    season may take it, and only when its ``gamesPlayed`` equals the endpoint's:
    that is what separates a whole-season line from one stint of it. David
    Wood's 1995-96 comes back as 62 games and 208 points, which fills his
    combined row and leaves his 21-, 4- and 37-game stints alone.

    Two rows matching is a refusal rather than a choice, for the same reason a
    date holding two of one team's games resolves to neither: a season cannot
    have two whole-season lines, so a tie means the games counts are not
    identifying what they are assumed to identify.

    Only the columns in :data:`SEASON_TOTAL_STAT_NAMES` are written, and only
    over a NULL - a value ESPN already served is never replaced.

    Returns:
        How many rows were filled: 1, or 0 for a refusal or nothing to do.

    .. versionadded:: 2.2.0
    """
    games = totals.get("gamesPlayed")
    if games is None:
        return 0
    matches = [row for row in rows if row.get("season") == season and row.get("points") is None and row.get("gamesPlayed") == games]
    if len(matches) != 1:
        return 0
    row = matches[0]
    for name in SEASON_TOTAL_STAT_NAMES:
        if row.get(name) is None and totals.get(name) is not None:
            row[name] = totals[name]
    return 1


def parse_team_season_stats(data: JSON | None, season: int, season_type: int, team_id: str) -> tuple[dict[str, Any] | None, list[Row]]:
    """A team's season aggregate, flattened from ESPN's nested category/stat
    structure into a single wide row."""
    if not data:
        return None, []
    row: dict[str, Any] = {"season": season, "season_type": season_type, "team_id": team_id}
    glossary: list[Row] = []
    splits = data.get("splits") or {}
    for cat in splits.get("categories") or []:
        names, labels, descs = [], [], []
        for stat in cat.get("stats") or []:
            name = stat.get("name")
            if not name:
                continue
            row[name] = _num(stat.get("value", stat.get("displayValue")))
            names.append(name)
            labels.append(stat.get("displayName"))
            descs.append(stat.get("description"))
        if names:
            glossary.extend(_glossary_rows(names, labels, descs, "team_season_stats"))
    return row, glossary


def parse_power_index(data: JSON | list[Any] | None) -> tuple[list[Row], list[Row]]:
    """ESPN's Basketball Power Index for one season, one row per team+snapshot.

    Takes either the raw response or the item list
    :meth:`association.fetch.client.ESPNClient.get_collection` returns, because
    this endpoint is a paged collection and reading only the response's own
    ``items`` is what limited the table to ESPN's first 25 rows a season.

    .. versionchanged:: 2.2.0
       Accepts a list of items as well as a whole response.
    """
    rows: list[Row] = []
    glossary: list[Row] = []
    if not data:
        return rows, glossary
    items = data if isinstance(data, list) else (data.get("items") or [])
    for item in items:
        team_ref = (item.get("team") or {}).get("$ref", "")
        m = TEAM_REF_RE.search(team_ref)
        team_id = m.group(1) if m else None
        row = {
            "season": item.get("season"),
            "season_type": item.get("seasonType"),
            "team_id": team_id,
            "last_updated": item.get("lastUpdated"),
        }
        names, labels, descs = [], [], []
        for stat in item.get("stats") or []:
            name = stat.get("name")
            if not name:
                continue
            row[name] = _num(stat.get("value", stat.get("displayValue")))
            names.append(name)
            labels.append(stat.get("displayName"))
            descs.append(stat.get("description"))
        if names:
            glossary.extend(_glossary_rows(names, labels, descs, "team_power_index"))
        rows.append(row)
    return rows, glossary


# NetPoints (espnanalytics.com) uses its own short team codes that differ from
# ESPN's own api.espn.com abbreviations (confirmed live by cross-checking every
# team) - translate before resolving to team_id. The player file and the team
# file don't even agree with each other for San Antonio ("SAN" vs "SAS"), so
# this covers both variants seen across both files, not just one.
NET_POINTS_ABBREV_TO_ESPN = {
    "BRK": "BKN",
    "GSW": "GS",
    "NOR": "NO",
    "NYK": "NY",
    "PHO": "PHX",
    "SAN": "SA",
    "SAS": "SA",
    "UTA": "UTAH",
    "WAS": "WSH",
}


def _net_points_team_id(abbrev: str | None, team_abbr_to_id: dict[str, str]) -> str | None:
    if not abbrev:
        return None
    return team_abbr_to_id.get(NET_POINTS_ABBREV_TO_ESPN.get(abbrev, abbrev))


def parse_net_points_player(
    data: list[JSON] | None,
    team_abbr_to_id: dict[str, str],
    rate_data: list[JSON] | None = None,
) -> list[Row]:
    """NetPoints publishes one flat JSON array covering every season in one
    request - there is no per-season fetch, so this parses the whole thing every
    pull and the pipeline writes only the season+type files not already on disk.

    NetPoints labels a season by the year it STARTS (2025 = the 2025-26 season);
    every other table here uses ESPN's year-it-ENDS convention. So `season` is
    stored as netpoints_season + 1, to stay joinable with every other table's
    `season` column. Verified by games-played matching across the two.

    `rate_data` is a second, separate flat file (nba_net_pts100_data.json) on
    the same public bucket - ESPN Analytics' own site fetches it only when its
    "Net Points / 100 Poss" toggle is selected (confirmed live), rather than
    computing the rate client-side. It carries the same identity fields plus
    tNet100/oNet100/dNet100 (real per-100-possession values, not our own
    approximation) and totMin - joined in here by (dot_com_id, min_season,
    seasonType), confirmed live to be a unique key in both files. A handful of
    degenerate stints (e.g. a single scoreless playoff game) are dropped from
    this file but not the main one - left NULL here rather than guessed."""
    rate_by_key: dict[tuple[Any, Any, Any], JSON] = {}
    for item in rate_data or []:
        key = (item.get("dot_com_id"), item.get("min_season"), item.get("seasonType"))
        rate_by_key[key] = item

    rows: list[Row] = []
    for item in data or []:
        key = (item.get("dot_com_id"), item.get("min_season"), item.get("seasonType"))
        rate = rate_by_key.get(key)
        rows.append(
            {
                "athlete_id": item.get("dot_com_id"),
                "season": (item.get("min_season") or 0) + 1,
                "net_points_season_type": item.get("seasonType"),
                "team_id": _net_points_team_id(item.get("tm"), team_abbr_to_id),
                "position": item.get("position"),
                "draft_year": item.get("draftYear"),
                "games": item.get("net_pts_games"),
                "overall": item.get("overall"),
                "offense": item.get("offense"),
                "defense": item.get("defense"),
                "overall_per_100_poss": rate.get("tNet100") if rate else None,
                "offense_per_100_poss": rate.get("oNet100") if rate else None,
                "defense_per_100_poss": rate.get("dNet100") if rate else None,
                "total_minutes": rate.get("totMin") if rate else None,
            }
        )
    return rows


def _team_data_block(data: JSON | None, name: str) -> list[JSON]:
    """One block of ESPN Analytics' team data as rows.

    Each block is nested as a JSON string in pandas' orient="columns" shape
    ({"col": {"0": v, "1": v, ...}, ...}) rather than a plain list of row
    dicts - transposed here, in the block's own row order. A missing or empty
    block is no rows.
    """
    nested = (data or {}).get(name)
    if not nested:
        return []
    block = json.loads(nested) if isinstance(nested, str) else nested
    columns = list(block.keys())
    if not columns:
        return []
    return [{col: block[col].get(i) for col in columns} for i in sorted(block[columns[0]].keys(), key=int)]


def _team_data_number(value: Any) -> float | None:
    """A figure of ESPN Analytics' team data as a number.

    The effective field goal percentage and the free-throw rate arrive as
    numbers for a finished season and as STRINGS ("57.25191") for the one in
    progress; one column cannot hold both, so each is read as a float.
    """
    if value is None or value == "":
        return None
    return float(value)


def parse_net_points_team(data: JSON | None, team_abbr_to_id: dict[str, str]) -> list[Row]:
    """One season of ESPN Analytics' team data: its ``team4f`` block, a row
    per team per side (Offense, Defense, Total).

    The block is nested as a JSON string in pandas' orient="columns" shape
    ({"col": {"0": v, "1": v, ...}, ...}) rather than a plain list of row
    dicts - transposed here. A team is named by ESPN's own abbreviation where
    the row carries it (``ESPN_ABBREV``), else by NetPoints' (``teamId``).

    ``total`` is ESPN's own figure and is stored as served: it is NOT the sum
    of the seven components (measured over 2019-20 to 2025-26, a side's Total
    sits 0.5 to 1.0 from that sum on average, and nearer the scoring margin
    on the Total side), and it is null for a season in progress - the site
    shows the components' sum there, which no finished season's Total equals.

    .. versionchanged:: 7.0.0
       Reads the team by ``ESPN_ABBREV`` where present.
    """
    return [
        {
            "team_id": team_abbr_to_id.get(str(raw.get("ESPN_ABBREV"))) or _net_points_team_id(raw.get("teamId"), team_abbr_to_id),
            "season": int(raw["season"]) + 1 if raw.get("season") is not None else None,
            "side": raw.get("Side"),
            "avg_team_score": raw.get("team_score"),
            "fast_break": raw.get("FB"),
            "fg2": raw.get("FG2"),
            "fg3": raw.get("FG3"),
            "free_throw": raw.get("FT"),
            "putback": raw.get("Putback"),
            "rebound": raw.get("REB"),
            "turnover": raw.get("TOV"),
            "total": raw.get("Total"),
        }
        for raw in _team_data_block(data, "team4f")
    ]


# ESPN Analytics' team rates, by this project's column names. What each one
# divides by is the source's and unstated there: DATA.md ("Team season
# NetPoints") says which are checked against the box scores.
_TEAM_RATE_COLUMNS = {
    "AST": "assist_rate",
    "REB": "rebound_rate",
    "TOV": "turnover_rate",
    "FTR": "free_throw_rate",
    "EFG": "effective_fg_pct",
    "OFF_REB_RATE": "off_rebound_rate",
    "DEF_REB_RATE": "def_rebound_rate",
    "OPP_AST": "opp_assist_rate",
    "OPP_TOV": "opp_turnover_rate",
    "OPP_FTR": "opp_free_throw_rate",
    "OPP_EFG": "opp_effective_fg_pct",
}


def parse_net_points_team_rates(data: JSON | None, season: int, team_abbr_to_id: dict[str, str]) -> list[Row]:
    """One season of ESPN Analytics' team data: its ``team_stats`` block, a
    row per team of the rates its team page shows beside the NetPoints (the
    four factors for and against, and the assist rate).

    The block names no season, so ``season`` is the one the request asked
    for, in this project's year-it-ends convention.

    .. versionadded:: 7.0.0
    """
    rows: list[Row] = []
    for raw in _team_data_block(data, "team_stats"):
        row: Row = {
            "team_id": team_abbr_to_id.get(str(raw.get("ESPN_ABBREV"))) or _net_points_team_id(raw.get("tmName"), team_abbr_to_id),
            "season": season,
            "games": raw.get("GAMES_PLAYED"),
        }
        for theirs, ours in _TEAM_RATE_COLUMNS.items():
            row[ours] = _team_data_number(raw.get(theirs))
        rows.append(row)
    return rows


# A player's season components in ESPN Analytics' team data, by this
# project's column names - each NetPoints figure per GAME.
_PLAYER_COMPONENT_COLUMNS = {
    "AVG_POSITION": "average_position",
    "MIN_PLAYED": "minutes_per_game",
    "AST_40": "assists_per_40",
    "REB_40": "rebounds_per_40",
    "TOV%": "turnover_rate",
    "FTR": "free_throw_rate",
    "EFG": "effective_fg_pct",
    "TNETPTS": "total_net_pts",
    "ONETPTS": "offense_net_pts",
    "DNETPTS": "defense_net_pts",
    "3PT": "three_pt_net_pts",
    "2PT": "two_pt_net_pts",
    "FOUL": "foul_net_pts",
    "PASSING": "passing_net_pts",
    "TOV_COMMITTED": "turnover_committed_net_pts",
    "TOV_CREATED": "turnover_created_net_pts",
    "REBOUND": "rebound_net_pts",
    "FASTBREAK": "fast_break_net_pts",
    "PUTBACK": "putback_net_pts",
}


def parse_net_points_player_components(
    data: JSON | None,
    season: int,
    team_abbr_to_id: dict[str, str],
    name_to_athlete_id: dict[str, str],
) -> list[Row]:
    """One season of ESPN Analytics' team data: its ``plyr_stats`` block, a
    row per player of the season's NetPoints per game by component (shooting
    by shot value, fouls drawn, passing, turnovers committed and created,
    rebounding) as its team page lists a roster.

    The block names no season, so ``season`` is the one the request asked
    for. A player is keyed by NBA.com's id with no ESPN crosswalk, so the
    athlete id is resolved from the display name as the fingerprint's is
    (:func:`resolve_athlete_id`); a row nobody resolves is KEPT, its
    ``athlete_id`` null beside the source's own id and name, rather than
    dropped. Height and position, which ``players`` already holds from ESPN,
    are not kept.

    .. versionadded:: 7.0.0
    """
    rows: list[Row] = []
    for raw in _team_data_block(data, "plyr_stats"):
        row: Row = {
            "athlete_id": resolve_athlete_id(name_to_athlete_id, raw.get("DISPLAY_NAME")),
            "nba_com_id": raw.get("PLYR_ID"),
            "display_name": raw.get("DISPLAY_NAME"),
            "season": season,
            "team_id": team_abbr_to_id.get(str(raw.get("ESPN_ABBREV"))) or _net_points_team_id(raw.get("TEAM_NAME"), team_abbr_to_id),
            "games": raw.get("GAMES_PLAYED"),
        }
        for theirs, ours in _PLAYER_COMPONENT_COLUMNS.items():
            row[ours] = _team_data_number(raw.get(theirs))
        rows.append(row)
    return rows


# NetPoints names a daily file for the date the games were PLAYED on, which
# the NBA reckons in US Eastern time; ESPN stores a UTC timestamp, a day ahead
# for any tip after 7pm Eastern. season.eastern_date is the one rule for that
# date, daylight time included, and needs no tz database.
def _eastern_date(timestamp: str) -> str | None:
    """The US Eastern calendar date of an ESPN ``games.date``, or None if it is
    not the ``YYYY-MM-DDTHH:MMZ`` shape everything in that column has."""
    try:
        _datetime.strptime(timestamp, "%Y-%m-%dT%H:%MZ")  # noqa: DTZ007 - a shape check only; the value is discarded
    except ValueError:
        return None
    return eastern_date(timestamp)


class NetPointsGameIndex:
    """Which ESPN game a NetPoints per-date row is about.

    NetPoints publishes one file per date and puts no ESPN id anywhere in it,
    so the game has to be recovered from ``(team, date)`` against this
    project's own ``games`` table. The date is the whole difficulty: the file's
    label is the US Eastern date the games were played on, while ESPN stores
    the tip as UTC, which is the next day for any evening game.

    So the index is keyed on each game's own Eastern date, and one exact
    lookup answers it: a team plays at most one game per Eastern date, ever.
    What that replaced was a guess between two UTC candidates - ``date + 1``
    first, then ``date`` - which cannot tell apart the two ways a team's
    schedule lands on those keys. A team playing Eastern D at 7:30pm (UTC date
    D) and Eastern D+1 at 6pm (UTC date D+1) has BOTH those games in NetPoints
    date D's candidate list, and the ``date + 1`` half of the rule took the
    wrong one; NetPoints date D+1 then claimed it again through the other
    half. Two dates wrote one game, with different numbers, and no error.
    Measured over the warehouse: 505 doubly-claimed team-games since 2019, and
    611 disagreeing ``(event_id, athlete_id)`` pairs in season 2026's
    ``net_points_player_game`` alone. Reversing the order does not fix it - it
    only moves the collision onto the back-to-back nights that ordering exists
    for.

    Two smaller things of the same shape:

    - **A date holding two of a team's games resolves to neither.** One team
      cannot play twice in a day, so a duplicate key means ESPN's clock is
      wrong, not that there is a choice to make - and the map this replaced
      silently kept whichever game it read last. 126 ``(team, UTC date)`` keys
      in the NetPoints era were shadowed that way.
    - **The UTC window survives as a fallback**, tried in the old order, for
      the handful of games whose stored tip time is junk and whose Eastern
      date is therefore meaningless: four games in late February 2020 are
      recorded hours away from when they were played (a 6pm PT tip stored as
      12:00Z). Their NetPoints rows still resolve, and correctly, because the
      UTC *date* is right even where the time is not.

    .. versionadded:: 2.1.0
    """

    def __init__(self, games: Iterable[tuple[str, int, int, str | None, str | None, str | None]]) -> None:
        """Build from ``(event_id, season, season_type, date, home_team_id,
        away_team_id)`` rows - the ``games`` table's own columns."""
        self._by_eastern: dict[tuple[str, str], tuple[str, int, int] | None] = {}
        self._by_utc: dict[tuple[str, str], tuple[str, int, int] | None] = {}
        for event_id, season, season_type, date, home_team_id, away_team_id in games:
            if not date:
                continue
            game = (str(event_id), int(season), int(season_type))
            for index, day in ((self._by_eastern, _eastern_date(str(date))), (self._by_utc, str(date)[:10])):
                if day is None:
                    continue
                for team_id in (home_team_id, away_team_id):
                    if team_id is None:
                        continue
                    key = (str(team_id), day)
                    # A second, different game on one team's date is ESPN's
                    # clock being wrong. None marks the key unusable rather
                    # than letting the row read last win it.
                    index[key] = game if index.get(key, game) == game else None

    def resolve(self, team_id: str | None, date: str) -> tuple[str, int, int] | None:
        """The ``(event_id, season, season_type)`` of the game this team played
        on this NetPoints date, or None if there is no unambiguous one."""
        if team_id is None:
            return None
        game = self._by_eastern.get((team_id, date))
        if game is not None:
            return game
        next_day = (_date.fromisoformat(date) + _timedelta(days=1)).isoformat()
        return self._by_utc.get((team_id, next_day)) or self._by_utc.get((team_id, date))


def fold_name(name: str) -> str:
    """``name`` with its diacritics removed: ``"Nikola Jokić"`` -> ``"Nikola Jokic"``.

    NetPoints and ESPN disagree about how to spell the same player, and only
    in one direction: NetPoints' 2026 files accent names that ESPN's
    ``players`` table does not (``DATA.md``, "NetPoints spells 2026's names
    with diacritics, and ESPN does not"). Matching exactly cost 682 already
    resolved player-games when those files were re-fetched - Nikola Jokic
    matched every season from 2019 to 2025 and none of 2026.

    Deliberately ONLY diacritics. Not case, not punctuation, not whitespace:
    each of those would widen what counts as the same name, and this project's
    worst bugs are all a name-matching rule that admitted one case too many.
    Folding cannot make two people into one here, which was checked rather
    than assumed: **no ESPN name carries a diacritic** (0 of 3,080 in
    ``players``) and **no two ESPN names fold to the same string**, so a folded
    lookup can only ever reach the one player whose name it already was. That
    also means the fold is needed in one direction only - on the name coming
    IN from NetPoints, never on ESPN's own.

    .. versionadded:: 4.2.0
    """
    return "".join(c for c in unicodedata.normalize("NFKD", name) if not unicodedata.combining(c))


#: Generational suffixes ESPN appends to a name and NetPoints does not.
#:
#: A closed set on purpose. The whole risk in this area is a rule that decides
#: two spellings are one person, and an open-ended "drop the last token" would
#: do exactly that; these six are the only tokens that are never a surname.
GENERATIONAL_SUFFIX = re.compile(r"\s+(?:Jr\.?|Sr\.?|I{2,3}|IV|V)$", re.IGNORECASE)


def match_key(name: str) -> str:
    """``name`` reduced to the form two sources can be compared on.

    Four steps, each one a difference measured between NetPoints' spelling and
    ESPN's, and each one unable on its own to merge two people:

    1. **diacritics dropped** (:func:`fold_name`) - NetPoints' 2026 files
       accent names ESPN does not (``Nikola Jokić``).
    2. **hyphens to spaces** - ESPN writes ``Rondae Hollis Jefferson`` where
       NetPoints writes ``Rondae Hollis-Jefferson``, 144 rows.
    3. **whitespace collapsed and stripped** - ESPN stores ``"Nene "`` with a
       trailing space.
    4. **a trailing generational suffix removed** - ESPN says ``Jimmy Butler
       III``, ``Trey Jemison III``, ``Billy Garrett Jr.``, ``Darius Brown II``
       where NetPoints says the plain name; 566 rows, 498 of them Jimmy
       Butler's.

    Step 4 is the one that can collide two real people, and it does: ESPN holds
    both ``Gary Payton`` and ``Gary Payton II``, ``Tim Hardaway`` and ``Tim
    Hardaway Jr.``, ``Jabari Smith`` and ``Jabari Smith Jr.`` - fathers and
    sons. That is handled where the keys are built rather than here: a key
    reached by more than one athlete id is never usable, so those names resolve
    only by their exact spelling. See
    :meth:`association.fetch.pipeline.Pipeline._name_to_athlete_id`.

    What this deliberately does NOT do is bridge a different *name*: a short or
    formal first name (``Alexandre Sarr`` against ESPN's ``Alex Sarr``), a
    nickname (``Carlton Carrington`` against ``Bub Carrington``), a middle name
    (``Omari Rasulala Spellman``) or a reversed order (``Cui Yongxi`` against
    ``Yongxi Cui``). Those are 350 remaining rows and they need a curated list,
    not a rule - the same conclusion ``query/entities.py`` reached with
    ``PLAYER_NICKNAMES``.

    .. versionadded:: 4.2.0
    """
    collapsed = " ".join(fold_name(name).replace("-", " ").split())
    return GENERATIONAL_SUFFIX.sub("", collapsed)


def resolve_athlete_id(name_to_athlete_id: dict[str, str], display_name: str | None) -> str | None:
    """The athlete id for a NetPoints display name, exactly or folded.

    The exact spelling always wins; :func:`match_key`'s reduced form is the
    fallback. Returns None where neither matches, which is how an unmatched row
    keeps a NULL ``athlete_id`` beside the source name it came with
    (``ISSUES.md`` #22).

    Exact-first is what makes the fallback safe to widen: a player who really
    is named the reduced form keeps his own id, so ESPN's ``Gary Payton`` is
    never answered with his son's.

    .. versionadded:: 4.2.0
    """
    if not display_name:
        return None
    exact = name_to_athlete_id.get(display_name)
    return exact if exact is not None else name_to_athlete_id.get(match_key(display_name))


def parse_net_points_daily(
    data: JSON | None,
    date: str,
    team_abbr_to_id: dict[str, str],
    game_index: NetPointsGameIndex,
    name_to_athlete_id: dict[str, str],
) -> tuple[list[Row], list[Row]]:
    """One date's file covers every game played that date, as two blocks:
    player_box (one row per player per game) and team_box (one row per team
    per game) - both mix real box-score stats (already fetched from ESPN,
    skipped here to avoid a second, possibly-disagreeing source of truth for
    the same facts) with NetPoints-only fields (kept). Note the inconsistent
    field naming ESPN Analytics itself uses across blocks in this same
    payload - team id is "teamId" in player_box but "tmID" in team_box, and
    game id is "gmId" here vs "gmID" in the sibling _player.json file (not
    used by this parser) - neither is used anyway since event_id is resolved
    via team+date against this project's own games table instead.

    Rows that can't be resolved to a known local game (team unmapped, or no
    unambiguous game on this date - see :class:`NetPointsGameIndex`) are
    dropped rather than written with a null event_id. Player rows are matched
    to athlete_id by exact displayName - ambiguous or unmatched names are left
    with athlete_id=None, but the source ``displayName`` and NBA.com's own
    ``plyrID`` are kept on the row regardless of whether the match succeeded,
    so a row with no athlete_id still says who NetPoints thinks it is instead
    of looking like an anonymous duplicate of every other unmatched row on the
    same date (see ISSUES.md #22).

    .. versionchanged:: 2.1.0
       Takes a :class:`NetPointsGameIndex` in place of the
       ``(team_id, date) -> game`` dict, which could not distinguish a game
       from the next night's and wrote both NetPoints dates onto one of them.

    .. versionchanged:: 4.1.0
       Keeps ``display_name`` and ``nba_player_id`` on every player row
       instead of dropping the name when the exact match fails.
    """
    player_rows: list[Row] = []
    team_rows: list[Row] = []
    if not data:
        return player_rows, team_rows

    for raw in data.get("player_box") or []:
        team_id = _net_points_team_id(raw.get("tmName"), team_abbr_to_id)
        game = game_index.resolve(team_id, date)
        if game is None:
            continue
        event_id, season, season_type = game
        display_name = raw.get("displayName")
        plyr_id = raw.get("plyrID")
        player_rows.append(
            {
                "event_id": event_id,
                "season": season,
                "season_type": season_type,
                "team_id": team_id,
                "athlete_id": resolve_athlete_id(name_to_athlete_id, display_name),
                "display_name": display_name,
                "nba_player_id": str(plyr_id) if plyr_id is not None else None,
                "o_net_pts": raw.get("oNetPts"),
                "d_net_pts": raw.get("dNetPts"),
                "t_net_pts": raw.get("tNetPts"),
                "o_usage": raw.get("oUsg"),
                "d_usage": raw.get("dUsg"),
                "o_poss": raw.get("oPoss"),
                "d_poss": raw.get("dPoss"),
                "t_poss": raw.get("tPoss"),
                "o_wpa": raw.get("oWPA"),
                "d_wpa": raw.get("dWPA"),
                "t_wpa": raw.get("tWPA"),
            }
        )

    for raw in data.get("team_box") or []:
        team_id = _net_points_team_id(raw.get("tmName"), team_abbr_to_id)
        game = game_index.resolve(team_id, date)
        if game is None:
            continue
        event_id, season, season_type = game
        team_rows.append(
            {
                "event_id": event_id,
                "season": season,
                "season_type": season_type,
                "team_id": team_id,
                "net_pts_2pt": raw.get("netPts2s"),
                "net_pts_3pt": raw.get("netPts3s"),
                "net_pts_shooting": raw.get("netPtsShooting"),
                "net_pts_turnover": raw.get("netPtsTurnover"),
                "net_pts_rebound": raw.get("netPtsRebound"),
                "net_pts_freethrow": raw.get("netPtsFreethrow"),
                "tot_poss": raw.get("totPoss"),
                "opp_poss": raw.get("oppPoss"),
            }
        )

    return player_rows, team_rows


# Action types the per-game file carries that the SEASON fingerprint file does
# not: above-the-break threes, bank shots, dunks, "grenade" (their name for a
# very deep three), and the dead-ball types. FINGERPRINT_CATEGORIES already
# maps every category the two files share - the two files use one vocabulary -
# so only the surplus needs naming here, and it is kept rather than dropped:
# discarding at fetch time is how a column nothing re-derives goes missing.
_CAMEL_BOUNDARY = re.compile(r"(?<!^)(?=[A-Z])")


def net_points_category(action_type: str) -> str:
    """The column prefix the season fingerprint uses for one action type.

    Falls back to snake-casing the source name, so a category ESPN adds later
    arrives under a sane name instead of being dropped for being unrecognized.

    .. versionadded:: 2.1.0
    """
    return FINGERPRINT_CATEGORIES.get(action_type) or _CAMEL_BOUNDARY.sub("_", action_type).lower()


def parse_net_points_daily_players(
    data: list[JSON] | None,
    date: str,
    team_abbr_to_id: dict[str, str],
    game_index: NetPointsGameIndex,
    name_to_athlete_id: dict[str, str],
) -> list[Row]:
    """The play-type split for one date, from the ``_player.json`` file beside
    the one :func:`parse_net_points_daily` reads.

    Long format, one row per player per game per action type, because that is
    the shape the source publishes and the shape that survives ESPN adding a
    category: the season fingerprint's 66 columns would become 93 here and
    change again the next time the taxonomy moves. The query side pivots.

    Resolved exactly like its sibling - team abbreviation and date against this
    project's own games table for the event_id, exact display name for the
    athlete_id - because the ids this file carries are NBA.com's, with no
    crosswalk to ESPN's provided. Note it spells both differently again:
    ``gmID`` here against ``gmId`` there, and ``deanAbbrev`` against
    ``tmName``. The source ``displayName`` is kept on every row regardless of
    whether it matched, the same reason as its sibling (ISSUES.md #22) - this
    file has no confirmed NBA.com player-id field to keep alongside it, unlike
    the sibling's ``plyrID``.

    .. versionadded:: 2.1.0

    .. versionchanged:: 4.1.0
       Keeps ``display_name`` on every row instead of dropping the name when
       the exact match fails.
    """
    rows: list[Row] = []
    if not data:
        return rows

    for raw in data:
        action_type = raw.get("actionType")
        if not isinstance(action_type, str):
            continue
        team_id = _net_points_team_id(raw.get("deanAbbrev"), team_abbr_to_id)
        game = game_index.resolve(team_id, date)
        if game is None:
            continue
        display_name = raw.get("displayName")
        display_name = display_name if isinstance(display_name, str) else None
        event_id, season, season_type = game
        rows.append(
            {
                "event_id": event_id,
                "season": season,
                "season_type": season_type,
                "team_id": team_id,
                "athlete_id": resolve_athlete_id(name_to_athlete_id, display_name),
                "display_name": display_name,
                "category": net_points_category(action_type),
                "o_net_pts": raw.get("oNetPts"),
                "d_net_pts": raw.get("dNetPts"),
                "t_net_pts": raw.get("tNetPts"),
            }
        )
    return rows


def parse_net_points_daily_teams(
    data: JSON | None,
    date: str,
    team_abbr_to_id: dict[str, str],
    game_index: NetPointsGameIndex,
) -> list[Row]:
    """A team's offense by action type for one date: the ``four_factors``
    block of the file :func:`parse_net_points_daily` reads.

    Long format, one row per team per game per action type, as its player
    sibling is (:func:`parse_net_points_daily_players`) and under the same
    category names (:func:`net_points_category`): the possessions the type
    used, the ones it scored on, the points they produced and their
    NetPoints. Every figure is the team's OFFENSE; the opponent's row of the
    same game is its defense. The dead-ball types (a period's end, a
    stoppage, a timeout) are served with zeros and kept as served.

    Resolved like its siblings: the team's abbreviation and the date against
    this project's own games, a row of no known game dropped.

    .. versionadded:: 7.0.0
    """
    rows: list[Row] = []
    for raw in (data or {}).get("four_factors") or []:
        action_type = raw.get("actionType")
        if not isinstance(action_type, str):
            continue
        team_id = _net_points_team_id(raw.get("deanAbbrev"), team_abbr_to_id)
        game = game_index.resolve(team_id, date)
        if game is None:
            continue
        event_id, season, season_type = game
        rows.append(
            {
                "event_id": event_id,
                "season": season,
                "season_type": season_type,
                "team_id": team_id,
                "category": net_points_category(action_type),
                "o_poss": raw.get("oPoss"),
                "o_scoring_poss": raw.get("oScPoss"),
                "o_points": raw.get("oPtsProd"),
                "o_net_pts": raw.get("oNetPts"),
            }
        )
    return rows


def parse_net_points_fingerprint(
    data: JSON | None,
    team_abbr_to_id: dict[str, str],
    name_to_athlete_id: dict[str, str],
) -> list[Row]:
    """One file per season (NetPoints' own start-year label, converted to this
    project's season-ends convention same as parse_net_points_player), keyed
    by NBA.com's own player id with no ESPN crosswalk provided - resolved
    instead by exact display-name match against `players`, same fail-safe
    pattern as the per-game NetPoints data (ambiguous/unmatched names are
    dropped, not guessed). Bio fields the source also carries (height,
    draftYear, dob) are NOT kept - real, already-sourced-from-ESPN data on
    `players`, not something to duplicate from a second, possibly-disagreeing
    source."""
    rows: list[Row] = []
    for raw in (data or {}).values():
        athlete_id = resolve_athlete_id(name_to_athlete_id, raw.get("displayName"))
        if athlete_id is None:
            continue
        row: dict[str, Any] = {
            "athlete_id": athlete_id,
            "season": (raw.get("season") or 0) + 1,
            "team_id": _net_points_team_id(raw.get("deanAbbrev"), team_abbr_to_id),
            "games": raw.get("games_played"),
            "minutes": raw.get("minutes_played"),
            "total_poss": raw.get("tPoss"),
            "average_position": raw.get("average_position"),
            "usage": raw.get("offensive_usage"),
            "assisted_rate": raw.get("assisted_rate"),
        }
        for src_category, our_prefix in FINGERPRINT_CATEGORIES.items():
            for side in ("o", "d", "t"):
                row[f"{our_prefix}_{side}_net_pts"] = raw.get(f"{src_category}_{side}NetPts")
        rows.append(row)
    return rows
