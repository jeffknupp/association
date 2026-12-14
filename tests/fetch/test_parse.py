"""Tests for association.fetch.parse.

Fixtures below are minimal, hand-crafted JSON matching the real ESPN response
shapes (confirmed live against the actual API) - not full captured payloads,
which would be large and brittle. Several of these tests exist specifically
because a real question against real data produced wrong/crashing output; see
each docstring for what broke.
"""

import json
from typing import Any

import pytest

from association.fetch import parse

# ---------------- _num ----------------


@pytest.mark.parametrize(
    "value,expected",
    [
        (None, None),
        ("", None),
        ("--", None),
        ("-", None),
        ("N/A", None),
        ("44", 44),
        ("44.5", 44.5),
        ("-6", -6),
        ("High", "High"),  # genuinely textual stat value - must pass through, not vanish
        (123, 123),
        (12.0, 12.0),
    ],
)
def test_num(value: Any, expected: Any) -> None:
    assert parse._num(value) == expected


def test_num_reads_an_empty_string_as_none() -> None:
    """ESPN returns value=None + displayValue="" for stats it hasn't computed
    yet (e.g. early-season BPI projections); a "" in what pyarrow treats as a
    double column crashes the write once mixed with real numeric rows in the
    same file (pyarrow.lib.ArrowInvalid: Could not convert '' with type str:
    tried to convert to double)."""
    assert parse._num("") is None


# ---------------- _assign_stat ----------------


def test_assign_stat_compound_made_attempted() -> None:
    row: dict[str, Any] = {}
    parse._assign_stat(row, "fieldGoalsMade-fieldGoalsAttempted", "44-88")
    assert row == {"fieldGoalsMade": 44, "fieldGoalsAttempted": 88}


def test_assign_stat_simple() -> None:
    row: dict[str, Any] = {}
    parse._assign_stat(row, "points", "18")
    assert row == {"points": 18}


def test_assign_stat_negative_value_not_mistaken_for_compound() -> None:
    row: dict[str, Any] = {}
    parse._assign_stat(row, "plusMinus", "-6")
    assert row == {"plusMinus": -6}


def test_assign_stat_ignores_missing_name() -> None:
    row: dict[str, Any] = {}
    parse._assign_stat(row, "", "5")
    parse._assign_stat(row, None, "5")
    assert row == {}


# ---------------- parse_teams ----------------


def test_parse_teams() -> None:
    data = {
        "sports": [
            {
                "leagues": [
                    {
                        "teams": [
                            {
                                "team": {
                                    "id": "1",
                                    "uid": "u1",
                                    "abbreviation": "BOS",
                                    "location": "Boston",
                                    "name": "Celtics",
                                    "nickname": "Celtics",
                                    "displayName": "Boston Celtics",
                                    "shortDisplayName": "Celtics",
                                    "slug": "boston-celtics",
                                    "color": "007A33",
                                    "alternateColor": "BA9653",
                                    "logos": [{"href": "http://x/logo.png"}],
                                    "isActive": True,
                                    "isAllStar": False,
                                }
                            }
                        ]
                    }
                ]
            }
        ]
    }
    rows = parse.parse_teams(data)
    assert len(rows) == 1
    row = rows[0]
    assert row["team_id"] == "1"
    assert row["abbreviation"] == "BOS"
    assert row["display_name"] == "Boston Celtics"
    assert row["logo_url"] == "http://x/logo.png"
    assert row["is_active"] is True


def test_parse_teams_handles_missing_data() -> None:
    assert parse.parse_teams(None) == []
    assert parse.parse_teams({}) == []


# ---------------- parse_schedule_event_ids ----------------


def test_parse_schedule_event_ids() -> None:
    data = {"events": [{"id": "1"}, {"id": "2"}, {}]}
    assert parse.parse_schedule_event_ids(data) == ["1", "2"]


def test_parse_schedule_event_ids_handles_missing_data() -> None:
    assert parse.parse_schedule_event_ids(None) == []
    assert parse.parse_schedule_event_ids({}) == []


def test_parse_power_index_reads_a_bare_item_list(monkeypatch: pytest.MonkeyPatch) -> None:
    """`ESPNClient.get_collection` hands back items, not the envelope, because the
    envelope is one page. Both shapes have to parse or the paged fetch silently
    produces no rows at all."""
    item = {
        "season": 2024,
        "seasonType": 2,
        "team": {"$ref": "http://sports.core.api.espn.com/v2/sports/basketball/leagues/nba/seasons/2024/teams/13?lang=en"},
        "lastUpdated": "2024-04-14T00:00Z",
        "stats": [{"name": "bpi", "value": 3.0, "displayName": "BPI", "description": "Basketball Power Index"}],
    }
    from_list, _ = parse.parse_power_index([item])
    from_envelope, _ = parse.parse_power_index({"items": [item], "count": 1, "pageCount": 1})
    assert from_list == from_envelope
    assert from_list[0]["team_id"] == "13" and from_list[0]["bpi"] == 3.0


# ---------------- parse_scoreboard_events ----------------


def _scoreboard(event_type: int = 3, league_type: int = 2) -> dict:
    """One scoreboard date, in ESPN's real nesting. The default is 2000-06-07 -
    Game 1 of the LAL-IND Final - whose league block really does disagree with
    its event block about the season type."""
    return {
        "leagues": [{"season": {"year": 2000, "type": {"id": "2", "type": league_type, "name": "Regular Season"}}}],
        "events": [{"id": "200607013", "date": "2000-06-07T04:00Z", "name": "Indiana Pacers at Los Angeles Lakers", "season": {"year": 2000, "type": event_type, "slug": "post-season"}}],
    }


def test_parse_scoreboard_events_reads_the_season_off_the_event_not_the_league() -> None:
    """The trap, confirmed live: on 2000-06-07 the response's leagues[].season
    reads type 2 while the event itself reads type 3. Reading the league's
    would file the whole 2000 Final as regular-season games."""
    assert parse.parse_scoreboard_events(_scoreboard()) == [("200607013", 2000, 3)]


def test_parse_scoreboard_events_handles_missing_data() -> None:
    assert parse.parse_scoreboard_events(None) == []
    assert parse.parse_scoreboard_events({}) == []
    assert parse.parse_scoreboard_events({"events": [{}]}) == []


def test_parse_scoreboard_events_skips_an_event_with_no_season_rather_than_guessing() -> None:
    """It feeds fetch_game, which writes the season it is handed into every row
    of every table the game yields - so a guess would be stamped on box scores,
    plays and shots alike."""
    data = {"events": [{"id": "1", "season": {"year": 2000}}, {"id": "2", "season": {"type": 3}}, {"id": "3", "season": {"year": 2000, "type": 3}}]}
    assert parse.parse_scoreboard_events(data) == [("3", 2000, 3)]


# ---------------- parse_game_summary ----------------


def _make_game_data(status_name: str = "STATUS_FINAL", completed: bool = True, state: str = "post") -> dict:
    return {
        "header": {
            "id": "401585183",
            "competitions": [
                {
                    "date": "2024-01-15T18:10Z",
                    "neutralSite": False,
                    "conferenceCompetition": False,
                    "status": {"type": {"name": status_name, "completed": completed, "state": state}},
                    "competitors": [
                        {
                            "homeAway": "home",
                            "winner": completed,
                            "score": 116,
                            "team": {"id": "20"},
                            "linescores": [{"displayValue": "30"}, {"displayValue": "28"}],
                        },
                        {
                            "homeAway": "away",
                            "winner": False,
                            "score": 107,
                            "team": {"id": "10"},
                            "linescores": [{"displayValue": "25"}, {"displayValue": "30"}],
                        },
                    ],
                }
            ],
        },
        "gameInfo": {
            "attendance": 19000,
            "venue": {"id": "1", "fullName": "Test Arena", "address": {"city": "Testville", "state": "TS"}},
        },
        "boxscore": {
            "teams": [
                {
                    "team": {"id": "20"},
                    "homeAway": "home",
                    "statistics": [{"name": "fieldGoalsMade-fieldGoalsAttempted", "displayValue": "40-80"}],
                },
                {
                    "team": {"id": "10"},
                    "homeAway": "away",
                    "statistics": [{"name": "fieldGoalsMade-fieldGoalsAttempted", "displayValue": "38-85"}],
                },
            ],
            "players": [
                {
                    "team": {"id": "20"},
                    "statistics": [
                        {
                            "keys": ["minutes", "points", "fieldGoalsMade-fieldGoalsAttempted"],
                            "labels": ["MIN", "PTS", "FG"],
                            "descriptions": ["Minutes", "Points", "FG Made-Attempted"],
                            "athletes": [
                                {
                                    "athlete": {
                                        "id": "3155526",
                                        "displayName": "Test Player",
                                        "shortName": "T. Player",
                                        "jersey": "9",
                                        "position": {"abbreviation": "F", "name": "Forward"},
                                        "headshot": {"href": "http://x/img.png"},
                                    },
                                    "starter": True,
                                    "didNotPlay": False,
                                    "reason": None,
                                    "ejected": False,
                                    "stats": ["31", "18", "7-9"],
                                }
                            ],
                        }
                    ],
                }
            ],
        },
        "plays": [
            {
                "id": "1",
                "period": {"number": 1},
                "clock": {"displayValue": "12:00"},
                "team": {"id": "20"},
                "participants": [{"athlete": {"id": "3155526"}}],
                "type": {"text": "Jump Shot"},
                "text": "Test Player makes 3-pt jumper",
                "homeScore": 3,
                "awayScore": 0,
                "scoringPlay": True,
                "shootingPlay": True,
                "pointsAttempted": 3,
                "coordinate": {"x": 25, "y": 20},
            },
            {
                "id": "2",
                "period": {"number": 1},
                "clock": {"displayValue": "11:40"},
                "team": {"id": "20"},
                "participants": [{"athlete": {"id": "3155526"}}],
                "type": {"text": "Free Throw - 1 of 2"},
                "text": "Test Player makes free throw",
                "homeScore": 4,
                "awayScore": 0,
                "scoringPlay": True,
                "shootingPlay": True,
                "pointsAttempted": 1,
                # ESPN's sentinel "no real coordinate" value for free throws:
                "coordinate": {"x": -214748340, "y": -214748365},
            },
        ],
        "winprobability": [{"playId": "1", "homeWinPercentage": 0.6, "tiePercentage": 0.0}],
    }


def test_parse_game_summary_completed_game() -> None:
    data = _make_game_data()
    result = parse.parse_game_summary(data, season=2024, season_type=2)
    game = result["game"]

    assert game["event_id"] == "401585183"
    assert game["status_completed"] is True
    assert game["status_state"] == "post"
    assert game["home_team_id"] == "20"
    assert game["away_team_id"] == "10"
    assert game["winner_team_id"] == "20"
    assert game["home_score"] == 116
    assert game["home_linescores"] == "30,28"
    assert game["venue_name"] == "Test Arena"

    assert len(result["team_box"]) == 2
    home_team_box = next(t for t in result["team_box"] if t["team_id"] == "20")
    assert home_team_box["fieldGoalsMade"] == 40
    assert home_team_box["fieldGoalsAttempted"] == 80
    assert home_team_box["opponent_team_id"] == "10"

    assert len(result["player_box"]) == 1
    pb = result["player_box"][0]
    assert pb["athlete_id"] == "3155526"
    assert pb["minutes"] == 31
    assert pb["points"] == 18
    assert pb["fieldGoalsMade"] == 7
    assert pb["fieldGoalsAttempted"] == 9
    assert pb["starter"] is True

    assert result["players_seen"]["3155526"]["display_name"] == "Test Player"


def _with_series(data: dict, *, note: str | None, series: list[dict]) -> dict:
    """``data`` with the header's ``gameNote`` and its competition's
    ``series`` list in the shape ESPN serves them: the regular-season series
    first, the playoff one second (event 400878160, 2016 Finals Game 7)."""
    if note is not None:
        data["header"]["gameNote"] = note
    data["header"]["competitions"][0]["series"] = series
    return data


_SEASON_SERIES = {
    "type": "season",
    "title": "Regular Season Series",
    "summary": "GS wins series 2-0",
    "completed": True,
    "totalCompetitions": 2,
    "competitors": [{"id": "9", "wins": 2, "ties": 0}, {"id": "5", "wins": 0, "ties": 0}],
}


def test_parse_game_summary_reads_the_playoff_series_game_and_its_note() -> None:
    """2016 Finals Game 7 as ESPN serves it: "CLE wins series 4-3", the
    wins summed are the game's number, and the note is kept as served. The
    regular-season series beside it is not the playoff one."""
    playoff = {
        "type": "playoff",
        "title": "Playoff Series",
        "summary": "CLE wins series 4-3",
        "completed": True,
        "totalCompetitions": 7,
        "competitors": [{"id": "9", "wins": 3, "ties": 0}, {"id": "5", "wins": 4, "ties": 0}],
    }
    data = _with_series(_make_game_data(), note="NBA FINALS - GAME 7", series=[_SEASON_SERIES, playoff])
    game = parse.parse_game_summary(data, season=2016, season_type=3)["game"]
    assert (game["series_game"], game["series_note"]) == (7, "NBA FINALS - GAME 7")


def test_parse_game_summary_reads_a_1990s_series_with_no_note() -> None:
    """1998's summaries carry the playoff series ("NY leads series 3-2" on
    the night of Game 5) and no ``gameNote`` - ESPN names no round before
    2004."""
    playoff = {
        "type": "playoff",
        "title": "Playoff Series",
        "summary": "NY leads series 3-2",
        "completed": False,
        "totalCompetitions": 7,
        "competitors": [{"id": "14", "wins": 2, "ties": 0}, {"id": "18", "wins": 3, "ties": 0}],
    }
    data = _with_series(_make_game_data(), note=None, series=[_SEASON_SERIES, playoff])
    game = parse.parse_game_summary(data, season=1998, season_type=3)["game"]
    assert (game["series_game"], game["series_note"]) == (5, None)


def test_parse_game_summary_a_regular_season_game_has_no_series_game() -> None:
    """Only the regular-season series is served off the postseason."""
    data = _with_series(_make_game_data(), note=None, series=[_SEASON_SERIES])
    game = parse.parse_game_summary(data, season=2016, season_type=2)["game"]
    assert (game["series_game"], game["series_note"]) == (None, None)


def test_parse_game_summary_free_throw_sentinel_coordinate_nulled() -> None:
    """Free throws (and some other plays) carry an ESPN sentinel "no real
    coordinate" value instead of a court position or null. Left unfiltered,
    it produces garbage shot-chart plots and skewed distance
    stats. Real shot coordinates must survive; sentinel ones must become None."""
    data = _make_game_data()
    shots = parse.parse_game_summary(data, 2024, 2)["shot_chart"]
    assert len(shots) == 2

    real_shot = next(s for s in shots if s["play_id"] == "1")
    assert real_shot["coordinate_x"] == 25
    assert real_shot["coordinate_y"] == 20

    ft_shot = next(s for s in shots if s["play_id"] == "2")
    assert ft_shot["coordinate_x"] is None
    assert ft_shot["coordinate_y"] is None


def test_parse_game_summary_postponed_game_not_completed_but_state_post() -> None:
    """A postponed/canceled game has completed=False but state='post'
    (permanently settled, not pending) - distinct from a still-upcoming game
    (state='pre'). Conflating the two means a season can never be marked
    complete, and the same postponed game is re-fetched on every pull run."""
    data = _make_game_data(status_name="STATUS_POSTPONED", completed=False, state="post")
    game = parse.parse_game_summary(data, 2024, 2)["game"]
    assert game["status_completed"] is False
    assert game["status_state"] == "post"


def test_parse_game_summary_pending_game() -> None:
    data = _make_game_data(status_name="STATUS_SCHEDULED", completed=False, state="pre")
    game = parse.parse_game_summary(data, 2024, 2)["game"]
    assert game["status_completed"] is False
    assert game["status_state"] == "pre"


def test_parse_game_summary_handles_missing_data() -> None:
    result = parse.parse_game_summary(None, 2024, 2)
    assert result["game"] is None
    assert result["player_box"] == []
    assert result["shot_chart"] == []


# ---------------- parse_standings / parse_team_season_stats / parse_power_index ----------------
# All three share the same "value or displayValue" extraction, which keeps
# empty-string placeholders out of what should be numeric columns.


def test_parse_standings_empty_stat_value_becomes_none() -> None:
    data = {
        "children": [
            {
                "standings": {
                    "entries": [
                        {
                            "team": {"id": "13"},
                            "stats": [
                                {"name": "wins", "value": 10.0, "displayValue": "10"},
                                {"name": "winpct", "value": None, "displayValue": ""},
                            ],
                        }
                    ]
                }
            }
        ]
    }
    rows, glossary = parse.parse_standings(data, season=2021)
    assert len(rows) == 1
    assert rows[0]["wins"] == 10.0
    assert rows[0]["winpct"] is None
    assert any(g["stat_key"] == "wins" for g in glossary)


def test_parse_standings_dedupes_across_nested_levels() -> None:
    """Standings entries appear at both conference and division level for the
    same teams - only the first (more complete) occurrence should be kept."""
    data = {
        "children": [
            {
                "standings": {"entries": [{"team": {"id": "1"}, "stats": [{"name": "wins", "value": 50.0}]}]},
                "children": [{"standings": {"entries": [{"team": {"id": "1"}, "stats": [{"name": "wins", "value": 999.0}]}]}}],
            }
        ]
    }
    rows, _ = parse.parse_standings(data, season=2021)
    assert len(rows) == 1
    assert rows[0]["wins"] == 50.0


def test_parse_standings_handles_missing_data() -> None:
    rows, glossary = parse.parse_standings(None, season=2021)
    assert rows == []
    assert glossary == []


def test_parse_team_season_stats_empty_value_becomes_none() -> None:
    data = {
        "splits": {
            "categories": [
                {
                    "stats": [
                        {"name": "blocks", "value": 5.0, "displayValue": "5"},
                        {"name": "sosRemaining", "value": None, "displayValue": ""},
                    ]
                }
            ]
        }
    }
    row, _glossary = parse.parse_team_season_stats(data, 2021, 2, "13")
    assert row is not None
    assert row["blocks"] == 5.0
    assert row["sosRemaining"] is None
    assert row["season"] == 2021
    assert row["team_id"] == "13"


def test_parse_team_season_stats_handles_missing_data() -> None:
    row, glossary = parse.parse_team_season_stats(None, 2021, 2, "13")
    assert row is None
    assert glossary == []


def test_parse_power_index_empty_value_becomes_none_and_team_id_extracted_from_ref() -> None:
    data = {
        "items": [
            {
                "team": {"$ref": "http://sports.core.api.espn.com/v2/sports/basketball/leagues/nba/seasons/2021/teams/13?lang=en&region=us"},
                "season": 2021,
                "seasonType": 2,
                "lastUpdated": "2020-12-22T20:58Z",
                "stats": [
                    {"name": "bpi", "value": 6.173, "displayValue": "6.173"},
                    {"name": "winpct", "value": None, "displayValue": ""},
                ],
            }
        ]
    }
    rows, _glossary = parse.parse_power_index(data)
    assert len(rows) == 1
    assert rows[0]["team_id"] == "13"
    assert rows[0]["bpi"] == 6.173
    assert rows[0]["winpct"] is None


def test_parse_power_index_handles_missing_data() -> None:
    rows, glossary = parse.parse_power_index(None)
    assert rows == []
    assert glossary == []


def test_parse_player_career_stats_handles_missing_data() -> None:
    rows, glossary = parse.parse_player_career_stats(None, "1", 2)
    assert rows == []
    assert glossary == []


def test_parse_player_career_stats_splits_compound_and_groups_by_season_team() -> None:
    data = {
        "categories": [
            {
                "name": "averages",
                "names": ["gamesPlayed", "avgFieldGoalsMade-avgFieldGoalsAttempted"],
                "displayNames": ["GP", "FG"],
                "descriptions": ["Games Played", "Field Goals"],
                "statistics": [{"season": {"year": 2024}, "teamId": "10", "position": "F", "stats": ["70", "5.0-10.0"]}],
            }
        ]
    }
    rows, _glossary = parse.parse_player_career_stats(data, "3155526", season_type=2)
    assert len(rows) == 1
    row = rows[0]
    assert row["athlete_id"] == "3155526"
    assert row["season"] == 2024
    assert row["team_id"] == "10"
    assert row["gamesPlayed"] == 70
    assert row["avgFieldGoalsMade"] == 5.0
    assert row["avgFieldGoalsAttempted"] == 10.0


# ---------------- season totals repair ----------------
#
# Fixtures are in the shape of the real bad rows. Seth Curry's 2025 line is
# served by ESPN's career endpoint with `avgPoints` 6.5 and no totals category
# at all; David Wood's 1995-96 is the traded-player case, where the per-season
# endpoint's 62-game combined figure must not land on any of his three stints.


def _core_stat(name: str, value: float, display: str) -> dict[str, Any]:
    return {"name": name, "displayName": name, "description": f"The {name}.", "value": value, "displayValue": display}


def _core_payload(games: int, points: int, **extra: tuple[float, str]) -> dict[str, Any]:
    """One core per-season statistics response, in ESPN's real nesting."""
    stats = [_core_stat("gamesPlayed", float(games), str(games)), _core_stat("points", float(points), str(points))]
    stats.extend(_core_stat(name, value, display) for name, (value, display) in extra.items())
    # PER is one of the 61 stat names this endpoint carries that the warehouse
    # has no column for - it must be dropped, not silently widen the table.
    stats.append(_core_stat("PER", 13.42, "13.4"))
    return {"splits": {"id": "0", "name": "All Splits", "type": "total", "categories": [{"name": "general", "stats": stats}]}}


def test_parse_player_season_totals_handles_a_missing_season() -> None:
    row, glossary = parse.parse_player_season_totals(None)
    assert row == {}
    assert glossary == []


def test_parse_player_season_totals_types_a_count_the_way_the_career_endpoint_does() -> None:
    """This endpoint reports every stat as a float (`points` is
    `444.0`), and writing that beside the career endpoint's ints would leave one
    Parquet file disagreeing with every other about the column's type. Reading
    displayValue reproduces the career endpoint's own int/float split."""
    row, glossary = parse.parse_player_season_totals(_core_payload(68, 444, assistTurnoverRatio=(1.8972603, "1.9")))
    assert row["points"] == 444
    assert isinstance(row["points"], int)
    assert row["gamesPlayed"] == 68
    assert row["assistTurnoverRatio"] == 1.9
    assert isinstance(row["assistTurnoverRatio"], float)
    assert "PER" not in row
    assert {g["stat_key"] for g in glossary} == {"gamesPlayed", "points", "assistTurnoverRatio"}


def test_seasons_missing_totals_asks_once_per_season_and_skips_what_cannot_be_repaired() -> None:
    rows: list[dict[str, Any]] = [
        {"season": 2022, "team_id": "20", "gamesPlayed": 45, "avgPoints": 15.0},  # stint, no totals
        {"season": 2022, "team_id": None, "gamesPlayed": 64, "avgPoints": 15.0},  # combined, no totals
        {"season": 2023, "team_id": "17", "gamesPlayed": 61, "points": 561},  # complete
        {"season": 1983, "team_id": None, "gamesPlayed": None},  # all-NULL combined row: nothing can fill it
        {"season": 2018, "team_id": "7", "gamesPlayed": 0},  # played nothing
    ]
    assert parse.seasons_missing_totals(rows) == [2022]


def test_fill_missing_season_totals_fills_a_line_served_without_totals() -> None:
    rows = [{"season": 2025, "team_id": "30", "gamesPlayed": 68, "avgPoints": 6.5}]
    totals, _ = parse.parse_player_season_totals(_core_payload(68, 444))
    assert parse.fill_missing_season_totals(rows, 2025, totals) == 1
    assert rows[0]["points"] == 444


def test_fill_missing_season_totals_refuses_a_traded_players_stint_rows() -> None:
    """The load-bearing guard. The per-season endpoint has no team dimension, so
    David Wood's 1995-96 answers 62 games and 208 points against every one of
    his three stints. Only the combined row may take it; a stint that took it
    would read 208 points in 21 games and no error would be raised anywhere."""
    rows: list[dict[str, Any]] = [
        {"season": 1996, "team_id": "9", "gamesPlayed": 21, "avgPoints": 1.0},
        {"season": 1996, "team_id": "21", "gamesPlayed": 4, "avgPoints": 1.0},
        {"season": 1996, "team_id": "6", "gamesPlayed": 37, "avgPoints": 4.9},
        {"season": 1996, "team_id": None, "gamesPlayed": 62, "avgPoints": 3.4},
    ]
    totals, _ = parse.parse_player_season_totals(_core_payload(62, 208))
    assert parse.fill_missing_season_totals(rows, 1996, totals) == 1
    assert rows[3]["points"] == 208
    assert [row.get("points") for row in rows[:3]] == [None, None, None]


def test_fill_missing_season_totals_refuses_when_two_rows_could_take_it() -> None:
    """A season cannot have two whole-season lines, so a tie on games played
    means the count is not identifying what it is assumed to identify - the same
    refusal a date holding two of one team's games gets."""
    rows: list[dict[str, Any]] = [
        {"season": 2014, "team_id": "29", "gamesPlayed": 2, "avgPoints": 0.0},
        {"season": 2014, "team_id": None, "gamesPlayed": 2, "avgPoints": 1.5},
    ]
    totals, _ = parse.parse_player_season_totals(_core_payload(2, 3))
    assert parse.fill_missing_season_totals(rows, 2014, totals) == 0
    assert [row.get("points") for row in rows] == [None, None]


def test_fill_missing_season_totals_never_replaces_a_value_espn_already_served() -> None:
    rows = [{"season": 2025, "team_id": "30", "gamesPlayed": 68, "assists": 111}]
    totals, _ = parse.parse_player_season_totals(_core_payload(68, 444, assists=(222.0, "222")))
    assert parse.fill_missing_season_totals(rows, 2025, totals) == 1
    assert rows[0]["points"] == 444
    assert rows[0]["assists"] == 111


def test_parse_net_points_player_converts_start_year_to_end_year_season() -> None:
    """NetPoints labels a season by the year it starts (2025 = the 2025-26
    season); this project's convention (used everywhere else) is the year it
    ends - confirmed live against ESPN's own games-played count for the same
    player-season. Off-by-one here would silently misfile every row."""
    data = [
        {
            "dot_com_id": 3975,
            "position": "G",
            "draftYear": 2009,
            "full_nm": "Stephen Curry",
            "tm": "GSW",
            "overall": 121.61,
            "offense": 125.13,
            "defense": -3.52,
            "min_season": 2025,
            "max_season": 2025,
            "seasonType": "Regular Season",
            "net_pts_games": 43,
        }
    ]
    rows = parse.parse_net_points_player(data, team_abbr_to_id={"GS": "9"})
    assert len(rows) == 1
    row = rows[0]
    assert row["athlete_id"] == 3975
    assert row["season"] == 2026
    assert row["net_points_season_type"] == "Regular Season"
    assert row["team_id"] == "9"
    assert row["games"] == 43
    assert row["overall"] == 121.61


def test_parse_net_points_player_translates_mismatched_team_abbreviations() -> None:
    """NetPoints uses its own short codes for several franchises that don't
    match ESPN's own (e.g. GSW vs ESPN's GS, SAN vs ESPN's SA) - confirmed
    live by cross-checking every team. Left untranslated, team_id silently
    ends up None for these teams."""
    data = [{"dot_com_id": 1, "tm": "GSW", "min_season": 2024, "seasonType": "Regular Season", "net_pts_games": 1}]
    rows = parse.parse_net_points_player(data, team_abbr_to_id={"GS": "9"})
    assert rows[0]["team_id"] == "9"


def test_parse_net_points_player_unmapped_team_leaves_team_id_none() -> None:
    data = [{"dot_com_id": 1, "tm": "ZZZ", "min_season": 2024, "seasonType": "Regular Season", "net_pts_games": 1}]
    rows = parse.parse_net_points_player(data, team_abbr_to_id={"GS": "9"})
    assert rows[0]["team_id"] is None


def test_parse_net_points_player_handles_missing_data() -> None:
    assert parse.parse_net_points_player(None, {}) == []


def test_parse_net_points_player_merges_per_100_possession_rates() -> None:
    """nba_net_pts100_data.json is a separate file on the same public bucket -
    confirmed live, ESPN Analytics' own "Net Points / 100 Poss" toggle fetches
    it rather than computing the rate in the browser. Joined here by
    (dot_com_id, min_season, seasonType), confirmed live to be a unique key in
    both files."""
    data = [{"dot_com_id": 3975, "tm": "GSW", "min_season": 2025, "seasonType": "Regular Season", "net_pts_games": 43}]
    rate_data = [
        {
            "dot_com_id": 3975,
            "min_season": 2025,
            "seasonType": "Regular Season",
            "tNet100": 5.55,
            "oNet100": 5.76,
            "dNet100": -0.16,
            "totMin": 1330,
        }
    ]
    rows = parse.parse_net_points_player(data, team_abbr_to_id={"GS": "9"}, rate_data=rate_data)
    assert rows[0]["overall_per_100_poss"] == 5.55
    assert rows[0]["offense_per_100_poss"] == 5.76
    assert rows[0]["defense_per_100_poss"] == -0.16
    assert rows[0]["total_minutes"] == 1330


def test_parse_net_points_player_no_rate_match_leaves_fields_none() -> None:
    """A handful of degenerate stints (e.g. a single scoreless playoff game,
    confirmed live) are dropped from the rate file but not the main one - left
    NULL here rather than guessed, matching this project's fail-safe pattern
    for every other NetPoints join."""
    data = [{"dot_com_id": 1, "tm": "GSW", "min_season": 2024, "seasonType": "Playoffs", "net_pts_games": 1}]
    rows = parse.parse_net_points_player(data, team_abbr_to_id={"GS": "9"}, rate_data=[])
    assert rows[0]["overall_per_100_poss"] is None
    assert rows[0]["total_minutes"] is None


def test_parse_net_points_fingerprint_converts_season_and_maps_categories() -> None:
    """nbafingerprint_{start_year}.json is keyed by NBA.com's own player id
    (no ESPN crosswalk) - resolved by exact display-name match instead, same
    fail-safe pattern as the per-game NetPoints data. season uses the same
    start-year convention as parse_net_points_player, converted the same way."""
    data = {
        "2544": {
            "season": 2025,
            "displayName": "LeBron James",
            "deanAbbrev": "LAL",
            "games_played": 60,
            "minutes_played": 1989.05,
            "tPoss": 4059.03,
            "average_position": 2.94,
            "offensive_usage": 0.27,
            "assisted_rate": 0.54,
            "2pt_oNetPts": 140.9,
            "2pt_dNetPts": -51.7,
            "2pt_tNetPts": 89.2,
            "turnover_oNetPts": 1.0,
            "turnover_dNetPts": 2.0,
            "turnover_tNetPts": 3.0,
            # height/draftYear/dob deliberately omitted from the fixture -
            # confirmed not kept, real ESPN-sourced bio data already exists
        }
    }
    rows = parse.parse_net_points_fingerprint(data, team_abbr_to_id={"LAL": "13"}, name_to_athlete_id={"LeBron James": "1966"})
    assert len(rows) == 1
    row = rows[0]
    assert row["athlete_id"] == "1966"
    assert row["season"] == 2026
    assert row["team_id"] == "13"
    assert row["games"] == 60
    assert row["minutes"] == 1989.05
    assert row["total_poss"] == 4059.03
    assert row["two_pt_o_net_pts"] == 140.9
    assert row["two_pt_d_net_pts"] == -51.7
    assert row["two_pt_t_net_pts"] == 89.2
    assert row["turnover_o_net_pts"] == 1.0
    assert "height" not in row
    assert "draftYear" not in row
    assert "dob" not in row


def test_parse_net_points_fingerprint_drops_unmatched_and_ambiguous_names() -> None:
    data = {
        "1": {"season": 2025, "displayName": "No Match Player", "2pt_oNetPts": 1.0},
        "2": {"season": 2025, "displayName": "Ambiguous Name", "2pt_oNetPts": 1.0},
    }
    rows = parse.parse_net_points_fingerprint(data, team_abbr_to_id={}, name_to_athlete_id={})
    assert rows == []


def test_parse_net_points_fingerprint_handles_missing_data() -> None:
    assert parse.parse_net_points_fingerprint(None, {}, {}) == []
    assert parse.parse_net_points_fingerprint({}, {}, {}) == []


def test_parse_net_points_team_transposes_pandas_orient_columns_json() -> None:
    """team_nba.json nests each stat block as a JSON string in pandas'
    orient="columns" shape ({"col": {"0": v, "1": v}, ...}), not a plain list
    of row dicts - this has to be transposed before it's usable."""
    team4f = json.dumps(
        {
            "teamId": {"0": "GSW", "1": "BOS"},
            "Side": {"0": "Total", "1": "Total"},
            "team_score": {"0": 118.5, "1": 112.0},
            "FB": {"0": -3.5, "1": 1.2},
            "FG2": {"0": 3.6, "1": -1.0},
            "FG3": {"0": 3.9, "1": 0.5},
            "FT": {"0": -6.4, "1": 0.1},
            "Putback": {"0": -3.2, "1": 0.0},
            "REB": {"0": -3.2, "1": 1.1},
            "TOV": {"0": -3.4, "1": -0.2},
            "Total": {"0": -8.0, "1": 1.7},
            "season": {"0": 2025, "1": 2025},
        }
    )
    data = {"team4f": team4f, "bpi_stats": "{}", "plyr_stats": "{}", "team_stats": "{}"}
    rows = parse.parse_net_points_team(data, team_abbr_to_id={"GS": "9", "BOS": "2"})
    assert len(rows) == 2
    assert rows[0]["team_id"] == "9"
    assert rows[0]["season"] == 2026
    assert rows[0]["side"] == "Total"
    assert rows[0]["avg_team_score"] == 118.5
    assert rows[0]["fast_break"] == -3.5
    assert rows[0]["total"] == -8.0
    assert rows[1]["team_id"] == "2"


def test_the_team_data_rates_and_player_components_are_read_with_the_season_asked() -> None:
    """ESPN Analytics' team data holds two blocks beside the teams' NetPoints,
    in the same columns-orient shape, neither naming its season. The season
    in progress serves the effective field goal percentage and the free-throw
    rate as strings, a finished one as numbers: both are read as floats."""
    data = {
        "team_stats": json.dumps(
            {"tmID": {"0": "SAS", "1": "BOS"}, "tmName": {"0": "SAN", "1": "BOS"}, "ESPN_ABBREV": {"0": "SAS", "1": "BOS"}, "GAMES_PLAYED": {"0": 25, "1": 82}}
            | {"EFG": {"0": "54.18562", "1": 55.5}, "OPP_FTR": {"0": "0.2096", "1": 0.19}, "TOV": {"0": 0.157, "1": None}, "OFF_REB_RATE": {"0": 0.29, "1": 0.3}}
        ),
        "plyr_stats": json.dumps(
            {"PLYR_ID": {"0": 2544, "1": 9}, "DISPLAY_NAME": {"0": "LeBron James", "1": "Alexandre Sarr"}, "TEAM_NAME": {"0": "PHO", "1": "WAS"}, "ESPN_ABBREV": {"0": "PHX", "1": None}}
            | {"GAMES_PLAYED": {"0": 20, "1": 3}, "EFG": {"0": "57.25191", "1": None}, "TNETPTS": {"0": 1.36, "1": -0.5}, "TOV_CREATED": {"0": 1.96, "1": None}, "3PT": {"0": 0.73, "1": 0.1}}
        ),
    }
    teams = {"SA": "24", "BOS": "2", "PHX": "21", "WSH": "27"}
    rates = parse.parse_net_points_team_rates(data, 2027, teams)
    # San Antonio is "SAS" to ESPN Analytics and "SA" to ESPN: its own
    # abbreviation column misses, and NetPoints' one resolves it.
    assert [(row["team_id"], row["season"], row["games"]) for row in rates] == [("24", 2027, 25), ("2", 2027, 82)]
    assert [(row["effective_fg_pct"], row["opp_free_throw_rate"], row["turnover_rate"], row["off_rebound_rate"]) for row in rates] == [(54.18562, 0.2096, 0.157, 0.29), (55.5, 0.19, None, 0.3)]
    assert rates[0]["assist_rate"] is None

    players = parse.parse_net_points_player_components(data, 2027, teams, {"LeBron James": "1966"})
    assert [(row["athlete_id"], row["nba_com_id"], row["display_name"], row["season"], row["team_id"], row["games"]) for row in players] == [
        ("1966", 2544, "LeBron James", 2027, "21", 20),
        (None, 9, "Alexandre Sarr", 2027, "27", 3),
    ]
    assert [(row["effective_fg_pct"], row["total_net_pts"], row["turnover_created_net_pts"], row["three_pt_net_pts"]) for row in players] == [(57.25191, 1.36, 1.96, 0.73), (None, -0.5, None, 0.1)]
    assert parse.parse_net_points_team_rates({}, 2027, teams) == []
    assert parse.parse_net_points_player_components(None, 2027, teams, {}) == []


def test_parse_net_points_team_handles_missing_data() -> None:
    assert parse.parse_net_points_team(None, {}) == []
    assert parse.parse_net_points_team({}, {}) == []


def test_parse_net_points_daily_resolves_via_team_and_date_not_nba_ids() -> None:
    """NetPoints' per-date payload has no ESPN ids anywhere (only NBA.com's
    own plyrID/teamId/gmId) - event_id/season/season_type come entirely from
    matching (team_id, date) against this project's own games table.
    ``plyrID`` is kept on the row (as ``nba_player_id``, ISSUES.md #22), but
    only as a passenger - resolution never reads it."""
    data = {
        "player_box": [
            {"tmName": "NYK", "displayName": "Jalen Brunson", "plyrID": 1628973, "oNetPts": 8.7, "dNetPts": 2.6, "tNetPts": 11.3},
        ],
        "team_box": [
            {"tmName": "NYK", "netPts2s": 1.0, "netPts3s": 2.0, "netPtsShooting": 3.0, "netPtsTurnover": -1.0, "netPtsRebound": 0.5, "netPtsFreethrow": 0.2, "totPoss": 100, "oppPoss": 98},
        ],
    }
    team_abbr_to_id = {"NY": "18"}  # ESPN's real abbreviation for the Knicks is "NY", not "NYK"
    game_index = parse.NetPointsGameIndex([("401585183", 2026, 2, "2026-04-12T23:00Z", "18", "30")])
    name_to_athlete_id = {"Jalen Brunson": "3934672"}

    player_rows, team_rows = parse.parse_net_points_daily(data, "2026-04-12", team_abbr_to_id, game_index, name_to_athlete_id)

    assert player_rows == [
        {
            "event_id": "401585183",
            "season": 2026,
            "season_type": 2,
            "team_id": "18",
            "athlete_id": "3934672",
            "display_name": "Jalen Brunson",
            "nba_player_id": "1628973",
            "o_net_pts": 8.7,
            "d_net_pts": 2.6,
            "t_net_pts": 11.3,
            "o_usage": None,
            "d_usage": None,
            "o_poss": None,
            "d_poss": None,
            "t_poss": None,
            "o_wpa": None,
            "d_wpa": None,
            "t_wpa": None,
        }
    ]
    assert team_rows == [
        {
            "event_id": "401585183",
            "season": 2026,
            "season_type": 2,
            "team_id": "18",
            "net_pts_2pt": 1.0,
            "net_pts_3pt": 2.0,
            "net_pts_shooting": 3.0,
            "net_pts_turnover": -1.0,
            "net_pts_rebound": 0.5,
            "net_pts_freethrow": 0.2,
            "tot_poss": 100,
            "opp_poss": 98,
        }
    ]


def test_parse_net_points_daily_reads_an_evening_tip_as_the_previous_days_file() -> None:
    """ESPN's games.date is UTC and is a day ahead of the US
    Eastern date NetPoints names its files for whenever the tip is after 7pm
    (confirmed live: a real OKC @ NYK game ESPN stores as 2026-03-05T00:00Z is
    filed by NetPoints under 2026-03-04)."""
    data = {"player_box": [{"tmName": "NYK", "displayName": "X", "oNetPts": 1.0}], "team_box": []}
    game_index = parse.NetPointsGameIndex([("1", 2026, 2, "2026-03-05T00:00Z", "18", "25")])  # 7pm Eastern on the 4th
    player_rows, _ = parse.parse_net_points_daily(data, "2026-03-04", {"NY": "18"}, game_index, {"X": "9"})
    assert player_rows[0]["event_id"] == "1"


def test_parse_net_points_daily_picks_the_right_half_of_a_back_to_back() -> None:
    """Confirmed live: New Orleans played the LA Clippers on both 2026-03-19
    and 2026-03-20 (ESPN dates), a real back-to-back against the same
    opponent. Matching NetPoints' 2026-03-19 file on the exact ESPN date
    picks the WRONG, unrelated game - the one played the night before, which
    ESPN stores under 2026-03-19 because it tipped after 7pm Eastern."""
    data = {"player_box": [{"tmName": "NOR", "displayName": "X", "oNetPts": 1.0}], "team_box": []}
    game_index = parse.NetPointsGameIndex(
        [
            ("wrong-earlier-game", 2026, 2, "2026-03-19T00:30Z", "12", "3"),  # 8:30pm Eastern on the 18th
            ("correct-game", 2026, 2, "2026-03-20T00:30Z", "3", "12"),  # 8:30pm Eastern on the 19th
        ]
    )
    player_rows, _ = parse.parse_net_points_daily(data, "2026-03-19", {"NO": "3"}, game_index, {"X": "9"})
    assert player_rows[0]["event_id"] == "correct-game"


def test_parse_net_points_daily_does_not_write_one_game_from_two_dates() -> None:
    """The mirror of the back-to-back above.

    Charlotte played Philadelphia at 7:30pm Eastern on 2025-10-25 (ESPN stores
    it under 2025-10-25, the tip being before 8pm) and Washington at 6pm on
    2025-10-26. Resolving on the UTC date, NetPoints' 2025-10-25 file looks
    at date+1 first and takes the Washington game, and its own 2025-10-26 file
    takes the same one again: 401809964 is written twice with different
    numbers, and the Philadelphia game gets none at all. Confirmed against the
    source's own box score - the 10-25 file gives Ryan Kalkbrenner 14 points,
    which is the Philadelphia game, and the 10-26 file gives him 4."""
    data = {"player_box": [{"tmName": "CHA", "displayName": "X", "oNetPts": 1.0}], "team_box": []}
    game_index = parse.NetPointsGameIndex(
        [
            ("at-philadelphia", 2026, 2, "2025-10-25T23:30Z", "20", "30"),
            ("vs-washington", 2026, 2, "2025-10-26T22:00Z", "27", "30"),
        ]
    )
    first, _ = parse.parse_net_points_daily(data, "2025-10-25", {"CHA": "30"}, game_index, {"X": "9"})
    second, _ = parse.parse_net_points_daily(data, "2025-10-26", {"CHA": "30"}, game_index, {"X": "9"})
    assert (first[0]["event_id"], second[0]["event_id"]) == ("at-philadelphia", "vs-washington")


def test_net_points_game_index_refuses_a_date_holding_two_of_one_teams_games() -> None:
    """A team cannot play twice on one date, so a duplicate key is ESPN's
    clock being wrong rather than a choice to make. The dict this replaced
    kept whichever row it happened to read last."""
    index = parse.NetPointsGameIndex(
        [
            ("a", 2026, 2, "2026-03-19T23:00Z", "3", "12"),
            ("b", 2026, 2, "2026-03-19T13:00Z", "3", "18"),  # a tip time no NBA game has
        ]
    )
    assert index.resolve("3", "2026-03-19") is None
    assert index.resolve("12", "2026-03-19") == ("a", 2026, 2)


def test_net_points_game_index_still_places_a_game_with_a_junk_tip_time() -> None:
    """Four games in late February 2020 are stored hours away from when they
    were played - Detroit at Portland, a 6pm Pacific tip on 2020-02-23, is
    recorded as 2020-02-24T12:00Z. The Eastern date read off that is
    meaningless, so the UTC window the old rule used stays as a fallback: the
    stored DATE is right even where the time is not."""
    index = parse.NetPointsGameIndex([("401161490", 2020, 2, "2020-02-24T12:00Z", "22", "8")])
    assert index.resolve("22", "2020-02-23") == ("401161490", 2020, 2)


def test_net_points_game_index_ignores_a_game_it_cannot_read_a_date_from() -> None:
    index = parse.NetPointsGameIndex([("a", 2026, 2, None, "3", "12"), ("b", 2026, 2, "not a date", "3", "12")])
    assert index.resolve("3", "2026-03-19") is None
    assert index.resolve(None, "2026-03-19") is None


def test_parse_net_points_daily_drops_rows_with_no_matching_local_game() -> None:
    data = {"player_box": [{"tmName": "NYK", "displayName": "X", "oNetPts": 1.0}], "team_box": []}
    player_rows, team_rows = parse.parse_net_points_daily(data, "2026-04-12", {"NY": "18"}, parse.NetPointsGameIndex([]), {"X": "9"})
    assert player_rows == []
    assert team_rows == []


def test_parse_net_points_daily_ambiguous_or_unmatched_name_leaves_athlete_id_none() -> None:
    data = {"player_box": [{"tmName": "NYK", "displayName": "Unknown Player", "oNetPts": 1.0}], "team_box": []}
    game_index = parse.NetPointsGameIndex([("1", 2026, 2, "2026-04-12T23:00Z", "18", "30")])
    player_rows, _ = parse.parse_net_points_daily(data, "2026-04-12", {"NY": "18"}, game_index, {})
    assert player_rows[0]["athlete_id"] is None


def test_parse_net_points_daily_keeps_the_name_when_unmatched() -> None:
    """#22: an unmatched row keeps its name - with none, nothing on it says
    who it was and a query grouping by (event_id, athlete_id) counts every
    unmatched row on a date as a duplicate of every other. The source
    displayName (and NBA.com's own plyrID, where the file carries one)
    survive the drop to athlete_id=None."""
    data = {"player_box": [{"tmName": "NYK", "displayName": "Unknown Player", "plyrID": 42, "oNetPts": 1.0}], "team_box": []}
    game_index = parse.NetPointsGameIndex([("1", 2026, 2, "2026-04-12T23:00Z", "18", "30")])
    player_rows, _ = parse.parse_net_points_daily(data, "2026-04-12", {"NY": "18"}, game_index, {})
    assert player_rows[0]["athlete_id"] is None
    assert player_rows[0]["display_name"] == "Unknown Player"
    assert player_rows[0]["nba_player_id"] == "42"


def test_parse_net_points_daily_keeps_the_matched_name_too() -> None:
    """The name is kept even when the match succeeds, not only on the failure
    path - one schema, not a column that only exists conditionally."""
    data = {"player_box": [{"tmName": "NYK", "displayName": "Jalen Brunson", "oNetPts": 1.0}], "team_box": []}
    game_index = parse.NetPointsGameIndex([("1", 2026, 2, "2026-04-12T23:00Z", "18", "30")])
    player_rows, _ = parse.parse_net_points_daily(data, "2026-04-12", {"NY": "18"}, game_index, {"Jalen Brunson": "3934672"})
    assert player_rows[0]["athlete_id"] == "3934672"
    assert player_rows[0]["display_name"] == "Jalen Brunson"
    assert player_rows[0]["nba_player_id"] is None


def test_parse_net_points_daily_handles_missing_data() -> None:
    assert parse.parse_net_points_daily(None, "2026-04-12", {}, parse.NetPointsGameIndex([]), {}) == ([], [])


def test_net_points_category_normalises_onto_the_season_files_names() -> None:
    """The per-game file and the season file are one taxonomy under two
    spellings. Normalizing here is what lets one skill list drive both tables -
    unmapped, `mid` and `mid_range` are two categories and the per-game plot
    draws an empty spoke where the season plot has mid-range."""
    assert parse.net_points_category("mid") == "mid_range"
    assert parse.net_points_category("fastbreak") == "fast_break"
    assert parse.net_points_category("3ptShooting") == "three_pt_shooting"
    assert parse.net_points_category("badpass") == "bad_pass"
    assert parse.net_points_category("freethrow") == "free_throw"
    assert parse.net_points_category("rim") == "rim"


def test_net_points_category_keeps_a_type_the_season_file_never_had() -> None:
    """Nine action types have no season column - above-the-break threes, bank
    shots, dunks, "grenade", and the dead-ball ones. Snake-cased and kept
    rather than dropped, so a category ESPN adds later arrives under a sane
    name instead of vanishing."""
    assert parse.net_points_category("atb") == "atb"
    assert parse.net_points_category("grenade") == "grenade"
    assert parse.net_points_category("jumpball") == "jumpball"


def test_parse_net_points_daily_players_is_long_and_resolved_like_its_sibling() -> None:
    """One row per player per game per action type, with event_id from
    (team, date) against this project's own games table and athlete_id from an
    exact display-name match - the per-game file carries only NBA.com's ids.

    Note it spells the same fields differently again: `deanAbbrev` where the
    sibling file says `tmName`.
    """
    data = [
        {"gmID": "0022500123", "deanAbbrev": "NYK", "displayName": "Jalen Brunson", "actionType": "mid", "oNetPts": 1.5, "dNetPts": 0.2, "tNetPts": 1.7},
        {"gmID": "0022500123", "deanAbbrev": "NYK", "displayName": "Jalen Brunson", "actionType": "total", "oNetPts": 8.7, "dNetPts": 2.6, "tNetPts": 11.3},
    ]
    rows = parse.parse_net_points_daily_players(
        data,
        "2026-04-12",
        {"NY": "18"},
        parse.NetPointsGameIndex([("401585183", 2026, 2, "2026-04-12T23:00Z", "18", "30")]),
        {"Jalen Brunson": "3934672"},
    )

    assert rows == [
        {
            "event_id": "401585183",
            "season": 2026,
            "season_type": 2,
            "team_id": "18",
            "athlete_id": "3934672",
            "display_name": "Jalen Brunson",
            "category": "mid_range",
            "o_net_pts": 1.5,
            "d_net_pts": 0.2,
            "t_net_pts": 1.7,
        },
        {
            "event_id": "401585183",
            "season": 2026,
            "season_type": 2,
            "team_id": "18",
            "athlete_id": "3934672",
            "display_name": "Jalen Brunson",
            "category": "total",
            "o_net_pts": 8.7,
            "d_net_pts": 2.6,
            "t_net_pts": 11.3,
        },
    ]


def test_parse_net_points_daily_players_keeps_the_name_when_unmatched() -> None:
    """#22 on the sibling parser's own sibling: this file has
    no confirmed NBA.com player-id field, but the displayName survives an
    unmatched row exactly the same way."""
    data = [{"deanAbbrev": "NYK", "displayName": "Unknown Player", "actionType": "rim", "oNetPts": 2.0}]
    rows = parse.parse_net_points_daily_players(data, "2026-04-12", {"NY": "18"}, parse.NetPointsGameIndex([("401585183", 2026, 2, "2026-04-12T23:00Z", "18", "30")]), {})
    assert rows[0]["athlete_id"] is None
    assert rows[0]["display_name"] == "Unknown Player"


def test_parse_net_points_daily_players_drops_rows_it_cannot_place_in_a_game() -> None:
    """Same fail-safe as the sibling parser: a row that resolves to no local
    game is dropped rather than written with a null event_id, and an unmatched
    NAME is kept with a null athlete_id rather than guessed - the game is what
    the row is about, the player is one of its columns."""
    data = [
        {"deanAbbrev": "XXX", "displayName": "Nobody", "actionType": "rim", "oNetPts": 1.0},
        {"deanAbbrev": "NYK", "displayName": "Unknown Player", "actionType": "rim", "oNetPts": 2.0},
    ]
    rows = parse.parse_net_points_daily_players(data, "2026-04-12", {"NY": "18"}, parse.NetPointsGameIndex([("401585183", 2026, 2, "2026-04-12T23:00Z", "18", "30")]), {})

    assert [(r["team_id"], r["athlete_id"], r["o_net_pts"]) for r in rows] == [("18", None, 2.0)]


def test_parse_net_points_daily_players_ignores_a_row_with_no_action_type() -> None:
    rows = parse.parse_net_points_daily_players(
        [{"deanAbbrev": "NYK", "displayName": "Jalen Brunson", "oNetPts": 1.0}],
        "2026-04-12",
        {"NY": "18"},
        parse.NetPointsGameIndex([("401585183", 2026, 2, "2026-04-12T23:00Z", "18", "30")]),
        {"Jalen Brunson": "3934672"},
    )

    assert rows == []


def test_fold_name_removes_diacritics_and_nothing_else() -> None:
    """NetPoints' 2026 files accent names ESPN's `players` does not, and that
    is the ONLY difference the fold is allowed to bridge. Case, punctuation and
    whitespace are left alone deliberately: every one of this project's worst
    bugs is a name rule that admitted one case too many."""
    assert parse.fold_name("Nikola Jokić") == "Nikola Jokic"
    assert parse.fold_name("Kristaps Porziņģis") == "Kristaps Porzingis"
    assert parse.fold_name("Pacôme Dadiet") == "Pacome Dadiet"
    assert parse.fold_name("Nikola Jokic") == "Nikola Jokic"
    # Not case, not punctuation, not whitespace.
    assert parse.fold_name("nikola jokic") == "nikola jokic"
    assert parse.fold_name("Shaquille O'Neal") == "Shaquille O'Neal"
    assert parse.fold_name("Karl-Anthony Towns") == "Karl-Anthony Towns"
    assert parse.fold_name("  Luka Doncic  ") == "  Luka Doncic  "


def test_resolve_athlete_id_prefers_the_exact_spelling_over_a_folded_one() -> None:
    """Two players whose names differ only by an accent are two people. The
    exact key always wins, so a player actually named the un-accented form
    keeps his own id rather than being shadowed by the fold."""
    names = {"Nikola Jokic": "1", "Nikola Jokić": "2"}
    assert parse.resolve_athlete_id(names, "Nikola Jokic") == "1"
    assert parse.resolve_athlete_id(names, "Nikola Jokić") == "2"


def test_resolve_athlete_id_falls_back_to_the_folded_spelling() -> None:
    """The live case: ESPN holds `Nikola Jokic`, NetPoints' 2026 file says
    `Nikola Jokić`, and matching exactly cost him all 71 of his 2026 rows."""
    names = {"Nikola Jokic": "3112335"}
    assert parse.resolve_athlete_id(names, "Nikola Jokić") == "3112335"
    assert parse.resolve_athlete_id(names, "Nikola Jokic") == "3112335"


def test_resolve_athlete_id_still_refuses_a_name_it_does_not_know() -> None:
    """An unmatched name keeps a NULL id beside the source spelling it came
    with, which is what makes the gap diagnosable (#22). Folding must not turn
    "no match" into a guess: `Jimmy Butler` is a suffix mismatch against ESPN's
    `Jimmy Butler III`, a different problem, and it stays unresolved here."""
    names = {"Jimmy Butler III": "6430", "Nikola Jokic": "3112335"}
    assert parse.resolve_athlete_id(names, "Jimmy Butler") is None
    assert parse.resolve_athlete_id(names, "Cui Yongxi") is None
    assert parse.resolve_athlete_id(names, None) is None
    assert parse.resolve_athlete_id(names, "") is None


def test_match_key_bridges_the_four_measured_spelling_differences() -> None:
    """Each step is a difference measured between NetPoints' spelling and
    ESPN's, not a guess about what might differ."""
    assert parse.match_key("Nikola Jokić") == "Nikola Jokic"
    assert parse.match_key("Rondae Hollis-Jefferson") == "Rondae Hollis Jefferson"
    assert parse.match_key("Nene ") == "Nene"
    assert parse.match_key("Jimmy Butler III") == "Jimmy Butler"
    assert parse.match_key("Billy Garrett Jr.") == "Billy Garrett"
    assert parse.match_key("Darius Brown II") == "Darius Brown"


def test_match_key_leaves_a_different_name_different() -> None:
    """The 350 rows this deliberately does NOT reach. A short or formal first
    name, a nickname, a middle name and a reversed order are different NAMES,
    and bridging them needs a curated list rather than a rule - the conclusion
    `query/entities.py` already reached with PLAYER_NICKNAMES."""
    assert parse.match_key("Alexandre Sarr") != parse.match_key("Alex Sarr")
    assert parse.match_key("Carlton Carrington") != parse.match_key("Bub Carrington")
    assert parse.match_key("Omari Spellman") != parse.match_key("Omari Rasulala Spellman")
    assert parse.match_key("Cui Yongxi") != parse.match_key("Yongxi Cui")
    # A suffix that is really part of a surname is not a suffix.
    assert parse.match_key("Vince Carter") == "Vince Carter"


def test_a_generational_suffix_is_only_stripped_from_the_end() -> None:
    """ "V" and "II" are tokens that are never a surname, which is why the set
    is closed - but they still only count as a suffix in final position.

    The anchor is what stops a middle initial being eaten: without it
    `Robert V Williams` reduces to `Robert Williams`, who is a different and
    very real player."""
    assert parse.match_key("Jaren Jackson Jr.") == "Jaren Jackson"
    assert parse.match_key("Sr. Smith") == "Sr. Smith"
    assert parse.match_key("Iv Jones") == "Iv Jones"
    assert parse.match_key("Robert V Williams") == "Robert V Williams"
    assert parse.match_key("Michael II Jordan") == "Michael II Jordan"


def test_resolve_athlete_id_uses_the_reduced_key_as_a_fallback() -> None:
    """The live case: ESPN says `Jimmy Butler III`, NetPoints says
    `Jimmy Butler`, and that was 498 unmatched rows - his whole per-game
    record."""
    names = {"Jimmy Butler III": "6430", parse.match_key("Jimmy Butler III"): "6430"}
    assert parse.resolve_athlete_id(names, "Jimmy Butler") == "6430"
    assert parse.resolve_athlete_id(names, "Jimmy Butler III") == "6430"


def test_an_exact_name_is_never_answered_with_someone_elses_id() -> None:
    """The guard that makes widening the fallback safe. ESPN holds both
    `Gary Payton` and `Gary Payton II` - father and son - so the reduced key
    is ambiguous and must not be built; the father keeps his exact entry and
    is never answered with his son's id."""
    names = {"Gary Payton": "640", "Gary Payton II": "3134903"}
    assert parse.resolve_athlete_id(names, "Gary Payton") == "640"
    assert parse.resolve_athlete_id(names, "Gary Payton II") == "3134903"
