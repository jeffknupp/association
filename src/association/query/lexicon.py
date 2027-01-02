"""The reader's vocabulary: every pattern a tagger reads the question's words
by, named, with the reason each is shaped as it is kept beside it - and
nothing that reads the warehouse or the answer side (``ROADMAP.md``,
contract 6: "regexes only in the lexicon"; contract 1: the lowest layer of
the reader, ``say > relations > plan > read > lexicon``).

The words come family by family, each read by its one tagger: the grammar's
text the grammars read (:class:`GrammarText`) and the parent grammar's rows;
the span - the seasons a question names and the season type it reads: a
season written out or relative ("2023-24", "last season"), a career ("all
time", "since he joined the league"), a range ("since 2015", "the 2010s",
"from 2019-20 to 2023-24", "the past two seasons"), the postseason and both
season types ("including the playoffs") - with the two readers of a season
span that every other reader of a year goes through (:func:`season_spans`,
:func:`season_from_text`); the window (a count of games or seasons and the
end they are taken from, which end of a ranking, the measure a ranking of
games is ordered by - :data:`WINDOW_GRAMMAR`, :data:`ORDER_WORDS`,
:data:`SINGLE_GAME`, :data:`RANK_WORDS`, :data:`RANKED_BOOLEAN_GAMES`, and
the family's guards on what the words ask); the games' cuts, the period,
the line, the measure and the companions; the subject's own; the words the
grammar's rules move what the words ask by; the point reader's; and the
parent grammar's.

.. versionadded:: 6.0.0
"""

from __future__ import annotations

import functools
import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from collections.abc import Sequence

from association.nba.season import current_season

WORD_START = "(^|[^A-Za-z])"
"""Where a name's word starts: the start, or after any character that is
not a letter - not a space alone, so the halves of a hyphenated or
apostrophed name each start a word ("Alexander" starts one in Shai
Gilgeous-Alexander and in Nickeil Alexander-Walker, "Neal" in Shaquille
O'Neal). The name index matches a token strongly where it starts one
(``entities._starts_a_word``, DuckDB's reading of this pattern), and a
surname a typo backs off to is kept only where it does (:func:`word_start`).

.. versionadded:: 6.0.0
"""


@functools.lru_cache(maxsize=1024)
def word_start(token: str) -> re.Pattern[str]:
    """``token`` where it starts a word of a name (:data:`WORD_START`),
    ignoring case - what a multi-word name backed off to its surname keeps a
    candidate by (``entities._suggest_players_by_surname``): "Nobody At All"
    backed off to "All" matches Bo Wall inside a word, and is no suggestion.

    .. versionadded:: 6.0.0
    """
    return re.compile(WORD_START + re.escape(token), re.IGNORECASE)


# ---------------------------------------------------------------------------
# The grammar's text: the question as the grammars and the grammar's rules
# read it - its words, and where each tagger typed a value, held apart from
# them. The words carry no value because a value written into them could be
# forged by the question (a question typed with the character a value is
# written as would read a value no tagger read, ISSUES.md #383): every
# character a tagger typed is written as one character,
# :data:`TYPED`, the same for
# every kind, so a pattern over the words sees that something stands there
# (no word, no space) and never what - and what stands there is asked of
# the typed value itself (:attr:`GrammarText.kinds`), by a row's predicate
# (:class:`Stands`, :class:`StandsAfter`, :class:`StandsBefore`) or by an
# ask over the words and the values together (:class:`Ask`).

TYPED = "\ufffc"
"""The character every character a tagger typed is written as in the
grammar's words (:attr:`GrammarText.text`): U+FFFC, OBJECT REPLACEMENT
CHARACTER - "an object stands here". No word, no space and no digit, so a
pattern over the words reads it as it reads punctuation, and no pattern
names it: what stands there is the typed value's.

.. versionadded:: 6.0.0
"""

TypedKind = Literal[
    "line_plus",
    "line_at_least",
    "line_number",
    "line_lead",
    "line_stat",
    "opponent_against",
    "opponent_versus",
    "opponent",
    "companion_with",
    "companion",
    "window",
    "date",
    "line_season",
]
"""What a tagger typed where it stands in the grammar's text: a line's
number by how the words state it (``line_plus`` "20+", "20 or more";
``line_at_least`` "at least 20"; ``line_number`` any other), the words
before a line under a number (``line_lead``: "under", "fewer than") and a
line's stat words (``line_stat``) - the lines tagger's
(``line.LinesNamed``); the team set against the subject with its versus
word, by that word (``opponent_against`` "against", "vs"; ``opponent_versus``
"versus"; ``opponent`` any other) - the subject reading's; a companion's
phrase, by whether it holds a presence word (``companion_with``: "with",
"without", "when", "while"; ``companion`` otherwise) - the subject
reading's; a window of games (``window``) - the window tagger's; a range
opened on a dated day (``date``) - the cuts tagger's; and a line on a
player's season figure, whole (``line_season``: "averaged 30 ppg", ISSUES.md
#390) - the lines tagger's.

.. versionadded:: 6.0.0
"""

LINE_NUMBERS: frozenset[TypedKind] = frozenset({"line_plus", "line_at_least", "line_number"})
"""A line's number, however it is stated.

.. versionadded:: 6.0.0
"""
LINE_KINDS: frozenset[TypedKind] = LINE_NUMBERS | {"line_lead", "line_stat"}
"""Every part of a line the lines tagger typed.

.. versionadded:: 6.0.0
"""
# Typed over word by word, each space of the question left where it stands.
_KEEPS_SPACES: frozenset[TypedKind] = frozenset({"line_lead", "line_stat"})


@dataclass(frozen=True)
class GrammarText:
    """The question as a grammar reads it: :attr:`text`, its words with
    each character a tagger typed written as :data:`TYPED`, every other
    character where it stands (so a claim's offsets are the question's),
    and :attr:`kinds`, what was typed at each character (``None`` for a
    word's). Built from the question (:meth:`of`) and the taggers' typed
    values (:meth:`typed_over`).

    .. versionadded:: 6.0.0
    """

    text: str
    kinds: tuple[TypedKind | None, ...]
    #: The question's own characters, where :attr:`text` writes a typed one
    #: as :data:`TYPED` - what a value is typed over reads (a line's stat
    #: keeps the spaces between its words).
    source: str

    @classmethod
    def of(cls, question: str | GrammarText) -> GrammarText:
        """``question`` with nothing typed, or a grammar text as it is."""
        if isinstance(question, GrammarText):
            return question
        return cls(question, (None,) * len(question), question)

    def typed_over(self, stretches: tuple[tuple[int, int, TypedKind], ...], *, under: frozenset[TypedKind] = frozenset()) -> GrammarText:
        """This text with each ``(start, end, kind)`` typed over, in order,
        a later stretch over an earlier one: a line's stat words and the
        words before a line under a number leave each space of the question
        where it stands (a pattern reads the first word of "three pointers"
        alone), and a character already typed as one of ``under`` keeps what
        it holds (a line inside a companion's phrase stays the line)."""
        text, kinds = list(self.text), list(self.kinds)
        for start, end, kind in stretches:
            for at in range(start, end):
                if kind in _KEEPS_SPACES and self.source[at].isspace():
                    text[at], kinds[at] = self.source[at], None
                elif kinds[at] not in under:
                    text[at], kinds[at] = TYPED, kind
        return GrammarText("".join(text), tuple(kinds), self.source)

    def kind_at(self, at: int) -> TypedKind | None:
        """What was typed at character ``at``, or None (a word's, or past the end)."""
        return self.kinds[at] if 0 <= at < len(self.kinds) else None

    def holds(self, kinds: frozenset[TypedKind]) -> bool:
        """Whether a value of one of ``kinds`` stands anywhere."""
        return any(kind in kinds for kind in self.kinds)

    @functools.cached_property
    def spelled(self) -> str:
        """The text with each typed character spelled by its kind
        (:data:`_SPELLING`) - what an :class:`Ask` is matched against, built
        here from the typed values and nowhere else; a character of that
        alphabet in the question's own words is written as :data:`TYPED`,
        so no question can spell a value by typing it."""
        return "".join(_SPELLING[kind] if kind is not None else _UNSPELLED.get(char, char) for char, kind in zip(self.text, self.kinds, strict=True))


# The alphabet an Ask spells each kind by, inside the match and nowhere else
# (GrammarText.spelled): one private-use character per kind, so a pattern
# reading "a line stated with a plus stands here" is one compiled regex,
# exact in Python's own backtracking. No text the parser holds carries it.
_SPELLING: dict[TypedKind, str] = {
    "line_plus": "\ue100",
    "line_at_least": "\ue101",
    "line_number": "\ue102",
    "line_lead": "\ue103",
    "line_stat": "\ue104",
    "opponent_against": "\ue105",
    "opponent_versus": "\ue106",
    "opponent": "\ue107",
    "companion_with": "\ue108",
    "companion": "\ue109",
    "window": "\ue10a",
    "date": "\ue10b",
    "line_season": "\ue10c",
}
_UNSPELLED: dict[str, str] = dict.fromkeys(_SPELLING.values(), TYPED)
_UNSPELLED_TABLE: dict[int, str] = {ord(char): TYPED for char in _SPELLING.values()}


def typed(*kinds: TypedKind) -> str:
    """The regex fragment an :class:`Ask` reads one character of a value of
    ``kinds`` by, where it stands among the words: ``typed("line_plus")``
    followed by ``+`` is a line stated with a plus, the whole of its number.

    .. versionadded:: 6.0.0
    """
    return "[" + "".join(_SPELLING[kind] for kind in kinds) + "]"


@dataclass(frozen=True)
class Ask:
    """A pattern over the words and the typed values together, where a
    value is read WHERE it stands among the words - "a line's number, then
    its stat, then 'games'" - written with :func:`typed` for each value and
    matched against the text spelled by kind (:attr:`GrammarText.spelled`).
    A plain question (a string) holds no typed value, and an ask over it
    reads its words alone.

    .. versionadded:: 6.0.0
    """

    pattern: re.Pattern[str]

    def search(self, text: str | GrammarText) -> re.Match[str] | None:
        """The first match in ``text``, as :meth:`re.Pattern.search`."""
        return self.pattern.search(_spelled(text))

    def matched(self, found: re.Match[str]) -> Spans:
        """What ``found`` (a match of this ask) read: its characters less
        every wildcard's, each positive lookahead's words with them
        (:func:`matched_spans`)."""
        return matched_spans(_gapped_pattern(self.pattern), found.string, found.start())

    def finditer(self, text: str | GrammarText) -> list[re.Match[str]]:
        """Every match in ``text``, as :meth:`re.Pattern.finditer`."""
        return list(self.pattern.finditer(_spelled(text)))


def ask(source: str, flags: int = 0) -> Ask:
    """An :class:`Ask` of ``source`` - a regex whose typed values are
    :func:`typed` fragments - compiled with ``flags``.

    .. versionadded:: 6.0.0
    """
    return Ask(re.compile(source, flags))


Spans = tuple[tuple[int, int], ...]
"""Stretches of a question's characters, each ``(start, end)``, in order:
what a pattern read (:func:`matched_spans`).

.. versionadded:: 7.0.0
"""


def _gapped(source: str) -> str:
    """``source`` with each wildcard - a ``.``, ``\\w`` or ``\\S`` under a
    quantifier, or a lone ``.`` - wrapped as a group named ``_gapN`` and
    each positive lookahead's content as a group named ``_seenN``: the
    groups :func:`matched_spans` reads what a match READ by. Matches the
    same strings at the same places as ``source``; only its groups are
    added (so a numbered group's number moves, and nothing here reads one)."""
    out: list[str] = []
    lookaheads: list[int | None] = []
    at, count, in_class = 0, 0, False
    while at < len(source):
        char = source[at]
        if in_class:
            step = 2 if char == "\\" else 1
            in_class = char != "]"
            out.append(source[at : at + step])
            at += step
            continue
        if char == "\\":
            escape = source[at : at + 2]
            quantifier = _quantifier(source, at + 2)
            if escape in ("\\w", "\\S") and quantifier:
                out.append(f"(?P<_gap{count}_{_gap_owner(lookaheads)}>{escape}{quantifier})")
                count += 1
                at += 2 + len(quantifier)
                continue
            out.append(escape)
            at += 2
        elif char == "[":
            # A "]" first in the class, after a "^" or not, is the character.
            head = 2 if source.startswith("[^", at) else 1
            head += 1 if source[at + head : at + head + 1] == "]" else 0
            out.append(source[at : at + head])
            at += head
            in_class = True
        elif char == ".":
            quantifier = _quantifier(source, at + 1)
            out.append(f"(?P<_gap{count}_{_gap_owner(lookaheads)}>.{quantifier})")
            count += 1
            at += 1 + len(quantifier)
        elif source.startswith("(?=", at):
            out.append(f"(?=(?P<_seen{count}>")
            lookaheads.append(count)
            count += 1
            at += 3
        elif char == "(":
            out.append(char)
            lookaheads.append(None)
            at += 1
        elif char == ")":
            out.append(")" if lookaheads.pop() is None else "))")
            at += 1
        else:
            out.append(char)
            at += 1
    return "".join(out)


def _lookaheads(source: str) -> tuple[tuple[str, ...], tuple[str, ...]] | None:
    """A row written as lookaheads over the whole question (``\\A(?=...)(?!...)``)
    as the content of its positive lookaheads and of its negative ones, or
    None for any other row."""
    if not source.startswith(r"\A(?"):
        return None
    wanted: list[str] = []
    unwanted: list[str] = []
    at = 2
    while at < len(source):
        if not source.startswith(("(?=", "(?!"), at):
            return None
        end = _group_end(source, at)
        (wanted if source[at + 2] == "=" else unwanted).append(source[at + 3 : end])
        at = end + 1
    return tuple(wanted), tuple(unwanted)


def _group_end(source: str, at: int) -> int:
    """Where the group opened at ``at`` in a pattern's source closes."""
    depth, in_class = 0, False
    while at < len(source):
        char = source[at]
        if char == "\\":
            at += 2
            continue
        if in_class:
            in_class = char != "]"
        elif char == "[":
            in_class = True
            at += 2 if source.startswith(("[]", "[^"), at) else 1
            continue
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return at
        at += 1
    return at


def _gap_owner(lookaheads: list[int | None]) -> str:
    """Which stretch a wildcard is part of: the innermost positive
    lookahead open around it (its number), or the match itself (``m``)."""
    return next((str(each) for each in reversed(lookaheads) if each is not None), "m")


def _quantifier(source: str, at: int) -> str:
    """The quantifier standing at ``at`` in a pattern's source (``*``,
    ``+``, ``?`` or a ``{m,n}``, lazy or possessive), or ""."""
    found = _QUANTIFIER.match(source, at)
    return found.group() if found is not None else ""


_QUANTIFIER = re.compile(r"(?:[*+?]|\{\d*(?:,\d*)?\})[?+]?")


@functools.lru_cache(maxsize=512)
def _gapped_pattern(pattern: re.Pattern[str]) -> re.Pattern[str]:
    """``pattern`` with its wildcards and lookaheads as groups (:func:`_gapped`)."""
    return re.compile(_gapped(pattern.pattern), pattern.flags)


def matched_spans(gapped: re.Pattern[str], string: str, start: int) -> Spans:
    """What the match of ``gapped`` (a pattern built by :func:`_gapped`)
    at ``start`` in ``string`` read: the characters the match spans and the
    ones each positive lookahead in it read, less every wildcard's - "record
    when he scored 30+" reads "record" and "when" and none of the words a
    ``.*`` crossed between them. A wildcard is no word the pattern read; a
    lookahead is (written as one, a row reads its words anywhere). Every
    caller hands the start of a match of the pattern ``gapped`` was built
    from, where the rewrite matches too (it only names groups): no match
    there is a rewrite that changed what the pattern reads, and raises
    rather than claiming nothing.

    .. versionadded:: 7.0.0

    .. versionchanged:: 7.0.0
       Raises :class:`ValueError` where ``gapped`` does not match at
       ``start``; it returned no spans.
    """
    found = gapped.match(string, start)
    if found is None:
        raise ValueError(f"the rewritten pattern {gapped.pattern!r} does not match {string!r} at {start}")
    # Each stretch - the match, each lookahead - less its own wildcards: a
    # lookahead's ".*" crosses words another lookahead read.
    stretches = {"m": set(range(found.start(), found.end()))}
    for name in gapped.groupindex:
        if name.startswith("_seen") and found.start(name) >= 0:
            stretches[name.removeprefix("_seen")] = set(range(found.start(name), found.end(name)))
    for name in gapped.groupindex:
        owner = name.rpartition("_")[2]
        if name.startswith("_gap") and found.start(name) >= 0 and owner in stretches:
            stretches[owner].difference_update(range(found.start(name), found.end(name)))
    return _runs(sorted(set().union(*stretches.values())))


def read_spans(pattern: re.Pattern[str], found: re.Match[str]) -> Spans:
    """What ``found``, a match of ``pattern``, read (:func:`matched_spans`:
    no wildcard's characters, each positive lookahead's words) - what a
    grammar's rule that decided by ``pattern`` claims.

    .. versionadded:: 7.0.0
    """
    return matched_spans(_gapped_pattern(pattern), found.string, found.start())


# What a reading's rules read of the question while one is read
# (:func:`claiming`): a rule that acts on a word claims what its pattern
# matched, where it acts (:func:`claim`), as the grammar's rules do.
_READ: ContextVar[list[tuple[int, int]] | None] = ContextVar("read", default=None)


@contextmanager
def claiming() -> Iterator[list[tuple[int, int]]]:
    """While open, the stretches of the question the rules read (each
    ``(start, end)``: what a rule's pattern matched where the rule acted,
    :func:`claim`) are collected in the list handed back - the point
    reader's and the refusals', read by the parser's last step as their
    claims. Nested, the inner one collects alone.

    .. versionadded:: 7.0.0
    """
    found: list[tuple[int, int]] = []
    token = _READ.set(found)
    try:
        yield found
    finally:
        _READ.reset(token)


def claim(pattern: re.Pattern[str], found: re.Match[str] | None, *, named: bool = False) -> None:
    """Record what ``found`` - the match of ``pattern`` a rule acted on -
    read (:func:`read_spans`), where :func:`claiming` collects it; nothing
    outside one, or for no match. Nothing either where the pattern matches
    again with ``found``'s characters blanked: a rule two matches would
    each satisfy turned on neither ("stats" beside "game log", both a log's
    words), and its words are left to the claims that need them - unless
    what the rule comes to names ``found``'s own words (``named``: a
    refusal's ``words`` fact), which turns on them wherever no other match
    spells them the same ("single season" twice).

    .. versionadded:: 7.0.0
    """
    if found is None:
        return
    text = found.string
    again = pattern.search(text[: found.start()] + " " * (found.end() - found.start()) + text[found.end() :])
    if again is not None and (not named or again.group(0).casefold() == found.group(0).casefold()):
        return
    claim_spans(read_spans(pattern, found))


def claim_spans(spans: Spans) -> None:
    """Record ``spans`` - characters of the question a rule acted on - where
    :func:`claiming` collects them.

    .. versionadded:: 7.0.0
    """
    sink = _READ.get()
    if sink is not None:
        sink.extend(spans)


def _runs(at: list[int]) -> Spans:
    """Each run of consecutive positions in ``at`` (sorted) as one stretch."""
    out: list[tuple[int, int]] = []
    for each in at:
        if out and out[-1][1] == each:
            out[-1] = (out[-1][0], each + 1)
        else:
            out.append((each, each + 1))
    return tuple(out)


def claimed_words(text: str | GrammarText, spans: Spans) -> Spans:
    """What a grammar's row or rule claims by what its patterns read
    (``spans``): those characters less any a tagger typed - the typed
    values are their taggers' to claim - each stretch trimmed of the white
    space at its ends, and none that holds no letter or digit. A claim is
    what was matched, to the character: a tagger's claim around it ("1-3rd
    quarter" around a rule's "3rd quarter") holds it whole.

    .. versionadded:: 7.0.0
    """
    grammar = GrammarText.of(text)
    at = sorted({each for start, end in spans for each in range(start, end) if 0 <= each < len(grammar.text) and grammar.kind_at(each) is None})
    out: list[tuple[int, int]] = []
    for run_start, run_end in _runs(at):
        piece = grammar.text[run_start:run_end]
        start = run_start + len(piece) - len(piece.lstrip())
        end = run_end - (len(piece) - len(piece.rstrip()))
        if any(char.isalnum() for char in grammar.text[start:end]):
            out.append((start, end))
    return tuple(out)


def _spelled(text: str | GrammarText) -> str:
    """``text`` spelled for an :class:`Ask`: a grammar text's own spelling,
    or a plain question's words with no value in them."""
    if isinstance(text, GrammarText):
        return text.spelled
    return text.translate(_UNSPELLED_TABLE)


# The rows of the parent grammar are predicates over the grammar's text
# (parse.PARENT_GRAMMAR): words a row reads anywhere, a value standing
# anywhere, a value standing right after or right before the words that
# lead it - and any, all or none of those.


@dataclass(frozen=True)
class Words:
    """A row's words, read anywhere in the grammar's words.

    .. versionadded:: 6.0.0
    """

    pattern: re.Pattern[str]

    def holds(self, text: GrammarText) -> bool:
        """Whether the words are there."""
        return self.matched(text) is not None

    def matched(self, text: GrammarText) -> Spans | None:
        """What the words read where they are there (:func:`matched_spans`:
        no wildcard's characters), or None."""
        found = self.pattern.search(text.text)
        return None if found is None else matched_spans(_gapped_pattern(self.pattern), text.text, found.start())

    def blocked(self, text: GrammarText) -> Spans | None:
        """Where the words are written as lookaheads over the whole
        question and only a negative one fails them, the words it found -
        "players" keeps "most wins by player" off the teams' ranking - or
        None."""
        split = _lookaheads(self.pattern.pattern)
        if split is None or self.pattern.search(text.text) is not None:
            return None
        wanted, unwanted = split
        if re.compile(r"\A" + "".join(f"(?={part})" for part in wanted), self.pattern.flags).match(text.text) is None:
            return None
        out: list[tuple[int, int]] = []
        for part in unwanted:
            # Each negative lookahead that fails the row, read where it
            # holds: one that does not hold read nothing.
            pattern = re.compile(part, self.pattern.flags)
            if pattern.match(text.text) is not None:
                out.extend(matched_spans(_gapped_pattern(pattern), text.text, 0))
        return tuple(sorted(out)) or None


@dataclass(frozen=True)
class Stands:
    """A value of one of ``kinds`` standing anywhere ("a window of games
    is read here").

    .. versionadded:: 6.0.0
    """

    kinds: frozenset[TypedKind]

    def holds(self, text: GrammarText) -> bool:
        """Whether one stands."""
        return self.matched(text) is not None

    def matched(self, text: GrammarText) -> Spans | None:
        """No words where one stands - the value is its tagger's to claim -
        or None."""
        return () if text.holds(self.kinds) else None

    def blocked(self, text: GrammarText) -> Spans | None:
        """None: where this part does not hold, no word stands in its way."""
        return None


@dataclass(frozen=True)
class StandsAfter:
    """A value of one of ``kinds`` standing right where ``words`` end
    ("games" and then the opponent: "games against boston").

    .. versionadded:: 6.0.0
    """

    words: re.Pattern[str]
    kinds: frozenset[TypedKind]

    def holds(self, text: GrammarText) -> bool:
        """Whether some match of the words ends where such a value starts."""
        return self.matched(text) is not None

    def matched(self, text: GrammarText) -> Spans | None:
        """The words of the first match that ends where such a value
        starts, or None."""
        at = 0
        while (found := self.words.search(text.text, at)) is not None:
            if text.kind_at(found.end()) in self.kinds:
                return matched_spans(_gapped_pattern(self.words), text.text, found.start())
            at = found.start() + 1
        return None

    def blocked(self, text: GrammarText) -> Spans | None:
        """None: where this part does not hold, no word stands in its way."""
        return None


@dataclass(frozen=True)
class StandsBefore:
    """A value of one of ``kinds`` standing right before ``words`` (a
    window of games and then "log": "last game log").

    .. versionadded:: 6.0.0
    """

    kinds: frozenset[TypedKind]
    words: re.Pattern[str]

    def holds(self, text: GrammarText) -> bool:
        """Whether the words follow a character of such a value."""
        return self.matched(text) is not None

    def matched(self, text: GrammarText) -> Spans | None:
        """The words that first follow a character of such a value, or None."""
        for at, kind in enumerate(text.kinds):
            if kind in self.kinds and self.words.match(text.text, at + 1) is not None:
                return matched_spans(_gapped_pattern(self.words), text.text, at + 1)
        return None

    def blocked(self, text: GrammarText) -> Spans | None:
        """None: where this part does not hold, no word stands in its way."""
        return None


@dataclass(frozen=True)
class AnyOf:
    """Any of a row's parts.

    .. versionadded:: 6.0.0
    """

    parts: tuple[GrammarRow, ...]

    def holds(self, text: GrammarText) -> bool:
        """Whether one holds."""
        return self.matched(text) is not None

    def matched(self, text: GrammarText) -> Spans | None:
        """What the first part that holds read, or None: one is enough, so
        a later part's words decide nothing."""
        for part in self.parts:
            found = part.matched(text)
            if found is not None:
                return found
        return None

    def blocked(self, text: GrammarText) -> Spans | None:
        """Where no part holds, the words standing in the way of each part
        that some word blocks (:meth:`AllOf.blocked`), together - or None
        where no part is blocked by a word, or one holds."""
        if self.holds(text):
            return None
        found = [spans for part in self.parts if (spans := part.blocked(text)) is not None]
        return tuple(sorted(span for spans in found for span in spans)) if found else None


@dataclass(frozen=True)
class AllOf:
    """Every one of a row's parts.

    .. versionadded:: 6.0.0
    """

    parts: tuple[GrammarRow, ...]

    def holds(self, text: GrammarText) -> bool:
        """Whether every one holds."""
        return self.matched(text) is not None

    def matched(self, text: GrammarText) -> Spans | None:
        """What every part read, together, or None where one does not hold."""
        out: list[tuple[int, int]] = []
        for part in self.parts:
            found = part.matched(text)
            if found is None:
                return None
            out.extend(found)
        return tuple(sorted(out))

    def blocked(self, text: GrammarText) -> Spans | None:
        """Where every part that does not hold is held off by words that
        stand in its way (a :class:`NoneOf`'s), those words - what kept the
        row from naming its shape ("compare" keeps a pair off the matchup
        row) - or None."""
        if self.holds(text):
            return None
        out: list[tuple[int, int]] = []
        for part in self.parts:
            if part.holds(text):
                continue
            spans = part.blocked(text)
            if spans is None:
                return None
            out.extend(spans)
        return tuple(sorted(out))


@dataclass(frozen=True)
class NoneOf:
    """None of a row's parts - the words or values that rule a row out.

    .. versionadded:: 6.0.0
    """

    parts: tuple[GrammarRow, ...]

    def holds(self, text: GrammarText) -> bool:
        """Whether none holds."""
        return self.matched(text) is not None

    def matched(self, text: GrammarText) -> Spans | None:
        """Nothing where none holds - a row ruled in by a word's absence
        read no word - or None."""
        return None if any(part.holds(text) for part in self.parts) else ()

    def blocked(self, text: GrammarText) -> Spans | None:
        """What the parts that hold read, where one does: the words that
        rule the row out - or None where none holds."""
        found = [spans for part in self.parts if (spans := part.matched(text)) is not None]
        return tuple(sorted(span for spans in found for span in spans)) if found else None


GrammarRow = Words | Stands | StandsAfter | StandsBefore | AnyOf | AllOf | NoneOf
"""A parent grammar row's predicate over the grammar's text.

.. versionadded:: 6.0.0
"""


def opponent_kind(words: str) -> TypedKind:
    """What the subject reading typed where it read the opponent from
    ``words`` (the versus word and the team): led by "against" or "vs",
    by "versus", or by neither ("v warriors", a team named bare).

    .. versionadded:: 6.0.0
    """
    led = words.casefold()
    return "opponent_against" if led.startswith(("against", "vs")) else "opponent_versus" if led.startswith("versus") else "opponent"


def companion_kind(words: str) -> TypedKind:
    """What the subject reading typed where it read a companion's phrase
    ``words``: one that holds a presence word (:data:`PRESENCE_WORDS`:
    "with", "without", "when", "while"), which the with/without split's rows
    read, or any other ("in games X missed", the words after a versus word).

    .. versionadded:: 6.0.0
    """
    return "companion_with" if PRESENCE_WORDS.search(words) else "companion"


def stands(*kinds: TypedKind) -> Stands:
    """A value of one of ``kinds`` standing anywhere (:class:`Stands`).

    .. versionadded:: 6.0.0
    """
    return Stands(frozenset(kinds))


def row(source: str) -> Words:
    """A row's words compiled as a parent row reads them - ignoring case,
    ``.`` across lines, and anchored at the start where the row is written
    as lookaheads over the whole question (searched from every position,
    "(?!.*evaluate)" would simply skip past the word it excludes).

    .. versionadded:: 6.0.0
    """
    return Words(re.compile((r"\A" if source.startswith("(?") else "") + source, re.IGNORECASE | re.DOTALL))


MIN_SEASON = 1947
"""The earliest year read as a season: the league's first (1946-47).

Deliberately not a data floor. Those live in :mod:`association.nba.coverage`,
where a season below a table's first one is refused, with the reason. At 1990
this dropped every earlier year before the coverage check could see it, and
"who led the league in scoring in 1980" was answered with the current
season's leaders.

.. versionchanged:: 2.1.0
   Lowered from 1990, and shared with the router rather than copied.

.. versionchanged:: 6.0.0
   In the lexicon (``season_text.MIN_SEASON`` until Phase 3, step 2).
"""

# "2023-24", "2023-2024" and "2023/24" all mean the season ENDING in 2024 -
# ESPN's convention, and the form a hyphen-blind year regex gets exactly one
# year wrong. Matched before the plain-year pass so the span wins.
#
# Two digits a side ("23-24", "23/24") is the same season written short, and
# "points per game leaders for the 23-24 nba season" was answered for the
# current season while it went unread (#168). Short numbers joined by a
# hyphen can as well be a record or a score ("10-12"), so the short form is a
# season only where the second year follows the first (`season_spans`).
# Measured over the 3,083 distinct questions of the research corpora (both
# StatMuse samples and the recorded yardstick corpus): 29 short pairs have
# the second year follow the first, and every one names a season; none of the
# other 5 names one ("kobe bryant 00-02" is a range, "Lebron 21-13" a line).
# The boundaries keep out a date's pieces ("11/29/24" holds "29/24"), a clock
# ("1:23-24"), a decimal and a percentage.
# "2015 16", "2024 25": a year and the next year's last two digits with only
# a space between them are the season they span too, and only where the
# second follows the first - the feed writes it so three times ("lebron james
# stats in 2015 16", "victor wembanyama 2024 25 stats", "... 2025 26 stats"),
# every one a season, and each answered the first year's season (2015, 2024,
# 2025) with the second number unread (ISSUES.md #382, the feed's unread
# numbers). A number a line or a count reads ("2025 26 points", "2024 25+")
# is not a season's.
SEASON_SPAN = re.compile(
    r"\b(?P<start>(?:19|20)\d{2})\s*[-/]\s*(?P<end>(?:19|20)?\d{2})\b"
    r"|(?<![\d/.:-])\b(?P<short_start>\d{2})(?P<separator>[-/])(?P<short_end>\d{2})\b(?![-/:%]|\.\d)"
    r"|\b(?P<spaced_start>(?:19|20)\d{2})[ \t]+(?P<spaced_end>(?:(?:19|20)(?=\d{2}\b))?\d{2})\b"
    r"(?![-/:%+]|\.\d|\s*(?:\+|or\b|pts?\b|points?\b|games?\b|rebounds?\b|rebs?\b|assists?\b|asts?\b|threes?\b|3s\b|steals?\b|blocks?\b|minutes?\b|mins?\b|wins?\b|fga\b|fgm\b))",
    re.IGNORECASE,
)
"""A season written as the two calendar years it spans, or a range of
seasons written as its first and last (:func:`season_spans`).

.. versionadded:: 6.0.0
"""
YEAR = re.compile(r"\b((?:19|20)\d{2})(?:\b|(?=(?:playoffs?|postseason|season)\b))", re.IGNORECASE)
"""A calendar-shaped year, read as the season ending in it (:func:`season_from_text`) -
glued to a season-type word too ("2024playoff", ISSUES.md #393).

.. versionadded:: 6.0.0
"""
SHORT_YEAR_TYPED = re.compile(
    r"(?<![\w/'-])(?<!last )(?<!past )(?<!next )(?<!first )(?<!previous )(?<!recent )'?(\d\d)\s+(?:playoffs?|postseason|post[- ]season|season)\b(?![-/]\d)(?!\s+games?\b)",
    re.IGNORECASE,
)
"""A season written as two digits beside a season-type word: "Gilbert arenas
06 playoffs numbers", "the '06 season" (ISSUES.md #393) - never a count
("last 10 seasons", "last 15 regular season games"): the season ending in
that year, 69-99 the 1900s as a date's two digits are.

.. versionadded:: 6.0.0
"""
LATE_MONTH_YEAR = re.compile(r"\b(?:october|november|december|oct|nov|dec)\.?,?\s+((?:19|20)\d{2})\b")
"""A year written right after October, November or December: the season
that starts in that year, not the one ending in it ("November 2023" is
2023-24, the season 2024; ISSUES.md #267). The year's characters are the
span's; the month's are the situation's (:data:`SITUATION`).

.. versionadded:: 6.0.0
"""
PREVIOUS_SEASON = re.compile(r"\b(?:last|previous|prior)\s+(?:season|year)\b|\ba year ago\b")
"""The season before the current one, named relatively.

.. versionadded:: 6.0.0
"""
CURRENT_SEASON = re.compile(r"\b(?:this|current)\s+(?:season|year)\b|\bso far\b|\bright now\b|\bto date\b")
"""The current season, named relatively.

.. versionadded:: 6.0.0
"""

# "this postseason" names the current season as surely as "this season" does:
# without it, "maxey's stats for game 4 against the knicks this postseason"
# read as a career question and asked which Maxey. Read as a guard - a season
# word that stops a career being implied - rather than as the season itself,
# which `season_from_text` reads; "next season" and "this postseason" name
# no season the warehouse holds a year for.
SEASON_WORDS = re.compile(r"\b(?:this|last|next)\s+(?:season|year|postseason|playoffs)\b", re.IGNORECASE)
"""A season named relatively, in any of its words - the guard that keeps a
count, a pair's record or a single game from being read over a career.

.. versionadded:: 6.0.0
"""

# The postseason, named in the question. The model sets season_type="playoffs"
# on questions that never mention them - measured at temperature 0, "Sga record
# 36 plus points" and "lebron vs kawhi 2015" both came back as playoff questions,
# and "tatum stats in the 2024 finals" came back as a regular-season one. Read
# from the text for the same reason the year is: the question is the source,
# and the model is wrong in both directions. "Title" and "championship" are left
# out on purpose - "title odds" is a regular-season projection.
PLAYOFF_WORDS = re.compile(r"\b(?:playoffs?|post-?season|finals|nba\s+final|[ew]cs?f|elimination|game\s+(?:7|seven))\b", re.IGNORECASE)
"""The postseason, named outright.

.. versionadded:: 6.0.0
"""

# The regular season, named outright - the one further word a "last N games"
# question needs beside PLAYOFF_WORDS: one that says "regular season" has
# stated its type as plainly as one that says "playoffs", and must keep
# meaning only that.
REGULAR_SEASON_WORDS = re.compile(r"\bregular[- ]season\b", re.IGNORECASE)
"""The regular season, named outright.

.. versionadded:: 6.0.0
"""
# The regular season as a range of calendar days asks about it: written out
# or short ("in the reg season"). A range of days naming no season type is
# every game played between them, both types (ISSUES.md #345: "from april
# 16th 2022 to may 22nd 2022" is the 2022 playoffs, and the regular season
# alone held none of it).
RANGE_REGULAR_SEASON = re.compile(r"\breg(?:ular)?\.?[- ]season\b", re.IGNORECASE)
"""The regular season named beside a range of calendar days, short or in full.

.. versionadded:: 6.0.0
"""

# Both season types at once, named outright: "including the playoffs",
# "including postseason", "regular season and playoffs", "playoffs included".
# Read APART from PLAYOFF_WORDS, never as it: "including playoffs" contains
# the word "playoffs", so PLAYOFF_WORDS alone reads the postseason alone,
# silently dropping the regular season the question asks to KEEP -
# "warriors all-time record including playoff record at away" would answer
# only the playoff road record, and "Payton Prichard stats vs 76ers at home
# including playoffs game log" 7 playoff meetings with a false "Only 7 games
# ... in his box scores" about the 9 regular-season meetings never read.
BOTH_SEASON_TYPES_WORDS = re.compile(
    r"\bincluding\s+(?:the\s+)?(?:playoffs?|post-?season)\b"
    r"|\b(?:playoffs?|post-?season)\s+included\b"
    r"|\bregular\s+season\s+and\s+(?:the\s+)?(?:playoffs?|post-?season)\b"
    r"|\b(?:playoffs?|post-?season)\s+and\s+regular\s+season\b",
    re.IGNORECASE,
)
"""Both season types, asked for together.

.. versionadded:: 6.0.0
"""

# A whole career rather than one season. Measured before this existed: "career
# points leaders" and "Jokic career averages" were both answered with one
# season, fluently. "Career high" is the exception: with a season named
# ("career high this season") it means that season's best, a single game's
# high - CAREER_HIGH is blanked out before these are read where a season is
# named beside it.
CAREER_WORDS = re.compile(
    r"\b(?:career|all[- ]?time|ever|(?:in|of)\s+(?:the\s+)?(?:[\w.'-]+\s+){0,2}history|(?:nba|league)\s+history|of\s+all\s+time|franchise\s+(?:history|records?|leaders?|best|high))\b",
    re.IGNORECASE,
)
"""Every season on record, named: "career", "all-time", "in NBA history"
("most points nba history" too, with no "in", which read the current
season) - and a franchise's ("in cavs history", "in knicks franchise history",
"franchise leader", ISSUES.md #167).

.. versionadded:: 6.0.0
"""
CAREER_EVERY_SEASON = re.compile(r"\b(?:every|each)\s+(?:(?:of\s+)?(?:his|her|their|the)\s+)?(?:season|year)s?\b|\ball\s+(?:(?:of\s+)?(?:his|her|their|the)\s+)?(?:seasons|years)\b", re.IGNORECASE)
"""Every season on record asked one by one: "every season", "each year",
"all his seasons" - a career, where a history's default window of four
seasons answered "lebron stats every season" with 2023-2026 (ISSUES.md
#387). "all season" (singular) is this season's, and is no such phrase.

.. versionadded:: 6.0.0
"""
CAREER_HIGH = re.compile(r"\bcareer[- ]highs?\b", re.IGNORECASE)
"""A career high - the one "career" that names a single game's best, not a span.

.. versionadded:: 6.0.0
"""
# "since he/she joined the league", "since entering the league": the same
# "every season" reading CAREER_WORDS' own "career" gets, in words that do
# not contain it - without it "Show me luka's avg assists since he joined
# the league" (yardstick-v2 F031) answers one season, the default, where the
# question asks for his whole career. Anchored on "the league" so it cannot fire on "since he joined the
# team" (#147's own team question) or "since he joined the Mavericks".
CAREER_JOINED_LEAGUE_WORDS = re.compile(r"\bsince\s+(?:he|she|they)\s+(?:joined|entered)\s+the\s+league\b|\bsince\s+(?:joining|entering)\s+the\s+league\b", re.IGNORECASE)
"""A career, named as the time since the player joined the league.

.. versionadded:: 6.0.0
"""
# "all playoff games" / "every playoff game" / "all his playoff games" (#141):
# none of CAREER_WORDS' words appear in them, so "show a shot chart for steph
# curry in all playoff games" carried no span at all and the season defaulted
# to the latest with data - one postseason drawn and presented as all of them,
# with nothing in the answer saying so. Anchored on a season-TYPE word
# ("playoff", "postseason", "preseason", "regular season") immediately after
# "all"/"every" (and an optional possessive) so it cannot fire on "all star" -
# "star" is not one of them - or on an unrelated "all ... games" ("all the
# games Curry played in March").
CAREER_ALL_GAMES_WORDS = re.compile(r"\b(?:all|every)\b(?:\s+(?:his|her|their))?\s+(?:playoff|post-?season|pre-?season|regular[- ]season)\s+games?\b", re.IGNORECASE)
"""A career, named as every game of one season type.

.. versionadded:: 6.0.0
"""

# A range of seasons rather than one. "since 2020" is every season from the one
# ending in 2020; a decade ("the 2010s") is the seasons ending in it. Stated this
# way, not guessed at, so a reader that honors it can print the exact range.
SINCE_YEAR = re.compile(r"\bsince\s+(?:the\s+)?((?:19|20)\d\d)\b", re.IGNORECASE)
"""An open range from a bare year: "since 2020".

.. versionadded:: 6.0.0
"""
# "since 2000-01" / "since 2000-2001" / "since 00-01": a season written as a
# span after "since", which is the season ENDING in the second year
# (nba/season.py) - SINCE_YEAR alone read its leading "2000" and started a
# season early (#207). What a span is, is `season_spans`' to say - the one
# definition, so "00-01" reads here as it does alone - and the span must be
# one season's two years: a range ("since 2019-2024", "since 2000-05") is
# read before this, as the range it writes.
SINCE_SPAN = re.compile(r"\bsince\s+(?:the\s+)?\Z", re.IGNORECASE)
"""The "since" before a season written as a span (matched up to the span's start).

.. versionadded:: 6.0.0
"""
DECADE = re.compile(r"\b(?:the\s+)?((?:19|20)\d)0'?s\b", re.IGNORECASE)
"""A decade: the ten seasons ending in it.

.. versionadded:: 6.0.0
"""
# A decade written short after "the": "most pts in the 80s", "the '90s"
# (ISSUES.md #393) - the 1950s to the 1990s, the ones a two-digit decade
# names - and never a percentage or a number of points ("shooting in the 90s
# from the line", "scored in the 40s"): no shooting or scoring word stands
# before it and no "from", "%" or stat word after it.
SHORT_DECADE = re.compile(
    r"(?<!shooting in )(?<!shoots in )(?<!shot in )(?<!scored in )(?<!scoring in )(?<!scores in )(?<!temperature in )"
    r"\bthe\s+'?([5-9])0'?s\b(?!\s*(?:%|percent|from|on|at|ft|fg|3pt|points?|pts|range|degrees))",
    re.IGNORECASE,
)
"""A decade written short: the ten seasons from 19x0.

.. versionadded:: 6.0.0
"""

# A CLOSED range - both ends named - rather than the open "since 2020" above.
# A range read by one end only answers a different question (AGENTS.md's
# failure shape: "best 3 point shooters of the 2010s" read as 2010 through
# now), so every form here fills BOTH ends.
#
# "2019-20 to 2023-24" / "from 2010-11 to 2018-19" / "02-03 to 06-07": a
# season written as a span on each side of "to"/"through" - the words this
# matches BETWEEN two spans `season_spans` found, so the short form ("kobe
# bryant playoff stats from 02-03 to 06-07") is a range here exactly where
# it is a season alone, and not the first season of the two.
RANGE_TO_WORDS = re.compile(r"\s+(?:to|through)\s+", re.IGNORECASE)
"""The joining words of a range written as two season spans.

.. versionadded:: 6.0.0
"""
# "between 2020 and 2024": bare calendar-shaped years, read as season NUMBERS
# (the same reading SINCE_YEAR's own bare year gets), not calendar years.
RANGE_BETWEEN = re.compile(r"\bbetween\s+((?:19|20)\d\d)\s+and\s+((?:19|20)\d\d)\b", re.IGNORECASE)
"""A closed range between two bare years.

.. versionadded:: 6.0.0
"""
# Two two-digit years opened by "between" or "from": "between 03 to 25"
# (ISSUES.md #393) - never a line ("between 20 and 30 points", "from 10 to 15
# feet"), so nothing a number counts may follow.
RANGE_SHORT_YEARS = re.compile(
    r"\b(?:between|from)\s+'?(\d\d)\s+(?:to|and|through|thru|-)\s+'?(\d\d)\b(?![-/.]\d)"
    r"(?!\s*(?:\+|%|percent|points?|pts|rebounds?|rebs?|assists?|asts?|minutes|mins?|ppg|rpg|apg|threes|3s|feet|ft|games?|shots?|years?|seconds|wins?|losses|fg|steals?|blocks?))",
    re.IGNORECASE,
)
"""A closed range between two seasons written as two digits each.

.. versionadded:: 6.0.0
"""
# "2020-2024", "2015-18", "00-02": one span whose years do not follow each
# other is a range of seasons, both ends season numbers - read by
# `season_spans` (`SeasonSpan.is_range`), the one definition of a span.
# CONSECUTIVE years are not a range at all: "the 2023-2024 season" is how
# people write ONE season (2024) with both digits spelled out, exactly as
# "2023-24" means, and a second regex here re-matching that text as
# since=2023/until=2024 would overwrite a right answer with a wrong one.
# "2024-2026" is Jeff's own yardstick wording ("how many 20+ point games did
# SGA have 2024-2026?"); "2015-18" and "00-02" are ranges too (#261).
# Two bare, ADJACENT years with nothing joining them ("nba most steals player
# 2023 2024", "knicks record by month 2024 2025") are ONE season, the one
# ending in the second year, as "2023-2024" is (Jeff, 2026-12-19, ISSUES.md
# #507: a default, the asker's intent unknowable; the heading says the
# season) - read by ``SEASON_SPAN``'s spaced form. Joined ("2023 and 2024",
# "2023 to 2024") they are the range, as before (#289).
# "from 2002 to 2004", "2009 through 2023": two bare years joined by "to" or
# "through" are the closed range between them, both ends season numbers - the
# reading "between 2013 and 2018" and "2013-2018" already get. Without it
# the subject reading takes two years as no season named, the span reads no
# range, and "most three pointers from 2002 to 2004" answers this season's
# leaders (ISSUES.md #345) - while deleting either year leaves the other read
# as the season, so the claims ledger counts both as read. A second year that opens a season span
# ("tmac 2001 to 2001-02") is that span's, not a bare year.
RANGE_YEARS_TO = re.compile(r"\b(?:from\s+)?((?:19|20)\d\d)\s+(?:to|through|thru)\s+((?:19|20)\d\d)\b(?![-/]\d)", re.IGNORECASE)
"""A closed range written as two bare years joined by "to" or "through".

.. versionadded:: 6.0.0
"""
# "2024 and 2025 Knicks record by month" (ISSUES.md #289): two ADJACENT bare
# years joined by "and" are both seasons - the range of the two, as "2024
# 2025" is - while "2020 and 2024" names two seasons that are no range, and
# stays unread rather than read as the three between them.
RANGE_YEARS_AND = re.compile(r"\b((?:19|20)\d\d)\s+and\s+((?:19|20)\d\d)\b", re.IGNORECASE)
"""Two bare years joined by "and" (a range only where they are adjacent).

.. versionadded:: 6.0.0
"""

# "past two seasons", "last 3 years": a relative window counted back from NOW,
# not a games count and not a season named outright. Read as a range's first
# season alone (never a last) because "past N seasons" already ends at the
# current one - the relation's `since` reaches every season from there
# through whatever the table holds, which is exactly "now" since nothing is
# played later. #140: "show tyrese maxey's games against boston in the past
# two seasons" put the "two" in `limit` instead and answered his last 2 games
# of his CAREER, not his last two SEASONS - 7 games measured on
# player_game_log (3 in 2025, 4 in 2026).
PAST_N_SEASONS_COUNT_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
}  # fmt: skip
"""The count words a relative span of seasons is written with.

.. versionadded:: 6.0.0
"""
_SEASON_COUNT = r"\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten"
N_SEASONS = rf"(?:{_SEASON_COUNT})\s+(?:seasons?|years?)"
"""The fragment "N seasons"/"N years", shared by :data:`PAST_N_SEASONS` and
the subject grammar's history row ("over the past 4 seasons").

.. versionadded:: 6.0.0
"""
PAST_N_SEASONS = re.compile(rf"\b(?:past|last)\s+({_SEASON_COUNT})\s+(?:seasons?|years?)\b", re.IGNORECASE)
"""A relative span of seasons counted back from the current one.

.. versionadded:: 6.0.0
"""

# ---------------------------------------------------------------------------
# The window family: which rows a read keeps
# and from which end - "last 10 games", "his first game", "top 5", a count
# of seasons for a history, which end of a team ranking, and the measure a
# ranking of games is ordered by. Read by one tagger, ``query/window.py``.
# ---------------------------------------------------------------------------

# A count of games written in words. Read in code rather than with a package:
# word2number is unmaintained, and text2num's rewrite of the whole question
# would move every other reading. One reader of a number in words, so
# "last twelve games" reads the log as "last 12 games" does.
_ONES = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
_TEENS = ("ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen")
_TENS = ("twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
COUNT_NUMBERS: dict[str, int] = {
    **{word: n for n, word in enumerate(_ONES, 1)},
    **{word: n for n, word in enumerate(_TEENS, 10)},
    **{word: n * 10 for n, word in enumerate(_TENS, 2)},
    **{f"{ten} {one}": t * 10 + o for t, ten in enumerate(_TENS, 2) for o, one in enumerate(_ONES, 1)},
    "hundred": 100,
    "a hundred": 100,
}
"""A count of games written in words, one through a hundred.

.. versionadded:: 6.0.0
"""
COUNT = r"(\d{1,3}|" + "|".join(re.escape(w).replace(r"\ ", r"[\s-]+") for w in sorted(COUNT_NUMBERS, key=len, reverse=True)) + ")"
"""The fragment a count of games is written as: up to three digits, or a
number word (``COUNT_NUMBERS``), the longest first. Shared by the window
grammar and the subject grammar's log row ("last N games").

.. versionadded:: 6.0.0
"""

COUNT_WORD = re.compile(COUNT, re.IGNORECASE)
"""One count, whole (:data:`COUNT` as a pattern of its own).

.. versionadded:: 6.0.0
"""


def count_of(word: str) -> int:
    """The number ``word`` writes - digits, or one of :data:`COUNT_NUMBERS`
    with any spacing or hyphen between its parts ("twenty-five").

    .. versionadded:: 6.0.0
    """
    return int(word) if word.isdigit() else COUNT_NUMBERS[" ".join(word.lower().replace("-", " ").split())]


def _games_one_edit(word: str) -> list[str]:
    """Every spelling one edit from ``word`` - a letter dropped, doubled in,
    swapped with the next or written as another - as regex alternatives,
    the edit budget the entity index reads a name's typo by (rapidfuzz's
    Damerau-Levenshtein, :mod:`association.query.names`)."""
    edits = {word}
    for i in range(len(word) + 1):
        edits.add(word[:i] + "[a-z]" + word[i:])
        if i < len(word):
            edits.add(word[:i] + word[i + 1 :])
            edits.add(word[:i] + "[a-z]" + word[i + 1 :])
        if i < len(word) - 1:
            edits.add(word[:i] + word[i + 1] + word[i] + word[i + 2 :])
    return sorted(edits, key=len, reverse=True)


# A window's "games" as a question types it (ISSUES.md #369): "games" or
# "game", or one edit from either - "gMes", "gamew", "gane", "gamess",
# "gamea", "hames" - and "match(es)" or "match ups" beside them, a synonym.
# Without it a misspelling after "last 5" stops the window grammar, the
# parent grammar's log row and the span's both-types rule alike, where a
# bare "last 5" reads the window: "Lamelo ball stats last 5 gMes" would
# answer his season average, "Draymond green vs mavs last 6 gamew" his
# games this season. The words one edit away that are words of their own
# ("james", "names", "same", "gate") are not games: "last 10 james harden
# games" holds a name there. Measured over the 2,999 distinct questions of
# the recorded corpora and the StatMuse feed: every word after "last N"
# that is one edit from "games" is a misspelling of it (gmes, gamew, gane,
# gamess, gamea, hames), and "match", "match ups" and the feed's plural of
# "match" missing its "e" name games.
_NOT_GAMES = (
    "james",
    "names",
    "gates",
    "gamer",
    "gamers",
    "gamed",
    "gamey",
    "came",
    "dame",
    "fame",
    "gale",
    "gape",
    "gate",
    "gave",
    "gaze",
    "lame",
    "name",
    "same",
    "tame",
    "gamy",
    "gams",
    "ages",
    "gems",
)
WINDOW_GAMES = r"(?:(?!(?:" + "|".join(_NOT_GAMES) + r")\b)(?:" + "|".join(dict.fromkeys(_games_one_edit("games") + _games_one_edit("game"))) + r")|match(?:e?s)?|match[\s-]?ups?|meetings?)"
"""The fragment a window's "games" is written as: "game(s)", one edit
from it, or "match(es)"/"match ups" - never a word of its own one edit
away. Shared by the window grammar's rows and :data:`ORDER_WORDS`, so the
grammar, the window and the span read a misspelling alike.

.. versionadded:: 6.0.0
"""


# The window grammar: the count and the end of the rows a question asks for,
# read from its own words ("last 10 games", "top 5", "his last game"), never
# from the model. Rows are tried in order and the
# first match wins; a row's limit of 0 means "the number in the words".
# Deliberately no "who led the league in ..." -> 1: a ranking with no limit
# already leads with the one asked about and adds "Next: ..." (a ranking, a
# count over a line, a single game's high), and a limit of 1 would cost those
# answers their runners-up.
# "last" misspelled before a count of games - the feed's "jalen brunson
# lasst 5 games" (the feed sample's FS007) and "aaron gorodn lat 5 games",
# each refused for an unread number where the key reads the last 5 games.
# Only spellings that are no word of their own: "least" ("at least 5
# games"), "lost", "list", "past" (read as itself) and "ast" (assists:
# "hield ast 5 games") are not "last".
_LAST_NEAR = "lasst|lastt|laast|lsat|alst|lat"  # codespell:ignore lsat - a misspelling of "last" the window reads
WINDOW_GRAMMAR: tuple[tuple[re.Pattern[str], str | None, int], ...] = (
    (
        re.compile(
            rf"\b(last|past|previous|most recent|latest|final|{_LAST_NEAR})\s+{COUNT}\s+((home|road|away|regular[- ]season|playoff|postseason)\s+){{0,2}}({WINDOW_GAMES}|outings?|contests?|starts?)\b",
            re.IGNORECASE,
        ),
        "recent",
        0,
    ),
    # A bare count closing the question is games: "magic vs nets last 10".
    (re.compile(rf"\b(last|past|previous)\s+{COUNT}\s*[?.!]*\s*\Z", re.IGNORECASE), "recent", 0),
    # And a bare count before "stats": "Sengun last 5 stats vs knicks" (the
    # feed sample's FS015) was refused for an unread number where the key
    # reads his last 5 games against New York. Not before a versus word:
    # "last 10 vs denver" would make the "games" of every "last 10 games vs
    # denver" a word the window reads without.
    (re.compile(rf"\b(last|past|previous)\s+{COUNT}\s+(?=stats?\b)", re.IGNORECASE), "recent", 0),
    (re.compile(rf"\bfirst\s+{COUNT}\s+{WINDOW_GAMES}\b", re.IGNORECASE), "first", 0),
    (re.compile(r"\b(last|most recent|latest|final)\s+(regular[- ]season\s+|postseason\s+|playoff\s+)?game\b", re.IGNORECASE), "recent", 1),
    (re.compile(r"\b(first|opening)\s+(regular[- ]season\s+|postseason\s+|playoff\s+)?game\b|\b(season\s+)?opener\b", re.IGNORECASE), "first", 1),
    # "top 5" / "bottom 5" name a count and no end of the span: which end a
    # ranking reads from is its own rank word's, and a games relation reads
    # a bare count as the newest N (``player_relation.relation_window``).
    (re.compile(rf"\b(top|bottom)\s+{COUNT}\b", re.IGNORECASE), None, 0),
)
"""The window grammar: ``(pattern, order, limit)`` rows, the first match
winning; a ``limit`` of 0 is the count the words hold.

.. versionadded:: 5.0.0

.. versionchanged:: 6.0.0
   In the lexicon, compiled (``parse.WINDOW_GRAMMAR`` until Phase 3, step 2).
"""

EVERY_GAME = re.compile(
    r"\b(?:for\s+)?(?:each|every)\s+(?:single\s+)?game\b|\bgame[\s-]+by[\s-]+game\b|\ball\s+(?:of\s+)?(?:his|her|their|the)?\s*games\b",
    re.IGNORECASE,
)
"""Every game of the span asked for one by one: "for each game", "every
game", "game by game", "all his games" - on a log, the whole span from the
newest, never its default ten (ISSUES.md #402).

.. versionadded:: 6.0.0
"""

# Which end of the span a window reads from, said with "games", keyed by
# its end (``recent``, ``first``). Tighter than the
# grammar's rows (no venue or season type between the count and "games": "his
# last home game" is a phrasing they miss), which is why a reader of ORDER
# alone - the window on a shape whose reader honors one, filled where the
# grammar read none - uses them, and the words that keep a question off a
# split ("over the last 7 games" is a log, not a with/without) read them too.
ORDER_WORDS: dict[str, re.Pattern[str]] = {
    "recent": re.compile(rf"\b(?:last|latest|previous|most\s+recent)\s+(?:\d+\s+)?{WINDOW_GAMES}\b", re.IGNORECASE),
    "first": re.compile(rf"\b(?:first|opening|earliest)\s+(?:\d+\s+)?{WINDOW_GAMES}\b", re.IGNORECASE),
}
"""Which end of the span a window of games reads from, by name.

.. versionadded:: 2.1.0

.. versionchanged:: 6.0.0
   In the lexicon (``router.ORDER_WORDS`` until Phase 3, step 2).
"""

# An end of the span with a count beside it, "games" or not: "last 5",
# "first 10" - not a count of seasons ("last 3 seasons" is a span). Read
# beside :data:`ORDER_WORDS` to find a question naming BOTH ends ("lebron
# james last 5 first games stats", ISSUES.md #378), which answered his
# first 10 games with "last" and "5" unread.
COUNTED_END = re.compile(rf"\b(last|past|previous|most\s+recent|latest|final|first|opening|earliest)\s+{COUNT}\b(?!\s+(?:seasons?|years?|yrs?)\b)", re.IGNORECASE)
"""An end of the span named with a count, by its word (group 1) and the count.

.. versionadded:: 6.0.0
"""
# A window taken in EACH season: "every season", "each season", "per
# season", "season by season" beside a window of games ("warriors first 10
# game record every season", ISSUES.md #379), which nothing reads yet - the
# relations cut one window from the span, and a history cuts it from the
# career. Not a bare "by season": deleting "regular" from "last 15 games ...
# by regular season game" made one, so the refusal claimed a word it did not
# read.
OWN_SEASONS = re.compile(
    rf"\b(?:(?:his|her|their|its)\s+(?:first|last|initial|final|opening|earliest|latest)|first|initial|opening|earliest)\s+{COUNT}\s+(?:nba\s+|pro\s+)?(?:seasons?|years?|yrs?)\b",
    re.IGNORECASE,
)
"""A count of a career's OWN seasons by their place: "through their first 9
seasons", "in his last 9 seasons", "first 3 years" (ISSUES.md #392) - counted
from where a career starts or ends, never the calendar's "the last 5
seasons", which needs no possessive.

.. versionadded:: 6.0.0
"""
EACH_SEASON = re.compile(r"\b(?:each|every|per)\s+(?:season|year)\b|\b(?:season|year)[- ]by[- ](?:season|year)\b", re.IGNORECASE)
"""Words asking for something in each season, as typed.

.. versionadded:: 6.0.0
"""
MEASURES_COMBINED = re.compile(
    r"(?<![\w%/])(?P<first>[a-z][\w%]*)\s*(?:\+|\*|\bplus\b|\bminus\b|\btimes\b)\s*(?:(?:opp|opponents?'?|opponent's)\s+)?(?=(?P<second>[a-z][\w%]*))",
    re.IGNORECASE,
)
"""Two measure words joined by an arithmetic word - "fgm + opp fgm",
"ortg + drtg", "ppg*ts%", "opp fga minus opp fgm" - a figure combined from
both, which nothing reads (``point._measures_combined_refused``,
ISSUES.md #424). Each side is checked to name a measure; "+/-" and "20+"
are no such pair.

.. versionadded:: 6.0.0
"""

FIRST_GAMES_OF_SEASONS = re.compile(rf"\b(?:first|opening)\s+(?:{_SEASON_COUNT})\s+games?\b(?=.*\b(?:last|past|previous)\s+{N_SEASONS}\b)", re.IGNORECASE)
"""A season's first games beside a count of seasons - "the first 15 games
last 10 season" (ISSUES.md #432): a season's opening games over each of
the seasons counted, never the range's first 15 (all of one season's).

.. versionadded:: 6.0.0
"""
FIRST_END_WORDS: frozenset[str] = frozenset({"first", "opening", "earliest"})
"""The words of :data:`COUNTED_END` that name the oldest end; the rest name the newest.

.. versionadded:: 6.0.0
"""

# One game at one end of the span, named as his: "his last game", "steph
# curry's last regular season game", "the first game of the season". A
# possessive names the subject as often as a pronoun does, and without it
# that question kept a season the model misread (#153). Group 1 is the word
# that says which end.
SINGLE_GAME = re.compile(r"\b(?:his|her|their|the|\w+'s)\s+(last|first|latest|previous|most\s+recent|final|opening|earliest)\s+(?:\w+\s+){0,2}?game\b(?!s)", re.IGNORECASE)
"""One game at one end of the span, named as the subject's own.

.. versionadded:: 6.0.0
"""

# Which end of a team ranking was asked for. The four are not two pairs: for
# a stat where lower is better, "fewest turnovers" and "worst in turnovers"
# sit at opposite ends, so the reader - which knows the stat - resolves them.
# Tried in this order, the first match winning.
RANK_WORDS: tuple[tuple[Literal["most", "fewest", "best", "worst"], re.Pattern[str]], ...] = (
    ("worst", re.compile(r"\bworst\b", re.IGNORECASE)),
    ("best", re.compile(r"\bbest\b", re.IGNORECASE)),
    # "slowest pace" is the fewest possessions, "fastest" the most - without
    # these, "slowest pace" listed the fastest teams first.
    ("fewest", re.compile(r"\b(?:fewest|least|lowest|slowest)\b", re.IGNORECASE)),
    # "most recent" is the window's end, never the ranking's: "the first
    # quarter scores for the Sixers' most recent 10 games" answered their
    # highest first quarter of the ten.
    ("most", re.compile(r"\b(?:most(?!\s+recent\b)|highest|top|leads?|leaders?|fastest)\b", re.IGNORECASE)),
)
"""Which end of a team ranking was asked for, by name, in the order tried.

.. versionadded:: 6.0.0
"""

# A ranking of the GAMES that satisfy a yes/no stat (a triple-double, a
# double-double, fouling out) by another measure: "players with the highest
# scoring triple doubles" (yardstick-v2 F124) carries the SAME names and stat
# as "most triple doubles", which a count per player answers rightly. The
# word that tells the two apart ("scoring", "biggest") is the window's
# ``by`` - the measure the qualifying games are ranked by - and the measure
# word itself is RANKED_BY_WORD's, points where none is named.
RANKED_BOOLEAN_GAMES = re.compile(
    r"\b(?:highest[- ]scoring|biggest|largest|best[- ]scoring)\b|\b(?:most|highest|fewest|lowest)\s+(?:points?|rebounds?|assists?|steals?|blocks?|minutes?)\s+in\s+(?:a|an|any|one)\b",
    re.IGNORECASE,
)
"""The games over a yes/no stat ranked by another measure, named.

.. versionadded:: 6.0.0
"""
RANKED_BY_WORD = re.compile(r"\b(scoring|points?|rebounds?|assists?|steals?|blocks?|minutes?)\b", re.IGNORECASE)
"""The measure a ranking of games is ordered by, as the question words it.

.. versionadded:: 6.0.0
"""

# A ranking's qualifier as the question states it - "minimum 100 games
# played", "at least 300 gp", "with at least 400 attempts", "with atleast
# 1000 fg attempted" (the one-word spelling as typed), "a minimum of 10
# games" - read into a typed ``reading.Minimum`` (ISSUES.md #377), which the
# season-line ranking and the game-level ranking apply where they qualify by
# that unit and the point reader refuses by a cause where they do not, so
# "nba plus minus per game leaders minimum 100 games played" qualifies at
# 100 games, not the default 20. A floor of MINUTES is not one: "with 25
# minutes" is the lines tagger's floor per game (:data:`ABOVE`), and a box-
# score word after the number is a line ("at least 50 points", "minimum of
# 20 points per game"), so neither is read here.
_MINIMUM_OF = r"3pt|3-?pt|3-?point(?:ers?)?|three[- ]point(?:ers?)?|threes?|3s|fg|field[- ]goals?|ft|free[- ]throws?|ts|true[- ]shooting"
MINIMUM = re.compile(
    r"\b(?:(?:with\s+)?(?:an?\s+)?(?:minimum|min\.?)(?:\s+of)?|(?:with\s+)?(?P<at_least>at\s*least))\s+(?P<count>\d{1,3}(?:,\d{3})+|\d+)\s+"
    rf"(?P<word>(?P<games>games?(?:\s+played)?|gp)|(?:(?P<of>{_MINIMUM_OF})\s+)?(?P<attempts>attempts|attempted|fga|3pa|fta|tsa)|(?P<other>[a-z]+))\b",
    re.IGNORECASE,
)
"""A ranking's qualifier as stated: the number, the unit's words, and which
unit they name - ``games``, ``attempts`` (of one kind where the words say
which, ``of``), or ``other`` (any other word after "at least", which no
ranking qualifies by: a box-score word is a line's, and the reader leaves
it; after "minimum" a word no unit names is read by nothing, as it was).

.. versionadded:: 6.0.0
"""
MINIMUM_OF: dict[str, str] = {
    "3pt": "3pt",
    "3-pt": "3pt",
    "3point": "3pt",
    "3-point": "3pt",
    "3pointer": "3pt",
    "3-pointer": "3pt",
    "3pointers": "3pt",
    "3-pointers": "3pt",
    "three point": "3pt",
    "three-point": "3pt",
    "three pointer": "3pt",
    "three-pointer": "3pt",
    "three pointers": "3pt",
    "three-pointers": "3pt",
    "three": "3pt",
    "threes": "3pt",
    "3s": "3pt",
    "3pa": "3pt",
    "fg": "fg",
    "field goal": "fg",
    "field-goal": "fg",
    "field goals": "fg",
    "field-goals": "fg",
    "fga": "fg",
    "ft": "ft",
    "free throw": "ft",
    "free-throw": "ft",
    "free throws": "ft",
    "free-throws": "ft",
    "fta": "ft",
    "ts": "ts",
    "true shooting": "ts",
    "true-shooting": "ts",
    "tsa": "ts",
}
"""Which attempts a qualifier's words name (:data:`MINIMUM`'s ``of``, or the
attempts word itself: "fga" is a field goal's), by the kind a ranking's
qualifying column counts (``metrics.QUALIFIER_UNITS``).

.. versionadded:: 6.0.0
"""

# The window family's guard words, read by the grammar's rules that choose
# what the words ask (never a value): "games" or "last" beside a player's name is his log and
# not his line; "who ... the most", "top 10", "leaders" asked with no player
# named is the league's ranking; "most"/"highest"/"top"/"best" beside a
# quarter ranks players unless a team is named; a log word or a window
# ("last 10") beside two teams is one team's games, not their meetings.
GAMES_WORDS = re.compile(r"\bgames?\b|\blast\b", re.IGNORECASE)
"""A player's games rather than his line: "games", or "last".

.. versionadded:: 6.0.0
"""
WHO_RANKS = re.compile(r"\bwho\b.{0,30}\b(?:most|fewest|highest|lowest|best|worst|leads?|led)\b|\btop\s+\d+\b|\bleaders?\b", re.IGNORECASE)
"""A ranking asked of the league - "who attempted the most", "who leads", "top 10".

.. versionadded:: 6.0.0
"""
PERIOD_TOP = re.compile(r"\b(?:most|highest|top|best)\b", re.IGNORECASE)
"""A rank word beside a quarter or half: players ranked by it, unless a
team is named ("the Pistons' most points in a first half" is the team's
single best half).

.. versionadded:: 6.0.0
"""
ONE_SEASON_ASKED = re.compile(r"\b(?:best|worst|greatest|highest|lowest|top|single|rookie|a|one|per|each)\s+(?:[a-z'+%-]+\s+){0,3}?(?:season|year)\b(?!\s*(?:-|\d))|\brookie\b", re.IGNORECASE)
"""The words that ask about ONE season the question does not name - "michael
jordan's best season", "the most points in a season", "on a season", "his
rookie season", "per season" - which no career answers: the guard that keeps the careers a question implies
(:data:`~association.query.span.IMPLIED_CAREERS`, decision D13) off a
question whose season is the thing asked for.

.. versionadded:: 7.0.0
"""

HIS_LINE_ASKED = re.compile(r"\b(?:stats?|statistics|numbers|averages?|averaged|career|playoffs?|postseason|record|log|gamelog|games?|line)\b", re.IGNORECASE)
"""The words that ask a player's line, his record or his games ("kobe bryant
playoff stats", "iverson playoff record", "kyrie last 5 games"), beside
:data:`STAT_WORDS`: the question a career answers for a player with no game
this season (decision D13) - and not "vince carter teammates" or "how many
rings does jeremy lin have", which no line of his answers.

.. versionadded:: 7.0.0
"""

COMPANION_DENIED = re.compile(r"\b(?:does|did|do|is|was)(?:n'?t|\s+not)\b", re.IGNORECASE)
"""A denial beside a companion's phrase ("when AD plays and lebron does not",
"jaylen brown played and jayson tatum did not"), which the subject reading
reads as that companion's absence (ISSUES.md #479). Decision D13's span
kept a companion's career off where a denial stood beside companions read
as playing; since the subject reading reads the absence, that guard fired
on no recorded wording and is gone.

.. versionadded:: 7.0.0
"""

WH_QUESTION = re.compile(r"^\s*(?:what|which|who|whom|whose|when|where|why)\b", re.IGNORECASE)
"""A question that opens on a question word asking for a fact, not a figure
("what position did moses malone play"): no line of a player answers it.

.. versionadded:: 7.0.0
"""

LAST_WORD = re.compile(r"\blast\b", re.IGNORECASE)
"""The bare word "last": the one guard of this family the span tagger reads
("last 8 games vs pistons" is every meeting across the seasons, whether or
not a count was read beside it).

.. versionadded:: 6.0.0
"""
LOG_OR_WINDOW_WORDS = AnyOf((Words(re.compile(r"\b(log|gamelog|game log|last \d+|past \d+|first \d+)\b", re.IGNORECASE)), stands("window")))
"""A log word or a window of games beside two teams - in words, or as the
window tagger typed it where the parent grammar reads it: one team's
games, not their meetings.

.. versionadded:: 6.0.0
"""


# ---------------------------------------------------------------------------
# The games' cuts: which games of a span a
# read sees - a venue, one calendar day, a circumstance (a weekday, a month,
# a holiday, "since <day>", the conference or division the opponent is in,
# or words nothing narrows by), a playoff round, a game of a series, an
# ordinal season. Read by one tagger, ``query/cuts.py``; the opponent and
# the tenure are the subject reading's words (``subject.py``'s "vs" and
# "for" readers), not this family's. The calendar module's own readers of a
# situation value (``calendar.parse_situation``, ``parse_alignment``,
# ``bare_month``) read the patterns below too, so the words the tagger
# captures and the words the relations narrow by cannot drift apart.
# ---------------------------------------------------------------------------

# The one table of month words: the number each names, keyed by its first
# three letters, which every spelling read here shares ("sept" included).
# One table, because copies of the months drift apart (ISSUES.md #244); the
# sayer's capitalized names stay `season_text.MONTH_NAMES`.
MONTH_NUMBERS: dict[str, int] = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}
"""Each month's number, by the first three letters of its name.

.. versionadded:: 6.0.0
"""
#: A month written in full or abbreviated ("march", "mar", "sept"), as the
#: group ``month`` of the date patterns.
_MONTH_WORD = r"(?P<month>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t|tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
#: A month written in full, as the situation readers take it.
_MONTH_NAME = r"(?P<month>january|february|march|april|may|june|july|august|september|october|november|december)"
#: The season's months, in full: the ones "in <month>" is read for.
_SEASON_MONTHS = r"october|november|december|january|february|march|april|may|june"
#: The season's months written out or short, as a month before a year is
#: read ("march 2026", "oct 2024").
_SEASON_MONTH_WORDS = r"october|oct|november|nov|december|dec|january|jan|february|feb|march|mar|april|apr|may|june|jun"


def month_number(word: str) -> int:
    """The number of the month ``word`` names, however it was spelled
    ("March", "mar", "Sept.").

    .. versionadded:: 6.0.0
    """
    return MONTH_NUMBERS[word[:3].lower()]


# A calendar day written the way people write it: "march 17", "Jan 19",
# "november 11 2019". The leading group is what makes a date a RANGE rather
# than a day - "since January 31st" starts a window and names no single game -
# and those are a `situation`, which the calendar reading narrows by. A range
# opened on a date WITH a year is also where the span's range starts (the
# cuts tagger hands the year to the span's).
CALENDAR_DATE = re.compile(
    r"(?P<range>\b(?:since|after|before|from|through|until|prior\s+to)\s+(?:the\s+)?)?"
    + r"\b"
    + _MONTH_WORD
    + r"\.?\s+(?P<day>\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(?P<year>(?:19|20)\d\d))?\b",  # codespell:ignore nd - an ordinal suffix
    re.IGNORECASE,
)
"""A calendar day, or a range opened on one.

.. versionadded:: 6.0.0
"""
# A range of calendar days with their years: "from january 1 2015 to june 2
# 2021", "between October 10 2016 and february 19 2017", "Feb 28th to April
# 14th 2026" - the first day's year may be left to the second's (ISSUES.md
# #345). Read as one day, the first day alone would narrow - "since January
# 1" within each season of the default span, or the one game on it - and
# nothing would read the end: "james harden ts playoffs from january 1 2015
# to june 2 2021" would list this season's playoff games since January 1. The days are read
# with their years, so the range is one cut across seasons (a "date_range"
# narrowing, `calendar.parse_situation`) and the span is the seasons the two
# days fall in. "and" joins the days only after "between".
_RANGE_DAY = (
    r"(?P<month{n}>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t|tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?\s+(?P<day{n}>\d{{1,2}})"
    r"(?:st|nd|rd|th)?"  # codespell:ignore nd - an ordinal suffix
)
_DATE_RANGE = (
    r"(?:(?P<lead>from|between)\s+(?:the\s+)?)?"
    + _RANGE_DAY.format(n=1)
    + r"(?:,?\s+(?P<year1>(?:19|20)\d\d))?,?\s+(?P<joiner>to|through|thru|until|till|and|-)\s+(?:the\s+)?"
    + _RANGE_DAY.format(n=2)
    + r",?\s+(?P<year2>(?:19|20)\d\d)"
)
DATE_RANGE = re.compile(r"\b" + _DATE_RANGE + r"\b", re.IGNORECASE)
"""A range of calendar days, the last with its year (the first's may be
left to it): "from january 1 2015 to june 2 2021".

.. versionadded:: 6.0.0
"""
SITUATION_DATE_RANGE = re.compile(r"^" + _DATE_RANGE + r"$", re.IGNORECASE)
"""A situation value that is a range of calendar days (:data:`DATE_RANGE`, whole).

.. versionadded:: 6.0.0
"""
# The same range written in numbers: "since 1/26/20", "from 12/25/2019".
# Only after a range word, so a shooting line ("7/14") or the 50/40/90 club is
# never a date; it becomes a `situation`, which the calendar reading narrows by
# (`calendar.parse_situation`) or refuses by value - never a narrowing dropped.
# yardstick-v2 F110, "towns home rec including playoffs since 1/26/20 vs spurs",
# read without it answered his whole career at home against San Antonio.
NUMERIC_DATE_RANGE = re.compile(
    r"\b(?:since|after|from)\s+(?:the\s+)?(?:(?:0?[1-9]|1[0-2])/(?:0?[1-9]|[12]\d|3[01])(?:/(?P<year>(?:19|20)?\d\d))?|(?P<iso_year>(?:19|20)\d\d)-(?:0?[1-9]|1[0-2])-(?:0?[1-9]|[12]\d|3[01]))(?![\d/-])",
    re.IGNORECASE,
)
"""A range opened on a date written in numbers: "since 1/26/20", "from
2024-12-25" (ISSUES.md #323).

.. versionadded:: 6.0.0
"""
# One calendar day written in numbers WITH its year: "on 2026-01-02",
# "11/29/24", "11/28/2025" (ISSUES.md #323): read by nothing, "sga game log
# on 2026-01-02" would list his last 10 games. The year is what
# makes it a day: a slashed pair with none ("7/14") is a shooting line, and
# "50/40/90" names no month. A range word before it ("before 02/03/2024",
# "prior to ...") makes it a range, as :data:`CALENDAR_DATE`'s does.
NUMERIC_DAY = re.compile(
    r"(?P<range>\b(?:since|after|before|from|through|until|prior\s+to)\s+(?:the\s+)?)?"
    r"(?<![\w/-])(?:(?P<iso_year>(?:19|20)\d\d)-(?P<iso_month>0?[1-9]|1[0-2])-(?P<iso_day>0?[1-9]|[12]\d|3[01])"
    r"|(?P<month>0?[1-9]|1[0-2])/(?P<day>0?[1-9]|[12]\d|3[01])/(?P<year>(?:19|20)?\d\d))(?![\w/-])",
    re.IGNORECASE,
)
"""A calendar day written in numbers with its year, or a range opened on one.

.. versionadded:: 6.0.0
"""
NUMERIC_DAY_TEXT = re.compile(r"\d+/\d+|\b(?:19|20)\d\d-\d{1,2}-\d{1,2}\b")
"""A day written in numbers, slashed or ISO: what makes a day or a range
opened on one dated, which the parent grammar asks for as the cuts tagger
typed it (:meth:`~association.query.cuts.CutsRead.dated`).

.. versionadded:: 6.0.0
"""

# Where a game was played. "Far away" and "fade away" are shot descriptions,
# not venues - "How far away does Wembanyama shoot from?" is a routing case.
# Both at once is a SPLIT ("home and away splits"), not a cut, so the tagger
# sets nothing then.
VENUE_HOME = re.compile(r"\bhome\b(?!\s+runs?)", re.IGNORECASE)
"""The games at home.

.. versionadded:: 6.0.0
"""
VENUE_AWAY = re.compile(r"(?<!far )(?<!fade )\b(?:away|road)\b", re.IGNORECASE)
"""The games on the road.

.. versionadded:: 6.0.0
"""

# One round of the postseason, read as the round it names - 1 the first
# round, 2 the conference semifinals, 3 the conference finals, 4 the Finals -
# and, for a round inside one conference, which (`round_named`). The
# relations narrow to it by each game's place in its postseason's bracket
# (`real_games.playoff_round`, `playoff_conference`): "tatum stats in the 2024
# finals" was answered with his whole 2024 postseason, 19 games where the
# Finals were 5. The abbreviations are rounds too: "lebron 2014-2016 ecf"
# answered his regular seasons (ISSUES #475), "ecsf" a conference's
# semifinals. So is the Finals in the singular where it names the series:
# "jaylen brown 2022 nba final stats" answered his regular season (#455).
# "the final" only where no count, game or stretch of play follows it - "the
# final 5 games" is a window, "the final quarter" a period, "the final score"
# no round. And "final" beside a year, the series that season: "Leonard
# final 2013", "leonard 2019 final" (the feed sample's FS059, refused for a
# count of games "final" never asked). A conference named before a round
# keeps it in that conference, and makes "finals" the conference's: "west
# finals", "eastern conference finals" are round 3, "eastern conference
# semifinals" round 2 of the East.
_ROUND_SIDE = r"(?:(?P<side>east(?:ern)?|west(?:ern)?)[\s-]+(?:(?:conference|conf\.?)[\s-]+)?)"
_THE_FINAL_NOT_A_ROUND = (
    r"(?!\s+(?:\d|one|two|three|four|five|six|seven|eight|nine|ten|games?|quarters?|halves|half|periods?|minutes?|seconds?|stretch|weeks?|months?|days?|seasons?"
    r"|regular|postseason|playoffs?|score|shots?|plays?|possessions?)\b)"
)
ROUND_WORDS = re.compile(
    rf"\b{_ROUND_SIDE}?(?:"
    r"(?P<first>(?:first|1st)[\s-]+round)\b"
    r"|(?P<second>(?:second|2nd)[\s-]+round|(?:(?:conference|conf\.?)[\s-]+)?semi-?finals?)\b"
    r"|(?P<third>(?:conference|conf\.?)[\s-]+finals?)\b"
    r"|(?P<abbrev>(?P<letter>[ew])c(?P<semi>s)?f)\b"
    rf"|(?P<finals>finals|nba\s+final|final(?=\s+(?:19|20)\d\d\b)|the\s+final{_THE_FINAL_NOT_A_ROUND})\b"
    r")"
    r"|(?<=\b(?:19|20)\d\d\s)(?P<year_final>final)\b(?!\s+(?:\d|games?)\b)",
    re.IGNORECASE,
)
"""A playoff round, as worded, with groups :func:`round_named` reads.

.. versionadded:: 6.0.0

.. versionchanged:: 7.0.0
   Reads a conference named before the round, a conference's semifinals
   and its finals, and the ``ecsf`` abbreviation.
"""


Conference = Literal["Eastern Conference", "Western Conference"]
"""A conference as ``team_alignment`` and ``real_games.playoff_conference``
name it.

.. versionadded:: 7.0.0
"""


def round_named(match: re.Match[str]) -> tuple[int, Conference | None]:
    """The round a :data:`ROUND_WORDS` match names, by number (1-4), and the
    conference it is played in where the words named one ("Eastern
    Conference", "Western Conference", as ``team_alignment`` holds them),
    else None. "finals" after a conference is that conference's finals.

    .. versionadded:: 7.0.0
    """
    side = match.group("side") or match.group("letter")
    conference: Conference | None = None if side is None else ("Eastern Conference" if side[0].lower() == "e" else "Western Conference")
    if match.group("first"):
        return 1, conference
    if match.group("second") or match.group("semi"):
        return 2, conference
    if match.group("third") or match.group("abbrev") or (side is not None and match.group("finals")):
        return 3, conference
    return 4, None


# Words before a round that make it the rounds around one rather than the
# round: "2020 playoffs before the finals", "playoffs until the finals",
# "2011 playoff vs finals". Nothing narrows to those, so the round is read
# as words no relation narrows by and refused by name rather than read as
# the Finals alone - the answer to a different question.
ROUND_AROUND = re.compile(r"\b(?:before|until|till|prior\s+to|after|vs\.?|versus)\s+(?:the\s+)?(?:nba\s+)?$", re.IGNORECASE)
"""The words before a round that name the rounds around it (searched on
the text ending where the round starts).

.. versionadded:: 7.0.0
"""


# One game of a playoff series, by number: "game 4", "game 7s". Read as a
# number rather than left in the situation (where "Ayton stats in game 4
# playoff games" refused), because the relation can find it - the nth game by
# date between two teams in one postseason (Narrowed.narrow_series_game).
# "game 7" is a game like the others, not a round.
SERIES_GAME = re.compile(r"\bgame\s+([1-7])s?\b", re.IGNORECASE)
"""One game of each playoff series, by its number.

.. versionadded:: 6.0.0
"""

# A season named by ordinal: "his 18th season", "15th season played". The
# model read the ordinal as a year - "his 18th season" came back as season
# 2018, with LeBron dropped entirely, and the answer was the 2018 league
# leaderboard - so a year the question itself does not name goes with it.
# Which year the ordinal IS needs the player, so the relation settles it after
# resolving him (player_relation.settle_ordinal_season).
ORDINAL_SEASON = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)\s+season\b", re.IGNORECASE)  # codespell:ignore nd - an ordinal suffix
"""A season named by its place in a career.

.. versionadded:: 6.0.0
"""

# One row per holiday a question can name as a day: its label, the kind and
# value of the narrowing it is (`calendar.CalendarNarrowing`'s: a fixed
# `day` as (month, day), or the `nth_weekday` of a month as (month, ISO
# weekday, n) for one that moves), and every spelling read as it. The
# calendar module builds its `HOLIDAYS` table from this, and the situation
# pattern below captures every spelling, so a spelling added here is one the
# tagger captures and the relations read.
HOLIDAY_SPELLINGS: tuple[tuple[str, str, tuple[int, ...], tuple[str, ...]], ...] = (
    ("Christmas Day", "day", (12, 25), ("christmas", "christmas day", "xmas")),
    # Its own day, not Christmas: "christmas eve" was captured as "christmas"
    # and answered December 25 (#238).
    ("Christmas Eve", "day", (12, 24), ("christmas eve", "xmas eve")),
    ("New Year's Day", "day", (1, 1), ("new year's", "new years", "new year's day", "new years day")),
    ("New Year's Eve", "day", (12, 31), ("new year's eve", "new years eve")),
    ("Halloween", "day", (10, 31), ("halloween",)),
    ("Valentine's Day", "day", (2, 14), ("valentine's day", "valentines day")),
    # The third Monday of January, not January 15: that is MLK Day in 5 of
    # the 33 seasons 1994-2026 (2026's was January 19), and "on mlk day"
    # answered every January 15 (#238). A federal holiday from 1986, before
    # the first game on record. "martin luther king" alone is read too, so
    # "martin luther king jr. day" is MLK Day and not a narrowing dropped.
    ("MLK Day", "nth_weekday", (1, 1, 3), ("mlk day", "martin luther king day", "martin luther king")),
    # The fourth Thursday of November - it moves the way MLK Day does, and
    # was refused only while no moving date could be stated.
    ("Thanksgiving", "nth_weekday", (11, 4, 4), ("thanksgiving", "thanksgiving day")),
)
"""Every holiday a question can name as a day: its label, the kind and value
of the narrowing it is, and every spelling read as it (lowercase, straight
apostrophes).

.. versionadded:: 6.0.0
"""
UNREAD_HOLIDAYS: tuple[str, ...] = ("easter",)
"""Holidays a question can name that no day is read for. The tagger
captures them all the same (:data:`HOLIDAY_WORDS`), so the answer refuses
the holiday by name rather than answering the season it was asked to
narrow. Easter follows the church calendar (the Gregorian computus), which
no narrowing here states.

.. versionadded:: 6.0.0
"""


def _holiday_words_spelling(spelling: str) -> str:
    """One holiday spelling as a regex: any run of spaces between its words."""
    return r"\s+".join(re.escape(word) for word in spelling.split())


HOLIDAY_WORDS: str = "|".join(
    _holiday_words_spelling(name) for name in sorted({*(spelling for _, _, _, spellings in HOLIDAY_SPELLINGS for spelling in spellings), *UNREAD_HOLIDAYS}, key=lambda name: (-len(name), name))
)
"""Every holiday spelling read (:data:`HOLIDAY_SPELLINGS`) or refused
(:data:`UNREAD_HOLIDAYS`), as one regex alternation (no group of its own),
longest first so "christmas eve" is not read as "christmas". The situation
pattern is built from it, so the words the tagger captures and the words
the calendar reads cannot drift apart: a key the captured words never hold
("valentine's day", #238) would narrow nothing.

.. versionadded:: 6.0.0
"""

#: The conference and division words a situation names the OPPONENT to be
#: in, mapped to ``(kind, value)`` - ``value`` the way
#: ``fetch.parse.parse_team_alignment`` stores it ("Eastern Conference",
#: "Southeast"). ``midwest`` answers a season before the 2004-05 realignment
#: split it into three; asked of a later season it narrows to opponents
#: nobody was ever aligned under, which is a real (empty) answer and not an
#: error - the same as naming a division a team never played in.
ALIGNMENT_NAMES: dict[str, tuple[str, str]] = {
    "east": ("conference", "Eastern Conference"),
    "eastern": ("conference", "Eastern Conference"),
    "west": ("conference", "Western Conference"),
    "western": ("conference", "Western Conference"),
    "atlantic": ("division", "Atlantic"),
    "central": ("division", "Central"),
    "southeast": ("division", "Southeast"),
    "northwest": ("division", "Northwest"),
    "southwest": ("division", "Southwest"),
    "pacific": ("division", "Pacific"),
    "midwest": ("division", "Midwest"),
}
"""Each conference or division word, to the kind and the stored name.

.. versionadded:: 6.0.0
"""
_ALIGNMENT_WORD = "|".join(sorted(ALIGNMENT_NAMES, key=len, reverse=True))
# Deliberately narrow, the same way the holidays are: only the fixed
# vocabulary above, with an optional leading "vs"/"against"/"in", an optional
# "the", and an optional trailing "conference"/"division"/"team(s)" - never a
# name pulled from free text, since a conference or division is a closed set
# of eleven words and nothing here guesses at a twelfth.
ALIGNMENT_AS_OPPONENT = re.compile(r"(?:vs\.?|versus|against)\b", re.IGNORECASE)
"""The words that make a conference or division the OPPONENT's ("vs the
west", "against eastern conference teams"), where "in the west" or a bare
"eastern conference" on a ranking is the subject's own (ISSUES.md #339).

.. versionadded:: 6.0.0
"""
ALIGNMENT = re.compile(rf"^(?:(?:vs\.?|against|in)\s+)?(?:the\s+)?(?P<name>{_ALIGNMENT_WORD})(?:\s+(?:conference|division))?(?:\s+teams?)?$", re.IGNORECASE)
"""A whole situation value naming the opponent's conference or division.

.. versionadded:: 6.0.0
"""

# The words after a subject that name a circumstance, filed in one
# `situation` value - "tuesdays", "in october", "christmas", "since january
# 31st" - alongside things no game table can filter on ("18 year old",
# "since returning"). Setting it is enough on its own: a reader whose words
# do not state it steps aside, the planner refuses what a relation cannot
# honor, and a value the calendar cannot read is refused by the relation BY
# VALUE - the ranking AGENTS.md sets: a refusal beats a fluent wrong answer.
# Measured against 343 real questions (a 261-query feed and 83 corpus
# cases): 14 feed queries match and no corpus case does, so no question
# answered correctly refuses.
SITUATION = re.compile(
    r"\bback[- ]to[- ]backs?\b|\bb2bs?\b|\bsecond\s+night\b|\bovertime\b|"
    # "in the month of march" as well as "in march" (F096) - the calendar
    # reader (SITUATION_MONTH) already takes both.
    # Not a month with a day after it: "in march 24 2018" is one day, the
    # calendar date's (CALENDAR_DATE), and the month in it no cut of its own
    # (ISSUES.md #354: the answer named the month beside the day).
    rf"\bin\s+(?:the\s+month\s+of\s+)?(?:{_SEASON_MONTHS})\b(?!\s+\d{{1,2}}\b)|"
    # A season's month written right before its year, with no "in": "Luka
    # doncic march 2026", "steph stats may 2021" (the year is the span's,
    # ISSUES.md #267's season rule); read by nothing, the month would leave
    # the whole season answered.
    rf"\b(?:{_SEASON_MONTH_WORDS})\.?(?=,?\s+(?:19|20)\d\d\b)|"
    # A conference or division, kept WITH its name and its "vs"/"against"/"in"
    # so `calendar.parse_alignment` reads it whole: "vs southeast division"
    # captured as the word "division" alone (#213) is refused by the
    # relation, which answers the phrase. The bare
    # forms stay as the last resort, still refused honestly by name.
    r"\b(?:vs\.?|against|in)\s+(?:the\s+)?(?:east(?:ern)?|west(?:ern)?|atlantic|central|southeast|northwest|southwest|pacific|midwest)(?:\s+(?:conference|division))?(?:\s+teams?)?\b|"
    # The opponents by their seeding ("vs top 3 seed teams", "against top
    # seeds"): an alignment nothing reads - no table holds a seeding - kept
    # whole so it is refused by name rather than its "top 3" read as a
    # window of games (ISSUES.md #396: his last 3 games answered).
    r"\b(?:vs\.?|versus|against)\s+(?:the\s+)?(?:top[\s-]+(?:\d+[\s-]+)?)?seed(?:s|ed)?(?:\s+teams?)?\b|"
    # The opponents by their standing or their unit's rank ("vs top 3
    # teams", "against top 5 defenses", "vs the worst 10 offenses"): an
    # alignment no table orders the games by, kept whole and refused by
    # name, never its "top 3" a window of games (ISSUES.md #400).
    rf"\b(?:vs\.?|versus|against)\s+(?:the\s+)?(?:top|best|bottom|worst)[\s-]+(?:{COUNT}[\s-]+)?(?:(?:ranked|rated)\s+)?(?:(?:nba|east(?:ern)?|west(?:ern)?)\s+)?"
    r"(?:teams?|defen[cs]es?|offen[cs]es?|defensive\s+teams?|offensive\s+teams?|opponents?|squads?)\b|"  # codespell:ignore offen - a regex stem of "offense(s)"
    # The conference a ranking leads: "who leads the east in scoring"
    # (ISSUES.md #339) - the subject's own, which the parser refuses by name
    # on a ranking (`cuts.own_alignment`).
    r"(?:(?<=\blead )|(?<=\bleads )|(?<=\bled ))the\s+(?:east|west)\b|"
    r"\b(?:atlantic|central|southeast|northwest|southwest|pacific|midwest)\s+division\b|"
    r"\b(?:east(?:ern)?|west(?:ern)?)\s+conference\b|\bdivision\b|\ball[- ]star\s+break\b|"
    # A day of the week: 8 of the 14, and the most common shape in the feed.
    r"\b(?:mon|tues|wednes|thurs|fri|satur|sun)days?\b|"
    # A calendar holiday. "on christmas" answered with a whole season average.
    rf"\b(?:{HOLIDAY_WORDS})\b|"
    # An age. "most triple doubles before turning 27" answered with this
    # season's triple-double leaders - `players` holds no birth date at all
    # (DATA.md), so this one cannot be answered even in principle.
    # Hyphenated too ("18-year-old Lebron's ppg total", ISSUES.md #290):
    # unmatched, that form would answer his current line with the age a
    # number nothing read.
    r"\b(?:before|after|by)\s+(?:turning|age)\s+\d+\b|\bat\s+age\s+\d+\b|\b\d+[\s-]+years?[\s-]+old\b|"
    # A minutes condition ("paul reed gamelog with 25 minutes") is not
    # here: it is a line (`below`/`above`), a cell the relation narrows by.
    # A window defined by an event rather than a date.
    r"\bsince\s+(?:returning|coming\s+back|his\s+return|the\s+all[- ]star\s+break)\b|\bsince\s+(?:his\s+)?injury\b|\bafter\s+returning\b|"
    # A quarter or half named as a vague condition on which games count -
    # "after a big first quarter", "when he has a hot second half" - with no
    # line a game could be kept past (ISSUES.md #291): a circumstance
    # nothing narrows by, refused by value, never the period asked about.
    # A condition with a line ("after making one three in the first
    # quarter") is the line family's (`line.read_period_line`), read first.
    r"\b(?:after|following|coming\s+off)\s+(?:a|an|his|her|their)\s+(?:[a-z]+\s+){1,2}(?:1st|2nd|3rd|4th|first|second|third|fourth)\s+(?:quarter|qtr|half)\b|"
    r"\b(?:when|if)\s+(?:he|she|they)\s+(?:has|have|had|gets?|got)\s+(?:a|an)\s+(?:[a-z]+\s+){1,2}(?:1st|2nd|3rd|4th|first|second|third|fourth)\s+(?:quarter|qtr|half)\b|"
    # Games after a result ("after a playoff loss", "coming off a win"): a
    # circumstance nothing narrows by - the games carry no "the game before"
    # - so it is refused by value rather than the whole span answered
    # (found with ISSUES.md #393: "luka dončić average after a playoff loss
    # 2024playoff" answered his whole 2024 postseason once the year was read).
    r"\b(?:after|following|coming\s+off(?:\s+of)?)\s+(?:a\s+|an\s+)?(?:playoff\s+|home\s+|road\s+|close\s+)?(?:loss|losses|win|wins|defeat)\b|"
    # A calendar day is NOT here: the tagger resolves it to a real date
    # (CALENDAR_DATE) and the log then answers the game that was asked
    # about. What is left here is the date this project cannot turn into one
    # day - a window opened by "since March 1", and a date in a career
    # question, which spans twenty Octobers and so fixes no year. Both refuse.
    r"\b(?:since|after|before|from|through|until)\s+(?:the\s+)?(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t|tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?\s+\d{1,2}"
    r"(?:st|nd|rd|th)?\b",  # codespell:ignore nd - an ordinal suffix
    # A season named by ordinal ("his 18th season") is not here: it is
    # ORDINAL_SEASON, settled to a year once the player is known.
    re.IGNORECASE,
)
"""A circumstance the games are under, as the question worded it.

.. versionadded:: 6.0.0
"""

# The calendar module's readers of a situation VALUE, each anchored to the
# whole value: a weekday, a month ("in march", "the month of march"), every
# game from a day of the season on, the same in numbers, and a bare month
# (the one shape a team's record reads off the standings by month).
SITUATION_WEEKDAY = re.compile(r"^(?:on\s+)?(?P<day>monday|tuesday|wednesday|thursday|friday|saturday|sunday)s?$", re.IGNORECASE)
"""A situation value that is a weekday.

.. versionadded:: 6.0.0
"""
SITUATION_MONTH = re.compile(rf"^(?:in\s+)?(?:the\s+month\s+of\s+)?{_MONTH_WORD}\.?$", re.IGNORECASE)
"""A situation value that is a month, written out or short ("oct" before
its year).

.. versionadded:: 6.0.0
"""
SITUATION_DAY = re.compile(rf"^(?:on\s+)?(?:the\s+)?{_MONTH_WORD}\.?\s+(?P<num>\d{{1,2}})(?:st|nd|rd|th)?$", re.IGNORECASE)  # codespell:ignore nd - an ordinal suffix
"""A situation value that is one day of the calendar, every season's ("on
november 22nd" on a career question, or an inactive player's: decision
D13 reads his career, which fixes no year for the day).

.. versionadded:: 7.0.0
"""
SITUATION_SINCE_DAY = re.compile(rf"^(?:since|from|after)\s+(?:the\s+)?{_MONTH_WORD}\.?\s+(?P<num>\d{{1,2}})(?:st|nd|rd|th)?$", re.IGNORECASE)  # codespell:ignore nd - an ordinal suffix
"""A situation value opening a range on a day of each season - its month
written out or short ("after dec 11", ISSUES.md #353).

.. versionadded:: 6.0.0
"""
# A range opened on a worded day WITH its year: "since january 31st 2020",
# "after Dec 11 2023" - every game from that calendar day on, across
# seasons, as "since 1/31/2020" is (ISSUES.md #353), never twice - the year
# as THE season, the day as a "since <day>" inside it, which answers
# "lebron ppg since january 31st 2020" with the 2019-20 season's last weeks.
# A range opened on a month with its year: "since january 2021", "from
# oct 2019" - every game from the month's first day on, across seasons;
# "after" a month is from the next month's first day. Otherwise the year
# reads as THE season and "since january" as nothing, and "nikola jokić
# stats since january 2021" answers the 2021 season's games.
SINCE_MONTH_YEAR = re.compile(
    rf"\b(?P<lead>since|from|after)\s+(?:the\s+)?(?:(?:start|beginning)\s+of\s+)?{_MONTH_WORD}\.?,?\s+(?P<year>(?:19|20)\d\d)\b",
    re.IGNORECASE,
)
"""A range opened on a month with its year.

.. versionadded:: 6.0.0
"""
SITUATION_SINCE_MONTH = re.compile(r"^" + SINCE_MONTH_YEAR.pattern.removeprefix(r"\b").removesuffix(r"\b") + r"$", re.IGNORECASE)
"""A situation value opening a range on a month with its year (:data:`SINCE_MONTH_YEAR`, whole).

.. versionadded:: 6.0.0
"""
SITUATION_SINCE_DATED = re.compile(
    rf"^(?:since|from|after)\s+(?:the\s+)?{_MONTH_WORD}\.?\s+(?P<num>\d{{1,2}})(?:st|nd|rd|th)?,?\s+(?P<year>(?:19|20)\d\d)$",  # codespell:ignore nd - an ordinal suffix
    re.IGNORECASE,
)
"""A situation value opening a range on a worded day with its year.

.. versionadded:: 6.0.0
"""
SITUATION_SINCE_NUMERIC = re.compile(r"^(?:since|from|after)\s+(?:the\s+)?(?P<date>\d{1,2}/\d{1,2}(?:/\d{2}(?:\d{2})?)?|\d{4}-\d{1,2}-\d{1,2})$", re.IGNORECASE)
"""A situation value opening a range on a date written in numbers.

.. versionadded:: 6.0.0
"""
BARE_MONTH = re.compile(rf"^in {_MONTH_NAME}$", re.IGNORECASE)
"""A situation value of exactly "in <month>" - anchored to that shape, so
"since january 31st" (a window) is not mistaken for one.

.. versionadded:: 6.0.0
"""

# Conference and division words where a TEAM belongs - the subject's team or
# the opponent. As an opponent narrowing ("vs the west") they are read above
# (ALIGNMENT, over `team_alignment`); as the team a record or a line is
# about ("who leads the east"), nothing reads a conference's own standings
# or leaders yet (ISSUES.md #25). So a team named by one is refused by
# name; resolved as a team it would match nothing and be refused for the
# wrong cause.
CONFERENCE_WORDS = re.compile(r"\b(?:conferences?|divisions?|east(?:ern)?|west(?:ern)?|atlantic|central|southeast|northwest|pacific|southwest)\b", re.IGNORECASE)
"""A conference or division word where a team's name stands.

.. versionadded:: 6.0.0
"""
# How a situation nothing reads is told apart for the refusal's facts
# (`reading.Cause("non_calendar_situation")`, its `reads_as`): an age, or a
# conference or division phrase in a shape the alignment reader does not
# take ("the Central Division these days").
AGE_WORDS = re.compile(r"\b(?:\d+[\s-]+years?[\s-]+old|(?:before|after|by|at)\s+(?:turning|age)\s+\d+|age\s+\d+)\b", re.IGNORECASE)
"""An age, which no table holds a birth date for.

.. versionadded:: 6.0.0
"""
CONFERENCE_OR_DIVISION = re.compile(r"\b(?:east(?:ern)?|west(?:ern)?|conference|division|atlantic|central|southeast|northwest|pacific|southwest)\b", re.IGNORECASE)
"""A conference or division word anywhere in a situation.

.. versionadded:: 6.0.0
"""
NAME_LIST_SPLIT = re.compile(r",|\band\b|&")
"""Where a list of names written as one string splits ("Anthony Black,
Franz Wagner"): the cuts tagger reads an opponent that is the absent
teammates again by it.

.. versionadded:: 6.0.0
"""


def short_year(digits: str) -> int:
    """The year two digits name, the way strptime's ``%y`` reads them: 69-99
    the 1900s, 00-68 the 2000s ("06" is 2006, "85" 1985).

    .. versionadded:: 6.0.0
    """
    year = int(digits)
    return 1900 + year if year >= 69 else 2000 + year


def _in_range(year: int) -> int | None:
    return year if MIN_SEASON <= year <= current_season() + 1 else None


@dataclass(frozen=True)
class SeasonSpan:
    """One season a question writes as the two calendar years it spans, or
    several written as their first and last, found by :func:`season_spans`.
    For one season ``first`` is the year it starts in and ``season`` the one
    it ends in, this project's number for it - "2023-24" and "23/24" are
    both ``first`` 2023, ``season`` 2024. For a range (``is_range``: the
    second year does not follow the first) both are season numbers, its
    first and its last, the way "2020-2024" has always been read - "2015-18"
    is ``first`` 2015, ``season`` 2018, and "00-02" 2000 and 2002. ``start``
    and ``end`` are where the span sits in the text, for a reader that needs
    what is beside it: "to" between two of them, "since" before one.

    .. versionadded:: 5.0.0

    .. versionchanged:: 6.0.0
       In the lexicon (``season_text.SeasonSpan`` until Phase 3, step 2).
    """

    start: int
    end: int
    first: int
    season: int
    is_range: bool = False


def season_spans(text: str) -> list[SeasonSpan]:
    """Every season ``text`` writes as a span, in the order it writes them.

    Where the second year follows the first, the span is one season, named
    for the year it ends in: "2023-24", "2023-2024", "1999-00", and the
    short "23-24" and "23/24". A short one is a season only in the century
    that makes it one the league could have played - "25-26" is 2025-26,
    "95-96" is 1995-96, and "30-31" is none - and, written with a slash,
    only where it is not also a month and its day. "12/13" is December 13
    to the cuts tagger, which reads "since 12/13" as that date
    (:data:`NUMERIC_DATE_RANGE`), and a season read from the same
    characters would answer another year's games.

    Where it does not follow, the span is a range of seasons
    (``is_range``), both ends read as season numbers the way "2020-2024"
    always was: "2015-18" is 2015 through 2018, and "00-02" 2000 through
    2002 - where "2015-18" read as 2018 alone answered one postseason for
    "curry playoff stats 2015-18", and "00-02" read as nothing answered the
    current season (ISSUES.md #261). A range must end in the league's
    seasons, and read no date's pieces ("2001-03-15"). A short one is joined
    by a hyphen and ascends as written: a pair that descends is a line or a
    record ("Lebron 21-13", "the 67-15 lakers"), which reading the century
    backwards would make a range of fifty seasons, and a slash is a date or
    a shooting line. An ascending record or line ("10-12") reads as a range
    - measured over the 3,084 distinct research-corpus questions, the 4
    short pairs that ascend and do not follow are all ranges ("kobe bryant
    00-02") - and the answer states the seasons it read. A four-digit span
    whose years do not follow and that is no range ("2015-12") is kept as
    the season it ends in, for the caller to refuse, as any year outside the
    league's is.

    The one definition of a season span: :func:`season_from_text` reads the
    first, and the span tagger's ranges read theirs with it ("02-03 to
    06-07", "since 2000-01", "2015-18"), so a span reads the same wherever a
    question writes it.

    .. versionadded:: 5.0.0

    .. versionchanged:: 6.0.0
       In the lexicon (``season_text.season_spans`` until Phase 3, step 2).
    """
    spans = []
    for match in SEASON_SPAN.finditer(text):
        years = _season_spans_years(match)
        if years is not None:
            spans.append(SeasonSpan(match.start(), match.end(), *years))
    return spans


def _season_spans_years(match: re.Match[str]) -> tuple[int, int, bool] | None:
    """The first year and the season of one :data:`SEASON_SPAN` match, and
    whether it is a range, or None where a short pair is neither a season
    nor a range (:func:`season_spans`)."""
    if match.group("spaced_start") is not None:
        # A year and the next one, by its last two digits ("2023 24") or
        # written out ("2023 2024", ISSUES.md #507), and nothing else.
        first, end = int(match.group("spaced_start")), match.group("spaced_end")
        follows = int(end) == first + 1 if len(end) == 4 else (int(end) - first) % 100 == 1
        return (first, first + 1, False) if follows else None
    if match.group("start") is not None:
        first, end = int(match.group("start")), match.group("end")
        if len(end) == 4:
            # Two years written out ("2020-2024") are a range in either
            # order; a year outside the league's is the caller's to refuse.
            last = int(end)
            return (min(first, last), max(first, last), True) if abs(last - first) > 1 else (first, last, False)
        ending = first // 100 * 100 + int(end)
        ending = ending + 100 if ending <= first else ending  # "1999-00" turns the century
        return first, ending, ending != first + 1 and _season_spans_is_range(match, first, ending)
    short_first, short_end = int(match.group("short_start")), int(match.group("short_end"))
    first = 2000 + short_first if 2000 + short_first <= current_season() else 1900 + short_first
    if (short_end - short_first) % 100 != 1:
        last = first // 100 * 100 + short_end
        ascends = match.group("separator") == "-" and short_end > short_first
        return (first, last, True) if ascends and _season_spans_is_range(match, first, last) else None
    if match.group("separator") == "/" and 1 <= short_first <= 12:
        return None
    return (first, first + 1, False) if _in_range(first + 1) is not None else None


# A span with a date's next piece after it ("2001-03-15") is a date.
_SEASON_SPANS_DATE_TAIL = re.compile(r"[-/]\d")


def _season_spans_is_range(match: re.Match[str], first: int, last: int) -> bool:
    """Whether a span whose years do not follow is a range of seasons: it
    ascends, both ends are the league's, and no date's pieces run on."""
    return first < last and _in_range(first) is not None and _in_range(last) is not None and not _SEASON_SPANS_DATE_TAIL.match(match.string, match.end())


def season_from_text(text: str) -> int | None:
    """The season a question names, or None if it names none (or names more
    than one - "compare 2023 and 2024" is not this function's call to make).
    :func:`season_named` reads the same, with the characters it read.

    .. versionchanged:: 5.0.0
       Reads a season written two digits a side, "23-24" and "23/24"
       (:func:`season_spans`).

    .. versionchanged:: 6.0.0
       In the lexicon (``season_text.season_from_text`` until Phase 3, step 2).
    """
    named = season_named(text)
    return None if named is None else named[0]


def season_named(text: str) -> tuple[int, tuple[tuple[int, int], ...]] | None:
    """The season :func:`season_from_text` reads, with the characters it
    read it from: one span, every occurrence of the one year, or the
    relative words. None where the words name no season, or two. A year
    right after October, November or December is the season starting in
    it (:data:`LATE_MONTH_YEAR`).

    .. versionadded:: 6.0.0
    """
    low = text.lower()

    spans = season_spans(low)
    if spans:
        season = _in_range(spans[0].season)
        return None if season is None else (season, ((spans[0].start, spans[0].end),))

    years = [(y, m) for m in YEAR.finditer(low) for y in (_in_range(int(m.group(1))),) if y is not None]
    if len({y for y, _ in years}) == 1:
        year, read = years[0][0], tuple((m.start(), m.end()) for _, m in years)
        late = LATE_MONTH_YEAR.search(low)
        # A year beside October, November or December names the season that
        # STARTS in it: "November 2023" is 2023-24, the season 2024, where a
        # year alone is the season ending in it (ISSUES.md #267; April 2021
        # is 2021 either way). The characters read are the year's; the
        # month is the situation's, and the reading depends on it.
        if late is not None and int(late.group(1)) == year:
            season = _in_range(year + 1)
            return None if season is None else (season, read)
        return year, read
    if years:
        return None

    short = SHORT_YEAR_TYPED.search(low)
    if short is not None:
        season = _in_range(short_year(short.group(1)))
        if season is not None:
            return season, ((short.start(), short.end()),)

    previous = PREVIOUS_SEASON.search(low)
    if previous:
        return current_season() - 1, ((previous.start(), previous.end()),)
    # Every relative word naming the current season is read ("so far this
    # season" says it twice), as every occurrence of one year is.
    current = tuple((found.start(), found.end()) for found in CURRENT_SEASON.finditer(low))
    if current:
        return current_season(), current
    return None


# ---------------------------------------------------------------------------
# The period family: what a read SEES of
# each game - one quarter or one half - read by one tagger,
# ``query/period.py`` (``which_period`` names the one, ``read_period`` keeps
# it under a reader that takes one). The rest of the family's words choose
# the period shapes in the grammar's rules (``grammar._period``: a quarter
# or half named at all, a ranking of players by one, "by quarter" as a
# breakdown, a period as a CONDITION on which games count) or name a cause
# (``parse._unsupported_period_as_condition``), and read from here too, so
# the family's words are declared once. A period used as a condition
# ("after making one three in the first quarter") is the line slice's
# value (``line.read_period_line``), read by PERIOD_CONDITION below
# and a `which_period` of its period.
# ---------------------------------------------------------------------------

ORDINAL_PERIODS: dict[str, int] = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4}
"""The ordinal a quarter or half is named by, to its number.

.. versionadded:: 6.0.0
"""


def _one_edit_from(word: str) -> frozenset[str]:
    """Every lowercase spelling one Damerau edit from ``word`` - a letter
    left out, added, changed, or two neighbors swapped - but ``word``
    itself (the metric the entity index reads a near spelling by)."""
    letters = "abcdefghijklmnopqrstuvwxyz"
    splits = [(word[:i], word[i:]) for i in range(len(word) + 1)]
    found = {left + right[1:] for left, right in splits if right}
    found |= {left + right[1] + right[0] + right[2:] for left, right in splits if len(right) > 1}
    found |= {left + letter + right[1:] for left, right in splits if right for letter in letters}
    found |= {left + letter + right for left, right in splits for letter in letters}
    return frozenset(found - {word})


# A near spelling of "quarter" after an ordinal is the quarter: "lebron james
# first quater log" answered his whole-game log, the period dropped (ISSUES.md
# #457). Read as the word, as the entity index reads one near spelling of a
# name, and said (``parse._tagged_decisions``, the ``spelling_read``
# decision). Only beside an ordinal, where nothing else stands, and never a
# word that is one: "quarters" is the word's plural, "quartet" no typo of it.
QUARTER_NEAR_SPELLINGS: frozenset[str] = _one_edit_from("quarter") - {"quarters", "quartet"}
"""The spellings one edit from "quarter" read as it after an ordinal.

.. versionadded:: 7.0.0
"""
_QUARTER_NEAR = "|".join(sorted(QUARTER_NEAR_SPELLINGS, key=lambda spelling: (-len(spelling), spelling)))

# Which quarter or half, in the forms questions actually use. All three
# shapes come from the feed: "1st quarter", "q1"/"1q", and "first half"/"2h"
# - and the hyphenated adjective, "first-quarter rebounds", which read no
# period. A half is never a quarter: the model mapped "first half" onto
# period 1, which is wrong for a team the same way it is for a player, so
# the half is read first and apart (``period.which_period``).
WHICH_QUARTER = re.compile(
    rf"\b(?P<ordinal>first|second|third|fourth|1st|2nd|3rd|4th)[\s-]+(?:quarter|qtr|q|(?P<near>{_QUARTER_NEAR}))\b|\bq(?P<qn>[1-4])\b|\b(?P<nq>[1-4])q\b",
    re.IGNORECASE,
)
"""Which quarter the words name, by ordinal or by number.

.. versionadded:: 6.0.0
"""
# Quarters named together, which no read sees as one: "excluding 4th
# quarter", "including the 4th quarter", "1-3rd quarter" (the feed's LeBron
# Finals wordings, one of them typed "exncluding"). Read as the one quarter they name, "lebron stats vs heat
# excluding 4th quarter" answered his 4th quarters alone and "1-3rd quarter"
# his 3rd; the parser refuses them by a cause naming the words
# (``periods_together``, ``period.periods_together``).
PERIODS_TOGETHER = re.compile(
    r"\b(?:ex[a-z]?clud(?:ing|es?)|exlud(?:ing|es?)|except(?:\s+for)?|without|not\s+counting|minus|including|includes?|plus|other\s+than)\s+(?:the\s+)?"
    r"(?:first|second|third|fourth|1st|2nd|3rd|4th|final|last)[\s-]+(?:quarters?|qtrs?|q)\b"
    r"|\b(?:first|1st|[1-4])\s*(?:-|to|through|thru)\s*(?:third|fourth|2nd|3rd|4th|[2-4])(?:rd|th|nd)?[\s-]+(?:quarters?|qtrs?|q)\b",  # codespell:ignore nd - an ordinal suffix
    re.IGNORECASE,
)
"""Quarters named together - one excluded or included beside the rest, or
a range of them.

.. versionadded:: 7.0.0
"""
WHICH_HALF = re.compile(r"\b(?P<ordinal>first|second|1st|2nd)[\s-]+half\b|\b(?P<hn>[12])h\b", re.IGNORECASE)
"""Which half the words name, by ordinal or by number.

.. versionadded:: 6.0.0
"""

# The words that name a quarter at all, which the grammar's rules read
# (``grammar._period``: a player's quarter, players ranked by one, a team's
# quarter). The abbreviations are here because a question that slips past
# "quarter" is answered with a whole-game line: `[1-4]q` is the mirror of
# `q[1-4]` ("Duncan Robison 1q log", "Devin Vassell nba player per game
# stats 1q"), as "4th qtr" is of "4th quarter".
QUARTER_WORDS = re.compile(
    rf"\b(?:first|second|third|fourth|1st|2nd|3rd|4th)[\s-]+(?:quarter|qtr|q|{_QUARTER_NEAR})\b"
    r"|\bq[1-4]\b|\b[1-4]q\b|\bqtrs?\b|\bper\s+quarter\b|\bby\s+quarter\b|\b(?:each|every)\s+quarter\b"
)
"""A quarter named at all - one, or every one ("by quarter"). Read over the
lowercased question, as the grammar's rule reads it.

.. versionadded:: 6.0.0
"""
# A half is never a quarter. team_quarter_points reads a period number and
# the model mapped "first half" onto period 1, which is wrong for a TEAM the
# same way it would be for a player - so half words are kept apart from
# QUARTER_WORDS, whose team exemption applies to quarters only, and always
# route through the grammar's rule (``grammar._period``). "rj barrett 4th qtr log" is
# why both patterns grew abbreviations - it slipped past "quarter" and
# the log answered with his whole last game.
HALF_WORDS = re.compile(r"\b(?:first|second|1st|2nd)[\s-]+half\b|\b[12]h\b|\bhalftime\b", re.IGNORECASE)
"""A half named at all.

.. versionadded:: 6.0.0
"""

# A quarter or half question that ranks PLAYERS rather than asking about
# one: "who has the highest average 1st quarter points this season?",
# "knicks 1st quarter scoring leaders playoffs". Before `period_leaderboard`
# existed these reached `other` and fell through. This wins over the team
# exemption, and has to: the Knicks question routes to team_quarter_points
# with the team filled and no player, which is exactly the shape the
# exemption protects - and answering it would give the TEAM's first quarter
# where its players' were asked for. "player" alone ranks too (yardstick-v2
# F049, "hornets average 1st quarter points player": the team's own quarter
# answered where its best player's was asked). Only ever read where no
# player is named - a named player's quarter is period_split before this is
# looked at - so "player" cannot pull a named player's question into a
# ranking.
PERIOD_LEADERS = re.compile(r"\bleaders?\b|\bwho\b|\bwhich\s+player\b|\bleading\s+scorers?\b|\bplayers?\b", re.IGNORECASE)
"""Players ranked by a quarter or half, rather than one asked about.

.. versionadded:: 6.0.0
"""
# A named player's period "games" with no stat named is his games listed,
# the way "log" is (yardstick-v2 F060, "Rudy gobert first half games this
# season": the key lists his 76 first halves, and a total answered it).
PERIOD_GAMES_WORDS = re.compile(r"\bgames\b", re.IGNORECASE)
"""A named player's period games, listed.

.. versionadded:: 6.0.0
"""
# A period used as a CONDITION on the games rather than the part of each
# game measured: "vj edgecombe three points made per game after making one
# three in first quarter" (yardstick-v2 F062) asks his WHOLE-game threes
# over the games whose first quarter held one. Once period_split read any
# stat, it answered his first-quarter threes instead - fluent, and a
# different question. A period as a condition is the line slice's value;
# a wording it cannot read is kept off the period shapes and refused by
# name (``parse._unsupported_period_as_condition``).
PERIOD_AS_CONDITION = re.compile(
    r"\bafter\s+(?:making|scoring|hitting|getting|having|recording|grabbing)\b|\bin\s+games?\s+(?:where|when|in\s+which)\b|\bif\s+(?:he|she|they)\b",
    re.IGNORECASE,
)
"""The words that make a period a condition on which games count.

.. versionadded:: 6.0.0
"""
# Every quarter at once, side by side (yardstick-v2 F048, "nba playerspoints
# by quarter average", which no one period answers).
# Players ranked by a period with no period named is the league's table; a
# period log with no period is a NAMED player's (#162). A "by quarter"
# question reads NO period value: the breakdown is the point's shape.
BY_QUARTER = re.compile(r"\b(?:by|per|each|every)\s+(?:quarter|qtr)s?\b|\bquarter\s+by\s+quarter\b", re.IGNORECASE)
"""Every quarter at once - a breakdown, which names no one period.

.. versionadded:: 6.0.0
"""
PERIOD_WORD = re.compile(r"\b(?:1st|2nd|3rd|4th|first|second|third|fourth)\s+(?:quarter|half)\b|\bq[1-4]\b|\b[1-4]q\b|\b[12]h\b|\b(?:quarter|half)\b", re.IGNORECASE)
"""A quarter or half word anywhere, in any form - the ``period_as_condition``
cause's second half, beside :data:`PERIOD_AS_CONDITION`.

.. versionadded:: 6.0.0
"""
# The point reader's guard: a league-wide or a team's read that names a
# quarter, a half, an overtime or a period is the period relation's
# question, not the compiler's own - "least points by the Wizards in the
# first half" is no ranking of players by their whole game.
PERIOD_GUARD = re.compile(r"\b(quarter|qtr|half|period|overtime|\d(?:st|nd|rd|th) q|q[1-4]|[1-4]q|[12]h)\b", re.I)  # codespell:ignore nd - an ordinal suffix
"""Any period word, for the point reader's "the period relation's question" guard.

.. versionadded:: 6.0.0
"""
PERIOD_INTENT_WORDS = r"\b(1st|2nd|3rd|4th|first|second|third|fourth)[\s-](quarter|half)|\bquarter\b|\b[1-4]h\b|\b[1-4]q\b|\bovertime\b|\bclutch\b"
"""The words the parser's grammar names a period parent by
(``parse.PARENT_GRAMMAR``: a team's quarter, the league's ranking by one, a
player's), as the grammar's row holds them - a fragment, since the grammar
compiles its rows itself.

.. versionadded:: 6.0.0
"""
# A quarter or half used as a CONDITION on which games count: the verb, the
# number, the stat and the period, in the shapes questions use - "after
# making one three in first quarter" (yardstick-v2 F062), "in games where he
# scored 10+ points in the first half", "when he makes a three in the 4th".
PERIOD_CONDITION = re.compile(
    r"\b(?:after\s+|(?:in|for|over)\s+(?:the\s+)?games?\s+(?:(?:where|when|in\s+which)\s+)?(?:(?:he|she|they)\s+)?|when(?:ever)?\s+(?:he|she|they)\s+|if\s+(?:he|she|they)\s+)"
    r"(?:making|scoring|hitting|getting|having|recording|grabbing|made|scored|hit|got|had|recorded|grabbed|makes|scores|hits|gets|has|records|grabs)\s+"
    r"(?P<least>at\s+least\s+)?(?P<n>\d{1,3}|an?|one|two|three|four|five|six|seven|eight|nine|ten)\s*(?P<more>\+|\s+or\s+more)?\s+"
    r"(?P<stat>[a-z0-9 -]+?)\s+in\s+(?:the\s+)?(?P<period>(?:first|second|third|fourth|1st|2nd|3rd|4th)[\s-]+(?:quarter|half)|q[1-4]|[1-4]q|[12]h)\b",
    re.IGNORECASE,
)
"""A line on a stat in one quarter or half, conditioning which games count
(:func:`~association.query.line.read_period_line`, the line family's reader).

.. versionadded:: 6.0.0
"""


# --- The line and the companions ---------------------------------------------------

MEASURE_WORDS: dict[str, str] = {
    "points": "points",
    "point": "points",
    "pts": "points",
    "pt": "points",
    "rebounds": "rebounds",
    "rebound": "rebounds",
    "reb": "rebounds",
    "rebs": "rebounds",
    "boards": "rebounds",
    "assists": "assists",
    "assist": "assists",
    "ast": "assists",
    "asts": "assists",
    "steals": "steals",
    "steal": "steals",
    "stl": "steals",
    "blocks": "blocks",
    "block": "blocks",
    "blk": "blocks",
    "turnovers": "turnovers",
    "turnover": "turnovers",
    "tov": "turnovers",
    "to": "turnovers",
    "fouls": "fouls",
    "foul": "fouls",
    "pf": "fouls",
    "minutes": "minutes",
    "minute": "minutes",
    "mins": "minutes",
    "min": "minutes",
    "fga": "fieldGoalsAttempted",
    "field goal attempts": "fieldGoalsAttempted",
    "shots": "fieldGoalsAttempted",
    "shot attempts": "fieldGoalsAttempted",
    "fgm": "fieldGoalsMade",
    "field goals": "fieldGoalsMade",
    "field goals made": "fieldGoalsMade",
    "fta": "freeThrowsAttempted",
    "free throw attempts": "freeThrowsAttempted",
    "free throws attempted": "freeThrowsAttempted",
    "ftm": "freeThrowsMade",
    "free throws": "freeThrowsMade",
    "free throws made": "freeThrowsMade",
    "3pa": "threePointFieldGoalsAttempted",
    "three point attempts": "threePointFieldGoalsAttempted",
    "threes attempted": "threePointFieldGoalsAttempted",
    "3pm": "threePointFieldGoalsMade",
    "3s": "threePointFieldGoalsMade",
    "threes": "threePointFieldGoalsMade",
    "3 pointers": "threePointFieldGoalsMade",
    "three pointers": "threePointFieldGoalsMade",
    "threes made": "threePointFieldGoalsMade",
    "oreb": "offensiveRebounds",
    "offensive rebounds": "offensiveRebounds",
    "dreb": "defensiveRebounds",
    "defensive rebounds": "defensiveRebounds",
}
"""What a question calls a box-score column, for a line it asks games to be
kept under or over: the question's words after the number, casefolded, to
the ``player_game_log`` column each names - never question text. The one
definition of what a question calls a column, which the threshold grammar
(:data:`THRESHOLD`, :data:`THRESHOLD_PAIR`), a below/above phrase's reader
(``lines.measure_filters``) and the point reader all read by.

.. versionadded:: 6.0.0
"""

# --- A line on a stat: the five carriers' words --------------------------------------

#: Which SPELLINGS the threshold grammar accepts beside a number, with the
#: regex's own alternation built from them (longest first, so "rebounds" is
#: not matched as "reb" with a stray "ounds" left over). What each one MEANS
#: is read from :data:`MEASURE_WORDS`, the one definition of what a question
#: calls a box-score column: a spelling dropped from it raises ``KeyError``
#: at import rather than silently narrowing what the grammar understands.
#: Minutes are not among them on purpose: "30+ minutes" is :data:`ABOVE`'s
#: phrase, read on every reader, where a threshold is a count's, a
#: record's, a streak's and a high's own line.
THRESHOLD_SPELLINGS: tuple[str, ...] = (
    "points", "point", "pts", "pt",
    "rebounds", "rebound", "rebs", "reb", "boards",
    "assists", "assist", "asts", "ast",
    "steals", "steal", "stl",
    "blocks", "block", "blk",
    "turnovers", "turnover",
    "threes", "3s",
)  # fmt: skip
"""The spellings the threshold grammar reads a line's stat by.

.. versionadded:: 6.0.0
"""
THRESHOLD_WORDS: dict[str, str] = {word: MEASURE_WORDS[word] for word in THRESHOLD_SPELLINGS}
"""Each threshold spelling to the column it names (:data:`MEASURE_WORDS`).

.. versionadded:: 6.0.0
"""
_THRESHOLD_ALTERNATION = "|".join(sorted((re.escape(w) for w in THRESHOLD_WORDS), key=len, reverse=True))
# Every "N+ <stat>" pair, in order: "20+ points", "36-plus points", "30 or
# more rebounds". The "+" (or "plus" / "or more") is required: without it
# "top 10 rebound leaders" would read as a line and a ranking question that
# answers today would start refusing. Two or more of them are lines on the
# same game ("20+ point 5+ assist games", #139), which the relation narrows
# by together; one alone is the threshold the shape's own line is read as.
THRESHOLD_PAIR = re.compile(rf"\b(\d{{1,3}})[\s-]*(?:\+|plus|or\s+more)[\s-]*({_THRESHOLD_ALTERNATION})\b", re.IGNORECASE)
"""A line at or above a number with its stat word, the plus required.

.. versionadded:: 6.0.0
"""
# The same spellings with the "+" optional - a line stated as a bare number
# ("30 pt games", "15 reb"), read only under the readers whose shape is a
# line (a count, a record, a streak, a high: ``point.THRESHOLD_ASKS``),
# where a bare "30 pt games" is a line and not a ranking. Built from the one
# list, so "30 pt games" reads the 30 the way "30+ pt games" does. A "3
# point" or "3 pt" names the shot, not a line of three
# (:func:`threshold_pairs` leaves it out).
THRESHOLD = re.compile(rf"\b(\d{{1,3}})[\s-]*(?:\+|plus|or\s+more)?[\s-]*({_THRESHOLD_ALTERNATION})\b", re.IGNORECASE)
"""A line on a stat, the plus optional - the subject's, or a companion's
inside his phrase (``subject._condition_role`` reads it through this too).

.. versionadded:: 6.0.0
"""
# "anthony edwards log with at least 50 points": the floor said in words before
# the number - a line stated outright, as "50+ points" is, where a bare "50
# points" beside a log can as well name one game ("harden 61 points").
AT_LEAST_PAIR = re.compile(rf"\b(?:at\s+least|no[t]?\s+(?:fewer|less)\s+than|min(?:imum)?(?:\s+of)?)\s+(\d{{1,3}})[\s-]*({_THRESHOLD_ALTERNATION})\b", re.IGNORECASE)
"""A line at or above a number said as "at least N stat" or "min N stat".

.. versionadded:: 6.0.0

.. versionchanged:: 6.0.0
   "min"/"minimum" before the number states the floor as "at least" does
   ("centers min 2 threes v bos gamelog", Phase 5, step 2).

.. versionchanged:: 7.0.0
   "no fewer than" and "no less than" state the floor as "at least" does
   (ISSUES.md #580).
"""
# A line the words set on the games themselves - "games with 2 threes", "2
# threes in games he played", "30 point games" - which a reader of a player's
# games narrows by, where a bare "61 points" alone can as well name one game
# (ISSUES.md #357). Read right before the pair and right
# after it.
LINE_ON_GAMES_BEFORE = re.compile(r"\bgames?\s+(?:with|where\s+(?:he|she)\s+(?:had|has|made|makes|scored|scores|hit|hits))\s+$", re.IGNORECASE)
"""The words that set the line right after them on the games ("games
with").

.. versionadded:: 6.0.0
"""
LINE_ON_GAMES_AFTER = re.compile(r"[\s-]*(?:(?:in|from)\s+(?:the\s+|his\s+|her\s+)?)?games?\b", re.IGNORECASE)
"""The words that set the line right before them on the games ("in
games", "games"), matched where the line ends.

.. versionadded:: 6.0.0
"""
# A number after a scoring verb is a line on points, stat word or not:
# "celtics record when jayson tatum scores 30" read no threshold, and was
# refused as a question about a team named Jayson Tatum. Not where a stat
# word follows the number ("scored 30 points" is THRESHOLD's; "scored 3
# threes" is not points), nor a rate ("scores 30 a game" is an average, not
# a line), a percentage, a decimal or a year.
SCORED = re.compile(
    r"\bscor(?:e|es|ed|ing)\s+(\d{1,3})(?![\d.,%])(?:\s*\+|[\s-]*plus\b|\s+or\s+more\b)?"
    r"(?![\s-]*(?:%|percent\b|a\s+game\b|a\s+night\b|per\s+game\b|on\s+average\b|ppg\b|" + "|".join(sorted((re.escape(w) + r"\b" for w in MEASURE_WORDS), key=len, reverse=True)) + r"))",
    re.IGNORECASE,
)
"""A line on points stated by a scoring verb and a bare number.

.. versionadded:: 6.0.0
"""
GIVEN_UP_LINE_LEAD = re.compile(r"\b(?:allow(?:ed|s|ing)?|gave\s+up|give[sn]?\s+up|giving\s+up|conced(?:e|ed|es|ing)|opponents?|opp)\s+$", re.IGNORECASE)
"""The words that make the line right after them a line on the OPPONENTS'
figure - a figure given up ("allowing 100+ points", "when they gave up 120
points", "allow less than 100 points") or the opponents' own ("when
opponents score 120+") - searched over the words before the line
(:func:`~association.query.line.read_lines`, ISSUES.md #426).

.. versionadded:: 6.0.0
"""

# A comparison BELOW a number. No slot ever said "under", so without this
# "games with under 14 FTA" reached the count as 14 and was answered as 14
# or MORE - the inverse question. The words after the number are kept: they
# name the stat (the model's own `stat` beside them is the nearest one it
# knows: "fta" arrived as freeThrowsMade), and ``lines.measure_filters``
# refuses a word it cannot map. The words kept after the number stop at a
# connective or the next comparison, so "under 14 fta in his whole career"
# carries "under 14 fta" and "less than 15 fga and with less than 35 minutes"
# is two lines, not one - and at a word that starts the span or the season
# type ("this", "last", "since", "including", "excluding"): "less than 35
# minutes including the playoffs" carried "including the" as the stat's
# words, so the line read with the playoffs was no longer the line read
# without them (decision D25's offered wording, F149).

SCORED_BEFORE = re.compile(r"\bscor(?:e|es|ed|ing)\s+\Z", re.IGNORECASE)
"""A scoring verb right before a below or above phrase that names no stat
("score below 10"): the line is on points. Searched over the question up
to the phrase.

.. versionadded:: 7.0.0
"""
BELOW = re.compile(
    r"\b(?:under|(?<!no\s)(?<!not\s)fewer\s+than|(?<!no\s)(?<!not\s)less\s+than|below|at\s+most|no[t]?\s+more\s+than|max(?:imum)?(?:\s+of)?(?!\s+3[\s-]*(?:pointers?|pt\b|point(?!s))))\s+\d+%?(?:\s+(?!(?:and|or|with|in|for|vs|against|on|at|under|fewer|less|below|no|over|more|this|last|since|including|excluding)\b)[a-z][a-z-]*){0,3}"
    r"|\b\d+\+?\s*(?:minutes|mins?)\s+or\s+less\b"
    # "10 or fewer turnovers", "12 or less fga" (ISSUES.md #325): at or
    # under the number, the stat after the words that say so.
    r"|\b\d+\s+or\s+(?:fewer|less)\s+(?!(?:and|or|with|in|for|vs|against|on|at|games?|minutes|mins?)\b)[a-z][a-z-]*(?:\s+(?!(?:and|or|with|in|for|vs|against|on|at|under|games?|this|last|since|including|excluding)\b)[a-z][a-z-]*){0,2}"
    # "10 points or fewer", "10 rebounds or less" (ISSUES.md #580): the
    # words that keep it at or under the number stand AFTER its stat. Not a
    # count of games, seasons or times ("10 games or less").
    r"|\b\d+\s+(?!(?:and|or|with|in|for|vs|against|on|at|games?|seasons?|years?|times|days)\b)[a-z][a-z-]*(?:\s+(?!(?:and|or|with|in|for|vs|against|on|at|under|games?|this|last|since|including|excluding)\b)[a-z][a-z-]*){0,2}?\s+or\s+(?:fewer|less|under|below)\b",
    re.IGNORECASE,
)
"""A line a game is kept under, as worded.

.. versionadded:: 6.0.0

.. versionchanged:: 7.0.0
   Reads the words that keep a line at or under its number after its stat
   ("10 points or fewer"), a "maximum (of) N" and "not more than" lead, and
   no longer reads the "fewer than" of "no fewer than" as a ceiling
   (ISSUES.md #580).
"""
# A comparison AT OR ABOVE a number, on minutes: "with 25 minutes", "20+
# mins", "30 minutes or more", "when playing 20 or more minutes" - read out
# of the situation words (where "paul reed gamelog with 25 minutes"
# refused) into a line the relation applies. Deliberately only minutes:
# "30+ points" is the threshold grammar's, and the readers of a line
# already carry it. Not the "35 minutes" inside "less than 35 minutes",
# which is BELOW's. "N or more minutes" (ISSUES.md #374) is read with the
# "or more" between the number and the word, so "Victor wembanyama stats
# when playing 20 or more minutes" keeps the games he played 20. "over N
# minutes" and "more than N minutes" are a line kept OVER the number
# (:data:`OVER_LEADS`), the lead word read with it. Not a number after "per"
# (a rate, PER_MINUTES) or "last"/"final" ("the last 5 minutes of a game"),
# which is no floor (ISSUES.md #388).
ABOVE = re.compile(
    r"\b(?:(?:with|playing)\s+)?(?:(?:at\s+least|over|(?<!no\s)(?<!not\s)more\s+than)\s+|(?<!than\s)(?<!under\s)(?<!below\s)(?<!per\s)(?<!last\s)(?<!final\s))"
    r"\d+(?:\+|\s+or\s+more)?\s*(?:minutes|mins?)\b(?!\s+or\s+less)(?:\s+(?:or\s+more|played))?",
    re.IGNORECASE,
)
"""A line of minutes a game is kept at or over, as worded.

.. versionadded:: 6.0.0

.. versionchanged:: 6.0.0
   Reads "N or more minutes", the lead "playing" ("when playing 20 or
   more minutes", ISSUES.md #374) and a line kept over the number ("over
   26 minutes", "more than 26 minutes").
"""
# A line kept OVER a number, or AT it, on any box-score stat, stated by its
# lead (ISSUES.md #371): "more than 40 points", "above 9 rebounds", "over 25
# field goal attempts", "exactly 25 field goal attempts" - the mirror of
# BELOW, whose words after the number are kept the same way (a stat
# ``lines.measure_column`` reads, or a percentage the relation refuses by
# name). Minutes are ABOVE's ("over 26 minutes"). Not a count of games,
# seasons or years ("over 10 games"), not an average ("over 25 ppg",
# "averaged over 25 points" - a season's line, not a game's), and not a
# number glued to its lead ("over1346").
LINE_OVER_OR_AT = re.compile(
    r"(?<!averaged\s)(?<!average\s)(?<!averages\s)(?<!averaging\s)"
    r"\b(?:(?<!no\s)(?<!not\s)more\s+than|over|above|greater\s+than|exactly)\s+\d+%?"
    r"(?!\s*(?:minutes|mins?|games?|seasons?|years?|times|days|ppg|rpg|apg|spg|bpg|mpg|a\s+game|per\s+game)\b)"
    r"(?:\s+(?!(?:and|or|with|in|for|vs|against|on|at|under|fewer|less|below|no|over|more|per|a|this|last|since|including|excluding)\b)[a-z][a-z%-]*){1,3}",
    re.IGNORECASE,
)
"""A line a game is kept over or at, on a stat, as worded.

.. versionadded:: 6.0.0
"""
# A line at or over a number stated outright on any box-score stat - "15+
# fga", "13+ free throw attempts", "at least 15 fga", "15 or more field
# goal attempts" (ISSUES.md #357) - where THRESHOLD_PAIR and AT_LEAST_PAIR
# read only the threshold spellings: a stated line, read as LINE_OVER_OR_AT's
# are. A threshold spelling inside one stays the pair's (``line.read_lines``).
LINE_AT_LEAST = re.compile(
    r"\b(?:(?:at\s+least|no[t]?\s+(?:fewer|less)\s+than)\s+\d{1,3}|\d{1,3}\s*(?:\+|\s+plus\b|\s+or\s+more\b))"
    r"(?!\s*(?:minutes|mins?|games?|seasons?|years?|times|days|ppg|rpg|apg|spg|bpg|mpg|a\s+game|per\s+game)\b)"
    r"(?:\s+(?!(?:and|or|with|in|for|vs|against|on|at|under|fewer|less|below|no|over|more|per|a|this|last|since|including|excluding)\b)[a-z][a-z%-]*){1,3}",
    re.IGNORECASE,
)
"""A line a game is kept at or over, stated outright on any stat, as worded.

.. versionadded:: 6.0.0
"""
# "games with FGA = 25": a stat set equal to a number, its words before it.
EQUALS_LINE = re.compile(r"\b([a-z][a-z%-]*(?:\s+[a-z][a-z%-]*){0,2})\s*=\s*(\d{1,3})\b", re.IGNORECASE)
"""A line a game is kept at, stated as "stat = N".

.. versionadded:: 6.0.0
"""
EXACT_LEADS: tuple[str, ...] = ("exactly",)
"""The leads of a stated line that keep a game AT its number ("exactly 25
field goal attempts"); :data:`OVER_LEADS` keep it over.

.. versionadded:: 6.0.0
"""
# A line's words that name a percentage ("40 field goal percentage", "fg%
# under 40"): no game's box score holds one, so the relation refuses it by
# name rather than reading "field goal" as the makes.
PERCENTAGE_WORDS = re.compile(r"%|\bper\s*cent|\bpct\b|\bpercentage\b", re.IGNORECASE)
"""The words of a line that name a percentage.

.. versionadded:: 6.0.0
"""
# A line on a player's SEASON figure - an average, a career total - rather
# than a game's (ISSUES.md #390): "averaged 30 ppg", "average 25+", "18
# points per game", "> 5 apg", "10000 points ... in career". The season
# ranking orders every qualified player and keeps none over a line, so a
# question stating one is refused by name rather than answered with the
# whole ranking. Not "average 3rd quarter points" (an ordinal), "average
# 3-point distance" (a shot), a number glued to a word, or a year ("since
# 2019 assists per game" is a season and a stat); a bare "N ppg" only after
# a comparison or "with" ("> 5 apg"), since "August 1 ppg" is a day.
SEASON_LINE = re.compile(
    r"\baverag\w*\s+(?:a\s+)?(?:(?:over|more\s+than|at\s+least|above|under|less\s+than|fewer\s+than|a\s+minimum\s+of)\s+)?\d{1,3}(?:\.\d+)?\+?(?![\w.-])(?:\s*(?:ppg|rpg|apg|spg|bpg|mpg|points?|pts|rebounds?|assists?|steals?|blocks?|threes)\b(?:\s+(?:per|a)\s+game\b)?)?"
    r"|(?:\b(?:with|over|under|above|below|at\s+least)|[<>]=?)\s*(?:a\s+)?\d{1,3}(?:\.\d+)?\+?\s*(?:ppg|rpg|apg|spg|bpg|mpg)\b"
    r"|\b\d{1,3}(?:\.\d+)?\+?\s*(?:points?|pts|rebounds?|assists?|steals?|blocks?|threes|3-pointers)\s+(?:per|a)\s+game\b"
    r"|\b(?!(?:19|20)\d\d\b)\d{4,}\s+(?:points|rebounds|assists|steals|blocks)\b",
    re.IGNORECASE,
)
"""A line on a player's season average or career total, as worded.

.. versionadded:: 6.0.0
"""
# The words a season line's stat is named by (ISSUES.md #390): a box-score
# word (:data:`MEASURE_WORDS`) or a per-game abbreviation, each to the
# season line's measure.
SEASON_LINE_PER_GAME_WORDS: dict[str, str] = {"ppg": "points", "rpg": "rebounds", "apg": "assists", "spg": "steals", "bpg": "blocks", "mpg": "minutes", "topg": "turnovers"}
"""Each per-game abbreviation to the measure it averages.

.. versionadded:: 6.0.0
"""
PER_GAME_STAT_WORD = re.compile(r"\b(?:" + "|".join(SEASON_LINE_PER_GAME_WORDS) + r")\b", re.IGNORECASE)
"""A per-game abbreviation as a word ("ppg", "rpg"), which names its stat
among several a line or a log is asked by ("westbrook ppg, rpg apg for the
lakers", ISSUES.md #540) - read into the list of named stats
(``measure.stats_named``), never as the measure of a question naming one
stat, where the model's key stands as it did.

.. versionadded:: 7.0.0
"""
SUM_PART_WORDS: dict[str, str] = {
    **dict.fromkeys(("points", "point", "pts", "pt", "ppg"), "points"),
    **dict.fromkeys(("rebounds", "rebound", "rebs", "reb", "rpg", "boards"), "rebounds"),
    **dict.fromkeys(("assists", "assist", "asts", "ast", "apg"), "assists"),
}
"""The words a sum of counting stats is written in ("pts+reb+ast"), each to
the stat it names (ISSUES.md #540).

.. versionadded:: 7.0.0
"""
SUM_PART = re.compile(r"\b(?:" + "|".join(sorted(SUM_PART_WORDS, key=len, reverse=True)) + r")\b", re.IGNORECASE)
"""One stat word a sum adds.

.. versionadded:: 7.0.0
"""
_SUM_TERM = r"(?:" + "|".join(sorted(SUM_PART_WORDS, key=len, reverse=True)) + r")"
STAT_SUM = re.compile(
    rf"\b{_SUM_TERM}(?:\s*(?:\+|\bplus\b)\s*{_SUM_TERM}\b)+"
    rf"|\b{_SUM_TERM}(?:\s*(?:,|&|\band\b)\s*{_SUM_TERM}\b)+\s+combined\b",
    re.IGNORECASE,
)
"""Counting stats added up: joined by "+" or "plus" ("points + rebounds +
assists", "assists+rebounds"), or listed and said "combined" - the sum a
log shows per game (``measure.sum_named``, ISSUES.md #540), never the
stats apart.

.. versionadded:: 7.0.0
"""
_SEASON_STAT = r"(?:ppg|rpg|apg|spg|bpg|mpg|topg|points?|pts|rebounds?|rebs?|boards|assists?|asts?|steals?|stls?|blocks?|blks?|threes|3s|turnovers?|minutes|mins)"
_SEASON_LEAD = r"(?P<lead>over|more\s+than|above|at\s+least|a\s+minimum\s+of|under|less\s+than|fewer\s+than|below)"
# A season line read into a typed ``Line`` (``per="season"`` or ``"total"``):
# "averaged 30 ppg", "average 25+", "averaged under 10 points", "averaged a
# minimum of 20 points per game" (an average, its stat optional - the
# ranking's own where none is named); "> 5 apg", "with 25 ppg" (a per-game
# abbreviation after a comparison or "with" - "August 1 ppg" is a day);
# "18 points per game", "less than 4 rebounds per game" (a stat per game);
# "10000 points" (a total no game holds, never a year); and after any of
# them, "N stat" lines continuing it ("average 16 points 10 rebounds",
# "average 18 ppg 3.5 assists").
SEASON_LINE_AVERAGE = re.compile(
    rf"\baverag\w*\s+(?:a\s+)?(?:{_SEASON_LEAD}\s+)?(?P<n>\d{{1,3}}(?:\.\d+)?)(?P<plus>\+)?(?![\w.-])(?:\s*(?P<stat>{_SEASON_STAT})\b(?:\s+(?:per|a)\s+game\b)?)?",
    re.IGNORECASE,
)
"""A season average stated after "average(d)", as worded.

.. versionadded:: 6.0.0
"""
SEASON_LINE_PER_GAME = re.compile(
    rf"(?:(?:\b(?:{_SEASON_LEAD.replace('(?P<lead>', '(?P<lead>with|')}))|(?P<sign>[<>]=?))\s*(?:a\s+)?(?P<n>\d{{1,3}}(?:\.\d+)?)(?P<plus>\+)?\s*(?P<stat>ppg|rpg|apg|spg|bpg|mpg|topg)\b"
    rf"|(?:\b{_SEASON_LEAD.replace('lead', 'lead2')}\s+)?\b(?P<n2>\d{{1,3}}(?:\.\d+)?)(?P<plus2>\+)?\s*(?P<stat2>{_SEASON_STAT})\s+(?:per|a)\s+game\b",
    re.IGNORECASE,
)
"""A season average stated per game, as worded.

.. versionadded:: 6.0.0
"""
SEASON_LINE_TOTAL = re.compile(r"\b(?!(?:19|20)\d\d\b)(?P<n>\d{4,})\+?\s+(?P<stat>points|rebounds|assists|steals|blocks)\b", re.IGNORECASE)
"""A total over the span no game holds ("10000 points"), as worded.

.. versionadded:: 6.0.0
"""
# A season named by its line (ISSUES.md #391): "25 point seasons" - a
# season averaging that many; never "3 point", the shot - and "seasons with 2000 points" - a season's
# total, a year-like number included, since "seasons with" names a figure.
SEASON_LINE_SEASON_NOUN = re.compile(
    r"\b(?!3[\s-]*(?:points?|pts?)\b)(?P<n>\d{1,3}(?:\.\d+)?)(?P<plus>\+)?[\s-]*(?P<stat>points?|pts?|rebounds?|rebs?|assists?|asts?|steals?|blocks?)\s+seasons?\b", re.IGNORECASE
)
"""A season named by the average it held ("25 point seasons"), as worded.

.. versionadded:: 6.0.0
"""
SEASON_LINE_SEASONS_WITH = re.compile(r"\bseasons?\s+with\s+(?:a\s+)?(?:at\s+least\s+)?(?P<n>\d{3,4})(?P<plus>\+)?\s+(?P<stat>points|rebounds|assists|steals|blocks)\b", re.IGNORECASE)
"""A season named by the total it held ("seasons with 2000 points"), as
worded.

.. versionadded:: 6.0.0
"""
# A percentage beside a season line ("and shot 54% or better"): a season
# figure the season line's columns do not keep players past yet, refused by
# name rather than dropped.
SEASON_LINE_PERCENT = re.compile(r"\b(?:shot\s+|shooting\s+)?\d{1,3}(?:\.\d+)?\s*%(?:\s+or\s+(?:better|more|higher))?", re.IGNORECASE)
"""A percentage stated beside a season line, as worded.

.. versionadded:: 6.0.0
"""
SEASON_LINE_NEXT = re.compile(rf"\s*,?\s*(?:and\s+)?(?P<n>\d{{1,3}}(?:\.\d+)?)(?P<plus>\+)?\s*(?P<stat>{_SEASON_STAT})\b(?:\s+(?:per|a)\s+game\b)?", re.IGNORECASE)
"""A season line continuing the one before it ("16 points 10 rebounds").

.. versionadded:: 6.0.0
"""
# A count of a player's SEASONS over a line (ISSUES.md #391): "most seasons
# averaging 30 ppg", "most 25 point seasons", "most seasons with 2000
# points", "most seasons with a per of 30", "most 60 win seasons". A count
# reads games; nothing counts season lines yet.
SEASONS_COUNTED = re.compile(
    r"\bmost\s+(?:\w+\s+){0,2}seasons?\b.{0,40}?(?:\b\d+(?:\.\d+)?\+?\s*(?:or\s+more\s+)?(?:ppg|rpg|apg|spg|bpg|points?|pts|rebounds?|assists?|steals?|blocks?|wins?)\b(?:\s+(?:per|a)\s+game\b)?|\bof\s+\d+)"
    r"|\bmost\s+(?:\w+\s+){0,2}\d+\+?[\s-]*(?:points?|pts?|rebounds?|assists?|wins?)\s+seasons?\b",
    re.IGNORECASE,
)
"""A count of a player's seasons over a line, as worded.

.. versionadded:: 6.0.0
"""
# The number and the words after it in a below/above phrase; the leading
# words ("under", "at most", "with") say which way the line faces, and an
# "or more" between the number and its words ("20 or more minutes") is the
# number's, as a plus is.
MEASURE_PHRASE = re.compile(r"^(?P<lead>.*?)\b(?P<n>\d+)\+?%?\s*(?:or\s+more\s+|plus\s+)?(?P<words>.*)$")
"""A below/above phrase split into its lead, its number and its stat words.

.. versionadded:: 6.0.0
"""
OVER_LEADS: tuple[str, ...] = ("over", "more than", "above", "greater than")
"""The leads of an above phrase that read as over, not at or over ("when
playing over 26 minutes", "more than 40 points", "above 9 rebounds"); every
other phrase of :data:`ABOVE` ("with 25 minutes", "at least 25 minutes",
"20 or more minutes") reads as at or over.

.. versionadded:: 6.0.0

.. versionchanged:: 6.0.0
   "above" and "greater than", the leads :data:`LINE_OVER_OR_AT` reads.
"""
OR_FEWER = re.compile(r"or\s+(?:fewer|less)\s+", re.IGNORECASE)
"""The words after a line's number that keep it at or under the number
("10 or fewer turnovers"; ISSUES.md #325).

.. versionadded:: 6.0.0
"""
OR_FEWER_AFTER = re.compile(r"\s+or\s+(?:fewer|less|under|below)\b", re.IGNORECASE)
"""The words after a line's STAT that keep it at or under the number ("10
points or fewer", "10 rebounds or less"; ISSUES.md #580).

.. versionadded:: 7.0.0
"""
OR_MORE_AFTER = re.compile(r"\s+or\s+(?:more|above|better|over|higher|greater)\b", re.IGNORECASE)
"""The words after a line's stat that keep it at or over the number ("10
points or more", "20 rebounds or better"; ISSUES.md #580): the line is
stated as "10+ points" is.

.. versionadded:: 7.0.0
"""
AT_MOST_LEADS: tuple[str, ...] = ("at most", "no more than", "not more than", "max")
"""The leads of a below phrase that read as "at or under" ("at most 5
turnovers", "a maximum of 10 rebounds", "max 5 points"); every other
lead of :data:`BELOW` ("under", "fewer than", "less than", "below") reads
as under.

.. versionadded:: 6.0.0

.. versionchanged:: 7.0.0
   "not more than" and "max"/"maximum" (ISSUES.md #580).
"""
# "Fouling out" is six personal fouls - an NBA rule, not something a 3B
# knows. The model got the shape right (a count) and emitted stat "fouls
# committed" and threshold 1; the count refused, and the question then
# hung for 95 seconds. One rule, in one place: the line is fouls >= 6.
FOULED_OUT = re.compile(r"\bfoul(?:ed|s|ing)?\s+out\b", re.IGNORECASE)
"""Fouling out, by its words.

.. versionadded:: 6.0.0
"""
FOUL_OUT_THRESHOLD = 6
"""The fouls that foul a player out: the line :data:`FOULED_OUT` names.

.. versionadded:: 6.0.0
"""
# "td3" is a triple-double, and the model reads its "3" as a shot value:
# "luka td3s home" came back as `other` with stat threePointFieldGoalsMade
# and shot_value 3 (yardstick-v2 F098), and before that as his points per
# game at home.
TRIPLE_DOUBLE_ABBREVIATION = re.compile(r"\btd3s?\b", re.IGNORECASE)
"""The "td3" spelling of a triple-double.

.. versionadded:: 6.0.0
"""
# A player's wins: the games his team won with him playing, a yes/no of each
# game (the catalog's ``wins``). "most wins by player nba 2010s" ranks the
# players by them, as "most triple doubles since 2020" ranks by triple-doubles
# (ISSUES.md #440); the players' ranking was refused for want of a stat.
PLAYER_WINS = re.compile(r"\bwins\b|\bgames\s+won\b", re.IGNORECASE)
"""A player's wins, by the words a ranking of players is asked by.

.. versionadded:: 7.0.0
"""
# A result word - a win or a loss - as a whole word: on a player's line or his
# history by season it names his games won or lost, which neither reads
# ("Westbrook wins per season" answered his points, rebounds and assists by
# season, ISSUES.md #440), so it is the ``unread_stat`` cause.
RESULT_WORD = re.compile(r"wins?|won|loss(?:es)?|lost", re.IGNORECASE)
"""A win or a loss, as one word (read whole, ``fullmatch``).

.. versionadded:: 7.0.0
"""
# A player's games won or lost: "how many playoff games has embiid won" is
# his team's record in the games he played, with no line at all.
GAMES_WON = re.compile(r"\bgames\b.{0,20}\b(won|lost|wins?|los[es]+)\b", re.IGNORECASE)
"""Games won or lost, by their words, the result word in the group.

.. versionadded:: 6.0.0
"""
WHEN_REACHES = re.compile(
    r"\bwhen\s+(?:[a-z][\w'.-]*\s+){1,3}?(?:scores?|scored|has|had|gets?|got|puts?\s+up|drops?|dropped|grabs?|grabbed|dishes|dished|records?|recorded|makes?|made|hits?)\b",
    re.IGNORECASE,
)
"""A "<team> when <player> reaches N" clause: "when <someone> scores/has/gets".

.. versionadded:: 6.0.0
"""
# A line in one quarter or half, conditioning which games count: the number
# as a word ("one three", "a three"), and the singular a line's words take
# after "one" - the columns the period's line rebuilds (MEASURE_WORDS holds
# the plurals and the abbreviations).
CONDITION_NUMBERS: dict[str, int] = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
"""A period line's number as a word.

.. versionadded:: 6.0.0
"""
CONDITION_STAT_WORDS: dict[str, str] = {
    "three": "threePointFieldGoalsMade",
    "3": "threePointFieldGoalsMade",
    "three pointer": "threePointFieldGoalsMade",
    "3 pointer": "threePointFieldGoalsMade",
    "3-pointer": "threePointFieldGoalsMade",
    "three-pointer": "threePointFieldGoalsMade",
    "triple": "threePointFieldGoalsMade",
    "point": "points",
    "rebound": "rebounds",
    "board": "rebounds",
    "assist": "assists",
    "steal": "steals",
    "block": "blocks",
    "turnover": "turnovers",
    "foul": "fouls",
    "free throw": "freeThrowsMade",
    "field goal": "fieldGoalsMade",
    "basket": "fieldGoalsMade",
    "shot": "fieldGoalsMade",
}
"""A period line's stat in the singular, to the column the period's line rebuilds.

.. versionadded:: 6.0.0
"""

# --- The companions: who stands beside the subject -------------------------------------

# The words that end a teammate's name in "without X this season" and the
# like. The question words are here for the same reason the prepositions
# are: each can follow a name, and none of them is one - without them
# "without Tatum and how many wins" reads "how many wins" as a second
# teammate and refuses a question that has an answer. The absence words end
# one too: without them "with draymond green out" reads "draymond green
# out" as the name, and asks whether Bo or Travis Outlaw was meant ("hurt" is not
# one: it is Matt Hurt's name).
NAME_STOPWORDS: frozenset[str] = frozenset(
    "this last in on since during for vs vs. versus against at when while game games single season seasons record stats stat playing played plays from over the a an any his her their "
    "including excluding playoff playoffs postseason "
    "how what who whose why many much did does do is are was were has have had than to of by not no "
    "out injured sidelined resting rested rests sitting sits sat missing misses missed absent inactive dnp "
    "doesn't didn't don't isn't wasn't aren't weren't doesnt didnt dont isnt wasnt arent werent".split()  # codespell:ignore doesnt,didnt,isnt,wasnt,arent,werent - typed without the apostrophe
)
"""The words no companion's name holds.

.. versionadded:: 6.0.0
"""
# What a phrase naming a player says about one who sat the games out: "with
# Embiid out", "when Tatum is injured", "when Embiid doesn't play", "in games
# Brown missed". One list, a regex fragment with no groups of its own, read
# for the names it follows (ABSENT_NAMED) and by the subject reading for the
# role (CONDITION_ABSENT), so the two cannot disagree about who sat.
ABSENCE_WORDS = (
    r"(?:out|injured|sidelined|inactive|absent|missing|dnp|rest(?:s|ed|ing)|sits?(?:\s+out)?|sitting(?:\s+out)?|sat(?:\s+out)?|miss(?:es|ed)"
    r"|(?:does|do|did)\s*n[o']?t\s+play|(?:is|are|was|were)\s*n[o']?t\s+playing|not\s+playing)"
)
"""The words that say a player sat the games out - a fragment, no groups.

.. versionadded:: 6.0.0
"""
# "with Embiid out", "when Tatum and Brown are injured", "in games Brown
# missed": a player named before an absence word sat those games out - the
# same teammates "without" names, written the other way round. The grammar's
# rules read only that the question HAS this phrase (it is what makes a record a
# with/without split); WHO it names is the subject reading's. The names are
# runs of words that are no stop word, so the absence word must follow them
# directly - "with Embiid playing and Maxey out" names nobody absent rather
# than Embiid - and a pronoun names nobody ("when he is out" is the
# subject's own absence).
_NAME_WORD = r"(?!(?:" + "|".join(sorted((re.escape(w) for w in NAME_STOPWORDS), key=len, reverse=True)) + r"|he|she|they|him|them|it|we|you)(?![A-Za-z.'\-]))[A-Za-z][A-Za-z.'\-]*"
ABSENT_NAMED = re.compile(
    rf"\b(?:with|when|while|in\s+(?:the\s+)?games?(?:\s+(?:that|where|in\s+which))?)\s+(?:both\s+)?({_NAME_WORD}(?:[\s,&+]+{_NAME_WORD}){{0,8}})\s+(?:(?:is|are|was|were)\s+)?{ABSENCE_WORDS}(?![A-Za-z])",
    re.IGNORECASE,
)
"""A player named before an absence word.

.. versionadded:: 6.0.0
"""
# A companion's phrase: what follows "without" / "with" / "when" / "while",
# up to the next scoping word. Loose on purpose - the names it holds are
# still checked against the players the question names. "excluding" is
# "without" reworded and "featuring" is "with"; a question word ends the
# phrase, so a fronted "Without Kevin Durant, what is Steph Curry's record"
# names Durant alone, not Curry with him. "with and without Tatum" is the
# split over Tatum, read from its "without": the "with" names nobody.
COMPANION = re.compile(
    r"\b(without|excluding|with(?!\s+(?:and|or)\s+without\b)|featuring|when|while)\s+"
    r"((?:(?!\b(?:vs\.?|versus|against|in|for|this|last|the|what|who|how|which|where)\b)[\w'.,+-]+\s*){1,9})",
    re.IGNORECASE,
)
"""A companion phrase: the keyword, and the words after it a name is read from.

.. versionadded:: 6.0.0
"""
COMPANION_CLAUSE_BREAK = re.compile(r"\b(?:when|while|and)\s+$", re.IGNORECASE)
"""A clause break right before a companion's name inside his phrase - the
words before it are another clause, whose line is not his: "when they
score 120 points when embiid starts", "when they score 120 and tatum
plays" (ISSUES.md #246); "when 30 points from embiid" has none, and the
line is his.

.. versionadded:: 6.0.0
"""
COMPARED_WITH = re.compile(r"\b(?:compare|compared|comparing|contrast|contrasted|contrasting)\b[^,;?]{0,40}?\bwith\b", re.IGNORECASE)
"""A "with" that follows a compare verb closely ("compare luka with sga")
joins the two subjects; it is not a companion phrase (ISSUES.md #233).

.. versionadded:: 6.0.0
"""
# "in games Embiid started", "in the games Brown missed": the role stated
# after the games it narrows, with no "when" or "with" before the name -
# "maxey points in games embiid started" compared the two players, since
# nothing read Embiid as anything but a second subject. The name (one to
# three words) must be followed directly by what he did in those games -
# started, came off, played, scored or had a line, sat out - so "in games
# against Boston" and "in games he started" (the subject's own) name no
# companion here.
COMPANION_STOP = r"vs\.?|versus|against|in|for|this|last|the|what|who|how|which|where|with|without|when|while"
"""The words that end a companion phrase - a fragment.

.. versionadded:: 6.0.0
"""
COMPANION_IN_GAMES = re.compile(
    r"\b(in\s+(?:the\s+)?games?(?:\s+(?:that|where|in\s+which))?)\s+"
    rf"((?:(?!\b(?:{COMPANION_STOP}|he|she|they|his|her|their)\b)[\w'.-]+\s+){{1,3}}"
    rf"(?:start(?:s|ed)?|(?:comes?|came)\s+off|play(?:s|ed)?|scor(?:e|es|ed)|had|has|got|{ABSENCE_WORDS})(?![A-Za-z])"
    rf"(?:\s+(?!(?:{COMPANION_STOP})\b)[\w'.,+-]+){{0,4}})",
    re.IGNORECASE,
)
"""A companion named after the games his role narrows: "in games X started".

.. versionadded:: 6.0.0
"""
# A player after a versus word is on the OTHER side of the subject's games -
# a condition ("most points by curry vs lebron"), never a
# second subject - wherever the words ask for the subject's games.
VERSUS_PHRASE = re.compile(rf"\b(vs\.?|versus|against|v\.?)\s+((?:(?!\b(?:{COMPANION_STOP})\b)[\w'.,+-]+\s*){{1,9}})", re.IGNORECASE)
"""The words after a versus word, a name on the other side is read from.

.. versionadded:: 6.0.0
"""
# What a companion phrase says the player DID in the games asked about: a
# start, the bench ("off" alone too: the phrase stops at "the", a stop word,
# so "with tatum off the bench" reaches the role reader as "tatum off"), an
# absence (the absence words, and "hurt", which the name reader cannot end
# a name at - it is Matt Hurt's - and a role reader, which never cuts a
# name, can take).
# "when mitchell robinson has 4 fta": a companion's line stated by "has",
# "had" or "got" and a box-score word the threshold spellings do not hold
# (an abbreviation: "fta", "3pm", "oreb") - read as his line, where no line
# was read and the team's record fell back to the with/without split
# (ISSUES.md #340). The column is MEASURE_WORDS', the one definition of what
# a question calls a box-score column.
# An absence that leads the name: "james harden stats with no paul george" is
# the games George sat, where "with" alone read him as playing (ISSUES.md
# #482). Read over a "with" phrase's words, from their start.
COMPANION_NONE = re.compile(r"^\s*(?:no|zero)\b", re.IGNORECASE)
"""An absence word before a companion's name ("with no X").

.. versionadded:: 7.0.0
"""
CONDITION_HAS_LINE = re.compile(
    r"\b(?:has|had|have|gets?|got|records?|recorded|posts?|posted)\s+(\d{1,3})(?:\s*\+|[\s-]*plus\b|\s+or\s+more\b)?\s*("
    + "|".join(sorted((re.escape(w) for w in MEASURE_WORDS), key=len, reverse=True))
    + r")\b",
    re.IGNORECASE,
)
"""A companion's line after "has N", on any box-score word.

.. versionadded:: 6.0.0
"""
CONDITION_STARTED = re.compile(r"\bstart(?:s|ed|ing)?\b|\bin the starting lineup\b", re.IGNORECASE)
"""A start, by its words.

.. versionadded:: 6.0.0
"""
CONDITION_BENCH = re.compile(r"\bbench\b|\boff\b|\bas a reserve\b", re.IGNORECASE)
"""The bench, by its words.

.. versionadded:: 6.0.0
"""
CONDITION_ABSENT = re.compile(rf"\b(?:{ABSENCE_WORDS}|hurt)(?![A-Za-z])", re.IGNORECASE)
"""An absence, by its words (:data:`ABSENCE_WORDS`, and "hurt").

.. versionadded:: 6.0.0
"""
NAME_PIECES = re.compile(r"[^\s,&+]+|[,&+]")
"""A companion phrase's words and joiners, one piece each.

.. versionadded:: 6.0.0
"""
NAME_SHAPED = re.compile(r"[A-Za-z][A-Za-z.'\-]*")
"""A piece shaped like a word of a name.

.. versionadded:: 6.0.0
"""
# "but" joins two clauses as "and" does: "lakers record when AD plays but
# lebron doesn't" read "but lebron" as no name and the split answered the
# games both played (ISSUES.md #483, measured by lane p6-homographs).
NAME_JOINERS: frozenset[str] = frozenset({"and", "or", "nor", "but", "&", "+", ","})
"""The joiners between two names in one phrase.

.. versionadded:: 6.0.0

.. versionchanged:: 7.0.0
   "but" is one (ISSUES.md #483).
"""


#: The word that makes the number right after it a ranking's count ("top 20
#: rebound leaders"), which no line is read from.
_RANKED_COUNT_LEAD = re.compile(r"\b(?:top|bottom)[\s-]*$", re.IGNORECASE)


def threshold_pairs(text: str) -> list[re.Match[str]]:
    """Every line :data:`THRESHOLD` reads in ``text``, in order, that is a
    line and not a shot type - "3 point" and "3 pt" name the shot, not three
    points, as "2 point" and "2pt" do - nor a ranking's count ("top 20
    rebound leaders"), and holds a number of one or more.

    .. versionchanged:: 6.0.0
       "2 point"/"2pt" and a number after "top" are no line (Phase 5,
       step 2).

    .. versionadded:: 6.0.0
    """
    found: list[re.Match[str]] = []
    for match in THRESHOLD.finditer(text):
        number = int(match.group(1))
        word = match.group(2).casefold()
        if number == 3 and word.startswith(("point", "pt")):
            continue
        # "2pt percentage", "2-point shooting", "2 point attempts": the shot,
        # as "3 pt" is - a line of two points is "2 points".
        if number == 2 and word in ("point", "pt"):
            continue
        # "top 20 rebound leaders": the ranking's count, never a line.
        if _RANKED_COUNT_LEAD.search(text, 0, match.start()) is not None:
            continue
        if number >= 1:
            found.append(match)
    return found


def scored_threshold(text: str) -> re.Match[str] | None:
    """The line a scoring verb states with no stat word after it ("scores
    30", "scored 40+"), which is points (:data:`SCORED`), holding a number
    of one or more - or None. A reader of it reads it only where the text
    states no line WITH its stat word (:func:`threshold_pairs`), which wins.

    .. versionadded:: 6.0.0
    """
    match = SCORED.search(text)
    return match if match is not None and int(match.group(1)) >= 1 else None


# --- The measure: what a question asks about ------------------------------------------------
#
# Every pattern the measure's writers read by, each with its reason; the one
# tagger reads them (``query/measure.py``).

MEASURE_GRAMMAR: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern, re.IGNORECASE), key)
    for pattern, key in (
        # (the words, the measure as typed) - first match wins; the netpoints family before its parts.
        (
            r"\b(defensive|def|defense)\b.{0,20}\b(net ?po?i?nts?|netpts)\b.{0,30}\b(per 100|/ ?100|adjusted|per possession)\b|\b(net ?po?i?nts?"
            r"|netpts)\b.{0,20}\b(defensive|def|defense)\b.{0,30}\b(per 100|/ ?100|adjusted|per possession)\b"
            r"|\badjusted\b.{0,12}\bdefensive\b.{0,12}\b(net ?po?i?nts?|netpts)\b|\bdefensive\b.{0,12}\b(netpts|net ?po?i?nts?)\s*/\s*100\b",
            "netpoints_defense_per_100",
        ),
        (
            r"\b(offensive|off|offense)\b.{0,20}\b(net ?po?i?nts?|netpts)\b.{0,30}\b(per 100|/ ?100|adjusted|per possession)\b|\b(net ?po?i?nts?"
            r"|netpts)\b.{0,20}\b(offensive|off|offense)\b.{0,30}\b(per 100|/ ?100|adjusted|per possession)\b"
            r"|\badjusted\b.{0,12}\boffensive\b.{0,12}\b(net ?po?i?nts?|netpts)\b",
            "netpoints_offense_per_100",
        ),
        (r"\b(defensive|def|defense)\b.{0,20}\b(net ?po?i?nts?|netpts)\b|\b(net ?po?i?nts?|netpts)\b.{0,20}\b(defensive|def|defense)\b", "netpoints_defense"),
        (r"\b(offensive|off|offense)\b.{0,20}\b(net ?po?i?nts?|netpts)\b|\b(net ?po?i?nts?|netpts)\b.{0,20}\b(offensive|off|offense)\b", "netpoints_offense"),
        (r"\b(net ?po?i?nts?|netpts)\b.{0,30}\b(per 100|/ ?100|adjusted|per possession)\b|\badjusted\b.{0,12}\b(net ?po?i?nts?|netpts)\b", "netpoints_per_100"),
        (r"\b(net ?po?i?nts?|netpts)\b", "netpoints"),
        (r"\bpoints? differential\b|\bpoint diff\b|\bdifferential\b", "points_differential"),
        (r"\bplus[ /-]?minus\b|\+/-", "plus_minus"),
        (r"\bts ?%|\btrue shooting\b", "ts_pct"),
        (r"\befg\b|\beffective field goal", "efg_pct"),
        (r"\busage\b|\busg\b", "usage_pct"),
        (r"\bgame score\b", "game_score"),
        (r"\btriple[ -]?doubles?\b|\btd3s?\b|\btds\b", "triple_double"),
        (r"\bdouble[ -]?doubles?\b|\bdd\b", "double_double"),
        # "%" is not a word character, so it takes no \b: "who had the highest
        # 3pt % this season" read as 3-pointers made while it did.
        # "percent" spelled out is the percentage too ("highest single season
        # 3pt percent" ranked 3-pointers made, "fg percent" read nothing).
        (r"\b(3|three)[ -]?(pt|point|pointer)s?\b.{0,12}(\bpercent(age)?\b|\bpct\b|%)|\b3p%|\b3pt%", "threePointFieldGoalPct"),
        (r"\b(2|two)[ -]?(pt|point|pointer)s?\b.{0,12}(\bpercent(age)?\b|\bpct\b|%)|\b2p%|\b2pt%", "twoPointFieldGoalPct"),
        (r"\bfg ?%|\bfg (percent(age)?|pct)\b|\bfield goal (percent(age)?|pct)\b", "fieldGoalPct"),
        (r"\bft ?%|\bft (percent(age)?|pct)\b|\bfree throw (percent(age)?|pct)\b", "freeThrowPct"),
        # What a team gives up is the opponent's line, never its own: "rebounds
        # allowed per team" read as the teams' own rebounds and was answered with
        # them, best first. Points allowed is a team metric; the rest name a key
        # no reader ranks, which refuses rather than answering the team's own.
        (r"\b(points?|pts)\b.{0,12}\b(allowed|given up|conceded)\b|\b(allowed|gave up|conceded)\b.{0,12}\b(points?|pts)\b|\bopponents?'? (points|ppg)\b", "points allowed"),
        (r"\b(rebounds?|boards)\b.{0,12}\b(allowed|given up|conceded)\b|\b(allowed|gave up|conceded)\b.{0,12}\b(rebounds?|boards)\b", "rebounds allowed"),
        (r"\bassists?\b.{0,12}\b(allowed|given up|conceded)\b", "assists allowed"),
        (r"\b(threes|3'?s|(3|three)[ -]?(pt|point|pointer)s?)\b.{0,12}\b(allowed|given up|conceded)\b", "threes allowed"),
        (r"\bsteals?\b.{0,12}\b(allowed|given up|conceded)\b", "steals allowed"),
        (r"\bblocks?\b.{0,12}\b(allowed|given up|conceded)\b", "blocks allowed"),
        (r"\bturnovers?\b.{0,12}\b(forced|caused)\b|\bforced\b.{0,12}\bturnovers?\b", "turnovers forced"),
        (r"\b(fgm|field goals?)\b.{0,12}\b(allowed|given up|conceded)\b", "field goals allowed"),
        (r"\b(ftm|free throws?)\b.{0,12}\b(allowed|given up|conceded)\b", "free throws allowed"),
        # "3's" (and the curly apostrophe, folded before the grammar reads) is "3s": threes
        # made (ISSUES.md #270, where it was unread and the points line answered).
        (r"\b3's\b", "threePointFieldGoalsMade"),
        # A three is its own column: "3 point stats", "three points made" and
        # "3-point average" are threes made (a percentage is read above), never
        # the "point" in them read as points.
        # Both asked for: the made line already says "585 of 1,727", and no
        # per-game line reads the attempted column alone.
        (r"(?=.*\b(3|three)[ -]?(pt|point|pointer)s?\b)(?=.*\b(attempts?|attempted|tries|3pa)\b)(?=.*\b(made|makes|mad|hit)\b)", "threePointFieldGoalsMade"),
        (r"\b(3|three)[ -]?(pt|point|pointer)s?\b.{0,12}\b(attempts?|attempted|tries)\b|\b3pa\b", "threePointFieldGoalsAttempted"),
        (r"\b(3|three)[ -]?(pt|point|pointer)s?\b(?!.{0,20}\b(distance|range|shots?)\b)", "threePointFieldGoalsMade"),
        (r"\bscorers?\b|\bscores\b|\bscoring\b", "points"),
    )
)
"""The measure grammar: the stat a question names in its own words, read
before the normalizer's key so a phrase the closed vocabulary holds never
depends on the model - the NetPoints family above all (the 3B misses most
of it), then the derived rates and the words :data:`MEASURE_WORDS` does
not hold. Each key is a measure as typed, which the catalog resolves
(``measure.key_of``).

.. versionadded:: 6.0.0
"""

MEASURE_ORDINARY_WORDS: frozenset[str] = frozenset({"to", "min"})
"""Abbreviations in :data:`MEASURE_WORDS` that are also ordinary words
("compared to other teams" is no turnover count): read only where the
question writes them in capitals ("TO", "MIN").

.. versionadded:: 6.0.0
"""

MEASURE_WORD_SPLIT = re.compile(r"[^a-z0-9%/+]+")
"""What splits a casefolded question into the words :data:`MEASURE_WORDS`
is matched on - every character but a letter, a digit, "%", "/" and "+".

.. versionadded:: 6.0.0
"""

MEASURE_WORD_AT: dict[str, re.Pattern[str]] = {word: re.compile("(?<![a-z0-9%/+])" + re.escape(word) + "(?![a-z0-9%/+])") for word in MEASURE_WORDS}
"""Each box-score word with the pattern that finds it whole in the casefolded
question - where the measure tagger's claim of it starts and ends.

.. versionadded:: 6.0.0
"""

MEASURE_TOKEN = re.compile(r"[A-Za-z0-9%/+]+")
"""One token of the question as typed, capitals kept - how an abbreviation
that is also an ordinary word ("TO", "MIN") is told from the word.

.. versionadded:: 6.0.0
"""

# The words a question uses when it is actually asking about one stat, as
# opposed to asking who is better. Loose on purpose, and safe because of
# where it is used: a word it misses widens a comparison or a team's line
# to the whole line, which still holds the stat asked about; a word it
# matches too eagerly leaves the model's key where it was. It is read
# beyond the comparison - a quarter's line and its ranking, a team's line,
# a streak - and there a word it misses DOES move a number: "vj edgecombe
# 2nd half plus minus" would lose its stat and answer his second-half
# points. Plus-minus is a stat the question
# names, and reads as one; a stat word added here is a number kept.
STAT_WORDS = re.compile(
    r"\b(points?|scor\w*|pts?|rebound\w*|boards|reb|assist\w*|passing|dimes|ast|steal\w*|stl|block\w*|blk|"
    r"turnover\w*|giveaways?|fouls?|minutes?|mins?|shoot\w*|shots?|three\w*|3pt|3-point\w*|field goals?|free throws?|"
    r"percentage|efficien\w*|usage|double-doubles?|triple-doubles?|td3s?|ppg|rpg|apg|spg|bpg|fg|ft|3p|ts|efg|plus[ /-]?minus)\b|\+/-",
    re.IGNORECASE,
)
"""Whether the question asked about a particular stat at all - the test
the model's required key is dropped by where the words name none.

.. versionadded:: 6.0.0
"""

TEAM_STAT_WORDS = re.compile(r"\b(?:pace|ratings?|offen\w*|defen\w*|net|possessions?|record|wins?|losses)\b", re.IGNORECASE)  # codespell:ignore offen - a regex stem
"""A team's own measure named beside :data:`STAT_WORDS`' box-score words:
pace, a rating, possessions, the record.

.. versionadded:: 6.0.0
"""

# Rate stats the prompt never lists as a player `stat`, so the model reaches
# for the nearest one it knows. Measured: "kevin durant true shooting
# percentage career" came back as stat='threePointFieldGoalPct' and was
# answered with his 3-point percentage - a different stat, fluently. Named in
# the question, the stat is read from it; a reader that has no such stat
# then refuses.
ADVANCED_STAT_WORDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("ts_pct", re.compile(r"\btrue[- ]shooting\b|\bts\s?%|\bts\s+pct\b", re.IGNORECASE)),
    ("efg_pct", re.compile(r"\beffective\s+(?:field\s+goal|fg)\b|\befg\b", re.IGNORECASE)),
    ("usage_pct", re.compile(r"\busage\b", re.IGNORECASE)),
)
"""``(key, pattern)`` - a computed rate named in the words, read over the
model's key on the readers that look one up.

.. versionadded:: 6.0.0
"""

# Hollinger's single-game composite (ISSUES.md #114). Anchored to the
# two-word phrase and not to "score" alone, because "score" alone means
# points everywhere else in basketball - "pacers score", "what was the score
# of the game" would be hijacked into a Game Score ranking. The trailing \b
# keeps "per game scored on fridays" out. Verified against the 261-question
# StatMuse feed corpus: the phrase appears in exactly one question.
GAME_SCORE = re.compile(r"\bgame\s*scores?\b", re.IGNORECASE)
"""Game score, by its two-word name.

.. versionadded:: 6.0.0
"""

GAMES_PLAYED = re.compile(r"\bgames?\s+played\b|\bgp\b", re.IGNORECASE)
"""Games played, named: what a ranking of players orders them by where the
words name it and no other measure - "most games played by a player denver
nuggets" ranked the Nuggets by points per game (ISSUES.md #408). Read on a
ranking of players alone (``point.measure_under``): a player's own "games
played" is his line, which says his games.

.. versionadded:: 6.0.0
"""

# Two-point field-goal percentage (ISSUES.md #114): "2pt", "2-pt", "2 point",
# "two point" and "2p", each read against percentage/pct/% (optionally with
# "field goal(s)" between) - and nothing shorter, so "3 point percentage"
# and a plain "field goal percentage" are never swept in, and "20 point" (a
# threshold) fails the same way - the "0" sits where "pt"/"point" must start.
TWO_POINT_PCT = re.compile(r"\b(?:2[- ]?pts?|2p|2[- ]?points?|two[- ]?points?)\b(?:\s+field\s*goals?)?\s*(?:%|pct\.?|percent(?:age)?)\b", re.IGNORECASE)
"""A 2-point percentage, named.

.. versionadded:: 6.0.0
"""

# A ranking of shot distance (ISSUES.md #114): no metric ranks it, and none is
# planned. "who lead the league in avg 3 point distance" arrived with the
# nearest real metric the model knew and answered a 3-point PERCENTAGE.
SHOT_DISTANCE_RANKED = re.compile(r"\bshot\s+distance\b|\b(?:3|three)[- ]?points?\s+distance\b|\bdistance\s+for\s+(?:3|three)[- ]?points?\b", re.IGNORECASE)
"""Shot distance named as a thing to rank by.

.. versionadded:: 6.0.0
"""

ATTEMPTED = re.compile(r"\battempt(?:ed|s)?\b|\bfga\b|\b3pa\b|\bfta\b|\bshots?\s+taken\b", re.IGNORECASE)
"""The attempts named beside a shot ("who attempted the most three pointers"
filed the made column).

.. versionadded:: 6.0.0
"""

# "mad" too: "show embiid's 3pt attempts and 3pts mad for his career" asks
# for both, which the made line reports ("585 of 1,727").
MADE = re.compile(r"\b(?:made|mad|makes?|hit|hits)\b", re.IGNORECASE)
"""The makes named beside a shot - with the attempts, both are asked for and the made line answers.

.. versionadded:: 6.0.0
"""

# Which shots a distance or a chart is about, from the question's own words:
# "avg 3pt shot distance" reads its 3 here. Exactly one value named counts;
# "twos and threes" is neither. "3 point shots" is read whole: its "shots"
# is what makes the words a kind of shot rather than a stat (MEASURE_GRAMMAR's
# three-point rule stands aside before it), so the shots' value claims it.
SHOT_VALUE_WORDS: tuple[tuple[int, re.Pattern[str]], ...] = (
    (3, re.compile(r"\b(?:3|three)[- ]?(?:pt|pts|point(?:er)?s?)(?:\s+shots?)?\b|\bthrees\b|\b3s\b", re.IGNORECASE)),
    (2, re.compile(r"\b(?:2|two)[- ]?(?:pt|pts|point(?:er)?s?)(?:\s+shots?)?\b|\btwos\b", re.IGNORECASE)),
    (1, re.compile(r"\bfree[- ]throws?\b|\bfts?\b", re.IGNORECASE)),
)
"""``(value, pattern)`` - a shot value named.

.. versionadded:: 6.0.0
"""

# The side of the ball a fingerprint or a NetPoints rating asked for,
# matched whole so "offensive" and "defensive" count but a player named
# Offenberg would not.
SIDE_WORDS: dict[str, re.Pattern[str]] = {
    "offense": re.compile(r"\boffens(?:e|ive)\b", re.IGNORECASE),
    "defense": re.compile(r"\bdefens(?:e|ive)\b", re.IGNORECASE),
}
"""The side words, by side.

.. versionadded:: 6.0.0
"""

# A NetPoints rate asked for by any of its names. In this data the only
# adjusted form of NetPoints is the per-100-possessions rate, so "adjusted"
# has exactly one honest reading; "/ 90" is a rate nothing here holds, and
# refuses (#152).
RATE_WORDS = re.compile(r"\badjusted\b|\bper\s+(?:100\s+)?poss?ess?ions?\b|\bper\s+100\b|/\s*100\b", re.IGNORECASE)
"""A per-possession rate named.

.. versionadded:: 6.0.0
"""

# A rate per N minutes (ISSUES.md #388): "per 36 minutes", "per 36",
# "per36", "per minute" - a unit the measure reads (the ``rate`` cell), never a floor of
# minutes (ABOVE reads no number after "per"); not per 90 (PER_90's) nor
# per 100 (RATE_WORDS').
PER_MINUTES = re.compile(r"\bper[\s-]*(?!90\b)\d{2}\b(?:\s*(?:minutes|mins?)\b)?|\bper\s+(?:minute|min)\b", re.IGNORECASE)
"""A rate per a number of minutes named.

.. versionadded:: 6.0.0
"""
# The opponent's figure asked by "opp"/"opponent"/"opponents'" before the
# stat (ISSUES.md #409): "mavs opp fg percentage last 3 games" - the measure
# whose="opponent", as "allowed" after a team metric reads. Not before a
# word that is no stat ("opponents' bench players", "the opponent record"),
# and not where the words add or set two figures side by side ("fgm + opp
# fgm", "pts and opp pts"), which no one measure reads (OPPONENT_SUM).
OPPONENT_STAT = re.compile(r"\b(?:opp|opponents?'?|opponent's)\s+(?!(?:bench|players?|record|teams?|games?|in|at|on|by|of|this|last)\b)[a-z0-9%]", re.IGNORECASE)
"""The opponent's figure named before a stat.

.. versionadded:: 6.0.0
"""
# A measure's spelling that already says the figure is the opponent's
# ("points allowed", "opp points", "opponents' fg%"): a refusal naming the
# opponent's figure prints such a spelling as typed, and says "opponents'"
# before one that does not ("points", read the opponent's by "opp" before it
# or a verb after it - measure.spelled_whose).
OPPONENT_SPELLED = re.compile(r"\b(?:allowed|given\s+up|conceded|against|opp|opponents?'?|opponent's)(?!\w)", re.IGNORECASE)
"""A measure's spelling that names the opponent's figure.

.. versionadded:: 6.0.0
"""
# A team's figure given up, asked by the verb (ISSUES.md #348, #361): "how
# many points did the sixers allow", "which team gave up the most points",
# "which team allowed the most points per game" - the opponent's figure,
# wherever the verb stands (``point._measure_whose``, on a team's key).
GIVEN_UP_VERB = re.compile(r"\b(?:allow(?:ed|s|ing)?|gave\s+up|give[sn]?\s+up|giving\s+up|conced(?:e|ed|es|ing))\b", re.IGNORECASE)
"""A figure given up, named by the verb.

.. versionadded:: 6.0.0
"""
GIVEN_UP_KEYS: frozenset[str] = frozenset({"points", "rebounds", "assists", "steals", "blocks", "turnovers", "fouls", "fieldGoalsMade", "freeThrowsMade", "threePointFieldGoalsMade"})
"""The figures a team's readers read given up: the verb makes these the
opponent's ("how many rebounds did the celtics give up" is their
opponents' rebounds, ISSUES.md #425, where the team's own 46.4 per game
answered) - the box-score counts the team compiler sums from the
opponents' box rows, and points, a team metric.

.. versionadded:: 6.0.0
"""
OPPONENT_SUM = re.compile(r"\+|\bminus\b|\band\s+(?:opp|opponents?'?|opponent's)\b", re.IGNORECASE)
"""Two figures added or set side by side, the opponent's among them.

.. versionadded:: 6.0.0
"""
PER_90 = re.compile(r"\bper\s+90\b|/\s*90\b", re.IGNORECASE)
"""A per-90 rate named - a football unit, held in nothing here.

.. versionadded:: 6.0.0
"""

#: A team's season TOTAL asked for by "how many ... made/scored/have" or
#: "total", with no per-game word beside it (:data:`PER_GAME_WORDS`) - and
#: by the bare verb after "did" ("how many 3 pointers did the sixers make in
#: the 2001 playoffs", ISSUES.md #347): what a team did over a span is a
#: count. Not after "do"/"does" ("how many points do the celtics score"),
#: which asks what it does in a game.
TEAM_TOTAL = re.compile(
    r"\b(?P<lead>how\s+many)\b.{0,60}\b(?P<verb>made|scored|have|has|had|hit|grabbed|dished)\b|\b(?P<did_lead>how\s+many)\b.{0,60}\bdid\b.{0,40}\b(?P<did_verb>make|score|grab|dish)\b|\btotal\b",
    re.IGNORECASE,
)
"""A season total asked of a team's own stat. Its words are its named
groups (or "total" whole): what stands in a gap between them is no word it
read ("how many points has curry scored" reads "how many" and "scored").

.. versionadded:: 6.0.0
"""

SINGLE_SEASON_RANKED = re.compile(
    r"\b(?:(?:in|on|for|during|of)\s+(?:a|one|1|any)\s+)?single[- ]season\b|\b(?:in|for|during|of)\s+(?:a|one|1|any)\s+(?:(?:regular|playoffs?)[- ])?season\b", re.IGNORECASE
)
"""The best single season across years ("highest single season 3pt
percent", "most ppg ... in a single season", "most assists in a season"),
which a league-wide read refuses unless the words name the season
(``point._everyone_single_season``). "on a season" alone is no such phrase:
"nba players who averaged 20 ppg ... on a season" is a season line's
question (ISSUES.md #390).

.. versionadded:: 6.0.0"""

OWN_BEST_SEASON = re.compile(
    r"\bbest\s+(?:season|year)s?\b"
    # "tim duncan highest career ppg": his best average across his seasons
    # (ISSUES.md #544), which the log's "highest" listed as every game.
    r"|\b(?:highest|best|most|lowest|worst)\s+career\s+(?:ppg|rpg|apg|spg|bpg|mpg|averages?)\b"
    r"|\b(?:most|highest|best|fewest|lowest|worst)\b.{0,60}?(?:\b(?:in|for|during|of)\s+(?:a|one|1|any)\s+(?:single[- ])?(?:(?:regular|playoffs?)[- ]|post)?season\b|\bsingle[- ](?:post)?season\b)",
    re.IGNORECASE,
)
"""One player's best season across his career asked: "best season",
"best year", a superlative over "a (single) season" or "a single
postseason", or over his career's average ("highest career ppg") - which no reader takes, refused by name where no season is
named (``point._own_best_season_refused``, the ``own_best_season`` cause).

.. versionadded:: 7.0.0"""

SEASON_BY_SEASON = re.compile(r"\b(?:by|every|each|per)\s+(?:season|year)s?\b|\b(?:season|year)[- ]by[- ](?:season|year)\b", re.IGNORECASE)
"""A history asked season by season ("stats by season", "every season",
"per season", "year by year") - kept the history where no stat is named,
the whole line's (``grammar._line_and_record``, ISSUES.md #387).

.. versionadded:: 6.0.0"""

RANKED_PER_GAME = re.compile(r"\bper\s+game\b|\b(?:ppg|rpg|apg|spg|bpg)\b|\baverag\w*|\bavg\b", re.IGNORECASE)
"""A ranking of players asked per game - "per game", a per-game
abbreviation, "average(d)", "avg" - which reads the measure's per-game
figure over a career, where the bare name reads the career total
(``point.measure_under``).

.. versionadded:: 6.0.0"""

PER_GAME_WORDS = re.compile(r"\bper\s+game\b|\bppg\b|\brpg\b|\bapg\b|\baverages?\b|\bavg\b", re.IGNORECASE)
"""A per-game figure asked for outright.

.. versionadded:: 6.0.0
"""

# A team metric's word qualified as the OTHER side's: "rebounds allowed per
# team" is what a team gives up, and reading it as the alias `rebounds`
# answered the teams' own rebounds, best first (yardstick-v2 F101). Not
# "against": "rebounds against the knicks" is the team's own.
GIVEN_UP = re.compile(r"\s+(?:allowed|given\s+up|conceded)\b")
"""The words that make a measure the opponent's, after its name.

.. versionadded:: 6.0.0
"""

LOSING_STREAK = re.compile(r"\blos(?:ing|s|e)\s+streaks?\b|\bstraight\s+losses\b|\blosses\s+in\s+a\s+row\b|\bskid\b", re.IGNORECASE)
"""A run of losses, named.

.. versionadded:: 6.0.0
"""

# Columns asked for beside a ranking - "top 5 scorers with their rebounds and
# assists", "... and the team they play for" (yardstick-v2 F017).
FIELDS_AFTER = re.compile(r"\b(?:with|alongside|and|plus|including)\s+(?:their|his|the)\s+(?P<rest>.+)$", re.IGNORECASE)
"""The words after which a ranking names the columns to show beside it.

.. versionadded:: 6.0.0
"""

TEAM_FIELD_WORDS = re.compile(r"\bteams?\s+(?:they|he)\s+plays?(?:ed)?\s+for\b|\b(?:with|and|plus)\s+(?:the|their)\s+teams?\b|\btheir\s+current\s+teams?\b", re.IGNORECASE)
"""The words that ask a ranking to show each player's team beside him
("with the team they play for", F017) - read as the ``team`` column, and
set aside by the compiler's league-wide guard, which otherwise reads any
team word as a team's own question.

.. versionadded:: 6.0.0
"""

#: Words in the question for a measure the model may not have named - the
#: point reader's table, which moves a point by the words (a measure beyond
#: a reader's list, a boolean measure as a condition).
WORD_MEASURES: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern, re.IGNORECASE), name)
    for pattern, name in (
        (r"\bts ?%|\btrue shooting\b", "ts_pct"),
        (r"\befg\b|\beffective field goal", "efg_pct"),
        (r"\bplus[ /-]?minus\b|\+/-", "plusMinus"),
        (r"\bgame score\b", "game_score"),
        (r"\busage\b", "usage_pct"),
        (r"\btriple[ -]?doubles?\b|\btd3s?\b|\btds\b", "triple_double"),
        (r"\bdouble[ -]?doubles?\b|\bdd\b", "double_double"),
        (r"\bfg ?%|\bfg percentage\b|\bfield goal percentage\b", "fg_pct"),
        (r"\b3 ?pt ?%|\b3 point percentage\b|\bthree point percentage\b|\b3p%", "three_pct"),
        (r"\bft ?%|\bfree throw percentage\b", "ft_pct"),
        (r"\bpra\b|\bpts\+reb\+ast\b|points\+rebounds\+assists", "pra"),
        (r"\bfouled out\b|\bfoul(ed)? outs?\b", "fouled_out"),
    )
)
"""``(pattern, measure)`` - a phrase naming one of the compiler's measures directly.

.. versionadded:: 6.0.0
"""

#: A word in the question naming a team's own measure directly - the team
#: counterpart of :data:`WORD_MEASURES`, over the team compiler's game and
#: season measures rather than the player relation's columns.
TEAM_WORD_MEASURES: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern, re.IGNORECASE), name)
    for pattern, name in (
        (r"\bpoint(?:s)? differential\b|\bpoint diff\b|\bdifferential\b", "differential"),
        (r"\bpoints? allowed\b|\bopponent'?s? points\b", "points_allowed"),
        (r"\b(?:3|three)[- ]?point(?:er)?s?\b(?:.{0,10}\bmade\b)?", "threePointFieldGoalsMade"),
        (r"\btotal points\b|\bpoints scored\b|\bhow many points\b", "points"),
        (r"\brebounds\b", "rebounds"),
        (r"\bassists\b", "assists"),
        (r"\bsteals\b", "steals"),
        (r"\bblocks\b", "blocks"),
        (r"\bturnovers\b", "turnovers"),
    )
)
"""``(pattern, measure)`` - a phrase naming a team's game-level or season-total measure.

.. versionadded:: 6.0.0
"""

#: A word in the question naming what a "highest/biggest ... triple-double"
#: ranking of GAMES orders by - the plain box-score words
#: :data:`WORD_MEASURES` does not carry.
BOOLEAN_RANK_WORDS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern, re.IGNORECASE), name)
    for pattern, name in (
        (r"\bscoring\b|\bpoints?\b|\bpts\b", "points"),
        (r"\brebounds?\b|\bboards?\b", "rebounds"),
        (r"\bassists?\b", "assists"),
        (r"\bsteals?\b", "steals"),
        (r"\bblocks?\b", "blocks"),
    )
)
"""``(pattern, measure)`` - the measure a ranking of boolean games is ordered by.

.. versionadded:: 6.0.0
"""

# The words a question uses for a TEAM metric, by the metric's key - the
# team-season relation's vocabulary (``team_metrics.TEAM_METRICS``), read
# by the tagger as the longest alias the words hold; the catalog keys each
# alias to the measure it names (``measure.ALIASES``).
TEAM_METRIC_WORDS: dict[str, tuple[str, ...]] = {
    "record": ("record", "records", "wins", "win", "win pct", "win percentage", "winning percentage", "win percent", "win%", "win %", "standings", "win loss", "win loss record"),
    "losses": ("losses", "loss", "losing record"),
    "points": ("points", "point", "ppg", "points per game", "scoring", "points scored", "avg points"),
    "opponent_points": (
        "opponent points",
        "opponent points per game",
        "opponent ppg",
        "opp points",
        "opp ppg",
        "points allowed",
        "points allowed per game",
        "points against",
        "points given up",
    ),
    "point_differential": ("point differential", "differential", "point diff", "margin", "point margin", "scoring margin", "margin of victory", "plus minus"),
    "pace": ("pace", "pace factor", "possessions", "possessions per game"),
    "offensive_rating": ("offensive rating", "off rating", "ortg", "offensive efficiency", "offensive rtg"),
    "defensive_rating": ("defensive rating", "def rating", "drtg", "defensive efficiency", "defensive rtg", "defense", "defensive"),
    "net_rating": ("net rating", "net efficiency", "net rtg", "nrtg"),
    "field_goal_pct": ("field goal pct", "field goal percentage", "fg pct", "fg%", "fg percentage", "field goal %", "shooting percentage"),
    "three_point_pct": (
        "three point field goal pct",
        "three point field goal percentage",
        "three point pct",
        "three point percentage",
        "3pt pct",
        "3pt%",
        "3pt percentage",
        "3 point pct",
        "3 point percentage",
        "3p%",
        "3p pct",
        "three point shooting",
    ),
    "free_throw_pct": ("free throw pct", "free throw percentage", "ft pct", "ft%", "free throw %"),
    "true_shooting_pct": ("ts pct", "ts%", "true shooting", "true shooting pct", "true shooting percentage"),
    "effective_fg_pct": ("efg pct", "efg%", "efg", "effective field goal pct", "effective field goal percentage", "effective fg pct"),
    "rebounds": ("rebounds", "rebound", "rpg", "total rebounds", "rebounding", "boards", "avg rebounds"),
    "offensive_rebounds": ("offensive rebounds", "offensive rebound", "oreb", "offensive boards"),
    "defensive_rebounds": ("defensive rebounds", "defensive rebound", "dreb", "defensive boards"),
    "assists": ("assists", "assist", "apg", "dimes", "avg assists"),
    "turnovers": ("turnovers", "turnover", "tov", "giveaways", "total turnovers"),
    "steals": ("steals", "steal", "spg"),
    "blocks": ("blocks", "block", "bpg", "blocked shots"),
    "fouls": ("fouls", "foul", "personal fouls"),
    "three_pointers_made": (
        "three point field goals made",
        "threes",
        "threes made",
        "three pointers",
        "three pointers made",
        "3 pointers",
        "3 pointers made",
        "3pm",
        "3pt made",
        "made threes",
    ),
    "three_pointers_attempted": ("three point field goals attempted", "three point attempts", "threes attempted", "3 point attempts", "3pa", "3pt attempts"),
    "field_goals_made": ("field goals made", "field goals", "fgm"),
    "free_throws_made": ("free throws made", "free throws", "ftm"),
    "free_throws_attempted": ("free throws attempted", "free throw attempts", "fta"),
    "points_in_paint": ("points in the paint", "points in paint", "paint points"),
    "fast_break_points": ("fast break points", "fastbreak points", "fast break"),
}
"""Team metric key -> the words a question names it by.

.. versionadded:: 6.0.0
"""

STAT_ALIASES: dict[str, str] = {alias: key for key, aliases in TEAM_METRIC_WORDS.items() for alias in aliases}
"""Normalized slot text -> ``team_metrics.TEAM_METRICS`` key.

.. versionadded:: 6.0.0
"""

TEAM_METRIC_NAMED: tuple[tuple[str, re.Pattern[str]], ...] = tuple((alias, re.compile("(?<![a-z0-9])" + re.escape(alias) + "(?![a-z0-9])")) for alias in sorted(STAT_ALIASES, key=len, reverse=True))
"""Each team-metric alias with the pattern that finds it whole in the
casefolded question, longest alias first: the LONGEST alias the question
holds anywhere names the metric ("turnover percentage" beside "record"
reads turnovers) - the model invents team stats ("usage_pct_defense" for
"lowest defensive rating"), and the question says which one it meant.

.. versionadded:: 6.0.0
"""

CAMEL_CASE_BREAK = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
"""Where a camelCase key breaks into words (``threePointFieldGoalsMade``).

.. versionadded:: 6.0.0
"""

HOW_MANY_OF_A_STAT = re.compile(
    r"\bhow\s+many\s+(?:(?:total|career|regular[- ]season|playoff|postseason)\s+)?(?:points|rebounds|assists|steals|blocks|turnovers|fouls|minutes|threes|3-pointers|3s|"
    r"field\s+goals|free\s+throws|free\s+throw\s+attempts|field\s+goal\s+attempts|3-point\s+attempts|three\s+pointers)\b",
    re.IGNORECASE,
)
""""how many" right before a stat the season line holds ("how many free
throws", "how many career points"): a count of that stat, which an
inactive player's career answers - no guard on his career (decision D13,
``span._his_line_guard``).

.. versionadded:: 7.0.0
"""
HOW_MANY_GAMES = re.compile(r"\bhow\s+many\b", re.IGNORECASE)
"""A count asked outright ("how many") - beside a games key, a line's count of games rather than a log of one.

.. versionadded:: 6.0.0
"""

LOG_WORDS = re.compile(r"\b(?:game\s*logs?|gamelogs?|logs?)\b|\b(?:each|every|by)\s+game\b", re.IGNORECASE)
"""A game log asked for by name ("luka ft log" is his log, not his season average).

.. versionadded:: 6.0.0
"""

WORD = re.compile(r"[a-z]+")
"""A run of letters: the words a casefolded phrase is read as.

.. versionadded:: 6.0.0
"""


# --- The subject's own: who a question is about ---------------------------------------
#
# The words the subject reading reads WHO by - a position group, a team's
# word, a city or an abbreviation, a singular nickname, the versus and "for"
# phrases a team is read after, the grammar a dropped subject is read back
# from, and where a name ends - each with its reason beside it. Read by
# ONE reader, :func:`association.query.subject.read_subject` (and the
# helpers it calls), which claims the characters it read.

POSITION_WORDS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern, re.IGNORECASE), code)
    for pattern, code in (
        (r"\bcenters?\b", "C"),
        (r"\bpoint guards?\b", "PG"),
        (r"\bshooting guards?\b", "SG"),
        (r"\bpower forwards?\b", "PF"),
        (r"\bsmall forwards?\b", "SF"),
        (r"\bforwards?\b", "F"),
        (r"\bguards?\b", "G"),
    )
)
"""``(pattern, position group)`` - the words a position-group question uses,
in the order they are tried: the first that matches names the group, so
"shooting guard" is ``SG`` before it is ``G`` (the longer phrase is listed
first wherever two overlap).

.. versionadded:: 4.4.0

.. versionchanged:: 6.0.0
   In the lexicon, compiled (``reading.POSITIONS`` until Phase 3, step 2,
   as pattern strings; ``query/point.py`` and ``compose/move.py`` before).
"""

POSITION_GROUPS: frozenset[str] = frozenset(code for _pattern, code in POSITION_WORDS)
"""Every position group a subject's position words read as - ESPN's own
letters, each the key of the roster positions it reaches on the league's
read (``player_relation.POSITION_CODES``, which a test holds to it).

.. versionadded:: 6.0.0
"""

# A line's number the lines tagger typed, however it is stated: one
# character of it, for an ask.
_ANY_LINE_NUMBER = typed("line_plus", "line_number", "line_at_least")
LINE_NUMBER_NO_PLUS = rf"{typed('line_number', 'line_at_least')}+"
"""A fragment for a line's number the lines tagger read, stated with no
plus - where a grammar's row reads a bare number (``\\d+``).

.. versionadded:: 6.0.0
"""
# A line at or above a number, however it is written: "30+", "36-plus",
# "30 or more", "at least 2" (the paraphrases' spellings, parser-greenfield) -
# a fragment the child grammars below are built from, written out or as the
# lines tagger typed it.
N_PLUS = rf"(?:\d{{1,3}}[\s-]*(?:\+|plus\b|or more\b)|\bat least (?:\d{{1,3}}|{typed('line_at_least')}+)|{typed('line_plus')}+)"
"""A line at or above a number, as a fragment with no groups - written out,
or the number of a line the lines tagger read stated with a plus, or with
"at least" before it.

.. versionadded:: 6.0.0
"""

# The child shapes the question's own words assign, gated on the subject's
# kind (``subject._CHILD_GRAMMARS`` holds the table: which kinds and which
# parents each applies under, in precedence order). The words only, here.
#
# "per game" is an average, never one game: "the highest points per game
# average" is a season ranking. "single game" is one game with an article or
# without: "this season's single game with the most assists" and "most 3
# pointers made in single game 24-25" answered the season's leaders (ISSUES.md
# #260) - "single games", a plural, is not one.
CHILD_SINGLE_GAME_HIGH = ask(
    r"\bin (?:a|one) (?:single )?(?:game|match|contest|outing)\b|\bsingle[- ]game\b(?![- ]+(?:triple|double)[- ]?doubles?\b)|\bcareer[- ]high\b|\bhighest\b.{0,60}(?<!per )\bgame\b"
    # "his best scoring game", "luka highest scoring games vs bucks": the
    # best scoring game is the high by points, and the plural the highs
    # ranked - never his season line or his log by date. "single game triple doubles"
    # is a count of triple-doubles - every one is one game's - never a
    # single game's high of a yes/no measure (ISSUES.md #265). Only beside "scoring": "highest
    # win% games" is a ranking of players by a rate over games. "anthony
    # edwards highest scoring career" is his career's scoring high, which
    # the log's "highest" listed as every game of his career (ISSUES.md #544).
    r"|\b(?:best|highest)\s+scoring\s+(?:games?|career)\b"
    # "shai gilgeous-alexander highest assist games": his games ranked by
    # the stat the plural names (ISSUES.md #544), never his line - and not a
    # count or a rate the plural follows ("highest win% games", "the highest
    # number of 30+ point games").
    r"|\bhighest\s+(?:assist|rebound|steal|block|point|three)s?\s+games\b"
    # "top 5 games", "best 3 games", "top 10 rebounding games" and "best
    # game(s)": his games ranked by the measure, the highs - never the newest
    # games, which "steph curry top 5 games this season" listed (ISSUES.md
    # #445).
    r"|\b(?:top|best)\s+(?:\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:[a-z]+ing\s+)?games\b|\bbest\s+(?:[a-z]+ing\s+)?games?\b",
    re.IGNORECASE,
)
"""The words that name a single game's high.

.. versionadded:: 6.0.0
"""
CHILD_SHOT_DISTANCE = ask(r"\bhow far\b|\bdistance\b", re.IGNORECASE)
"""The words that name a shot distance.

.. versionadded:: 6.0.0
"""
CHILD_STREAK = ask(r"\bstreaks?\b|\bwin ?streak\b|\bstraight (?:games|wins|losses)\b|\bin a row\b|\bconsecutive\b", re.IGNORECASE)
"""The words that name a run of games.

.. versionadded:: 6.0.0
"""
CHILD_RECORD_WHEN_LINE = ask(
    rf"\brecord\b.*\b(?:when|with)\b.*{N_PLUS}|\brecord\b.*{N_PLUS}|\brecord\b.*\b(?:when|with)\b.*\b(?:scored|scores|had|has)\b.*(?:\d|{LINE_NUMBER_NO_PLUS})|{N_PLUS}\s*\w*.*\brecord\b"
    # A record when a line under a number held ("when committing 10 or
    # fewer turnovers", "with less than 12 turnovers": ISSUES.md #325), its
    # lead as the lines tagger typed it.
    rf"|\brecord\b.*\b(?:when|with)\b.*{typed('line_lead')}",
    re.IGNORECASE,
)
"""A record over a line: "record when he scored 30+".

.. versionadded:: 6.0.0
"""
# A player's games won or lost: his team's record in the games he played,
# which is record_when's read with no threshold ("how many playoff games has
# embiid won?").
CHILD_RECORD_WHEN_GAMES_WON = ask(r"\bhow many\b.{0,40}\bgames\b.{0,20}\b(?:won|lost|win|lose)\b", re.IGNORECASE)
"""A player's games won or lost, asked as a count.

.. versionadded:: 6.0.0
"""
CHILD_TIMES_COUNT = ask(rf"\bhow many (?:times|occasions)\b(?=.*{_ANY_LINE_NUMBER})", re.IGNORECASE)
""""how many times" before a line: how often the line was reached, a count
of its games - asked before a single game's high, whose "in a game" is then
the line's own ("how many times did player score 50 points in a game last
year" answered the league's single-game high with the "50" read by
nothing, ISSUES.md #592).

.. versionadded:: 7.0.0
"""
CHILD_THRESHOLD_COUNT = ask(
    rf"\b(?:how many|most|fewest)\b.*\b(?:games?|times)\b.*{N_PLUS}|\b(?:how many|most|fewest)\b.*{N_PLUS}.*\bgames?\b|\bhow many (?:times|occasions)\b"
    rf"|\bgames? (?:with|where|in which)\b.*{LINE_NUMBER_NO_PLUS}\s+(?:\w+|{typed('line_stat')}+)"
    # "40 point games", and the same with the season type or the venue
    # between the line and "games" ("how many 40 point playoff games does
    # kobe have", ISSUES.md #375: refused "no 2026 postseason numbers" as a
    # player's line over a defaulted season).
    # A playoff round there too ("how many 40 point finals games does kobe
    # have"): the count, whose round the planner refuses by name, where a
    # player's line would refuse the "40" as unread.
    rf"|{_ANY_LINE_NUMBER}+[\s-]*{typed('line_stat')}+[\s-]+(?:(?:playoffs?|postseason|post-season|regular[\s-]+season|home|road|away|(?:(?:nba|conference|conf)[\s-]+)?finals|semi[\s-]?finals|(?:first|second)[\s-]+round)[\s-]+)?games?\b"
    # The paraphrases' shapes (parser-greenfield, step b): "which games had 15 or more assists", "the highest number of
    # 30+ point games", "how many games did he score 30 points or more in".
    rf"|\b(?:which|what) games?\b.*{N_PLUS}|\bnumber of\b.*{N_PLUS}.*\bgames?\b|\bhow many\b.*\bgames?\b.*{LINE_NUMBER_NO_PLUS}\s+(?:\w+|{typed('line_stat')}+)\s+or more\b"
    # "how many games have players recorded 33 points, 13 rebounds, 10
    # assists, 2 blocks, and 2 steals" (ISSUES.md #290): a count of games
    # over bare lines, as "players with 33 point and 13 rebound ... games" is
    # - never a rebounds ranking with the five numbers unread.
    rf"|\bhow many\b.{{0,20}}\bgames?\b.*{LINE_NUMBER_NO_PLUS}\s+{typed('line_stat')}+"
    # "who scored 40 points the most times", "had 10 assists the most":
    # the line, then the most times it was reached - the players' count of
    # games over it (ISSUES.md #370: the scoring leaders answered, "40"
    # unread).
    rf"|{_ANY_LINE_NUMBER}+[\s-]*{typed('line_stat')}+\s+(?:the\s+)?most(?:\s+(?:times|often|games))?\b"
    # "30 point triple doubles": the games a yes/no measure holds over a
    # line, counted (ISSUES.md #437: three single games were listed).
    rf"|{_ANY_LINE_NUMBER}+[\s-]*{typed('line_stat')}+[\s-]+(?:triple|double)[\s-]?doubles?\b",
    re.IGNORECASE,
)
"""A count of games over a line.

.. versionadded:: 6.0.0
"""
CHILD_PLAYER_HISTORY = ask(
    rf"\b(?:over|for|in|during) the (?:past|last) {N_SEASONS}\b|\b(?:last|past) {N_SEASONS}\b|\b(?:by|per) (?:season|year)\b|\b(?:each|every) (?:season|year)\b"
    r"|\bseason[- ](?:by|over)[- ]season\b|\byear[- ](?:by|over)[- ]year\b|\bfrom (?:year|season) to (?:year|season)\b",
    re.IGNORECASE,
)
"""A player's line season by season.

.. versionadded:: 6.0.0
"""
CHILD_PLAYER_SPLITS = ask(r"\bsplits?\b|\bby month\b|\bhome and away\b|\bhome/away\b|\bhome vs\.? away\b|\bmonthly\b", re.IGNORECASE)
"""A player's splits.

.. versionadded:: 6.0.0
"""

# The thirty team nicknames, and the shorthand a question uses for some. Only to
# tell a team from a player among the names the model copied: "zach lavine vs
# nuggets" came back with the names ['Zach LaVine', 'Denver Nuggets'].
TEAM_NICKNAME = re.compile(
    r"\b(?:hawks|celtics|nets|hornets|bulls|cavaliers|cavs|mavericks|mavs|nuggets|pistons|warriors|rockets|pacers|clippers|lakers|"
    r"grizzlies|heat|bucks|timberwolves|wolves|pelicans|knicks|thunder|magic|76ers|sixers|suns|blazers|kings|spurs|raptors|jazz|wizards)\b",
    re.IGNORECASE,
)
"""A team's nickname (or its shorthand: "cavs", "mavs", "wolves", "sixers") as a whole word.

.. versionadded:: 6.0.0
"""

# A team named by its city or its abbreviation, which is how a question names
# one when it does not use the nickname: "mathurin v det", "sam hauser v mil",
# "pascal vs orlando". These are matched against the WHOLE name and never as a
# last word, and the distinction is load-bearing rather than fussy: three real
# players are surnamed Cleveland, Houston and Washington, so a last-word rule
# over cities turns PJ Washington and Allan Houston into teams. Measured
# against the warehouse, no player name equals a city or an abbreviation, and
# exactly one player name is a single word at all ("Nene"), which matches none
# of these.
#
# Two-letter forms are left out on purpose. ESPN's own table abbreviates four
# teams "no", "ny", "sa" and "gs", and "no" is an English word; questions use
# the three-letter forms, so those are what is listed.
#
# A near spelling is NOT matched, and that was measured rather than assumed.
# The feed misspells three teams among the model's names - "taptors",
# "warriners", "blakers" - and `difflib` at cutoff 0.8 reaches the right team
# for all three. It also reaches a team for **16 real player surnames**: Burks
# -> Bucks, Hawkins -> Hawks, Thornton -> Toronto, Gooden -> Golden, Wheat ->
# Heat, Houstan -> Houston, and ten more. Three queries is not worth sixteen,
# and the cutoff cannot separate them - "houstan"/"houston" and
# "taptors"/"raptors" are both one edit in seven characters, ratio 0.857.
TEAM_CITIES: frozenset[str] = frozenset(
    {
        "atlanta", "boston", "brooklyn", "charlotte", "chicago", "cleveland", "dallas", "denver", "detroit",
        "golden state", "houston", "indiana", "los angeles", "memphis", "miami", "milwaukee", "minnesota",
        "new orleans", "new york", "oklahoma city", "orlando", "philadelphia", "phoenix", "portland",
        "sacramento", "san antonio", "toronto", "utah", "washington",
    }
)  # fmt: skip
"""A team's city, matched as a whole name only.

.. versionadded:: 6.0.0
"""
TEAM_ABBREVIATIONS: frozenset[str] = frozenset(
    {
        "atl", "bkn", "bos", "cha", "chi", "cle", "dal", "den", "det", "gsw", "hou", "ind", "lac", "lal",
        "mem", "mia", "mil", "min", "nop", "nyk", "okc", "orl", "phi", "phx", "por", "sac", "sas", "tor",
        "uta", "wsh", "was",
    }
)  # fmt: skip
"""A team's three-letter abbreviation, matched as a whole name only.

.. versionadded:: 6.0.0
"""

# The subject of a single-game high or a count over a line, when the model
# drops it. Measured live: "most points curry scored in a game this season"
# came back with NO name, and the answer was the league's high - Bam
# Adebayo's - to a question about one man; "how many times has embiid fouled
# out?" came back with no name either, and the answer was the league's leader
# in 6+-foul games - Karl-Anthony Towns - to a question about Joel Embiid
# (#138). No name means "the league" on both shapes, and players_named_in
# cannot restore one: "curry" is six players and it refuses to guess.
#
# So the subject is read from the GRAMMAR rather than from a word list. A word
# scan cannot work here: "best" is Travis Best, "game" is Jaron Blossomgame,
# "high" is Haywood Highsmith and "single" is four players, so scanning would
# hijack "the highest scoring game by a player this year". A name before a
# scoring verb or "fouled out", or carrying a possessive, is a subject; the
# question words are excluded because "who scored the most" names nobody.
SUBJECT_WORDS: frozenset[str] = frozenset({"who", "what", "which", "that", "he", "she", "they", "it", "player", "anyone", "someone", "nobody", "team", "one", "the", "and", "any"})
"""The words a subject-of grammar never reads as a name: the question words and pronouns.

.. versionadded:: 6.0.0
"""
VERSUS_PLACEHOLDERS: frozenset[str] = frozenset({"team", "teams", "opponent", "opponents"})
"""Words after a versus word that stand for a team without naming one
("keon ellis highest ppg vs team", ISSUES.md #544): the opponent the
question needs and does not name, refused by the word
(``subject.versus_word_unread``) - never the player's games against
everybody.

.. versionadded:: 7.0.0
"""

NOT_A_SUBJECT: frozenset[str] = SUBJECT_WORDS | frozenset(
    {
        # A stat's own name sits before "10+ rebound games" in "the most 30+
        # point 10+ rebound games", where it is the first line's noun, not a
        # subject: read as one, "point" resolved to Sir'Dominic Pointer.
        "point", "points", "pt", "pts", "rebound", "rebounds", "reb", "rebs", "assist", "assists", "ast",
        "steal", "steals", "stl", "block", "blocks", "blk", "three", "threes", "double", "triple", "players",
        "has", "have", "having", "his", "her", "their", "its", "these", "those", "some", "many", "how", "much",
        "several", "few", "most", "all", "career", "season", "postseason", "playoff", "playoffs", "regular",
        "such", "no", "every", "each",
        # "highest scoring games of supersonics players": the high's own
        # words before "games of" are no name (read as one, "scoring" was
        # "No player found matching 'scoring'").
        "scoring",
        # Function words that can sit directly before a name and are not part
        # of it. These matter for the LEADING word SUBJECT_OF_HIGH captures:
        # "sixers record when maxey had 10+ rebounds" read "when maxey" as the
        # name. Rejecting them as a name in their own right is right too -
        # "with" is the word AGENTS.md records reading as Jeff Withey - and it
        # can only make the count grammars more conservative, which is the
        # safe direction for a guess about a person.
        "when", "while", "if", "with", "without", "vs", "versus", "against", "did", "does", "do", "was", "were",
        "is", "are", "for", "by", "from", "in", "on", "at", "to", "of", "after", "before", "during", "than",
        "then", "but", "or", "per",
        # "single game with the most assists" is one game, not a player named
        # Single: under "X games with" it read "single" as the subject of a
        # single-game high, and asked which Singleton was meant (#260).
        "single", "game", "games", "total", "least", "best", "worst", "highest", "lowest",
        # A period is never the one who scored in it: "display the first
        # quarter scores for the Sixers' most recent 10 games" read "first
        # quarter" as the player who scores, and the 76ers' quarter was
        # answered "No player found matching 'first quarter'".
        "quarter", "quarters", "qtr", "half", "halves", "period", "overtime",
    }
)  # fmt: skip
"""The words the subject-of grammars never read as a name or as its leading word.

Measured against the full routing corpus
(``~/association-research/statmuse-2026-09/feed_queries.txt``): the count
grammar matches exactly the two real cases it was written for and nothing
else - "last 10 games of scottie barnes" does not match because the word
before "games" is "10", and "bam adebayo career games in the month of march"
reads "career" as no name. Without the stat and function words, "bam
adebayo career games" would read "career" as the player and "how many 40+
points games does lebron james have" would read "many" - each a refusal
naming the wrong cause.

.. versionadded:: 6.0.0
"""
# The leading word is optional and captured, the way the count grammars below
# capture one, because a one-word subject is a clarifying question where the
# question wrote the name out: measured over all 261 corpus questions, three
# possessives ("kobe bryant's", "Jaden mcdaniel's", "steve adam's") gave a
# bare surname matching four players each, and "bryant" does not even include
# Kobe. Which word may lead is decided by the reader
# (``subject.subject_named_read``) against NOT_A_SUBJECT.
#
# "had"/"has" is a subject position too, and a bare one - SUBJECT_OF_HAVE
# requires a leading "does/did/has/have", so "sixers record when maxey had 10+
# rebounds" named nobody while the same question with "scored" answered. It is
# deliberately NOT in the alternation: the words there are all scoring verbs
# and a possessive, where "had" is ordinary enough that it is only a subject
# position when a threshold follows it, which is what the lookahead asserts.
SUBJECT_OF_HIGH = ask(
    r"\b(?:([A-Za-z][A-Za-z.'\-]*)\s+)?([A-Za-z][A-Za-z.'\-]{2,})"
    rf"(?:'s\b|\s+(?:scored|scores|score|dropped|put\s+up|hung|shot|foul(?:ed|s|ing)?\s+out)|\s+ha[ds]\s+(?=\d|{_ANY_LINE_NUMBER}))",
    re.IGNORECASE,
)
"""A name before a scoring verb, "fouled out" or "had <N>", or with a possessive.

.. versionadded:: 6.0.0
"""
# None of SUBJECT_OF_HIGH covers a count over a line named with no verb at all
# (#148): "jamal murray games with 2 threes including playoffs" fell through
# unrestored, the same shape as "Sga games with under 14 fta in his whole
# career", and (by number instead of "with") a form like "murray 30 point
# games" - none of which puts a scoring verb or a possessive anywhere near the
# name. So a second grammar is tried after the first, anchored on "games"
# itself: a name directly before "games with"/"games of", or before "<N>[+]
# <stat> games", with ONE more word before it for a first name ("jamal murray
# games with" reaches Jamal where a bare "murray" is five players). Kept apart
# from SUBJECT_OF_HIGH: a shared pattern let a trailing possessive ("murray's
# games of...") be swallowed whole into the captured word before the "games
# of" alternative applied.
SUBJECT_OF_COUNT = ask(
    r"\b(?:([A-Za-z][A-Za-z.'\-]*)\s+)?([A-Za-z][A-Za-z.'\-]{2,})\s+(?:"
    r"games?\s+with\b"
    r"|games?\s+of\b"
    # The rules read it over their text, where a line's NUMBER stands typed
    # and its stat stays words (line.LinesNamed.numbered): the stat is read
    # here by its words.
    rf"|(?:\d+\+?|{_ANY_LINE_NUMBER}+)\s*[- ]?\s*(?:point|pt|rebound|reb|assist|ast|steal|stl|block|blk|three)s?\s+games?\b"
    # "bam adebayo career games in the month of march" (yardstick-v2 F096):
    # the model dropped Bam, and none of the shapes above follows a name
    # with "career games".
    r"|career\s+games?\b"
    r")",
    re.IGNORECASE,
)
"""A name before "games with", "games of", "<N> <stat> games" or "career games".

.. versionadded:: 6.0.0
"""
# "how many 40+ point games does lebron james have": the subject sits between
# an auxiliary and "have", nowhere near the count. The model dropped LeBron
# from exactly this question (#148's shape, in a third grammar).
SUBJECT_OF_HAVE = ask(r"\b(?:does|did|has|have)\s+(?:([A-Za-z][A-Za-z.'\-]*)\s+)?([A-Za-z][A-Za-z.'\-]{2,})\s+(?:have|had|got|gotten|recorded|posted)\b", re.IGNORECASE)
"""A name between an auxiliary and "have"/"had".

.. versionadded:: 6.0.0
"""

# A name the model hands back that is no name at all: what it files among the
# names once nothing in its prompt shows a count or a ranking with none (the
# 5.0.0 prompt shrink) ("most
# 30+ point games", "most", "Most Player in 15th Season Played"). No player's
# name holds a digit, a plus sign, a rank word or the word "player"; anchored
# to the START for the rank words, since a real name can end in one ("Travis
# Best" - the trap AGENTS.md records) and none begins so.
NO_NAME_HAS = re.compile(r"\d|\+|^(?:most|fewest|least|top|best|worst|highest|lowest)\b|\bplayers?\b", re.IGNORECASE)
"""What a span holds that no player's name does.

.. versionadded:: 6.0.0
"""
# A player after a versus word is on the OTHER side of the subject's games -
# a condition ("most points by curry vs lebron"), never a second subject -
# wherever the words ask for the subject's GAMES rather than the pair's
# summary: a high, a count, a record, a log, a streak, a history, splits. A
# bare "curry vs lebron" or "curry stats vs lebron" stays the pair.
GAMES_NOT_SUMMARY = re.compile(r"\b(?:game ?logs?|gamelogs?|logs?|each game|by game|game by game|box scores?|most|highest|fewest|lowest|best|worst)\b", re.IGNORECASE)
"""The words that ask for the subject's games - a log, a high, a low - rather than a pair's summary.

.. versionadded:: 6.0.0
"""
# "vs", "versus", "against" or "v" and whatever follows. Whether what follows
# is a team is decided against the teams table, not here: "lebron vs kawhi" is
# two players and must stay a comparison.
AGAINST_PHRASE = re.compile(r"\b(?:vs\.?|versus|against|v\.?)\s+(?:the\s+)?(.+)", re.IGNORECASE)
"""A versus word and everything after it, a team set against the subject is read from.

.. versionadded:: 6.0.0
"""
# "for", "with the" and whatever follows - a player's OWN team, unlike
# AGAINST_PHRASE's opponent. Loose on purpose: a false match ("stats for this
# season") tries "this season" against the teams table and simply fails to
# find one, which costs nothing - the lookup is the real gate. "with" alone is
# not read here: "westbrook stats with the clippers" and "westbrook stats vs
# the clippers" mean different things, but a bare "with" also introduces a
# teammate ("stats with steph curry on the floor"), so only "with the" - which
# a teammate's name never takes - is read as this shape.
FOR_TEAM_PHRASE = re.compile(
    r"\bfor\s+(?:the\s+)?(.+)|\bwith\s+the\s+(.+)|\bas\s+(?:an?\s+)?(?=(.+))|\bon\s+(?:the\s+)?(?=(.+))|\bjoined\s+(?:the\s+)?(.+)|\bwith\s+(?=(.+))|\bduring\s+(?:the\s+)?(?=(.+))|\bin\s+(?:the\s+)?(?=(.+))",
    re.IGNORECASE,
)
"""A "for"/"with the"/"as a" and everything after it, a player's own team is
read from. "as a laker", "as a spur" name his tenure by the team's singular
(ISSUES.md #269), and "on <team>" too ("zach lavine vs magic on bulls"); the
words after "as a" and "on" are read without being consumed, so "as a
starter for kings" still reads "for kings". "joined <team>" too: "since he
joined the Warriors" is his Warriors tenure; and "with <team>", "during
<team>", "as buck" and "in <team>" (ISSUES.md #436: "westbrook playoff stats
with okc", "lebrons playoff outcome during lakers", "portis vs wizards as
buck", "kyrie irving in nets stats vs magic") - a bare "with" is a teammate's
lead too, and the teams table decides; "in" reads a team's nickname alone
(``subject._team_after_for_nickname``), never a city ("when he won in miami").

.. versionadded:: 6.0.0
"""
FOR_TEAM_BARE_GROUPS: tuple[int, ...] = (6, 7, 8)
"""The groups of :data:`FOR_TEAM_PHRASE` a bare "with", a "during" and an
"in" lead (with "as" before no article): words that lead far more than a
team ("with at least 50 points", "with no paul george", "in 2008"), so only
a span that is a team's name by its own words is one there
(``subject._team_after_for``).

.. versionadded:: 6.0.0
"""

# "X vs Y", the one structural signal that two SUBJECTS were meant - tighter
# than a compare word on purpose: "compare Jokic's fingerprint to last season"
# compares seasons. Matched whole so a surname containing "vs" does not count.
VERSUS_WORD = re.compile(r"\b(?:vs\.?|versus)\b", re.IGNORECASE)
"""A versus word, whole.

.. versionadded:: 6.0.0
"""
TEAM_SPELLING_RUN = re.compile(r"[a-zA-Z0-9']+")
"""A run of letters, digits and apostrophes: a word a team may be spelled by
with a digit in it ("76ers"), read whole before its letters are.

.. versionadded:: 6.0.0
"""
LETTER_RUN = re.compile(r"[a-zA-Z']+")
"""A run of letters and apostrophes - the words a team's name is read from.

.. versionadded:: 6.0.0
"""
WORD_RUN = re.compile(r"\w+")
"""A run of word characters: where a whole word starts and ends (the
boundaries ``\\b`` reads), for a reader that asks whether a word stands whole.

.. versionadded:: 6.0.0
"""
LONG_LETTER_RUN = re.compile(r"[A-Za-z]{4,}")
"""A run of four letters or more: the words of a team's name worth looking for in a question.

.. versionadded:: 6.0.0
"""
PLAYER_NOUN = re.compile(r"\b(?:player|players)\b", re.IGNORECASE)
"""The word "player(s)": a team named beside it is its players as a group ("a Hawks player").

.. versionadded:: 6.0.0
"""
TEAM_NOUN = re.compile(r"\bteam\b", re.IGNORECASE)
"""The word "team": beside "player", the team is the subject after all.

.. versionadded:: 6.0.0
"""
# A team named as the team its PLAYERS played for, beside a single game:
# "most points in a single game on the 76ers", "most points by a knick in a
# game", "most points in a game in cavs history" - the team's players' best
# game, not the team's own (ISSUES.md #364). The group holds the word the
# team is named by, which the subject reading checks names the subject's team.
TEAM_AS_ITS_PLAYERS = re.compile(r"\bon\s+the\s+([\w']+)|\b(?:by|for)\s+an?\s+([\w']+)|\bin\s+(?:the\s+)?([\w']+?)(?:'s|')?\s+(?:franchise\s+)?history\b", re.IGNORECASE)
"""A team named as its players' team: "on the <team>", "by a <team>",
"for a <team>", "in <team> history".

.. versionadded:: 6.0.0
"""


def whole_phrases(phrases: list[str] | tuple[str, ...], *, possessive: bool = False) -> re.Pattern[str]:
    """One pattern finding any of ``phrases`` as a whole phrase, longest
    first so "greek freak" wins over a hypothetical "greek", ignoring case.
    Word boundaries are spelled as lookarounds rather than ``\\b`` because
    several nicknames end in a non-word character ("a.i."), where ``\\b``
    asserts the opposite of what is wanted. The nicknames' reader builds its
    pattern with it (``subject.nicknames_in``), over the curated table the
    names module keeps.

    With ``possessive``, a phrase also stands with an "s" glued on and no
    apostrophe - "lebrons record", "ADs record" - the possessive typed
    without its mark, group 1 still the phrase alone.

    .. versionadded:: 6.0.0

    .. versionchanged:: 6.0.0
       Takes ``possessive`` (Phase 5, step 2).
    """
    glued = "s?" if possessive else ""
    return re.compile(r"(?<![\w])(" + "|".join(re.escape(k) for k in sorted(phrases, key=len, reverse=True)) + r")" + glued + r"(?![\w])", re.IGNORECASE)


# Players whose careers ended before the box scores begin (1993-94), so the
# warehouse holds no row of theirs anywhere (`players`, `player_season_stats`:
# measured 2026-10-17), and one word of whose name is a whole word of exactly
# one player on record - by every spelling their full name is typed in, as
# the subject reading's words split it. Read as the name typed, before any one
# word of it is matched alone: "kareem abdul jabbar finals stats year by
# year" read "kareem" as Kareem Rush, the one player on record with that
# word, and answered his 2004 Finals - and a model reply naming "Kareem
# Abdul-Jabbar" was overruled the same way, the question's own lone word
# replacing it. A name kept whole matches no player, and the answer says so
# by name. Only such names: one no word of which reads a namesake alone is
# already refused by name ("larry bird" is asked about as Jabari Bird, a
# question back, never an answer).
NAMES_NOT_ON_RECORD: dict[str, str] = {
    "kareem abdul jabbar": "Kareem Abdul-Jabbar",
    "kareem abduljabbar": "Kareem Abdul-Jabbar",
    # The feed's (ISSUES.md #589), each checked against the frozen
    # warehouse's ``players`` (no row of the name): "larry bird vs hakeem
    # stats" answered Hakeem alone, "bird" being Jabari Bird's and "larry"
    # ten players' words.
    "larry bird": "Larry Bird",
    "bill russell": "Bill Russell",
    "maurice stokes": "Maurice Stokes",
    "dave cowens": "Dave Cowens",
    "billy cunningham": "Billy Cunningham",
}
"""Full names of players the warehouse holds no row of whose one word
would read a namesake on record, by spelling: the name each is read as.

.. versionadded:: 7.0.0
"""

MAX_NAME_WORDS = 3
"""A name is never longer than three words once a hyphenated one is split
into its halves ("karl anthony towns"): the longest span the readers of a
player's name try (``subject.players_named_in``, the anchored span a model's
name is read back from) and the most words a companion's name read by
position holds ("Tatum, Brown and Holiday this season" ends each at a
joiner, "a turnover" at a word no name holds).

.. versionadded:: 6.0.0
"""

# Words that begin with a team's singular and name no team: a measure ("net
# points", "net rating" - no Brooklyn Net) and a holiday ("martin luther
# king day" - no Sacramento King). ISSUES.md #436: read as a team beside a
# player, the team was a cause the question never gave.
SINGULAR_NAMING_NO_TEAM = re.compile(r"\bnet\s*(?:points?|pts|ratings?|rtg)\b|\bmartin\s+luther\s+king\b", re.IGNORECASE)
"""Words holding a team's singular that name no team.

.. versionadded:: 6.0.0
"""

#: The singular of a team's nickname names the team: "a hawk player", "a
#: laker". ``entities._TEAM_NICKNAMES`` holds the plural shorthands
#: ("sixers", "mavs"); these are the singulars, plus the one-word spellings
#: the roster table's split cannot find.
TEAM_SINGULARS: dict[str, str] = {
    "hawk": "Atlanta Hawks",
    "celtic": "Boston Celtics",
    "net": "Brooklyn Nets",
    "hornet": "Charlotte Hornets",
    "bull": "Chicago Bulls",
    "cavalier": "Cleveland Cavaliers",
    "maverick": "Dallas Mavericks",
    "nugget": "Denver Nuggets",
    "piston": "Detroit Pistons",
    "warrior": "Golden State Warriors",
    "rocket": "Houston Rockets",
    "pacer": "Indiana Pacers",
    "clipper": "Los Angeles Clippers",
    "laker": "Los Angeles Lakers",
    "grizzly": "Memphis Grizzlies",
    "buck": "Milwaukee Bucks",
    "timberwolf": "Minnesota Timberwolves",
    "pelican": "New Orleans Pelicans",
    "knick": "New York Knicks",
    "sixer": "Philadelphia 76ers",
    "sun": "Phoenix Suns",
    "king": "Sacramento Kings",
    "spur": "San Antonio Spurs",
    "raptor": "Toronto Raptors",
    "wizard": "Washington Wizards",
    "trailblazers": "Portland Trail Blazers",
    "blazers": "Portland Trail Blazers",
    "okc": "Oklahoma City Thunder",
    # The one name written with a digit: the letter split every name is read
    # by makes "76ers" the word "ers", and no team was read from it - "giannis
    # stats vs 76ers this season" answered his whole season.
    "76ers": "Philadelphia 76ers",
}
"""A team's singular nickname, or a one-word spelling, mapped to its name.

.. versionadded:: 4.4.0

.. versionchanged:: 6.0.0
   In the lexicon (``subject.TEAM_SINGULARS`` until Phase 3, step 2).
"""

MONTH_ABBREVIATIONS: frozenset[str] = frozenset({"jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec"})
"""The month abbreviations, ordinary words beside the shipped word list's
(``subject._dictionary``): "jan" is no player however many are named Jan.

.. versionadded:: 6.0.0
"""

FILLER_PLAYER_WORDS: frozenset[str] = frozenset({"player", "players", "a player", "any player"})
"""What the model writes as the player when the question names nobody -
filler, not a name ("Most points in 15th season played" arrived as
``player: "player"``, yardstick-v2 F099). The subject reading reads none of
them as a player.

.. versionadded:: 5.0.0

.. versionchanged:: 6.0.0
   In the lexicon (``reading.FILLER_PLAYER_WORDS`` until Phase 3, step 2).
"""

NEVER_A_NAME: frozenset[str] = frozenset(
    {"west", "east", "western", "eastern", "someone", "somebody", "anyone", "anybody", "everyone", "everybody", "nobody", "no one", "who", "whoever", "player", "players"}
)
"""Spans the normalizer may emit that name nobody here: a conference ("vs
west" - David, Delonte, Doug and Mario West are players, so the index alone
reads it as one) and the indefinite pronouns ("someone" is one near
spelling from Simone Fontecchio, and a single near spelling defaults).

.. versionadded:: 6.0.0
"""

COMMON_WORDS_THAT_NAME_TEAMS: frozenset[str] = frozenset({"was", "min", "me"})
"""Ordinary English words that collide with a real team's abbreviation,
found the way :data:`COMMON_WORDS_THAT_NAME_PLAYERS` was - measured against
the full routing corpus. A team is matched by its abbreviation with no
length floor (``abbreviation ILIKE ?``), so a bare three-letter word run
through it can resolve to a team nobody meant: "was" is the Washington
Wizards ("What was the highest scoring game by a player this year?"), "min"
the Minnesota Timberwolves (a box-score "20+ min"), and "me" the Memphis
Grizzlies ("show kat's average points for me" would read Memphis as his own
team, and answer that he never played for them). Unlike the player list,
this one is checked against the SPAN tried
rather than the team's own name, because a team's matched span is often not
a word of its display name at all.

.. versionadded:: 4.4.0

.. versionchanged:: 6.0.0
   In the lexicon (``subject._COMMON_WORDS_THAT_NAME_TEAMS`` until Phase 3, step 2).
"""

COMMON_WORDS_THAT_NAME_PLAYERS: frozenset[str] = frozenset({"best", "head"})
"""Ordinary English words that are also a player's whole surname - measured
against a corpus of real questions
(``~/association-research/statmuse-2026-09/feed_queries.txt`` among them,
380 questions): "Best true shooting percentage last season?" and "Best
record from 2010-11 to 2018-19 nba" both named Travis Best, and "Celtics vs
Bulls head to head record" named Luther Head - three team or league
questions with no player intended. The narrowest gate that removes them,
grown from what a corpus measurement finds rather than a general dictionary.

.. versionadded:: 4.4.0

.. versionchanged:: 6.0.0
   In the lexicon (``subject._COMMON_WORDS_THAT_NAME_PLAYERS`` until Phase 3, step 2).
"""

# Two teams meeting (the parser's ``_two_teams``, ISSUES.md #235): a team
# subject set against a second team, with a meeting word between them - "vs",
# "played", "head to head", "beat". A window over two teams meeting is still
# their meetings when a record is asked for ("lakers vs mavs record last 10
# home games"); a log word never is.
MEETING_WORDS = AnyOf(
    (Words(re.compile(r"\b(vs\.?|versus|against|play(?:ed|s)?|meet|met|head.to.head|matchup|face[ds]?|beat(?:en)?)\b", re.IGNORECASE)), stands("opponent_against", "opponent_versus"))
)
"""A word that sets two teams meeting - or, where the parent grammar reads
it, an opponent the subject reading typed led by one.

.. versionadded:: 6.0.0
"""
TWO_TEAMS_LOG_WORDS = re.compile(r"\b(log|gamelog|game log)\b", re.IGNORECASE)
"""A log word: one team's games, never two teams' meetings.

.. versionadded:: 6.0.0
"""
TWO_TEAMS_RECORD_WORDS = re.compile(r"\b(record|rec|w-?l|win.loss)\b", re.IGNORECASE)
"""A record word: over a window, still the two teams' meetings.

.. versionadded:: 6.0.0
"""
AS_TYPED_WORD = re.compile(r"[\w'.-]+")
"""A word as the question types it - apostrophes, dots and hyphens kept - a
name the model copied is matched back to (``parse._as_typed``).

.. versionadded:: 6.0.0
"""

# The words a reading has to account for: the rule
# ``scripts/claims_ledger.py`` measures the words whose deletion leaves the
# reading and the planned query unchanged by, and the parser reads, so the
# Reading states the words nothing claimed (``Reading.unread``) by the same
# rule the ledger counts them by, and the ledger is the check from outside
# that the two agree.
TOKEN = re.compile(r"\S+")
"""A token (:class:`Token`): a run of anything but white space - the one
answer to "what are the words of this question" (:func:`tokens`). The same
words ``str.split`` gives, since both read white space as Unicode does.

.. versionadded:: 7.0.0
"""
CONTENT_EDGE = re.compile(r"^[^\w%+']+|[^\w%+']+$")
"""The punctuation a counted word is read without, at either end: a comma,
a question mark, a quote - never a percent sign, a plus or an apostrophe,
which are part of "ts%", "30+" and "curry's".

.. versionadded:: 6.0.0
"""
POSSESSIVE_END = re.compile("['\u2019]s$")
"""A possessive ending, typed with either apostrophe (:func:`without_possessive`).

.. versionadded:: 6.0.0
"""
CONTENT_STOPWORDS: frozenset[str] = frozenset(
    """a an the of in on at to for from by with and or is are was were be been do does did has have had his her their its he she they it
    this that these those what who which how many much me my i show give tell list get find display create generate please can you us nba s vs versus""".split()
) | {"whats", "whos"}  # codespell:ignore whats,whos - the question words as typed with no apostrophe
"""Words that carry no narrowing of their own, which no reading has to
account for. Deliberately short: a word left off this list is counted when
nothing reads it, and a word wrongly on it hides.

.. versionadded:: 6.0.0
"""
MODEL_STAT_WORDS: dict[str, re.Pattern[str]] = {
    key: re.compile(words)
    for key, words in {
        "points": r"points?|pts|ppg|scor\w*",
        "rebounds": r"rebounds?|reb|rebs|rpg|boards?",
        "assists": r"assists?|ast|asts|apg|dimes?",
        "steals": r"steals?|stl|stls|spg",
        "blocks": r"blocks?|blk|blks|bpg",
        "turnovers": r"turnovers?|tov|tovs|to",
        "fouls": r"fouls?|pf|pfs",
        "minutes": r"minutes?|mins?|mpg",
        "fieldGoalsMade": r"field|goals?|fgm|fg|made|makes?",
        "fieldGoalsAttempted": r"field|goals?|fga|attempts?|attempted|shots?",
        "fieldGoalPct": r"field|goals?|fg%?|percentage|percent|pct|shooting|%",
        "threePointFieldGoalsMade": r"threes?|3s|3'?s|3pm|3pts?|3-?pt|3-?pointers?|three-?pointers?|pointers?|triples|made|makes?|3|three|point",
        "threePointFieldGoalsAttempted": r"threes?|3s|3pa|3pts?|3-?pt|3-?pointers?|three-?pointers?|pointers?|attempts?|attempted|3|three|point",
        "threePointFieldGoalPct": r"threes?|3s|3p%?|3pt%?|3-?point|three-?point|percentage|percent|pct|shooting|%|3|three|point",
        "twoPointFieldGoalPct": r"twos?|2s|2p%?|2pt%?|2-?pt|2-?point|two-?point|percentage|percent|pct|%|2|two|point",
        "freeThrowsMade": r"free|throws?|ftm|ft|fts|made|makes?",
        "freeThrowsAttempted": r"free|throws?|fta|ft|fts|attempts?|attempted",
        "freeThrowPct": r"free|throws?|ft%?|percentage|percent|pct|%",
        "offensiveRebounds": r"offensive|rebounds?|oreb|orebs|boards?",
        "defensiveRebounds": r"defensive|rebounds?|dreb|drebs|boards?",
        "ts_pct": r"true|shooting|ts%?|percentage|percent|pct|%",
        "efg_pct": r"effective|efg%?|field|goals?|percentage|percent|pct|%",
        "usage_pct": r"usage|usg%?|rate|percentage|pct|%",
        "double_double": r"double-?doubles?|doubles?|dd2?s?",
        "triple_double": r"triple-?doubles?|triples?|doubles?|td3?s?",
        "netpoints": r"net|points?|netpoints?",
        "netpoints_per_100": r"net|points?|netpoints?|per|100|possessions?",
        "netpoints_offense": r"net|points?|netpoints?|offensive|offense",
        "netpoints_defense": r"net|points?|netpoints?|defensive|defense",
        "netpoints_offense_per_100": r"net|points?|netpoints?|offensive|offense|per|100|possessions?",
        "netpoints_defense_per_100": r"net|points?|netpoints?|defensive|defense|per|100|possessions?",
        "wins": r"wins?|won|winning",
        "losses": r"loss(es)?|lost|losing",
        "record": r"record|w-l|wins?|loss(es)?",
        "games_played": r"games?|played|gp",
        "shot_distance": r"shots?|distance|feet|ft|far",
        "points_allowed": r"points?|allowed|allow|opponents?|against|defense",
        "point_differential": r"points?|differential|diff|margin|\+/-|plus-?minus",
    }.items()
}
"""The words that name each stat key the model may pick - what the model's
reply accounts for in the question (:func:`read_by_the_model`). A key
missing here accounts for no word.

.. versionadded:: 6.0.0
"""


TokenKind = Literal["word", "number", "ordinal", "year", "figure", "possessive", "month", "weekday", "period", "stat", "versus"]
"""What a token is, lexically (:attr:`Token.kinds`, a set: "2026" is a
number and a year): a word (it holds a letter), a number ("20", "20+",
"45%"), an ordinal ("4th", "first"), a year ("2026", "2023-24"), a slashed
or dotted figure ("1/26/20", "3.5"), a possessive ("curry's", "knicks'"),
and the closed word classes the lexicon holds a list of - a month
(:data:`MEANING_MONTH_WORDS`), a weekday (:data:`SITUATION_WEEKDAY`), a
period word (:data:`PERIOD_GUARD`), a stat word (:data:`STAT_WORDS`) and a
versus word (:data:`VERSUS_OR_AGAINST_WORD`). A kind says what the token's
characters are, never what the question asks by them ("may" is a month).

.. versionadded:: 7.0.0
"""

_TOKEN_NUMBER = re.compile(r"[0-9]+[+%]?")
_TOKEN_ORDINAL = re.compile(r"[0-9]+(?:st|nd|rd|th)")  # codespell:ignore nd - an ordinal suffix
_TOKEN_YEAR = re.compile(r"(?:19|20)[0-9]{2}(?:-(?:[0-9]{2}|(?:19|20)[0-9]{2}))?")
_TOKEN_FIGURE = re.compile(r"[0-9]+(?:[/.][0-9]+)+")
# Either apostrophe, before the punctuation that ends the token: "curry's",
# "knicks'", "Curry\u2019s?" - read off the characters as typed, since the
# content rule drops a typographic apostrophe at a word's end.
_TOKEN_POSSESSIVE = re.compile(r"(?<=\w)(?:['\u2019][sS]|[sS]['\u2019])(?=[^\w%+']*$)")
_TOKEN_LETTER = re.compile(r"[^\W\d_]")


@dataclass(frozen=True)
class Part:
    """One run of word characters inside a token (:attr:`Token.parts`,
    :data:`WORD_RUN`): the unit a name is read in - "jokic's" holds "jokic"
    and "s", "gilgeous-alexander" two parts, "Tatum,Brown" two.

    .. versionadded:: 7.0.0
    """

    #: Where the part starts in the question.
    start: int
    #: Where it ends: ``question[start:end]`` is :attr:`text`.
    end: int
    #: The part as typed.
    text: str


@dataclass(frozen=True)
class Token:
    """One token of a question (:func:`tokens`): where it stands, as typed,
    its word and what it is.

    .. versionadded:: 7.0.0
    """

    #: Where the token starts in the question, punctuation included.
    start: int
    #: Where it ends: ``question[start:end]`` is :attr:`text`.
    end: int
    #: The token as typed.
    text: str
    #: The token lowercased with its leading and trailing punctuation dropped
    #: (:data:`CONTENT_EDGE` - never a percent sign, a plus or a straight
    #: apostrophe): the word the content rule counts, "" where nothing but
    #: punctuation stands.
    word: str
    #: What it is (:data:`TokenKind`).
    kinds: frozenset[TokenKind]
    #: Its runs of word characters, in order (:class:`Part`): what the
    #: subject reading reads a name from.
    parts: tuple[Part, ...]


def tokens(question: str) -> tuple[Token, ...]:
    """The tokens of ``question``, in order: each run of anything but white
    space (:data:`TOKEN`) with its characters, its word and its kinds. Built
    once per question by the parser (``parse.read_route``) and handed to
    what reads the words.

    .. versionadded:: 7.0.0
    """
    return tuple(_token(found.start(), found.end(), found.group()) for found in TOKEN.finditer(question))


def _token(start: int, end: int, text: str) -> Token:
    """The token ``text`` standing at ``start``-``end``."""
    word = CONTENT_EDGE.sub("", text).lower()
    parts = tuple(Part(start + run.start(), start + run.end(), run.group()) for run in WORD_RUN.finditer(text))
    return Token(start, end, text, word, _token_kinds(text, word), parts)


def _token_kinds(text: str, word: str) -> frozenset[TokenKind]:
    """What the token ``text`` (its word ``word``) is (:data:`TokenKind`)."""
    kinds: set[TokenKind] = set()
    checks: tuple[tuple[TokenKind, bool], ...] = (
        ("word", _TOKEN_LETTER.search(word) is not None),
        ("number", _TOKEN_NUMBER.fullmatch(word) is not None),
        ("ordinal", _TOKEN_ORDINAL.fullmatch(word) is not None or word in ORDINAL_PERIODS),
        ("year", _TOKEN_YEAR.fullmatch(word) is not None),
        ("figure", _TOKEN_FIGURE.fullmatch(word) is not None),
        ("possessive", _TOKEN_POSSESSIVE.search(text) is not None),
        ("month", word in MEANING_MONTH_WORDS),
        ("weekday", SITUATION_WEEKDAY.fullmatch(word) is not None),
        ("period", PERIOD_GUARD.fullmatch(word) is not None),
        ("stat", STAT_WORDS.fullmatch(word) is not None),
        ("versus", VERSUS_OR_AGAINST_WORD.fullmatch(word) is not None),
    )
    kinds.update(kind for kind, holds in checks if holds)
    return frozenset(kinds)


def without_possessive(word: str) -> str:
    """``word`` without its possessive ending, typed with either apostrophe.

    .. versionadded:: 6.0.0
    """
    return POSSESSIVE_END.sub("", word)


def read_by_the_model(word: str, names: tuple[str, ...] | list[str], stat: str) -> bool:
    """Whether the model's reply accounts for ``word``: it is a word of one
    of ``names`` (the names the model copied out of the question, and the
    names the reading settled on), or it names the ``stat`` the model
    picked (:data:`MODEL_STAT_WORDS`). A word the model read is not one the
    reader has to claim: the reply still holds the name after the word is
    gone, so nothing could tell whether the reader read it.

    .. versionadded:: 6.0.0
    """
    bare = without_possessive(word)
    for name in names:
        if any(bare == without_possessive(CONTENT_EDGE.sub("", part).lower()) for part in name.split()):
            return True
    pattern = MODEL_STAT_WORDS.get(stat)
    return bool(pattern and pattern.fullmatch(bare))


def content_words(words: Sequence[Token], names: tuple[str, ...] | list[str], stat: str) -> list[Token]:
    """The tokens of a question (:func:`tokens`) a reading has to account
    for: a word left once its punctuation is dropped (:attr:`Token.word`),
    not a function word (:data:`CONTENT_STOPWORDS`), and not read by the
    model (:func:`read_by_the_model`, over ``names`` and ``stat``).

    .. versionadded:: 6.0.0

    .. versionchanged:: 7.0.0
       Takes the question's tokens and returns the tokens kept: it took the
       question and split it itself, returning ``(start, end, word)``.
    """
    return [token for token in words if token.word and without_possessive(token.word) not in CONTENT_STOPWORDS and not read_by_the_model(token.word, names, stat)]


CONTENT_SPACES = re.compile(r"\s+")
"""A run of white space, closed to one space in a line's stat words before
they are looked up (``line.read_period_line``).

.. versionadded:: 6.0.0
"""


PRESENCE_WORDS = re.compile(r"\b(with|without|when|while)\b", re.IGNORECASE)
"""The words the with/without split's grammar rows read a companion by.

.. versionadded:: 6.0.0
"""


def unread_words(words: Sequence[Token], claimed: list[tuple[int, int]], names: tuple[str, ...] | list[str], stat: str) -> tuple[str, ...]:
    """The content words of a question's tokens (:func:`content_words`) no
    stretch of ``claimed`` touches - each ``(start, end)`` the characters a
    reader rule consumed - in the question's order: what the reading did
    not read.

    .. versionadded:: 6.0.0

    .. versionchanged:: 7.0.0
       Takes the question's tokens (:func:`tokens`) in place of the question.
    """
    return tuple(token.word for token in content_words(words, names, stat) if not any(first < token.end and last > token.start for first, last in claimed))


# --- The unread words that carry a meaning ----------------------------------
#
# An unread content word of one of four classes, where the family's own
# value did not come from the words, is a default the reading took past
# what was asked - said as a refusal by name (``parse._reading_from_route_defaulted``)
# rather than answered fluently. The classes are the taggers' own words,
# so a word a tagger could have read and did not is the trigger; a word
# that restates the shape ("record", "stats") is in no class.

MEANING_WINDOW_WORDS: frozenset[str] = frozenset({"last", "past", "first", "final", "top", "bottom", "latest", "recent", "previous", "opener", "finale"})
"""The window words a reading defaulted past where it read no window: "aaron
gorodn lat 5 games" read no window and answered his season averages.

.. versionadded:: 6.0.0
"""

MEANING_UNIT_NUMBERS: frozenset[str] = frozenset({"100", "36", "48"})
"""The numbers that are a rate's unit, never a count ("per 100 possessions",
"per 36 minutes"), left out of the unread-number class.

.. versionadded:: 6.0.0
"""

MEANING_NUMBER = re.compile(r"\d[\d,.]*[%+]?|\d+(?:st|nd|rd|th)", re.IGNORECASE)  # codespell:ignore nd - an ordinal suffix
"""A number as a question writes one - "5", "1,000", "50%", "20+", "1st" -
matched whole against one unread word.

.. versionadded:: 6.0.0

.. versionchanged:: 6.0.0
   "20+" is a number (Phase 5, step 2): "murray games of 20+ rebounds"
   answered the league's rebounding leaders, its "20+" unread and in no
   class.
"""

MEANING_MONTH_WORDS: frozenset[str] = frozenset({"january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"}) | MONTH_ABBREVIATIONS
"""A month's name or abbreviation, which a reading with no calendar
narrowing and no date defaulted past.

.. versionadded:: 6.0.0
"""

MEANING_COMPARISON_AFTER: frozenset[str] = frozenset({"fewer", "less", "under", "below", "lower", "worse"})
"""The words after "or" that keep a line at or under its number ("10 point
games or fewer"): unread, a line read beside them would be answered at or
over its number, the opposite count (``unread_comparison``, ISSUES.md
#580). Not the words of a floor ("or more", "or better"): unread, the line
beside them is read at or over its number, as they say.

.. versionadded:: 7.0.0
"""
MEANING_COMPARISON_LEADS: frozenset[str] = frozenset({"maximum", "max"})
"""The words before a number (or its "of") that keep a line at or under it
("maximum 5 points", "max of 2"; ``unread_comparison``) - not "minimum",
whose line read at or over its number is what it says.

.. versionadded:: 7.0.0
"""
MEANING_SLASHED_DAY = re.compile(r"\d{1,2}/\d{1,2}(?:/\d{2,4})?")
"""A day written with slashes ("1/26", "1/26/20"), matched whole against one
unread word.

.. versionadded:: 6.0.0
"""


def ordinal_forms(number: int) -> tuple[str, ...]:
    """The ordinal spellings of ``number`` as a question writes them ("4th",
    "1st", "2nd", "3rd"), for a word that restates a read period.

    .. versionadded:: 6.0.0
    """
    suffix = "th" if 10 <= number % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")  # codespell:ignore nd - an ordinal suffix
    return (f"{number}{suffix}",)


LETTER_RUNS = re.compile(r"[^a-z]+")
"""What splits a measure's label and typed words into letter runs ("3-pointers
made" is "pointers" and "made"), for the stat-leftover guard
(:func:`letter_words`).

.. versionadded:: 6.0.0
"""


def letter_words(text: str) -> frozenset[str]:
    """The lowercase letter runs of ``text``, as a set.

    .. versionadded:: 6.0.0
    """
    return frozenset(word for word in LETTER_RUNS.split(text.lower()) if word)


MEANING_WINDOW_NEXT: frozenset[str] = frozenset(
    {
        # a game word: "last game", "top 5 games", "past seasons"
        "game",
        "games",
        "match",
        "matches",
        "meeting",
        "meetings",
        "season",
        "seasons",
        "year",
        "years",
        "contest",
        "contests",
        "outing",
        "outings",
        # a time word: "last time he dropped 20", "last week", "past month"
        "time",
        "times",
        "week",
        "weeks",
        "month",
        "months",
        "night",
        "nights",
        "day",
        "days",
        # a yes/no measure's word: "last triple double" is one game, not the count of them
        "triple",
        "double",
        "triple-double",
        "double-double",
        # a period word, or the ordinal that leads one: "last first quarter game", "last half"
        "quarter",
        "quarters",
        "qtr",
        "half",
        "halves",
        *ORDINAL_PERIODS,
    }
)
"""The words a window word counts beside ("last game", "top 5 games",
"past seasons", "last time", "last week", "last triple double", "last
first quarter"): a window word standing alone ("top scorers", "past or
present") names no stretch of games.

.. versionadded:: 6.0.0
"""

MEANING_GLUED_DIGITS = re.compile(r"[a-z0-9'.,%-]*\d[a-z0-9'.,%-]*")
"""A token holding a digit that is no number as a question writes one
("3ot", "20222-23"): read by nothing, it is an unread number too, since a
question answered past one is answered fluently without it.

.. versionadded:: 6.0.0
"""

MEANING_SEASON_FORM = re.compile(r"(?:19|20)\d\d(?:[-/]\d{2,4})?|'\d\d")
"""A season as a question writes one ("2024-25", "2025/26", "'24"), matched
whole: a form the span tagger reads, never an unread number.

.. versionadded:: 6.0.0
"""

MEANING_DATE_LEADS: frozenset[str] = frozenset({"on", "since", "from", "after", "before", "until", "till", "through", "thru", "between", "and", "to", "in"})
"""The words a slashed day stands after to be one ("on 1/26", "since 7/14");
after any other word it is a figure ("went 7/14 from three").

.. versionadded:: 6.0.0
"""


# --- The grammar's words: what moves the key the words ask --------------------
#
# The patterns the rules that move what the words ask read the question's
# own words by, after the parent and child grammars name it
# (:mod:`association.query.grammar`), each with its reason.

DRAW_WORDS = re.compile(r"\b(?:plot|chart|draw|render|visuali[sz]e|graph|show me a)\b", re.IGNORECASE)
"""A chart asked to be drawn: "luka td3s home" is a count of his
triple-doubles, never a chart of his twos, unless the words ask for one to
be drawn ("td3" reads as a shot value to the model).

.. versionadded:: 6.0.0
"""

COACH_WORDS = re.compile(r"\bcoach(?:es|ed|ing|es'|'s)?\b|\bhead\s+coach\b", re.IGNORECASE)
"""A coach question, which has no answer here and is refused by its cause
(``no_coach_table``) whatever else the words ask. Deliberately only the word
and its inflections: no coach is named without it in practice ("nick nurse
coaching record all-time"), and a bare surname is the substring trap the
names' reader is written against - "nurse" and "rivers" are ordinary words,
and Doc Rivers, Nick Nurse and Quin Snyder are real people a player question
could name. No player or team has "coach" anywhere in its name.

.. versionadded:: 6.0.0
"""

COACH_UNDER = re.compile(r"\bunder\s+(?P<name>[A-Za-z][A-Za-z.'\-]*(?:\s+[A-Za-z][A-Za-z.'\-]*){1,2})", re.IGNORECASE)
"""A coach named by "under" and his name, with no "coach" said (ISSUES.md
#431): "top 10 players by games played under Lon Kruger" ranked the whole
league's season, "under", "lon" and "kruger" unread. Two or three
name-shaped words after "under"; the parser keeps the words up to the first
that no name holds (:data:`NAME_STOPWORDS`, :data:`UNDER_NOT_A_COACH`, a
number word, a stat word, a team's word) and refuses by the coach cause
only where two are left - "under 10 points" and "under 25 years old" are a
line and an age, and are no match here at all (no name-shaped word after
"under"). Measured on the 2,710 readings: "under" stands
in 6 questions, five before a number and the one coach.

.. versionadded:: 6.0.0
"""
UNDER_NOT_A_COACH: frozenset[str] = frozenset(
    "age aged contract contracts rookie pressure par review way radar rim basket lights hoop average averages percent percentage minutes minute seconds second points point the".split()
)
"""Words after "under" that are no part of a coach's name (:data:`COACH_UNDER`).

.. versionadded:: 6.0.0
"""

RECORD_WORD = re.compile(r"\brecord\b", re.IGNORECASE)
""""record" asked with a counting shape means wins and losses, not a count of
games: "Sixers record when Embiid scores 30 points this season" came back as
a count and was answered with the league's 30-point games, Embiid dropped.

.. versionadded:: 6.0.0
"""

SPLIT_WORDS: dict[str, re.Pattern[str]] = {
    "home_away": re.compile(r"\bhome\b.{0,15}\b(?:away|road)\b|\b(?:away|road)\b.{0,15}\bhome\b", re.IGNORECASE),
    "starter_bench": re.compile(r"\b(?:starter|starting|starts|bench|reserve)\b", re.IGNORECASE),
    # "wins and loss" too: the feed's "zach lavine career wins and loss" (ISSUES.md #440).
    "wins_losses": re.compile(r"\bin\s+(?:wins|losses)\b|\bwins\s+(?:vs\.?|versus|and|or)\s+loss(?:es)?\b", re.IGNORECASE),
    "month": re.compile(r"\b(?:by|each|per)\s+month\b|\bmonthly\b", re.IGNORECASE),
}
"""Which split the words name - exactly one, or none is read
(:func:`~association.query.split.read_split`).

.. versionadded:: 6.0.0
"""

STARTER_WORDS = re.compile(r"\b(?:starter|starting|starts|started)\b", re.IGNORECASE)
"""One half of the starter/bench split named: a start. ``SPLIT_WORDS``'
``starter_bench`` records only the CATEGORY, right for a splits question -
both groups side by side - and useless to a reader that has to filter: "Jrue
holiday last 50 games as a starter" is a log of his starts. A question that
names both halves ("starting vs coming off the bench") keeps the category.

.. versionadded:: 6.0.0
"""

BENCH_WORDS = re.compile(r"\b(?:bench|reserve|reserves)\b", re.IGNORECASE)
"""The other half of the starter/bench split named: off the bench.

.. versionadded:: 6.0.0
"""

VERSUS_OR_AGAINST = re.compile(r"\b(?:vs\.?|versus|against)\s", re.IGNORECASE)
""""vs"/"against" before what follows it: a log's last N meetings with an
opponent, two players set against each other, a career against one team.

.. versionadded:: 6.0.0
"""

TEAM_SUBJECT = re.compile(
    r"\b(?:which|what)\s+teams?\b|\bby\s+(?:a\s+)?teams?\b|\bper\s+team\b|\bteams?\s+(?:with\s+the|that|leaders|rankings?)\b",
    re.IGNORECASE,
)
"""A ranking of TEAMS asked where the grammar named a player ranking: "which
team scores the most points per game" was answered with the players'
scoring leaders - real, correct numbers about the wrong kind of thing.

.. versionadded:: 6.0.0
"""

FINGERPRINT_NAMED = re.compile(r"\bfinger\s?prints?\b|\bradar\b", re.IGNORECASE)
"""The fingerprint itself, by name - not the looser words below
("netpoints" is also a leaderboard's metric and the NetPoints ratings' whole
subject): "compare fingerprints for embiid vs jokic in 2026" is the radar,
never a table of averages.

.. versionadded:: 6.0.0
"""

FINGERPRINT_WORDS = re.compile(r"\bfinger\s?prints?\b|\bradar\b|\bnet\s?points?\b|\bplay[- ]types?\b", re.IGNORECASE)
"""A question that names the fingerprint or what it is drawn from: one that
names none of it is not asking for one ("Plot Curry's threes from last
season" came back as a fingerprint under two prompt revisions).

.. versionadded:: 6.0.0
"""

SHOT_WORDS = re.compile(r"\bshots?\b|\bthrees\b|\b3s\b|\b(?:3|three)[- ]?pointers?\b|\bjumpers?\b|\blayups?\b|\bdunks?\b|\bchart\b", re.IGNORECASE)
"""Shots named, where a fingerprint was asked for with none of its words: a
shot chart, not the radar.

.. versionadded:: 6.0.0
"""

BEST_WORST_RECORD = re.compile(r"\b(?:best|worst)\s+(?:nba\s+|league\s+)?records?\b", re.IGNORECASE)
""""best record" and "worst record" rank the league: with no team named they
are a team ranking. "worst record 2025-26" came back as a team's record with
team='worst'; "the league" or "NBA" between the two words is the same
ranking ("Best NBA record since January 31st 201", yardstick-v2 F104).

.. versionadded:: 6.0.0
"""

COMPARE_WORDS = re.compile(r"\bcompar(?:e[ds]?|ing|ison)\b|\bbetter\b|\bwho scores more\b|\bside by side\b", re.IGNORECASE)
"""A comparison asked in words: "jokic vs cade since 2022" with none of
these is the two players' meetings over the seasons, never a comparison.

.. versionadded:: 6.0.0
"""

DENIED_ROLE = re.compile(r"(?:\bnot|n'?t|\bnever)\s+(?:be\s+|been\s+|get\s+|gets\s+)?(?:start|come|came|coming)", re.IGNORECASE)
"""A start or a bench role the phrase denies - "when embiid doesn't start" -
which reads as ``started`` to the role reader, with no predicate for "did
not": as a condition that would narrow to the very games the question
excludes, so the with/without split, which shows both halves, keeps it.

.. versionadded:: 6.0.0
"""

ROLE_TAIL = re.compile(r"\s*the\s+(?:bench|pine)\b", re.IGNORECASE)
""""off" ends a companion phrase before "the bench" ("the" stops it), so a
role's words run past the phrase by that much - blanked with it where the
split is read (:func:`~association.query.split.read_split`).

.. versionadded:: 6.0.0
"""


# ---------------------------------------------------------------------------
# The point reader's words, each under the name of what it reads - the
# point reader reads the words through the lexicon as every tagger does.

TOP_IN_A_GAME = re.compile(
    r"\b(?P<top>most|highest|best|career[- ]high|record)\b.*\b(?:(?P<in_a>in an?)\b.*\b(?P<game>game)|(?P<single>single[- ]game|career[- ]high))\b"
    r"|\b(?P<high>career[- ]high)\b|\b(?P<scoring>(?:best|highest)\s+scoring\s+games?)\b",
    re.IGNORECASE,
)
"""One game's top figure: "most points in a game" ("in an nba game" too), a
"single-game", a "career high" or the best scoring games ("highest scoring
games of 76ers players", never a ranking of the 76ers' points per game)
- a ranking of single games, never of season lines. Its words are its
named groups: what stands in a gap between them is no word it read.

.. versionadded:: 6.0.0

.. versionchanged:: 7.0.0
   "in an ... game" as "in a ... game": "most points in an nba game since
   2000" summed every player's points since 2000 (decision D17's
   measurement).
"""
# Not this relation's question: a team as the subject, an opponent's or
# allowed figure, or a period. Refused, never answered with a ranking of
# players - "least points by the Wizards in the first half" is no ranking
# of players by fewest points.
NOT_THE_PLAYERS_QUESTION = re.compile(r"\bby team\b|\bteams?\b|\ballowed\b|\bopponent'?s?\b|\bbench points\b|\bfranchise\b", re.IGNORECASE)
"""A team as the subject, an opponent's or allowed figure, or the bench's:
not a ranking of players' games.

.. versionadded:: 6.0.0
"""
HOW_MANY_OR_OFTEN = re.compile(r"\bhow many\b|\bhow often\b|\bnumber of\b|\btimes\b", re.IGNORECASE)
"""A count asked: "how many", "how often", "number of", "times".

.. versionadded:: 6.0.0
"""
WON_WORDS = re.compile(r"\b(won|wins|win)\b", re.IGNORECASE)
"""A game won, asked of a count: "how many games did he win".

.. versionadded:: 6.0.0
"""
# "least" on its own is ascending ("the least points"); "AT least" is the
# minimum-sample floor phrase (``reading.Minimum``, F056: "with at least
# 100 attempts") and names no direction at all - the negative lookbehind
# keeps that phrase from flipping a "highest ..." ranking to ascending,
# which it did before this existed (measured against the real warehouse:
# "highest 3-point percentage ... with at least 40 games" answered
# lowest-first).
# A player's offensive, defensive or net rating (ISSUES.md #351's
# neighbor): the ratings are kept for teams alone, and a player's question
# naming one answered his points line. Not where the words name a team.
PLAYER_RATING = re.compile(r"\b(?:defensive|defense|offensive|offense|net)\s+(?:rating|rtg)\b|\b[don]rtg\b", re.IGNORECASE)
"""A rating named, read as a player's where the question asks of players.

.. versionadded:: 6.0.0
"""
TEAM_WORD_HERE = re.compile(r"\bteams?\b", re.IGNORECASE)
"""The word "team" itself, which makes a rating the team's.

.. versionadded:: 6.0.0
"""
FEWEST_WORDS = re.compile(r"\b(fewest|lowest)\b|(?<!at )\bleast\b", re.IGNORECASE)
"""A ranking from the bottom: "fewest", "lowest", "least" - never "at least".

.. versionadded:: 6.0.0
"""
# "worst" ranks from the bottom of a stat a player wants more of - the worst
# field-goal percentage is the lowest - and from the top of one he wants
# less of (:data:`WORST_IS_MOST`): the worst turnovers are the most
# (ISSUES.md #350, where "worst" was unread and the best answered).
WORST_WORD = re.compile(r"\bworst\b", re.IGNORECASE)
"""A ranking from the worse end: "worst".

.. versionadded:: 6.0.0
"""
WORST_IS_MOST: frozenset[str] = frozenset({"turnovers", "fouls", "fouled_out"})
"""The measures whose worst is the most of them.

.. versionadded:: 6.0.0
"""
TOTAL_WORD = re.compile(r"\btotal\b", re.IGNORECASE)
"""A total asked where a ranking would average: "total points".

.. versionadded:: 6.0.0
"""
#: The words that say which games or which season, and nothing about the
#: figure, that may stand between "most" and what it counts ("most nba
#: playoff points", "most 2023-24 steals"). Not a bare "2000", which is a
#: figure ("most 2000 point seasons"), nor an adjective ("most consistent
#: scorer", "most recent"): that is no quantity.
_MOST_SCOPE = r"(?:(?:nba|playoffs?|postseason|regular[\s-]season|home|away|road|(?!2000\b(?!-))(?:19|20)\d\d(?:-\d\d(?:\d\d)?)?(?:\s+season)?)\b\s*)*"
MOST_LEADS = re.compile(r"\b(?P<most>most)\s+" + _MOST_SCOPE + r"(?=\S)", re.IGNORECASE)
""""Most" up to the word it counts, which a players' ranking reads as the
season's total where that is the stat itself ("most steals 2023-24": the
150 of Gilgeous-Alexander and Fox, not a per-game title; Jeff's ruling,
2026-12-20, ISSUES.md #596) - read by ``measure.read_measure`` only where
the match ends where a stat's own word starts. Only words of scope may
stand between ("most nba playoff points"); its claim is the named group.

.. versionadded:: 7.0.0
"""
# The closed list of what may follow a "most" that counts a stat named
# elsewhere: the question's end, or a word that starts its span or its
# scope. A list and not "anything but a stat", because "most" also makes a
# superlative of the word after it ("most improved scorer", "most recent
# scoring leader", "most games by a scorer"), which counts no stat.
_MOST_STANDS_ALONE = (
    r"\s*"
    + _MOST_SCOPE
    + r"(?:$|[?.!,;:]|(?:this|in|during|for|on|at|vs|versus|against|by|since|off|as|among|with|without|while|when|overall|so\s+far|right\s+now|across)\b"
    + r"|last\s+(?:season|year|month|week|night|\d+)\b|of\s+(?:any|all)\b|from\s+(?:the\s+bench\b|(?:19|20)\d\d))"
)
MOST_ALONE = re.compile(r"(?<!\bat )\b(?P<most>most)\b(?=" + _MOST_STANDS_ALONE + ")", re.IGNORECASE)
""""Most" with no stat after it, which counts the one stat the question
names elsewhere ("who had the most this season in assists", "who scored the
most"): the season's total on a players' ranking, as "most <stat>" reads
(:data:`MOST_LEADS`; Jeff's ruling, 2027-01-02, ``ROADMAP.md`` "The total
ranking's other wordings").

.. versionadded:: 7.0.0
"""
MOST_VERBS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(r"\b(?:" + verb + r")(?=\s+(?:the\s+)?most\b" + _MOST_STANDS_ALONE + r")(?!.*\bfrom\s+(?!the\s+bench\b|(?:19|20)\d\d))", re.IGNORECASE), key)
    for verb, key in (
        (r"scor(?:e|es|ed)", "points"),
        (r"grab(?:s|bed)?|rebound(?:s|ed)?", "rebounds"),
        (r"assist(?:s|ed)?|dish(?:es|ed)?(?:\s+out)?", "assists"),
        (r"steals?|stole|stolen", "steals"),
        (r"block(?:s|ed)?", "blocks"),
        (r"turn(?:s|ed)?\s+(?:it|the\s+ball)\s+over", "turnovers"),
    )
)
"""The stat a verb names where "the most" after it names none ("who scored
the most", "who has grabbed the most"): read only where no word names a
stat ("who scored the most on free throws" is free throws), so the measure
does not turn on the model's key. Not beside "from" a place on the floor
("scored the most from three"), which is another stat.

.. versionadded:: 7.0.0
"""
VERSUS_OR_AGAINST_WORD = re.compile(r"\b(vs\.?|versus|against)\b", re.IGNORECASE)
"""A versus word, whole - wherever it stands (:data:`VERSUS_OR_AGAINST`
needs one before what follows it).

.. versionadded:: 6.0.0
"""
RANKING_WORDS = re.compile(r"\b(leaders?|most|highest|top|best|worst|fewest|least|lowest)\b", re.IGNORECASE)
"""A ranking asked in words: "leaders", "most", "top", "worst", "fewest".

.. versionadded:: 6.0.0
"""
CAREER_HIGH = re.compile(r"\b(?:career|season|game)[\s-]+highs?\b", re.IGNORECASE)
"""A player's high named as one ("career high", "season high"): with no
stat named, his scoring high, as the feed sample's keys read "gilbert
arenas career high vs kobe" and "bryce mcgowens career high vs dallas". A
best game names no such default - by what is the question's to say.

.. versionadded:: 7.0.0
"""
POSITION_GROUP_NAMES: dict[str, str] = {
    "C": "centers",
    "F": "forwards",
    "G": "guards",
    "PG": "point guards",
    "SG": "shooting guards",
    "PF": "power forwards",
    "SF": "small forwards",
}
"""A position group's players by name, by the code the subject reading
writes (``Subject.position``): what a roster's refusal calls them.

.. versionadded:: 7.0.0
"""
RANKING_ASKED = re.compile(r"\b(leaders?|leading|led|most|highest|top|best|worst|fewest|least|lowest|rank(?:s|ed|ings?)?)\b", re.IGNORECASE)
"""A ranking asked in words, :data:`RANKING_WORDS` and the words that name
a ranking or a leader outright ("ranked", "rankings", "leading"): where
none stands, the league's ranking of players is only the parent grammar's
last row, and a question that names nobody the reading could place asked
for no ranking (the ``subject_not_read`` cause, ISSUES.md #448).

.. versionadded:: 7.0.0
"""
LOG_OR_STATS_WORDS = re.compile(r"\b(log|gamelog|game log|each game|by game|stats)\b", re.IGNORECASE)
"""A log asked, or the bare "stats" a position's log and a team's players
are asked by.

.. versionadded:: 6.0.0
"""
BOOLEAN_GAME_RANKING = re.compile(r"\b(highest|biggest|largest|best)\b", re.IGNORECASE)
"""The words that size a ranking of yes/no games ("biggest triple-double"),
which the games are then ordered by a measure for.

.. versionadded:: 6.0.0
"""
# A question about players ON a team - a ranking, a log, or an explicit
# "who"/"which player" framing - is the league-wide read's question, never
# the team's own subject.
PLAYERS_ON_A_TEAM = re.compile(r"\bwho\b|\bwhich player\b|\bwhich\b.{0,15}\bplayer\b", re.IGNORECASE)
""""who" or "which player": a team's players asked about, not the team.

.. versionadded:: 6.0.0
"""


# ---------------------------------------------------------------------------
# The refusals the parser reads.

CHAMPIONSHIP = re.compile(r"\b(?:championships?|champions?|nba\s+titles?|won\s+the\s+(?:title|finals)|title\s+winners?|finals\s+winners?)\b", re.IGNORECASE)
"""A championship or a title won: no table holds titles, and a team
ranking would answer the question fluently and wrongly.

.. versionadded:: 6.0.0
"""
TITLE_ODDS = re.compile(r"\btitle\s+odds\b|\bchampionship\s+odds\b", re.IGNORECASE)
""""Title odds": a regular-season projection ``TEAM_OUTLOOK`` answers, not a
championship.

.. versionadded:: 6.0.0
"""
# A fact about a player or a game no table here holds or nothing here reads
# (ISSUES.md #389): measured on the 2,082 feed questions, 41 named one and
# each fell to the parent grammar's default reading - "3rd nba overall draft
# picks", "players that wear number 5 jersey active" and "6 ft 6 inches nba
# players" were each answered with the 2026 points leaders, and "NBA players
# born on August 1" was refused as a GAME on August 1. Each fact is a word
# or phrase no other reading of a question takes: "pick" only after "what",
# "which" or "overall"; a height only as feet and inches, an apostrophe
# height ("6'10"), "how tall" or "height"; "4 ft" alone is a shot's
# distance and is left alone; a lead only with its margin or its size
# ("10+ point leads", "biggest lead"), never "leads the league".
ABSENT_FACTS: tuple[
    tuple[
        Literal[
            "draft",
            "award",
            "birth",
            "age",
            "death",
            "height",
            "jersey",
            "lead",
            "four-point play",
            "wins",
            "clutch",
            "defended shots",
            "betting line",
            "player efficiency rating",
            "double team",
            "a figure less one of its parts",
        ],
        re.Pattern[str],
    ],
    ...,
] = (
    (
        "draft",
        re.compile(
            r"\bdraft(?:ed|s)?\b|\b(?:what|which)\s+pick\b|\boverall\s+picks?\b|\blottery\s+picks?\b"
            r"|\b(?:\d+(?:st|nd|rd|th)|first|second|third)\s+(?:nba\s+)?overall(?:\s+(?:draft\s+)?picks?)?\b",  # codespell:ignore nd - an ordinal suffix
            re.IGNORECASE,
        ),
    ),
    # An honor (ISSUES.md #146): "all star" before "break" is the calendar's
    # (a situation) and before "game" or "weekend" the game itself, and "all
    # nba" or "all defensive" only before "team" or "selection" - "all nba
    # players" is every player; "most improved" only before "player" - "most
    # improved scorer" asks a stat across seasons.
    (
        "award",
        re.compile(
            r"\ball[- ]?stars?\b(?!\s+(?:break|games?|weekend))|\ball-(?:nba|defensive)\b|\ball\s+(?:nba|defensive)\s+(?:(?:1st|2nd|3rd|first|second|third)\s+)?(?:teams?|selections?)\b"
            r"|\bmvps?\b|\bdpoy\b|\broty\b|\brookie\s+of\s+the\s+year\b|\b(?:sixth|6th)\s+man\b"  # codespell:ignore nd - an ordinal suffix
            r"|\bdefensive\s+player\s+of\s+the\s+year\b|\bmost\s+improved\s+player\b|\bawards?\b",
            re.IGNORECASE,
        ),
    ),
    ("birth", re.compile(r"\bborn\b|\bbirth(?:\s?(?:days?|dates?|places?|years?))?\b", re.IGNORECASE)),
    # A player's age asked outright (the feed sample's FS053, FS202): "how
    # old was shaq when he won in miami" was refused as a team no read
    # placed and "... a championship in miami" as the championship, where
    # the age is what no table holds; "active nba players youngest to
    # oldest" likewise. An age as a narrowing ("27 year old", "before
    # turning 33", ``AGE_WORDS``) is the cuts' situation, said by its own
    # sentence. A bare "age" is left alone: "Luka career age by season" is
    # as likely a clipped "average".
    ("age", re.compile(r"\bhow\s+old\b|\b(?:youngest|oldest)\b", re.IGNORECASE)),
    # A player's death: unread, "when did brandon clarke die" would read
    # "when ... brandon clarke" as a teammate's games and answer his line.
    ("death", re.compile(r"\b(?:die|dies|died|death|deceased|passed\s+away)\b", re.IGNORECASE)),
    (
        "height",
        re.compile(
            r"\bhow\s+tall\b|\btall(?:est|er)?\b|\bheights?\b|\binch(?:es)?\b|\b\d\s*(?:ft|feet|foot)\s*\d{1,2}(?:\s*inch(?:es)?)?\b|\b[5-7]['\u2019]\s?\d{1,2}\b|\b[5-7]-(?:foot|ft)\b", re.IGNORECASE
        ),
    ),
    ("jersey", re.compile(r"\bjerseys?\b|\bwear(?:s|ing)?\s+(?:the\s+)?(?:number|no\.?|#)\s*\d+", re.IGNORECASE)),
    ("lead", re.compile(r"\b\d+\+?\s*-?\s*(?:points?|pts?)\s+leads?\b|\b(?:biggest|largest)\s+(?:\w+\s+)?leads?\b|\bblown\s+leads?\b", re.IGNORECASE)),
    ("four-point play", re.compile(r"\b(?:4|four)[- ]?(?:point|pt)\s+plays?\b|\band[- ]ones?\b", re.IGNORECASE)),
    ("wins", re.compile(r"\b\d+[- ]?wins?\s+teams?\b", re.IGNORECASE)),
    # The last minutes of a game (ISSUES.md #388): the plays are on file and
    # nothing narrows a game to its final minutes, and read otherwise it is a
    # floor of minutes played.
    ("clutch", re.compile(r"\b(?:last|final)\s+(?:\d{1,2}|one|two|three|four|five)\s+(?:minutes?|mins?)\b|\bclutch\b", re.IGNORECASE)),
    # A defender's field-goal percentage - the shots he contested, a tracking
    # figure nothing fetches (ISSUES.md #351), never the player's own
    # shooting.
    ("defended shots", re.compile(r"\bdefensive\s+(?:field[\s-]+goal|fg)\s*(?:%|percent(?:age)?|pct)|\bd[\s-]?fg\s*(?:%|pct)|\bdfg\b", re.IGNORECASE)),
    # A betting line (ISSUES.md #118): "ats", the spread, a total's
    # over/under, an underdog or a moneyline - the games hold the score and
    # no line, and each was answered as the plain record or log its other
    # words name ("76ers versus chicago bulls spread last 10 games" listed
    # the meetings). Measured on the 2,710 readings: every
    # "spread" is a line's ("point spread" as a margin of victory is no
    # wording either population holds); "odds" is left alone - "celtics
    # playoff odds" is the power index's projection, and answered so.
    # A player efficiency rating (the feed sample's FS323): no table stores
    # one - ESPN serves it per season from 2002-03 and nothing fetches it
    # (DATA.md, "The absence audit") - and
    # "Cousins player efficiency rating by year" was told a ranking needs a
    # stat. Its abbreviation only in capitals: a lowercase "per" is a unit
    # ("per game") or ambiguous ("jaren jackson per career" is read by the
    # sample's keyer both as the rating and as his line per game).
    ("player efficiency rating", re.compile(r"(?i:\bplayer\s+efficiency\s+ratings?\b)|\bPER\b")),
    # A double team (the feed sample's FS416, FS391): no defensive coverage
    # or tracking is fetched, and "jalen brown vs pacer playoff double team"
    # answered his line over the games, the words unread.
    ("double team", re.compile(r"\bdouble[\s-]?team(?:ed|s|ing)?\b", re.IGNORECASE)),
    # "most ppg without threes": a figure with one of its own parts left out
    # (points less the threes), which nothing computes - never games without
    # a teammate named "threes" (ISSUES.md #449: read as Tree Rollins). Not
    # "without fgm" after a shot count, which asks the games with none made.
    (
        "a figure less one of its parts",
        re.compile(
            r"\b(?:without|excluding|minus|not\s+counting)\s+(?:free[\s-]+throws?|fts?|threes|3s|3[\s-]*pointers?|three[\s-]*pointers?|dunks|layups)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "betting line",
        re.compile(r"\bats\b|\bagainst\s+the\s+spread\b|\b(?:point\s+)?spreads?\b|\bover\s*[/-]\s*under\b|\bo/u\b|\bunderdogs?\b|\bmoney\s?lines?\b|\bbetting\b", re.IGNORECASE),
    ),
)
"""The facts a question can name that no table here holds or nothing
here reads, each with the words that name it, in the order tried. By what
the source serves (``DATA.md``, "The absence audit", which a test holds
these kinds to):

- published by ESPN and not fetched: a draft position, an award, a birth
  date and so an age, a date of death, a height (today's only), a player
  efficiency rating (from 2002-03), a betting line (recent games; not
  supported);
- derivable from what is held, and computed by nothing: a lead within a
  game, a four-point play, an opponent's win total, the last minutes of a
  game, a figure less one of its parts;
- published by neither source: a jersey number by season (held only as a
  dateless snapshot), a defender's field-goal percentage, a double team,
  an All-Star selection as such.

The parser reads the first into the ``fact_not_read`` cause before any
point (:attr:`~association.query.reading.Reading.refused`).

.. versionadded:: 6.0.0

.. versionchanged:: 7.0.0
   An age asked outright, a player efficiency rating and a double team;
   a figure less one of its parts ("most ppg without threes"). A role on a
   team ("second option") is read (:data:`OPTION`) and no longer listed.
   The kinds grouped by what the source serves.
"""
# A team's option by his place (Jeff's ruling, 2027-01-02: the team's Nth
# player by usage rate): an ordinal before "option", a number ("number one
# option", "#2 option"), or a word for the first or the second ("primary",
# "main", "top", "go-to"; "secondary"), and the "go-to guy" himself. "Scoring"
# or "offensive" may stand between: the option is the same man. "Top" and its
# like only in the singular - "top options" asks for several, no place.
_OPTION_ORDINAL = r"1st|2nd|3rd|4th|5th|first|second|third|fourth|fifth"  # codespell:ignore nd - an ordinal suffix
OPTION = re.compile(
    r"(?<![\w#])(?:"
    rf"(?P<ordinal>{_OPTION_ORDINAL})[\s-]+(?P<options>(?:(?:scoring|offensive)\s+)?options?)"
    r"|(?:(?:number|no\.?)\s*|#\s*)(?P<number>[1-5]|one|two|three|four|five)\s+(?P<numbered>(?:(?:scoring|offensive)\s+)?options?)"
    r"|(?P<word>primary|main|top|go[\s-]?to|secondary)\s+(?P<worded>(?:(?:scoring|offensive)\s+)?option)"
    r"|(?P<goto>go[\s-]?to)\s+(?P<guy>guy|player)"
    r")\b",
    re.IGNORECASE,
)
"""A player named by his place among his team's options.

.. versionadded:: 7.0.0
"""
OPTIONS_JOINED = re.compile(rf"\b(?:{_OPTION_ORDINAL})\s*(?:,|/|&|and|or)\s*(?:the\s+)?(?:{_OPTION_ORDINAL})[\s-]+(?:(?:scoring|offensive)\s+)?options?\b", re.IGNORECASE)
"""Two places named over one "option" ("first and second options").

.. versionadded:: 7.0.0
"""
_OPTION_PLACES: dict[str, int] = {
    **dict.fromkeys(("1st", "first", "1", "one"), 1),
    **dict.fromkeys(("2nd", "second", "2", "two", "secondary"), 2),  # codespell:ignore nd - an ordinal suffix
    **dict.fromkeys(("3rd", "third", "3", "three"), 3),
    **dict.fromkeys(("4th", "fourth", "4", "four"), 4),
    **dict.fromkeys(("5th", "fifth", "5", "five"), 5),
}


@dataclass(frozen=True)
class OptionNamed:
    """One of a team's options as the words name him: his ``place``, the
    characters that say it (``place_at``) and the ones that say what he is
    (``option_at``: "option", "scoring option", "guy").

    .. versionadded:: 7.0.0
    """

    place: int
    place_at: tuple[int, int]
    option_at: tuple[int, int]


def option_named(question: str) -> OptionNamed | None:
    """The one option ``question`` names (:data:`OPTION`), or None - for none,
    and for two ("first and second options"), which ask no one place.

    .. versionadded:: 7.0.0
    """
    found = list(OPTION.finditer(question))
    if len(found) != 1 or OPTIONS_JOINED.search(question) is not None:
        return None
    match = found[0]
    group = next(name for name in ("options", "numbered", "worded", "guy") if match.group(name) is not None)
    said = match.group("ordinal") or match.group("number") or match.group("word") or ""
    return OptionNamed(place=_OPTION_PLACES.get(said.lower(), 1), place_at=(match.start(), match.start(group)), option_at=match.span(group))


# Points scored one way - off turnovers, on second chances, on the fast
# break, in the paint - each a figure of its own that its last word is not:
# "toronto raptors points off turnovers" answered the Raptors' turnovers per
# game and "lebron points in the paint" his points, the phrase's other words
# unread (ISSUES.md #456). A team's points in the paint and fast-break points
# are read (the team metrics of those names, ``team_metrics.TEAM_METRICS``);
# every other reading of these phrases is refused by name. Each with the
# team metric that reads it, or None where nothing does.
PLAY_TYPE_POINTS: tuple[tuple[str | None, re.Pattern[str]], ...] = (
    ("points_in_paint", re.compile(r"\b(?:points?|pts?)\s+(?:(?:allowed|given\s+up|scored)\s+)?in\s+(?:the\s+)?paint\b|\bpaint\s+(?:points?|pts?)\b", re.IGNORECASE)),
    ("fast_break_points", re.compile(r"\bfast[\s-]?break\s+(?:points?|pts?)\b", re.IGNORECASE)),
    (None, re.compile(r"\b(?:points?|pts?)\s+off\s+(?:of\s+)?turnovers?\b|\bturnover\s+points\b", re.IGNORECASE)),
    (None, re.compile(r"\b(?:second|2nd)[\s-]+chance\s+(?:points?|pts?)\b", re.IGNORECASE)),  # codespell:ignore nd - an ordinal suffix
)
"""Points scored one way, as worded, each with the team metric that reads
it (``None`` where nothing does).

.. versionadded:: 7.0.0
"""
BENCH_WORD = re.compile(r"\bbench\b", re.IGNORECASE)
"""The word "bench", whole: "bench points" names a figure nothing reads.

.. versionadded:: 6.0.0
"""


# ---------------------------------------------------------------------------
# The parent grammar's words (``parse.PARENT_GRAMMAR``'s rows). Each row of the grammar is a
# predicate over the grammar's text (:data:`GrammarRow`) built from these
# and from the typed values a row asks for where they stand; the table of
# rows, which kinds each applies to and the shape it names, is the parser's.

FINGERPRINT_ROW = row(r"\bfingerprint")
"""A fingerprint asked for.

.. versionadded:: 6.0.0
"""
# "plot" and the shots in either order: "threes by Plot Curry" is "plot curry's threes" reworded.
SHOT_CHART_ROW = row(r"\bshot (chart|map|plot)|\bplot\b.*\b(shots?|threes)\b|\b(shots?|threes)\b.*\bplot\b|\bshots?\b.*\b(chart|plot|map)\b|\bwhere .* shoot")
"""A shot chart asked for.

.. versionadded:: 6.0.0
"""
PERIOD_ROW = row(PERIOD_INTENT_WORDS)
"""A quarter or a half named (:data:`PERIOD_INTENT_WORDS`).

.. versionadded:: 6.0.0
"""
COACH_ROW = row(r"\bcoach")
"""A coach asked about.

.. versionadded:: 6.0.0
"""
COMPARE_VERB_ROW = row(r"\b(compare|compared|comparing|contrast|evaluate|who scores more|who is better|who was better)\b")
"""A compare verb, which owns a pair: two players compared, never their meetings.

.. versionadded:: 6.0.0
"""
MEETING_ROW = row(r"\b(head.to.head|matchup|when they play|meet|vs\.?|versus|against)\b")
"""A pair meeting in words - "vs", "against", a matchup.

.. versionadded:: 6.0.0
"""
ANY_WORDS_ROW = row(r".")
"""Any words at all: the last row of a kind, which names its default.

.. versionadded:: 6.0.0
"""
TEAM_PLAYERS_RANKED_ROW = row(r"(?=.*\b(top \d+|scorers?|rebounders?|passers?|leaders?|players?)\b)(?=.*\b(top|most|best|leaders?)\b)")
"""A team's players ranked: "the knicks' top 5 scorers".

.. versionadded:: 6.0.0
"""
PRESENCE_ROW = row(r"\b(with|without|when|while)\b")
"""A presence word, which the with/without split's rows read.

.. versionadded:: 6.0.0
"""
TEAM_LOG_ROW = row(
    r"\b(game ?log|(last|past|previous|most recent) " + COUNT + r"\b(?!\s+(seasons?|years?|yrs?)\b)|first \d+ games|each game|game by game|differential"
    r"|(first|opening|last|latest|most recent|final) game|(season )?opener)"
)
"""A team's log word, or the window words a team's log row read before
the window tagger typed them, for a form the tagger does not type - never
a count of seasons ("raptors record last 10 season" is the team's record
over its last ten seasons, not a log of ten games: ISSUES.md #372).

.. versionadded:: 6.0.0
"""
STREAK_ROW = row(r"\bstreak")
"""A run of games asked for.

.. versionadded:: 6.0.0
"""
TEAM_GAMES_OVER_SEASONS_ROW = AllOf(
    (
        row(r"\b(last|past|previous|most recent) " + COUNT + r"\s+(seasons?|years?|yrs?)\b"),
        stands("opponent_against", "opponent_versus", "opponent"),
        NoneOf((row(r"\b(record|standings?|wins?|losses|w-?l|win.loss|won|lost|rec|percentage|pct)\b|%"),)),
    )
)
"""A team's games against an opponent over its last N seasons, with no
record word: "hornets on the road vs magic last 2 seasons" is a log of those
meetings, where "raptors record last 10 season" is the record over the
seasons (ISSUES.md #372).

.. versionadded:: 6.0.0
"""
TEAM_RECORD_ROW = row(r"(?=.*\b(record|standings?|wins?|losses|w-?l|win.loss|won|lost|rec|winning (percentage|pct))\b)(?!.*\b(most|fewest|least|best|worst|top|rank)\b)")
"""A team's record, not a ranking of records - "winning percentage" among
its words, as "win percentage" is by its "win" (ISSUES.md #372: "portland
trailblazers winning percentage last 10 seasons" was the team's season
line, which reads one season, and refused the range).

.. versionadded:: 6.0.0
"""
TEAM_OUTLOOK_ROW = row(r"\b(outlook|projections?|projected|on pace|schedule|odds|chances|(vs\.?|versus|against|compared (to|with)) other)\b")
"""A team's outlook: its projection, its odds, its place against the others.

.. versionadded:: 6.0.0
"""
# A team's triple-doubles are its PLAYERS' (a boolean player line), which
# the players' ranking reads under the team - not a team box-score total.
TEAM_DOUBLES_ROW = row(r"\b(triple|double)[ -]?doubles?\b")
"""A team's triple-doubles or double-doubles - its players'.

.. versionadded:: 6.0.0
"""
TEAM_OPTION_ROW = Words(OPTION)
"""A team's option by his place ("the sixers' second option",
:data:`OPTION`): its players ranked.

.. versionadded:: 7.0.0
"""
TEAM_GAMES_PLAYED_ROW = row(r"(?=.*\b(most|least|fewest|top|leaders?)\b)(?=.*(\bgames?\s+played\b|\bgp\b))")
"""A team's players ranked by games played - "most games played for the
knicks in the 2010s", "least games played with lakers" - its players' (ISSUES.md
#408), as its triple-doubles are; never the team's own count of games.

.. versionadded:: 6.0.0
"""
NETPOINTS_ROW = row(r"\bnet ?po?i?nts?\b|\bnetpts\b")
"""NetPoints asked for by name.

.. versionadded:: 6.0.0
"""
# "wins and losses" is the record too: "zach lavine career wins and loss"
# answered his points, rebounds and assists (ISSUES.md #440).
RECORD_ROW = row(r"\b(record|rec|w-?l|win.loss|splits?)\b|\bwin(?:ning)?\s*(?:%|pct\b|percent(?:age)?\b)|\bwins?\s*(?:and|vs\.?|v|&|/|-)\s*loss(?:es)?\b")
"""A player's own record or splits.

.. versionadded:: 6.0.0
"""
PLUS_LINE_WORDS_ROW = row(r"\b\d{1,3}[\s-]*(\+|plus\b|or more\b)")
"""A line at or above a number in words the lines tagger did not type.

.. versionadded:: 6.0.0
"""
LOG_ROW = row(r"\b(game ?log|gamelog|logs?|each game|game by game|box scores?)\b")
"""A game log word: a log is its games, never a record.

.. versionadded:: 6.0.0
"""
PLAYER_LOG_ROW = row(
    r"\b(game ?log|gamelog|logs?|last " + COUNT + r" games|each game|game by game|box scores?|(?<!per )games? (with|where|in which|against|vs)"
    r"|most .* in a game|career high|best game|single game"
    r"|first game|last game|(most recent|latest|previous|final) (\d+ )?games?|first \d+ games|game \d)\b"
)
"""A player's games rather than his line in words: a log word, one game.
The window words stay for a form the window tagger does not type ("final
games"); a typed one stands as the typed value. Not a bare "highest" nor
"how many games/times" (ISSUES.md #544): a superlative names one figure (a
child's high, a best season refused by name) and "how many" a count (a
child's count over a line, or the line's games), never every game listed.

.. versionadded:: 6.0.0
"""
PLAYER_LOG_DATE_ROW = row(r"\b(month of|\d+/\d+|march|january|february|april|december|november|october)\b")
"""A month or a slashed day, which reads a player's games - unless a
per-game word stands beside it (:data:`PER_GAME_ROW`).

.. versionadded:: 6.0.0
"""
PER_GAME_ROW = row(r"\b(averag\w*|avg|ppg|rpg|apg|per game)\b")
"""A per-game word: beside a month or a date, the question is the line
over those games, not their log ("how many points did fox average in
November 2023", ISSUES.md #412).

.. versionadded:: 6.0.0
"""
GAMES_BEFORE_A_VALUE = re.compile(r"(?<!per )\bgames? ", re.IGNORECASE | re.DOTALL)
""""games" with a value right after it - the opponent, in "games against
boston": a player's games with a team set against him.

.. versionadded:: 6.0.0
"""
VERSUS_WORD_ROW = row(r"\b(?:vs\.?|versus|against)\b")
"""A versus word, which sets a player against a team rather than splitting
his games by a companion.

.. versionadded:: 6.0.0
"""
POSITION_LOG_ROW = row(r"\b(log|game ?log)\b")
"""A log asked of a position.

.. versionadded:: 6.0.0
"""
# How many players a season line holds (ISSUES.md #390): "how many players
# averaged 30 ppg in 2026", "how many players average 25+ in 2005" - "how
# many" before players, and a season line as the lines tagger typed it.
PLAYERS_COUNTED_ROW = AllOf((row(r"\bhow\s+many\s+(?:\w+\s+){0,2}players?\b"), stands("line_season")))
"""How many players a season line holds, asked.

.. versionadded:: 6.0.0
"""
LEAGUE_TEAMS_RANKED_ROW = row(
    r"(?=.*\b(team|teams|franchises?)\b|.*\bnba\b.*\b(wins?|loss(?:es)?)\b|.*\b(wins?|loss(?:es)?)\b.*\bnba\b)(?!.*\bplayers?\b)"
    r"(?=.*\b(record|wins|best|worst|most|fewest|per team|allowed|winningest)\b)(?!.*\b(leaders?|points|assists|rebounds|netpoints|netpts)\b)"
)
"""The league's teams ranked. "franchises" and "winningest" too: "winningest
franchises all-time" ranked the league's players by points per game
(ISSUES.md #433). Not "losingest": nothing reads its end, so the teams'
ranking would answer the best records.

.. versionadded:: 6.0.0
"""
TEAM_WORD_ROW = row(r"\b(team|teams|franchise|franchises)\b")
"""A word that names teams as what is ranked - which a count of N-point
games with no subject needs before it is the teams' ranking (ISSUES.md
#394: "most 40 point games in nba history" is the players' count).

.. versionadded:: 6.0.0
"""
LINE_OF_GAMES_ROW = AllOf((Stands(LINE_NUMBERS), row(r"\bgames?\b")))
"""Games kept by a line the lines tagger read - the count's words, which no
ranking of teams holds (ISSUES.md #394). Not a line's number alone: "nba
most 4 point plays" names no games, and reads no line a count keeps.

.. versionadded:: 6.0.0
"""
# A record with no player in it is a team's: "worst record 2025-26" read
# as the league's scorers, the everyone row below.
LEAGUE_RECORD_ROW = row(r"(?=.*\b(record|standings?|w-?l)\b)(?!.*\b(players?|who scored|scorers?)\b)")
"""A record with no player in it: the teams' standings.

.. versionadded:: 6.0.0
"""
WIN_PCT = re.compile(r"\bwin(?:ning)?\s*(?:%|pct\b|percent(?:age)?\b)", re.IGNORECASE)
"""A win percentage named: "win percentage", "winning pct", "win%" - a
team's record as a rate, which no ranking of players reads (ISSUES.md
#428).

.. versionadded:: 6.0.0
"""
LEAGUE_WIN_PCT_ROW = row(r"(?=.*\bwin(?:ning)?\s*(?:%|pct\b|percent(?:age)?\b))(?!.*\b(players?|duos?|teammates?|pairs?|guards?|forwards?|centers?|pg|sg|sf|pf|who scored|scorers?)\b)")
"""A win percentage with no player in it - no "player", no group of players,
no position: the teams' standings, as a record is ("worst win percentage"
read as the league's scorers, ISSUES.md #428). Its own row, since a pair or
a position before a record is the record row's as it stands.

.. versionadded:: 6.0.0
"""
LEAGUE_LOG_ROW = row(r"\b(finals|game ?log)\b")
"""The league's game log, or the Finals'.

.. versionadded:: 6.0.0
"""
LOG_AFTER_A_VALUE = re.compile(r" log\b", re.IGNORECASE | re.DOTALL)
""""log" right after a value - a window of games, in "last game log".

.. versionadded:: 6.0.0
"""
