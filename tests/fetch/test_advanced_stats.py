"""Sanity tests for the computed advanced-stats views: hand-verified formula
outputs against a small, fully-controlled box score."""

from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from association.fetch import warehouse
from association.query.metrics import LEADERBOARD_METRICS


def _write_player_box_stats(data_dir: Path, rows: list[dict]) -> None:
    d = data_dir / "player_box_stats"
    d.mkdir(parents=True)
    pq.write_table(pa.Table.from_pylist(rows), d / "f.parquet")


# One game, one team: player A takes the whole floor-share, player B is the
# only other player on the team so team totals are easy to hand-check.
_PLAYER_A = {
    "event_id": "1",
    "season": 2024,
    "season_type": 2,
    "team_id": "1",
    "athlete_id": "10",
    "minutes": 36,
    "points": 30,
    "fieldGoalsMade": 10,
    "fieldGoalsAttempted": 20,
    "threePointFieldGoalsMade": 2,
    "threePointFieldGoalsAttempted": 5,
    "freeThrowsMade": 8,
    "freeThrowsAttempted": 10,
    "offensiveRebounds": 1,
    "defensiveRebounds": 4,
    "assists": 5,
    "steals": 2,
    "blocks": 1,
    "fouls": 3,
    "turnovers": 3,
}
_PLAYER_B = {
    "event_id": "1",
    "season": 2024,
    "season_type": 2,
    "team_id": "1",
    "athlete_id": "11",
    "minutes": 204,
    "points": 10,
    "fieldGoalsMade": 4,
    "fieldGoalsAttempted": 10,
    "threePointFieldGoalsMade": 0,
    "threePointFieldGoalsAttempted": 0,
    "freeThrowsMade": 2,
    "freeThrowsAttempted": 2,
    "offensiveRebounds": 2,
    "defensiveRebounds": 6,
    "assists": 3,
    "steals": 0,
    "blocks": 0,
    "fouls": 1,
    "turnovers": 1,
}


def test_advanced_stats_views_always_built(tmp_path: Path) -> None:
    """No opt-in builds these views - they cost nothing beyond a
    CREATE VIEW over data already fetched, so a plain build (with all the
    columns the formulas need) always produces them."""
    data_dir = tmp_path / "parquet"
    _write_player_box_stats(data_dir, [_PLAYER_A, _PLAYER_B])
    db_path = tmp_path / "test.duckdb"

    warehouse.build(data_dir, db_path)

    con = duckdb.connect(str(db_path))
    tables = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
    con.close()
    assert "player_advanced_stats" in tables


def test_advanced_stats_views_skipped_when_a_required_column_is_missing(tmp_path: Path) -> None:
    """build_views() always runs, so a minimal/partial player_box_stats must
    not crash the WHOLE warehouse build - it skips these two views, the same
    as player_box_stats being absent entirely does."""
    data_dir = tmp_path / "parquet"
    _write_player_box_stats(data_dir, [{"event_id": "1", "athlete_id": "10", "points": 20}])  # no minutes, FGA, etc.
    db_path = tmp_path / "test.duckdb"

    warehouse.build(data_dir, db_path)  # must not raise

    con = duckdb.connect(str(db_path))
    tables = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
    con.close()
    assert "player_advanced_stats" not in tables


def test_ts_pct_and_efg_pct_hand_computed(tmp_path: Path) -> None:
    data_dir = tmp_path / "parquet"
    _write_player_box_stats(data_dir, [_PLAYER_A, _PLAYER_B])
    db_path = tmp_path / "test.duckdb"

    warehouse.build(data_dir, db_path)

    con = duckdb.connect(str(db_path))
    row = con.execute("SELECT ts_pct, efg_pct, usage_pct, game_score FROM player_advanced_stats WHERE athlete_id = '10'").fetchone()
    con.close()
    assert row is not None
    ts_pct, efg_pct, usage_pct, game_score = row

    # TS% = PTS / (2 * (FGA + 0.44*FTA)) = 30 / (2 * (20 + 4.4)) = 30 / 48.8
    assert ts_pct == pytest.approx(30 / 48.8)
    # eFG% = (FGM + 0.5*3PM) / FGA = (10 + 1) / 20
    assert efg_pct == pytest.approx(11 / 20)
    # Team totals: minutes=240, FGA=30, FTA=12, TOV=4
    # USG% = 100 * ((20 + 4.4 + 3) * (240/5)) / (36 * (30 + 5.28 + 4))
    expected_usage = 100 * ((20 + 0.44 * 10 + 3) * (240 / 5)) / (36 * (30 + 0.44 * 12 + 4))
    assert usage_pct == pytest.approx(expected_usage)
    # Game score = 30 + 0.4*10 - 0.7*20 - 0.4*(10-8) + 0.7*1 + 0.3*4 + 2 + 0.7*5 + 0.7*1 - 0.4*3 - 3
    expected_gs = 30 + 0.4 * 10 - 0.7 * 20 - 0.4 * (10 - 8) + 0.7 * 1 + 0.3 * 4 + 2 + 0.7 * 5 + 0.7 * 1 - 0.4 * 3 - 3
    assert game_score == pytest.approx(expected_gs)


def test_season_view_aggregates_totals_not_average_of_ratios(tmp_path: Path) -> None:
    """A second game with a different attempt volume must
    change season TS% by summing totals first, not by averaging two
    per-game ratios (which would ignore volume)."""
    data_dir = tmp_path / "parquet"
    game_2 = dict(_PLAYER_A, event_id="2", points=6, fieldGoalsMade=2, fieldGoalsAttempted=4, freeThrowsMade=2, freeThrowsAttempted=2)
    game_2_teammate = dict(_PLAYER_B, event_id="2")
    _write_player_box_stats(data_dir, [_PLAYER_A, _PLAYER_B, game_2, game_2_teammate])
    db_path = tmp_path / "test.duckdb"

    warehouse.build(data_dir, db_path)

    con = duckdb.connect(str(db_path))
    row = con.execute("SELECT games_played, ts_pct FROM player_season_advanced_stats WHERE athlete_id = '10'").fetchone()
    con.close()
    assert row is not None
    games_played, ts_pct = row
    assert games_played == 2
    # season TS% = total PTS / (2 * (total FGA + 0.44 * total FTA)) = 36 / (2*(24 + 0.44*12))
    assert ts_pct == pytest.approx(36 / (2 * (24 + 0.44 * 12)))


def test_a_game_sat_out_is_no_game_played_and_no_game_score(tmp_path: Path) -> None:
    """ISSUES.md #619: through the 2006-2012 box scores a player who sat out
    is a row with ``did_not_play`` false, NULL minutes and every stat 0
    (Shaquille O'Neal's 2005-06 read 81 games against 59 played). It is no
    game played, and its game score of 0 is in no average; a flagged
    did-not-play row likewise."""
    data_dir = tmp_path / "parquet"
    zeroed = {key: 0 for key in _PLAYER_A if key not in {"event_id", "season", "season_type", "team_id", "athlete_id", "minutes"}}
    sat_out = {**_PLAYER_A, **zeroed, "event_id": "2", "minutes": None, "did_not_play": False}
    flagged = {**_PLAYER_A, **zeroed, "event_id": "3", "minutes": None, "did_not_play": True}
    teammates = [dict(_PLAYER_B, event_id=event, did_not_play=False) for event in ("1", "2", "3")]
    rows = [dict(_PLAYER_A, did_not_play=False), sat_out, flagged, *teammates]
    _write_player_box_stats(data_dir, rows)
    db_path = tmp_path / "test.duckdb"

    warehouse.build(data_dir, db_path)

    con = duckdb.connect(str(db_path))
    season = con.execute("SELECT games_played, avg_game_score FROM player_season_advanced_stats WHERE athlete_id = '10'").fetchone()
    game = con.execute("SELECT game_score FROM player_advanced_stats WHERE athlete_id = '10' AND event_id = '1'").fetchone()
    con.close()
    assert season is not None and game is not None
    assert season[0] == 1
    assert season[1] == pytest.approx(game[0])


def test_season_view_sums_the_attempts_its_shooting_percentages_qualify_on(tmp_path: Path) -> None:
    data_dir = tmp_path / "parquet"
    game_2 = dict(_PLAYER_A, event_id="2", points=6, fieldGoalsMade=2, fieldGoalsAttempted=4, freeThrowsMade=2, freeThrowsAttempted=2)
    _write_player_box_stats(data_dir, [_PLAYER_A, _PLAYER_B, game_2, dict(_PLAYER_B, event_id="2")])
    db_path = tmp_path / "test.duckdb"

    warehouse.build(data_dir, db_path)

    con = duckdb.connect(str(db_path))
    row = con.execute("SELECT field_goals_attempted, true_shooting_attempts FROM player_season_advanced_stats WHERE athlete_id = '10'").fetchone()
    con.close()
    assert row is not None
    field_goals_attempted, true_shooting_attempts = row
    assert field_goals_attempted == 20 + 4
    assert true_shooting_attempts == pytest.approx(24 + 0.44 * (10 + 2))


def test_every_column_a_leaderboard_metric_names_is_in_the_view(tmp_path: Path) -> None:
    """metrics.py and this view are two hand-maintained lists of the same
    column names. A qualifier column missing here is an SQL error on the first
    question, which falls through to the agent - and the agent ranks on
    whatever qualifier it thinks of."""
    data_dir = tmp_path / "parquet"
    _write_player_box_stats(data_dir, [_PLAYER_A, _PLAYER_B])
    db_path = tmp_path / "test.duckdb"

    warehouse.build(data_dir, db_path)

    con = duckdb.connect(str(db_path))
    columns = {r[0] for r in con.execute("DESCRIBE player_season_advanced_stats").fetchall()}
    con.close()
    for name, spec in LEADERBOARD_METRICS.items():
        if spec.table == "player_season_advanced_stats":
            named = {spec.column, *spec.extra_columns, *([spec.min_sample_column] if spec.min_sample_column else [])}
            assert named <= columns, f"{name} names {sorted(named - columns)}, which the view does not have"
