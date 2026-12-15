#!/usr/bin/env python3
"""Build a warehouse as of the end of one season, for the harnesses that pin the date.

    python scripts/freeze_warehouse.py --through-season 2026 --db-path nba-2026-09-30.duckdb
    python scripts/freeze_warehouse.py --through-season 2026 --db-path nba-2026-09-30.duckdb --overlay data/frozen-2026-09-30/overlay

The recorded populations answer as of 2026-09-30 (``ASSOCIATION_TODAY``), and
the yardstick's and the feed sample's keys hold that day's figures. The live
warehouse does not stand still: once it held 2026-27 games, "the past two
seasons" read three under the pin, a career gained games its key never saw,
and a rookie's surname moved a reading (``ISSUES.md`` #557, #558). So those
harnesses read a frozen warehouse (Jeff, 2026-12-15), and this script is how
one is made.

It writes a second Parquet tree beside the real one and runs the ordinary
loader over it (``warehouse.build``), so every view and derived table is the
loader's own. The tree holds:

- every table filed by season: hard links to the files of each season up to
  ``--through-season``, nothing copied;
- a table whose files are not filed by season but whose rows carry one
  (``player_season_stats``, one file per player's career): its rows up to that
  season, written as one file;
- ``players``: the players with a box score or a season line in what was kept.
  A player first seen after the cut, or only ever in an exhibition, is in the
  real tree's bios and was in no warehouse of the day;
- ``teams`` and the glossary: linked whole.

``--overlay DIR`` replaces a table with ``DIR/<table>.parquet`` (its rows up to
the season). That is for a table the SOURCE has rewritten since: ESPN
recomputed its NetPoints files for past seasons in place (``DATA.md``), so
today's tree cannot give the figures a key was written from, and only a copy
taken before the rewrite can. Say in the overlay's own README where each file
came from.

Nothing here touches the real tree or the real warehouse. Re-runnable: the
frozen tree is rebuilt from scratch each time.
"""

from __future__ import annotations

import argparse
import logging
import os
import shutil
import sys
from pathlib import Path

import duckdb

from association.cli.paths import DB_FILENAME, default_data_dir
from association.fetch import warehouse

log = logging.getLogger("freeze_warehouse")

SEASON_DIR = "season="


def _season_of(directory: Path) -> int:
    return int(directory.name.removeprefix(SEASON_DIR))


def _link_tree(source: Path, target: Path) -> int:
    """Hard-link every Parquet file under ``source`` at the same place under ``target``; the count."""
    count = 0
    for path in source.rglob("*.parquet"):
        linked = target / path.relative_to(source)
        linked.parent.mkdir(parents=True, exist_ok=True)
        os.link(path, linked)
        count += 1
    return count


def _write_rows(con: duckdb.DuckDBPyConnection, select: str, parameters: list[object], target: Path) -> int:
    """Write ``select``'s rows as the one file of a table in the frozen tree; the count."""
    target.mkdir(parents=True, exist_ok=True)
    con.execute(f"COPY ({select}) TO '{target / 'frozen.parquet'}' (FORMAT parquet)", parameters)
    counted = con.execute("SELECT count(*) FROM read_parquet(?)", [str(target / "frozen.parquet")]).fetchone()
    return int(counted[0]) if counted else 0


def freeze_table(con: duckdb.DuckDBPyConnection, table: str, source: Path, target: Path, through: int, overlay: Path | None) -> str:
    """Put ``table`` into the frozen tree and say how, for the log."""
    replaced = overlay / f"{table}.parquet" if overlay is not None else None
    if replaced is not None and replaced.exists():
        rows = _write_rows(con, "SELECT * FROM read_parquet(?) WHERE season <= ?", [str(replaced), through], target)
        return f"{rows} rows from the overlay"
    if not any(source.rglob("*.parquet")):
        return "not on disk"
    seasons = [d for d in source.iterdir() if d.is_dir() and d.name.startswith(SEASON_DIR)]
    if seasons:
        if any(source.glob("*.parquet")):
            raise SystemExit(f"{table}: files both inside and outside season directories - not a layout this script reads")
        files = sum(_link_tree(d, target / d.name) for d in seasons if _season_of(d) <= through)
        return f"{files} files linked, seasons to {through}"
    glob = str(source / "**" / "*.parquet")
    read = "read_parquet(?, hive_partitioning=false, union_by_name=true)"
    columns = {row[0] for row in con.execute(f"DESCRIBE SELECT * FROM {read}", [glob]).fetchall()}
    if "season" in columns:
        rows = _write_rows(con, f"SELECT * FROM {read} WHERE season <= ?", [glob, through], target)
        return f"{rows} rows to {through}, written as one file"
    return f"{_link_tree(source, target)} files linked whole"


def freeze_players(con: duckdb.DuckDBPyConnection, source: Path, tree: Path) -> str:
    """``players`` cut to those the kept box scores and season lines hold, exhibitions aside as the loader leaves them."""
    read = "read_parquet(?, hive_partitioning=false, union_by_name=true)"
    seen = (
        f"SELECT athlete_id FROM {read} WHERE season_type IS DISTINCT FROM {warehouse.PRESEASON} "  # the loader's own rule for what is no game
        f"UNION SELECT athlete_id FROM {read}"
    )
    globs = [str(tree / "player_box_stats" / "**" / "*.parquet"), str(tree / "player_season_stats" / "**" / "*.parquet"), str(source / "**" / "*.parquet")]
    rows = _write_rows(con, f"WITH seen AS ({seen}) SELECT p.* FROM {read} p WHERE p.athlete_id IN (SELECT athlete_id FROM seen)", globs, tree / "players")
    return f"{rows} players with a game or a season line in what was kept"


def main() -> int:
    """Build the frozen tree and load it."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--through-season", type=int, required=True, help="the last season kept, named for the year it ends")
    parser.add_argument("--db-path", type=Path, required=True, help="the frozen warehouse to write")
    parser.add_argument("--data-dir", type=Path, default=None, help="the real Parquet tree (default: the CLI's)")
    parser.add_argument("--tree", type=Path, default=None, help="where the frozen tree goes (default: <data-dir>/../frozen-through-<season>/parquet)")
    parser.add_argument("--overlay", type=Path, default=None, help="a directory of <table>.parquet files that replace those tables")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    data_dir = Path(args.data_dir or default_data_dir()).resolve()
    tree = (args.tree or data_dir.parent / f"frozen-through-{args.through_season}" / "parquet").resolve()
    if args.db_path.name == DB_FILENAME or tree == data_dir:
        raise SystemExit("refusing to write over the real warehouse or the real tree")
    if tree.exists():
        shutil.rmtree(tree)
    con = duckdb.connect()
    for table in warehouse.TABLES:
        if table != "players":
            log.info("%s: %s", table, freeze_table(con, table, data_dir / table, tree / table, args.through_season, args.overlay))
    log.info("players: %s", freeze_players(con, data_dir / "players", tree))
    con.close()
    warehouse.build(tree, args.db_path)
    log.info("frozen warehouse: %s (through season %s, from %s)", args.db_path, args.through_season, data_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
