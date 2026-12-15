"""Sanity tests for the flat-file storage layer: atomic writes and the O(1)
completion-marker primitives."""

from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from association.fetch import storage


def test_write_rows_then_exists(tmp_path: Path) -> None:
    path = tmp_path / "sub" / "data.parquet"
    assert not storage.exists(path)
    storage.write_rows(path, [{"a": 1}, {"a": 2}])
    assert storage.exists(path)


def test_write_rows_is_atomic_no_leftover_tmp_file(tmp_path: Path) -> None:
    path = tmp_path / "data.parquet"
    storage.write_rows(path, [{"a": 1}])
    assert not path.with_name(path.name + ".tmp").exists()


def test_write_rows_empty_list_is_noop(tmp_path: Path) -> None:
    path = tmp_path / "data.parquet"
    storage.write_rows(path, [])
    assert not path.exists()


def test_a_narrow_first_row_does_not_truncate_the_file(tmp_path: Path) -> None:
    """The real shape: ESPN's career endpoint leaves a scoreless season out of
    its `totals` category, so a career whose earliest line is a one-game stint
    parses to a narrow first row followed by full ones. Arrow infers its
    schema from the first row, so without care the file loses all 25 totals
    columns - and the player (Seth Curry among five) vanishes from the career
    points ranking, with nothing raised."""
    path = tmp_path / "career.parquet"
    storage.write_rows(
        path,
        [
            {"season": 2014, "team_id": "29", "gamesPlayed": 1},
            {"season": 2016, "team_id": "23", "gamesPlayed": 44, "points": 299},
            {"season": 2017, "team_id": "6", "gamesPlayed": 70, "points": 898},
        ],
    )
    table = pq.read_table(path)
    assert "points" in table.column_names
    assert table.column("points").to_pylist() == [None, 299, 898]
    assert table.column("season").to_pylist() == [2014, 2016, 2017]


def test_a_narrow_row_anywhere_keeps_every_column(tmp_path: Path) -> None:
    """Order must not matter in either direction: a narrow row last is the case
    that happened to work before, and it has to keep working."""
    path = tmp_path / "career.parquet"
    storage.write_rows(path, [{"a": 1, "b": 2}, {"a": 3}, {"a": 4, "c": 5}])
    table = pq.read_table(path)
    assert sorted(table.column_names) == ["a", "b", "c"]
    assert table.column("b").to_pylist() == [2, None, None]
    assert table.column("c").to_pylist() == [None, None, 5]


def test_homogeneous_rows_are_passed_through_unchanged(tmp_path: Path) -> None:
    """The common path - ~218,000 files a pull, almost none of them ragged -
    must not pay for the alignment, and must keep its column order."""
    rows = [{"x": 1, "y": "a"}, {"x": 2, "y": "b"}]
    assert storage._aligned(rows) is rows
    path = tmp_path / "flat.parquet"
    storage.write_rows(path, rows)
    assert pq.read_table(path).column_names == ["x", "y"]


def test_exists_false_for_zero_byte_file(tmp_path: Path) -> None:
    """A killed process could in principle leave a zero-byte file behind (though
    the atomic tmp+rename design should prevent it) - exists() must not treat
    an empty file as valid data."""
    path = tmp_path / "empty.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    assert not storage.exists(path)


def test_exists_false_for_missing_file(tmp_path: Path) -> None:
    assert not storage.exists(tmp_path / "nope.parquet")


def test_mark_complete_then_is_complete(tmp_path: Path) -> None:
    marker = tmp_path / "season=2024" / "season_type=2.marker"
    assert not storage.is_complete(marker)
    storage.mark_complete(marker)
    assert storage.is_complete(marker)


def test_mark_complete_creates_parent_dirs(tmp_path: Path) -> None:
    marker = tmp_path / "a" / "b" / "c.marker"
    storage.mark_complete(marker)
    assert marker.exists()


def test_concurrent_writers_of_the_same_path_do_not_corrupt_it(tmp_path: Path) -> None:
    """Two games sharing a player both cache that player's bio, so with
    --workers above 1 two threads really do write one path at the same time. A
    shared .tmp name had them interleaving into a single file, which then got
    renamed into place looking perfectly normal."""
    import threading

    path = tmp_path / "players" / "athlete_1.parquet"
    rows = [{"athlete_id": "1", "display_name": "LeBron James", "padding": "x" * 5000}]
    barrier = threading.Barrier(8, timeout=10)
    errors: list[BaseException] = []

    def write() -> None:
        try:
            barrier.wait()
            for _ in range(20):
                storage.write_rows(path, rows)
        except BaseException as exc:  # noqa: BLE001 - reported below
            errors.append(exc)

    threads = [threading.Thread(target=write) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    assert pq.read_table(path).to_pylist() == rows
    # No scratch files left behind, whichever writer got there last.
    assert [p.name for p in path.parent.iterdir()] == [path.name]


def test_a_marker_keeps_the_version_it_was_completed_with(tmp_path: Path) -> None:
    """A marker that only says "fetched" cannot be checked against a source
    that rewrites its files; one that holds the file's version can. A marker
    with no version, as every marker written before versions were kept is,
    reads as none - so its file is fetched whole once more."""
    marker = tmp_path / "_done" / "date=2026-04-12.marker"
    assert storage.completed_version(marker) is None
    storage.mark_complete(marker)
    assert storage.is_complete(marker)
    assert storage.completed_version(marker) is None
    storage.mark_complete(marker, '"79934ff8cda201fd379b317354e7a80e"')
    assert storage.completed_version(marker) == '"79934ff8cda201fd379b317354e7a80e"'


def test_holds_rows_says_whether_a_write_would_change_the_file(tmp_path: Path) -> None:
    path = tmp_path / "t" / "f.parquet"
    rows: list[dict[str, Any]] = [{"team_id": "1", "total": 1.5, "side": None}, {"team_id": "2", "total": None, "side": "Offense"}]
    assert not storage.holds_rows(path, rows)  # no file
    storage.write_rows(path, rows)
    assert storage.holds_rows(path, [dict(row) for row in rows])
    assert not storage.holds_rows(path, [{**rows[0], "total": 1.6}, rows[1]])
    assert not storage.holds_rows(path, rows[:1])
    assert not storage.holds_rows(path, [])
