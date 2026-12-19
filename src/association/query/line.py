"""The lines tagger: the one reader of the lines on a stat a question keeps
the subject's games past (:class:`~association.query.reading.Line`) - "30+
points", "20+ point 5+ assist games", "scores 30", "fouled out", "under 14
fta", "with 25 minutes", "after making one three in the first quarter" -
from the lexicon's words (:mod:`association.query.lexicon`) alone: which of
the lines it reads are the subject's under the key the words ask is the
point reader's (:func:`~association.query.point.lines_under`). It claims the
characters it read (:class:`~association.query.reading.Claim`), each once.
A line inside a companion's phrase ("sixers record when maxey scores 20+
points") is read here as the subject's too - measured, leaving it to the
companion moves one recorded reading ("In his 18th season, how many games
with 40+ points did Lebron James have?": "with 40+ points did Lebron James
have" reads as a companion phrase, the subject is LeBron himself, restored
by the grammar's rules, and the count with no line would turn into a
ranking) - and the two claims fold into one (the companion's holds the
line's); where the companion is a real one, the subject's own line reads
the same number (ISSUES.md, "A companion's line is read as the subject's
too").

One reader of every line, built from the words and never from the model's
stat beside a number: on the 2,710 readings
(``~/association-research/stages/line_family.py``) the model's pair
contradicts the words on every reading holding two or more pairs ("20+
point 5+ assist" as ``stat: assists, threshold: 20``).

.. versionadded:: 6.0.0
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal

from association.query import lexicon
from association.query.lines import measure_column, phrase_line
from association.query.period import which_period
from association.query.reading import Claim, Line, LineOp

if TYPE_CHECKING:
    import re


@dataclass(frozen=True)
class LineCandidate:
    """One line the words state, read with no key: the line (a pair's
    ``keyed`` and ``narrows`` unset - which the key the words ask decides,
    :func:`~association.query.point.lines_under`), where it stands, its
    claim, and how the words state it: ``fouled`` (fouling out: fouls at
    six), ``plus`` ("N+ stat", "N plus stat", "N or more stat"), ``at_least``
    ("at least N stat"), ``bare`` ("N stat"), ``scored`` ("scores N", a
    line on points), ``phrase`` (a floor of minutes or a line under a
    number, :func:`~association.query.lines.phrase_line`), ``stated`` (a
    line over or at a number on a stat, stated by its lead: "more than 40
    points", "exactly 25 fga", "fga = 25"), ``season`` (a line on a player's
    season figure - "averaged 30 ppg", "> 5 apg", "10000 points" - which only
    a ranking of players' seasons reads, ISSUES.md #390).

    .. versionadded:: 6.0.0
    """

    line: Line
    start: int
    claim: Claim
    how: Literal["fouled", "plus", "at_least", "bare", "scored", "phrase", "stated", "season"]
    #: Where the line's number stands, with its plus where the words state
    #: one ("20+", "20 or more"), and how the number is stated (``plus``,
    #: ``at_least`` or ``bare``) - what the choosers read in place of the
    #: words (:class:`LinesNamed`); None for fouling out, which states none.
    number: tuple[int, int, Literal["plus", "at_least", "bare"]] | None = None
    #: Where the line's stat words stand after its number ("points" of
    #: "20+ points", "fta" of "under 14 fta"), or None where the words
    #: state none ("scores 30", fouling out).
    stat: tuple[int, int] | None = None
    #: Where the words that state which way the line faces stand, beside
    #: its number or after its stat ("under", "fewer than", "or fewer" of
    #: "10 points or fewer", "or more" of "10 points or more"), or None.
    lead: tuple[int, int] | None = None
    #: Whether the words set the line on the games themselves - "games with
    #: 2 threes", "2 threes in games", "30 point games" - which a reader of
    #: a player's games narrows by however the line is stated (ISSUES.md #357).
    games: bool = False


@dataclass(frozen=True)
class LineCandidates:
    """Every line the words state (:class:`LineCandidate`), in the
    question's order, before the key the words ask decides which are the
    subject's lines (:func:`~association.query.point.lines_under`).

    .. versionadded:: 6.0.0
    """

    found: tuple[LineCandidate, ...]

    def of(self, *how: str) -> list[LineCandidate]:
        """The candidates stated each of the ways ``how`` names, in order."""
        return [candidate for candidate in self.found if candidate.how in how]


@dataclass(frozen=True)
class LinesRead:
    """The lines the subject's games are kept past, under the key the words
    ask: the :class:`~association.query.reading.Line` values in the
    question's order, the characters read, and the measure a line names
    beside a threshold where the words name one ("scores 30" is points; one
    "N+ stat" pair under a count or a record is that word's column) -
    ``None`` where the model's stat stands.

    .. versionadded:: 6.0.0
    """

    lines: tuple[Line, ...]
    claims: tuple[Claim, ...]
    stat: str | None = None


@dataclass(frozen=True)
class LinesNamed:
    """What the choosers - the grammars and the grammar's rules - read of
    the lines the words state, as typed values, never as words: the first
    line's number (:func:`threshold_named`: a count with no line is a
    ranking), whether a line under a number stands (a count stated as a
    ceiling keeps its key), and where each line's number and stat stand
    (``marks``: ``(start, end, how)``, typed over the question in the
    grammar's text, :class:`~association.query.lexicon.GrammarText`).

    .. versionadded:: 6.0.0
    """

    threshold: int | None
    below: bool
    marks: tuple[tuple[int, int, str], ...]
    stats: tuple[tuple[int, int], ...] = ()

    def numbered(self, question: str) -> lexicon.GrammarText:
        """``question`` with each line's number typed - what the parent
        grammar and the grammar's rules read, which read a stat word as a
        measure's (a team ranking is no player's points).

        .. versionchanged:: 6.0.0
           The grammar's text, where it was the question with each number
           written over by a mark (Phase 4, step 6).
        """
        return lexicon.GrammarText.of(question).typed_over(self._typed(tuple(mark for mark in self.marks if mark[2] != "lead")))

    def marked(self, question: str) -> lexicon.GrammarText:
        """``question`` with each line typed whole - its number, its stat
        and the words that lead a line under a number - what the child
        grammars read: a count of "30+ point games" is the count's words
        around a line, and the line is the lines tagger's.

        .. versionchanged:: 6.0.0
           The grammar's text, where it was the question with each line
           written over by marks (Phase 4, step 6).
        """
        return lexicon.GrammarText.of(question).typed_over((*self._typed(self.marks), *((start, end, "line_stat") for start, end in self.stats)))

    @staticmethod
    def _typed(marks: tuple[tuple[int, int, str], ...]) -> tuple[tuple[int, int, lexicon.TypedKind], ...]:
        """Each line's number or lead as the stretch typed over the question,
        by how the words state it - a line inside another (a bare "14 fta"
        inside "under 14 fta") typed as the plainer one first and the stated
        one over it."""
        return tuple((start, end, _LINE_KINDS.get(how, "line_number")) for start, end, how in sorted(marks, key=lambda mark: mark[2] != "bare"))


#: What each way of stating a line's number, and the words that lead a line
#: under a number, is typed as in the grammar's text.
_LINE_KINDS: dict[str, lexicon.TypedKind] = {"plus": "line_plus", "at_least": "line_at_least", "lead": "line_lead", "season": "line_season"}


def lines_named(question: str) -> LinesNamed:
    """The lines ``question``'s words state, as the choosers read them
    (:class:`LinesNamed`): the number of each line the tagger reads
    (:func:`read_lines`), with its plus where the words state one - the
    stat word and the words before the number ("with", "under", "at
    least", "scores") stay words a grammar may read, as it reads a measure
    by them - and fouling out, which states no number, not marked.

    .. versionadded:: 6.0.0
    """
    found = read_lines(question).found
    marks = (
        *(candidate.number for candidate in found if candidate.number is not None),
        *((*candidate.lead, "lead") for candidate in found if candidate.lead is not None),
        # A season line whole ("averaged 30 ppg"), typed so a row reads it as
        # the tagger's and never by its words (ISSUES.md #390).
        *((candidate.claim.start, candidate.claim.end, "season") for candidate in found if candidate.how == "season"),
    )
    stats = tuple(candidate.stat for candidate in found if candidate.stat is not None)
    return LinesNamed(threshold_named(question), lexicon.BELOW.search(question) is not None, marks, stats)


def threshold_named(question: str) -> int | None:
    """The first line the threshold grammar reads in ``question``'s words -
    fouling out (six fouls), else a number with its stat word ("30+ points",
    "15 reb"), else a number after a scoring verb ("scores 30") - or None.
    What the grammar's rules ask before the lines are read: a count with no
    line is a ranking, a record with none is the with/without split.

    .. versionadded:: 6.0.0
    """
    if lexicon.FOULED_OUT.search(question):
        return lexicon.FOUL_OUT_THRESHOLD
    pairs = lexicon.threshold_pairs(question)
    if pairs:
        return int(pairs[0].group(1))
    scored = lexicon.scored_threshold(question)
    return int(scored.group(1)) if scored is not None else None


def read_lines(question: str) -> LineCandidates:
    """Every line ``question``'s words state, read from the words alone:
    fouling out, each "N stat" pair (stated with a plus, an "at least", or
    bare), a number after a scoring verb where the words hold no pair, and
    a floor of minutes or a line under a number. Which of them are the
    subject's - and which is the shape's own line, and which narrow its
    games - is the key the words ask, decided where the parser writes the
    Reading (:func:`~association.query.point.lines_under`).

    .. versionchanged:: 6.0.0
       Reads no key (Phase 3, step 4, slice (b)): it took a ``LineContext``
       holding what the stages settled the words to ask, and chose the lines
       by it (``THRESHOLD_ASKS``, the count's fouling out, the pair that
       names the stat, the one stated line on a log), which
       :func:`~association.query.point.lines_under` does now.
    """
    found: list[LineCandidate] = []
    fouled = lexicon.FOULED_OUT.search(question)
    if fouled is not None:
        found.append(LineCandidate(Line(measure="fouls", value=lexicon.FOUL_OUT_THRESHOLD, as_typed=fouled.group(0).casefold(), keyed=True), -1, Claim(fouled.start(), fouled.end(), "line"), "fouled"))
    stated = _read_lines_stated(question)
    phrases = _read_lines_phrases(question)
    # A ceiling's own words hold its number and stat ("10 points" of "10
    # points or fewer"): the pair read there sets no line on the games, the
    # ceiling does (ISSUES.md #580).
    ceilings = [(candidate.claim.start, candidate.claim.end) for candidate in phrases if candidate.line.below]
    # A pair inside a stated line ("40 points" of "more than 40 points") is
    # that line's number and stat, not a line of its own at or over it.
    pairs = [match for match in lexicon.threshold_pairs(question) if not any(candidate.claim.start <= match.start() and match.end() <= candidate.claim.end for candidate in stated)]
    found.extend(_read_lines_pairs(question, pairs, ceilings))
    if not pairs:
        scored = lexicon.scored_threshold(question)
        if scored is not None:
            # "scores 30": the verb names the stat, whatever the model filed.
            line = Line(measure="points", value=int(scored.group(1)), as_typed=scored.group(0).casefold(), keyed=True)
            # "scores 30+": the plus is the number's where the verb's line states one.
            number: tuple[int, int, Literal["plus", "at_least", "bare"]] = (scored.start(1), scored.end(), "plus") if scored.end() > scored.end(1) else (scored.start(1), scored.end(1), "bare")
            found.append(LineCandidate(line, scored.start(), Claim(scored.start(), scored.end(), "line"), "scored", number))
    found.extend(phrases)
    found.extend(stated)
    found.extend(_read_season_lines(question))
    return LineCandidates(tuple(_read_lines_given_up(question, found)))


def _read_lines_pairs(question: str, pairs: list[re.Match[str]], ceilings: list[tuple[int, int]]) -> list[LineCandidate]:
    """Each "N stat" pair as a candidate - stated with a plus (before its
    stat or as "or more" after it), an "at least", or bare - with its claim,
    and whether it sets the line on the games (never inside a ceiling's own
    words, ``ceilings``)."""
    found: list[LineCandidate] = []
    # Where each "at least N stat" / "min N stat" lead starts, by its number.
    at_least = {m.span(1): m.start() for m in lexicon.AT_LEAST_PAIR.finditer(question)}
    for match in pairs:
        lead_start = at_least.get((match.start(), match.start() + len(match.group(1))))
        how: Literal["plus", "at_least", "bare"] = "plus" if lexicon.THRESHOLD_PAIR.fullmatch(match.group(0)) is not None else "at_least" if lead_start is not None else "bare"
        # "10 points or more": the words after the stat state the plus
        # (ISSUES.md #580), read and claimed with the pair, typed as a lead.
        or_more = lexicon.OR_MORE_AFTER.match(question, match.end()) if how == "bare" else None
        stated_end = or_more.end() if or_more is not None else match.end()
        line = Line(measure=lexicon.THRESHOLD_WORDS[match.group(2).casefold()], value=int(match.group(1)), as_typed=question[match.start() : stated_end].casefold())
        # The number with its plus ("20+", "20 or more"): up to the stat word, its separator aside.
        number_end = len(question[: match.start(2)].rstrip(" \t-")) if how == "plus" else match.end(1)
        if or_more is not None:
            how = "plus"
        before, after = lexicon.LINE_ON_GAMES_BEFORE.search(question, 0, match.start()), lexicon.LINE_ON_GAMES_AFTER.match(question, stated_end)
        # The claim is every word the line was read by: the lead that states
        # it at least ("at least", "min"), and the words after it that set
        # it on the games ("in games"), which decide how it narrows. The
        # "games" before one ("most games with 15+ assists") is the
        # grammar's to claim, a count's own word, as a count's "score" is.
        start = lead_start if lead_start is not None else match.start()
        end = after.end() if after is not None else stated_end
        claim = Claim(start, end, "line")
        lead = (or_more.start() + len(or_more.group(0)) - len(or_more.group(0).lstrip()), or_more.end()) if or_more is not None else None
        on_games = (before is not None or after is not None) and not any(first <= match.start() and match.end() <= last for first, last in ceilings)
        found.append(LineCandidate(line, match.start(), claim, how, (match.start(1), number_end, how), (match.start(2), match.end(2)), lead, games=on_games))
    return found


def _read_lines_given_up(question: str, found: list[LineCandidate]) -> list[LineCandidate]:
    """Each line the words put on the OPPONENTS' figure - right after a
    given-up verb or "opponents" (:data:`~association.query.lexicon.GIVEN_UP_LINE_LEAD`:
    "allowing 100+ points", "when opponents score 120+") - with ``whose``
    the opponent's and its claim taking the words that make it so, and a
    pair read inside such a line ("100 points" of "allow less than 100
    points") the same (ISSUES.md #426). A game's line only: a season's
    figure is a player's own."""
    given_up: list[tuple[int, int]] = []
    marked: list[LineCandidate] = []
    for candidate in found:
        lead = lexicon.GIVEN_UP_LINE_LEAD.search(question[: candidate.claim.start]) if candidate.how not in ("fouled", "season") else None
        if lead is None:
            marked.append(candidate)
            continue
        given_up.append((candidate.claim.start, candidate.claim.end))
        claim = Claim(lead.start(), candidate.claim.end, candidate.claim.what)
        marked.append(replace(candidate, line=replace(candidate.line, whose="opponent"), claim=claim))
    return [
        replace(candidate, line=replace(candidate.line, whose="opponent"))
        if candidate.line.whose == "own" and candidate.how not in ("fouled", "season") and any(start <= candidate.claim.start and candidate.claim.end <= end for start, end in given_up)
        else candidate
        for candidate in marked
    ]


#: Which way a season line's lead keeps the players (ISSUES.md #390).
_SEASON_LEAD_OPS: dict[str, LineOp] = {
    "over": ">",
    "more than": ">",
    "above": ">",
    "at least": ">=",
    "a minimum of": ">=",
    "with": ">=",
    "under": "<",
    "less than": "<",
    "fewer than": "<",
    "below": "<",
}


def _read_lines_phrases(question: str) -> list[LineCandidate]:
    """The floors of minutes and the lines under a number the words state
    (:data:`~association.query.lexicon.ABOVE`, :data:`~association.query.lexicon.BELOW`),
    each with its number, its stat and the words that lead it - before the
    number ("under 14 fta") or after it ("10 or fewer turnovers")."""
    found: list[LineCandidate] = []
    for pattern, below in ((lexicon.ABOVE, False), (lexicon.BELOW, True)):
        for m in pattern.finditer(question):
            phrase_number = _phrase_number(question, m.start(), m.end())
            lead = (m.start(), m.start() + len(question[m.start() : phrase_number[0]].rstrip())) if below and phrase_number is not None and phrase_number[0] > m.start() else None
            stat = _phrase_stat(question, phrase_number, m.end())
            trailing = lexicon.OR_FEWER.match(question, phrase_number[1] + 1) if below and lead is None and phrase_number is not None else None
            after_stat = lexicon.OR_FEWER_AFTER.search(question, stat[0], m.end()) if below and trailing is None and stat is not None else None
            if trailing is not None:
                # "10 or fewer": the words that keep it under stand after the
                # number, and the stat after them (ISSUES.md #325).
                lead, stat = (trailing.start(), trailing.end() - 1), (trailing.end(), m.end())
            elif after_stat is not None and stat is not None:
                # "10 points or fewer": the words that keep it under stand
                # after the stat (ISSUES.md #580), typed as a lead is.
                lead, stat = (after_stat.start() + len(after_stat.group(0)) - len(after_stat.group(0).lstrip()), after_stat.end()), (stat[0], after_stat.start())
            line, start = phrase_line(m.group(0), below=below), m.start()
            scored = lexicon.SCORED_BEFORE.search(question, 0, m.start()) if line.measure is None else None
            if scored is not None:
                # "How many times did bill Russell score below 10" (the feed
                # sample's FS241): the verb names the stat the phrase does
                # not, where the line was refused as naming none.
                # The line claims the verb it read: the reading turns on it
                # whether or not a rule of the grammar also read it (the
                # count's subject, "bill Russell score", before "bill russell"
                # was a name read whole - ISSUES.md #589).
                line = replace(line, measure="points", as_typed=f"{question[scored.start() : m.start()]}{m.group(0)}".casefold())
            claimed = Claim(scored.start() if scored is not None else m.start(), m.end(), "line")
            found.append(LineCandidate(line, start, claimed, "phrase", phrase_number, stat, lead))
    return found


def _read_season_lines(question: str) -> list[LineCandidate]:
    """The lines on a player's season figure the words state
    (:data:`~association.query.lexicon.SEASON_LINE_AVERAGE`,
    :data:`~association.query.lexicon.SEASON_LINE_PER_GAME`,
    :data:`~association.query.lexicon.SEASON_LINE_TOTAL`,
    :data:`~association.query.lexicon.SEASON_LINE_SEASON_NOUN`,
    :data:`~association.query.lexicon.SEASON_LINE_SEASONS_WITH`, each continued by
    :data:`~association.query.lexicon.SEASON_LINE_NEXT`), as ``season``
    candidates: a line kept on the season's average (``per="season"``) or
    on a total over the span (``per="total"``), its measure None where the
    words name no stat ("average 25+" - the ranking's own). A ranking of
    players' seasons reads them (:func:`~association.query.point.lines_under`);
    no other key does."""
    found: list[LineCandidate] = []
    spans: list[tuple[int, int]] = []
    season: Literal["season", "total"] = "season"
    total: Literal["season", "total"] = "total"
    matches = [(m, season) for m in lexicon.SEASON_LINE_AVERAGE.finditer(question)]
    matches += [(m, season) for m in lexicon.SEASON_LINE_PER_GAME.finditer(question)]
    matches += [(m, total) for m in lexicon.SEASON_LINE_TOTAL.finditer(question)]
    matches += [(m, season) for m in lexicon.SEASON_LINE_SEASON_NOUN.finditer(question)]
    matches += [(m, total) for m in lexicon.SEASON_LINE_SEASONS_WITH.finditer(question)]
    for m, per in sorted(matches, key=lambda each: (each[0].start(), -each[0].end())):
        if any((start <= m.start() and m.end() <= end) or m.start() <= start < m.end() for start, end in spans):
            continue  # the same words read by a longer reading
        groups = {key: value for key, value in m.groupdict().items() if value is not None}
        line = _season_line(question[m.start() : m.end()], groups, per)
        found.append(LineCandidate(line, m.start(), Claim(m.start(), m.end(), "line"), "season"))
        end = m.end()
        while (more := lexicon.SEASON_LINE_NEXT.match(question, end)) is not None:
            start = more.start("n")
            found.append(LineCandidate(_season_line(question[start : more.end()], more.groupdict(), per), start, Claim(start, more.end(), "line"), "season"))
            end = more.end()
        spans.append((m.start(), end))
    return found


def _season_line(typed: str, groups: dict[str, str | None], per: Literal["season", "total"]) -> Line:
    """One season line from its match's groups: the number (a decimal kept
    as one), the way its lead or sign faces (at or over by default), and the
    stat its words name, or None."""
    number = groups.get("n") or groups.get("n2") or "0"
    value: int | float = float(number) if "." in number else int(number)
    sign = groups.get("sign")
    lead = " ".join((groups.get("lead") or groups.get("lead2") or "").casefold().split())
    signs: dict[str, LineOp] = {">": ">", ">=": ">=", "<": "<", "<=": "<="}
    op: LineOp = signs[sign] if sign else _SEASON_LEAD_OPS.get(lead, ">=")
    word = (groups.get("stat") or groups.get("stat2") or "").casefold()
    measure = lexicon.SEASON_LINE_PER_GAME_WORDS.get(word) or lexicon.MEASURE_WORDS.get(word) or lexicon.MEASURE_WORDS.get(word.rstrip("s")) or None
    return Line(measure=measure, op=op, value=value, as_typed=" ".join(typed.casefold().split()), per=per)


def _read_lines_stated(question: str) -> list[LineCandidate]:
    """The lines kept over or at a number on a stat, stated by their lead -
    "more than 40 points", "above 9 rebounds", "exactly 25 field goal
    attempts" (:data:`~association.query.lexicon.LINE_OVER_OR_AT`), "15+
    fga", "at least 15 fga" (:data:`~association.query.lexicon.LINE_AT_LEAST`,
    a threshold spelling's pair inside one left to the pair) - or as "fga
    = 25" (:data:`~association.query.lexicon.EQUALS_LINE`, the longest run
    of words before the sign that names a stat), read on every key a line
    under a number is but a ranking of players' seasons (ISSUES.md #371,
    :func:`~association.query.point.lines_under`)."""
    found = [candidate for candidate in _read_lines_stated_any(question) if candidate.line.measure is not None or lexicon.PERCENTAGE_WORDS.search(candidate.line.as_typed)]
    for m in lexicon.EQUALS_LINE.finditer(question):
        words = m.group(1).split()
        for width in range(len(words), 0, -1):
            measure = measure_column(" ".join(words[-width:]))
            if measure is not None:
                start = m.start(1) + m.group(1).rindex(" ".join(words[-width:]))
                line = Line(measure=measure, op="=", value=int(m.group(2)), as_typed=question[start : m.end()].casefold(), narrows=True)
                found.append(LineCandidate(line, start, Claim(start, m.end(), "line"), "stated", (m.start(2), m.end(2), "bare"), (start, start + len(" ".join(words[-width:])))))
                break
    return found


def _read_lines_stated_any(question: str) -> list[LineCandidate]:
    """The lines stated by a lead or a plus, whatever their words name - the
    caller keeps those naming a stat or a percentage, and leaves the rest
    ("30+ feet", "10+ regular season games") to the words."""
    found: list[LineCandidate] = []
    for m in lexicon.LINE_OVER_OR_AT.finditer(question):
        phrase_number = _phrase_number(question, m.start(), m.end())
        if phrase_number is not None and not m.group(0).casefold().startswith(lexicon.EXACT_LEADS):
            # "more than 30" states a line over a number as "30+" does: typed as one.
            phrase_number = (phrase_number[0], phrase_number[1], "plus")
        # The lead ("more than", "exactly") is the tagger's, typed as a line under a number's lead is.
        lead = (m.start(), m.start() + len(question[m.start() : phrase_number[0]].rstrip())) if phrase_number is not None else None
        found.append(LineCandidate(phrase_line(m.group(0), below=False), m.start(), Claim(m.start(), m.end(), "line"), "stated", phrase_number, _phrase_stat(question, phrase_number, m.end()), lead))
    for m in lexicon.LINE_AT_LEAST.finditer(question):
        if any(m.start() <= pair.start() and pair.end() <= m.end() for pair in lexicon.threshold_pairs(question)):
            continue  # "20+ points", "at least 50 points": the pair's, as it was
        phrase_number = _phrase_number(question, m.start(), m.end())
        if phrase_number is not None:
            phrase_number = (phrase_number[0], phrase_number[1], "at_least" if m.group(0).casefold().startswith("at") else "plus")
        found.append(LineCandidate(phrase_line(m.group(0), below=False), m.start(), Claim(m.start(), m.end(), "line"), "stated", phrase_number, _phrase_stat(question, phrase_number, m.end())))
    return found


def _phrase_stat(question: str, number: tuple[int, int, Literal["plus", "at_least", "bare"]] | None, end: int) -> tuple[int, int] | None:
    """Where the words after a phrase's number stand ("fta" of "under 14
    fta", "minutes" of "with 25 minutes"), or None where none follow it."""
    if number is None:
        return None
    rest = question[number[1] : end]
    start = number[1] + len(rest) - len(rest.lstrip())
    return (start, end) if start < end else None


def _phrase_number(question: str, start: int, end: int) -> tuple[int, int, Literal["plus", "at_least", "bare"]] | None:
    """Where the number of a floor of minutes or a line under a number
    stands in ``question[start:end]`` - its first run of digits, with the
    "+" or the "or more" after it where one stands ("25+ minutes", "20 or
    more minutes")."""
    first = next((at for at in range(start, end) if question[at].isdigit()), None)
    if first is None:
        return None
    last = first
    while last < end and question[last].isdigit():
        last += 1
    if last < end and question[last] == "+":
        return first, last + 1, "plus"
    after = question[last:end]
    words = after.casefold().split()
    if words[:2] == ["or", "more"]:
        more = after.casefold().index("more") + len("more")
        return first, last + more, "plus"
    return first, last, "bare"


def read_period_line(question: str) -> tuple[Line, Claim] | None:
    """The quarter or half a question uses as a condition on which games
    count, as a :class:`~association.query.reading.Line` in that period
    with the claim of the words that said it - or None where the question
    uses none, or words one whose stat the period's line does not rebuild
    (:data:`~association.query.measures.PERIOD_COLUMNS`; the reading names
    that by its ``period_as_condition`` cause). Read by the parser before
    the grammar and the taggers, which blanks its words so the period is not read as the
    one measured. "At least N", "N+", "N or more" and "a"/"an" are at-least
    lines; a bare number ("one three", "10 points") is exactly that many -
    the reading yardstick-v2 F062's key takes (31 games with exactly one
    first-quarter three, not the 36 with one or more) - and the answer says
    "exactly", so the other reading is one word away (Jeff's rule: a
    visible default that can be corrected).

    .. versionadded:: 6.0.0
    """
    from association.query.measures import PERIOD_COLUMNS  # the columns a period's line rebuilds; `measures` imports the reading's types

    match = lexicon.PERIOD_CONDITION.search(question)
    if match is None:
        return None
    number = match.group("n").lower()
    value = int(number) if number.isdigit() else lexicon.CONDITION_NUMBERS[number]
    words = lexicon.CONTENT_SPACES.sub(" ", match.group("stat").lower().strip())
    stat = lexicon.CONDITION_STAT_WORDS.get(words) or lexicon.MEASURE_WORDS.get(words) or lexicon.MEASURE_WORDS.get(f"{words}s")
    if stat is None or stat not in PERIOD_COLUMNS or value < 1:
        return None
    asked = which_period(match.group("period"))
    if asked is None:
        return None
    op: LineOp = ">=" if match.group("least") or match.group("more") or number in ("a", "an") else "="
    return Line(measure=stat, op=op, value=value, period=asked[0], as_typed=match.group(0).casefold()), Claim(match.start(), match.end(), "line")
