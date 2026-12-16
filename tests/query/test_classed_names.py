"""Jeff's call 2 (Phase 7): a word of a closed class - a month, a weekday, a
period word, a stat word, a versus word - is a name only beside another word
of that player's name. Measured before the phase, a classed word was read
into a name in 3 of the 2,698 readings, each a stat word kept as an absent
teammate ("most fga without fgm", "without threes", ISSUES.md #449)."""

from __future__ import annotations

import duckdb
import pytest
from reader_cases import read, warehouse


@pytest.fixture(scope="module")
def con() -> duckdb.DuckDBPyConnection:
    return warehouse()


@pytest.mark.parametrize("question", ["nba most fga without fgm", "most ppg without threes", "most ppg without free throws", "jokic stats without fta"])
def test_a_stat_word_after_without_is_no_teammate(con: duckdb.DuckDBPyConnection, question: str) -> None:
    assert read(con, question).companions == ()


def test_a_classed_word_beside_the_rest_of_a_name_is_his(con: duckdb.DuckDBPyConnection) -> None:
    assert read(con, "sean may career stats").who.players == ("Sean May",)
    assert read(con, "jan vesely career stats").who.players == ("Jan Vesely",)
    assert "Sean May" not in read(con, "most points in may 2019").who.players
