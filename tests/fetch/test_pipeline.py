"""Tests for the fetch pipeline's resumability and the O(1)
completion-marker optimization, using a fake client (no network)."""

import json
import threading
import time
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.dataset as ds
import pyarrow.parquet as pq
import pytest
from curl_cffi import requests as cf_requests

import association.fetch.pipeline as pipeline_module
from association.fetch import storage
from association.fetch.client import Fetched
from association.fetch.pipeline import Pipeline

TEAMS_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams"
SUMMARY_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary"


def _schedule_url(team_id: str) -> str:
    return f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams/{team_id}/schedule"


class FakeClient:
    """Minimal stand-in for ESPNClient - returns canned JSON by exact URL, no
    network. `responses` values may be a dict (returned as-is) or a callable
    taking `params` and returning a dict."""

    def __init__(self, responses: dict) -> None:
        self.responses = responses
        self.calls: list[tuple[str, dict | None]] = []
        # The version (ETag) each URL's file is served as; a test moves one to
        # say the source rewrote the file. `downloads` are the conditional
        # requests that were answered with a body.
        self.versions: dict[str, str] = {}
        self.downloads: list[str] = []

    def get_json_if_changed(self, url: str, version: str | None) -> Fetched | None:
        self.calls.append((url, None))
        current = self.versions.get(url, "v1")
        if version == current:
            return None
        resp = self.responses.get(url)
        data = resp(None) if callable(resp) else resp
        self.downloads.append(url)
        return Fetched(data, current if data is not None else None)

    def get_json(self, url: str, params: dict | None = None) -> Any:
        self.calls.append((url, params))
        resp = self.responses.get(url)
        if callable(resp):
            return resp(params)
        return resp

    def get_collection(self, url: str, params: dict | None = None) -> list:
        """Every item of a canned collection, paging the way the real client does.

        It really pages rather than returning `items` from one response, so a
        multi-page fixture can tell `get_collection` apart from `get_json` - the
        whole point of the method, and untestable with a double that collapses
        the two.
        """
        items: list = []
        page = 1
        while True:
            data = self.get_json(url, {**(params or {}), "limit": 1000, "page": page})
            if not isinstance(data, dict):
                return data if isinstance(data, list) else items
            batch = data.get("items")
            if not isinstance(batch, list):
                return items
            items.extend(batch)
            pages = data.get("pageCount")
            if not batch or not isinstance(pages, int) or page >= pages:
                return items
            page += 1


def _teams_response(n: int) -> dict:
    return {"sports": [{"leagues": [{"teams": [{"team": {"id": str(i), "abbreviation": f"T{i}"}} for i in range(1, n + 1)]}]}]}


def _schedule_response(event_ids: list[str]) -> dict:
    return {"events": [{"id": eid} for eid in event_ids]}


def _game_summary_with_player(event_id: str, athlete_id: str, completed: bool = True, state: str = "post", home: str = "1", away: str = "2") -> dict:
    summary = _game_summary(event_id, completed=completed, state=state, home=home, away=away)
    summary["boxscore"]["players"] = [
        {
            "team": {"id": home},
            "statistics": [{"keys": ["points"], "athletes": [{"athlete": {"id": athlete_id}, "stats": ["20"]}]}],
        }
    ]
    return summary


def _game_summary(event_id: str, completed: bool = True, state: str = "post", home: str = "1", away: str = "2") -> dict:
    return {
        "header": {
            "id": event_id,
            "competitions": [
                {
                    "date": "2024-01-01T00:00Z",
                    "neutralSite": False,
                    "conferenceCompetition": False,
                    "status": {
                        "type": {
                            "name": "STATUS_FINAL" if completed else "STATUS_POSTPONED",
                            "completed": completed,
                            "state": state,
                        }
                    },
                    "competitors": [
                        {"homeAway": "home", "winner": completed, "score": 100, "team": {"id": home}},
                        {"homeAway": "away", "winner": False, "score": 90, "team": {"id": away}},
                    ],
                }
            ],
        },
        "gameInfo": {},
        "boxscore": {"teams": [], "players": []},
        "plays": [],
        "winprobability": [],
    }


SCOREBOARD_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"


def _scoreboard_response(events: list[tuple[str, int, int]]) -> dict:
    """One date's scoreboard. The league block deliberately disagrees with the
    events about the season type, exactly as ESPN's really does on a June
    playoff date."""
    return {
        "leagues": [{"season": {"year": 2000, "type": {"id": "2", "type": 2, "name": "Regular Season"}}}],
        "events": [{"id": eid, "season": {"year": year, "type": stype}} for eid, year, stype in events],
    }


def _write_game(root: Path, season: int, season_type: int, event_id: str, date: str) -> None:
    d = root / "games" / f"season={season}" / f"season_type={season_type}"
    d.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist([{"event_id": event_id, "season": season, "season_type": season_type, "date": date}]), d / f"event_{event_id}.parquet")


def _dated_summary(event_id: str, date: str) -> dict:
    """A finished game summary stamped with a real date - the scoreboard scan
    anchors on the latest date already on disk, so a fixture whose games are
    all 2024-01-01 cannot exercise it."""
    summary = _game_summary(event_id)
    summary["header"]["competitions"][0]["date"] = date
    return summary


def test_a_clean_pull_finds_playoff_games_no_team_schedule_lists(tmp_path: Path) -> None:
    """ESPN's team schedules end the 2000 postseason on 2000-06-01 and omit the
    whole LAL-IND Final; the daily scoreboard has those games. Discovery has to
    work on a tree with NOTHING on disk, because that is what a first pull is:
    a scan run before any game is fetched has no date to scan forward from,
    and a test that seeds a game on disk first cannot see that.
    """
    responses: dict[str, Any] = {TEAMS_URL: _teams_response(1)}
    responses[_schedule_url("1")] = _schedule_response(["100"])
    responses[SUMMARY_URL] = lambda params: _dated_summary(params["event"], "2000-06-01T04:00Z" if params["event"] == "100" else "2000-06-07T04:00Z")
    responses[SCOREBOARD_URL] = lambda params: _scoreboard_response([("200607013", 2000, 3)]) if params["dates"] == "20000607" else _scoreboard_response([])
    pipeline = Pipeline(FakeClient(responses), tmp_path)
    pipeline.fetch_teams()
    pipeline._run_season_type(2000, 3, pipeline.team_ids())

    games = tmp_path / "games" / "season=2000" / "season_type=3"
    assert (games / "event_100.parquet").exists(), "the schedule's own game"
    assert (games / "event_200607013.parquet").exists(), "the Finals game no schedule lists"


def test_a_clean_pull_counts_the_discovered_games_before_marking_complete(tmp_path: Path) -> None:
    """`season_complete` compares files on disk against what was discovered. If
    the scoreboard games are not added to that list, a season reads complete
    against the schedule's count alone - true by accident here, and false the
    moment a discovered game fails to fetch."""
    responses: dict[str, Any] = {TEAMS_URL: _teams_response(1)}
    responses[_schedule_url("1")] = _schedule_response(["100"])
    # The discovered game is never returned by the summary endpoint, so it
    # cannot land on disk: the season must NOT be marked complete.
    responses[SUMMARY_URL] = lambda params: _dated_summary("100", "2000-06-01T04:00Z") if params["event"] == "100" else None
    responses[SCOREBOARD_URL] = lambda params: _scoreboard_response([("200607013", 2000, 3)]) if params["dates"] == "20000607" else _scoreboard_response([])
    pipeline = Pipeline(FakeClient(responses), tmp_path)
    pipeline.fetch_teams()
    pipeline._run_season_type(2000, 3, pipeline.team_ids())
    assert not storage.is_complete(pipeline._complete_marker(2000, 3))


def test_a_regular_season_never_touches_the_scoreboard(tmp_path: Path) -> None:
    """The gate. A regular season's schedules are complete, and scanning ~28
    dates per season for nothing is a cost every pull would pay forever.

    The 2024 POSTSEASON game written below is what makes this test
    discriminate.
    The scan anchors on the latest stored postseason date; with no postseason
    game on disk that anchor is None and the scan exits before it requests
    anything - so removing the gate changes nothing and this test passes while
    proving nothing about the gate it names.
    """
    responses: dict[str, Any] = {TEAMS_URL: _teams_response(1)}
    responses[_schedule_url("1")] = _schedule_response(["100"])
    responses[SUMMARY_URL] = lambda params: _dated_summary(params["event"], "2024-04-01T04:00Z")
    responses[SCOREBOARD_URL] = lambda params: _scoreboard_response([("999", 2024, 2)])
    client = FakeClient(responses)
    _write_game(tmp_path, 2024, 3, "500", "2024-04-20T04:00Z")
    pipeline = Pipeline(client, tmp_path)
    pipeline.fetch_teams()
    pipeline._run_season_type(2024, 2, pipeline.team_ids())
    assert [url for url, _ in client.calls if url == SCOREBOARD_URL] == []
    assert not (tmp_path / "games" / "season=2024" / "season_type=2" / "event_999.parquet").exists()


def test_discovery_files_a_game_by_its_own_season_not_the_leagues(tmp_path: Path) -> None:
    """The trap, confirmed live: on 2000-06-07 the response's leagues[].season
    reads type 2 while the event reads type 3. Reading the league's would drop
    every Finals game as "not this postseason" - and a game from a neighboring
    season that happens to fall in the scan window must not be swept in."""
    _write_game(tmp_path, 2000, 3, "100", "2000-06-01T04:00Z")
    responses: dict[str, Any] = {
        SCOREBOARD_URL: lambda params: _scoreboard_response([("200607013", 2000, 3), ("400000001", 2001, 3)]),
    }
    pipeline = Pipeline(FakeClient(responses), tmp_path)
    found = pipeline._scoreboard_event_ids(2000, {"100"})
    assert "200607013" in found
    assert "400000001" not in found


def test_a_postseason_with_nothing_on_disk_scans_nothing(tmp_path: Path) -> None:
    """The scan anchors on the latest game already stored, so a scope whose
    fetch produced nothing has no anchor - and must not scan a year of dates
    hunting for one. This is why the scan runs AFTER the games are written."""
    client = FakeClient({SCOREBOARD_URL: lambda params: _scoreboard_response([("999", 2000, 3)])})
    pipeline = Pipeline(client, tmp_path)
    assert pipeline._scoreboard_event_ids(2000, set()) == set()
    assert [url for url, _ in client.calls if url == SCOREBOARD_URL] == []


def test_fetch_teams_writes_then_skips_on_rerun(tmp_path: Path) -> None:
    client = FakeClient({TEAMS_URL: _teams_response(3)})
    pipeline = Pipeline(client, tmp_path)
    pipeline.fetch_teams()
    assert pipeline.team_ids() == ["1", "2", "3"]

    calls_before = len(client.calls)
    pipeline.fetch_teams()
    assert len(client.calls) == calls_before  # already on disk - no new request


def test_run_season_type_marks_complete_when_all_games_resolved(tmp_path: Path) -> None:
    """A season is only "complete" once every discovered game is either played
    (has a games/*.parquet row) or permanently settled as never-played
    (postponed/canceled -> _resolved/*.marker)."""
    responses: dict[str, Any] = {TEAMS_URL: _teams_response(2)}
    for i in (1, 2):
        responses[_schedule_url(str(i))] = _schedule_response(["100", "101"])
    responses[SUMMARY_URL] = lambda params: _game_summary("100", completed=True) if params["event"] == "100" else _game_summary("101", completed=False, state="post")
    client = FakeClient(responses)
    pipeline = Pipeline(client, tmp_path)
    pipeline.fetch_teams()
    pipeline._run_season_type(2024, 2, pipeline.team_ids())

    assert storage.is_complete(pipeline._complete_marker(2024, 2))
    assert (tmp_path / "games" / "season=2024" / "season_type=2" / "event_100.parquet").exists()
    assert (tmp_path / "_resolved" / "season=2024" / "season_type=2" / "event_101.marker").exists()
    # the postponed game must NOT get a fake row in the games table
    assert not (tmp_path / "games" / "season=2024" / "season_type=2" / "event_101.parquet").exists()


def test_a_second_pull_says_which_scheduled_games_it_asks_for(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """A schedule lists every game of the season. The pull's log says how many
    of them it holds, how many it asks for and which tables a summary writes,
    and only the ones it asks for are behind the bar: the played game on disk
    and the one settled as never played cost no request, the pending one does."""
    responses: dict[str, Any] = {TEAMS_URL: _teams_response(2)}
    for i in (1, 2):
        responses[_schedule_url(str(i))] = _schedule_response(["100", "101", "102"])
    states: dict[str, dict[str, Any]] = {"100": {"completed": True}, "101": {"completed": False, "state": "post"}, "102": {"completed": False, "state": "pre"}}
    responses[SUMMARY_URL] = lambda params: _game_summary(params["event"], **states[params["event"]])
    pipeline = Pipeline(FakeClient(responses), tmp_path)
    pipeline.fetch_teams()
    pipeline._run_season_type(2024, 2, pipeline.team_ids())

    assert pipeline._games_to_ask(["100", "101", "102"], 2024, 2) == ["102"]
    with caplog.at_level("INFO", logger="association.fetch.pipeline"):
        pipeline._run_season_type(2024, 2, pipeline.team_ids())
    assert "2024 type 2: 3 scheduled games - 2 on disk or settled and 0 not yet tipped (no request), 1 to ask, one summary request each -> games, player_box_stats, team_box_stats" in caplog.text
    pipeline.force = True
    assert pipeline._games_to_ask(["100", "101", "102"], 2024, 2) == ["100", "101", "102"]


def test_a_game_the_schedule_dates_after_now_is_not_asked_for(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """A game not yet tipped has no summary: the pull makes no request for it
    (an in-progress season cost one per unplayed game, every pull), asks for the
    one already tipped and the ones whose time the schedule does not give or
    nothing reads, leaves the season open, and asks for every game under ``--force``."""
    schedule = {"events": [{"id": "100", "date": "2001-01-01T00:00Z"}, {"id": "101", "date": "2999-01-01T00:00Z"}, {"id": "102"}, {"id": "103", "date": "soon"}]}
    asked: list[str] = []

    def summary(params: dict[str, str]) -> dict:
        asked.append(params["event"])
        return _game_summary(params["event"], completed=True)

    pipeline = Pipeline(FakeClient({TEAMS_URL: _teams_response(1), _schedule_url("1"): schedule, SUMMARY_URL: summary}), tmp_path)
    pipeline.fetch_teams()
    with caplog.at_level("INFO", logger="association.fetch.pipeline"):
        pipeline._run_season_type(2024, 2, pipeline.team_ids())

    assert sorted(asked) == ["100", "102", "103"]
    assert "4 scheduled games - 0 on disk or settled and 1 not yet tipped (no request), 3 to ask" in caplog.text
    assert not storage.is_complete(pipeline._complete_marker(2024, 2))
    pipeline.force = True
    assert pipeline._games_to_ask(["100", "101", "102", "103"], 2024, 2) == ["100", "101", "102", "103"]


def test_run_season_type_not_marked_complete_when_game_still_pending(tmp_path: Path) -> None:
    """An in-progress season (a real future/unplayed
    game, state='pre') must NOT be marked complete - new results still need
    picking up on the next run."""
    responses: dict[str, Any] = {TEAMS_URL: _teams_response(1)}
    responses[_schedule_url("1")] = _schedule_response(["200"])
    responses[SUMMARY_URL] = lambda params: _game_summary("200", completed=False, state="pre")
    client = FakeClient(responses)
    pipeline = Pipeline(client, tmp_path)
    pipeline.fetch_teams()
    pipeline._run_season_type(2024, 2, pipeline.team_ids())

    assert not storage.is_complete(pipeline._complete_marker(2024, 2))
    assert not (tmp_path / "_resolved" / "season=2024" / "season_type=2" / "event_200.marker").exists()


def test_postponed_game_not_refetched_every_run(tmp_path: Path) -> None:
    """A postponed game is checkpointed by its resolved marker, so it is not
    re-fetched (a wasted network call) on every pull run."""
    responses: dict[str, Any] = {TEAMS_URL: _teams_response(1)}
    responses[_schedule_url("1")] = _schedule_response(["101"])
    responses[SUMMARY_URL] = lambda params: _game_summary("101", completed=False, state="post")
    client = FakeClient(responses)
    pipeline = Pipeline(client, tmp_path)
    pipeline.fetch_teams()

    pipeline.fetch_game("101", 2024, 2)
    summary_calls_after_first = sum(1 for url, _ in client.calls if url == SUMMARY_URL)
    pipeline.fetch_game("101", 2024, 2)
    summary_calls_after_second = sum(1 for url, _ in client.calls if url == SUMMARY_URL)

    assert summary_calls_after_first == 1
    assert summary_calls_after_second == 1  # no new call the second time


def test_run_season_type_skips_entirely_once_complete_marker_present(tmp_path: Path) -> None:
    """The core performance fix: a second run against an already-fully-fetched
    season/type must do a single O(1) marker check, not re-derive the
    schedule (30 network calls) or re-scan every game file."""
    responses: dict[str, Any] = {TEAMS_URL: _teams_response(1)}
    responses[_schedule_url("1")] = _schedule_response(["300"])
    responses[SUMMARY_URL] = lambda params: _game_summary("300", completed=True)
    client = FakeClient(responses)
    pipeline = Pipeline(client, tmp_path)
    pipeline.fetch_teams()
    team_ids = pipeline.team_ids()
    pipeline._run_season_type(2024, 2, team_ids)

    calls_before = len(client.calls)
    pipeline._run_season_type(2024, 2, team_ids)
    assert len(client.calls) == calls_before  # zero new network calls


def test_force_bypasses_completion_marker(tmp_path: Path) -> None:
    responses: dict[str, Any] = {TEAMS_URL: _teams_response(1)}
    responses[_schedule_url("1")] = _schedule_response(["400"])
    responses[SUMMARY_URL] = lambda params: _game_summary("400", completed=True)
    client = FakeClient(responses)
    pipeline = Pipeline(client, tmp_path, force=True)
    pipeline.fetch_teams()
    team_ids = pipeline.team_ids()
    pipeline._run_season_type(2024, 2, team_ids)

    calls_before = len(client.calls)
    pipeline._run_season_type(2024, 2, team_ids)
    assert len(client.calls) > calls_before  # force=True -> re-does the full check


TEAM_SEASON_STATS_URL_T1 = "https://sports.core.api.espn.com/v2/sports/basketball/leagues/nba/seasons/2024/types/2/teams/1/statistics"
PLAYER_CAREER_STATS_URL_10 = "https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba/athletes/10/stats"
_PLAYER_CAREER_STATS_RESPONSE = {"categories": [{"names": ["avgPoints"], "statistics": [{"season": {"year": 2024}, "teamId": "1", "stats": ["20.0"]}]}]}


def test_run_season_type_refreshes_team_and_player_stats_while_season_in_progress(tmp_path: Path) -> None:
    """Team/player season-stats aggregates shift every game of an
    in-progress season, so neither is gated behind the check that decides
    when to mark the season complete - a season in progress would get no
    player season stats locally, not even stale ones. A still-pending game
    must not block either from being fetched."""
    responses: dict[str, Any] = {TEAMS_URL: _teams_response(1)}
    responses[_schedule_url("1")] = _schedule_response(["500", "501"])
    responses[SUMMARY_URL] = lambda params: _game_summary_with_player("500", "10", completed=True) if params["event"] == "500" else _game_summary("501", completed=False, state="pre")
    responses[TEAM_SEASON_STATS_URL_T1] = {"splits": {"categories": [{"stats": [{"name": "blocks", "value": 5.0}]}]}}
    responses[PLAYER_CAREER_STATS_URL_10] = _PLAYER_CAREER_STATS_RESPONSE
    client = FakeClient(responses)
    pipeline = Pipeline(client, tmp_path)
    pipeline.fetch_teams()
    pipeline._run_season_type(2024, 2, pipeline.team_ids())

    assert not storage.is_complete(pipeline._complete_marker(2024, 2))  # still in progress - correct, unchanged
    assert (tmp_path / "team_season_stats" / "season=2024" / "season_type=2" / "team_1.parquet").exists()
    assert (tmp_path / "player_season_stats" / "athlete_10_type_2.parquet").exists()


def test_run_season_type_re_fetches_team_and_player_stats_on_second_pass_while_in_progress(tmp_path: Path) -> None:
    """Once written, team/player season stats are not frozen by their own
    resumability check (file exists -> skip) for the rest of the season:
    while the season type is still in progress, a second pull re-fetches
    both rather than silently keeping stale data, even without --force."""
    responses: dict[str, Any] = {TEAMS_URL: _teams_response(1)}
    responses[_schedule_url("1")] = _schedule_response(["500", "501"])
    responses[SUMMARY_URL] = lambda params: _game_summary_with_player("500", "10", completed=True) if params["event"] == "500" else _game_summary("501", completed=False, state="pre")
    responses[TEAM_SEASON_STATS_URL_T1] = {"splits": {"categories": [{"stats": [{"name": "blocks", "value": 5.0}]}]}}
    responses[PLAYER_CAREER_STATS_URL_10] = _PLAYER_CAREER_STATS_RESPONSE
    client = FakeClient(responses)
    pipeline = Pipeline(client, tmp_path)
    pipeline.fetch_teams()
    team_ids = pipeline.team_ids()
    pipeline._run_season_type(2024, 2, team_ids)

    team_calls_before = sum(1 for url, _ in client.calls if url == TEAM_SEASON_STATS_URL_T1)
    player_calls_before = sum(1 for url, _ in client.calls if url == PLAYER_CAREER_STATS_URL_10)
    pipeline._run_season_type(2024, 2, team_ids)
    team_calls_after = sum(1 for url, _ in client.calls if url == TEAM_SEASON_STATS_URL_T1)
    player_calls_after = sum(1 for url, _ in client.calls if url == PLAYER_CAREER_STATS_URL_10)

    assert team_calls_after > team_calls_before
    assert player_calls_after > player_calls_before


def test_athlete_ids_for_scoped_to_season_and_type(tmp_path: Path) -> None:
    """Athlete discovery scans one season_type's directory, not the whole
    season across all season_types combined - both more correct (no
    cross-type leakage) and cheaper to scan."""
    from association.fetch import storage as storage_mod

    storage_mod.write_rows(
        tmp_path / "player_box_stats" / "season=2024" / "season_type=2" / "event_1.parquet",
        [{"athlete_id": "10", "event_id": "1"}],
    )
    storage_mod.write_rows(
        tmp_path / "player_box_stats" / "season=2024" / "season_type=3" / "event_2.parquet",
        [{"athlete_id": "99", "event_id": "2"}],
    )
    client = FakeClient({})
    pipeline = Pipeline(client, tmp_path)
    assert pipeline.athlete_ids_for(2024, 2) == ["10"]
    assert pipeline.athlete_ids_for(2024, 3) == ["99"]


def test_fetch_team_season_stats_skips_network_for_preseason(tmp_path: Path) -> None:
    """ESPN has no team season stats for preseason (season_type=1) - confirmed
    live, the endpoint returns no data for every team/season. With no
    resulting file to ever skip against, every run would re-hit the network
    for nothing. Must short-circuit before the request, not after."""
    client = FakeClient({})  # any URL lookup would return None and fail loudly if hit unexpectedly
    pipeline = Pipeline(client, tmp_path)
    pipeline.fetch_team_season_stats(2024, 1, "1")
    assert client.calls == []
    assert not (tmp_path / "team_season_stats" / "season=2024" / "season_type=1" / "team_1.parquet").exists()


def test_fetch_team_season_stats_still_fetches_for_regular_and_postseason(tmp_path: Path) -> None:
    responses = {
        "https://sports.core.api.espn.com/v2/sports/basketball/leagues/nba/seasons/2024/types/2/teams/1/statistics": {"splits": {"categories": [{"stats": [{"name": "blocks", "value": 5.0}]}]}}
    }
    client = FakeClient(responses)
    pipeline = Pipeline(client, tmp_path)
    pipeline.fetch_team_season_stats(2024, 2, "1")
    assert len(client.calls) == 1
    assert (tmp_path / "team_season_stats" / "season=2024" / "season_type=2" / "team_1.parquet").exists()


def test_fetch_team_season_stats_force_refresh_bypasses_existing_file(tmp_path: Path) -> None:
    responses = {TEAM_SEASON_STATS_URL_T1: {"splits": {"categories": [{"stats": [{"name": "blocks", "value": 5.0}]}]}}}
    client = FakeClient(responses)
    pipeline = Pipeline(client, tmp_path)
    pipeline.fetch_team_season_stats(2024, 2, "1")
    calls_before = len(client.calls)

    pipeline.fetch_team_season_stats(2024, 2, "1")  # no force_refresh - skips as before
    assert len(client.calls) == calls_before

    pipeline.fetch_team_season_stats(2024, 2, "1", force_refresh=True)
    assert len(client.calls) > calls_before


def test_fetch_player_season_stats_force_refresh_bypasses_existing_file(tmp_path: Path) -> None:
    responses = {PLAYER_CAREER_STATS_URL_10: _PLAYER_CAREER_STATS_RESPONSE}
    client = FakeClient(responses)
    pipeline = Pipeline(client, tmp_path)
    pipeline.fetch_player_season_stats("10", 2)
    calls_before = len(client.calls)

    pipeline.fetch_player_season_stats("10", 2)  # no force_refresh - skips as before
    assert len(client.calls) == calls_before

    pipeline.fetch_player_season_stats("10", 2, force_refresh=True)
    assert len(client.calls) > calls_before


# The career endpoint served this shape for 53 of the warehouse's player files:
# an averages category and nothing else, so every counting total on the line
# came out NULL. Seth Curry's 2025 is the real row - `avgPoints` 6.5, 68 games,
# and 444 points that only the per-season endpoint will say.
_AVERAGES_ONLY_CAREER_RESPONSE = {
    "categories": [
        {
            "name": "averages",
            "names": ["gamesPlayed", "avgPoints"],
            "displayNames": ["GP", "PTS"],
            "descriptions": ["Games Played", "Points Per Game"],
            "statistics": [{"season": {"year": 2025}, "teamId": "30", "position": "G", "stats": ["68", "6.5"]}],
        }
    ]
}
# The same season served the way ESPN serves an unbroken one: a totals category
# beside the averages, which the parser merges on (season, teamId).
_PLAYER_CAREER_STATS_RESPONSE_WITH_TOTALS = {
    "categories": [
        _AVERAGES_ONLY_CAREER_RESPONSE["categories"][0],
        {
            "name": "totals",
            "names": ["points"],
            "displayNames": ["PTS"],
            "descriptions": ["Points"],
            "statistics": [{"season": {"year": 2025}, "teamId": "30", "stats": ["444"]}],
        },
    ]
}
SEASON_TOTALS_URL_2025 = "https://sports.core.api.espn.com/v2/sports/basketball/leagues/nba/seasons/2025/types/2/athletes/10/statistics"
_SEASON_TOTALS_RESPONSE = {
    "splits": {
        "categories": [
            {
                "name": "general",
                "stats": [
                    {"name": "gamesPlayed", "displayName": "GP", "value": 68.0, "displayValue": "68"},
                    {"name": "points", "displayName": "PTS", "value": 444.0, "displayValue": "444"},
                ],
            }
        ]
    }
}


def _written_season_rows(tmp_path: Path) -> list[dict]:
    path = tmp_path / "player_season_stats" / "athlete_10_type_2.parquet"
    return ds.dataset(str(path), format="parquet").to_table().to_pylist()


def test_fetch_player_season_stats_repairs_a_line_served_without_totals(tmp_path: Path) -> None:
    """ESPN's career endpoint sometimes answers with only its averages
    category; written as-is and checkpointed, the line keeps `avgPoints`
    beside a NULL `points` (246 real season lines), and no later pull looks
    at it again."""
    client = FakeClient({PLAYER_CAREER_STATS_URL_10: _AVERAGES_ONLY_CAREER_RESPONSE, SEASON_TOTALS_URL_2025: _SEASON_TOTALS_RESPONSE})
    pipeline = Pipeline(client, tmp_path)
    pipeline.fetch_player_season_stats("10", 2)

    rows = _written_season_rows(tmp_path)
    assert len(rows) == 1
    assert rows[0]["points"] == 444
    assert rows[0]["avgPoints"] == 6.5


def test_fetch_player_season_stats_makes_no_repair_request_when_the_totals_are_there(tmp_path: Path) -> None:
    """The repair is charged only where a line is actually broken: a complete
    career payload must cost exactly the one request it always did."""
    client = FakeClient({PLAYER_CAREER_STATS_URL_10: _PLAYER_CAREER_STATS_RESPONSE_WITH_TOTALS})
    pipeline = Pipeline(client, tmp_path)
    pipeline.fetch_player_season_stats("10", 2)

    assert [url for url, _ in client.calls] == [PLAYER_CAREER_STATS_URL_10]
    assert _written_season_rows(tmp_path)[0]["points"] == 444


def test_fetch_player_season_stats_leaves_a_line_null_when_the_season_endpoint_has_nothing(tmp_path: Path) -> None:
    """ESPN answers 404 for a season it holds nothing for (every one of the
    all-NULL 1977-1983 combined rows), which the client returns as None. The
    line stays NULL rather than the pull failing or inventing a figure."""
    client = FakeClient({PLAYER_CAREER_STATS_URL_10: _AVERAGES_ONLY_CAREER_RESPONSE})  # the totals URL returns None
    pipeline = Pipeline(client, tmp_path)
    pipeline.fetch_player_season_stats("10", 2)

    assert SEASON_TOTALS_URL_2025 in [url for url, _ in client.calls]
    assert _written_season_rows(tmp_path)[0].get("points") is None


NET_POINTS_PLAYER_URL = "https://nfl-player-metrics.s3.amazonaws.com/net-pts/nba_net_pts_data.json"
NET_POINTS_PLAYER_100_URL = "https://nfl-player-metrics.s3.amazonaws.com/net-pts/nba_net_pts100_data.json"
NET_POINTS_TEAM_URL = "https://espnanalytics.com/api/team-data"
# One season (2023-24) of ESPN Analytics' team data, a row in each block the pipeline writes.
TEAM_DATA_2024 = {
    "team4f": '{"teamId": {"0": "T1"}, "Side": {"0": "Total"}, "season": {"0": 2023}}',
    "team_stats": '{"tmName": {"0": "T1"}, "GAMES_PLAYED": {"0": 82}}',
    "plyr_stats": '{"PLYR_ID": {"0": 77}, "DISPLAY_NAME": {"0": "Nobody Known"}, "TEAM_NAME": {"0": "T1"}}',
}


def test_fetch_net_points_writes_one_file_per_season_and_type(tmp_path: Path) -> None:
    responses: dict[str, Any] = {
        TEAMS_URL: _teams_response(2),  # team "1" -> abbreviation "T1"
        NET_POINTS_PLAYER_URL: [
            {"dot_com_id": 10, "tm": "T1", "min_season": 2023, "seasonType": "Regular Season", "net_pts_games": 50, "overall": 1.0},
            {"dot_com_id": 11, "tm": "T2", "min_season": 2023, "seasonType": "Playoffs", "net_pts_games": 10, "overall": 2.0},
        ],
        NET_POINTS_TEAM_URL: TEAM_DATA_2024,
    }
    client = FakeClient(responses)
    pipeline = Pipeline(client, tmp_path)
    pipeline.fetch_teams()
    pipeline.fetch_net_points([2024])

    assert (tmp_path / "net_points_player" / "season=2024" / "regular_season.parquet").exists()
    assert (tmp_path / "net_points_player" / "season=2024" / "playoffs.parquet").exists()
    assert (tmp_path / "net_points_team" / "season=2024" / "net_points_team.parquet").exists()


def test_fetch_net_points_merges_per_100_possession_rate_file(tmp_path: Path) -> None:
    """nba_net_pts100_data.json is a second, separate request against the same
    public bucket - confirmed live it's fetched only when espnanalytics.com's
    own "Net Points / 100 Poss" toggle is used, not computed client-side."""
    responses: dict[str, Any] = {
        TEAMS_URL: _teams_response(1),
        NET_POINTS_PLAYER_URL: [{"dot_com_id": 10, "tm": "T1", "min_season": 2023, "seasonType": "Regular Season", "net_pts_games": 50, "overall": 1.0}],
        NET_POINTS_PLAYER_100_URL: [
            {
                "dot_com_id": 10,
                "min_season": 2023,
                "seasonType": "Regular Season",
                "tNet100": 3.3,
                "oNet100": 2.2,
                "dNet100": 1.1,
                "totMin": 1500,
            }
        ],
        NET_POINTS_TEAM_URL: TEAM_DATA_2024,
    }
    client = FakeClient(responses)
    pipeline = Pipeline(client, tmp_path)
    pipeline.fetch_teams()
    pipeline.fetch_net_points([2024])

    table = ds.dataset(str(tmp_path / "net_points_player" / "season=2024" / "regular_season.parquet")).to_table()
    row = table.to_pylist()[0]
    assert row["overall_per_100_poss"] == 3.3
    assert row["offense_per_100_poss"] == 2.2
    assert row["defense_per_100_poss"] == 1.1
    assert row["total_minutes"] == 1500


def test_fetch_net_points_skips_writing_files_already_on_disk(tmp_path: Path) -> None:
    responses: dict[str, Any] = {
        TEAMS_URL: _teams_response(1),
        NET_POINTS_PLAYER_URL: [{"dot_com_id": 10, "tm": "T1", "min_season": 2023, "seasonType": "Regular Season", "net_pts_games": 50, "overall": 1.0}],
        NET_POINTS_TEAM_URL: TEAM_DATA_2024,
    }
    client = FakeClient(responses)
    pipeline = Pipeline(client, tmp_path)
    pipeline.fetch_teams()
    pipeline.fetch_net_points([2024])

    player_file = tmp_path / "net_points_player" / "season=2024" / "regular_season.parquet"
    written_at = player_file.stat().st_mtime_ns
    pipeline.fetch_net_points([2024])
    assert player_file.stat().st_mtime_ns == written_at  # not rewritten - still resumable on the write side


def test_fetch_net_points_force_overwrites(tmp_path: Path) -> None:
    responses: dict[str, Any] = {
        TEAMS_URL: _teams_response(1),
        NET_POINTS_PLAYER_URL: [{"dot_com_id": 10, "tm": "T1", "min_season": 2023, "seasonType": "Regular Season", "net_pts_games": 50, "overall": 1.0}],
        NET_POINTS_TEAM_URL: TEAM_DATA_2024,
    }
    client = FakeClient(responses)
    pipeline = Pipeline(client, tmp_path, force=True)
    pipeline.fetch_teams()
    pipeline.fetch_net_points([2024])
    pipeline.fetch_net_points([2024])  # must not raise even with --force
    assert (tmp_path / "net_points_player" / "season=2024" / "regular_season.parquet").exists()


def test_a_season_of_the_flat_file_is_rewritten_only_when_its_rows_changed(tmp_path: Path, monkeypatch: Any) -> None:
    """NetPoints values shift daily while a season is in progress, so the
    season file, once written, is not frozen for the rest of that season
    without --force - same reasoning as fetch_standings/fetch_power_index
    below."""
    monkeypatch.setattr("association.fetch.pipeline.current_season", lambda: 2024)
    responses: dict[str, Any] = {
        TEAMS_URL: _teams_response(1),
        NET_POINTS_PLAYER_URL: [
            {"dot_com_id": 10, "tm": "T1", "min_season": 2022, "seasonType": "Regular Season", "net_pts_games": 50, "overall": 1.0},
            {"dot_com_id": 10, "tm": "T1", "min_season": 2023, "seasonType": "Regular Season", "net_pts_games": 50, "overall": 2.0},
        ],
        NET_POINTS_TEAM_URL: TEAM_DATA_2024,
    }
    client = FakeClient(responses)
    pipeline = Pipeline(client, tmp_path)
    pipeline.fetch_teams()
    pipeline.fetch_net_points([2023, 2024])

    past_file = tmp_path / "net_points_player" / "season=2023" / "regular_season.parquet"  # min_season 2022 -> season 2023, in the past
    current_file = tmp_path / "net_points_player" / "season=2024" / "regular_season.parquet"  # min_season 2023 -> season 2024, "current"
    past_written_at = past_file.stat().st_mtime_ns
    current_written_at = current_file.stat().st_mtime_ns

    time.sleep(0.01)  # guarantee a distinguishable mtime if the file IS rewritten
    pipeline.fetch_net_points([2023, 2024])
    assert (past_file.stat().st_mtime_ns, current_file.stat().st_mtime_ns) == (past_written_at, current_written_at)  # the files stand at the source

    # ESPN re-uploads the flat file with one season's figure moved: that
    # season is rewritten, the other, whose rows are the same, is not.
    client.versions[NET_POINTS_PLAYER_URL] = "v2"
    responses[NET_POINTS_PLAYER_URL][1]["overall"] = 2.5
    pipeline.fetch_net_points([2023, 2024])
    assert past_file.stat().st_mtime_ns == past_written_at
    assert current_file.stat().st_mtime_ns > current_written_at
    assert pq.read_table(current_file).to_pylist()[0]["overall"] == 2.5

    # A season pulled alone later is still compared with the file as it is now:
    # the version is kept per season, not for the file.
    responses[NET_POINTS_PLAYER_URL][0]["overall"] = 1.5
    client.versions[NET_POINTS_PLAYER_URL] = "v3"
    pipeline.fetch_net_points([2024])
    pipeline.fetch_net_points([2023])
    assert pq.read_table(past_file).to_pylist()[0]["overall"] == 1.5


# ---------------- NetPoints fingerprint ----------------


def _fingerprint_url(start_year: int) -> str:
    return f"https://nfl-player-metrics.s3.amazonaws.com/net-pts/fingerprint-files/nbafingerprint_{start_year}.json"


def _raise_403(params: Any) -> Any:
    from types import SimpleNamespace

    raise cf_requests.exceptions.HTTPError("403 Forbidden", response=SimpleNamespace(status_code=403))


def test_fetch_net_points_fingerprint_writes_matched_players(tmp_path: Path) -> None:
    _write_players_fixture(tmp_path, [{"athlete_id": "1966", "display_name": "LeBron James"}])
    responses: dict[str, Any] = {
        TEAMS_URL: _teams_response(1),
        _fingerprint_url(2025): {"2544": {"season": 2025, "displayName": "LeBron James", "2pt_oNetPts": 140.9}},
    }
    client = FakeClient(responses)
    pipeline = Pipeline(client, tmp_path)
    pipeline.fetch_teams()
    pipeline.fetch_net_points_fingerprint(2026)

    path = tmp_path / "net_points_player_fingerprint" / "season=2026" / "fingerprint.parquet"
    assert path.exists()
    table = ds.dataset(str(path), format="parquet").to_table()
    assert table.to_pylist()[0]["athlete_id"] == "1966"
    assert table.to_pylist()[0]["two_pt_o_net_pts"] == 140.9


def test_fetch_net_points_fingerprint_treats_403_as_no_data(tmp_path: Path) -> None:
    """A season with no fingerprint file yet (hasn't started, or older than
    NetPoints' floor) returns 403 from this bucket - confirmed live, unlike
    the 404/400 every espn.com endpoint uses for missing data. Must not raise."""
    responses: dict[str, Any] = {TEAMS_URL: _teams_response(1), _fingerprint_url(2026): _raise_403}
    client = FakeClient(responses)
    pipeline = Pipeline(client, tmp_path)
    pipeline.fetch_teams()
    pipeline.fetch_net_points_fingerprint(2027)  # must not raise
    assert not (tmp_path / "net_points_player_fingerprint" / "season=2027").exists()


def test_a_fingerprint_file_is_downloaded_again_only_when_the_source_rewrote_it(tmp_path: Path) -> None:
    """ESPN re-uploaded every season's fingerprint file on 2026-10-21, and
    2024-25's then differed from the rows on disk for every player: a finished
    season skipped for good was stale for good. Each pull asks for the file by
    the version held - nothing is downloaded or rewritten while it stands,
    finished season or not, and a rewritten file replaces the rows."""
    _write_players_fixture(tmp_path, [{"athlete_id": "1966", "display_name": "LeBron James"}])
    responses: dict[str, Any] = {
        TEAMS_URL: _teams_response(1),
        _fingerprint_url(2022): {"2544": {"season": 2022, "displayName": "LeBron James", "2pt_oNetPts": 1.0}},
        _fingerprint_url(2023): {"2544": {"season": 2023, "displayName": "LeBron James", "2pt_oNetPts": 2.0}},
    }
    client = FakeClient(responses)
    pipeline = Pipeline(client, tmp_path)
    pipeline.fetch_teams()
    pipeline.fetch_net_points_fingerprint(2023)
    pipeline.fetch_net_points_fingerprint(2024)
    past_file = tmp_path / "net_points_player_fingerprint" / "season=2023" / "fingerprint.parquet"
    current_file = tmp_path / "net_points_player_fingerprint" / "season=2024" / "fingerprint.parquet"
    written_at = (past_file.stat().st_mtime_ns, current_file.stat().st_mtime_ns)

    time.sleep(0.01)  # guarantee a distinguishable mtime if a file IS rewritten
    client.downloads.clear()
    pipeline.written.clear()
    pipeline.fetch_net_points_fingerprint(2023)
    pipeline.fetch_net_points_fingerprint(2024)
    assert client.downloads == []  # both asked, both unchanged
    assert (past_file.stat().st_mtime_ns, current_file.stat().st_mtime_ns) == written_at
    assert pipeline.written == set()

    client.versions[_fingerprint_url(2022)] = "v2"
    responses[_fingerprint_url(2022)] = {"2544": {"season": 2022, "displayName": "LeBron James", "2pt_oNetPts": 5.0}}
    pipeline.fetch_net_points_fingerprint(2023)
    pipeline.fetch_net_points_fingerprint(2024)
    assert client.downloads == [_fingerprint_url(2022)]
    assert pq.read_table(past_file).to_pylist()[0]["two_pt_o_net_pts"] == 5.0
    assert current_file.stat().st_mtime_ns == written_at[1]


# ---------------- NetPoints daily (per-game) ----------------


class FakeDailyClient:
    """Stand-in for NetPointsDailyClient - no Cognito/S3, canned responses by date.

    Every date's objects are served as `version`; a test moves it to say ESPN
    rewrote them. `calls` are the dates asked, `downloads` the ones answered
    with a body rather than "unchanged"."""

    def __init__(self, responses: dict[str, Any], skills: dict[str, Any] | None = None) -> None:
        self.responses = responses
        self.skills = skills or {}
        self.version = "v1"
        self.calls: list[str] = []
        self.skill_calls: list[str] = []
        self.downloads: list[str] = []

    def _serve(self, data: Any, date: str, version: str | None) -> Fetched | None:
        if data is None:
            return Fetched(None, None)
        if version == self.version:
            return None
        self.downloads.append(date)
        return Fetched(data, self.version)

    def get_daily(self, date: str, season_folder: int, version: str | None = None) -> Fetched | None:
        self.calls.append(date)
        return self._serve(self.responses.get(date), date, version)

    def get_daily_players(self, date: str, season_folder: int, version: str | None = None) -> Fetched | None:
        self.skill_calls.append(date)
        return self._serve(self.skills.get(date), date, version)


class ThreadRecordingDailyClient(FakeDailyClient):
    """FakeDailyClient that also records which thread each date ran on, and
    holds each one long enough that a serial loop cannot look concurrent."""

    def __init__(self) -> None:
        super().__init__({})
        self.threads: set[str] = set()
        self._lock = threading.Lock()

    def get_daily(self, date: str, season_folder: int, version: str | None = None) -> Fetched | None:
        time.sleep(0.02)
        with self._lock:
            self.threads.add(threading.current_thread().name)
            self.calls.append(date)
        return Fetched(None, None)

    def get_daily_players(self, date: str, season_folder: int, version: str | None = None) -> Fetched | None:
        with self._lock:
            self.skill_calls.append(date)
        return Fetched(None, None)


def _write_games_fixture(data_dir: Path, rows: list[dict]) -> None:
    storage.write_rows(data_dir / "games" / "f.parquet", rows)


def _write_players_fixture(data_dir: Path, rows: list[dict]) -> None:
    storage.write_rows(data_dir / "players" / "f.parquet", rows)


def _write_box_fixture(data_dir: Path, rows: list[dict]) -> None:
    storage.write_rows(data_dir / "player_box_stats" / "f.parquet", rows)


def test_net_points_game_index_covers_home_and_away(tmp_path: Path) -> None:
    _write_games_fixture(
        tmp_path,
        [{"event_id": "1", "season": 2026, "season_type": 2, "date": "2026-04-12T22:00Z", "home_team_id": "18", "away_team_id": "30"}],
    )
    pipeline = Pipeline(FakeClient({}), tmp_path)
    index = pipeline._net_points_game_index()
    assert index.resolve("18", "2026-04-12") == ("1", 2026, 2)
    assert index.resolve("30", "2026-04-12") == ("1", 2026, 2)


def test_net_points_game_index_reads_the_date_espn_stored_the_tip_at(tmp_path: Path) -> None:
    """A 7:30pm Eastern tip is 23:30Z the same day and a 9pm one is 02:00Z the
    next, so the UTC date the pipeline reads off disk is not the date NetPoints
    files the game under. Built through the index, both land on the Eastern
    date the file is named for."""
    _write_games_fixture(
        tmp_path,
        [
            {"event_id": "early", "season": 2026, "season_type": 2, "date": "2026-04-12T23:30Z", "home_team_id": "18", "away_team_id": "30"},
            {"event_id": "late", "season": 2026, "season_type": 2, "date": "2026-04-14T02:00Z", "home_team_id": "18", "away_team_id": "2"},
        ],
    )
    index = Pipeline(FakeClient({}), tmp_path)._net_points_game_index()
    assert index.resolve("18", "2026-04-12") == ("early", 2026, 2)
    assert index.resolve("18", "2026-04-13") == ("late", 2026, 2)


def test_name_to_athlete_id_drops_ambiguous_names(tmp_path: Path) -> None:
    _write_players_fixture(
        tmp_path,
        [
            {"athlete_id": "1", "display_name": "Unique Player"},
            {"athlete_id": "2", "display_name": "Duplicate Name"},
            {"athlete_id": "3", "display_name": "Duplicate Name"},
        ],
    )
    pipeline = Pipeline(FakeClient({}), tmp_path)
    mapping = pipeline._name_to_athlete_id()
    assert mapping == {"Unique Player": "1"}


def test_name_to_athlete_id_resolves_a_pair_that_shares_a_game(tmp_path: Path) -> None:
    """ISSUES.md #101: a name shared by exactly two ids is not automatically
    ambiguous. ESPN's own duplicate-id fault (DATA.md, "ESPN files one player
    under two athlete ids in the same box score") files one real person under
    two ids that appear in the SAME team's box score for the SAME game - the
    same proof fetch/repairs/duplicate_athletes.py uses to merge them at load
    time. The established id (more games with real minutes) wins, the same
    tiebreak that module's own ranking uses."""
    _write_players_fixture(
        tmp_path,
        [
            {"athlete_id": "3191", "display_name": "Corey Brewer"},
            {"athlete_id": "4415554", "display_name": "Corey Brewer"},
        ],
    )
    _write_box_fixture(
        tmp_path,
        [
            {"event_id": "1", "team_id": "18", "athlete_id": "3191", "minutes": 32},
            {"event_id": "1", "team_id": "18", "athlete_id": "4415554", "minutes": None},
            {"event_id": "2", "team_id": "18", "athlete_id": "3191", "minutes": 28},
        ],
    )
    pipeline = Pipeline(FakeClient({}), tmp_path)
    assert pipeline._name_to_athlete_id() == {"Corey Brewer": "3191"}


def test_name_to_athlete_id_leaves_a_pair_that_never_shares_a_game(tmp_path: Path) -> None:
    """The mirror case: two different people who happen to share a name
    (#21) never appear in the same team's box score for the same game, so
    nothing here can tell them apart from a real duplicate id, and the name
    stays dropped rather than guessed."""
    _write_players_fixture(
        tmp_path,
        [
            {"athlete_id": "1", "display_name": "Shared Name"},
            {"athlete_id": "2", "display_name": "Shared Name"},
        ],
    )
    _write_box_fixture(
        tmp_path,
        [
            {"event_id": "1", "team_id": "18", "athlete_id": "1", "minutes": 20},
            {"event_id": "2", "team_id": "25", "athlete_id": "2", "minutes": 18},
        ],
    )
    pipeline = Pipeline(FakeClient({}), tmp_path)
    assert pipeline._name_to_athlete_id() == {}


def test_name_to_athlete_id_prefers_more_total_rows_when_neither_has_minutes(tmp_path: Path) -> None:
    """Both sides of a duplicate pair can be minutes-less (an explicit DNP
    beside ESPN's fabricated all-zero blank, per DATA.md) - the tiebreak then
    falls to the id with more games recorded, the same order
    duplicate_athletes_sql's ranking uses."""
    _write_players_fixture(
        tmp_path,
        [
            {"athlete_id": "1008", "display_name": "Ken Johnson"},
            {"athlete_id": "1972", "display_name": "Ken Johnson"},
        ],
    )
    _write_box_fixture(
        tmp_path,
        [
            {"event_id": "1", "team_id": "5", "athlete_id": "1008", "minutes": None},
            {"event_id": "1", "team_id": "5", "athlete_id": "1972", "minutes": None},
            {"event_id": "2", "team_id": "5", "athlete_id": "1972", "minutes": None},
        ],
    )
    pipeline = Pipeline(FakeClient({}), tmp_path)
    assert pipeline._name_to_athlete_id() == {"Ken Johnson": "1972"}


def test_name_to_athlete_id_still_drops_a_name_shared_by_three_or_more(tmp_path: Path) -> None:
    """The pair-resolution rule is exactly for a two-way split - a name held
    by three or more locally-known players stays dropped even if two of the
    three happen to share a game, matching duplicate_athletes_sql's own
    `HAVING COUNT(DISTINCT athlete_id) = 2` group definition."""
    _write_players_fixture(
        tmp_path,
        [
            {"athlete_id": "1", "display_name": "Shared Name"},
            {"athlete_id": "2", "display_name": "Shared Name"},
            {"athlete_id": "3", "display_name": "Shared Name"},
        ],
    )
    _write_box_fixture(
        tmp_path,
        [
            {"event_id": "1", "team_id": "18", "athlete_id": "1", "minutes": 20},
            {"event_id": "1", "team_id": "18", "athlete_id": "2", "minutes": None},
        ],
    )
    pipeline = Pipeline(FakeClient({}), tmp_path)
    assert pipeline._name_to_athlete_id() == {}


def test_fetch_net_points_daily_writes_resolved_rows(tmp_path: Path) -> None:
    _write_games_fixture(
        tmp_path,
        [{"event_id": "1", "season": 2026, "season_type": 2, "date": "2026-04-12T22:00Z", "home_team_id": "18", "away_team_id": "30"}],
    )
    _write_players_fixture(tmp_path, [{"athlete_id": "9", "display_name": "Test Player"}])
    client = FakeClient({TEAMS_URL: _teams_response(1)})
    client.responses[TEAMS_URL] = {"sports": [{"leagues": [{"teams": [{"team": {"id": "18", "abbreviation": "NY"}}]}]}]}
    pipeline = Pipeline(client, tmp_path)
    pipeline.fetch_teams()
    pipeline._net_points_daily_client = FakeDailyClient(
        {
            "2026-04-12": {
                "player_box": [{"tmName": "NYK", "displayName": "Test Player", "oNetPts": 1.0, "dNetPts": 2.0, "tNetPts": 3.0}],
                "team_box": [{"tmName": "NYK", "netPts2s": 1.0}],
            }
        }
    )

    pipeline.fetch_net_points_daily()

    player_file = tmp_path / "net_points_player_game" / "season=2026" / "date=2026-04-12.parquet"
    team_file = tmp_path / "net_points_team_game" / "season=2026" / "date=2026-04-12.parquet"
    assert player_file.exists()
    assert team_file.exists()
    assert storage.exists(player_file)


def test_a_date_with_no_file_is_asked_again_and_one_whose_rows_resolve_to_nothing_is_not_downloaded_again(tmp_path: Path) -> None:
    """A date ESPN has published nothing for holds no version, so every run
    asks for it again (a file published late is then found). A date whose
    file is there but whose rows all fail to resolve writes no parquet
    (storage.write_rows([]) is a no-op) and still keeps the version it read:
    asked again, answered "unchanged", never downloaded twice."""
    _write_games_fixture(
        tmp_path,
        [{"event_id": "1", "season": 2026, "season_type": 2, "date": "2026-04-12T22:00Z", "home_team_id": "18", "away_team_id": "30"}],
    )
    _write_players_fixture(tmp_path, [])
    client = FakeClient({TEAMS_URL: {"sports": [{"leagues": [{"teams": [{"team": {"id": "18", "abbreviation": "NY"}}]}]}]}})
    pipeline = Pipeline(client, tmp_path)
    pipeline.fetch_teams()
    unresolved = {"player_box": [{"tmName": "ZZZ", "displayName": "Nobody"}], "team_box": [{"tmName": "ZZZ"}]}
    fake_daily = FakeDailyClient({"2026-04-11": None, "2026-04-12": unresolved})  # nothing published for the 11th
    pipeline._net_points_daily_client = fake_daily

    pipeline.fetch_net_points_daily()
    assert fake_daily.calls == ["2026-04-11", "2026-04-12"]
    assert fake_daily.skill_calls == ["2026-04-11", "2026-04-12"]
    assert fake_daily.downloads == ["2026-04-12"]
    assert pipeline.written == {"teams"}

    pipeline.fetch_net_points_daily()
    assert fake_daily.calls == ["2026-04-11", "2026-04-12"] * 2
    assert fake_daily.downloads == ["2026-04-12"]  # the 12th stands at the source


def test_fetch_net_points_daily_runs_dates_through_the_pool(tmp_path: Path) -> None:
    """The loop is S3 round trips and spends its time waiting - 0.3 dates a
    second serially against 12 with a pool. Asserted as the threads
    actually used rather than as elapsed time, which would be a flake.

    Every date must still be fetched exactly once: the markers that make a
    pull cheap to re-run are written per date, from whichever worker got it.
    """
    _write_games_fixture(
        tmp_path,
        [{"event_id": str(day), "season": 2026, "season_type": 2, "date": f"2026-04-{day:02d}T22:00Z", "home_team_id": "18", "away_team_id": "30"} for day in range(12, 20)],
    )
    _write_players_fixture(tmp_path, [])
    client = FakeClient({TEAMS_URL: {"sports": [{"leagues": [{"teams": [{"team": {"id": "18", "abbreviation": "NY"}}]}]}]}})
    pipeline = Pipeline(client, tmp_path, workers=4)
    pipeline.fetch_teams()
    fake_daily = ThreadRecordingDailyClient()
    pipeline._net_points_daily_client = fake_daily

    pipeline.fetch_net_points_daily()

    dates = [f"2026-04-{day:02d}" for day in range(11, 20)]
    assert sorted(fake_daily.calls) == dates
    assert sorted(fake_daily.skill_calls) == dates
    assert len(fake_daily.threads) > 1, "every date ran on one thread - the pool is not being used"


def test_net_points_dates_and_seasons_includes_day_before_each_local_date(tmp_path: Path) -> None:
    """Confirmed live: a Lakers game with no OTHER local game on the literal
    calendar day before it would never be fetched at all - its true
    NetPoints label (ESPN date minus one) is not in the fetch set unless
    every local date's day-before is included too."""
    _write_games_fixture(tmp_path, [{"event_id": "1", "season": 2026, "season_type": 2, "date": "2025-11-29T03:00Z", "home_team_id": "13", "away_team_id": "6"}])
    pipeline = Pipeline(FakeClient({}), tmp_path)
    dates = pipeline._net_points_dates_and_seasons()
    assert dates == {"2025-11-29": 2026, "2025-11-28": 2026}


def test_net_points_dates_and_seasons_prefers_real_season_over_derived_one(tmp_path: Path) -> None:
    """If the day before a local date is ALSO independently a real local date
    (the common case - most days have games), its own real season must win,
    not the derived value from the following day."""
    _write_games_fixture(
        tmp_path,
        [
            {"event_id": "1", "season": 2019, "season_type": 3, "date": "2019-06-14T00:00Z", "home_team_id": "13", "away_team_id": "6"},
            {"event_id": "2", "season": 2020, "season_type": 1, "date": "2019-06-15T00:00Z", "home_team_id": "13", "away_team_id": "6"},
        ],
    )
    pipeline = Pipeline(FakeClient({}), tmp_path)
    dates = pipeline._net_points_dates_and_seasons()
    assert dates["2019-06-14"] == 2019  # its own real season, not season 2020 derived from the 15th


# ---------------- standings / power index: in-season refresh ----------------

STANDINGS_URL = "https://site.api.espn.com/apis/v2/sports/basketball/nba/standings"
POWER_INDEX_URL_2023 = "https://sports.core.api.espn.com/v2/sports/basketball/leagues/nba/seasons/2023/powerindex"
POWER_INDEX_URL_2024 = "https://sports.core.api.espn.com/v2/sports/basketball/leagues/nba/seasons/2024/powerindex"


def _standings_response() -> dict:
    return {"children": [{"standings": {"entries": [{"team": {"id": "1"}, "stats": [{"name": "wins", "value": 10.0}]}]}}]}


def _power_index_response(season: int) -> dict:
    return {"items": [{"season": season, "seasonType": 2, "team": {"$ref": "http://x/teams/1?x"}, "stats": [{"name": "bpi", "value": 5.0}]}]}


def test_fetch_standings_refetches_current_season_but_not_a_past_one(tmp_path: Path, monkeypatch: Any) -> None:
    """Standings shift every game of an in-progress season, so they are not
    frozen after the first pull for the rest of that season without
    --force."""
    monkeypatch.setattr("association.fetch.pipeline.current_season", lambda: 2024)
    responses: dict[str, Any] = {STANDINGS_URL: _standings_response()}
    client = FakeClient(responses)
    pipeline = Pipeline(client, tmp_path)
    pipeline.fetch_standings(2023)  # past season
    pipeline.fetch_standings(2024)  # "current" season
    calls_before = len(client.calls)

    pipeline.fetch_standings(2023)
    pipeline.fetch_standings(2024)
    assert len(client.calls) == calls_before + 1  # only the current season re-fetched


def _paged_power_index(season: int, teams: int = 30, season_types: tuple[int, ...] = (2, 3, 5)) -> Any:
    """ESPN's real shape for this endpoint: one row per team per snapshot,
    served 25 at a time behind a `count`/`pageCount` envelope."""
    items = [
        {
            "season": season,
            "seasonType": stype,
            "team": {"$ref": f"http://sports.core.api.espn.com/v2/sports/basketball/leagues/nba/seasons/{season}/teams/{team}?lang=en"},
            "lastUpdated": f"{season}-04-14T00:00Z",
            "stats": [{"name": "bpi", "value": 1.0, "displayName": "BPI", "description": "Basketball Power Index"}],
        }
        for stype in season_types
        for team in range(1, teams + 1)
    ]

    def serve(params: dict | None) -> dict:
        params = params or {}
        size = int(params.get("limit") or 25)
        size = min(size, 25)  # ESPN's page size, whatever we ask for
        page = int(params.get("page") or 1)
        start = (page - 1) * size
        return {
            "count": len(items),
            "pageIndex": page,
            "pageSize": size,
            "pageCount": max(1, -(-len(items) // size)),
            "items": items[start : start + size],
        }

    return serve


def test_fetch_power_index_stores_every_snapshot_not_the_first_page(tmp_path: Path) -> None:
    """ESPN answers `count: 90` in pages of 25, so reading one page stores 25
    of 90 rows a season - 9 distinct teams in 2024 - which reads as ESPN
    having no snapshot for most teams."""
    client = FakeClient({POWER_INDEX_URL_2024: _paged_power_index(2024)})
    pipeline = Pipeline(client, tmp_path)
    pipeline.fetch_power_index(2024)

    table = ds.dataset(tmp_path / "team_power_index", format="parquet").to_table()
    assert table.num_rows == 90, "only the first page was stored"
    assert len(set(table.column("team_id").to_pylist())) == 30
    assert sorted(set(table.column("season_type").to_pylist())) == [2, 3, 5]


def test_fetch_power_index_refetches_current_season_but_not_a_past_one(tmp_path: Path, monkeypatch: Any) -> None:
    """Same reasoning as fetch_standings above - BPI/projected wins shift every
    game of an in-progress season."""
    monkeypatch.setattr("association.fetch.pipeline.current_season", lambda: 2024)
    responses: dict[str, Any] = {
        POWER_INDEX_URL_2023: _power_index_response(2023),
        POWER_INDEX_URL_2024: _power_index_response(2024),
    }
    client = FakeClient(responses)
    pipeline = Pipeline(client, tmp_path)
    pipeline.fetch_power_index(2023)  # past season
    pipeline.fetch_power_index(2024)  # "current" season
    calls_before = len(client.calls)

    pipeline.fetch_power_index(2023)
    pipeline.fetch_power_index(2024)
    assert len(client.calls) == calls_before + 1  # only the current season re-fetched


# ---------------- what a run costs when there is nothing to do ----------------


def _net_points_pipeline(tmp_path: Path, **kwargs: Any) -> tuple[Pipeline, FakeClient]:
    responses: dict[str, Any] = {
        TEAMS_URL: _teams_response(1),
        NET_POINTS_PLAYER_URL: [{"dot_com_id": 10, "tm": "T1", "min_season": 2023, "seasonType": "Regular Season", "net_pts_games": 50, "overall": 1.0}],
        NET_POINTS_PLAYER_100_URL: [{"dot_com_id": 10, "min_season": 2023, "seasonType": "Regular Season", "tNet100": 2.0}],
        NET_POINTS_TEAM_URL: TEAM_DATA_2024,
    }
    client = FakeClient(responses)
    pipeline = Pipeline(client, tmp_path, **kwargs)
    pipeline.fetch_teams()
    return pipeline, client


def test_net_points_is_not_downloaded_again_while_the_source_holds_the_same_files(tmp_path: Path, monkeypatch: Any) -> None:
    """The flat files are one league-wide download, so the old code fetched and
    parsed all of them on every run - a pull of one finished season paid for it
    every time, and the rewrite of the CURRENT season's file that followed made
    the warehouse rebuild non-empty, which is where the minute went. A season
    on disk is asked about by the versions its rows were read from: no
    download, no write."""
    monkeypatch.setattr("association.fetch.pipeline.current_season", lambda: 2026)
    pipeline, client = _net_points_pipeline(tmp_path)
    pipeline.fetch_net_points([2024])
    assert (tmp_path / "net_points_player" / "season=2024" / "regular_season.parquet").exists()

    client.downloads.clear()
    pipeline.written.clear()
    pipeline.fetch_net_points([2024])
    assert client.downloads == []  # asked, and answered "unchanged"
    assert pipeline.written == set()


def test_net_points_is_still_downloaded_for_a_season_with_no_file_yet(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr("association.fetch.pipeline.current_season", lambda: 2026)
    pipeline, client = _net_points_pipeline(tmp_path)
    pipeline.fetch_net_points([2024])
    before = len(client.calls)
    pipeline.fetch_net_points([2024, 2025])  # 2025 has nothing on disk
    assert client.calls[before:] != []


def test_net_points_is_still_downloaded_for_the_current_season(tmp_path: Path, monkeypatch: Any) -> None:
    """Values shift daily while a season is in progress; only a finished one
    is safe to consider done."""
    monkeypatch.setattr("association.fetch.pipeline.current_season", lambda: 2024)
    pipeline, client = _net_points_pipeline(tmp_path)
    pipeline.fetch_net_points([2024])
    before = len(client.calls)
    pipeline.fetch_net_points([2024])
    assert client.calls[before:] != []


def test_net_points_is_skipped_entirely_for_seasons_it_cannot_cover(tmp_path: Path) -> None:
    """NetPoints starts at 2018-19. A pull of 2005 must not download the files
    to discover that, every run, forever."""
    pipeline, client = _net_points_pipeline(tmp_path)
    before = len(client.calls)
    pipeline.fetch_net_points([2005])
    assert client.calls[before:] == []
    assert not (tmp_path / "net_points_player").exists()


def test_net_points_writes_only_the_seasons_asked_for(tmp_path: Path, monkeypatch: Any) -> None:
    """A pull of 2024 rewriting 2026's file is what made an "everything is
    already complete" run rebuild the warehouse."""
    monkeypatch.setattr("association.fetch.pipeline.current_season", lambda: 2026)
    responses: dict[str, Any] = {
        TEAMS_URL: _teams_response(1),
        NET_POINTS_PLAYER_URL: [
            {"dot_com_id": 10, "tm": "T1", "min_season": 2023, "seasonType": "Regular Season", "net_pts_games": 50, "overall": 1.0},
            {"dot_com_id": 11, "tm": "T1", "min_season": 2025, "seasonType": "Regular Season", "net_pts_games": 50, "overall": 2.0},
        ],
        NET_POINTS_TEAM_URL: TEAM_DATA_2024,
    }
    pipeline = Pipeline(FakeClient(responses), tmp_path)
    pipeline.fetch_teams()
    pipeline.fetch_net_points([2024])
    assert (tmp_path / "net_points_player" / "season=2024").exists()
    assert not (tmp_path / "net_points_player" / "season=2026").exists()


def test_a_run_records_which_tables_it_wrote(tmp_path: Path, monkeypatch: Any) -> None:
    """The warehouse is rebuilt per table from the whole Parquet tree, so a run
    has to be able to say what changed - and a run that changed nothing has to
    be able to say that too."""
    monkeypatch.setattr("association.fetch.pipeline.current_season", lambda: 2026)
    pipeline, _ = _net_points_pipeline(tmp_path)
    assert pipeline.written == {"teams"}

    pipeline.fetch_net_points([2024])
    assert pipeline.written == {"teams", "net_points_player", "net_points_team", "net_points_team_rates", "net_points_player_components"}


def test_a_second_run_over_finished_seasons_records_nothing_written(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr("association.fetch.pipeline.current_season", lambda: 2026)
    pipeline, client = _net_points_pipeline(tmp_path)
    pipeline.fetch_net_points([2024])

    second = Pipeline(client, tmp_path)
    second.fetch_teams()
    second.fetch_net_points([2024])
    assert second.written == set()


# ---------------- the stat glossary ----------------


def _glossary_keys(tmp_path: Path) -> set[str]:
    table = ds.dataset(str(tmp_path / "stat_glossary" / "stat_glossary.parquet"), format="parquet").to_table()
    return {row["stat_key"] for row in table.to_pylist()}


def test_write_glossary_merges_with_what_is_already_on_disk(tmp_path: Path) -> None:
    """A run only collects glossary entries from the endpoints it actually
    fetched. Overwriting meant a pull that skipped everything checkpointed
    replaced the full glossary with the few keys it happened to see - confirmed
    live, 140 keys down to 94, losing exactly the box-score ones that nothing
    was going to re-derive."""
    first = Pipeline(None, tmp_path)
    first.glossary = {"points": {"stat_key": "points", "description": "points"}, "assists": {"stat_key": "assists", "description": "assists"}}
    first.write_glossary()

    second = Pipeline(None, tmp_path)
    second.glossary = {"wins": {"stat_key": "wins", "description": "wins"}}
    second.write_glossary()

    assert _glossary_keys(tmp_path) == {"points", "assists", "wins"}


def test_write_glossary_prefers_the_freshly_fetched_description(tmp_path: Path) -> None:
    first = Pipeline(None, tmp_path)
    first.glossary = {"points": {"stat_key": "points", "description": "old"}}
    first.write_glossary()

    second = Pipeline(None, tmp_path)
    second.glossary = {"points": {"stat_key": "points", "description": "new"}}
    second.write_glossary()

    table = ds.dataset(str(tmp_path / "stat_glossary" / "stat_glossary.parquet"), format="parquet").to_table()
    assert table.to_pylist() == [{"stat_key": "points", "description": "new"}]


def test_write_glossary_does_not_rewrite_an_unchanged_file(tmp_path: Path) -> None:
    """Otherwise every pull marks stat_glossary as written, and a run with
    nothing new to say rebuilds a warehouse table for no reason."""
    first = Pipeline(None, tmp_path)
    first.glossary = {"points": {"stat_key": "points", "description": "points"}}
    first.write_glossary()

    second = Pipeline(None, tmp_path)
    second.glossary = {"points": {"stat_key": "points", "description": "points"}}
    second.write_glossary()
    assert second.written == set()


def test_write_glossary_with_nothing_collected_leaves_the_file_alone(tmp_path: Path) -> None:
    first = Pipeline(None, tmp_path)
    first.glossary = {"points": {"stat_key": "points", "description": "points"}}
    first.write_glossary()

    second = Pipeline(None, tmp_path)
    second.write_glossary()
    assert _glossary_keys(tmp_path) == {"points"}
    assert second.written == set()


# ---------------- concurrency ----------------


def test_map_runs_every_item_with_workers(tmp_path: Path) -> None:
    pipeline = Pipeline(None, tmp_path, workers=4)
    done: list[int] = []
    lock = threading.Lock()

    def work(item: int) -> None:
        with lock:
            done.append(item)

    pipeline._map(work, list(range(50)), desc="test")
    assert sorted(done) == list(range(50))


def test_map_actually_overlaps_the_work(tmp_path: Path) -> None:
    """The whole point: ESPN answers a cold game summary in ~250-400ms and the
    old loop waited for each one before starting the next, so a pull ran at
    2.4 requests/second against a --rate-limit of 10 that never had to sleep."""
    pipeline = Pipeline(None, tmp_path, workers=4)
    in_flight = 0
    peak = 0
    lock = threading.Lock()
    started = threading.Barrier(4, timeout=5)

    def work(_: int) -> None:
        nonlocal in_flight, peak
        with lock:
            in_flight += 1
            peak = max(peak, in_flight)
        started.wait()  # deadlocks unless four really are in flight at once
        with lock:
            in_flight -= 1

    pipeline._map(work, list(range(8)), desc="test")
    assert peak == 4


def test_map_is_serial_and_pool_free_with_one_worker(tmp_path: Path) -> None:
    """The default path stays exactly the loop it replaced."""
    pipeline = Pipeline(None, tmp_path, workers=1)
    threads: set[int] = set()
    pipeline._map(lambda _: threads.add(threading.get_ident()), list(range(5)), desc="test")
    assert threads == {threading.get_ident()}


def test_map_propagates_the_first_failure(tmp_path: Path) -> None:
    """A failing fetch aborted the pull when this was a plain loop; it still
    must, rather than being swallowed by a future nobody reads."""
    pipeline = Pipeline(None, tmp_path, workers=4)

    def work(item: int) -> None:
        if item == 3:
            raise ValueError("boom")

    with pytest.raises(ValueError, match="boom"):
        pipeline._map(work, list(range(20)), desc="test")


def test_written_and_glossary_survive_concurrent_writers(tmp_path: Path) -> None:
    """Both are mutated by every worker. The glossary's read-modify-write is
    not atomic, and a lost update there is a silently smaller glossary."""
    pipeline = Pipeline(None, tmp_path, workers=8)

    def work(index: int) -> None:
        pipeline._add_glossary([{"stat_key": f"stat{index}", "description": "d"}])
        pipeline._write_rows(tmp_path / "standings" / f"season={index}" / "standings.parquet", [{"a": index}])

    pipeline._map(work, list(range(60)), desc="test")
    assert len(pipeline.glossary) == 60
    assert pipeline.written == {"standings"}


def test_workers_below_one_is_treated_as_serial(tmp_path: Path) -> None:
    assert Pipeline(None, tmp_path, workers=0).workers == 1


def test_name_to_athlete_id_adds_a_reduced_spelling_for_a_suffixed_name(tmp_path: Path) -> None:
    """#112: ESPN says `Jimmy Butler III`, NetPoints says `Jimmy Butler`,
    which without the alias costs him all 498 of his per-game rows. The map
    gains the reduced spelling so the incoming name reaches his id."""
    _write_players_fixture(
        tmp_path,
        [
            {"athlete_id": "6430", "display_name": "Jimmy Butler III"},
            {"athlete_id": "1", "display_name": "Plain Name"},
        ],
    )
    mapping = Pipeline(FakeClient({}), tmp_path)._name_to_athlete_id()
    assert mapping["Jimmy Butler III"] == "6430"
    assert mapping["Jimmy Butler"] == "6430", "the reduced spelling is what NetPoints sends"


def test_name_to_athlete_id_refuses_a_reduced_spelling_two_players_share(tmp_path: Path) -> None:
    """The guard that makes the suffix rule safe at all. ESPN holds fathers and
    sons - `Gary Payton` and `Gary Payton II`, `Tim Hardaway` and `Tim Hardaway
    Jr.`, `Jabari Smith` and `Jabari Smith Jr.` - so dropping the suffix
    collides two real people. 31 keys collide in the live table. Each keeps its
    exact spelling and neither gets the shared one, because nothing on a
    NetPoints row says which of the two it is."""
    _write_players_fixture(
        tmp_path,
        [
            {"athlete_id": "640", "display_name": "Gary Payton"},
            {"athlete_id": "3134903", "display_name": "Gary Payton II"},
            # Two suffixed siblings, so their shared reduced form is nobody's
            # actual name - the only way to isolate this guard, since a
            # reduced form that IS a name is blocked for that reason instead.
            {"athlete_id": "10", "display_name": "Split Family Jr."},
            {"athlete_id": "11", "display_name": "Split Family III"},
        ],
    )
    mapping = Pipeline(FakeClient({}), tmp_path)._name_to_athlete_id()
    assert mapping["Gary Payton"] == "640"
    assert mapping["Gary Payton II"] == "3134903"
    assert "Split Family" not in mapping, "two players reduce to it, so it names neither"
    assert mapping["Split Family Jr."] == "10"
    assert mapping["Split Family III"] == "11"


def test_name_to_athlete_id_never_lets_an_alias_resolve_a_refused_name(tmp_path: Path) -> None:
    """A name three players share is refused, and a suffixed sibling must not
    smuggle it back in: `Three Ways` stays unresolved even though
    `Three Ways Jr.` reduces to it."""
    _write_players_fixture(
        tmp_path,
        [
            {"athlete_id": "1", "display_name": "Three Ways"},
            {"athlete_id": "2", "display_name": "Three Ways"},
            {"athlete_id": "3", "display_name": "Three Ways"},
            {"athlete_id": "4", "display_name": "Three Ways Jr."},
        ],
    )
    mapping = Pipeline(FakeClient({}), tmp_path)._name_to_athlete_id()
    assert "Three Ways" not in mapping
    assert mapping["Three Ways Jr."] == "4"


def test_match_key_aliases_adds_nothing_for_a_name_that_reduces_to_itself() -> None:
    """Asserted on the helper directly, because it cannot be seen through the
    map: an alias for a name that reduces to itself carries the same id as the
    exact entry, so the map is identical either way. What it changes is size -
    116 useful aliases against 3,038 - and over the live table, none of the
    dropped keys disagrees with the entry it duplicates."""
    plain = {"Solo Player": {"1"}, "Another Name": {"2"}}
    assert pipeline_module._match_key_aliases(plain) == {}
    # A suffixed name reduces to something nobody is called, so it does add one.
    suffixed = {"Jimmy Butler III": {"6430"}}
    assert pipeline_module._match_key_aliases(suffixed) == {"Jimmy Butler": "6430"}


def _team_net_points(params: dict | None) -> dict:
    """ESPN Analytics' team endpoint: the one season asked for, by its start year."""
    assert params is not None
    return {
        "team4f": json.dumps({"teamId": {"0": "T1"}, "ESPN_ABBREV": {"0": "T1"}, "Side": {"0": "Total"}, "season": {"0": params["season"]}, "Total": {"0": None}}),
        "team_stats": json.dumps({"tmName": {"0": "T1"}, "ESPN_ABBREV": {"0": "T1"}, "GAMES_PLAYED": {"0": 25}, "EFG": {"0": "54.5"}}),
        "plyr_stats": json.dumps({"PLYR_ID": {"0": 77}, "DISPLAY_NAME": {"0": "Nobody Known"}, "ESPN_ABBREV": {"0": "T1"}, "GAMES_PLAYED": {"0": 20}, "TNETPTS": {"0": 1.5}}),
        "bpi_stats": "{}",
    }


def test_team_net_points_are_asked_one_season_at_a_time_and_written_only_where_they_changed(tmp_path: Path, monkeypatch: Any) -> None:
    """The bucket's team file held one season and went stale for months (still
    2025-26 in December 2026). ESPN Analytics' own endpoint serves a season per
    request, back to 2019-20: each wanted season is asked by its START year,
    on every pull (ESPN recomputes past seasons), a table is rewritten only
    where its rows changed, and nothing is asked for 2018-19, which the
    endpoint refuses."""
    monkeypatch.setattr("association.fetch.pipeline.current_season", lambda: 2027)
    client = FakeClient({TEAMS_URL: _teams_response(1), NET_POINTS_PLAYER_URL: [], NET_POINTS_TEAM_URL: _team_net_points})
    pipeline = Pipeline(client, tmp_path)
    pipeline.fetch_teams()

    def asked() -> list[dict | None]:
        return [params for url, params in client.calls if url == NET_POINTS_TEAM_URL]

    pipeline.fetch_net_points([2019, 2020, 2027])
    assert asked() == [{"league": "nba", "season": 2019}, {"league": "nba", "season": 2026}]
    for season in (2020, 2027):
        table = pq.read_table(tmp_path / "net_points_team" / f"season={season}" / "net_points_team.parquet")
        assert table.to_pylist() == [
            {"team_id": "1", "season": season, "side": "Total", **dict.fromkeys(("avg_team_score", "fast_break", "fg2", "fg3", "free_throw", "putback", "rebound", "turnover", "total"))}
        ]
        # The response's other two blocks are written beside it, the season
        # the request's (neither block names one); a player nobody here
        # resolves is kept by the source's own id and name.
        rates = pq.read_table(tmp_path / "net_points_team_rates" / f"season={season}" / "net_points_team_rates.parquet").to_pylist()
        assert [(row["team_id"], row["season"], row["games"], row["effective_fg_pct"]) for row in rates] == [("1", season, 25, 54.5)]
        players = pq.read_table(tmp_path / "net_points_player_components" / f"season={season}" / "net_points_player_components.parquet").to_pylist()
        assert [(row["athlete_id"], row["nba_com_id"], row["display_name"], row["season"], row["team_id"], row["total_net_pts"]) for row in players] == [(None, 77, "Nobody Known", season, "1", 1.5)]
    assert not (tmp_path / "net_points_team" / "season=2019").exists()
    assert {"net_points_team", "net_points_team_rates", "net_points_player_components"} <= pipeline.written

    # The endpoint has no version to ask it by, so a finished season is asked
    # again - and what came back the same is not written again.
    client.calls.clear()
    pipeline.written.clear()
    pipeline.fetch_net_points([2019, 2020, 2027])
    assert asked() == [{"league": "nba", "season": 2019}, {"league": "nba", "season": 2026}]
    assert pipeline.written == set()

    # A table missing from disk is written from the same answer, alone.
    (tmp_path / "net_points_player_components" / "season=2020" / "net_points_player_components.parquet").unlink()
    pipeline.fetch_net_points([2020])
    assert pipeline.written == {"net_points_player_components"}


def test_a_dates_team_rows_by_action_type_are_backfilled_beside_box_rows_left_alone(tmp_path: Path) -> None:
    """The daily file's ``four_factors`` block (a team's offense by action
    type) was read long after its box rows were. A date whose box half is on
    disk is downloaded once more, writes the new table alone and is not
    downloaded a third time; a fresh date writes both from one request."""
    _write_games_fixture(
        tmp_path,
        [{"event_id": "1", "season": 2026, "season_type": 2, "date": "2026-04-12T22:00Z", "home_team_id": "18", "away_team_id": "30"}],
    )
    _write_players_fixture(tmp_path, [{"athlete_id": "9", "display_name": "Test Player"}])
    client = FakeClient({TEAMS_URL: {"sports": [{"leagues": [{"teams": [{"team": {"id": "18", "abbreviation": "NY"}}]}]}]}})
    pipeline = Pipeline(client, tmp_path)
    pipeline.fetch_teams()
    published = {
        "player_box": [{"tmName": "NYK", "displayName": "Test Player", "oNetPts": 1.0, "dNetPts": 2.0, "tNetPts": 3.0}],
        "team_box": [{"tmName": "NYK", "netPts2s": 1.0}],
        "four_factors": [
            {"gameId": "0022600349", "deanAbbrev": "NYK", "actionType": "3pt", "oScPoss": 21, "oPoss": 39.375, "oPtsProd": 63, "oNetPts": 18.131},
            {"gameId": "0022600349", "deanAbbrev": "NYK", "actionType": "timeout", "oScPoss": 0, "oPoss": 0, "oPtsProd": 0, "oNetPts": 0},
            {"gameId": "0022600349", "deanAbbrev": "ZZZ", "actionType": "2pt", "oScPoss": 1, "oPoss": 1, "oPtsProd": 2, "oNetPts": 1.0},  # no such team: dropped
        ],
    }
    fake_daily = FakeDailyClient({"2026-04-12": published})
    pipeline._net_points_daily_client = fake_daily
    box_file = tmp_path / "net_points_team_game" / "season=2026" / "date=2026-04-12.parquet"
    action_file = tmp_path / "net_points_team_game_fingerprint" / "season=2026" / "date=2026-04-12.parquet"

    pipeline.fetch_net_points_daily()
    assert fake_daily.calls == ["2026-04-11", "2026-04-12"]
    assert box_file.exists()
    assert pq.read_table(action_file).to_pylist() == [
        {"event_id": "1", "season": 2026, "season_type": 2, "team_id": "18", "category": "three_pt", "o_poss": 39.375, "o_scoring_poss": 21, "o_points": 63, "o_net_pts": 18.131},
        {"event_id": "1", "season": 2026, "season_type": 2, "team_id": "18", "category": "timeout", "o_poss": 0.0, "o_scoring_poss": 0, "o_points": 0, "o_net_pts": 0.0},
    ]

    # A tree pulled before the block was read: the box half done, this half not.
    action_file.unlink()
    for marker in (tmp_path / "_net_points_daily_teams_done").iterdir():
        marker.unlink()
    box_written = box_file.stat().st_mtime_ns
    pipeline.written.clear()
    fake_daily.downloads.clear()
    pipeline.fetch_net_points_daily()
    assert fake_daily.downloads == ["2026-04-12"]  # the box object, whole; the play-type one stands
    assert action_file.exists()
    assert box_file.stat().st_mtime_ns == box_written
    assert pipeline.written == {"net_points_team_game_fingerprint"}

    fake_daily.downloads.clear()
    pipeline.fetch_net_points_daily()
    assert fake_daily.downloads == []


def test_a_date_is_downloaded_again_only_when_espn_rewrote_its_file(tmp_path: Path) -> None:
    """ESPN rewrites a date's file after publishing it: the team rows of
    2024-25 fetched as the season was played no longer matched the file two
    years on, and a game the first fetch did not find was in it. Every run
    asks for both of a date's objects by the version held: while they stand
    nothing is downloaded or written, and a rewritten object replaces its
    tables' rows."""
    _write_games_fixture(
        tmp_path,
        [{"event_id": "1", "season": 2026, "season_type": 2, "date": "2026-04-12T22:00Z", "home_team_id": "18", "away_team_id": "30"}],
    )
    _write_players_fixture(tmp_path, [{"athlete_id": "9", "display_name": "Test Player"}])
    client = FakeClient({TEAMS_URL: {"sports": [{"leagues": [{"teams": [{"team": {"id": "18", "abbreviation": "NY"}}]}]}]}})
    pipeline = Pipeline(client, tmp_path)
    pipeline.fetch_teams()

    def published(two_pointers: float) -> FakeDailyClient:
        box = {"player_box": [{"tmName": "NYK", "displayName": "Test Player", "tNetPts": 3.0}], "team_box": [{"tmName": "NYK", "netPts2s": two_pointers}]}
        return FakeDailyClient({"2026-04-12": box}, {"2026-04-12": [{"deanAbbrev": "NYK", "displayName": "Test Player", "actionType": "2pt", "oNetPts": two_pointers}]})

    def stored() -> tuple[float, float]:
        team = pq.read_table(tmp_path / "net_points_team_game" / "season=2026" / "date=2026-04-12.parquet").to_pylist()
        skill = pq.read_table(tmp_path / "net_points_player_game_fingerprint" / "season=2026" / "date=2026-04-12.parquet").to_pylist()
        return team[0]["net_pts_2pt"], skill[0]["o_net_pts"]

    pipeline._net_points_daily_client = published(1.2657)
    pipeline.fetch_net_points_daily()
    assert stored() == (1.2657, 1.2657)

    pipeline._net_points_daily_client = standing = published(1.2657)
    pipeline.written.clear()
    pipeline.fetch_net_points_daily()
    assert standing.calls == standing.skill_calls == ["2026-04-11", "2026-04-12"]  # asked,
    assert standing.downloads == []  # and unchanged
    assert pipeline.written == set()

    pipeline._net_points_daily_client = rewritten = published(2.3565)
    rewritten.version = "v2"
    pipeline.fetch_net_points_daily()
    assert rewritten.downloads == ["2026-04-12", "2026-04-12"]  # both objects
    assert stored() == (2.3565, 2.3565)
    # The player-game rows came back the same in the rewritten file: not rewritten.
    assert pipeline.written == {"net_points_team_game", "net_points_player_game_fingerprint"}


def test_a_name_two_players_share_is_settled_by_who_played_in_the_game(tmp_path: Path) -> None:
    """ESPN gained a second "Jaylin Williams" after Oklahoma City's had
    played three seasons, and a refetch of those dates left his 272 rows
    without an id: the name alone picks nobody. Of the players sharing a
    name, the one in that game's box score for that team is the one meant;
    where neither is in it (no box score on disk) the row stays unresolved."""
    _write_games_fixture(
        tmp_path,
        [
            {"event_id": "1", "season": 2026, "season_type": 2, "date": "2026-04-12T22:00Z", "home_team_id": "18", "away_team_id": "30"},
            {"event_id": "2", "season": 2026, "season_type": 2, "date": "2026-04-14T22:00Z", "home_team_id": "18", "away_team_id": "30"},
        ],
    )
    _write_players_fixture(tmp_path, [{"athlete_id": "4432823", "display_name": "Jaylin Williams"}, {"athlete_id": "4431776", "display_name": "Jaylin Williams"}])
    storage.write_rows(
        tmp_path / "player_box_stats" / "season=2026" / "season_type=2" / "event_1.parquet",
        [{"event_id": "1", "team_id": "18", "athlete_id": "4432823", "minutes": 20.0}, {"event_id": "1", "team_id": "30", "athlete_id": "4431776", "minutes": 5.0}],
    )
    client = FakeClient({TEAMS_URL: {"sports": [{"leagues": [{"teams": [{"team": {"id": "18", "abbreviation": "NY"}}]}]}]}})
    pipeline = Pipeline(client, tmp_path)
    pipeline.fetch_teams()
    box = {"player_box": [{"tmName": "NYK", "displayName": "Jaylin Williams", "tNetPts": 3.0}], "team_box": []}
    skills = [{"deanAbbrev": "NYK", "displayName": "Jaylin Williams", "actionType": "2pt", "oNetPts": 1.0}]
    pipeline._net_points_daily_client = FakeDailyClient({"2026-04-12": box, "2026-04-14": box}, {"2026-04-12": skills, "2026-04-14": skills})
    pipeline.fetch_net_points_daily()

    def athlete(table: str, date: str) -> str | None:
        return pq.read_table(tmp_path / table / "season=2026" / f"date={date}.parquet").to_pylist()[0]["athlete_id"]

    assert athlete("net_points_player_game", "2026-04-12") == "4432823"
    assert athlete("net_points_player_game_fingerprint", "2026-04-12") == "4432823"
    assert athlete("net_points_player_game", "2026-04-14") is None


def test_a_shared_name_in_a_season_file_is_settled_by_who_played_that_season(tmp_path: Path) -> None:
    """A season file names a player and no game. Of two players sharing the
    name, the one with a box score in that season is the one the file means;
    a season both played, or neither, leaves the row out as before."""
    _write_players_fixture(tmp_path, [{"athlete_id": "4432823", "display_name": "Jaylin Williams"}, {"athlete_id": "4431776", "display_name": "Jaylin Williams"}])
    for season, athletes in ((2024, ["4432823"]), (2025, ["4432823", "4431776"])):
        storage.write_rows(
            tmp_path / "player_box_stats" / f"season={season}" / "season_type=2" / "event_1.parquet",
            [{"event_id": str(season), "team_id": str(index), "athlete_id": athlete, "minutes": 20.0} for index, athlete in enumerate(athletes)],
        )
    responses: dict[str, Any] = {TEAMS_URL: _teams_response(1)}
    for start_year in (2023, 2024, 2025):
        responses[_fingerprint_url(start_year)] = {"1631119": {"season": start_year, "displayName": "Jaylin Williams", "2pt_oNetPts": 1.0}}
    pipeline = Pipeline(FakeClient(responses), tmp_path)
    pipeline.fetch_teams()
    for season in (2024, 2025, 2026):
        pipeline.fetch_net_points_fingerprint(season)

    settled = pq.read_table(tmp_path / "net_points_player_fingerprint" / "season=2024" / "fingerprint.parquet").to_pylist()
    assert [row["athlete_id"] for row in settled] == ["4432823"]
    assert not (tmp_path / "net_points_player_fingerprint" / "season=2025").exists()  # both played
    assert not (tmp_path / "net_points_player_fingerprint" / "season=2026").exists()  # neither did


def test_a_recent_date_is_asked_again_though_its_marker_says_done(tmp_path: Path) -> None:
    """ESPN publishes a date's NetPoints the morning after. A pull run the
    afternoon of 2026-12-13 found nothing for that night's games, marked the
    date done and left six games without per-game NetPoints for good. A date
    within the last few days is fetched whatever its marker says, so the next
    pull fills it; an older date's marker still stands."""
    _write_games_fixture(
        tmp_path,
        [
            {"event_id": "1", "season": 2026, "season_type": 2, "date": "2026-04-12T22:00Z", "home_team_id": "18", "away_team_id": "30"},
            {"event_id": "2", "season": 2026, "season_type": 2, "date": "2026-09-29T23:00Z", "home_team_id": "18", "away_team_id": "30"},  # the suite's "today" is 2026-09-30
        ],
    )
    _write_players_fixture(tmp_path, [{"athlete_id": "9", "display_name": "Test Player"}])
    client = FakeClient({TEAMS_URL: {"sports": [{"leagues": [{"teams": [{"team": {"id": "18", "abbreviation": "NY"}}]}]}]}})
    pipeline = Pipeline(client, tmp_path)
    pipeline.fetch_teams()
    fake_daily = FakeDailyClient({})  # nothing published yet for any date
    pipeline._net_points_daily_client = fake_daily
    pipeline.fetch_net_points_daily()
    recent_file = tmp_path / "net_points_team_game" / "season=2026" / "date=2026-09-29.parquet"
    assert not recent_file.exists()

    published = {"player_box": [{"tmName": "NYK", "displayName": "Test Player", "oNetPts": 1.0, "dNetPts": 2.0, "tNetPts": 3.0}], "team_box": [{"tmName": "NYK", "netPts2s": 1.0}]}
    fake_daily = FakeDailyClient({"2026-09-29": published})
    pipeline._net_points_daily_client = fake_daily
    pipeline.fetch_net_points_daily()
    assert fake_daily.downloads == ["2026-09-29"]
    assert recent_file.exists()

    # The same object, unchanged, is still read whole while the date is
    # recent: games that reach the disk days late find their rows. An older
    # date's stands on its version.
    old = FakeDailyClient({"2026-04-12": published, "2026-09-29": published})
    pipeline._net_points_daily_client = old
    pipeline.fetch_net_points_daily()
    pipeline.fetch_net_points_daily()
    assert old.downloads == ["2026-04-12", "2026-09-29", "2026-09-29"]
