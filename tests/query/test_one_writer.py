"""The parser is the one writer of who a question is about: no repair
runs on the names after its reading, and the reading itself cuts a
completed surname back, keeps every player the question named and files
each side where the words put it.

Most checks here go through the whole agent on a small warehouse, with the
normalizer's reply stubbed the way the stage snapshots replay recorded
ones, so it is the Reading the answer side is handed that is asserted; the
last reads the parser's output directly.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb
import pytest

from association.query.agent import Agent
from association.query.answer import Answer
from association.query.entities import names_of
from association.query.normalizer import Normalized
from association.query.reading import NETPOINTS_FINGERPRINT, PLAYER_COMPARISON, PLAYER_LINE, PLAYER_LOG, PLAYER_MEETINGS, PointShape, Reading

_PLAYERS = (
    "Joel Embiid",
    "Nikola Jokic",
    "Ben Simmons",
    "Jayson Tatum",
    "Jaylen Brown",
    "Bobby Brown",
    "Kwame Brown",
    "Bam Adebayo",
    "Mo Bamba",
    "Stephen Curry",
    "Seth Curry",
    "DeMar DeRozan",
    "Travis Best",
)


@pytest.fixture
def ask(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    """``ask(question, names)``: the players and the key each reader saw, with
    the normalizer's reply stubbed as ``names``."""
    db_path = tmp_path / "test.duckdb"
    con = duckdb.connect(str(db_path))
    con.execute("CREATE TABLE players (athlete_id VARCHAR, display_name VARCHAR)")
    con.execute("CREATE TABLE teams (team_id VARCHAR, abbreviation VARCHAR, display_name VARCHAR)")
    con.executemany("INSERT INTO players VALUES (?, ?)", [(str(i), name) for i, name in enumerate(_PLAYERS)])
    con.close()
    seen: list[tuple[PointShape | None, str | None, tuple[str, ...]]] = []

    def record(ctx: Any, reading: Reading) -> Answer:
        del ctx
        seen.append((reading.asked, reading.who.player, reading.who.players if len(reading.who.players) > 1 else ()))
        return Answer(data={}, text="answered")

    # Every shape is the compiler's: the Reading reaches compose.answer,
    # through agent._run_compiled.
    monkeypatch.setattr("association.query.compose.answer", lambda ctx, reading, trace=None, declined=None, planned=None, declined_by=None: record(ctx, reading))

    def run(question: str, names: list[str], stat: str = "") -> list[tuple[PointShape | None, str | None, tuple[str, ...]]]:
        monkeypatch.setattr("association.query.normalizer.normalize", lambda model, q: Normalized(names, stat))
        seen.clear()
        Agent(str(db_path), tmp_path / "out", history_dir=tmp_path / ".history").ask(question)
        return list(seen)

    return run


def test_a_surname_the_model_completed_is_asked_about(ask: Any) -> None:
    """ "brown" is three players here, and the model filling in Jaylen is the
    prominence tiebreak this project rejected: the parser cuts the model's
    completion back to the question's own word, and the reader asks."""
    assert ask("how many points does brown average?", ["Jaylen Brown"], "points") == [(PLAYER_LINE, "Brown", ())]
    assert ask("who is better, tatum or brown", ["Jayson Tatum", "Jaylen Brown"]) == [(PLAYER_COMPARISON, None, ("Jayson Tatum", "Brown"))]


def test_a_completion_that_names_nobody_still_reaches_the_player(ask: Any) -> None:
    """ "derozan" completed as "Derozan Valenčić", a surname no player
    has. The part the question holds reaches DeMar DeRozan by itself - the
    parser's cut takes it there, and so does the reading, which replaces a
    name the question never held with the one it does: an outcome check,
    which holds with either step alone."""
    assert ask("derozan career points", ["Derozan Valenčić"], "points") == [(PLAYER_LINE, "DeMar DeRozan", ())]


def test_a_completion_that_changes_no_answer_is_kept(ask: Any) -> None:
    """Completing "embiid" reaches the one player it can be; a nickname the
    question used ("steph curry") is the curated table's reading, not a
    guess."""
    assert ask("how many points does embiid average", ["Joel Embiid"], "points") == [(PLAYER_LINE, "Joel Embiid", ())]
    assert ask("what was steph curry's 3pt percentage", ["Stephen Curry"]) == [(PLAYER_LINE, "Stephen Curry", ())]


def test_a_typod_surname_is_read_not_cut_back(ask: Any) -> None:
    """ "Bam Adeyebu" is the question's own spelling, which the reading reads
    as Bam Adebayo: the parser's cut runs on the model's own spelling, before
    the reading respells it, so the corrected "Adebayo" is never cut back to
    the ambiguous "Bam"."""
    assert ask("Jan 19 Bam Adeyebu", ["Bam Adeyebu"]) == [(PLAYER_LINE, "Bam Adebayo", ())]


def test_a_fingerprint_keeps_every_player_the_question_named(ask: Any) -> None:
    """Two polygons on shared axes IS the comparison: a reply that dropped
    the second name still draws both, because the reading takes the names
    from the question."""
    both = [(NETPOINTS_FINGERPRINT, None, ("Joel Embiid", "Nikola Jokic"))]
    assert ask("compare fingerprints for embiid vs jokic in 2026", ["embiid", "jokic"]) == both
    assert ask("compare fingerprints for embiid vs jokic in 2026", ["embiid"]) == both
    # Said without a comparison word, the second name is still drawn.
    assert ask("plot jokic and embiid fingerprints", ["jokic"]) == [(NETPOINTS_FINGERPRINT, None, ("Nikola Jokic", "Joel Embiid"))]


def test_an_ordinary_word_is_no_second_fingerprint(ask: Any) -> None:
    """ "best" is Travis Best's whole surname and an ordinary word here: the
    fingerprint is Jokic's alone."""
    assert ask("plot jokic's fingerprint from his best season", ["jokic"]) == [(NETPOINTS_FINGERPRINT, "Nikola Jokic", ())]


def test_for_me_is_the_asker_not_the_memphis_grizzlies(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """ "for me" after a player is who is asking, not his own team: "Memphis"
    starts with "me", but "show kat's average points for me" reads no
    tenure, while "for Miami" after a player is his own team."""
    from association.query.entities import teams_of
    from association.query.subject import _team_after_for

    db_path = tmp_path / "test.duckdb"
    con = duckdb.connect(str(db_path))
    con.execute("CREATE TABLE players (athlete_id VARCHAR, display_name VARCHAR)")
    con.execute("CREATE TABLE teams (team_id VARCHAR, abbreviation VARCHAR, display_name VARCHAR)")
    con.execute("INSERT INTO players VALUES ('1', 'Karl-Anthony Towns'), ('2', 'LeBron James')")
    con.execute("INSERT INTO teams VALUES ('29', 'MEM', 'Memphis Grizzlies'), ('14', 'MIA', 'Miami Heat')")
    assert _team_after_for(teams_of(con), "Display kat's average points for me") is None
    miami = _team_after_for(teams_of(con), "lebron stats as a starter for Miami")
    assert miami is not None and miami[0].name == "Miami Heat"
    con.close()
    seen: list[str | None] = []

    def record(ctx: Any, reading: Reading) -> Answer:
        del ctx
        seen.append(reading.cuts.tenure)
        return Answer(data={}, text="answered")

    monkeypatch.setattr("association.query.compose.answer", lambda ctx, reading, trace=None, declined=None, planned=None, declined_by=None: record(ctx, reading))
    monkeypatch.setattr("association.query.normalizer.normalize", lambda model, q: Normalized(["kat"], "points"))
    Agent(str(db_path), tmp_path / "out", history_dir=tmp_path / ".history").ask("Display kat's average points for me")
    assert seen == [None]


@pytest.fixture
def league() -> duckdb.DuckDBPyConnection:
    """Players and teams enough for the team-and-opponent shapes the parser files."""
    con = duckdb.connect(":memory:")
    con.execute("CREATE TABLE players (athlete_id VARCHAR, display_name VARCHAR)")
    con.execute("CREATE TABLE teams (team_id VARCHAR, abbreviation VARCHAR, display_name VARCHAR)")
    players = [
        "Stephen Curry",
        "Seth Curry",
        "Jaylen Brown",
        "Luka Doncic",
        "Steven Adams",
        "Jayson Tatum",
        "Jay Huff",
        "Joel Embiid",
        "De'Aaron Fox",
        "Victor Wembanyama",
        "Magic Johnson",
        "Brandon Boston Jr.",
    ]
    con.executemany("INSERT INTO players VALUES (?, ?)", [(str(i), name) for i, name in enumerate(players)])
    teams = [
        ("2", "BOS", "Boston Celtics"),
        ("19", "ORL", "Orlando Magic"),
        ("17", "BKN", "Brooklyn Nets"),
        ("9", "GS", "Golden State Warriors"),
        ("23", "SAC", "Sacramento Kings"),
        ("13", "LAL", "Los Angeles Lakers"),
        ("8", "DET", "Detroit Pistons"),
    ]
    con.executemany("INSERT INTO teams VALUES (?, ?, ?)", teams)
    return con


def _sides_of(reading: Reading) -> dict[str, Any]:
    """Each side the reading filed, by the typed field that carries it: one
    player as ``player`` and two or more as ``players``, the one team as
    ``team``, the opponent, and the teammates absent as ``without``."""
    sides: dict[str, Any] = {}
    if len(reading.who.players) == 1:
        sides["player"] = reading.who.players[0]
    elif reading.who.players:
        sides["players"] = reading.who.players
    if reading.who.team is not None:
        sides["team"] = reading.who.team
    if reading.cuts.opponent is not None:
        sides["opponent"] = reading.cuts.opponent
    absent = tuple(c.player for c in reading.companions if c.absent)
    if absent:
        sides["without"] = absent
    return sides


@pytest.mark.parametrize(
    ("question", "names", "asked", "sides"),
    [
        # A team the question plays against, never a second player to compare:
        # "boston" alone is Brandon Boston Jr.'s whole surname.
        ("how did curry do against the celtics this year", ["curry", "celtics"], PLAYER_LINE, {"player": "curry", "opponent": "Boston Celtics"}),
        # Nobody named: two teams, and "magic" is the Magic, not Magic Johnson.
        ("magic vs nets last 10", ["magic", "nets"], PLAYER_LOG, {"team": "Orlando Magic", "opponent": "Brooklyn Nets"}),
        # A city written as one word still reaches its team.
        ("jaylen brown last 10 games vs goldenstate", ["jaylen brown", "goldenstate"], PLAYER_LOG, {"player": "Jaylen Brown", "opponent": "Golden State Warriors"}),
        # An accented name reaches the plain-letter spelling the warehouse holds.
        ("luka dončić last 15 games vs. magic", ["luka dončić", "magic"], PLAYER_LOG, {"player": "Luka Doncic", "opponent": "Orlando Magic"}),
        ("steve adam's vs kings last 10 games", ["steve adam's", "kings"], PLAYER_LOG, {"player": "Steven Adams", "opponent": "Sacramento Kings"}),
        ("jaylen brown last 8 games vs pistons", ["jaylen brown", "pistons"], PLAYER_LOG, {"player": "Jaylen Brown", "opponent": "Detroit Pistons"}),
        # A log against a player is his own games with the other on the far side; the bare pair is the matchup.
        ("jay huff game log vs Embiid", ["jay huff", "Embiid"], PLAYER_LOG, {"player": "Jay Huff"}),
        ("jay huff vs Embiid", ["jay huff", "Embiid"], PLAYER_MEETINGS, {"players": ("Jay Huff", "Joel Embiid")}),
        # A teammate named with "without" narrows; the team is the opponent.
        (
            "de'aaron fox vs magic last five games without wembyanama",
            ["de'aaron fox", "magic", "wembyanama"],
            PLAYER_LOG,
            {"player": "De'Aaron Fox", "opponent": "Orlando Magic", "without": ("wembyanama",)},
        ),
    ],
)
def test_the_parser_files_each_side_of_a_team_and_opponent_question(league: duckdb.DuckDBPyConnection, question: str, names: list[str], asked: PointShape, sides: dict[str, Any]) -> None:
    """A team the subject plays against, two teams meeting, a player against
    a team or another player, an absent teammate: the parser files each side
    from its own reading - the subject, the opponent, the companions - with
    no name misread, whatever the model's names held."""
    from association.query.parse import read_route

    reading = read_route(names_of(league), question, names, "")
    got = _sides_of(reading)
    assert (reading.asked, got, list(reading.misread)) == (asked, sides, [])


@pytest.mark.parametrize("question", ["lakers record with the brow", "celtics record without the process"])
def test_a_name_the_question_never_held_is_refused_where_a_word_stands_unread(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, question: str) -> None:
    """An epithet is no key (Jeff, 2026-12-16), so the model's name for it
    ("the brow" is Anthony Davis) is supported by nothing in the question. On
    a team's record that name changes no answer only if it stood nowhere:
    where a word is left unread, the name may have stood for it, and the
    question was answered as the team's whole record with the condition
    dropped. It is refused by name instead."""
    db_path = tmp_path / "test.duckdb"
    con = duckdb.connect(str(db_path))
    con.execute("CREATE TABLE players (athlete_id VARCHAR, display_name VARCHAR)")
    con.execute("CREATE TABLE teams (team_id VARCHAR, abbreviation VARCHAR, display_name VARCHAR)")
    con.execute("INSERT INTO players VALUES ('1', 'Anthony Davis'), ('2', 'Joel Embiid')")
    con.execute("INSERT INTO teams VALUES ('13', 'LAL', 'Los Angeles Lakers'), ('2', 'BOS', 'Boston Celtics')")
    con.close()
    reached: list[Reading] = []

    def record(ctx: Any, reading: Reading) -> Answer:
        del ctx
        reached.append(reading)
        return Answer(data={}, text="answered")

    monkeypatch.setattr("association.query.compose.answer", lambda ctx, reading, trace=None, declined=None, planned=None, declined_by=None: record(ctx, reading))
    monkeypatch.setattr("association.query.normalizer.normalize", lambda model, q: Normalized(["Anthony Davis" if "brow" in q else "Joel Embiid"], ""))
    answer = Agent(str(db_path), tmp_path / "out", history_dir=tmp_path / ".history").ask(question)
    assert reached == [] and "does not mention" in answer.text


def test_a_name_the_model_copied_that_names_nobody_is_kept_as_typed(ask: Any) -> None:
    """An epithet is no key (Jeff, 2026-12-16), and the model copies it
    verbatim: "The Glove" names nobody on record, and dropped it left the
    question with no player - "how many points did The Glove average"
    ranked the league. Kept as typed, the reader refuses it by name. A word
    the question's own words read a player from is not kept ("Bam Adeyebu"
    stays Bam Adebayo's), nor one word alone, a typo as often as not."""
    assert ask("how many points did The Glove average in 1996", ["The Glove"], "points") == [(PLAYER_LINE, "The Glove", ())]
    assert ask("how many points did bam adeyebu average", ["bam adeyebu"], "points") == [(PLAYER_LINE, "Bam Adebayo", ())]


def test_an_epithet_led_by_the_is_no_near_spelling_of_anybody(tmp_path: Path) -> None:
    """ "The Glove" backed off to "glove" and offered Dion Glover for Gary
    Payton's epithet: no name starts with "the", so it suggests nobody and is
    refused by its name alone."""
    from association.query import names
    from association.query.entities import suggest_players

    con = duckdb.connect(str(tmp_path / "test.duckdb"))
    con.execute("CREATE TABLE players (athlete_id VARCHAR, display_name VARCHAR)")
    con.execute("CREATE TABLE teams (team_id VARCHAR, abbreviation VARCHAR, display_name VARCHAR)")
    con.execute("INSERT INTO players VALUES ('1', 'Dion Glover'), ('2', 'Gary Payton')")
    with names.loaded():
        assert suggest_players(names_of(con), "The Glove") == []
        assert [e.name for e in suggest_players(names_of(con), "Dion Glovr")] == ["Dion Glover"]


def test_one_word_the_model_copied_that_names_nobody_and_nothing_reads_is_kept(ask: Any) -> None:
    """One word the model copied as a name, naming nobody on record, was
    dropped like a typo, and the question was answered as though no player
    had been named: "how many points did zzyzx average in 2001" ranked the
    league, "compare zzyzx and joel embiid" gave Embiid alone. Where the
    reading, read with the word dropped, leaves it to no reader, it is kept
    as typed and refused by that name. A word a reader reads is not kept:
    "home" is the venue, read with the word dropped as well."""
    assert ask("how many points did zzyzx average in 2001", ["zzyzx"], "points") == [(PLAYER_LINE, "zzyzx", ())]
    assert ask("compare zzyzx and joel embiid", ["zzyzx", "Joel Embiid"]) == [(PLAYER_COMPARISON, None, ("zzyzx", "Joel Embiid"))]
    assert ask("joel embiid stats at home", ["Joel Embiid", "home"]) == [(PLAYER_LINE, "Joel Embiid", ())]
