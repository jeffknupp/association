#!/usr/bin/env python3
"""Fetch every calendar year of ESPN's transactions and load them.

    python scripts/backfill_transactions.py --dry-run
    python scripts/backfill_transactions.py --data-dir ./data/parquet --db-path ./nba.duckdb

A ``data pull`` asks only for the calendar years its seasons fall in, so a
warehouse built before the ``transactions`` table existed has none of the
years behind it. This asks for each from 2000, when ESPN's record begins: one
request a year.

Runs the real code path - ``Pipeline.fetch_transactions``, which writes through
``_write_rows`` and marks a year that is over complete, then
``warehouse.build``, which loads ``transactions`` and rebuilds
``player_transactions`` from it. Run again, it asks only for the years still
growing.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import duckdb

from association.cli.paths import default_data_dir, default_db_path
from association.fetch import warehouse
from association.fetch.client import ESPNClient
from association.fetch.pipeline import Pipeline
from association.fetch.transactions import TRANSACTIONS_FIRST_YEAR, transaction_years
from association.nba.season import today

_BY_YEAR = """
SELECT t.year, t.entries, count(p.sequence), count(p.athlete_id), count(*) FILTER (p.is_move), count(p.athlete_id) FILTER (p.is_move)
FROM (SELECT year, count(*) AS entries FROM transactions GROUP BY year) t LEFT JOIN player_transactions p USING (year)
GROUP BY ALL ORDER BY t.year"""


def main() -> int:
    """Fetch the years asked for, load them, and print what each holds."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data-dir", default=default_data_dir(), help="Parquet flat-file root")
    parser.add_argument("--db-path", default=default_db_path(), help="DuckDB warehouse file")
    parser.add_argument("--first-year", type=int, default=TRANSACTIONS_FIRST_YEAR)
    parser.add_argument("--rate-limit", type=float, default=2.0)
    parser.add_argument("--force", action="store_true", help="Ask again for the years already complete")
    parser.add_argument("--dry-run", action="store_true", help="Say which years would be asked for and stop")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    db_path, data_dir = Path(args.db_path), Path(args.data_dir)
    if not db_path.exists():
        print(f"error: no warehouse at {db_path}", file=sys.stderr)
        return 1
    # A season names the year it ends in and the one before.
    seasons = list(range(args.first_year + 1, today().year + 1))
    if args.dry_run:
        years = transaction_years(seasons, today())
        print(f"would ask for {len(years)} calendar years: {years[0]}-{years[-1]}")
        return 0

    pipeline = Pipeline(ESPNClient(rate_limit=args.rate_limit), data_dir, force=args.force)
    pipeline.fetch_transactions(seasons)
    warehouse.build(data_dir, db_path, tables=["transactions"])
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        print("year: entries, players named (resolved), of them moves (resolved)")
        for year, entries, named, resolved, moves, moved in con.execute(_BY_YEAR).fetchall():
            print(f"{year}: {entries}, {named} ({resolved}), {moves} ({moved})")
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
