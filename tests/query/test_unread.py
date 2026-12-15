"""The words a reading did not read (``Reading.unread``): the
content words of the question no reader rule claimed, counted by the rule
the claims ledger counts by (``lexicon.content_words``), so
``scripts/claims_ledger.py`` - which deletes each word in turn and asks
whether the reading moved - checks the Reading's own list from outside."""

from __future__ import annotations

import duckdb
import pytest

from association.query.entities import names_of
from association.query.lexicon import content_words, read_by_the_model, tokens, unread_words, without_possessive
from association.query.parse import read_route
from association.query.reading import PLAYER_LOG, Reading


@pytest.fixture
def con() -> duckdb.DuckDBPyConnection:
    c = duckdb.connect(":memory:")
    c.execute("CREATE TABLE players (athlete_id VARCHAR, display_name VARCHAR)")
    c.executemany("INSERT INTO players VALUES (?, ?)", [("1", "Joel Embiid"), ("2", "Nikola Jokic"), ("4", "Tyrese Maxey"), ("6", "Stephen Curry")])
    c.execute("CREATE TABLE teams (team_id VARCHAR, display_name VARCHAR, abbreviation VARCHAR)")
    c.executemany("INSERT INTO teams VALUES (?, ?, ?)", [("1", "Boston Celtics", "BOS"), ("2", "Philadelphia 76ers", "PHI")])
    return c


def _read(con: duckdb.DuckDBPyConnection, question: str, names: list[str] | None = None, stat: str = "") -> Reading:
    """The parser's whole path, as the agent takes it."""
    return read_route(names_of(con), question, names, stat)


def test_a_word_is_the_text_between_spaces_lowercased_without_its_edge_punctuation() -> None:
    question = 'How many 30+ points did "Curry\'s" team score, this season?'
    assert [token.word for token in tokens(question)] == ["how", "many", "30+", "points", "did", "curry's", "team", "score", "this", "season"]
    # The positions are the whole word's, punctuation and all: what a claim is held against.
    assert [question[token.start : token.end] for token in tokens(question)][5] == '"Curry\'s"'
    assert without_possessive("curry\u2019s") == "curry" and without_possessive("curry's") == "curry"


def test_a_content_word_is_no_function_word_and_nothing_the_model_read() -> None:
    question = "how many points does embiid's team average this season"
    assert [token.word for token in content_words(tokens(question), [], "")] == ["points", "embiid's", "team", "average", "season"]
    # A word of a name the model copied (possessive or not) and a word of the stat it picked are the model's.
    assert read_by_the_model("embiid's", ["Joel Embiid"], "") and read_by_the_model("points", [], "points") and read_by_the_model("ppg", [], "points")
    assert not read_by_the_model("average", ["Joel Embiid"], "points")
    assert [token.word for token in content_words(tokens(question), ["Joel Embiid"], "points")] == ["team", "average", "season"]


def test_a_question_is_cut_into_words_without_their_punctuation() -> None:
    assert [token.word for token in tokens("How far was Curry's average three-pointer, (2026)?")] == ["how", "far", "was", "curry's", "average", "three-pointer", "2026"]
    assert [token.word for token in tokens("20+ points, 45% from 3")] == ["20+", "points", "45%", "from", "3"]


def test_a_word_the_models_reply_accounts_for_is_not_the_readers_to_read() -> None:
    names, stat = ["steph curry", "the Celtics"], "threePointFieldGoalsMade"
    assert read_by_the_model("curry's", names, stat) and read_by_the_model("curry" + chr(0x2019) + "s", names, stat) and read_by_the_model("celtics", names, stat)
    assert read_by_the_model("threes", names, stat) and read_by_the_model("3s", names, stat)
    assert not read_by_the_model("rebounds", names, stat) and not read_by_the_model("playoffs", names, stat)
    # No stat picked: no stat word is the model's.
    assert not read_by_the_model("points", names, "")


def test_content_words_leave_out_function_words_and_the_models_words() -> None:
    words = [token.word for token in content_words(tokens("How many threes did Steph Curry's team make against the Celtics in the playoffs?"), ["Steph Curry", "Celtics"], "threePointFieldGoalsMade")]
    # "make" is the stat's own word (three-pointers MADE), so the model's.
    assert words == ["team", "against", "playoffs"]


def test_the_unread_words_are_the_content_words_no_claim_touches() -> None:
    question = "how many points does embiid average"
    # A claim touching any character of a word reads it; one beside it does not.
    assert unread_words(tokens(question), [(9, 15)], [], "") == ("embiid", "average")
    assert unread_words(tokens(question), [(9, 15), (21, 27)], [], "") == ("average",)
    assert unread_words(tokens(question), [(9, 15), (21, 27), (27, 28)], [], "") == ("average",)
    assert unread_words(tokens(question), [(9, 15), (25, 30)], [], "") == ()
    # A zero-width claim touches nothing.
    assert unread_words(tokens(question), [(0, 0)], ["Joel Embiid"], "points") == ("average",)


def test_the_reading_states_the_words_nothing_claimed(con: duckdb.DuckDBPyConnection) -> None:
    reading = _read(con, "how many points does embiid average", names=["embiid"], stat="points")
    assert reading.unread == ("average",)
    # Read from the words alone, the subject reading claims the name and the measure tagger the stat.
    assert _read(con, "how many points does embiid average").unread == ("average",)


def test_a_word_the_model_copied_is_read_though_no_claim_holds_it(con: duckdb.DuckDBPyConnection) -> None:
    """The model's names and stat ride into the parser's last step
    (``parse._reading``'s ``model_names`` and ``model_stat``): a word of them is the
    model's reading, as the ledger counts it, whatever a rule claimed."""
    reading = read_route(names_of(con), "how many points does embiid average", ["embiid"], "points")
    assert reading.unread == ("average",)


# ---------------- the claims cut to what each rule read (span.needed, span.read_by) ----------------


def test_a_claim_stops_short_of_a_word_its_rule_did_not_need() -> None:
    """A tagger's claim keeps the words whose deletion changes what the
    tagger read: ten games either way without "games" in "last 10 games";
    "per" reads the rate with "100" or "possessions" gone, so neither is
    claimed, and the claims ledger counts both unread."""
    from association.query.point import window_under
    from association.query.reading import Claim
    from association.query.span import needed
    from association.query.window import WindowContext, read_window

    question = "tatum last 10 games"
    key = PLAYER_LOG
    read = window_under(key, read_window(question, WindowContext()))
    assert [question[c.start : c.end] for c in read.claims] == ["last 10 games"]
    assert [question[c.start : c.end] for c in needed(question, read.claims, lambda q: window_under(key, read_window(q, WindowContext())).window)] == ["last 10"]
    # A word between two kept ones that the rule did not need splits the claim; a function word between them stays.
    assert needed("ab cd ef", [Claim(0, 8, "x")], lambda q: ("ab" in q.split(), "ef" in q.split())) == (Claim(0, 2, "x"), Claim(6, 8, "x"))
    assert needed("ab of ef", [Claim(0, 8, "x")], lambda q: ("ab" in q.split(), "ef" in q.split())) == (Claim(0, 8, "x"),)


def test_a_word_outside_every_claim_the_rule_turns_on_is_claimed_beside_them() -> None:
    """With ``outside``, the rule is asked about every other word too: a
    word it reads without claiming it (here the possessive that makes "last
    game" one game of his) is claimed beside the claim, which keeps only the
    words it needed. The rules that still claim this way are the grammar's,
    the point reader's and the subject reading's (Phase 7, step 2: a
    tagger's claim is what it matched)."""
    from association.query.reading import Claim
    from association.query.span import needed

    def reads(q: str) -> tuple[bool, bool]:
        return ("last" in q.split(), "curry's" in q.split())

    question = "chart of curry's last regular season game"
    start = question.index("last")
    trimmed = needed(question, [Claim(start, len(question), "window")], reads, outside="window")
    assert sorted(question[c.start : c.end] for c in trimmed) == ["curry's", "last"]


def test_a_word_whose_presence_makes_the_rule_read_less_is_not_claimed() -> None:
    """``gives_up``: a word outside every claim whose deletion only ADDS to
    the rule's reading suppressed what it read, and the words it suppressed
    are unread - claiming it would hide them."""
    from association.query.span import needed

    def reads(q: str) -> tuple[str | None, ...]:
        years = [w for w in q.split() if w.isdigit()]
        return (years[0] if len(years) == 1 else None,)

    question = "2024 and 2025 record"
    assert needed(question, (), reads, outside="span") != ()
    assert needed(question, (), reads, outside="span", gives_up=True) == ()


def test_a_grammar_over_the_whole_question_claims_the_words_its_decision_turned_on() -> None:
    """``read_by``: a row written as lookaheads reads the words it wants and
    the words that rule it out anywhere in the question - "compare" keeps a
    pair off the matchup row, and is read."""
    from association.query.parse import parent_asked
    from association.query.reading import PLAYER_COMPARISON
    from association.query.span import read_by

    question = "compare curry and lebron vs the celtics"
    assert parent_asked(question, "pair") == PLAYER_COMPARISON
    assert [question[c.start : c.end] for c in read_by(question, "asked", lambda q: parent_asked(q, "pair"))] == ["compare"]
    question = "show sga fingerprint for this season"
    assert [question[c.start : c.end] for c in read_by(question, "asked", lambda q: parent_asked(q, "player"))] == ["fingerprint"]


def test_the_reading_claims_what_the_grammar_its_rules_and_the_point_read(con: duckdb.DuckDBPyConnection) -> None:
    """The words that name the key the words ask and the point's word tables' words
    are claimed by the rule that reads them, so the Reading lists none of
    them unread: "fingerprint", "record", "log", "most"."""
    assert _read(con, "show me a fingerprint for Maxey for 2026", names=["Maxey"]).unread == ()
    assert _read(con, "luka ft log", names=["luka"], stat="freeThrowsMade").unread == ()
    reading = _read(con, "how many points does embiid average", names=["embiid"], stat="points")
    assert reading.unread == ("average",)


#: A word a rule reads beside what it matched, claimed by that rule where it
#: reads it (Phase 7, step 2: a tagger's claim is what it matched, with no
#: deletion probe to add a word it consulted from outside), each with the
#: family that claims it.
CONTEXT_CLAIMS = [
    ("embiid stats when starting vs coming off the bench", ["embiid"], "", "bench", "split"),
    ("embiid log with at least 50 points", ["embiid"], "points", "least", "line"),
    ("2 threes in games joel embiid played including playoffs", ["joel embiid"], "", "games", "line"),
    ("embiid 1st quarter stats each game vs boston", ["embiid", "boston"], "", "each", "measure"),
    ("embiid first half games this season", ["embiid"], "", "games", "measure"),
    ("embiid 2nd half game log vs boston", ["embiid", "boston"], "", "log", "measure"),
    ("show a shot chart of steph curry's 2025 season for 3 point shots", ["steph curry"], "points", "shots", "measure"),
    ("show embiid's 3pt attempts and 3pts mad for his career", ["embiid"], "threePointFieldGoalsAttempted", "mad", "measure"),
    ("compare maxey and embiid on rebounding", ["maxey", "embiid"], "rebounds", "rebounding", "measure"),
    ("how many points have the celtics scored this season", ["celtics"], "points", "scored", "measure"),
    ("show a shot chart of steph curry's last regular season game", ["steph"], "", "curry's", "window"),
    ("most points in a single game by embiid", ["embiid"], "", "most", "span"),
    ("most points in a single game by embiid", ["embiid"], "", "single", "span"),
    ("how many 3 pointers have the celtics made so far this season", [], "", "season", "season"),
]


@pytest.mark.parametrize(("question", "names", "stat", "word", "family"), CONTEXT_CLAIMS)
def test_a_word_a_rule_reads_beside_its_match_is_claimed_by_that_rule(con: duckdb.DuckDBPyConnection, question: str, names: list[str], stat: str, word: str, family: str) -> None:
    reading = _read(con, question, names, stat)
    at = next(token for token in tokens(question) if token.word == word)
    assert [claim.what for claim in reading.claims if claim.start < at.end and at.start < claim.end] == [family]
    assert word not in reading.unread


def test_a_stat_a_team_metrics_alias_replaced_stays_unread(con: duckdb.DuckDBPyConnection) -> None:
    """The alias is the measure over a stat named before it: the words it
    replaced are not what the measure was read by, so they stay unread for
    the refusal to name ("'ts%' and 'efg%' names ...")."""
    reading = _read(con, "which team had the best record including ts% and efg% and turnover percentage this season")
    assert reading.measure is not None and reading.measure.key == "turnovers"
    assert reading.defaulted is not None and reading.defaulted.kind == "unread_stat"
    assert reading.defaulted.facts["words"] == ("ts%", "efg%")


def test_a_patterns_gap_is_no_word_it_read(con: duckdb.DuckDBPyConnection) -> None:
    """A team's total asked "how many ... scored" claims its own words, never
    a word standing in the gap between them: a name nobody resolved stays
    unread."""
    reading = _read(con, "how many points has zzyzx scored for the celtics this season", ["celtics"], "points")
    assert "zzyzx" in reading.unread


def test_a_taggers_claim_takes_the_punctuation_of_its_last_word(con: duckdb.DuckDBPyConnection) -> None:
    """A pattern matches characters ("in march" of "in march,"); the
    grammar claims the whole token "march,": the tagger's claim is widened
    over the token's punctuation, so the two are one word read twice, folded,
    never two claims joined."""
    question = "in march, how many career games did embiid play"
    reading = _read(con, question, ["embiid"])
    first = reading.claims[0]
    assert (question[first.start : first.end], first.what) == ("in march,", "situation")
    assert not any("+" in claim.what for claim in reading.claims)


def test_a_number_in_the_gap_of_a_single_games_high_stays_unread(con: duckdb.DuckDBPyConnection) -> None:
    """The single game's high implies the career by "most" and "single
    game", never the words between them: the "0" of "most fga with 0 fgm"
    is still a number nothing read, refused by name rather than answered
    past."""
    reading = _read(con, "nba most fga with 0 fgm single game")
    assert reading.span.career
    assert reading.defaulted is not None and reading.defaulted.kind == "unread_number"


def test_a_stat_a_comparison_reads_past_stays_unread(con: duckdb.DuckDBPyConnection) -> None:
    """A comparison reads the whole line, so a stat it names is dropped
    after a rule read it: no measure stands, and the stat stays unread
    rather than claimed by the rule that read it on the way."""
    reading = _read(con, "compare embiid and maxey in netpts", ["embiid", "maxey"], "netpoints")
    assert reading.measure is None
    assert "netpts" in reading.unread
