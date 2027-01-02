"""Tests for ``player_transactions``: who a transaction's sentence names.

The names and the sentences are real. A name is settled by who had a box score
for a team the move names near its day, and never by a guess: the rows with a
NULL ``athlete_id`` here are as much the point as the rest.
"""

from datetime import date, timedelta

import duckdb
import pytest
from warehouse_rows import insert_rows

from association.fetch.repairs import player_transactions
from association.fetch.repairs.player_transactions import PLAYER_TRANSACTIONS_NEEDS, Roster, resolve
from association.fetch.transactions import Mention

_NEAR = date(2012, 10, 1)


def _roster(names: dict[str, str], played: dict[tuple[str, str], list[date]]) -> Roster:
    return Roster(names, {key: sorted(day.toordinal() for day in days) for key, days in played.items()})


def _waived(name: str, team: str = "18") -> Mention:
    return Mention("waived", name, from_team_id=team)


def _signed(name: str, team: str = "18") -> Mention:
    return Mention("signed", name, to_team_id=team)


def test_a_shared_name_is_the_one_who_played_for_the_team() -> None:
    roster = _roster({"1": "Marcus Williams", "2": "Marcus Williams"}, {("1", "17"): [_NEAR], ("2", "24"): [_NEAR]})
    assert resolve(_waived("Marcus Williams", "24"), {"24"}, _NEAR, roster) == ("2", "team")


def test_a_shared_name_two_could_be_is_nobody() -> None:
    """Two Chris Wrights, two Tony Mitchells: both on the team near the day, or neither and both elsewhere."""
    roster = _roster({"1": "Chris Wright", "2": "Chris Wright"}, {("1", "9"): [_NEAR], ("2", "9"): [_NEAR]})
    assert resolve(_waived("Chris Wright", "9"), {"9"}, _NEAR, roster) == (None, None)
    assert resolve(_waived("Chris Wright", "25"), {"25"}, _NEAR, roster) == (None, None)


def test_a_signing_that_never_played_there_is_the_one_active_holder() -> None:
    roster = _roster({"1": "Reggie Williams", "2": "Reggie Williams"}, {("1", "9"): [_NEAR], ("2", "24"): [_NEAR - timedelta(days=4000)]})
    assert resolve(_signed("Reggie Williams", "14"), {"14"}, _NEAR, roster) == ("1", "season")


def test_a_lone_holder_who_played_years_away_is_not_the_camp_signing() -> None:
    roster = _roster({"1": "Jawad Williams"}, {("1", "5"): [_NEAR + timedelta(days=1400)]})
    assert resolve(_signed("Jawad Williams", "24"), {"24"}, _NEAR, roster) == (None, None)


@pytest.mark.parametrize(("written", "held"), [("P.J. Washington", "PJ Washington Jr."), ("Jokic", "Jokic"), ("Penny Hardaway", "Anfernee Hardaway"), ("Ron Artest", "Metta World Peace")])
def test_a_name_spelled_another_way_is_its_holder(written: str, held: str) -> None:
    roster = _roster({"1": held}, {("1", "18"): [_NEAR]})
    assert resolve(_waived(written), {"18"}, _NEAR, roster) == ("1", "team")


@pytest.mark.parametrize(("written", "held"), [("Jimmy Butle", "Jimmy Butler III"), ("J Tsakalidis", "Jake Tsakalidis"), ("Wes Matthews", "Wesley Matthews"), ("Gustavo Ayon", "Gustavo Alfonso Ayon")])
def test_a_near_spelling_is_read_only_on_the_teams_the_move_names(written: str, held: str) -> None:
    roster = _roster({"1": held}, {("1", "18"): [_NEAR]})
    assert resolve(_signed(written), {"18"}, _NEAR, roster) == ("1", "spelling")
    assert resolve(_signed(written, "24"), {"24"}, _NEAR, roster) == (None, None)


def test_a_man_still_playing_there_is_not_the_one_waived() -> None:
    """Brooklyn waived Bryce Brown out of camp in October 2021, and Bruce Brown played for it that month."""
    day = date(2021, 10, 11)
    roster = _roster({"1": "Bruce Brown"}, {("1", "17"): [day + timedelta(days=8)]})
    assert resolve(_waived("Bryce Brown", "17"), {"17"}, day, roster) == (None, None)
    gone = _roster({"1": "Bruce Brown"}, {("1", "17"): [day - timedelta(days=8)]})
    assert resolve(_waived("Bryce Brown", "17"), {"17"}, day, gone) == ("1", "spelling")


def _warehouse(entries: list[tuple[str, str, str]]) -> duckdb.DuckDBPyConnection:
    """Doncic's two teams in February 2025, his old one's last box row in December, and ``entries``."""
    con = duckdb.connect()
    con.execute("CREATE TABLE players (athlete_id VARCHAR, display_name VARCHAR)")
    con.execute("CREATE TABLE games (event_id VARCHAR, season BIGINT, date VARCHAR)")
    con.execute("CREATE TABLE player_box_stats (event_id VARCHAR, season BIGINT, athlete_id VARCHAR, team_id VARCHAR)")
    con.execute("CREATE TABLE transactions (year BIGINT, sequence BIGINT, transaction_date VARCHAR, team_id VARCHAR, description VARCHAR)")
    insert_rows(con, "players", [("3945274", "Luka Doncic"), ("4576087", "Max Christie")])
    insert_rows(con, "games", [("a", 2025, "2024-12-26T01:00Z"), ("b", 2025, "2025-02-11T03:30Z")])
    insert_rows(con, "player_box_stats", [("a", 2025, "3945274", "6"), ("b", 2025, "3945274", "13"), ("b", 2025, "4576087", "6")])
    insert_rows(con, "transactions", [(2025, n, day, team, said) for n, (day, team, said) in enumerate(entries, start=1)])
    return con


_TRADE = ("2025-02-02", "6", "Received G Max Christie from the Los Angeles Lakers in exchange for G Luka Doncic.")


def test_the_table_has_a_row_per_player_with_his_two_teams() -> None:
    """Served twice word for word, as ESPN does, and read once."""
    con = _warehouse([_TRADE, _TRADE, ("2025-09-25", "6", "Signed G Nobody Here.")])
    player_transactions.build_table(con, set(PLAYER_TRANSACTIONS_NEEDS))
    assert con.execute(
        "SELECT sequence, transaction_date, kind, is_move, player_name, athlete_id, resolved_by, from_team_id, to_team_id FROM player_transactions ORDER BY sequence, player_name"
    ).fetchall() == [
        (1, date(2025, 2, 2), "traded", True, "Luka Doncic", "3945274", "team", "6", "13"),
        (1, date(2025, 2, 2), "traded", True, "Max Christie", "4576087", "team", "13", "6"),
        (3, date(2025, 9, 25), "signed", True, "Nobody Here", None, None, None, "6"),
    ]


def test_an_empty_record_is_an_empty_table_and_an_absent_one_no_table(caplog: pytest.LogCaptureFixture) -> None:
    con = _warehouse([])
    player_transactions.build_table(con, set(PLAYER_TRANSACTIONS_NEEDS))
    assert con.execute("SELECT count(*) FROM player_transactions").fetchone() == (0,)
    con.execute("DROP TABLE player_transactions")
    with caplog.at_level("INFO"):
        player_transactions.build_table(con, set(PLAYER_TRANSACTIONS_NEEDS) - {"transactions"})
    assert "needs transactions" in caplog.text
    assert "player_transactions" not in {name for (name,) in con.execute("SHOW TABLES").fetchall()}
