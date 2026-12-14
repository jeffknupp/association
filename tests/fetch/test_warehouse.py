"""Tests for the DuckDB warehouse builder."""

import logging
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from association.fetch import warehouse


def test_build_ignores_directory_names_uses_embedded_columns(tmp_path: Path) -> None:
    """Files live under season=X/season_type=Y directories, and each row ALSO
    embeds its own season/season_type columns. Reading with
    hive_partitioning=True makes duckdb infer a SECOND copy of those columns
    from the directory names (typed int32) that collides with the embedded
    data columns (typed int64), raising ArrowTypeError. Only one copy, from
    the embedded data, should ever end up in the table."""
    data_dir = tmp_path / "parquet"
    d = data_dir / "games" / "season=2024" / "season_type=2"
    d.mkdir(parents=True)
    pq.write_table(pa.Table.from_pylist([{"event_id": "1", "season": 2024, "season_type": 2}]), d / "f.parquet")

    db_path = tmp_path / "test.duckdb"
    warehouse.build(data_dir, db_path)

    con = duckdb.connect(str(db_path))
    cols = [r[0] for r in con.execute("DESCRIBE games").fetchall()]
    row = con.execute("SELECT season, season_type FROM games").fetchone()
    con.close()

    assert cols.count("season") == 1
    assert cols.count("season_type") == 1
    assert row == (2024, 2)


def test_build_merges_files_with_differing_column_types(tmp_path: Path) -> None:
    """An early-season power-index snapshot has every stat as None (ESPN
    hasn't computed them yet), so that file's column types as null; a later,
    fully-populated season's file types the same column as double. union_by_name must merge these without raising."""
    data_dir = tmp_path / "parquet"
    d1 = data_dir / "team_power_index" / "season=2021"
    d2 = data_dir / "team_power_index" / "season=2024"
    d1.mkdir(parents=True)
    d2.mkdir(parents=True)
    pq.write_table(pa.Table.from_pylist([{"season": 2021, "team_id": "1", "winpct": None}]), d1 / "power_index.parquet")
    pq.write_table(pa.Table.from_pylist([{"season": 2024, "team_id": "1", "winpct": 0.75}]), d2 / "power_index.parquet")

    db_path = tmp_path / "test.duckdb"
    warehouse.build(data_dir, db_path)

    con = duckdb.connect(str(db_path))
    rows = con.execute("SELECT season, winpct FROM team_power_index ORDER BY season").fetchall()
    con.close()
    assert rows == [(2021, None), (2024, 0.75)]


def test_build_skips_tables_with_no_parquet_files(tmp_path: Path) -> None:
    data_dir = tmp_path / "parquet"
    data_dir.mkdir()
    db_path = tmp_path / "empty.duckdb"
    warehouse.build(data_dir, db_path)  # must not raise

    con = duckdb.connect(str(db_path))
    tables = con.execute("SHOW TABLES").fetchall()
    con.close()
    assert tables == []


def test_build_creates_current_season_macro_unconditionally(tmp_path: Path) -> None:
    """current_season() is schema-level, not tied to any table - a raw run_sql
    query should be able to call it even against a freshly-created, otherwise
    empty warehouse, the same as before any table has ever been loaded."""
    import datetime

    data_dir = tmp_path / "parquet"
    data_dir.mkdir()
    db_path = tmp_path / "empty.duckdb"
    warehouse.build(data_dir, db_path)

    con = duckdb.connect(str(db_path))
    result = con.execute("SELECT current_season()").fetchone()
    con.close()

    today = datetime.date.today()  # noqa: DTZ011 - mirrors current_season(), which reads the local date on purpose
    expected = today.year + 1 if today.month >= 10 else today.year
    assert result == (expected,)


def test_build_creates_player_season_stats_deduped_view(tmp_path: Path) -> None:
    """A traded player has one player_season_stats row per team stint plus a
    combined row (team_id IS NULL) - SQL that forgets the QUALIFY dedup
    pattern double/triple-counts them. This view bakes that pattern in once
    so no reader has to re-derive it per query."""
    data_dir = tmp_path / "parquet"
    _write_table_fixture(data_dir, "players", {"athlete_id": "1", "display_name": "Traded Player"})
    d = data_dir / "player_season_stats"
    d.mkdir(parents=True)
    pq.write_table(
        pa.Table.from_pylist(
            [
                {"season": 2026, "season_type": 2, "athlete_id": "1", "team_id": "9", "avgPoints": 15.0, "gamesPlayed": 40, "points": 600},
                {"season": 2026, "season_type": 2, "athlete_id": "1", "team_id": "20", "avgPoints": 12.0, "gamesPlayed": 30, "points": 360},
                {"season": 2026, "season_type": 2, "athlete_id": "1", "team_id": None, "avgPoints": 13.8, "gamesPlayed": 70, "points": 960},
            ]
        ),
        d / "f.parquet",
    )
    db_path = tmp_path / "test.duckdb"
    warehouse.build(data_dir, db_path)

    con = duckdb.connect(str(db_path))
    rows = con.execute("SELECT athlete_id, avgPoints FROM player_season_stats_deduped").fetchall()
    con.close()
    assert rows == [("1", 13.8)]


def test_build_creates_player_game_log_view_when_dependencies_present(tmp_path: Path) -> None:
    data_dir = tmp_path / "parquet"
    fixtures = {
        "teams": {"team_id": "1", "abbreviation": "BOS"},
        "players": {"athlete_id": "10", "display_name": "Test Player"},
        "games": {"event_id": "100", "season": 2024, "date": "2024-01-01"},
        "player_box_stats": {"event_id": "100", "season": 2024, "athlete_id": "10", "team_id": "1", "opponent_team_id": "1", "points": 20},
    }
    for table, row in fixtures.items():
        d = data_dir / table
        d.mkdir(parents=True)
        pq.write_table(pa.Table.from_pylist([row]), d / "f.parquet")

    db_path = tmp_path / "test.duckdb"
    warehouse.build(data_dir, db_path)

    con = duckdb.connect(str(db_path))
    result = con.execute("SELECT player_name, points FROM player_game_log").fetchall()
    con.close()
    assert result == [("Test Player", 20)]


def _write_table_fixture(data_dir: Path, table: str, row: dict) -> None:
    d = data_dir / table
    d.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist([row]), d / "f.parquet")


_ADVANCED_STATS_PLAYER_BOX_ROW = {
    "event_id": "100",
    "season": 2024,
    "season_type": 2,
    "team_id": "1",
    "opponent_team_id": "1",
    "athlete_id": "10",
    "minutes": 36,
    "points": 30,
    "fieldGoalsMade": 10,
    "fieldGoalsAttempted": 20,
    "threePointFieldGoalsMade": 2,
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


def test_player_game_log_gains_advanced_columns(tmp_path: Path) -> None:
    """player_game_log, the per-game convenience view, joins
    player_advanced_stats, so a single game's ts_pct is there: the columns
    are there on a plain build whenever player_box_stats has what the
    formulas need."""
    data_dir = tmp_path / "parquet"
    fixtures: dict[str, dict] = {
        "teams": {"team_id": "1", "abbreviation": "BOS"},
        "players": {"athlete_id": "10", "display_name": "Test Player"},
        "games": {"event_id": "100", "season": 2024, "date": "2024-01-01"},
        "player_box_stats": _ADVANCED_STATS_PLAYER_BOX_ROW,
    }
    for table, row in fixtures.items():
        _write_table_fixture(data_dir, table, row)
    db_path = tmp_path / "test.duckdb"

    warehouse.build(data_dir, db_path)

    con = duckdb.connect(str(db_path))
    result_row = con.execute("SELECT player_name, ts_pct FROM player_game_log WHERE event_id = '100'").fetchone()
    con.close()
    assert result_row is not None
    assert result_row[0] == "Test Player"
    assert result_row[1] is not None


def test_player_game_log_has_no_advanced_columns_when_box_stats_incomplete(tmp_path: Path) -> None:
    """player_advanced_stats is skipped (not crashed) when player_box_stats is
    missing a column the formulas need - player_game_log's LEFT JOIN to it
    should correctly reflect that by not gaining the advanced columns."""
    data_dir = tmp_path / "parquet"
    fixtures: dict[str, dict] = {
        "teams": {"team_id": "1", "abbreviation": "BOS"},
        "players": {"athlete_id": "10", "display_name": "Test Player"},
        "games": {"event_id": "100", "season": 2024, "date": "2024-01-01"},
        "player_box_stats": {"event_id": "100", "season": 2024, "athlete_id": "10", "team_id": "1", "opponent_team_id": "1", "points": 20},
    }
    for table, row in fixtures.items():
        _write_table_fixture(data_dir, table, row)
    db_path = tmp_path / "test.duckdb"

    warehouse.build(data_dir, db_path)

    con = duckdb.connect(str(db_path))
    cols = {r[0] for r in con.execute("DESCRIBE player_game_log").fetchall()}
    con.close()
    assert "ts_pct" not in cols


def test_build_with_tables_subset_only_loads_requested_tables(tmp_path: Path) -> None:
    data_dir = tmp_path / "parquet"
    _write_table_fixture(data_dir, "teams", {"team_id": "1", "abbreviation": "BOS"})
    _write_table_fixture(data_dir, "games", {"event_id": "100", "season": 2024, "date": "2024-01-01"})
    db_path = tmp_path / "test.duckdb"

    warehouse.build(data_dir, db_path, tables=["teams"])

    con = duckdb.connect(str(db_path))
    tables = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
    con.close()
    assert tables == {"teams"}


def test_build_with_unknown_table_raises(tmp_path: Path) -> None:
    data_dir = tmp_path / "parquet"
    db_path = tmp_path / "test.duckdb"
    with pytest.raises(ValueError, match="not_a_real_table"):
        warehouse.build(data_dir, db_path, tables=["not_a_real_table"])


def test_partial_reload_still_builds_views_from_previously_loaded_tables(tmp_path: Path) -> None:
    """Reloading just player_box_stats after teams/players/
    games were already loaded in a prior full build must still (re)build
    player_game_log - the view's dependency check has to look at what's
    actually in the DB, not just what this particular call loaded."""
    data_dir = tmp_path / "parquet"
    fixtures: dict[str, dict] = {
        "teams": {"team_id": "1", "abbreviation": "BOS"},
        "players": {"athlete_id": "10", "display_name": "Test Player"},
        "games": {"event_id": "100", "season": 2024, "date": "2024-01-01"},
        "player_box_stats": {"event_id": "100", "season": 2024, "athlete_id": "10", "team_id": "1", "opponent_team_id": "1", "points": 20},
    }
    for table, row in fixtures.items():
        _write_table_fixture(data_dir, table, row)
    db_path = tmp_path / "test.duckdb"

    warehouse.build(data_dir, db_path)  # full build first

    # Now overwrite just player_box_stats on disk and reload only that table.
    (data_dir / "player_box_stats" / "f.parquet").unlink()
    _write_table_fixture(data_dir, "player_box_stats", dict(fixtures["player_box_stats"], points=99))
    warehouse.build(data_dir, db_path, tables=["player_box_stats"])

    con = duckdb.connect(str(db_path))
    result = con.execute("SELECT player_name, points FROM player_game_log").fetchall()
    con.close()
    assert result == [("Test Player", 99)]


def test_advanced_stats_views_survive_a_partial_reload(tmp_path: Path) -> None:
    """A partial `--tables player_box_stats` reload should still (re)build the
    advanced-stats views rather than tearing them down or leaving them stale -
    with no flag to forget to repeat, they are always kept current."""
    data_dir = tmp_path / "parquet"
    _write_table_fixture(
        data_dir,
        "player_box_stats",
        {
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
            "freeThrowsMade": 8,
            "freeThrowsAttempted": 10,
            "offensiveRebounds": 1,
            "defensiveRebounds": 4,
            "assists": 5,
            "steals": 2,
            "blocks": 1,
            "fouls": 3,
            "turnovers": 3,
        },
    )
    db_path = tmp_path / "test.duckdb"

    warehouse.build(data_dir, db_path)
    warehouse.build(data_dir, db_path, tables=["player_box_stats"])  # partial reload

    con = duckdb.connect(str(db_path))
    tables = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
    con.close()
    assert "player_advanced_stats" in tables


def test_build_loads_net_points_tables(tmp_path: Path) -> None:
    data_dir = tmp_path / "parquet"
    d1 = data_dir / "net_points_player" / "season=2026"
    d2 = data_dir / "net_points_team" / "season=2026"
    d1.mkdir(parents=True)
    d2.mkdir(parents=True)
    pq.write_table(
        pa.Table.from_pylist([{"athlete_id": 1, "season": 2026, "net_points_season_type": "Regular Season", "overall": 1.5}]),
        d1 / "regular_season.parquet",
    )
    pq.write_table(
        pa.Table.from_pylist([{"team_id": "1", "season": 2026, "side": "Total", "total": 2.5}]),
        d2 / "net_points_team.parquet",
    )

    db_path = tmp_path / "test.duckdb"
    warehouse.build(data_dir, db_path)

    con = duckdb.connect(str(db_path))
    player_row = con.execute("SELECT overall FROM net_points_player").fetchone()
    team_row = con.execute("SELECT total FROM net_points_team").fetchone()
    con.close()
    assert player_row == (1.5,)
    assert team_row == (2.5,)


def test_build_loads_net_points_daily_tables(tmp_path: Path) -> None:
    data_dir = tmp_path / "parquet"
    d1 = data_dir / "net_points_player_game" / "season=2026"
    d2 = data_dir / "net_points_team_game" / "season=2026"
    d1.mkdir(parents=True)
    d2.mkdir(parents=True)
    pq.write_table(
        pa.Table.from_pylist([{"event_id": "1", "season": 2026, "season_type": 2, "athlete_id": "9", "t_net_pts": 3.0}]),
        d1 / "date=2026-04-12.parquet",
    )
    pq.write_table(
        pa.Table.from_pylist([{"event_id": "1", "season": 2026, "season_type": 2, "team_id": "18", "net_pts_2pt": 1.0}]),
        d2 / "date=2026-04-12.parquet",
    )

    db_path = tmp_path / "test.duckdb"
    warehouse.build(data_dir, db_path)

    con = duckdb.connect(str(db_path))
    player_row = con.execute("SELECT t_net_pts FROM net_points_player_game").fetchone()
    team_row = con.execute("SELECT net_pts_2pt FROM net_points_team_game").fetchone()
    con.close()
    assert player_row == (3.0,)
    assert team_row == (1.0,)


def test_build_loads_through_a_connection_that_does_not_preserve_insertion_order(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A full rebuild of `plays` from 17,500 Parquet files dies with "could not
    allocate block of size 32.0 KiB (12.4 GiB/12.4 GiB used)" with insertion
    order preserved. Row order carries no meaning in any of these tables.

    Asserted on the connection `build` itself loads through: the setting is
    per-session, so a fresh connection opened afterwards would report the
    default no matter what the build did.
    """
    data_dir = tmp_path / "parquet"
    d = data_dir / "teams"
    d.mkdir(parents=True)
    pq.write_table(pa.Table.from_pylist([{"team_id": "1", "abbreviation": "BOS"}]), d / "teams.parquet")

    seen: list[Any] = []
    real_tune = warehouse._tune

    def spy(con: duckdb.DuckDBPyConnection) -> None:
        real_tune(con)
        seen.append(con.execute("SELECT current_setting('preserve_insertion_order')").fetchone())

    monkeypatch.setattr(warehouse, "_tune", spy)
    warehouse.build(data_dir, tmp_path / "w.duckdb")

    assert seen == [(False,)]


def test_build_loads_through_a_connection_with_the_external_file_cache_off(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """DuckDB's external file cache keeps the Parquet a statement read resident
    after that statement ends, and it accumulates across the 18 loads `build`
    runs on one connection. Against this tree - 208,000 small files - it costs
    far more than the files hold: `games` alone (40,558 files, 320 MiB) parked
    5.6 GiB in the cache, and a full build under a 6 GiB cap was SIGKILLed on
    that third table. With the cache off the same build peaks at 3.0 GiB.

    Not a limit DuckDB enforces for us: it was accounting for 6.5 GiB of a 12.4
    GiB budget when the kernel killed the process, so `memory_limit` never
    trips and there is no exception to catch - only this setting prevents it.

    Asserted on the connection `build` itself loads through, for the same
    reason as the insertion-order test above: the setting is per-session.
    """
    data_dir = tmp_path / "parquet"
    d = data_dir / "teams"
    d.mkdir(parents=True)
    pq.write_table(pa.Table.from_pylist([{"team_id": "1", "abbreviation": "BOS"}]), d / "teams.parquet")

    seen: list[Any] = []
    real_tune = warehouse._tune

    def spy(con: duckdb.DuckDBPyConnection) -> None:
        real_tune(con)
        seen.append(con.execute("SELECT current_setting('enable_external_file_cache')").fetchone())

    monkeypatch.setattr(warehouse, "_tune", spy)
    warehouse.build(data_dir, tmp_path / "w.duckdb")

    assert seen == [(False,)]


def test_a_phantom_season_does_not_multiply_the_game_log(tmp_path: Path) -> None:
    """ESPN files the 1993-94 season's events under both 1993 and 1994 (the
    phantom in coverage.py), so one event_id sits in `games` twice. Joined on
    event_id alone, every player-game in those seasons came back four times -
    112,780 log rows for 28,195 games on the real warehouse - and a game log or
    single-game high listed each game four times over."""
    data_dir = tmp_path / "parquet"
    for season in (1993, 1994):
        d = data_dir / "games" / f"season={season}"
        d.mkdir(parents=True)
        pq.write_table(pa.Table.from_pylist([{"event_id": "100", "season": season, "date": "1994-01-01"}]), d / "f.parquet")
        box = dict(_ADVANCED_STATS_PLAYER_BOX_ROW, season=season)
        b = data_dir / "player_box_stats" / f"season={season}"
        b.mkdir(parents=True)
        pq.write_table(pa.Table.from_pylist([box]), b / "f.parquet")
    _write_table_fixture(data_dir, "teams", {"team_id": "1", "abbreviation": "BOS"})
    _write_table_fixture(data_dir, "players", {"athlete_id": "10", "display_name": "Test Player"})

    db_path = tmp_path / "test.duckdb"
    warehouse.build(data_dir, db_path)

    con = duckdb.connect(str(db_path))
    rows = con.execute("SELECT season, count(*) FROM player_game_log GROUP BY 1 ORDER BY 1").fetchall()
    con.close()
    assert rows == [(1993, 1), (1994, 1)]


def test_a_postseason_copied_from_the_regular_season_is_dropped(tmp_path: Path) -> None:
    """ESPN's career endpoint files some regular seasons a second time as the
    postseason - Eddy Curry has 527 "playoff games". Those rows are dropped;
    a real run with its own numbers is kept."""
    rows = [
        {"athlete_id": "1", "season": 2005, "season_type": 2, "team_id": "4", "gamesPlayed": 63, "points": 1012},
        {"athlete_id": "1", "season": 2005, "season_type": 3, "team_id": "4", "gamesPlayed": 63, "points": 1012},  # the copy
        {"athlete_id": "2", "season": 2016, "season_type": 2, "team_id": "5", "gamesPlayed": 76, "points": 1920},
        {"athlete_id": "2", "season": 2016, "season_type": 3, "team_id": "5", "gamesPlayed": 21, "points": 552},  # a real run
        {"athlete_id": "3", "season": 2007, "season_type": 3, "team_id": "6", "gamesPlayed": 81, "points": 1576},  # no run is 81 games
    ]
    data_dir = tmp_path / "parquet"
    d = data_dir / "player_season_stats"
    d.mkdir(parents=True)
    pq.write_table(pa.Table.from_pylist(rows), d / "f.parquet")
    db_path = tmp_path / "test.duckdb"
    warehouse.build(data_dir, db_path)
    con = duckdb.connect(str(db_path))
    kept = con.execute("SELECT athlete_id, season_type FROM player_season_stats_deduped ORDER BY 1, 2").fetchall()
    con.close()
    assert kept == [("1", 2), ("2", 2), ("2", 3)]


def test_player_game_log_abbreviates_each_team_as_it_was_that_season(tmp_path: Path) -> None:
    """ESPN keys a team by franchise and `teams` holds only today's names, so
    the view printed a 1997 Nets game as BKN against MEM, when it was NJ against
    Vancouver. Each row is named for its OWN season, which is what a career log
    crossing a relocation needs - the same ids read NJ/VAN in 1997 and BKN/MEM
    in 2020."""
    data_dir = tmp_path / "parquet"
    for table, rows in {
        "teams": [{"team_id": "17", "abbreviation": "BKN"}, {"team_id": "29", "abbreviation": "MEM"}],
        "players": [{"athlete_id": "10", "display_name": "Test Player"}],
        "games": [{"event_id": "e97", "season": 1997, "date": "1997-01-01"}, {"event_id": "e20", "season": 2020, "date": "2020-01-01"}],
        "player_box_stats": [
            {"event_id": "e97", "season": 1997, "athlete_id": "10", "team_id": "17", "opponent_team_id": "29", "points": 20},
            {"event_id": "e20", "season": 2020, "athlete_id": "10", "team_id": "17", "opponent_team_id": "29", "points": 30},
        ],
    }.items():
        d = data_dir / table
        d.mkdir(parents=True)
        pq.write_table(pa.Table.from_pylist(rows), d / "f.parquet")
    db_path = tmp_path / "test.duckdb"
    warehouse.build(data_dir, db_path)
    con = duckdb.connect(str(db_path))
    rows = con.execute("SELECT season, team_abbr, opponent_abbr FROM player_game_log ORDER BY season").fetchall()
    con.close()
    # 1997, not 2005: the Grizzlies were already in Memphis by 2005, so a 2005
    # row reads MEM with or without the rename, and could not catch the
    # opponent column reverted.
    assert rows == [(1997, "NJ", "VAN"), (2020, "BKN", "MEM")]


def test_a_full_rebuild_that_raises_leaves_the_existing_warehouse_untouched(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A full rebuild interrupted partway - an OOM kill, or any other error -
    must not leave the warehouse half-replaced. See AGENTS.md, "A full
    warehouse.build() is memory-hungry": a table loaded by its own statement
    against `db_path` directly would leave, after a kill mid-build, earlier
    tables at their new contents and the rest at their old ones."""
    data_dir = tmp_path / "parquet"
    _write_table_fixture(data_dir, "teams", {"team_id": "1", "abbreviation": "BOS"})
    db_path = tmp_path / "test.duckdb"

    warehouse.build(data_dir, db_path)  # a real, complete warehouse first
    before = db_path.read_bytes()

    # Change the source data, so a second build - if it wrongly landed - would show.
    (data_dir / "teams" / "f.parquet").unlink()
    _write_table_fixture(data_dir, "teams", {"team_id": "1", "abbreviation": "LAL"})

    def boom(con: duckdb.DuckDBPyConnection) -> None:
        raise RuntimeError("simulated failure partway through a full rebuild")

    monkeypatch.setattr(warehouse, "_repair_and_build_views", boom)
    with pytest.raises(RuntimeError, match="simulated failure"):
        warehouse.build(data_dir, db_path)

    assert db_path.read_bytes() == before, "an interrupted full rebuild must not touch the existing warehouse file at all"
    building_path = db_path.with_name(db_path.name + ".building")
    assert building_path.exists(), "the half-built file is left behind as the marker of an interrupted build"


def test_a_leftover_building_file_is_replaced_and_logged(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """The marker an interrupted build leaves behind does not wedge the next
    one - it is logged and overwritten, not left to accumulate beside the real file."""
    data_dir = tmp_path / "parquet"
    _write_table_fixture(data_dir, "teams", {"team_id": "1", "abbreviation": "BOS"})
    db_path = tmp_path / "test.duckdb"
    building_path = db_path.with_name(db_path.name + ".building")
    building_path.write_bytes(b"leftover from a killed build")

    with caplog.at_level(logging.WARNING):
        warehouse.build(data_dir, db_path)

    assert "did not finish" in caplog.text
    assert db_path.exists()
    assert not building_path.exists()
    con = duckdb.connect(str(db_path))
    tables = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
    con.close()
    assert "teams" in tables


def test_a_successful_full_rebuild_leaves_no_building_file_behind(tmp_path: Path) -> None:
    """The temporary file is a marker of an INTERRUPTED build only - a clean run doesn't leave one sitting beside the warehouse."""
    data_dir = tmp_path / "parquet"
    _write_table_fixture(data_dir, "teams", {"team_id": "1", "abbreviation": "BOS"})
    db_path = tmp_path / "test.duckdb"

    warehouse.build(data_dir, db_path)

    assert not db_path.with_name(db_path.name + ".building").exists()


def test_a_partial_reload_still_writes_in_place(tmp_path: Path) -> None:
    """Only a full rebuild goes through the temp-file swap - a partial one
    depends on tables already in `db_path` that it is not reloading, so it
    has to write there directly, and never leaves a `.building` file."""
    data_dir = tmp_path / "parquet"
    _write_table_fixture(data_dir, "teams", {"team_id": "1", "abbreviation": "BOS"})
    _write_table_fixture(data_dir, "games", {"event_id": "100", "season": 2024, "date": "2024-01-01"})
    db_path = tmp_path / "test.duckdb"
    warehouse.build(data_dir, db_path)

    inode_before = db_path.stat().st_ino
    warehouse.build(data_dir, db_path, tables=["teams"])

    assert db_path.stat().st_ino == inode_before, "a partial reload must modify db_path in place, not replace it"
    assert not db_path.with_name(db_path.name + ".building").exists()


def test_the_preseason_is_on_disk_and_never_loaded(tmp_path: Path) -> None:
    """A pull with ``--season-types 1`` leaves exhibition games in the tree.
    No reader narrows them out, so the loader does: a row whose own
    ``season_type`` is 1 is left behind whatever directory it sits in, a
    regular-season row misfiled under ``season_type=1`` is kept, and a table
    with no season type loads whole. The power index's preseason SNAPSHOT is
    a forecast of the real season, not an exhibition, and stays."""
    data_dir = tmp_path / "parquet"
    for folder, event_id, season_type in (("season_type=1", "pre", 1), ("season_type=2", "reg", 2), ("season_type=1", "misfiled", 2), ("season_type=3", "post", 3)):
        d = data_dir / "games" / "season=2026" / folder
        d.mkdir(parents=True, exist_ok=True)
        pq.write_table(pa.Table.from_pylist([{"event_id": event_id, "season": 2026, "season_type": season_type, "date": "2025-10-05T00:00Z"}]), d / f"event_{event_id}.parquet")
    for athlete, season_type in (("1", 1), ("1", 2)):
        d = data_dir / "player_season_stats"
        d.mkdir(parents=True, exist_ok=True)
        pq.write_table(
            pa.Table.from_pylist([{"athlete_id": athlete, "season": 2026, "season_type": season_type, "team_id": "20", "gamesPlayed": 5, "points": 50}]),
            d / f"athlete_{athlete}_type_{season_type}.parquet",
        )
    _write_table_fixture(data_dir, "teams", {"team_id": "20", "abbreviation": "PHI"})
    _write_table_fixture(data_dir, "team_power_index", {"season": 2018, "season_type": 1, "team_id": "20", "bpi": -5.8})

    db_path = tmp_path / "nba.duckdb"
    warehouse.build(data_dir, db_path)

    con = duckdb.connect(str(db_path), read_only=True)
    try:
        assert con.execute("SELECT event_id FROM games ORDER BY 1").fetchall() == [("misfiled",), ("post",), ("reg",)]
        assert con.execute("SELECT season_type FROM player_season_stats").fetchall() == [(2,)]
        assert con.execute("SELECT count(*) FROM teams").fetchone() == (1,)
        assert con.execute("SELECT season_type FROM team_power_index").fetchall() == [(1,)]
    finally:
        con.close()
