"""The words a reading did not read (``Reading.unread``): the
content words of the question no reader rule claimed, counted by the rule
the claims ledger counts by (``lexicon.content_words``), so
``scripts/claims_ledger.py`` - which deletes each word in turn and asks
whether the reading moved - checks the Reading's own list from outside."""

from __future__ import annotations

import dataclasses
import json
import re
from pathlib import Path

import duckdb
import pytest

from association.query import lexicon
from association.query.entities import names_of
from association.query.lexicon import content_words, read_by_the_model, tokens, unread_words, without_possessive
from association.query.parse import grammar_text, read_route
from association.query.reading import Reading, SubjectKind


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


# ---------------- each rule claims what it matched ----------------


@pytest.mark.parametrize(
    ("question", "kind", "words"),
    [
        # A row's own words.
        ("show sga fingerprint for this season", "player", ["fingerprint"]),
        # The words that rule an earlier row out: "compare" keeps a pair off the matchup row.
        ("compare curry and lebron vs the celtics", "pair", ["compare"]),
        # A negative lookahead's words: "player" keeps the league's wins off the teams' ranking.
        ("most wins by player nba 1990s", "everyone", ["player"]),
        # No wildcard's words: "plot" and "threes" are read, never what stands between them.
        ("plot every one of curry's threes", "player", ["plot", "threes"]),
        # Each lookahead's words, none crossed by another's wildcard.
        ("most games played for the knicks in the 2010s", "team", ["most", "games played"]),
        # A row ruled in by a word's absence read nothing.
        ("jokic averages this season", "player", []),
    ],
)
def test_the_parent_grammar_claims_what_its_row_read(question: str, kind: str, words: list[str]) -> None:
    """The row that names the parent claims what its patterns read
    (:func:`~association.query.parse.parent_read`), to the character: its
    words and the words that ruled an earlier row out, never a wildcard's
    (Phase 7, step 3)."""
    from association.query.lexicon import claimed_words
    from association.query.parse import parent_read

    text = grammar_text(question)
    assert [question[start:end] for start, end in claimed_words(text, parent_read(text, kind)[1])] == words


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


@pytest.mark.parametrize(
    ("question", "asked", "who", "words"),
    [
        # A rule that acts claims what its pattern matched where it acted.
        ("luka ft log", "player_line", ("player", "luka"), ["log"]),
        ("Diabate career high assists", "player_line", ("player", "Diabate"), ["career high"]),
        ("compare fingerprints for embiid vs jokic", "player_comparison", ("pair", "embiid", "jokic"), ["fingerprints"]),
        ("head coach of the lakers", "team_line", ("team", "lakers"), ["head coach"]),
        # A rule that does not act claims nothing.
        ("luka ft average", "player_line", ("player", "luka"), []),
    ],
)
def test_the_grammars_rules_claim_what_the_rule_that_acted_read(question: str, asked: str, who: tuple[str, ...], words: list[str]) -> None:
    """Each of the grammar's rules claims the words its pattern matched,
    where it acted (``grammar._read``, Phase 7, step 3)."""
    from association.query import reading
    from association.query.grammar import settle as settle_rules
    from association.query.line import lines_named

    key = {"player_line": reading.PLAYER_LINE, "player_comparison": reading.PLAYER_COMPARISON, "team_line": reading.TEAM_LINE}[asked]
    kind, *names = who
    subject = reading.Subject(kind="team", teams=tuple(names)) if kind == "team" else reading.Subject(kind="pair" if kind == "pair" else "player", players=tuple(names))
    settled = settle_rules(lines_named(question).numbered(question), key, subject=subject)
    assert [question[c.start : c.end] for c in settled.claims if c.what == "asked"] == words


@pytest.mark.parametrize(
    ("question", "kind", "parent", "words"),
    [
        # The ask's words, none of what its wildcards crossed ("playoff", "has embiid").
        ("how many playoff games has embiid won", "player", "player_line", ["how many", "games", "won"]),
        ("who had the highest total netpoint game this season?", "everyone", "player_ranking", ["highest", "game"]),
    ],
)
def test_a_child_grammar_claims_what_its_ask_read(question: str, kind: SubjectKind, parent: str, words: list[str]) -> None:
    """The child grammar that names a child claims its ask's words, never a
    wildcard's (:func:`~association.query.subject.child_read`)."""
    from association.query import reading
    from association.query.lexicon import claimed_words
    from association.query.line import lines_named
    from association.query.subject import Subject as Read
    from association.query.subject import child_read

    key = {"player_line": reading.PLAYER_LINE, "player_ranking": reading.PLAYER_RANKING}[parent]
    marked = lines_named(question).marked(question)
    named, spans = child_read(Read(kind), key, marked, original=question)
    assert named is not None
    assert [question[start:end] for start, end in claimed_words(marked, spans)] == words


@pytest.mark.parametrize(
    ("question", "names", "stat", "family", "words"),
    [
        # A ranking word the multi-line games stand aside for, the order a
        # "fewest" sets, a refusal's own words (Phase 7, step 3).
        ("most 30 point triple doubles in the last 3 years", [], "", "point", ["most"]),
        ("fewest points in a game this season", [], "points", "point", ["fewest"]),
        ("embiid defensive rating 2025", ["embiid"], "", "point", ["defensive rating"]),
        ("highest single season true shooting percentage for a guard", [], "", "point", ["single season"]),
        ("show which team won the nba championship for the past 10 years", [], "", "refused", ["championship"]),
        # The refusal names "draft", so it claims it though "overall picks" would match too.
        ("2018 nba overall draft picks", [], "", "refused", ["draft"]),
        ("embiid stats vs phnx", ["embiid"], "", "refused", ["phnx"]),
    ],
)
def test_the_point_reader_and_the_refusals_claim_what_their_rule_read(con: duckdb.DuckDBPyConnection, question: str, names: list[str], stat: str, family: str, words: list[str]) -> None:
    """The point reader's rules and the refusals claim what the pattern
    they acted on matched, where they acted (``lexicon.claim``), with no
    word-deletion probe."""
    reading = _read(con, question, names, stat)
    assert [question[c.start : c.end] for c in reading.claims if c.what == family] == words


@pytest.mark.parametrize(
    ("question", "names", "word"),
    [
        # "stats" and "log" are each a log's word: the guard turns on neither.
        ("Centers stats game log vs kings", ["Centers"], "stats"),
        # "team" and "allowed" each make it the team relation's question.
        ("nba team points allowed per game 2025", [], "team"),
    ],
)
def test_a_rule_two_matches_would_each_satisfy_claims_neither(con: duckdb.DuckDBPyConnection, question: str, names: list[str], word: str) -> None:
    """A rule whose pattern matches again with its match blanked turned on
    no one match, and claims nothing: the word stays unread, as the claims
    ledger, deleting it, finds it."""
    reading = _read(con, question, names)
    assert not [c for c in reading.claims if c.what == "point"]
    assert word in reading.unread


def test_a_refusal_the_teams_own_season_answers_past_claims_nothing(con: duckdb.DuckDBPyConnection) -> None:
    """A refusal the team's own season answers past ("a quarter or half is
    the period relation's question", here "half") claimed words the point
    did not turn on: they stay unread (``point._claim_refusal``)."""
    reading = _read(con, "most 3 pointers made by a team in a half playoffs game")
    assert not [c for c in reading.claims if c.what == "point"]
    assert "half" in reading.unread


def test_a_refusals_words_said_twice_are_claimed_by_neither(con: duckdb.DuckDBPyConnection) -> None:
    """A refusal naming its words claims them whatever else its pattern
    matches - but not where another match spells the same words: the
    refusal says "single season" with either one."""
    reading = _read(con, "highest single season true shooting percentage for a guard single season")
    assert not [c for c in reading.claims if c.what == "point"]


def test_a_companions_phrase_is_claimed_as_read_and_no_word_beside_it(con: duckdb.DuckDBPyConnection) -> None:
    """The companion reading claims each phrase as it read it - the
    keyword, the names, the role's words (a denied start) - and nothing
    outside the phrases: "shoots 4 ft", which no role reads, stays unread
    and its number is refused by name (Phase 7, step 3)."""
    denied = "maxey points when embiid doesnt start"  # codespell:ignore doesnt - as typed
    reading = _read(con, denied, ["maxey", "embiid"], "points")
    assert [denied[c.start : c.end] for c in reading.claims if c.what == "companion"] == ["when embiid doesnt start"]  # codespell:ignore doesnt - as typed
    beside = "sixers record when embiid shoots 4 ft"
    reading = _read(con, beside, ["sixers", "embiid"])
    assert [beside[c.start : c.end] for c in reading.claims if c.what == "companion"] == ["when embiid"]
    assert {"shoots", "ft"} <= set(reading.unread)


def _lexicon_patterns() -> list[re.Pattern[str]]:
    """Every compiled pattern the lexicon holds, by its own constants: a
    pattern, or one inside a tuple, a mapping or a row's fields."""
    found: dict[int, re.Pattern[str]] = {}
    seen: set[int] = set()

    def walk(value: object, depth: int) -> None:
        if id(value) in seen or depth > 6:
            return
        seen.add(id(value))
        if isinstance(value, re.Pattern):
            found[id(value)] = value
        elif isinstance(value, dict):
            for each in [*value.keys(), *value.values()]:
                walk(each, depth + 1)
        elif isinstance(value, (list, tuple, set, frozenset)):
            for each in value:
                walk(each, depth + 1)
        elif dataclasses.is_dataclass(value) and not isinstance(value, type):
            for field in dataclasses.fields(value):
                walk(getattr(value, field.name, None), depth + 1)

    for name, value in vars(lexicon).items():
        if not name.startswith("__"):
            walk(value, 0)
    return list(found.values())


def test_a_pattern_with_its_wildcards_grouped_matches_what_the_pattern_matches() -> None:
    """A claim is read off the pattern rewritten with each wildcard as a
    group (``lexicon._gapped``, a rewrite of the regex's SOURCE): a rewrite
    that moved a match would hand back no claim, or another's, with nothing
    said. Every pattern the rewrite changes finds the same matches over
    every reader case's question as the pattern it was written from."""
    questions = [case["question"] for case in json.loads((Path(__file__).parent / "reader_cases.json").read_text())]
    rewritten = [(pattern, re.compile(lexicon._gapped(pattern.pattern), pattern.flags)) for pattern in _lexicon_patterns() if lexicon._gapped(pattern.pattern) != pattern.pattern]
    assert len(rewritten) > 50, "the walk found the lexicon's gapped patterns"
    matches = 0
    for pattern, gapped in rewritten:
        for question in questions:
            extents = [found.span() for found in pattern.finditer(question)]
            assert [found.span() for found in gapped.finditer(question)] == extents, (pattern.pattern, question)
            matches += len(extents)
    assert matches > 1000, "the questions exercise the rewritten patterns"


def test_a_rewritten_pattern_that_does_not_match_where_its_pattern_did_raises() -> None:
    """``lexicon.matched_spans`` is handed the start of a match of the
    pattern it was rewritten from: no match of the rewrite there is a
    rewrite that moved what the pattern reads, and raises - it once handed
    back no claim with nothing said. A row's negative lookahead that does
    not hold reads nothing, and is never asked (``Words.blocked``)."""
    gapped = re.compile(lexicon._gapped(r"record.*when"), re.IGNORECASE)
    assert lexicon.matched_spans(gapped, "record when he scored 30", 0) == ((0, 6), (7, 11))
    with pytest.raises(ValueError, match="does not match"):
        lexicon.matched_spans(gapped, "stats when he scored 30", 0)
    row = lexicon.Words(re.compile(r"\A(?=.*\bmost\b)(?!.*\bplayers?\b)(?!.*\bcoach\b)", re.IGNORECASE))
    assert row.blocked(lexicon.GrammarText.of("most wins by player")) == ((13, 19),)
