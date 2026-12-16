#!/usr/bin/env python3
"""Warehouse check for entities.PLAYER_NICKNAMES.

The table is hand-curated and its correctness is a claim about the warehouse,
not about the code: every value has to name exactly one player, and no key may
be a name token that belongs only to somebody else. Neither can be asserted in
pytest, which runs offline against fixtures - so it lives here, next to
check_coverage.py, and needs a built warehouse but no ollama.

    python scripts/check_nicknames.py [--db-path ./nba.duckdb]

Run it after editing the table. A failure is one of three things: a value that
no longer matches a player (an ESPN spelling change, or a player the current
warehouse does not reach back far enough to hold), a value that became
ambiguous, or a key that collides with a real player's name.
"""

from __future__ import annotations

import argparse
import re
import sys

import duckdb

from association.cli.paths import default_db_path
from association.query.entities import PLAYER_NICKNAMES, _initials, active_of, players_of
from association.query.names import loaded as names_loaded

# Keys that ARE another player's real name token, kept on purpose: one player
# dominates the shorthand badly enough that a question carrying only it cannot
# reliably have meant the other. Listed rather than waved through by a rule, so
# that adding a fifth is a decision somebody makes explicitly - the same reason
# PLAYER_NICKNAMES is curated instead of derived.
DELIBERATE_COLLISIONS = {
    "melo",  # Fab Melo, 19 games in the warehouse; "Melo" is Carmelo Anthony.
    "mj",  # MJ Walker, 3 games; "MJ" is Michael Jordan.
    "russ",  # Russ Smith, 66 games; "Russ" is Russell Westbrook.
    "shaq",  # Shaq Buchanan, 3 games; "Shaq" is Shaquille O'Neal.
}


# Two-letter initials name several players on record whatever the key, and
# usually two active ones: these are kept because basketball reads each as
# one player (Jeff, 2026-12-16: an abbreviation unambiguous within basketball
# is supported, an ambiguous one - "jb", Jaylen Brown or Jalen Brunson - is
# not). Listed so adding another is a decision, as DELIBERATE_COLLISIONS is.
# A key of three letters or more that is its player's initials must be the
# initials of no other player active in the latest season (initials_shared).
DELIBERATE_INITIALS = {
    "ad",  # Anthony Davis; Ayo Dosunmu and Andre Drummond are active.
    "kd",  # Kevin Durant; Kris Dunn is active.
    "kg",  # Kevin Garnett; Keshon Gilbert, Kyshawn and Keyonte George are active.
    "mj",  # Michael Jordan; none active.
    "vc",  # Vince Carter; none active.
    "ai",  # Allen Iverson; none active.
}


def initials_shared(nicknames: dict[str, str], active: list[str]) -> dict[str, list[str]]:
    """Each key of ``nicknames`` that is its player's initials ("mpj") and
    the initials of another player of ``active`` too, with those players -
    an ambiguous abbreviation, which the table does not hold - leaving out
    :data:`DELIBERATE_INITIALS`."""
    shared: dict[str, list[str]] = {}
    for key, target in nicknames.items():
        if key in DELIBERATE_INITIALS or key != _initials(target):
            continue
        others = sorted(name for name in active if name != target and _initials(name) == key)
        if others:
            shared[key] = others
    return shared


def main() -> int:
    """Check every nickname against the warehouse. Returns a process exit code."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--db-path", default=default_db_path())
    args = parser.parse_args()

    con = duckdb.connect(args.db_path, read_only=True)
    names = [r[0] for r in con.execute("SELECT display_name FROM players").fetchall()]
    # Tokens as a person would type them: "Karl-Anthony" is two, "Ja'Kobe" two.
    owners: dict[str, set[str]] = {}
    for name in names:
        for token in re.split(r"[^A-Za-z0-9.]+", name):
            if token:
                owners.setdefault(token.casefold(), set()).add(name)

    failures = 0
    for nick, target in sorted(PLAYER_NICKNAMES.items()):
        hits = [n for n in names if n.casefold() == target.casefold()]
        if len(hits) != 1:
            print(f"FAIL  {nick!r} -> {target!r}: matches {len(hits)} players {hits[:3]}")
            failures += 1
            continue
        stolen = owners.get(nick, set()) - {target}
        if stolen and target not in owners.get(nick, set()) and nick not in DELIBERATE_COLLISIONS:
            # The key is somebody's actual name and NOT the target's - the
            # override would answer about the wrong person. A key the target
            # also owns is fine: that is "melo", "shaq", "luka".
            print(f"FAIL  {nick!r} -> {target!r}: {nick!r} is the name of {sorted(stolen)[:3]}")
            failures += 1

    with names_loaded():
        index = players_of(con)
        active_ids = {str(each) for each in active_of(con).ids}
        active = [str(name) for athlete_id, name in index.rows if name and str(athlete_id) in active_ids]
    for key, others in sorted(initials_shared(PLAYER_NICKNAMES, active).items()):
        print(f"FAIL  {key!r} -> {PLAYER_NICKNAMES[key]!r}: also the initials of {others[:3]}, active in the latest season")
        failures += 1

    print(f"\n{len(PLAYER_NICKNAMES) - failures}/{len(PLAYER_NICKNAMES)} nicknames check out against {args.db_path}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
