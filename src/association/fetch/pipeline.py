"""Orchestrates the fetch: seasons -> teams -> games -> players, with
existence-check resumability at every unit of work, plus a coarser O(1)
completion marker per (season, season_type) so a fully-fetched, finished
scope never has to re-derive its own completeness on a later run.
"""

from __future__ import annotations

import logging
import threading
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC
from datetime import date as _date
from datetime import datetime as _datetime
from datetime import timedelta as _timedelta
from pathlib import Path
from typing import Any, Protocol, TypeVar

import pyarrow as pa
import pyarrow.dataset as ds
import pyarrow.parquet as pq
from curl_cffi import requests as cf_requests
from tqdm import tqdm

from association.nba.season import current_season, today

from . import endpoints, parse, storage, transactions
from .client import Fetched
from .netpoints_client import NetPointsDailyClient

log: logging.Logger = logging.getLogger("association.fetch.pipeline")
# ESPN's season-type code for the playoffs. Defined here rather than imported
# from association.nba.coverage, which also holds it: `fetch` depends on nothing in
# the query layer today (only `season` and `net_points_categories`), and this
# is the source's own wire code - the same 3 the CLI passes in --season-types
# and _run_season_type takes as a parameter - not a coverage policy.
POSTSEASON = 3

T = TypeVar("T")

NET_POINTS_FIRST_SEASON = 2019
"""Earliest season espnanalytics.com's NetPoints covers (the 2018-19 season).

Anything older is not missing data to be fetched later - it does not exist, and
the bucket answers 403 for it. Used to decide whether a pull needs the NetPoints
files at all.

.. versionadded:: 1.5.0
"""

NET_POINTS_DAILY_SETTLE_DAYS = 3
"""How many days back a date's per-game NetPoints are read whole, whatever version is held.

A date's rows resolve only against games already on disk, and the object's
version says nothing about those: a pull that read a date before its games
were fetched wrote nothing for them (the afternoon of 2026-12-13, that
night's six games) and would find the object unchanged ever after. A recent
date is therefore read again in full, so games that arrive within these days
get their rows.

.. versionadded:: 7.0.0
"""

NET_POINTS_TEAM_FIRST_SEASON = 2020
"""Earliest season ESPN Analytics serves team NetPoints for (2019-20).

Its team endpoint answers 400 for the season before, where the player file
holds 2018-19: a request below this cannot succeed.

.. versionadded:: 7.0.0
"""


class JsonFetcher(Protocol):
    """What the pipeline needs from an HTTP client: two methods.

    Declared structurally rather than as :class:`~association.fetch.client.ESPNClient`
    because that is the honest dependency - the pipeline never touches
    throttling, retries or TLS impersonation - and because a test double should
    not have to inherit a network client to stand in for one.
    """

    def get_json(self, url: str, params: dict[str, Any] | None = None) -> Any:
        """Fetch and decode one JSON document."""
        ...

    def get_collection(self, url: str, params: dict[str, Any] | None = None) -> list[Any]:
        """Every item of a paged collection, not just its first page."""
        ...

    def get_json_if_changed(self, url: str, version: str | None) -> Fetched | None:
        """One JSON document with the version served, or None where ``version`` is still current."""
        ...


class DailyNetPointsFetcher(Protocol):
    """What the pipeline needs from the per-game NetPoints client."""

    def get_daily(self, date: str, season_folder: int, version: str | None = None) -> Fetched | None:
        """One date's NetPoints with the version served, or None where ``version`` is still current."""
        ...

    def get_daily_players(self, date: str, season_folder: int, version: str | None = None) -> Fetched | None:
        """One date's per-player, per-action-type NetPoints, as :meth:`get_daily` returns its file."""
        ...


def _match_key_aliases(by_name: dict[str, set[str]]) -> dict[str, str]:
    """Extra keys for the name map, under :func:`association.fetch.parse.match_key`'s
    reduced spelling.

    NetPoints and ESPN write the same player differently in four measured ways
    (see ``match_key``), and this is what lets the reduced spelling reach an id.
    Two guards, and both are load-bearing rather than defensive:

    - **a key more than one athlete id can reach is refused.** Removing a
      generational suffix collides fathers with sons - ESPN holds both ``Gary
      Payton`` and ``Gary Payton II``, ``Tim Hardaway`` and ``Tim Hardaway
      Jr.``, ``Jabari Smith`` and ``Jabari Smith Jr.`` - and 31 keys collide in
      all, the rest being the names two different people share outright (#21).
      Those resolve only by their exact spelling, which is the honest answer:
      nothing on a NetPoints row says which of the two it is.
    - **a key that is already somebody's real name is left alone**, which
      keeps the map to the 116 aliases that add something over 3,038 that
      mostly would not. Measured, this guard is about size rather than
      safety: of the 2,922 keys it drops, **zero** would have disagreed with
      the exact entry they duplicate, because a name reducing to itself puts
      its own ids in that key and any second name reducing to it trips the
      guard above. Nothing is lost by dropping them - where the reduced form
      IS a real name the ordinary exact entry answers it, which is how
      ``Rondae Hollis-Jefferson`` reaches ESPN's ``Rondae Hollis Jefferson``.

    Measured over the live warehouse: 710 of the 1,060 unmatched per-game rows
    resolve through this, every one to the right player, checked by name.

    .. versionadded:: 4.2.0
    """
    by_key: dict[str, set[str]] = {}
    for name, ids in by_name.items():
        by_key.setdefault(parse.match_key(name), set()).update(ids)
    return {key: next(iter(ids)) for key, ids in by_key.items() if len(ids) == 1 and key not in by_name}


class Pipeline:
    """Drives a full fetch: teams, schedules, games, players, aggregates.

    Every step is checkpointed through :mod:`association.fetch.storage`, so a run
    resumes where the last one stopped and interrupting is safe. ``force``
    ignores those checkpoints.
    """

    def __init__(
        self,
        client: JsonFetcher | None,
        data_dir: Path,
        include_pbp: bool = False,
        include_net_points_daily: bool = False,
        force: bool = False,
        workers: int = 1,
    ):
        # client may be None for local-only use (e.g. `data check --offline`,
        # which never calls a network-touching method like event_ids_for).
        self.client = client
        self.root: Path = Path(data_dir)
        self.include_pbp = include_pbp
        self.include_net_points_daily = include_net_points_daily
        self.force = force
        self.workers: int = max(1, workers)
        self.glossary: dict[str, dict[str, Any]] = {}
        self._net_points_daily_client: DailyNetPointsFetcher | None = None
        # Guards `written` and `glossary`, both of which every worker mutates.
        # set.add is atomic under the GIL; the glossary's read-modify-write is
        # not, and one lock for both is simpler than reasoning about which is.
        self._state_lock = threading.Lock()
        self.written: set[str] = set()
        #: Each scheduled game's tip time as its team's schedule stated it on this pull (:meth:`event_ids_for`), by game id.
        self._tips: dict[str, str] = {}
        """Warehouse tables this run actually wrote a Parquet file for.

        The warehouse is rebuilt per table from the whole Parquet tree, which
        for this dataset means rescanning 126,000 files and several minutes -
        so a run that fetched nothing must be able to say so and skip it. Every
        write goes through :meth:`_write_rows`, which records the table here,
        rather than calling ``storage`` directly.
        """

    @property
    def _live_client(self) -> JsonFetcher:
        """Every network-touching method goes through this instead of self.client
        directly - a clear error beats an AttributeError if a Pipeline built for
        local-only use (client=None) ever has a network method called on it."""
        if self.client is None:
            raise RuntimeError("This Pipeline has no HTTP client (constructed for local-only use) - can't make network requests.")
        return self.client

    def _p(self, *parts: str | int) -> Path:
        return self.root.joinpath(*[str(p) for p in parts])

    def _exists(self, path: Path) -> bool:
        return storage.exists(path) and not self.force

    def _write_rows(self, path: Path, rows: list[dict[str, Any]]) -> None:
        """Write rows and record which table they belong to.

        The table name is the first path component under the root, which is how
        the Parquet tree is laid out and how warehouse.build globs it - deriving
        it here rather than passing it in means a new fetch method cannot forget
        to declare what it wrote, and a stale warehouse is invisible until
        someone queries it and gets an old answer.
        """
        if not rows:
            # storage.write_rows writes nothing for an empty list, so recording
            # the table would schedule a rebuild for a file that never appeared.
            return
        storage.write_rows(path, rows)
        with self._state_lock:
            self.written.add(path.relative_to(self.root).parts[0])

    def _write_rows_if_changed(self, path: Path, rows: list[dict[str, Any]]) -> None:
        """Write rows unless the file already holds exactly them.

        For a source asked again because it may have rewritten what it
        published (the NetPoints files): a refetch that found the same rows
        writes nothing and records nothing in ``written``, so it reloads
        nothing.
        """
        if not storage.holds_rows(path, rows):
            self._write_rows(path, rows)

    @staticmethod
    def _held_version(*markers: Path) -> str | None:
        """The one source version every marker was completed with, or None where they differ or one holds none."""
        versions = {storage.completed_version(marker) for marker in markers}
        return versions.pop() if len(versions) == 1 else None

    def _write_row(self, path: Path, row: dict[str, Any]) -> None:
        """One-record counterpart to :meth:`_write_rows`."""
        self._write_rows(path, [row])

    def _add_glossary(self, rows: list[dict]) -> None:
        with self._state_lock:
            for r in rows:
                key = r.get("stat_key")
                if key and key not in self.glossary:
                    self.glossary[key] = r

    def _map(self, work: Callable[[T], None], items: list[T], desc: str, leave: bool = True) -> None:
        """Run `work` over `items`, with `self.workers` of them in flight.

        Serial when workers == 1, down to the same loop this replaced - the
        common path stays free of a pool, and so does every test.

        Requests here are latency-bound, not bandwidth- or CPU-bound: profiling
        a live pull put 96% of the main thread inside one curl call, at 2.4
        requests/second against a `--rate-limit` of 10 that never once had to
        sleep. The work is I/O under the GIL, so threads are the right tool and
        the rate limiter (shared, in ESPNClient) still bounds what ESPN sees.

        An exception from any item propagates, as it did serially, after the
        pool is torn down.
        """
        if self.workers == 1 or len(items) < 2:
            for item in tqdm(items, desc=desc, leave=leave):
                work(item)
            return
        with ThreadPoolExecutor(max_workers=self.workers, thread_name_prefix="fetch") as pool:
            # map, not submit+as_completed: it re-raises the first exception in
            # submission order, which keeps "the first failure aborts the pull"
            # true regardless of how the work interleaves.
            for _ in tqdm(pool.map(work, items), total=len(items), desc=desc, leave=leave):
                pass

    # ---------------- teams ----------------
    def fetch_teams(self) -> None:
        """Fetch the team list - the root of everything else, since schedules and
        ids are keyed off it."""
        path = self._p("teams", "teams.parquet")
        if self._exists(path):
            return
        data = self._live_client.get_json(endpoints.teams_url(), params={"limit": 50})
        rows = parse.parse_teams(data)
        self._write_rows(path, rows)

    def team_ids(self) -> list[str]:
        """Every team id, read back from the teams file on disk."""
        path = self._p("teams", "teams.parquet")
        if not storage.exists(path):
            self.fetch_teams()
        if not storage.exists(path):
            return []
        table = pq_read(path, columns=["team_id"])
        return [str(v) for v in table.column("team_id").to_pylist()]

    def team_abbr_to_id(self) -> dict[str, str]:
        """Abbreviation to team id, for sources that identify teams by abbreviation."""
        path = self._p("teams", "teams.parquet")
        if not storage.exists(path):
            self.fetch_teams()
        if not storage.exists(path):
            return {}
        table = pq_read(path, columns=["team_id", "abbreviation"])
        return {str(abbr): str(team_id) for team_id, abbr in zip(table.column("team_id").to_pylist(), table.column("abbreviation").to_pylist(), strict=True)}

    # ---------------- schedule -> event ids ----------------
    #: How far past a postseason's last known game the scoreboard is scanned.
    #:
    #: ESPN's team schedules stop early for two seasons, and the games they
    #: drop are the ones that decide the title: the 2000 postseason ends on
    #: 2000-06-01, losing the whole LAL-IND Final, and 2001's ends on
    #: 2001-05-28. Both needed 18 more days. Every healthy postseason on record
    #: ends between day-of-year 160 and 177 (the 2020 and 2021 bubbles run
    #: later, never earlier), so four weeks clears the longest real gap with
    #: margin and still terminates.
    #:
    #: .. versionadded:: 2.2.0
    POSTSEASON_SCAN_DAYS = 28

    def event_ids_for(self, season: int, season_type: int, team_ids: list[str]) -> list[str]:
        """Every game id in a season, gathered from each team's schedule and
        deduplicated - each game appears on two schedules.

        Schedules only. A postseason is extended from the scoreboard in a
        second pass, in :meth:`_run_season_type`, because that scan needs a
        date to start from and this method runs before any game is fetched.
        """
        ids: set[str] = set()
        for team_id in tqdm(team_ids, desc=f"{season} type={season_type} team schedules (the game list, no table)", leave=False):
            data = self._live_client.get_json(
                endpoints.team_schedule_url(team_id),
                params={"season": season, "seasontype": season_type},
            )
            ids.update(parse.parse_schedule_event_ids(data))
            self._tips.update(parse.parse_schedule_tips(data))
        return sorted(ids, key=int)

    def _scoreboard_event_ids(self, season: int, known: set[str]) -> set[str]:
        """Postseason ids the schedules missed, read off the daily scoreboard.

        Scanned forward from the last game already on disk, because that is
        exactly where the fault is: ESPN's schedules do not end early in the
        middle, they stop at a real game and omit everything after it.

        **Called after the season's schedule games are fetched, never before.**
        The anchor is a date, and on a clean tree the only dates are the ones
        the fetch just wrote. Running this from ``event_ids_for`` - which
        happens first - measured 70 discovered ids for 2000 and **none** of the
        six Finals games, while the same scan anchored at 2000-06-01 finds all
        six. A season with nothing on disk yet scans nothing.

        Only ids whose own ``season`` block matches this postseason are kept.
        The response's ``leagues[].season`` says ``type: 2`` even on a June
        playoff date, so filing by the league's would store a Finals game as a
        regular-season one (see
        :func:`association.fetch.parse.parse_scoreboard_events`).

        Costs one request per date, and finds nothing on a healthy season -
        measured against 2024, where the scoreboard and the schedules agree on
        all 82 games. That is the price of a fresh pull of 2000 producing the
        Final by itself rather than needing a one-off script.

        .. versionadded:: 2.2.0
        """
        last = self._last_game_date(season, POSTSEASON)
        if last is None:
            return set()
        found: set[str] = set()
        dates = [last + _timedelta(days=offset) for offset in range(1, self.POSTSEASON_SCAN_DAYS + 1)]
        for day in tqdm(dates, desc=f"{season} postseason scoreboard", leave=False):
            data = self._live_client.get_json(endpoints.scoreboard_url(), params={"dates": day.strftime("%Y%m%d")})
            for event_id, year, event_season_type in parse.parse_scoreboard_events(data):
                if year == season and event_season_type == POSTSEASON and event_id not in known:
                    found.add(event_id)
        if found:
            log.info("scoreboard found %d %s postseason game(s) no schedule lists", len(found), season)
        return found

    def _last_game_date(self, season: int, season_type: int) -> _date | None:
        """The latest stored game date for a scope, or None when it has none.

        Read from the Parquet already on disk rather than from the schedules
        just fetched: a re-run that skipped every download still has to know
        where to start scanning.
        """
        games_dir = self._p("games", f"season={season}", f"season_type={season_type}")
        if not games_dir.exists():
            return None
        latest: _date | None = None
        for path in games_dir.glob("*.parquet"):
            table = pq_read(path, columns=["date"])
            for value in table.column("date").to_pylist():
                if not value:
                    continue
                try:
                    day = _date.fromisoformat(str(value)[:10])
                except ValueError:
                    continue
                if latest is None or day > latest:
                    latest = day
        return latest

    # ---------------- games / box scores ----------------
    def fetch_game(self, event_id: str, season: int, season_type: int) -> None:
        """Fetch one game's summary and write every table it yields: box scores,
        and play-by-play derivatives when ``include_pbp`` is set."""
        game_path = self._p("games", f"season={season}", f"season_type={season_type}", f"event_{event_id}.parquet")
        resolved_marker = self._resolved_marker(season, season_type, event_id)
        if (self._exists(game_path) or storage.is_complete(resolved_marker)) and not self.force:
            return

        data = self._live_client.get_json(endpoints.summary_url(), params={"event": event_id})
        parsed = parse.parse_game_summary(data, season, season_type)
        game_row = parsed["game"]
        if game_row is None:
            # Missing/malformed response - don't checkpoint, retry next run.
            return
        if not game_row.get("status_completed"):
            if game_row.get("status_state") == "post":
                # Terminally resolved but never played (postponed/canceled/forfeited) -
                # there's no box score to store, but it's settled, not pending. Mark it
                # so we stop re-fetching this event every run and so the season-level
                # completion check (which compares against ESPN's full schedule count)
                # can still close out.
                storage.mark_complete(resolved_marker)
            # else: still pending (future/in-progress) - don't checkpoint, retry next run.
            return

        self._write_row(game_path, game_row)
        self._write_rows(
            self._p(
                "player_box_stats",
                f"season={season}",
                f"season_type={season_type}",
                f"event_{event_id}.parquet",
            ),
            parsed["player_box"],
        )
        self._write_rows(
            self._p("team_box_stats", f"season={season}", f"season_type={season_type}", f"event_{event_id}.parquet"),
            parsed["team_box"],
        )
        if self.include_pbp:
            self._write_rows(
                self._p("plays", f"season={season}", f"season_type={season_type}", f"event_{event_id}.parquet"),
                parsed["plays"],
            )
            self._write_rows(
                self._p("shot_chart", f"season={season}", f"season_type={season_type}", f"event_{event_id}.parquet"),
                parsed["shot_chart"],
            )
            self._write_rows(
                self._p(
                    "win_probability",
                    f"season={season}",
                    f"season_type={season_type}",
                    f"event_{event_id}.parquet",
                ),
                parsed["win_probability"],
            )
        self._add_glossary(parsed["glossary"])
        for athlete_id, bio in parsed["players_seen"].items():
            self._cache_player_bio(athlete_id, bio)

    def _game_tables(self) -> str:
        """The tables one game's summary writes, for a progress bar's label."""
        tables = ["games", "player_box_stats", "team_box_stats"]
        if self.include_pbp:
            tables += ["plays", "shot_chart", "win_probability"]
        return ", ".join(tables)

    def _games_to_ask(self, event_ids: list[str], season: int, season_type: int) -> list[str]:
        """The scheduled games a pull has to ask ESPN for, saying how many it does not.

        A schedule lists every game of the season, played or not: a game on
        disk, or one settled as never played, costs no request
        (:meth:`fetch_game` skips it the same way), and neither does a game the
        schedule dates after now (:meth:`_tips_later`): asking for it cost a
        request per pull, some 800 of them early in a season, to learn it had
        not been played. Under ``--force`` every game is asked for.
        """
        if self.force:
            log.info("%s type %s: %d scheduled games, all asked again (--force), one summary request each -> %s", season, season_type, len(event_ids), self._game_tables())
            return event_ids
        games_dir = self._p("games", f"season={season}", f"season_type={season_type}")
        held = {e for e in event_ids if storage.exists(games_dir / f"event_{e}.parquet") or storage.is_complete(self._resolved_marker(season, season_type, e))}
        ahead = {e for e in set(event_ids) - held if self._tips_later(e)}
        to_ask = [e for e in event_ids if e not in held and e not in ahead]
        log.info(
            "%s type %s: %d scheduled games - %d on disk or settled and %d not yet tipped (no request), %d to ask, one summary request each -> %s",
            season,
            season_type,
            len(event_ids),
            len(held),
            len(ahead),
            len(to_ask),
            self._game_tables(),
        )
        return to_ask

    def _tips_later(self, event_id: str) -> bool:
        """Whether the schedule dates this game after now: it has no summary to ask for yet.

        Read from the tip time the schedule itself states, fetched on this
        same pull, so a game moved earlier is seen as moved. A game with no
        stamp, or one nothing here can read, is asked for as before; so is a
        game that has tipped and not finished, which writes nothing.
        """
        stamp = self._tips.get(event_id)
        if not stamp:
            return False
        try:
            tip = _datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        except ValueError:
            return False
        if tip.tzinfo is None:
            tip = tip.replace(tzinfo=UTC)
        return tip > _datetime.now(UTC)

    def _cache_player_bio(self, athlete_id: str, bio: dict) -> None:
        path = self._p("players", f"athlete_{athlete_id}.parquet")
        if storage.exists(path):
            return
        self._write_row(path, bio)

    def _resolved_marker(self, season: int, season_type: int, event_id: str) -> Path:
        return self._p("_resolved", f"season={season}", f"season_type={season_type}", f"event_{event_id}.marker")

    def _resolved_event_count(self, season: int, season_type: int) -> int:
        # Directory listings only - no file content reads. Cheap even for a
        # season with 1000+ small per-game files. Counts both games that were
        # actually played (games/*.parquet) and ones ESPN settled as never
        # happening (postponed/canceled - _resolved/*.marker), since both are
        # "nothing left to do here", just with different outcomes.
        games_dir = self._p("games", f"season={season}", f"season_type={season_type}")
        resolved_dir = self._p("_resolved", f"season={season}", f"season_type={season_type}")
        count = sum(1 for _ in games_dir.glob("*.parquet")) if games_dir.exists() else 0
        count += sum(1 for _ in resolved_dir.glob("*.marker")) if resolved_dir.exists() else 0
        return count

    # ---------------- player season stats ----------------
    def athlete_ids_for(self, season: int, season_type: int) -> list[str]:
        """Every player who appeared in a season, taken from the box scores already
        fetched rather than from a roster endpoint."""
        path = self._p("player_box_stats", f"season={season}", f"season_type={season_type}")
        if not path.exists():
            return []
        dataset = ds.dataset(str(path), format="parquet")
        table = dataset.to_table(columns=["athlete_id"])
        ids = {str(v) for v in table.column("athlete_id").to_pylist() if v is not None}
        return sorted(ids, key=int)

    def fetch_player_season_stats(self, athlete_id: str, season_type: int, force_refresh: bool = False) -> None:
        """One file covers this player's WHOLE career for a season_type (ESPN's
        endpoint isn't scoped to a single season), so re-fetching it during an
        in-progress season (force_refresh=True, from _run_season_type below)
        naturally picks up that season's latest numbers along with everything
        else - no separate per-season key needed.

        .. versionchanged:: 2.2.0
           A season line the career endpoint serves with no totals is repaired
           from the per-season endpoint before the file is written.
        """
        path = self._p("player_season_stats", f"athlete_{athlete_id}_type_{season_type}.parquet")
        if storage.exists(path) and not self.force and not force_refresh:
            return
        data = self._live_client.get_json(endpoints.player_career_stats_url(athlete_id), params={"seasontype": season_type})
        rows, glossary = parse.parse_player_career_stats(data, athlete_id, season_type)
        self._add_glossary(glossary)
        self._repair_season_totals(rows, athlete_id, season_type)
        self._write_rows(path, rows)

    def _repair_season_totals(self, rows: list[dict[str, Any]], athlete_id: str, season_type: int) -> None:
        """Fetch the totals ESPN's career endpoint left off a season line.

        That endpoint sometimes answers with only its ``averages`` category, and
        even a complete answer omits a line that scored nothing - so a real
        season arrives with `avgPoints` 15.0 beside a NULL `points`, and every
        sum over it is silently short. Measured across the warehouse: 246 such
        lines, 53 whole career files served averages-only, and the remaining 62
        NULL lines are 55 zero-scoring ones and 7 traded-player combined rows.

        The repair runs BEFORE the file is written, so it costs nothing on a
        re-run that skips the file, and a pull that fetches nothing fetches
        nothing here either. It is charged per (season) needing one, not per
        row: the endpoint has no team dimension, so a traded player's four
        broken rows are one request. Measured against the whole warehouse, 110
        requests repair all 246 lines.

        Best effort by design. ESPN answers 404 for a season it has nothing
        for, which :meth:`ESPNClient.get_json` returns as None, and a line that
        cannot be matched on games played is left NULL rather than filled with
        a figure that belongs to a different scope.
        """
        for season in parse.seasons_missing_totals(rows):
            data = self._live_client.get_json(endpoints.player_season_totals_url(season, season_type, athlete_id))
            totals, glossary = parse.parse_player_season_totals(data)
            if not totals:
                continue
            self._add_glossary(glossary)
            parse.fill_missing_season_totals(rows, season, totals)

    # ---------------- team season stats ----------------
    def fetch_team_season_stats(self, season: int, season_type: int, team_id: str, force_refresh: bool = False) -> None:
        """One team's season aggregate. ``force_refresh`` re-fetches even when the
        file exists, which is how an in-progress season stays current."""
        if season_type == 1:
            # ESPN has no team season stats for preseason - confirmed live: the
            # endpoint returns no data for every team/season checked. There's
            # never a resulting file to skip against on resumability grounds
            # alone, so without this guard every run re-hits the network for
            # nothing. Skip before the request, not after.
            return
        path = self._p("team_season_stats", f"season={season}", f"season_type={season_type}", f"team_{team_id}.parquet")
        if storage.exists(path) and not self.force and not force_refresh:
            return
        data = self._live_client.get_json(endpoints.team_season_stats_url(season, season_type, team_id))
        row, glossary = parse.parse_team_season_stats(data, season, season_type, team_id)
        self._add_glossary(glossary)
        if row:
            self._write_row(path, row)

    # ---------------- standings ----------------
    def fetch_standings(self, season: int) -> None:
        """Standings change daily while a season is in progress - re-fetch (one
        cheap request, all 30 teams in one call) every run for the current
        season rather than freezing it after the first pull. A season that's
        already over keeps its resumability skip as before. This can keep
        re-fetching a season that's technically finished but hasn't rolled
        over to the next one yet (this project's season-ends convention holds
        a season "current" through the following off-season, until October) -
        harmless, since it's a single request either way."""
        path = self._p("standings", f"season={season}", "standings.parquet")
        if storage.exists(path) and not self.force and season < current_season():
            return
        data = self._live_client.get_json(endpoints.standings_url(), params={"season": season})
        rows, glossary = parse.parse_standings(data, season)
        self._add_glossary(glossary)
        self._write_rows(path, rows)

    # ---------------- team alignment (conference/division) ----------------
    def fetch_team_alignment(self, season: int) -> None:
        """Each team's conference and division for ``season`` - a second,
        separate request to the same standings endpoint as ``fetch_standings``
        above, at ``&level=3`` so the response nests a division level the
        default request does not carry (see ``parse.parse_team_alignment`` for
        what was probed live to confirm that, and why the two reads are kept
        apart rather than folded into one request).

        Same freshness reasoning as ``fetch_standings``: alignment does not
        move mid-season, but it can move between seasons (the 2004-05
        realignment), so a season still in progress is re-fetched every run
        the same way its record is, and a finished one keeps its resumability
        skip."""
        path = self._p("team_alignment", f"season={season}", "team_alignment.parquet")
        if storage.exists(path) and not self.force and season < current_season():
            return
        data = self._live_client.get_json(endpoints.standings_url(), params={"season": season, "level": 3})
        rows = parse.parse_team_alignment(data, season)
        self._write_rows(path, rows)

    # ---------------- power index (BPI) ----------------
    def fetch_power_index(self, season: int) -> None:
        """Same reasoning as fetch_standings above - BPI/projected wins shift
        every game of an in-progress season."""
        path = self._p("team_power_index", f"season={season}", "power_index.parquet")
        if storage.exists(path) and not self.force and season < current_season():
            return
        # A collection, not a single resource: ESPN pages it at 25 and holds up
        # to 90 rows a season (30 teams x preseason/regular/postseason/play-in
        # snapshots). Reading one page stored 25 and dropped the rest, which
        # `team_outlook` then reported as ESPN having no snapshot for most teams.
        items = self._live_client.get_collection(endpoints.power_index_url(season))
        rows, glossary = parse.parse_power_index(items)
        self._add_glossary(glossary)
        self._write_rows(path, rows)

    # ---------------- transactions ----------------
    def fetch_transactions(self, seasons: list[int]) -> None:
        """The transactions of every calendar year the seasons fall in, one request a year.

        A year is a growing file with no version to ask by (no ``ETag``): each
        pull reads it whole and writes it only where it changed, until
        ``TRANSACTIONS_SETTLE_DAYS`` after it ends. It is marked complete by
        the first read after that and never asked for again without ``force``.
        """
        for year in transactions.transaction_years(seasons, today()):
            marker = self._p("_complete", "transactions", f"year={year}.marker")
            if storage.is_complete(marker) and not self.force:
                continue
            served = transactions.fetch_transactions_year(self._live_client.get_json, year)
            if served is None:
                continue
            if served:
                self._write_rows_if_changed(self._p("transactions", f"year={year}", "transactions.parquet"), transactions.parse_transactions(served, year))
            if transactions.transactions_settled(year, today()):
                storage.mark_complete(marker)

    # ---------------- NetPoints (espnanalytics.com) ----------------
    def _net_points_wanted(self, seasons: list[int]) -> set[int]:
        """The requested seasons NetPoints could have data for at all."""
        return {season for season in seasons if season >= NET_POINTS_FIRST_SEASON}

    def fetch_net_points(self, seasons: list[int]) -> None:
        """Season-level NetPoints for the requested seasons.

        The two player files are single flat downloads covering every season,
        and ESPN rewrites them: daily while a season is in progress, and past
        seasons with them when it recomputes its model (the rows of 2023-24 to
        2025-26 fetched as those seasons were played differed from the files
        of 2026-12-15 for nearly every player, by up to 52 NetPoints). So a
        season on disk is not "done": each wanted season keeps the versions
        (``ETag``) of the files its rows were last read from, and the files
        are asked for only if they are no longer those versions - a 304 and
        no download where nothing changed.

        Everything outside the seasons the run was asked for is left alone (a
        pull of 2024 has no business rewriting 2026's file), and a wanted
        season whose rows did not change is not rewritten, so one season's
        new game does not reload the others.

        .. versionchanged:: 1.5.0
           Takes the seasons being pulled, and writes only those. Previously it
           fetched and wrote every season the source carried, on every run.

        .. versionchanged:: 7.0.0
           A finished season on disk is checked against the source's current
           files by version instead of being skipped for good.
        """
        wanted = self._net_points_wanted(seasons)
        self._fetch_net_points_team(wanted)
        if not wanted:
            return
        markers = {season: self._p("_net_points_done", f"season={season}.marker") for season in wanted}
        held = None if self.force else self._held_version(*markers.values())
        files = self._net_points_player_files(held)
        if files is None:
            log.info("NetPoints unchanged at the source for %s - skipping", ", ".join(str(s) for s in sorted(wanted)))
            return
        player, rate = files
        by_season_type: dict[tuple[int, str], list[dict]] = {}
        for row in parse.parse_net_points_player(player.data, self.team_abbr_to_id(), rate.data):
            season, season_type = row["season"], row["net_points_season_type"]
            if season in wanted:
                by_season_type.setdefault((season, season_type), []).append(row)
        for (season, season_type), rows in by_season_type.items():
            slug = season_type.lower().replace(" ", "_")
            self._write_rows_if_changed(self._p("net_points_player", f"season={season}", f"{slug}.parquet"), rows)
        if player.version and rate.version:
            for marker in markers.values():
                storage.mark_complete(marker, f"{player.version} {rate.version}")

    def _net_points_player_files(self, held: str | None) -> tuple[Fetched, Fetched] | None:
        """The player totals file and the per-100 file, or None where both are still the versions ``held``.

        ``held`` is the pair of versions as a season's marker keeps it. The
        two are parsed together, so one that changed brings the other with it.
        """
        versions = held.split() if held else []
        totals_held, rate_held = versions if len(versions) == 2 else (None, None)
        totals = self._live_client.get_json_if_changed(endpoints.net_points_player_url(), totals_held)
        rate = self._live_client.get_json_if_changed(endpoints.net_points_player_100_url(), rate_held)
        if totals is None and rate is None:
            return None
        if totals is None:
            totals = self._live_client.get_json_if_changed(endpoints.net_points_player_url(), None)
        if rate is None:
            rate = self._live_client.get_json_if_changed(endpoints.net_points_player_100_url(), None)
        assert totals is not None and rate is not None  # an unconditional request is never answered "unchanged"
        return totals, rate

    def _fetch_net_points_team(self, wanted: set[int]) -> None:
        """Each wanted season of ESPN Analytics' team data, one request per season.

        The endpoint serves a season per request and no version to ask it by
        (no ``ETag``, no answer to a header-only request), so every wanted
        season is asked, finished or not, and a table is written only where
        its rows changed. One response holds three tables: the teams'
        NetPoints by side (``net_points_team``, only the rows the response
        names for the season asked), the teams' rates
        (``net_points_team_rates``) and each player's NetPoints per game by
        component (``net_points_player_components``).
        """
        for season in sorted(wanted):
            if season < NET_POINTS_TEAM_FIRST_SEASON:
                continue
            # NetPoints labels a season by the year it starts.
            data = self._live_client.get_json(endpoints.net_points_team_url(), params=endpoints.net_points_team_params(season - 1))
            teams = self.team_abbr_to_id()
            parsed = {
                "net_points_team": [row for row in parse.parse_net_points_team(data, teams) if row["season"] == season],
                "net_points_team_rates": parse.parse_net_points_team_rates(data, season, teams),
                "net_points_player_components": parse.parse_net_points_player_components(data, season, teams, self._names_for_season(season)),
            }
            for table, rows in parsed.items():
                if not rows:
                    log.warning("team NetPoints: no %s rows for season %d", table, season)
                    continue
                self._write_rows_if_changed(self._p(table, f"season={season}", f"{table}.parquet"), rows)

    def fetch_net_points_fingerprint(self, season: int) -> None:
        """espnanalytics.com's "Net Pts Fingerprint" page - a per-player
        breakdown by shot/play type (2pt, 3pt, driving, fastbreak, rebound,
        turnover, ...), each split into offense/defense/total NetPoints. One
        file per season, same public bucket as fetch_net_points above but
        parameterized by season this time.

        ESPN rewrites a finished season's file (all nine were re-uploaded on
        2026-10-21, and 2024-25's then differed from the rows on disk for
        every player), so the file is asked for on every pull of its season,
        by the version held: unchanged costs a 304 and no download.

        A season with no file yet (hasn't started, or older than NetPoints'
        2018-19 floor) returns 403 from this bucket - confirmed live, unlike
        every espn.com endpoint's 404/400 - so that's caught here and treated
        as no data rather than left to raise.

        .. versionchanged:: 7.0.0
           A finished season on disk is checked against the source's current
           file by version instead of being skipped for good.
        """
        path = self._p("net_points_player_fingerprint", f"season={season}", "fingerprint.parquet")
        marker = self._p("_net_points_fingerprint_done", f"season={season}.marker")
        held = storage.completed_version(marker) if storage.exists(path) and not self.force else None
        try:
            fetched = self._live_client.get_json_if_changed(endpoints.net_points_fingerprint_url(season - 1), held)
        except cf_requests.exceptions.HTTPError as exc:
            if exc.response is not None and exc.response.status_code == 403:
                return
            raise
        if fetched is None or not fetched.data:
            return
        rows = parse.parse_net_points_fingerprint(fetched.data, self.team_abbr_to_id(), self._names_for_season(season))
        if rows:
            self._write_rows_if_changed(path, rows)
            storage.mark_complete(marker, fetched.version)

    def _net_points_game_index(self) -> parse.NetPointsGameIndex:
        """The index NetPoints' per-date rows resolve their event_id through,
        built from games already on disk - NetPoints has no ESPN ids anywhere
        in its own data, so the game comes from (team, date) against ours.
        :class:`~association.fetch.parse.NetPointsGameIndex` owns the rule for
        turning ESPN's UTC tip into the date NetPoints named its file for.

        .. versionchanged:: 2.1.0
           Returns an index rather than a ``(team_id, date) -> game`` dict.
           The dict was keyed on the UTC date, which is not the date NetPoints
           labels with and which two of a team's games can share.
        """
        path = self._p("games")
        if not path.exists():
            return parse.NetPointsGameIndex([])
        table = ds.dataset(str(path), format="parquet").to_table(columns=["event_id", "season", "season_type", "date", "home_team_id", "away_team_id"])
        return parse.NetPointsGameIndex(
            zip(
                table.column("event_id").to_pylist(),
                table.column("season").to_pylist(),
                table.column("season_type").to_pylist(),
                table.column("date").to_pylist(),
                table.column("home_team_id").to_pylist(),
                table.column("away_team_id").to_pylist(),
                strict=True,
            )
        )

    def _name_to_athlete_id(self) -> dict[str, str]:
        """display_name -> athlete_id, built from players already on disk.

        A name shared by more than TWO locally-known players is dropped
        entirely rather than guessed - NetPoints' per-game files have no
        athlete_id of their own, only a display name to match against. A name
        shared by exactly two is not automatically ambiguous: ESPN's own
        duplicate-id fault (DATA.md, "ESPN files one player under two athlete
        ids in the same box score") files one real person under two ids, and
        every one of the 8 known cases is proven by the pair sharing a game in
        `player_box_stats` - the same test `fetch/repairs/duplicate_athletes.py`
        uses to merge them at load time. `_resolve_duplicate_athlete_pairs`
        applies that test here too, at fetch time, so a name like Corey
        Brewer's - permanently unmatched before this - resolves to his one
        established id instead of losing every season's NetPoints data
        (ISSUES.md #101). A pair that never shares a game is left unresolved,
        same as before: most of `players`' 21 shared names (#21) are two
        different people, and nothing here tells those apart from a real
        duplicate id without that shared-game proof.

        .. versionchanged:: 4.1.0
           Resolves a name shared by exactly two athlete ids when the pair is
           proven to be the same person by a shared box-score game, instead of
           dropping every two-id name unconditionally.
        """
        path = self._p("players")
        if not path.exists():
            return {}
        table = ds.dataset(str(path), format="parquet").to_table(columns=["athlete_id", "display_name"])
        by_name: dict[str, set[str]] = {}
        for athlete_id, name in zip(table.column("athlete_id").to_pylist(), table.column("display_name").to_pylist(), strict=True):
            if name:
                by_name.setdefault(name, set()).add(str(athlete_id))
        resolved = {name: next(iter(ids)) for name, ids in by_name.items() if len(ids) == 1}
        pairs = {name: ids for name, ids in by_name.items() if len(ids) == 2}
        resolved.update(self._resolve_duplicate_athlete_pairs(pairs))
        resolved.update(_match_key_aliases(by_name))
        return resolved

    def _shared_names(self) -> dict[str, set[str]]:
        """display_name -> the athlete ids sharing it, for every name more than one holds.

        The names :meth:`_name_to_athlete_id` may leave unresolved, kept so a
        row of one GAME can still be settled (:meth:`_resolve_by_game`).
        """
        path = self._p("players")
        if not path.exists():
            return {}
        table = ds.dataset(str(path), format="parquet").to_table(columns=["athlete_id", "display_name"])
        by_name: dict[str, set[str]] = defaultdict(set)
        for athlete_id, name in zip(table.column("athlete_id").to_pylist(), table.column("display_name").to_pylist(), strict=True):
            if name:
                by_name[name].add(str(athlete_id))
        return {name: ids for name, ids in by_name.items() if len(ids) > 1}

    def _names_for_season(self, season: int) -> dict[str, str]:
        """:meth:`_name_to_athlete_id`, with a name several players share settled by who played that season.

        A season file names a player and no game, so the tie is broken a level
        up from :meth:`_resolve_by_game`: of the athletes sharing a name, the
        one with a regular-season or postseason box score in ``season`` is
        the player. None of them, or two, leaves the name out - the same
        elimination, never a choice. Without it the six names ESPN gave a
        second holder (Jaylin Williams among them) lost eleven player-seasons
        from the season fingerprint when its files were fetched again.
        """
        names = self._name_to_athlete_id()
        unsettled = {name: ids for name, ids in self._shared_names().items() if name not in names}
        if not unsettled:
            return names
        played: set[str] = set()
        for season_type in (2, 3):
            path = self._p("player_box_stats", f"season={season}", f"season_type={season_type}")
            if path.exists():
                played.update(str(athlete) for athlete in ds.dataset(str(path), format="parquet").to_table(columns=["athlete_id"]).column("athlete_id").to_pylist())
        for name, ids in unsettled.items():
            found = ids & played
            if len(found) == 1:
                names[name] = next(iter(found))
        return names

    def _resolve_by_game(self, rows: list[dict[str, Any]], shared: dict[str, set[str]]) -> None:
        """Settle a per-game row whose name several players share by who played in that game.

        A name is ambiguous across the whole of ``players`` and almost never
        inside one box score: of the athletes sharing the row's name, the one
        with a row in that game's box score for that team is the player, and
        the row takes his id. None of them there, or two, leaves it null - an
        elimination, never a choice between two who could both be meant.

        ESPN adds players over time, so a name that resolved when a date was
        first fetched can be shared by the time it is fetched again: the
        refetch of 2026-12-15 left 492 rows without the id they had held
        (Jaylin Williams's 272 among them) until this ran.
        """
        played: dict[tuple[Any, Any], set[str]] = {}
        for row in rows:
            candidates = shared.get(row.get("display_name") or "")
            if row.get("athlete_id") is not None or not candidates:
                continue
            key = (row["event_id"], row["team_id"])
            if key not in played:
                played[key] = self._athletes_in_box(row)
            found = candidates & played[key]
            if len(found) == 1:
                row["athlete_id"] = next(iter(found))

    def _athletes_in_box(self, row: dict[str, Any]) -> set[str]:
        """The athlete ids in the box score of ``row``'s game for its team; empty where no box score is on disk."""
        path = self._p("player_box_stats", f"season={row['season']}", f"season_type={row['season_type']}", f"event_{row['event_id']}.parquet")
        if not storage.exists(path):
            return set()
        table = pq.read_table(path, columns=["athlete_id", "team_id"])
        team = str(row["team_id"])
        return {str(athlete) for athlete, team_id in zip(table.column("athlete_id").to_pylist(), table.column("team_id").to_pylist(), strict=True) if str(team_id) == team}

    def _resolve_duplicate_athlete_pairs(self, pairs: dict[str, set[str]]) -> dict[str, str]:
        """Of the display names shared by exactly two athlete ids, resolve the
        ones ESPN's own duplicate-id fault explains - see
        :meth:`_name_to_athlete_id`. Reads `player_box_stats` straight off
        disk (there is no warehouse yet at fetch time), scoped to the ids
        `pairs` names, and applies the same test
        `fetch/repairs/duplicate_athletes.py` does: the two ids are the same
        roster slot filed twice only if they appear in the SAME team's box
        score for the SAME game. Where they do, the "established" id wins -
        more career rows with real minutes, then more rows, then the lower id
        - the identical tiebreak that module's `id_history`/`ranked` CTEs use.
        A pair that never shares a game is left out, which is what keeps this
        from guessing between two different people who happen to share a name
        (#21)."""
        if not pairs:
            return {}
        box_path = self._p("player_box_stats")
        if not box_path.exists():
            return {}
        ids_of_interest = {athlete_id for ids in pairs.values() for athlete_id in ids}
        table = ds.dataset(str(box_path), format="parquet").to_table(columns=["event_id", "team_id", "athlete_id", "minutes"])
        games_by_id: dict[str, set[tuple[str, str]]] = defaultdict(set)
        rows_with_minutes: dict[str, int] = defaultdict(int)
        total_rows: dict[str, int] = defaultdict(int)
        for event_id, team_id, raw_athlete_id, minutes in zip(
            table.column("event_id").to_pylist(),
            table.column("team_id").to_pylist(),
            table.column("athlete_id").to_pylist(),
            table.column("minutes").to_pylist(),
            strict=True,
        ):
            athlete_id = str(raw_athlete_id)
            if athlete_id not in ids_of_interest:
                continue
            games_by_id[athlete_id].add((str(event_id), str(team_id)))
            total_rows[athlete_id] += 1
            if minutes is not None:
                rows_with_minutes[athlete_id] += 1

        def _established(athlete_id: str) -> tuple[int, int, str]:
            """Sort key for the id that survives a merge: most career rows
            with real minutes, then most rows overall, then the lower id -
            `duplicate_athletes_sql`'s own `ranked` CTE ordering."""
            return (-rows_with_minutes[athlete_id], -total_rows[athlete_id], athlete_id)

        resolved: dict[str, str] = {}
        for name, ids in pairs.items():
            first_id, second_id = sorted(ids)
            if games_by_id[first_id] & games_by_id[second_id]:
                resolved[name] = min(ids, key=_established)
        return resolved

    def _net_points_dates_and_seasons(self) -> dict[str, int]:
        """NetPoints label -> project season, for every date with at least one
        local ESPN game, PLUS each such date minus one day. Daily data is
        fetched only for dates already covered, not over the source's history.

        The "minus one day" half is required, not an optimization: a game's
        NetPoints label is usually its ESPN date minus one (the UTC-vs-local
        offset - see NetPointsGameIndex), and a label date with no OTHER
        local game of its own would otherwise never be fetched. That missed a
        Lakers game entirely, rather than merely mislabeling it. The label's
        season is reused from its parent date unless independently known (a
        season boundary); reusing it costs at worst one empty S3 key."""
        path = self._p("games")
        if not path.exists():
            return {}
        table = ds.dataset(str(path), format="parquet").to_table(columns=["date", "season"])
        result: dict[str, int] = {}
        for date, season in zip(table.column("date").to_pylist(), table.column("season").to_pylist(), strict=True):
            if date:
                result[str(date)[:10]] = int(season)
        for date, season in list(result.items()):
            prior_day = (_date.fromisoformat(date) - _timedelta(days=1)).isoformat()
            result.setdefault(prior_day, season)
        # NetPoints starts at 2018-10-16 and the bucket answers 403 for
        # everything before it, so a date below the floor is a request that
        # cannot succeed. Measured against this warehouse: 7,835 dates have a
        # local game and 1,769 are in range, so without this three quarters of
        # the requests a fresh pull makes are spent being refused.
        return {date: season for date, season in result.items() if season >= NET_POINTS_FIRST_SEASON}

    def fetch_net_points_daily(self) -> None:
        """Opt-in (--include-net-points-daily): S3 requests per date this
        project has local ESPN games for (not per player, and not per game -
        NetPoints publishes per date, covering every game played that day).
        Needs a different, signed-request client than the rest of this
        pipeline - see netpoints_client.py for why.

        TWO objects per date, each asked for on EVERY run by the version held
        of it (its ``ETag``, kept in the date's markers): ESPN rewrites a
        date's files after publishing them - days later in season, and whole
        past seasons each October - so a date fetched once is not current.
        An unchanged object answers 304 with no body; a changed one is
        downloaded and its tables rewritten where their rows differ.

        Runs ``--workers`` dates at once, like the rest of the pipeline: these
        are S3 round trips, so the loop was latency-bound and spent its time
        waiting (measured, on the tail of a re-derivation: 12 dates a second
        against 0.3 serially). The three lookups the workers share are built
        before the pool and never written to afterwards; the writes go through
        :meth:`_write_rows`, which takes ``_state_lock``, and ``storage``,
        which gives every temp file a unique name.

        .. versionchanged:: 2.1.0
           Also fetches the per-game play-type split into
           ``net_points_player_game_fingerprint``, and fetches dates
           concurrently rather than one at a time.

        .. versionchanged:: 7.0.0
           Also writes the first object's team rows by action type,
           ``net_points_team_game_fingerprint``, and asks for every date's
           objects on every run, by version, instead of once.
        """
        if self._net_points_daily_client is None:
            self._net_points_daily_client = NetPointsDailyClient()

        team_abbr_to_id = self.team_abbr_to_id()
        game_index = self._net_points_game_index()
        name_to_athlete_id = self._name_to_athlete_id()
        shared_names = self._shared_names()
        dates_and_seasons = self._net_points_dates_and_seasons()

        client = self._net_points_daily_client

        # ISO dates compare as text. A date not yet settled is fetched whole
        # whatever version is held (NET_POINTS_DAILY_SETTLE_DAYS).
        settled_before = (today() - _timedelta(days=NET_POINTS_DAILY_SETTLE_DAYS)).isoformat()

        def one_date(date: str) -> None:
            """One date's two objects, each asked for by the version held - the
            unit of work a worker takes, and the unit a re-run finds unchanged."""
            season = dates_and_seasons[date]
            whole = self.force or date >= settled_before
            # The markers hold the object's version (its ETag) as of the fetch
            # its rows were written from. A date with no object holds none and
            # is asked again every run; a date whose rows all fail to resolve
            # writes no parquet (write_rows([]) is a no-op) and still holds
            # its version, which is what stops it being downloaded forever.
            # The box object is two markers, its team rows by action type
            # having been read long after its box rows were: a tree holding
            # one of them asks for the object whole, once.
            box_markers = (self._p("_net_points_daily_done", f"date={date}.marker"), self._p("_net_points_daily_teams_done", f"date={date}.marker"))
            box = client.get_daily(date, season - 1, None if whole else self._held_version(*box_markers))
            if box is not None:
                player_rows, team_rows = parse.parse_net_points_daily(box.data, date, team_abbr_to_id, game_index, name_to_athlete_id)
                self._resolve_by_game(player_rows, shared_names)
                action_rows = parse.parse_net_points_daily_teams(box.data, date, team_abbr_to_id, game_index)
                self._write_rows_if_changed(self._p("net_points_player_game", f"season={season}", f"date={date}.parquet"), player_rows)
                self._write_rows_if_changed(self._p("net_points_team_game", f"season={season}", f"date={date}.parquet"), team_rows)
                self._write_rows_if_changed(self._p("net_points_team_game_fingerprint", f"season={season}", f"date={date}.parquet"), action_rows)
                for marker in box_markers:
                    storage.mark_complete(marker, box.version)

            skill_marker = self._p("_net_points_daily_skills_done", f"date={date}.marker")
            skills = client.get_daily_players(date, season - 1, None if whole else self._held_version(skill_marker))
            if skills is not None:
                skill_rows = parse.parse_net_points_daily_players(skills.data, date, team_abbr_to_id, game_index, name_to_athlete_id)
                self._resolve_by_game(skill_rows, shared_names)
                self._write_rows_if_changed(self._p("net_points_player_game_fingerprint", f"season={season}", f"date={date}.parquet"), skill_rows)
                storage.mark_complete(skill_marker, skills.version)

        self._map(one_date, sorted(dates_and_seasons), desc="NetPoints dates -> net_points_player_game, net_points_team_game and their fingerprints")

    # ---------------- glossary ----------------
    def write_glossary(self) -> None:
        """Write the stat glossary, so a column name can be explained without
        guessing at what it means.

        Merged with what is already on disk rather than replacing it. A run only
        collects glossary entries from the endpoints it actually fetched, so a
        pull that skipped everything already checkpointed would otherwise
        overwrite a full glossary with the handful of keys that run happened to
        see - confirmed live, a current-season pull cut it from 140 keys to 94,
        and the keys it dropped were the box-score ones nothing was going to
        re-derive.

        Unchanged content is not rewritten, so a pull with nothing new to say
        leaves the file (and therefore the warehouse) alone.

        .. versionchanged:: 1.5.0
           Merges with the glossary on disk instead of replacing it.
        """
        path = self._p("stat_glossary", "stat_glossary.parquet")
        existing: dict[str, dict[str, Any]] = {}
        if storage.exists(path):
            for row in pq.read_table(path).to_pylist():
                key = row.get("stat_key")
                if key:
                    existing[str(key)] = row
        merged = {**existing, **self.glossary}
        if not merged or merged == existing:
            return
        self._write_rows(path, list(merged.values()))

    # ---------------- completion marker ----------------
    def _complete_marker(self, season: int, season_type: int) -> Path:
        return self._p("_complete", f"season={season}", f"season_type={season_type}.marker")

    # ---------------- one season+type ----------------
    def _run_season_type(self, season: int, season_type: int, team_ids: list[str]) -> None:
        marker = self._complete_marker(season, season_type)
        if not self.force and storage.is_complete(marker):
            # O(1): a single stat() call skips the schedule pull, the whole
            # game loop, the team-stats loop, and the athlete scan below.
            log.info("season %s type %s already complete - skipping", season, season_type)
            return

        event_ids = self.event_ids_for(season, season_type, team_ids)
        self._map(
            lambda event_id: self.fetch_game(event_id, season, season_type),
            self._games_to_ask(event_ids, season, season_type),
            desc=f"{season} type={season_type} game summaries -> {self._game_tables()}",
        )

        # A postseason gets a second discovery pass, once those games are on
        # disk. ESPN's team schedules stop early for 2000 and 2001 - the entire
        # LAL-IND Final is on no team's schedule - and the daily scoreboard has
        # what they drop. It has to run HERE rather than inside event_ids_for:
        # the scan needs a date to work forward from, and on a clean tree the
        # only dates in existence are the ones the fetch above just wrote.
        if season_type == POSTSEASON:
            discovered = sorted(self._scoreboard_event_ids(season, set(event_ids)), key=int)
            if discovered:
                self._map(lambda event_id: self.fetch_game(event_id, season, season_type), discovered, desc=f"{season} type={season_type} scoreboard game summaries -> {self._game_tables()}")
                # Counted as discovered, so `season_complete` below compares the
                # files on disk against schedule + scoreboard rather than
                # against the schedule alone - which would read complete while
                # the games just found were still missing.
                event_ids = [*event_ids, *discovered]

        season_complete = bool(event_ids) and self._resolved_event_count(season, season_type) >= len(event_ids)

        # Team/player season stats are league-computed aggregates that shift
        # every game of an in-progress season - force_refresh=not season_complete
        # keeps re-fetching them (overwriting the prior pull) each run until the
        # season type truly is done, instead of freezing them after the first
        # pull the way a per-game fetch correctly does. Running the player loop
        # here too (previously gated behind season_complete, so it never even
        # ran during an in-progress season) is what actually keeps player season
        # stats current while games are still being played.
        self._map(
            lambda team_id: self.fetch_team_season_stats(season, season_type, team_id, force_refresh=not season_complete),
            team_ids,
            desc=f"{season} type={season_type} teams -> team_season_stats",
            leave=False,
        )

        athlete_ids = self.athlete_ids_for(season, season_type)
        self._map(
            lambda athlete_id: self.fetch_player_season_stats(athlete_id, season_type, force_refresh=not season_complete),
            athlete_ids,
            desc=f"{season} type={season_type} players -> player_season_stats",
            leave=False,
        )

        if not season_complete:
            # Some discovered games haven't been played yet (in-progress season) -
            # leave unmarked so next run re-checks the schedule for new results
            # and keeps refreshing the aggregates above until it is.
            return

        storage.mark_complete(marker)

    # ---------------- top-level run ----------------
    def run(self, seasons: list[int], season_types: list[int]) -> None:
        """Fetch everything for the given seasons and season types.

        Resumable and idempotent: completed scopes are skipped unless the pipeline
        was constructed with ``force``.
        """
        self.fetch_teams()
        team_ids = self.team_ids()
        if not team_ids:
            log.error("No teams returned from ESPN - aborting.")
            return

        self.fetch_net_points(seasons)
        self.fetch_transactions(seasons)

        for season in seasons:
            log.info("== season %s ==", season)
            self.fetch_standings(season)
            self.fetch_team_alignment(season)
            self.fetch_power_index(season)

            for season_type in season_types:
                self._run_season_type(season, season_type, team_ids)

            # Resolves player names against the local `players` table, so it
            # has to run after this season's games above have populated it -
            # same reasoning as fetch_net_points_daily below.
            self.fetch_net_points_fingerprint(season)

        if self.include_net_points_daily:
            # Must run after the season/type loop above - it resolves against
            # whatever's now in the local games table, so games have to be
            # fetched first for this run's seasons to be there to resolve against.
            self.fetch_net_points_daily()

        self.write_glossary()


def pq_read(path: Path, columns: list[str]) -> pa.Table:
    """Read selected columns from a Parquet file, projecting at read time so a
    wide file costs only the columns actually needed."""
    return pq.read_table(path, columns=columns)
