"""The one tokenizer (``lexicon.tokens``): the words of a question, each with
where it stands, its word and its lexical kinds - what the parser reads the
question's words by, once per question."""

from __future__ import annotations

import pytest

from association.query.lexicon import Part, Token, tokens


def _kinds(question: str) -> dict[str, frozenset[str]]:
    return {token.text: token.kinds for token in tokens(question)}


def test_a_token_is_a_run_of_anything_but_white_space_and_indexes_back_into_the_question() -> None:
    question = "  Shai Gilgeous-Alexander's 3pt%\tin 20+ games,\n2023-24 (1/26/20)? "
    found = tokens(question)
    assert [token.text for token in found] == ["Shai", "Gilgeous-Alexander's", "3pt%", "in", "20+", "games,", "2023-24", "(1/26/20)?"]
    assert all(question[token.start : token.end] == token.text for token in found)
    # The same words str.split gives: one answer to "what are the words".
    assert [token.text for token in found] == question.split()


def test_a_tokens_word_is_lowercased_without_its_edge_punctuation() -> None:
    words = [token.word for token in tokens('"Curry\'s" 3PT%, 20+ (2026)? -- q4.')]
    # Never a percent sign, a plus or a straight apostrophe; a run of punctuation alone is no word.
    assert words == ["curry's", "3pt%", "20+", "2026", "", "q4"]


@pytest.mark.parametrize("apostrophe", ["'", "\u2019"])
def test_a_possessive_is_read_with_either_apostrophe(apostrophe: str) -> None:
    kinds = _kinds(f"Curry{apostrophe}s line and the Knicks{apostrophe} record, Jokic{apostrophe}s?")
    assert "possessive" in kinds[f"Curry{apostrophe}s"]
    assert "possessive" in kinds[f"Knicks{apostrophe}"]
    assert "possessive" in kinds[f"Jokic{apostrophe}s?"]
    assert "possessive" not in kinds["line"] and "possessive" not in kinds["record,"]


def test_a_name_with_an_apostrophe_or_a_hyphen_is_one_token() -> None:
    found = tokens("D\u2019Angelo Russell and Gilgeous-Alexander")
    assert [token.text for token in found] == ["D\u2019Angelo", "Russell", "and", "Gilgeous-Alexander"]
    assert found[0].kinds == frozenset({"word"}) and found[3].kinds == frozenset({"word"})


def test_the_lexical_kinds() -> None:
    kinds = _kinds("20+ 45% 7 4th first 2026 2023-24 1/26/20 3.5 76ers q4 2h quarter March jan. mondays points pts vs. against luka")
    assert kinds["20+"] == {"number"} and kinds["45%"] == {"number"} and kinds["7"] == {"number"}
    assert kinds["4th"] == {"ordinal", "word"} and kinds["first"] == {"ordinal", "word"}
    assert kinds["2026"] == {"number", "year"} and kinds["2023-24"] == {"year"}
    assert kinds["1/26/20"] == {"figure"} and kinds["3.5"] == {"figure"}
    # "76ers" is a word with a digit in it, never a number.
    assert kinds["76ers"] == {"word"}
    assert kinds["q4"] == {"period", "word"} and kinds["2h"] == {"period", "word"} and kinds["quarter"] == {"period", "word"}
    assert kinds["March"] == {"month", "word"} and kinds["jan."] == {"month", "word"}
    assert kinds["mondays"] == {"weekday", "word"}
    assert kinds["points"] == {"stat", "word"} and kinds["pts"] == {"stat", "word"}
    assert kinds["vs."] == {"versus", "word"} and kinds["against"] == {"versus", "word"}
    assert kinds["luka"] == {"word"}


def test_a_token_is_a_frozen_value() -> None:
    token = tokens("luka")[0]
    assert token == Token(0, 4, "luka", "luka", frozenset({"word"}), (Part(0, 4, "luka"),))
    with pytest.raises(AttributeError):
        token.start = 1  # type: ignore[misc]


def test_a_token_holds_its_runs_of_word_characters_where_they_stand() -> None:
    question = "Tatum,Brown jokic's gilgeous-alexander"
    parts = [(question[p.start : p.end], p.text) for t in tokens(question) for p in t.parts]
    assert parts == [("Tatum", "Tatum"), ("Brown", "Brown"), ("jokic", "jokic"), ("s", "s"), ("gilgeous", "gilgeous"), ("alexander", "alexander")]


def test_no_question_is_no_tokens() -> None:
    assert tokens("") == () and tokens(" \t\n") == ()
