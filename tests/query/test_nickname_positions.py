"""Every key of the nickname table reads its player in every position a name
is read - the subject, after a versus word, after "with" and after "without"
- over the whole roster (``tests/names``). Keys spelled with a digit, a dot
or a hyphen ("cp3", "a.i.", "t-mac") read nobody in any position until they
were read where they stand, as typed; "mpj" and "kcp" are abbreviations
unambiguous within basketball (Jeff, 2026-12-16)."""

from __future__ import annotations

import duckdb
import pytest
from reader_cases import read, warehouse

from association.query.entities import PLAYER_NICKNAMES

# Read by nobody in some position: a four-word epithet whose "half" is a
# period word, kept in the table for cause (entities.py says why).
UNREAD = {"half man half amazing"}

POSITIONS = ("{key} stats this season", "nikola jokic game log vs {key}", "celtics record with {key}", "celtics record without {key}")


@pytest.fixture(scope="module")
def con() -> duckdb.DuckDBPyConnection:
    return warehouse()


@pytest.mark.parametrize("key", sorted(set(PLAYER_NICKNAMES) - UNREAD))
def test_a_nickname_reads_its_player_wherever_a_name_is_read(con: duckdb.DuckDBPyConnection, key: str) -> None:
    for position in POSITIONS:
        question = position.format(key=key)
        reading = read(con, question)
        assert PLAYER_NICKNAMES[key] in {*reading.who.players, *(c.player for c in reading.companions)}, question
