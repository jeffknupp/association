"""ESPN's transactions: the fetch, and the grammar that reads a sentence.

Every sentence in :data:`FORMS` is one ESPN served (``transactions?season=``,
2000 to 2026), some cut to the clauses the form is about, with its date and the
team it is filed under: one per form the entries are written in. ``from>to`` is a team id each side, ``-`` where the sentence
does not say.
"""

from pathlib import Path
from typing import Any

import duckdb
import pytest

from association.fetch import storage, warehouse
from association.fetch.pipeline import Pipeline
from association.fetch.transactions import KINDS, MOVES, TRANSACTIONS_URL, parse_transactions, read_sentence

FORMS: dict[str, tuple[str, str, str, list[str]]] = {
    "a trade, both sides": (
        "2024-02-08",
        "21",
        "Acquired F Royce O'Neale from Brooklyn and F David Roddy from Memphis in exchange for F Keita Bates-Diop, G Jordan Goodwin and three future "
        "second-round picks to Brooklyn, and F/C Chimezie Metu, F Yuta Wantanabe and a 2026 first-round pick to Memphis.",
        ["traded Royce O'Neale 17>21", "traded David Roddy 29>21", "traded Keita Bates-Diop 21>17", "traded Jordan Goodwin 21>17", "traded Chimezie Metu 21>29", "traded Yuta Wantanabe 21>29"],
    ),
    "a trade, the verb turned round": (
        "2017-07-06",
        "25",
        "Acquired F Paul George from Indiana for G Victor Oladipo and F Domantas Sabonis.",
        ["traded Paul George 11>25", "traded Victor Oladipo 25>11", "traded Domantas Sabonis 25>11"],
    ),
    "a trade, sent to, the other side back": (
        "2016-09-22",
        "15",
        "Traded G Tyler Ennis to Houston for F Michael Beasley.",
        ["traded Tyler Ennis 15>10", "traded Michael Beasley 10>15"],
    ),
    "a trade naming no other team": (
        "2021-01-14",
        "5",
        "Acquired C Jarrett Allen, F Taurean Prince, the draft rights to F Aleksandar Vezenkov and a swap 2024 2nd round picks in exchange for G "
        "Dante Exum, a conditional 2022 1st round pick (MIL own) and a TPE.",
        ["traded Jarrett Allen ->5", "traded Taurean Prince ->5", "rights_traded Aleksandar Vezenkov ->5", "traded Dante Exum 5>-"],
    ),
    "a trade among several, one leg stated": (
        "2024-02-08",
        "20",
        "Acquired G Buddy Hield from Indiana in a three-team trade sending F Marcus Morris Sr. and draft consideration to San Antonio.",
        ["traded Buddy Hield 11>20", "traded Marcus Morris Sr. 20>24"],
    ),
    "a trade among several, who came from whom unsaid": (
        "2004-02-15",
        "18",
        "Acquired forward Tim Thomas and center Nazr Mohammed in a three-team trade involving the Milwaukee Bucks and Atlanta Hawks.",
        ["traded Tim Thomas ->18", "traded Nazr Mohammed ->18"],
    ),
    "a trade whose middle list could be either side's": (
        "2010-12-18",
        "19",
        "Traded F Rashard Lewis to Washington for G Gilbert Arenas and G Vince Carter, G Mickael Pietrus and C Marcin Gortat to Phoenix for F Hedo Turkoglu, G-F Jason Richardson and F Earl Clark.",
        [
            "traded Rashard Lewis 19>27",
            "traded Gilbert Arenas ->-",
            "traded Vince Carter ->-",
            "traded Mickael Pietrus ->-",
            "traded Marcin Gortat ->-",
            "traded Hedo Turkoglu ->19",
            "traded Jason Richardson ->19",
            "traded Earl Clark ->19",
        ],
    ),
    "a third team's trade in another's entry": (
        "2013-07-10",
        "26",
        "Re-signed G Randy Foye and traded him to Denver and sent G Kevin Murphy to Golden State. Golden State received G Andre Iguodala from Denver "
        "and sent the Nuggets a 2018 second-round draft pick.",
        ["re_signed Randy Foye ->26", "traded Randy Foye 26>7", "traded Kevin Murphy 26>9", "traded Andre Iguodala 7>9"],
    ),
    "the player's old team before his position": (
        "2026-02-03",
        "4",
        "Acquired Minnesota G Mike Conley Jr. and Detroit G Jaden Ivey in a three-team trade.",
        ["traded Mike Conley Jr. 16>4", "traded Jaden Ivey 8>4"],
    ),
    "a pick's history is not a player's team": (
        "2024-10-02",
        "18",
        "Acquired F/C Karl-Anthony Towns from Minnesota Timberwolves for F Keita Bates-Diop, G Donte DiVincenzo, F Julius Randle and a first round pick (via Detroit).",
        ["traded Karl-Anthony Towns 16>18", "traded Keita Bates-Diop 18>16", "traded Donte DiVincenzo 18>16", "traded Julius Randle 18>16"],
    ),
    "a trade of draft rights": ("2003-06-26", "15", "Traded the rights to guard Keith Bogans to  the Orlando Magic for cash considerations.", ["rights_traded Keith Bogans 15>19"]),
    "a trade rescinded": (
        "2022-01-13",
        "8",
        "Rescinded the Monday trade sending G Rodney McGruder and a 2022-second round pick to Denver for C Bol Bol.",
        ["rescinded Rodney McGruder ->-", "rescinded Bol Bol ->-"],
    ),
    "2007's entries, filed under the team he came to": (
        "2007-02-22",
        "28",
        "G Juan Dixon Traded for G Fred Jones",
        ["traded Juan Dixon ->28", "traded Fred Jones 28>-"],
    ),
    "2007's entries, several in one": (
        "2007-02-27",
        "8",
        "G Will Blalock Waived; F Amir Johnson Waived ",
        ["waived Will Blalock 8>-", "waived Amir Johnson 8>-"],
    ),
    "a signing, where he had been": (
        "2003-07-26",
        "8",
        "Signed free agent center Elden Campbell, who had been with the Seattle SuperSonics, to a multi-year contract.",
        ["signed/multi_year Elden Campbell 25>8"],
    ),
    "signings of two contracts in one list": (
        "2015-07-09",
        "18",
        "Signed C Robin Lopez to a four-year contract and G Arron Afflalo and F Derrick Williams to two-year contracts.",
        ["signed/multi_year Robin Lopez ->18", "signed/multi_year Arron Afflalo ->18", "signed/multi_year Derrick Williams ->18"],
    ),
    "a 10-day contract and a waiver": (
        "2022-01-19",
        "18",
        "Signed G Ryan Arcidiacono to a 10-day contract. Waived F Solomon Hill.",
        ["signed/ten_day Ryan Arcidiacono ->18", "waived Solomon Hill 18>-"],
    ),
    "a two-way contract and one converted": (
        "2024-03-02",
        "24",
        "Converted the contract of F Dominick Barlow to a NBA contract. Signed F RaiQuan Gray and G Jamaree Bouyea to two-way contracts. Waived F Mamdi Diakite.",
        ["converted Dominick Barlow ->-", "signed/two_way RaiQuan Gray ->24", "signed/two_way Jamaree Bouyea ->24", "waived Mamdi Diakite 24>-"],
    ),
    "the rest of the season": ("2014-04-16", "18", "Signed F Lamar Odom for the remainder of the season.", ["signed/rest_of_season Lamar Odom ->18"]),
    "an extension moves nobody": ("2025-07-14", "16", "Re-signed C Naz Reid to a contract extension.", ["extended Naz Reid ->-"]),
    "an offer sheet moves nobody": ("2011-12-11", "9", "Waived G Charlie Bell. Signed C DeAndre Jordan to an offer sheet.", ["waived Charlie Bell 9>-", "offer_sheet DeAndre Jordan ->-"]),
    "re-signed, written as two words": ("2013-07-25", "18", "Re-Signed F Kenyon Martin.", ["re_signed Kenyon Martin ->18"]),
    "signed, then waived, all of them": (
        "2022-10-15",
        "16",
        "Signed Gs Matt Lewis and Emmanuel Mudiay and F Phillip Wheeler then waived all of them.",
        ["signed Matt Lewis ->16", "signed Emmanuel Mudiay ->16", "signed Phillip Wheeler ->16", "waived Matt Lewis 16>-", "waived Emmanuel Mudiay 16>-", "waived Phillip Wheeler 16>-"],
    ),
    "a surname for a player already named": (
        "2022-02-10",
        "28",
        "Acquired Fs Drew Eubanks and Thaddeus Young from San Antonio in exchange for G Goran Dragic and draft considerations, then waived Eubanks.",
        ["traded Drew Eubanks 24>28", "traded Thaddeus Young 24>28", "traded Goran Dragic 28>24", "waived Drew Eubanks 28>-"],
    ),
    "a buyout and its waiver": (
        "2010-02-25",
        "27",
        "Bought out the contract of C Zydrunas Ilgauskas and waived him.",
        ["bought_out Zydrunas Ilgauskas 27>-", "waived Zydrunas Ilgauskas 27>-"],
    ),
    "a contract voided": ("2011-12-19", "23", "Voided the contract of F-C Chuck Hayes after he failed a physical.", ["contract_ended Chuck Hayes 23>-"]),
    "the injured list, both ways": (
        "2001-11-13",
        "1",
        "Activated forward Shareef Abdur-Rahim from the injured list; placed forward Chris Crawford on the injured list with a torn left ACL; signed forward Mark Strickland.",
        ["activated Shareef Abdur-Rahim ->-", "injured_list Chris Crawford ->-", "signed Mark Strickland ->1"],
    ),
    "two on the injured list, each with his injury": (
        "2001-04-17",
        "15",
        "Placed guard Sam Cassell on the injured list with a strained right hip flexor and forward Jason Caffey on the injured list with left knee tendinitis.",
        ["injured_list Sam Cassell ->-", "injured_list Jason Caffey ->-"],
    ),
    "the G League": (
        "2014-12-31",
        "21",
        "Recalled Gs Tyler Ennis and Archie Goodwin and F T.J. Warren from Bakersfield (NBADL).",
        ["recalled Tyler Ennis ->-", "recalled Archie Goodwin ->-", "recalled T.J. Warren ->-"],
    ),
    "options": (
        "2006-10-29",
        "7",
        "Exercised their fourth-year option on guard J.R. Smith and third-year option on forward Linas Kleiza.",
        ["option_exercised J.R. Smith ->-", "option_exercised Linas Kleiza ->-"],
    ),
    "a qualifying offer withdrawn": (
        "2002-07-24",
        "20",
        "Rescinded their qualifying offer to forward Matt Harpring, making him an unrestricted free agent.",
        ["renounced Matt Harpring ->-"],
    ),
    "a fine": (
        "2013-11-02",
        "17",
        "Fined C-F Andray Blatche $15,000 for making an obscene gesture during a Nov. 1 against Miami.",
        ["fined Andray Blatche ->-"],
    ),
    "staff are not players": (
        "2004-01-26",
        "17",
        "Fired coach Byron Scott; named Lawrence Frank interim coach and Brian Hill assistant coach; signed guard Hubert Davis to a 10-day contract.",
        ["signed/ten_day Hubert Davis ->17"],
    ),
    "staff with no title among the words": ("2006-01-25", "28", "Named Jerome Williams community  representative.", []),
    "an offer matched": ("2009-07-13", "19", "Exercised its right of first refusal and retained  center Marcin Gortat.", ["offer_matched Marcin Gortat ->-"]),
    "a full stop that belongs to the name": (
        "2024-07-07",
        "20",
        "Signed C Andre Drummond and F Kelly Oubre Jr.. Re-signed G Tyrese Maxey.",
        ["signed Andre Drummond ->20", "signed Kelly Oubre Jr. ->20", "re_signed Tyrese Maxey ->20"],
    ),
}


def _said(day: str, team: str, sentence: str) -> list[str]:
    """Each mention as ``kind[/contract] name from>to``."""
    return [f"{m.kind}{f'/{m.contract}' if m.contract else ''} {m.name} {m.from_team_id or '-'}>{m.to_team_id or '-'}" for m in read_sentence(sentence, team, day).mentions]


@pytest.mark.parametrize("form", FORMS)
def test_each_form_of_sentence_is_read(form: str) -> None:
    day, team, sentence, said = FORMS[form]
    assert _said(day, team, sentence) == said
    assert read_sentence(sentence, team, day).unread == ()


def test_every_kind_read_is_declared() -> None:
    kinds = {m.kind for day, team, sentence, _ in FORMS.values() for m in read_sentence(sentence, team, day).mentions}
    assert kinds <= KINDS
    assert MOVES <= KINDS


def test_charlotte_and_the_hornets_are_read_by_the_day() -> None:
    """The Hornets left Charlotte for New Orleans in 2002, and a new Charlotte team took the name in 2014."""
    assert _said("2001-10-25", "20", "Acquired forward Derrick Coleman from the Charlotte Hornets and forward Corie Blount and guard Vonteego Cummings from the Golden State Warriors.") == [
        "traded Derrick Coleman 3>20",
        "traded Corie Blount 9>20",
        "traded Vonteego Cummings 9>20",
    ]
    # No entry says "Charlotte" alone of the first team; the rule does not depend on one being absent.
    assert _said("2001-10-25", "20", "Acquired forward Derrick Coleman from Charlotte.") == ["traded Derrick Coleman 3>20"]
    assert _said("2009-07-28", "30", "Acquired center Tyson Chandler from the  New Orleans Hornets for forward/center Emeka Okafor.") == ["traded Tyson Chandler 3>30", "traded Emeka Okafor 30>3"]
    assert _said("2012-06-26", "8", "Traded G Ben Gordon and a future first-round draft choice to Charlotte for G-F Corey Maggette.") == ["traded Ben Gordon 8>30", "traded Corey Maggette 30>8"]
    assert _said("2024-01-23", "14", "Acquired G Terry Rozier from Charlotte Hornets for a 2027 first-round draft pick and G Kyle Lowry.") == ["traded Terry Rozier 30>14", "traded Kyle Lowry 14>30"]


def test_los_angeles_is_a_team_only_where_the_entry_says_which() -> None:
    unsaid = _said("2022-02-10", "15", "Traded G Rodney Hood and F Semi Ojeleye to Los Angeles in exchange for C Serge Ibaka along with two second-round picks and cash.")
    assert unsaid == ["traded Rodney Hood 15>-", "traded Semi Ojeleye 15>-", "traded Serge Ibaka ->15"]
    assert _said("2012-07-11", "21", "Signed G Steve Nash and traded him to the L.A. Lakers for 2013 and 2015 first-round draft picks.")[-1] == "traded Steve Nash 21>13"


def test_a_clause_nothing_reads_is_said() -> None:
    assert read_sentence("Teleported F Kenyon Martin.", "18", "2013-07-25").unread == ("Teleported F Kenyon Martin",)


# ---------------- the fetch ----------------


def _entry(day: str, sentence: str, team: str | None = "6") -> dict[str, Any]:
    return {"date": f"{day}T08:00Z", "description": sentence, "team": {"id": team, "displayName": "Dallas Mavericks"} if team else None}


class _Served:
    """ESPN's endpoint over ``years``, paging at ``page_size``; ``declared`` overstates a year's count."""

    def __init__(self, years: dict[int, list[dict[str, Any]]], page_size: int = 1000) -> None:
        self.years, self.page_size = years, page_size
        self.declared: dict[int, int] = {}
        self.asked: list[tuple[int, int]] = []

    def get_json(self, url: str, params: dict[str, Any] | None = None) -> Any:
        assert url == TRANSACTIONS_URL
        assert params is not None
        year, page = params["season"], params["page"]
        self.asked.append((year, page))
        held = self.years.get(year)
        if held is None:
            return None
        body: dict[str, Any] = {"count": self.declared.get(year, len(held)), "pageCount": -(-len(held) // self.page_size)}
        # A year with none has no "transactions" key at all.
        return body | ({"transactions": held[(page - 1) * self.page_size : page * self.page_size]} if held else {})

    def get_collection(self, url: str, params: dict[str, Any] | None = None) -> list[Any]:
        raise AssertionError(url)

    def get_json_if_changed(self, url: str, version: str | None) -> Any:
        raise AssertionError(url)


def _path(root: Path, year: int) -> Path:
    return root / "transactions" / f"year={year}" / "transactions.parquet"


_LUKA = _entry("2025-02-02", "Received G Max Christie from the Los Angeles Lakers in exchange for G Luka Doncic.")
_EARLIER = _entry("2025-01-05", "Waived G Patty Mills.")


def test_rows_keep_the_sentence_and_name_the_day() -> None:
    rows = parse_transactions([_LUKA, _entry("2025-01-05", "Waived  G A. B.", None)], 2025)
    assert [(r["sequence"], r["transaction_date"], r["team_id"], r["description"]) for r in rows] == [
        (1, "2025-01-05", None, "Waived  G A. B."),
        (2, "2025-02-02", "6", _LUKA["description"]),
    ]


def test_a_seasons_two_calendar_years_are_asked_every_page(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASSOCIATION_TODAY", "2026-09-30")
    client = _Served({2024: [_EARLIER], 2025: [_LUKA, _EARLIER, _entry("2025-01-02", "Waived G A. B.")]}, page_size=2)
    Pipeline(client, tmp_path).fetch_transactions([2025])
    assert client.asked == [(2024, 1), (2025, 1), (2025, 2)]
    con = duckdb.connect()
    assert con.execute("SELECT count(*), max(sequence) FROM read_parquet(?)", [str(_path(tmp_path, 2025))]).fetchone() == (3, 3)


def test_a_year_that_is_over_is_never_asked_again_and_a_growing_one_always(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASSOCIATION_TODAY", "2026-01-20")
    client = _Served({2024: [_EARLIER], 2025: [_EARLIER], 2026: []})
    Pipeline(client, tmp_path).fetch_transactions([2025, 2026])
    # 2025 ended twenty days ago: an entry of December's may still be filed.
    client.asked, client.years[2025] = [], [_LUKA, _EARLIER]
    again = Pipeline(client, tmp_path)
    again.fetch_transactions([2025, 2026])
    assert client.asked == [(2025, 1), (2026, 1)]
    assert again.written == {"transactions"}

    monkeypatch.setenv("ASSOCIATION_TODAY", "2026-02-15")
    client.asked = []
    settled = Pipeline(client, tmp_path)
    settled.fetch_transactions([2025])
    settled.fetch_transactions([2025])
    assert client.asked == [(2025, 1)]
    assert settled.written == set()  # the same rows, so nothing for the warehouse to reload

    client.asked = []
    Pipeline(client, tmp_path, force=True).fetch_transactions([2025])
    assert client.asked == [(2024, 1), (2025, 1)]


def test_years_before_the_record_or_not_begun_are_not_asked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASSOCIATION_TODAY", "2026-10-30")
    client = _Served({2000: [], 2026: []})
    Pipeline(client, tmp_path).fetch_transactions([1999, 2000, 2027])
    assert client.asked == [(2000, 1), (2026, 1)]


@pytest.mark.parametrize("fault", ["short", "none"])
def test_a_short_read_leaves_what_is_on_disk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, fault: str) -> None:
    monkeypatch.setenv("ASSOCIATION_TODAY", "2026-09-30")
    client = _Served({2025: [_LUKA, _EARLIER]})
    Pipeline(client, tmp_path).fetch_transactions([2025])
    before = _path(tmp_path, 2025).read_bytes()
    if fault == "short":
        client.years[2025], client.declared[2025] = [_LUKA], 2
    else:
        del client.years[2025]
    (tmp_path / "_complete" / "transactions" / "year=2025.marker").unlink()
    Pipeline(client, tmp_path).fetch_transactions([2025])
    assert _path(tmp_path, 2025).read_bytes() == before
    assert not storage.is_complete(tmp_path / "_complete" / "transactions" / "year=2025.marker")
    assert "transactions 2025" in caplog.text


def test_a_pull_fetches_them_and_the_warehouse_loads_them(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """``run`` asks for them, and a build with no box scores to settle a name by loads the sentences alone."""
    monkeypatch.setenv("ASSOCIATION_TODAY", "2025-06-30")
    asked: list[list[int]] = []
    pipeline = Pipeline(_Served({2024: [_EARLIER], 2025: [_LUKA]}), tmp_path / "data")
    monkeypatch.setattr(pipeline, "fetch_teams", lambda: None)
    monkeypatch.setattr(pipeline, "team_ids", lambda: ["6"])
    for step in ("fetch_net_points", "fetch_standings", "fetch_team_alignment", "fetch_power_index", "fetch_net_points_fingerprint", "fetch_net_points_daily"):
        monkeypatch.setattr(pipeline, step, lambda *_: None)
    monkeypatch.setattr(pipeline, "_run_season_type", lambda season, *_: asked.append([season]))
    pipeline.run([2025], [2])
    assert asked == [[2025]]
    warehouse.build(tmp_path / "data", tmp_path / "w.duckdb", tables=sorted(pipeline.written & set(warehouse.TABLES)))
    con = duckdb.connect(str(tmp_path / "w.duckdb"), read_only=True)
    assert con.execute("SELECT year, team_id, description FROM transactions ORDER BY year").fetchall() == [(2024, "6", _EARLIER["description"]), (2025, "6", _LUKA["description"])]
    assert "player_transactions" not in {name for (name,) in con.execute("SHOW TABLES").fetchall()}
