"""The Reading: what a question asks, as one typed record, and the whole
record of the decision.

A question is read once - who it is about (the :class:`~association.query.subject.Subject`),
which relation answers it, what it measures, which rows count, over what
scope, in what window, in what shape - and everything after the reading
consumes this record and reads nothing from the question again. The planner
(:func:`association.query.compose.plan.plan`) turns it into the compiler's
point on a relation; the agent logs it as the trace line that says where
every value came from.

The scoping is typed fields, every field a closed type the checkers hold
every construction to: the Reading's own filters (:class:`Filtered`, the
base every planned query inherits too), which are the shape a reading is
recorded and traced in, and by which a decline says each cell as the
words asked it (:func:`cell_facts`).

.. versionadded:: 5.0.0
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import MISSING, dataclass, field, fields, is_dataclass, replace
from enum import StrEnum
from typing import TYPE_CHECKING, Any, ClassVar, Literal, get_args

from association.query import lexicon
from association.query.calendar import AlignmentNarrowing, CalendarNarrowing, parse_alignment, parse_situation

if TYPE_CHECKING:
    from association.query import subject as subject_reading
    from association.query.decisions import Decision
    from association.query.entities import Availability

Shape = Literal["scalar", "rows", "ranking", "comparison", "split", "runs", "chart"]
"""The form of the point's one body, in the target's vocabulary
(``ROADMAP-TYPES.md``, "The shapes"): one number over the whole narrowed set
(``scalar``), one row per game (``rows``), one row per value of what it is
``by`` - an entity over the league (``ranking``), the named subjects
(``comparison``), a dimension of the games (``split``) - the longest runs
of consecutive games one predicate holds along (``runs``), or a drawing
(``chart``). Named by the point reader, with ``by`` and the relation, in
:attr:`Reading.read_as`; the compiler's skeleton (``rows``, ``scalar``,
``grouped``, ``run``, ``pair``, ``chart`` - :class:`~association.query.compose.core.Query`'s)
is derived from the three by the planner
(:func:`~association.query.compose.plan.skeleton_of`).

.. versionadded:: 5.0.0

.. versionchanged:: 5.0.0
   ``run`` and ``pair`` (ROADMAP plan item 6, step (g): ``streak``'s and
   ``player_matchup``'s retired templates); ``chart`` (Phase 2, step 5:
   ``fingerprint``; ``shot_chart``).

.. versionchanged:: 6.0.0
   The target's seven shapes, which the reader names (Phase 3, step 1);
   the compiler's skeleton until then, copied into ``Query.skeleton``.
"""

PointRelation = Literal["player_games", "player_periods", "player_seasons", "team_games", "team_periods", "team_seasons", "team_snapshots", "netpoints", "shots"]
"""The relation a point is read ON, in the target's vocabulary
(``ROADMAP-TYPES.md``, "Query": its ``relation``): a player's or the
league's games, a quarter or half of them (``player_periods``), the season
line (``player_seasons``), a team's games or a quarter of them, a team's own
season (``team_seasons``: its line and its place in the standings), ESPN's
power index for it (``team_snapshots``), NetPoints and the located shots.
Named by the point reader (:attr:`Reading.read_as`). Beside it :data:`Relation`
still says which compiler plans the point and whether its subject is
everyone - the second said again by the typed subject's kind
(:class:`Subject`).

.. versionadded:: 6.0.0
"""


class Aggregate(StrEnum):
    """How the rows are reduced - a closed set, which the planner derives
    (``compose.plan.aggregate_of``, from what the point is read as and its
    measure) and the compiler's readers name by
    member, and the compiler reads by member
    (``compose.core``'s ``_agg`` and ``_scalar_selects``), so no reducer is
    spelled as text on either side. A single game's high is no aggregate:
    it is the ``rows`` shape ordered by the measure; and a rate is the
    per-game one, a ratio of the games' sums (``compose.core.RATES``).
    ``LINE`` is the compiler's alone: each measure per game with the sums a
    player's line is said from (``compose.stats`` asks it of a planned
    point, ``compose.core._line_selects``). A member is its own value as
    text, so a record of one reads as the name it replaced.

    .. versionadded:: 5.0.0

    .. versionchanged:: 6.0.0
       A closed enum where it was a ``Literal`` of names on the point and a
       ``str`` on the compiler's ``Query`` (Phase 4, step 3), with ``LINE``
       the compiler's sixth.
    """

    NONE = "none"
    PER_GAME = "per_game"
    TOTAL = "total"
    COUNT = "count"
    RECORD = "record"
    LINE = "line"


Group = Literal["none", "venue", "starter", "season", "season_type", "month", "month_of_year", "opponent", "won", "player", "presence", "period", "line"]
"""``"none"`` or a key of :data:`~association.query.compose.core.GROUPS` (a
test holds the two to the same names) - or ``"presence"``, the team
relation's own group: a team's games divided by whether named teammates
played (``compose.team.compile_team_presence``)
- or ``"period"``, the player relation's own: each game divided into its
four quarters, one group per quarter over the same games
(``compose.core._compile_by_period``; "Jokic points by quarter").

.. versionadded:: 5.0.0

.. versionchanged:: 5.0.0
   ``presence`` (ROADMAP plan item 6, step (g)); ``period`` (step 2, the
   period relation's leftovers, #162).
"""

Relation = Literal["player", "everyone", "team", "team_seasons", "team_snapshots", "netpoints", "shots"]
"""Which relation answers: one named player's games, the league's, or a
team's - or, for a team's own season, its line and its place in the league
(``team_seasons``: ``team_season_stats`` and the standings), or ESPN's power
index for it (``team_snapshots``: ``team_power_index``), the two team-season
relations of ``ROADMAP-TYPES.md`` ("Query") - or ESPN Analytics' NetPoints
(``netpoints``: a player's season ratings, his play-type fingerprint and a
game's, the declared relation of the same draft).

.. versionadded:: 5.0.0

.. versionchanged:: 5.0.0
   ``team_seasons`` and ``team_snapshots`` (Phase 2, step 4: ``team_stat``,
   ``team_leaderboard`` and ``team_outlook``, whose templates read them);
   ``netpoints`` (Phase 2, step 5: ``player_netpoints`` and ``fingerprint``).
   ``shots`` (Phase 2, step 5): one player's located shots on ``shot_chart``,
   a declared relation with its own reader (``compose.shots``), not ported
   onto the player-games relation (``ROADMAP.md``, "Charts are declared
   shapes").
"""

SubjectKind = Literal["player", "pair", "team", "teams", "position", "everyone", "team_players"]
"""Who a question is about, as one word (:attr:`Subject.kind`): one named
player, two or more (``pair``), a team, two teams meeting, a position group,
the league (``everyone``), or a team's players as a group
(``team_players``: "a Hawks player"). The subject reading decides it
(:func:`~association.query.subject.read_subject`); the point reader reads
the relation a point is on off it and the names beside it.

.. versionadded:: 6.0.0
"""

SeasonType = Literal[2, 3]
"""ESPN's season type: 2 the regular season, 3 the postseason.

.. versionadded:: 5.0.0
"""

Split = Literal["home_away", "starter_bench", "wins_losses", "month", "starter", "bench"]
"""A split the question asks for: the two-sided category, or the one side
("starter", "bench") a filtering reader honors.

.. versionadded:: 5.0.0
"""

SPLIT_KINDS: tuple[str, ...] = ("home_away", "starter_bench", "wins_losses", "month")
"""The splits a player's games divide by, in the order a table shows them
when none is named; a team's games take all but ``starter_bench``.

.. versionadded:: 5.0.0
"""


class ScopeError(ValueError):
    """A slot value the filters cannot hold - a key nothing types, a value of
    the wrong type or outside its closed set, a window of fewer than one
    game. Raised where a typed value is built (each checks its own values)
    or where the model's names and stat come in as slots
    (:meth:`Subject.from_slots`, :meth:`Measure.from_slots`), so
    the question is refused the way a reader's refusal is rather than
    an answer quietly leaving the narrowing out.

    .. versionadded:: 5.0.0
    """


@dataclass(frozen=True, kw_only=True)
class Span:
    """The seasons a question covers and the season type it reads, as the
    words gave them - ``ROADMAP-TYPES.md``'s ``Span``: one value, read by one tagger
    (:func:`~association.query.span.read_span`) and resolved by one step
    per relation (:func:`~association.query.player_relation.span_of`).
    Each field at its default is the part unstated, which the relation
    defaults - no season named is the current one, or every one on record
    for a career; no type named is the regular season.

    The parts are fields rather than one union over ``one | range | career``
    because the words name them separately and the readings hold them
    together: measured on the 2,710 readings, a career beside a
    named season (3, refused as "a career span and the 2001 season at
    once"), a career beside a range (8, the range wins), both season types
    beside a season (4), a range (3) or a career (8). A union would have to
    pick, and the relation is what picks, with its refusal where it cannot.

    .. versionadded:: 6.0.0
    """

    #: One season the words named ("2023-24", "last season", "in 2019"):
    #: the year it ends in. None where none was named - never a default.
    season: int | None = None
    #: The season type the words named - the postseason (3) where they
    #: said so, the regular season (2) otherwise - or None where no reader
    #: settled it (filters built from a slot dict naming none).
    season_type: SeasonType | None = None
    #: Both season types read together: named outright ("including the
    #: playoffs", "regular season and playoffs"), or none named on a "last
    #: N games" log, which reads the newest games whatever their type.
    #: ``season_type`` stays 2 beside it, never 3, so a reader of the type
    #: alone never narrows to the postseason.
    both: bool = False
    #: Every season on record ("career", "all time", "ever", "all his
    #: playoff games", "since he joined the league"), or implied: a count
    #: of a player's games with no season, a pair's record, a tenure.
    career: bool = False
    #: The first season of a range ("since 2015", "the 2010s", "the past
    #: two seasons", "from 2019-20 to 2023-24"), every season from it on.
    since: int | None = None
    #: The inclusive last season of a range (a decade, "2019-20 to
    #: 2023-24") - only ever beside ``since``.
    until: int | None = None

    #: The span's three cells, the ones a relation's cell table declares
    #: (``player_relation.RELATION_SCOPING``, ``team_relation.TEAM_RELATION_SCOPING``)
    #: and :meth:`cells` reports a value as setting: every season on record
    #: (``career``), a range of seasons bounded at one or both ends
    #: (``range``: ``since``, and ``until`` beside it), and both season
    #: types read together (``both``). A named season and a season type
    #: are not cells: every relation reads them, and nothing steps aside
    #: for or refuses one.
    CELLS: ClassVar[frozenset[str]] = frozenset({"career", "range", "both"})

    @property
    def named(self) -> bool:
        """Whether the words said which seasons: a season, a career or a range."""
        return self.season is not None or self.career or self.since is not None

    @property
    def stated(self) -> frozenset[str]:
        """Which parts the words gave - ``season``, ``career``, ``range``,
        ``postseason``, ``both`` - and so which the relation defaults. The
        regular season named outright is not told from the default: every
        reader reads it as the default, and nothing says it was asked."""
        parts = {name for name, held in (("season", self.season is not None), ("career", self.career), ("range", self.since is not None), ("both", self.both)) if held}
        if self.season_type == 3:
            parts.add("postseason")
        return frozenset(parts)

    def cells(self) -> frozenset[str]:
        """The span cells this value sets (:attr:`CELLS`): what a relation's
        table must honor, or step aside or refuse for."""
        return frozenset(cell for cell, held in (("career", self.career), ("range", self.since is not None or self.until is not None), ("both", self.both)) if held)

    def over_career(self) -> Span:
        """This span read over every season: a name narrowed over a career
        (an ordinal season, a date that names its own game) - the career
        set and the one season dropped, the range and the type kept."""
        return replace(self, career=True, season=None)

    def without_range(self) -> Span:
        """This span with no range: what a read that takes the season or
        the career alone covers (the league's longest run, the
        with/without split's teammates) - the planner has refused the range
        for it before it is read."""
        return replace(self, since=None, until=None)

    def as_career(self) -> Span:
        """This span with the career set and nothing else moved - what a
        count of a player's games, a tenure or "ever" implies where no
        season was named."""
        return replace(self, career=True)


@dataclass(frozen=True, kw_only=True)
class Window:
    """Which rows a read keeps and from which end, as the words gave them -
    ``ROADMAP-TYPES.md``'s ``Window``: one value, read by one tagger
    (:func:`~association.query.window.read_window`) and cut by one step per
    relation (:func:`~association.query.player_relation.relation_window`,
    which both relations read). Each field at its default is the part
    unstated, which each reader defaults - no count is its own default
    (ten games for a log, five for a ranking), no end is the newest.

    The parts are fields rather than the draft's ``order: recent | first |
    top | bottom``, because the readings hold them apart: measured on the
    2,710 readings (``~/association-research/stages/window_family.py``),
    a count stands with no end 102 times ("top 5", a history's seasons,
    "last 10 home games" on a reader with no window of its own) and an end
    never stands without a count (0); "top" and "bottom" name no end of the
    SPAN (a ranking's own rank word says which end of the ranking), so the
    grammar reads them as the count alone. ``rank`` is a team ranking's
    own parameter (86 readings, four values), ``by`` the one measure a
    ranking of games over a yes/no stat is ordered by (2, both "points").
    The point's ``offset`` was 0 on every reading and is gone.

    .. versionadded:: 6.0.0
    """

    #: Which end of the span the rows are taken from, where the words said:
    #: the newest ("last 10 games", "his last game") or the oldest ("first
    #: 5 games", "the season opener"). None for a bare count ("top 5") and
    #: for a count of seasons - never a default. An end with no count is
    #: every row of the span from that end ("for each game" on a log,
    #: ISSUES.md #402), up to the readers' one cap.
    order: Literal["recent", "first"] | None = None
    #: How many rows the words asked for: games, or seasons for a history
    #: (``of``). None where none was named; never below 1.
    count: int | None = None
    #: What ``count`` counts: ``"games"``, or ``"seasons"`` where a history
    #: reads "the past 5 years" as its count of seasons
    #: (:data:`~association.query.point.LIMIT_COUNTS_SEASONS`).
    of: Literal["games", "seasons"] = "games"
    #: Which end of a team ranking was asked for ("most", "fewest", "best",
    #: "worst"; :data:`~association.query.lexicon.RANK_WORDS`), which the
    #: team-season readers resolve against the metric.
    rank: Literal["most", "fewest", "best", "worst"] | None = None
    #: The measure a ranking of the games over a yes/no stat is ordered by
    #: ("the highest scoring triple doubles": ``"points"``), which the
    #: compiler's boolean-game ranking reads and the season-line ranking's
    #: reader steps aside for.
    by: str | None = None
    #: Which place of a ranking of a team's players was asked for ("second
    #: option": 2), the row the answer names beside the ones around it. No
    #: cell: it narrows nothing, and the parser refuses a place no ranking
    #: reads (``option_unread``).
    #:
    #: .. versionadded:: 7.0.0
    place: int | None = None

    #: The window's two cells, the ones a relation's cell table declares
    #: (``player_relation.RELATION_SCOPING``, ``team_relation.TEAM_RELATION_SCOPING``)
    #: and :meth:`cells` reports a value as setting: a window of N at one
    #: end of the span (``window``: an ``order``, with its count), and the
    #: measure a boolean-game ranking is ordered by (``ranked_by``). A bare
    #: count is not a cell: each reader takes it as its own parameter (how
    #: many rows, runs, meetings or seasons to show; the games relations
    #: read it as the newest N), and nothing steps aside for or refuses one.
    CELLS: ClassVar[frozenset[str]] = frozenset({"window", "ranked_by"})

    def __post_init__(self) -> None:
        # The one range rule every reader already keeps: a count below 1 is
        # no window at all (the readers clamp it to their default), so a
        # producer writing one has a bug to say out loud.
        if self.count is not None and self.count < 1:
            raise ScopeError(f"scope limit {self.count} is below 1")
        if self.place is not None and self.place < 1:
            raise ScopeError(f"a ranking's place {self.place} is below 1")

    @property
    def named(self) -> bool:
        """Whether the words asked for a window at all: an end or a count."""
        return self.order is not None or self.count is not None

    def cells(self) -> frozenset[str]:
        """The window cells this value sets (:attr:`CELLS`): what a relation's
        table must honor, or step aside or refuse for."""
        return frozenset(cell for cell, held in (("window", self.order is not None), ("ranked_by", self.by is not None)) if held)


MinimumUnit = Literal["games", "attempts", "other"]
"""What a stated qualifier counts: games played, shot attempts, or another
word no ranking qualifies by (:class:`Minimum`).

.. versionadded:: 6.0.0
"""


@dataclass(frozen=True, kw_only=True)
class Minimum:
    """A ranking's qualifier as the question states it - "minimum 100 games
    played", "at least 300 gp", "with at least 400 attempts", "with atleast
    1000 fg attempted" - ``ROADMAP-TYPES.md``'s ``Minimum`` (the draft
    Reading's ``minimum``, "a qualifier the question states"; ISSUES.md
    #377). Read by the
    window tagger (:func:`~association.query.window.read_minimum`, over
    :data:`~association.query.lexicon.MINIMUM`), kept by the key's reading
    on the keys that rank players
    (:func:`~association.query.point.minimum_under`), and applied by the
    ranking that qualifies by its unit - the season line's
    (``compose.rankings``, where the metric's qualifying column counts it)
    or the game-level ranking (games); the point reader refuses one no
    ranking of the point applies by a cause naming the floor asked
    (``ranking_floor_unit``). A stated minimum is what the words asked, so
    the answer says it as such and records no ``minimum`` decision: the
    default qualifier is the decision (``notes.DECISION_KINDS``).

    No cell: a qualifier narrows no games, it keeps a ranking's players.

    .. versionadded:: 6.0.0
    """

    #: The number the words state.
    count: int
    #: What it counts (:data:`MinimumUnit`).
    unit: MinimumUnit
    #: Which attempts, where the words say ("fg", "3pt", "ft", "ts";
    #: :data:`~association.query.lexicon.MINIMUM_OF`) - None for a games
    #: floor and for attempts of no named kind.
    of: str | None = None
    #: The unit's words as typed ("games played", "gp", "fg attempted",
    #: "attempts") - what a refusal names.
    word: str = ""

    def __post_init__(self) -> None:
        if self.count < 0:
            raise ScopeError(f"a stated minimum of {self.count} is below 0")


#: The eight cuts by their cell names, in the order a decline names them
#: (:data:`CELL_ORDER`).
_CUT_ORDER: tuple[str, ...] = ("opponent", "tenure", "venue", "date", "situation", "game_n", "season_n", "round")


@dataclass(frozen=True, kw_only=True)
class Situation:
    """A circumstance the words put the games under, as the reader read it
    (``ROADMAP-TYPES.md``'s ``Calendar``, ``DateRange``, the alignment half
    of its ``Opponent``, and its ``Unsupported`` for the rest): the words
    as typed (``text``: "on tuesdays", "in march", "vs the west", "since
    january 31st", "overtime", "18 year old"), and what they parse to -
    the calendar narrowing (``calendar``: a weekday, a month, a holiday,
    every game from a day of the season on, or from one date on across
    seasons; the draft's ``DateRange`` is those last two kinds), or the
    conference or division the opponent is in (``alignment``), or neither,
    which the relation refuses by the words (an age, overtime, a return
    from injury: nothing in the warehouse narrows by them). Parsed once,
    where the words are read (:func:`situation_of`); the relations read
    the parsed halves and never the words again.

    One value for the three rather than three cells, because the cell the
    relations declare is the ``situation``: measured on the 2,710
    readings (``~/association-research/stages/cuts_family.py``),
    96 carry one - 42 a calendar narrowing, 21 an alignment, 33 neither.

    .. versionadded:: 6.0.0
    """

    text: str
    calendar: CalendarNarrowing | None = None
    alignment: AlignmentNarrowing | None = None

    @property
    def read(self) -> bool:
        """Whether the words name a narrowing a relation applies: a calendar
        narrowing or an alignment. False is the situation a relation
        refuses by value."""
        return self.calendar is not None or self.alignment is not None


@dataclass(frozen=True, kw_only=True)
class PlayoffRound:
    """A round of the postseason as the words named it - ``ROADMAP-TYPES.md``'s
    ``Round``: the words as typed (``text``: "finals", "2013 final", "west
    finals", "eastern conference semifinals", "ecf"), and what they read
    as - the round by number (``number``: 1 the first round, 2 the
    conference semifinals, 3 the conference finals, 4 the Finals) and, for
    a round inside one conference, the conference the words named
    (``conference``). ``number`` is None where the words name the rounds
    AROUND one ("before the finals", "playoffs vs finals"), which nothing
    narrows to: the relation refuses it by value, as it does a situation
    nothing reads. Read once, where the words are read
    (:func:`~association.query.cuts.read_cuts`); the relations narrow by
    ``real_games.playoff_round`` and ``playoff_conference``, each game's
    place in its postseason's bracket (``fetch/repairs/real_games.py``).

    .. versionadded:: 7.0.0
    """

    text: str
    number: int | None = None
    conference: lexicon.Conference | None = None

    def __post_init__(self) -> None:
        if self.number is not None and not 1 <= self.number <= 4:
            raise ScopeError(f"a playoff round is 1-4, not {self.number}")
        if self.conference is not None and self.number in (None, 4):
            raise ScopeError("the Finals cross the conferences: no conference names one")

    @property
    def read(self) -> bool:
        """Whether the words name one round a relation narrows to."""
        return self.number is not None


@dataclass(frozen=True, kw_only=True)
class Cuts:
    """Which games of a span a read sees, as the words gave them -
    ``ROADMAP-TYPES.md``'s ``Opponent``, ``Tenure``, ``Venue``, ``OnDate``,
    ``DateRange``, ``Calendar``, ``Round``, ``GameOfSeries`` and
    ``SeasonOfCareer``: one value, read by
    one tagger (:func:`~association.query.cuts.read_cuts`) from the words -
    the opponent and the tenure taken from the subject reading, the one
    reader of who stands against or beside the subject - and applied by one
    step per relation (:func:`~association.query.player_relation.scoped_games`,
    :func:`~association.query.team_relation.team_games`). Each field at its
    default is the cut unstated: every game of the span.

    The parts are fields rather than the draft's nine types, because the
    readings hold them together and a relation applies each as one more
    clause over the same rows: measured on the 2,710 readings
    (``~/association-research/stages/cuts_family.py``), an opponent beside
    a venue 32 times, a round beside a situation 5, a game of a series
    beside a round 3 and beside an opponent 2, a date beside its own month 4.

    .. versionadded:: 6.0.0
    """

    #: The team the subject is set against, as the subject reading read it
    #: from the words ("vs the pistons"; :func:`~association.query.subject.read_subject`):
    #: the name, which the relation resolves against the span's season.
    opponent: str | None = None
    #: The team the player played FOR ("as a starter for Miami"), a tenure
    #: the subject reading writes beside him (``subject._apply_own_team``);
    #: the relation keeps the games he played for it.
    tenure: str | None = None
    #: Where the games were played, where the words said one side: at home
    #: or on the road. Both at once is a split, not a cut.
    venue: Literal["home", "away"] | None = None
    #: One calendar day, ``YYYY-MM-DD`` - a game named outright ("march
    #: 17", "november 11 2019"), the year fixed by the season the words name
    #: or the current one, never on a career question.
    date: str | None = None
    #: A circumstance the games are under: a calendar narrowing, an
    #: alignment of the opponent, or words nothing reads (:class:`Situation`).
    situation: Situation | None = None
    #: A playoff round (:class:`PlayoffRound`): the round the words named
    #: ("finals", "first round", "west finals"), which implies the
    #: postseason, or the rounds around one, which nothing narrows to.
    round: PlayoffRound | None = None
    #: One game of each playoff series ("game 4"), which the relation
    #: numbers by date within the series.
    game_n: int | None = None
    #: A season named by its place in the player's career ("his 18th
    #: season"), settled to a year once he is known.
    season_n: int | None = None

    #: The eight cuts, each under its own name: the ones a relation's cell
    #: table declares (``player_relation.RELATION_SCOPING``,
    #: ``team_relation.TEAM_RELATION_SCOPING``) and :meth:`cells` reports a
    #: value as setting. A ``tenure`` and an ordinal ``season_n`` are one
    #: player's, not the team relation's.
    CELLS: ClassVar[frozenset[str]] = frozenset(_CUT_ORDER)

    @property
    def named(self) -> bool:
        """Whether the words cut the span at all."""
        return bool(self.cells())

    def cells(self) -> frozenset[str]:
        """The cuts this value sets (:attr:`CELLS`): what a relation's table
        must honor, or step aside or refuse for."""
        return frozenset(name for name in _CUT_ORDER if getattr(self, name) is not None)


def situation_of(text: str) -> Situation:
    """The :class:`Situation` ``text`` names: its words, and the calendar
    narrowing or - read only where there is none, as the relations read it
    - the alignment they parse to. The cuts tagger's one reader of it.

    .. versionadded:: 6.0.0
    """
    calendar = parse_situation(text)
    return Situation(text=text, calendar=calendar, alignment=None if calendar is not None else parse_alignment(text))


@dataclass(frozen=True, kw_only=True)
class Period:
    """What a read SEES of each game, as the words gave it -
    ``ROADMAP-TYPES.md``'s ``Reading.period`` ("a quarter or half"): one
    value (a quarter 1-4 - or an overtime period by number, 5 and up, which
    the relation labels and nothing reads from the words - or a half, 1-2),
    read by one tagger
    (:func:`~association.query.period.read_period`) and applied by one step
    per relation (:func:`~association.query.player_relation.apply_period`,
    ``team_relation._team_games_apply_period``), which narrows every read
    to the period's line of each game rather than to which games are read.
    None on the Reading is the whole game.

    One cell, ``period``, not two: measured on the 2,710 readings
    (``~/association-research/stages/period_family.py``), 120 carry one - 79
    quarters and 41 halves, never both - and the two relations apply a
    quarter and a half through one step (``narrow_periods``). A decline
    says the quarter or half asked ("the 2nd half", :func:`cell_facts`).

    .. versionadded:: 6.0.0
    """

    #: Which one, by number: the quarter (1-4; 5 and up an overtime period,
    #: as ``period_label`` names it) or, with ``half``, the half (1-2).
    number: int
    #: Whether ``number`` counts halves rather than quarters.
    half: bool = False

    #: The family's one cell, which both relations' tables declare
    #: (``player_relation.RELATION_SCOPING``, ``team_relation.TEAM_RELATION_SCOPING``).
    CELLS: ClassVar[frozenset[str]] = frozenset({"period"})

    def __post_init__(self) -> None:
        if isinstance(self.number, bool) or not isinstance(self.number, int):
            raise ScopeError(f"scope period={self.number!r} is not a whole number")
        if self.half and self.number not in (1, 2):
            raise ScopeError(f"scope half={self.number!r} is not one of (1, 2)")

    def narrowing(self) -> tuple[tuple[int, ...], str] | None:
        """The periods of each game this value narrows a read to, and how
        an answer names them - ``((3, 4), "2nd half")``, ``((5,),
        "overtime")`` - or None for a number no game has a period for
        (outside 1-10), which the period readers decline by name."""
        if self.half:
            return _HALF_PERIODS[self.number], f"{ordinal_word(self.number)} half"
        if 1 <= self.number <= 10:
            return (self.number,), period_label(self.number)
        return None

    def cells(self) -> frozenset[str]:
        """The one cell this value sets (:attr:`CELLS`)."""
        return self.CELLS


LineOp = Literal[">=", ">", "<=", "<", "="]
"""How a line compares a stat to its number (``player_games.MEASURE_OPS``
holds the same five as SQL).

.. versionadded:: 6.0.0
"""

LinePer = Literal["game", "season", "total"]
"""What a line's figure is (:attr:`Line.per`): one game's (``game``), a
player's average per game over the span - a season, or a career on a
career ranking (``season``: "averaged 30 ppg") - or his total over it
(``total``: "10000 points in his career").

.. versionadded:: 6.0.0
"""


@dataclass(frozen=True, kw_only=True)
class Line:
    """A stat reached, missed or equaled in a game, as the words gave it -
    ``ROADMAP-TYPES.md``'s ``Line(measure, op, value, who, period)``: "30+
    points", "under 14 fta", "with 25 minutes", "scores 30", "fouled out"
    (fouls at six), "one three in the first quarter". One value for a line
    wherever it stands - the subject's, a companion's ``reached`` role, a
    period's condition. Whose line it is lives where the value does: on
    the :class:`Filtered` it is the subject's, on a :class:`Companion` the
    companion's (the draft's ``who``).

    Built from the words, never from the model's stat beside a number:
    measured on the 2,710 readings
    (``~/association-research/stages/line_family.py``), in 11 of them the
    model's pair contradicts the words ("20+ point 5+ assist" as ``stat:
    assists, threshold: 20``).

    .. versionadded:: 6.0.0
    """

    #: The column the words name (a :data:`~association.query.lexicon.MEASURE_WORDS`
    #: value), a boolean measure, or None where the words name no stat a
    #: game can be kept under ("under 25 years old", "below 8000"): the
    #: relation refuses such a line by its words (``line_names_no_stat``).
    measure: str | None
    op: LineOp = ">="
    #: The number: a count of the stat (a boolean measure's line holds True).
    value: int | float | bool = 1
    #: The quarter or half the line is read in, where the words put it in
    #: one ("after making one three in the first quarter"); None for the
    #: whole game.
    period: Period | None = None
    #: The characters the line was read from, as typed and casefolded
    #: ("20+ points", "under 14 fta"): what a refusal quotes. Empty for a
    #: line built by hand rather than read.
    as_typed: str = ""
    #: Whether the shape is KEYED on this line - a count of the games over
    #: it, a record above and below it, a run holding it, a high ranked by
    #: its stat (the draft's ``line(Line)`` dimension, ``Runs.line``): read
    #: into the point's predicate by the shape's reader.
    keyed: bool = False
    #: Whether the RELATION narrows the games by this line as a filter: a
    #: phrase kept under or over a number ("under 14 fta", "with 25
    #: minutes"), or one of two or more "N+ stat" pairs on one game ("20+
    #: point 5+ assist games"). A line that is neither keyed nor narrowing is read
    #: and applied by nothing but the league's multi-line listing - the
    #: second and later bare "N stat" lines of "20 pts, 10 reb, 5 ast"
    #: (ISSUES.md, "A second bare line on a count is dropped").
    narrows: bool = False
    #: What the line's figure is (:data:`LinePer`): one game's, where the
    #: relation keeps the games past it; or the season line's - a player's
    #: average or total over the span - which a ranking of players' seasons
    #: keeps the players past (``season_line``, ISSUES.md #390). A season
    #: line is neither keyed nor narrowing, and holds a decimal ("3.5
    #: assists").
    per: LinePer = "game"
    #: Whose figure the line is on (:data:`MeasureWhose`): the subject's
    #: own, or what its opponents had - "allowing 100+ points", "when they
    #: gave up 120 points", "when opponents score 120+" (ISSUES.md #426),
    #: a line one game's figure only. A relation that reads none sets the
    #: ``opponent_line`` cell, which it refuses.
    whose: MeasureWhose = "own"

    #: The family's two cells on the subject's own lines, the ones a
    #: relation's cell table declares (``player_relation.RELATION_SCOPING``)
    #: and :meth:`Filtered.cells` reports a value as setting: a line the
    #: relation narrows the games by (``line``: a phrase kept under or over
    #: a number, or two or more "N+ stat" pairs on one game) and a line in
    #: a quarter or half (``period_line``). A single "N+ stat" line under a
    #: count, a record, a streak or a high is that shape's OWN line, read
    #: into the point's predicate rather than applied by the relation, and
    #: sets no cell - as the ``threshold`` slot never did.
    CELLS: ClassVar[frozenset[str]] = frozenset({"line", "period_line"})
    #: The cell a season line sets (:attr:`per` not ``game``): a ranking of
    #: players' seasons takes it beyond its relation's table
    #: (``player_relation.RELATION_SCOPING_EXCLUDED``), and no reader of the
    #: games relation honors it.
    SEASON_CELLS: ClassVar[frozenset[str]] = frozenset({"season_line"})
    #: The cell a line on the opponents' figure sets (:attr:`whose`): the
    #: team relation's alone, which reads the other side of each game; a
    #: player's games have no opponents' figure to keep (ISSUES.md #426).
    OPPONENT_CELLS: ClassVar[frozenset[str]] = frozenset({"opponent_line"})

    def __post_init__(self) -> None:
        if self.op not in (">=", ">", "<=", "<", "="):
            raise ScopeError(f"line op {self.op!r} is not one of ('>=', '>', '<=', '<', '=')")
        if isinstance(self.value, bool):
            return
        if self.per != "game":
            if not isinstance(self.value, (int, float)) or self.keyed or self.narrows or self.period is not None or self.whose != "own":
                raise ScopeError(f"a season line ({self.as_typed!r}) is a number on the season's figure, keyed on nothing and narrowing no games")
            return
        if not isinstance(self.value, int):
            raise ScopeError(f"line value {self.value!r} is not a whole number")

    @property
    def below(self) -> bool:
        """Whether the line keeps games under its number ("under 14 fta",
        "at most 5 turnovers")."""
        return self.op in ("<", "<=")

    @property
    def minutes_phrase(self) -> bool:
        """Whether the line is a floor of minutes read on every reader
        ("with 25 minutes", "30+ mins"; :data:`~association.query.lexicon.ABOVE`)
        rather than a line the threshold grammar reads."""
        return self.measure == "minutes" and self.op == ">=" and self.period is None

    @property
    def pair(self) -> bool:
        """Whether the words carried a plus ("20+ points", "36 plus
        rebounds", "30 or more points"; :data:`~association.query.lexicon.THRESHOLD_PAIR`) -
        two or more of them on one game are lines the relation narrows by,
        where one alone is the shape's own line."""
        return self.period is None and self.op == ">=" and not self.minutes_phrase and lexicon.THRESHOLD_PAIR.fullmatch(self.as_typed) is not None

    def as_predicate(self) -> tuple[str, str, Any]:
        """The ``(measure, op, value)`` triple the compiler reads
        (:attr:`Reading.predicates`); a line naming no stat has none."""
        if self.measure is None:
            raise ScopeError(f"a line on no stat ({self.as_typed!r}) is no predicate")
        return (self.measure, self.op, self.value)


Predicate = Literal["played", "absent", "started", "bench", "reached"]
"""What a companion did in the games asked about (``player_games.CONDITION_PREDICATES``
holds the same five on the relation's side).

.. versionadded:: 6.0.0
"""


@dataclass(frozen=True, kw_only=True)
class Companion:
    """A player named beside the subject with the role the question gives him
    in the games asked about - ``ROADMAP-TYPES.md``'s ``Companion(player,
    side, predicate)``:
    "without KD" (``absent``), "when Embiid and Paul George play"
    (``played``), "when Embiid starts" (``started``), "with Tatum off the
    bench" (``bench``), "in games Maxey had 20+ points" (``reached``, with
    his :class:`Line`), "most points by curry vs lebron" (``played`` on the
    ``opponent``'s side). One value in place of three slots - ``with_player``
    (the with/without split's names), ``without`` (the teammates absent) and
    ``conditions`` (every other role, typed as ``ConditionSpec``) - read by
    ONE reader, the subject reading (``subject.read_subject``: the name by
    its position in the phrase, the role by the phrase's own words), written
    onto the Reading by ``subject.apply_subject``, and resolved by one step per
    relation (``player_relation._condition_from_slot``, the with/without
    split's ``presence`` read).

    .. versionadded:: 6.0.0
    """

    #: The name as the question spells it (a near spelling kept as typed:
    #: "without zzyzx" is refused by that name, never answered as though
    #: nobody had been named).
    player: str
    #: Whose games he was in: the subject's own (a teammate), or the
    #: opponent's (a player after "vs"/"against").
    side: Literal["own", "opponent"] = "own"
    predicate: Predicate = "played"
    #: A ``reached`` companion's line ("scores 20+ points"); None for any
    #: other role.
    line: Line | None = None

    #: The family's one cell on the companions, which both relations' tables
    #: name (``player_relation.RELATION_SCOPING``): a player beside the
    #: subject with a role. No table honors or refuses one role without the
    #: others, so one cell, which a decline says by each companion's name
    #: and role (:func:`cell_facts`).
    CELLS: ClassVar[frozenset[str]] = frozenset({"companion"})

    def __post_init__(self) -> None:
        if not isinstance(self.player, str) or not self.player.strip():
            raise ScopeError(f"a companion needs a player, got {self.player!r}")
        if self.side not in ("own", "opponent"):
            raise ScopeError(f"companion side {self.side!r} is not one of ('own', 'opponent')")
        if self.predicate not in ("played", "absent", "started", "bench", "reached"):
            raise ScopeError(f"companion predicate {self.predicate!r} is not one of ('played', 'absent', 'started', 'bench', 'reached')")
        if (self.line is not None) != (self.predicate == "reached"):
            raise ScopeError(f"a reached companion carries a line and no other role does, got {self!r}")

    @property
    def absent(self) -> bool:
        """Whether he sat the games out on the subject's own side - the
        ``without`` slot's reading, which the relation bounds to his tenure."""
        return self.predicate == "absent" and self.side == "own"

    def to_slot(self) -> dict[str, Any]:
        """The ``conditions`` entry the trace records this companion as: the
        player, the side, the predicate, and a reached role's stat and
        threshold."""
        line = {}
        if self.line is not None:
            line = {key: value for key, value in (("stat", self.line.measure), ("threshold", self.line.value)) if value is not None}
        return {"player": self.player, "side": self.side, "predicate": self.predicate, **line}


MeasureHow = Literal["per_game", "total", "per_100", "per_90"]
"""How a measure is asked for: a figure per game, a season total, a rate per
100 possessions (the one adjusted form NetPoints has), or per 90 - a unit
nothing here holds, kept so the refusal names it.

.. versionadded:: 6.0.0
"""

MeasureWhose = Literal["own", "opponent"]
"""Whose figure a measure is: the subject's own, or what it gave up ("points
allowed" is the opponent's points).

.. versionadded:: 6.0.0
"""

MeasureSide = Literal["offense", "defense", "total"]
"""The side of the ball a NetPoints measure or a fingerprint is asked on.

.. versionadded:: 6.0.0
"""


@dataclass(frozen=True, kw_only=True)
class Measure:
    """What a question asks about - ``ROADMAP-TYPES.md``'s
    ``Measure(key, how, whose, category, side)``: one value. The ``key`` is one of the catalog's
    (:data:`association.query.measure.CATALOG`), which says how the measure
    is read on each relation - as a game column or a derived measure, as the
    season line's column, as a ranking's metric, as a team's metric - and
    what it is called; every spelling of a measure is a lookup into it
    (:func:`association.query.measure.key_of`).

    Measured on the 2,710 readings
    (``~/association-research/stages/measure_family.py``): a ``stat`` on
    1,004 readings in 69 spellings - 23 the model's, 37 the words', and the
    team metrics' alias texts for the rest ("fgm", "ppg", "defensive
    rating") - the model's key and the words' disagreeing on 58 (the words
    won every one, as the stages wrote them), a key no catalog held on 24
    (``shot_distance``, a sentinel the ranking refuses by; ``games_played``;
    the given-up keys), a rate on 13, a per-game log on 38, a side on 1, a
    shot value on 13 (every one 3, beside a stat naming the same shots on 5),
    columns beside a ranking on 7, a run's kind on 6.

    .. versionadded:: 6.0.0
    """

    #: The catalog's key (:data:`association.query.measure.CATALOG`), or
    #: None where the words or the model named a measure no catalog holds
    #: (``as_typed`` says what), or where the question says something about
    #: its measure (a unit, a side, which shots, a run's result, the columns
    #: beside a ranking) without naming which.
    key: str | None = None
    #: How the reader wrote the measure: the model's key, the grammar's,
    #: a stage's spelling or a team metric's alias text as the words had it
    #: - what a refusal prints ("no team metric for stat 'ppg'"). None where
    #: no measure was named.
    as_typed: str | None = None
    #: How the figure is asked for (:data:`MeasureHow`); None where the
    #: words say nothing and the reader's default applies.
    how: MeasureHow | None = None
    #: The unit's words, as the ``rate`` slot carried them ("per 100", "per
    #: possession", "/ 90", "total"): the cell a relation honors or refuses
    #: by name (:attr:`CELLS`), and what the refusal quotes. None where the
    #: unit is the key's own (a NetPoints rate folded into its metric).
    unit: str | None = None
    whose: MeasureWhose = "own"
    #: NetPoints only: the side of the ball a fingerprint or a rating is
    #: asked on.
    side: MeasureSide | None = None
    #: The shots relation only: which shots a chart or a distance is about
    #: (1, 2 or 3). The measure's rather than a cell of the relation,
    #: because a stat naming the same shots arrives beside it ("threes" is
    #: 3-pointers made AND shot value 3) and the relation reads the value
    #: first, then the stat (``compose.shots.shot_value_of``).
    shot_value: Literal[1, 2, 3] | None = None
    #: NetPoints only: one of the play-type categories a fingerprint's
    #: metric is of (``nba.netpoints.FINGERPRINT_CATEGORIES``' own
    #: spellings: ``two_pt``, ``assist``, ...), where a metric of one was
    #: named outright (``assist_o_net_pts``); None otherwise.
    category: str | None = None
    #: A run's result (the streak shape): True for a run of wins, False for
    #: losses, read from the words ("losing streak", "skid"), written on
    #: every run and read by the run's reader only where no stat line is.
    won: bool | None = None
    #: The columns a ranking asks to see beside its measure ("with their
    #: rebounds and assists", "the team they play for"): catalog keys, or
    #: ``team``.
    beside: tuple[str, ...] = ()

    #: The family's one cell a relation's table declares and a decline
    #: names: ``rate``, a unit asked for - honored by the season-line
    #: ranking (a season total, a NetPoints metric's per-100 form; a unit the
    #: metric has no form of refused by name) and the team compiler's
    #: unnarrowed total, refused by every other reader as the slot was.
    CELLS: ClassVar[frozenset[str]] = frozenset({"rate"})

    def __post_init__(self) -> None:
        if self.as_typed is not None and (not isinstance(self.as_typed, str) or not self.as_typed.strip()):
            raise ScopeError(f"measure as_typed {self.as_typed!r} is not text")
        if self.how is not None and self.how not in ("per_game", "total", "per_100", "per_90"):
            raise ScopeError(f"measure how {self.how!r} is not one of ('per_game', 'total', 'per_100', 'per_90')")
        if self.whose not in ("own", "opponent"):
            raise ScopeError(f"measure whose {self.whose!r} is not one of ('own', 'opponent')")
        if self.side is not None and self.side not in ("offense", "defense", "total"):
            raise ScopeError(f"scope side={self.side!r} is not one of ('offense', 'defense', 'total')")
        if self.shot_value is not None and (isinstance(self.shot_value, bool) or self.shot_value not in (1, 2, 3)):
            raise ScopeError(f"scope shot_value={self.shot_value!r} is not one of (1, 2, 3)")

    @property
    def named(self) -> bool:
        """Whether the question named a measure at all (``as_typed``), known
        to the catalog or not."""
        return self.as_typed is not None

    def cells(self) -> frozenset[str]:
        """The cell this value sets (:attr:`CELLS`): ``rate`` where a unit
        was asked for that the key did not fold in."""
        return frozenset({"rate"}) if self.unit is not None else frozenset()

    @classmethod
    def from_slots(cls, slots: Mapping[str, Any]) -> Measure | None:
        """The measure the seven slot values name (the parser reads the
        model's stat through it): the ``stat`` resolved through the
        catalog (:func:`association.query.measure.key_of`), ``rate`` as
        the unit and its reading, ``per_game`` as the per-game ``how``,
        ``side``, ``shot_value``, ``fields`` as ``beside``, ``kind`` as
        ``won``. None where every one is absent."""
        from association.query.measure import key_of  # the catalog; `measure` imports this module's types

        stat, rate, per_game = slots.get("stat"), slots.get("rate"), slots.get("per_game")
        side, shot_value, fields, kind = slots.get("side"), slots.get("shot_value"), slots.get("fields"), slots.get("kind")
        if not any((stat, rate, per_game, side, shot_value, fields, kind)):
            return None
        key, whose, keyed_side, keyed_how, category = key_of(stat) if stat else (None, "own", None, None, None)
        how: MeasureHow | None = keyed_how
        if rate:
            how = _how_of_unit(rate)
        elif per_game:
            how = "per_game"
        return cls(
            key=key,
            as_typed=stat or None,
            how=how,
            unit=rate or None,
            whose=whose,
            side=side or keyed_side,
            shot_value=shot_value or None,
            category=category,
            won=None if kind is None else kind != "loss",
            beside=tuple(fields or ()),
        )


_UNIT_HOW: tuple[tuple[str, MeasureHow], ...] = (("total", "total"), ("90", "per_90"), ("100", "per_100"), ("possession", "per_100"), ("adjusted", "per_100"))


def _how_of_unit(unit: str) -> MeasureHow | None:
    """The reading of a unit's words (the ``rate`` slot's value): a season
    total, per 90, per 100 possessions in any of its spellings; None for a
    unit nothing here reads ("per_36"), which the cell still carries."""
    for word, how in _UNIT_HOW:
        if word in unit.casefold():
            return how
    return None


@dataclass(frozen=True)
class Subject:
    """Who a read is about - ``ROADMAP-TYPES.md``'s ``Subject(kind, names,
    position, of_team)``: one value for the names and the position group. Written
    by the subject reading alone (:func:`~association.query.subject.apply_subject`,
    over what the grammar's rules settled from it), and read by the point reader and
    the relations' readers - who the read narrows to; resolving a name
    against the warehouse stays where each is read.

    ``kind`` is the reading's (:data:`SubjectKind`). ``players`` are the
    players the read is about, as the reading settled them - the question's
    own spelling of a name the model completed, a span the model copied and
    nothing placed, the player a count's grammar names where the model
    dropped him, the companion whose line a team's record is keyed on - in
    the question's order: ONE is the player a reader reads (:attr:`player`),
    two or more a comparison or a pair. ``teams`` the same for teams: one is the team the
    read is about, or whose players it ranks (the draft's ``of_team``: "most
    points by a 76ers power forward"), or a team named beside a player that
    the reading placed nowhere (:attr:`team`); two or more are teams the
    model's names list (:meth:`from_slots` - the parser never writes one:
    0 of the 2,710 readings), and two
    teams meeting are the first team and the games' opponent
    (:attr:`Cuts.opponent`), as the relations apply them. ``position`` is
    the position group the words name ("centers", "a shooting guard";
    :data:`~association.query.lexicon.POSITION_WORDS`' codes), which the
    league's own reads narrow to - on a point, only the moves that honor
    one carry it (``point._everyone_point``).

    The names are fields beside the kind rather than the draft's one
    ``names`` tuple, and the kind is the reading's rather than what the
    names say, because the readings hold them apart: measured on the 2,710
    readings (``~/association-research/stages/subject_family.py``),
    players and a team together on 43 (22 team records keyed on a
    companion's line, 21 a team named beside a player that nothing placed),
    a player under a ``team`` kind on 23, a player under ``everyone`` on 11
    (the grammar's subject a count or a high settles where the reading named
    nobody), a team beside a position group on 9, a position group under a
    ``player`` kind on 1; a list of teams never (players: 1,439 one, 122
    two, 1 three; teams: 382 one), so the count says whether one player or
    several is read. No cell: no relation table
    declares, honors or refuses a name - a reader narrows to whom it is
    about, and a name nothing resolves is the relation's refusal
    (:attr:`CELLS`).

    .. versionadded:: 6.0.0
    """

    kind: SubjectKind = "everyone"
    players: tuple[str, ...] = ()
    teams: tuple[str, ...] = ()
    position: str | None = None

    #: The family's cells: none. Who a read is about is what the relation
    #: reads, not a narrowing its cell table could honor or refuse; a
    #: position group narrows the league's own read (``league_games``'s
    #: ``position``) and is honored or not by the point reader, by shape.
    CELLS: ClassVar[frozenset[str]] = frozenset()

    def __post_init__(self) -> None:
        """Hold the kind to :data:`SubjectKind`, each name to non-blank text
        and the position to a group :data:`~association.query.lexicon.POSITION_GROUPS`
        holds."""
        if self.kind not in _SUBJECT_KINDS:
            raise ScopeError(f"subject kind {self.kind!r} is not one of {sorted(_SUBJECT_KINDS)}")
        for name, names in (("players", self.players), ("teams", self.teams)):
            if not isinstance(names, tuple) or not all(isinstance(each, str) and each.strip() for each in names):
                raise ScopeError(f"subject {name}={names!r} is not a tuple of names")
        if self.position is not None and self.position not in lexicon.POSITION_GROUPS:
            raise ScopeError(f"subject position {self.position!r} is not one of {sorted(lexicon.POSITION_GROUPS)}")

    @property
    def player(self) -> str | None:
        """The one player the read is about - None where it names none, or
        two or more (a comparison, a pair)."""
        return self.players[0] if len(self.players) == 1 else None

    @property
    def team(self) -> str | None:
        """The one team the read is about or narrows to - None where it
        names none, or two or more."""
        return self.teams[0] if len(self.teams) == 1 else None

    @property
    def named(self) -> bool:
        """Whether a player or a team is named at all."""
        return bool(self.players or self.teams)

    @classmethod
    def from_slots(cls, slots: Mapping[str, Any]) -> Subject:
        """The subject four slot values name (the parser reads the model's
        names through it): ``player`` then ``players`` as the players,
        ``team`` then ``teams`` as the teams, each name once, the kind
        what they hold - two or more players a ``pair``, one a ``player``,
        then two or more teams ``teams``, one a ``team``, else
        ``everyone``. A position is no slot: a reading writes it."""
        players = tuple(dict.fromkeys(_slot_names(slots.get("player")) + _slot_names(slots.get("players"))))
        teams = tuple(dict.fromkeys(_slot_names(slots.get("team")) + _slot_names(slots.get("teams"))))
        return cls(kind=_kind_named(players, teams), players=players, teams=teams)

    def without_position(self) -> Subject:
        """This subject with no position group: what a point that honors
        none reads (``point._read_point``)."""
        return replace(self, position=None) if self.position is not None else self


_SUBJECT_KINDS: frozenset[str] = frozenset(get_args(SubjectKind))


def _slot_names(raw: Any) -> tuple[str, ...]:
    """The names one slot value holds - a name, or a list of names - each
    stripped of nothing, blanks left out (a blank is the slot absent)."""
    if raw is None:
        return ()
    names = [raw] if isinstance(raw, str) else list(raw)
    return tuple(name for name in names if isinstance(name, str) and name.strip())


def _kind_named(players: tuple[str, ...], teams: tuple[str, ...]) -> SubjectKind:
    """The kind a slot dict's names say, a player before a team (the
    reading's own precedence: a named subject is the narrower claim)."""
    if len(players) >= 2:
        return "pair"
    if players:
        return "player"
    if len(teams) >= 2:
        return "teams"
    if teams:
        return "team"
    return "everyone"


@dataclass(frozen=True)
class Claim:
    """The characters of the question one reader rule read - ``start`` and
    ``end`` as a slice of the question, and ``what`` it read them as
    (``season``, ``season_type``, ``career``, ``range``, ``asked`` - what
    the words ask - ...).
    A tagger claims each span it read once, as its patterns matched it; a
    grammar's row, a rule over the whole question, the point reader and a
    refusal claim what the pattern that decided matched
    (:func:`~association.query.lexicon.read_spans`), never a wildcard's
    characters. Two claims over one word fold
    or join into one (:func:`~association.query.span.claimed`), and the
    content words nothing claimed are the Reading's :attr:`Reading.unread`.

    .. versionadded:: 6.0.0
    """

    start: int
    end: int
    what: str


#: The typed filters' field names, in the order :meth:`Filtered.filters`
#: hands them in and a record holds them.
_FILTER_FIELDS: tuple[str, ...] = ("who", "cuts", "companions", "lines", "measure", "span", "split", "period", "window", "minimum")


def _set_fields(value: Any) -> Any:
    """``value`` as what it sets: a dataclass as the fields away from their
    defaults (each the same way), a tuple as the list of its values so
    shown, anything else as it is (:meth:`Filtered.stated`)."""
    if isinstance(value, tuple):
        return [_set_fields(each) for each in value]
    if not (is_dataclass(value) and not isinstance(value, type)):
        return value
    out: dict[str, Any] = {}
    for f in fields(value):
        got = getattr(value, f.name)
        default = f.default if f.default is not MISSING else (f.default_factory() if f.default_factory is not MISSING else MISSING)
        if got != default:
            out[f.name] = _set_fields(got)
    return out


@dataclass(frozen=True, kw_only=True)
class Filtered:
    """What narrows the answer, one typed field per family: who the read is
    about, which games, who stands beside the subject, the lines on a stat,
    what is measured, the seasons, the split, the period and the window -
    the fields the Reading (:class:`Reading`) and every planned query
    (``compose.core.Query``, ``compose.team.TeamQuery``, ...) hold as their
    own. A field at its default (None, empty, False) is the family absent -
    the reading every reader already takes of a falsy value (:meth:`cells`
    asks whether each typed value sets its cells, and the split whether it
    is truthy). The names are here too, as the question gave them; resolving
    them against the warehouse happens where each is read.

    Never held as a record of its own: a reader of the filters takes the
    Reading or the query itself.

    .. versionadded:: 6.0.0
    """

    #: Who the read is about: one typed value (:class:`Subject` - the kind,
    #: the players, the teams, the position group), written by the subject
    #: reading alone. The Reading's ``subject`` is the subject reading's own
    #: record.
    who: Subject = field(default_factory=Subject)
    #: Which games of the span: one typed value (:class:`Cuts`).
    cuts: Cuts = field(default_factory=Cuts)
    #: Who stands beside the subject, each with his role: one typed value
    #: per player (:class:`Companion`), written by the subject reading alone.
    companions: tuple[Companion, ...] = ()
    #: The lines on a stat the subject's games are kept past (:class:`Line`),
    #: in the question's order.
    lines: tuple[Line, ...] = ()
    #: What is measured: one typed value (:class:`Measure`), None where the question says
    #: nothing about its measure (a line's own measure is the :class:`Line`'s).
    measure: Measure | None = None
    #: When: the seasons and the season type, one typed value
    #: (:class:`Span`).
    span: Span = field(default_factory=Span)
    split: Split | None = None
    #: What a read sees of each game: one typed value (:class:`Period`, a
    #: quarter or a half), None for the whole game.
    period: Period | None = None
    #: Which rows are kept, and from which end: one typed value
    #: (:class:`Window`).
    window: Window = field(default_factory=Window)
    #: A ranking's qualifier as the question states it (:class:`Minimum`),
    #: None where it states none - the ranking's default is the reader's
    #: decision. No cell (ISSUES.md #377).
    minimum: Minimum | None = None

    #: Every cell a scope can set, by name: each typed family's
    #: (:attr:`Span.CELLS`, :attr:`Window.CELLS`, :attr:`Cuts.CELLS`,
    #: :attr:`Period.CELLS`, :attr:`Line.CELLS`, :attr:`Companion.CELLS`,
    #: :attr:`Measure.CELLS`) and the split's one, ``split`` - the role
    #: family's, whose value (:data:`Split`, a closed set of names) is not
    #: typed yet; a subject is no cell (:attr:`Subject.CELLS`). What the two
    #: relation tables and each shape's row speak of, and nothing else.
    CELLS: ClassVar[frozenset[str]] = Span.CELLS | Window.CELLS | Cuts.CELLS | Period.CELLS | Line.CELLS | Line.SEASON_CELLS | Line.OPPONENT_CELLS | Companion.CELLS | Measure.CELLS | {"split"}

    def filters(self) -> dict[str, Any]:
        """The ten typed values by field name - what a Reading hands the
        query it is planned into, and a reading built from another's
        filters starts from.

        .. versionadded:: 6.0.0
        """
        return {name: getattr(self, name) for name in _FILTER_FIELDS}

    def stated(self) -> dict[str, Any]:
        """The filters away from their defaults, by field, each typed value as
        the fields it sets (a nested value the same way) - what the trace
        prints. A tuple of values prints each so; a sequence or a value with
        nothing set is left out.

        .. versionadded:: 6.0.0
        """
        out: dict[str, Any] = {}
        for name, value in self.filters().items():
            shown = _set_fields(value)
            if shown not in (None, False, (), [], {}):
                out[name] = shown
        return out

    def cells(self) -> frozenset[str]:
        """Every cell this scope sets (:attr:`CELLS`): what the shape a point
        is planned as must state, or its relation's table carry, or the
        planner refuse or the reader step aside for
        (:func:`~association.query.compose.plan.cells_unhonored`).

        .. versionchanged:: 6.0.0
           Every family's cells and the split's (Phase 3, step 2's closing
           slice); the line family's alone until then, the rest read beside
           it by ``unhonored_cells`` and ``cell_set`` family by family.
        """
        held = set(self.span.cells()) | self.window.cells() | self.cuts.cells() | self._line_cells()
        if self.period is not None:
            held |= self.period.cells()
        if self.measure is not None:
            held |= self.measure.cells()
        if self.split:
            held.add("split")
        return frozenset(held)

    def _line_cells(self) -> frozenset[str]:
        """The line family's cells this scope sets (:attr:`Line.CELLS`,
        :attr:`Companion.CELLS`): ``line`` where a line the relation
        narrows by stands on the whole game, ``period_line`` where one
        stands in a quarter or half, ``companion`` where anyone stands
        beside the subject."""
        held = set()
        if any(line.period is None and line.narrows for line in self.lines):
            held.add("line")
        if any(line.period is not None for line in self.lines):
            held.add("period_line")
        if any(line.per != "game" for line in self.lines):
            held.add("season_line")
        if any(line.whose == "opponent" for line in self.lines):
            held.add("opponent_line")
        if self.companions:
            held.add("companion")
        return frozenset(held)


#: The order a decline names a point's cells in: the span, the window, the
#: cuts, the period, the lines, the companions, the split, the unit.
CELL_ORDER: tuple[str, ...] = ("career", "range", "both", "window", "ranked_by", *_CUT_ORDER, "period", "line", "period_line", "season_line", "opponent_line", "companion", "split", "rate")
"""Every cell a point can set (:meth:`Filtered.cells`), in the order a
decline names them (:func:`cell_facts`).

.. versionadded:: 6.0.0
"""


def cell_facts(scope: Filtered, cell: str) -> dict[str, Any]:
    """What the words asked under ``cell`` on ``scope``, as the plain facts a
    decline is said with (``say.cell_phrase``): the cell's name and its
    typed value's parts - the window's end and count, the range's first and
    last season, the opponent, the lines, the companions and their roles -
    never a name that is no field or cell (ISSUES.md #281).

    .. versionadded:: 6.0.0
    """
    facts: dict[str, Any] = {"cell": cell}
    span, window, cuts = scope.span, scope.window, scope.cuts
    if cell == "range":
        facts.update(since=span.since, until=span.until)
    elif cell == "window":
        facts.update(order=window.order, count=window.count, of=window.of)
    elif cell == "ranked_by":
        facts.update(by=window.by)
    elif cell == "situation":
        facts.update(words=cuts.situation.text if cuts.situation is not None else None)
    elif cell == "round":
        facts.update(value=cuts.round.text if cuts.round is not None else None)
    elif cell in _CUT_ORDER:
        facts.update(value=getattr(cuts, cell))
    elif cell == "period" and scope.period is not None:
        facts.update(number=scope.period.number, half=scope.period.half)
    elif cell in ("line", "period_line", "season_line", "opponent_line"):
        facts.update(lines=_cell_lines(scope, cell))
    elif cell == "companion":
        facts.update(companions=[{"player": c.player, "side": c.side, "predicate": c.predicate} for c in scope.companions])
    elif cell == "split":
        facts.update(split=scope.split)
    elif cell == "rate":
        facts.update(unit=scope.measure.unit if scope.measure is not None else None)
    return facts


def _cell_lines(scope: Filtered, cell: str) -> list[dict[str, Any]]:
    """The lines a line cell holds, as a decline's plain facts: the ones the
    relation narrows by on the whole game (``line``), in a quarter or half
    (``period_line``), or on the season's figure (``season_line``)."""
    if cell == "season_line":
        return [_line_facts(line) for line in scope.lines if line.per != "game"]
    if cell == "opponent_line":
        return [_line_facts(line) for line in scope.lines if line.whose == "opponent"]
    return [_line_facts(line) for line in scope.lines if (line.period is not None) == (cell == "period_line") and (line.narrows or cell == "period_line")]


def _line_facts(line: Line) -> dict[str, Any]:
    """One line as a decline's plain facts: the words it was read from, its
    stat, way and number, and the period it stands in."""
    period = None if line.period is None else {"number": line.period.number, "half": line.period.half}
    facts = {"as_typed": line.as_typed, "measure": line.measure, "op": line.op, "value": line.value, "period": period}
    if line.whose != "own":
        facts["whose"] = line.whose
    return facts if line.per == "game" else {**facts, "per": line.per}


def cell_set(scope: Filtered, cell: str) -> bool:
    """Whether ``scope`` sets ``cell`` (:meth:`Filtered.cells`) - a cut by its
    cell name (:attr:`Cuts.CELLS`: ``tenure``, not ``own_team``), every other
    cell by its name: the one reading of a cell name against the filters, for a
    reader that lists the relation's cells it reads apart (the shot
    readers' narrowing check) and the planner's one check
    (:func:`~association.query.compose.plan.cells_unhonored`).

    .. versionadded:: 6.0.0
    """
    return cell in scope.cells()


CAUSES: frozenset[str] = frozenset(
    {
        "shot_distance_ranking",
        "no_ranking_measure",
        "ranking_floor_unit",
        "minimum_unranked",
        "ranking_unit",
        "no_career_ranking",
        "needs_stat",
        "unknown_stat",
        "needs_threshold",
        "line_is_a_companions",
        "threshold_needs_stat",
        "threshold_counts_every_game",
        "line_names_no_stat",
        "line_on_a_percentage",
        # A line a shape is keyed on that faces another way than at or over
        # its number, which every reader but the team's record compares
        # ">=" (ISSUES.md #410).
        "keyed_line_compared",
        "season_line_unread",
        "seasons_counted",
        "needs_line",
        "career_place_needs_player",
        "needs_subject",
        "team_streak_of_stat",
        "matchup_needs_two",
        "no_period_stat",
        "no_coach_table",
        "too_short",
        "championship",
        "window_ends_contradict",
        "window_per_season",
        "fact_not_read",
        "own_seasons_window",
        "periods_together",
        "own_alignment",
        "no_player_reading",
        "denied_role",
        "opponent_not_read",
        "playoff_round",
        "non_calendar_situation",
        "period_stat",
        "period_as_condition",
        "team_period_stat",
        "bench_points",
        "team_boolean_count",
        "cannot_honor",
        "no_reading_of_point",
        # A word of meaning the reading defaulted past
        # (:attr:`Reading.defaulted`), one kind per class.
        "unread_number",
        "unread_stat",
        "unread_window",
        "unread_date",
        "unread_comparison",
        # A team-season reader's declines, said by the
        # planner as the shapes' own are (ShapeDeclined).
        "no_team_metric",
        "team_seasons_unsummed",
        "team_venue_unsplit",
        "since_record_unsplit",
        # A team named as its own opponent (ISSUES.md #277).
        "own_opponent",
        # A read that needs a name the reading has none of.
        "name_missing",
        # A reader's own declines, each by its cause.
        "span_and_season",
        "no_season_column",
        "franchise_career_ranking",
        # Words that ask for no shape a reader reads.
        "no_shape",
        # The point reader's declines, causes it refuses by.
        "period_relations_question",
        "team_relations_question",
        "team_only_question",
        "no_subject_reading",
        # A team named beside a player that no read placed
        # (ISSUES.md #436).
        "team_not_read",
        # The best single season across years,
        # which no league read ranks.
        "single_season_ranking",
        # A ranking of players whose words name
        # no measure it reads (ISSUES.md #421), never the points default.
        "ranking_needs_stat",
        # A question that names nobody the reading could
        # place and asks no ranking (ISSUES.md #448).
        "subject_not_read",
        # A team's or a position's players asked with no
        # ranking word and no stat: a roster, which no reader lists.
        "roster_not_read",
        # One player's best single season across his
        # career, which no reader takes (decision D13's remainder).
        "own_best_season",
        # Two measures combined by an arithmetic
        # word, which no measure reads (ISSUES.md #424).
        "measures_combined",
        # A player named by his place among a team's options where nothing
        # reads the place.
        "option_unread",
    }
)
"""The closed set of causes a point reading refuses by (:class:`Cause.kind`),
each named for the fact that is missing (AGENTS.md, "A refusal names the
missing thing, never only the slot"):

- a league-wide ranking by shot distance, which nothing ranks
  (``shot_distance_ranking``); a ranking by a named stat the relation has
  no measure for (``no_ranking_measure``: ``stat``); a ranking floor in a
  unit no ranking applies (``ranking_floor_unit``: ``unit``, ``count``); a
  floor stated for a point that ranks no players (``minimum_unranked``:
  ``unit``, ``count``); a
  season-line ranking in a unit its metric has no form of
  (``ranking_unit``: ``metric``, ``rate``); a career ranking of a metric
  the season line ranks season by season only (``no_career_ranking``:
  ``metric``);
- a shape over a line on a stat - a single-game high, a record or a count
  of games over a line, a streak, a log kept past a number - with no stat
  read (``needs_stat``: ``shape``), a stat with no per-game column
  (``unknown_stat``: ``shape``, ``stat``), a stat with no number
  (``needs_threshold``: ``shape``, ``stat``), a record whose one line is
  a companion's, not the subject's (``line_is_a_companions``: ``shape``,
  ``player``, ``companion``, ``line``; ISSUES.md #359), a number with no stat
  (``threshold_needs_stat``: ``shape``, ``threshold``), a number every
  game clears (``threshold_counts_every_game``: ``shape``,
  ``threshold``), a below/above phrase naming no stat
  (``line_names_no_stat``: ``phrase``, ``side``), or one on a percentage,
  which no game's box score holds (``line_on_a_percentage``: ``phrase``,
  ``side``, ISSUES.md #371), or a line the shape is keyed on facing another
  way than at or over its number, which its reader compares ``>=``
  (``keyed_line_compared``: ``phrase``, ``side``, ISSUES.md #410);
- a ranking of players' seasons stating a line on the season's average or
  a career total on a figure the season line holds no column of
  (``season_line_unread``: ``words``, ISSUES.md #390), or counting a
  player's seasons over a figure no season line holds (``seasons_counted``:
  ``words``, ISSUES.md #391);
- a league-wide count with no line read at all (``needs_line``); an
  ordinal season with no player to be a place in (``career_place_needs_player``:
  ``season_n``); a record over a line with neither a player nor a team
  (``needs_subject``: ``shape``); a team's run of a stat line
  (``team_streak_of_stat``: ``stat``); a matchup without exactly two
  players (``matchup_needs_two``: ``names``); a quarter's or half's figure
  the period's line does not rebuild (``no_period_stat``: ``stat``);
- a question about a coach, which no table here holds (``no_coach_table``:
  ``unanswerable``, the shape nothing reads);
- a question too short to be one, refused unread before the normalizer is
  asked (``too_short``: ``asked``, the words as typed - the parser's
  :func:`~association.query.parse.too_short`);
- a refusal the words come to before any reader runs
  (:attr:`Reading.refused`): a championship, which no table holds
  (``championship``: ``shape``), both ends of the span named at once
  (``window_ends_contradict``: ``ends``, the words of each), a window of
  games taken in each season, which nothing reads yet
  (``window_per_season``: ``window``, ``per``), a fact about a player or a
  game no table holds or nothing reads - a draft position, an award, a birth date, a
  height, a jersey number, a lead, a four-point play, an
  opponent's wins, the last minutes of a game, a defender's field-goal
  percentage (``fact_not_read``: ``fact``, ``words``, ISSUES.md
  #389), a count of a career's own
  seasons by their place, which the reader does not hold
  (``own_seasons_window``: ``seasons``, the words of each), a conference
  or division a ranking's subject belongs to, which nothing ranks
  (``own_alignment``: ``shape``, ``alignment``), a teammate's start or bench role the words deny ("when
  embiid doesn't start"), which nothing narrows by (``denied_role``:
  ``player``, ``words``, ``role``, ``shape``; ISSUES.md #248), the word a
  versus word leads that names no team or player on record
  (``opponent_not_read``: ``words``, ``shape``; ISSUES.md #247), a team
  named beside a player that no read placed - not his tenure, not the
  opponent (``team_not_read``: ``words``, ``team``, ``shape``; ISSUES.md
  #436), a player named on a question whose
  shape has no reading for one (``no_player_reading``: ``player``,
  ``shape``), or a question that names nobody the reading could place and
  asks for no ranking, which fell to the league's ranking only as the
  parent grammar's last row (``subject_not_read``: ``opponent``, the team
  a versus word set the unread subject against, or None; ISSUES.md #448);
  one player's best single season across his career, which no reader
  takes (``own_best_season``: ``words``, ``player``);
  a team's or a position's players asked with no ranking word and no stat,
  a roster no reader lists (``roster_not_read``: ``team``, or None, and
  ``group``, the players' name - "players", "forwards");
- what the words name and nothing reads (:attr:`Reading.unsupported`,
  said only where the answer side declines): a playoff round
  (``playoff_round``: ``shape``, ``round``), a situation nothing reads
  (``non_calendar_situation``: ``shape``, ``situation``, ``reads_as`` -
  ``age``, ``alignment`` or ``other``), a stat a quarter's line does not
  rebuild on a period shape (``period_stat``: ``shape``, ``stat``,
  ``period``, ``half``), a quarter as a condition with no line
  (``period_as_condition``: ``shape``), a team's quarter of a stat
  nothing holds (``team_period_stat``: ``shape``, ``stat``), bench points
  (``bench_points``: ``shape``). The page shows the kind beside the
  sentence (``refused``), as it does for a team's total of its players'
  triple-doubles, the point reader's refusal (``team_boolean_count``:
  ``shape``, ``stat``);
- a narrowing the point's shape cannot honor beyond its relation's cells
  (``cannot_honor``: ``shape``, the ``cells`` it sets as the words
  asked them, ``without`` - ``player`` or ``team or player`` where the
  cell needs a named subject the point has none of - and ``reason``, the
  :class:`DeclineReason` its shape's row gives, which the sayer words),
  and a point a shape's only reader reads nothing of
  (``no_reading_of_point``: ``shape``, ``planned``) - said as "Nothing here
  answers this question ...", the shape in its words, and only where the
  floor and the reading's own causes do not speak first
  (:class:`ShapeDeclined`).
- a team-season reader's decline, said as the shapes' own are: a stat no
  team metric holds, or no metric named
  (``no_team_metric``: ``stat``), a metric summed over a span of seasons
  (``team_seasons_unsummed``: ``metric``) or split by venue
  (``team_venue_unsplit``: ``metric``, ``venue``), and a since-bounded
  record split by venue (``since_record_unsplit``); a team named as its
  own opponent (``own_opponent``: ``team``); a read that needs a name the
  reading has none of (``name_missing``: ``needs`` - ``player``, ``team``
  or ``teammate``); a career or a since-bounded span and
  a named season at once (``span_and_season``: ``season``, ``since``), a
  stat the season line has no column of (``no_season_column``: ``stat``),
  a team's own career ranking (``franchise_career_ranking``); a player
  named by his place among a team's options ("second option") where nothing
  reads the place - no team named, a player, another stat or a narrower set
  of games beside it (``option_unread``: ``words``, ``team``); words that
  ask for no shape a reader reads, and name nothing that nothing reads
  (``no_shape``: ``shape``, None);
  and the point reader's own (``point.py``: a quarter or half asked of a
  read that is not the period relation's, ``period_relations_question``; a
  team's, an opponent's or a franchise's figure asked of the league's
  players, ``team_relations_question``; a team-only shape on the player
  relation, ``team_only_question``; no player and no ranking or position
  group to read, ``no_subject_reading`` - each ``shape``).

The planner says each (``compose.plan.refusal_result``); a new cause is an
entry here and a sentence there.

.. versionadded:: 5.0.0
"""


@dataclass(frozen=True, kw_only=True)
class Cause:
    """Why a point reading refuses: a kind from :data:`CAUSES` and the plain
    facts its sentence needs - never the sentence, which is the answer
    side's to build (``ROADMAP-TYPES.md``: ``Refusal(cause, facts)``).

    .. versionadded:: 5.0.0
    """

    kind: str
    facts: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Hold ``kind`` to :data:`CAUSES`."""
        if self.kind not in CAUSES:
            raise ValueError(f"{self.kind!r} is not a cause a point reading refuses by: {sorted(CAUSES)}")


POINT_FIELDS: tuple[str, ...] = ("read_as", "measures", "group", "predicates", "order", "direction", "limit", "minimum_games", "available", "subject_span", "relation")
"""The fields of a :class:`Reading` the point reader writes beside the
filters (:func:`~association.query.point.read_point`): what the point is
read as and the compiler's skeleton for it. The parser's own fields (the
claims, the decisions, the refusals the words come to) are never the
point reader's.

.. versionadded:: 7.0.0
"""


PointVerdict = Literal["read"] | Cause
"""What the point reader came to (:attr:`Reading.point_verdict`): the point
read (``"read"``: the Reading is the point), or the :class:`Cause` it
refuses by - every point it does not read, a key and plain facts, never a
sentence (decision D25).

.. versionadded:: 7.0.0
"""


@dataclass(frozen=True, kw_only=True)
class LeftOut:
    """A question setting two players against each other ("embiid vs jolic")
    that the reading holds fewer than two players of: the players it holds
    (``held``) and the ones the question's words also name that it does not
    (``names``) - none where only one of the compared names matches anybody.
    What the answer says beside a one-polygon fingerprint, as values: the
    sentence is the sayer's (``name_left_out``, a decision).

    .. versionadded:: 6.0.0
    """

    held: tuple[str, ...]
    names: tuple[str, ...] = ()


AlternativeKind = Literal["span", "latest", "season_type", "round", "last_season", "seasons"]
"""Which default the words left open an :class:`Alternative` reads the
other way (decision D23, D25): each kind one ambiguous slot, changed alone.

- ``span``: no season named - D13's career where the words imply one (the
  current season instead), or the current season (the career instead);
- ``latest``: D13's career for one player's figure against an opponent, his
  latest meeting instead (the yardstick's F028);
- ``season_type``: no season type named, the regular season read alone
  (both types instead, "including the playoffs": ISSUES.md #231);
- ``round``: a round or a game of a series named with no season, the
  current season's read (his career instead: ISSUES.md #519);
- ``last_season``: "last season" in the off-season, the season before the
  one just finished read (the season just finished instead);
- ``seasons``: two adjacent bare years ("2023 2024"), the one season ending
  in the second read (both seasons instead, "2023 and 2024": ISSUES.md
  #507).

A kind is added with the detection its class needs, never as a free value.

.. versionadded:: 7.0.0
"""


@dataclass(frozen=True, kw_only=True)
class Alternative:
    """The other reasonable reading of a default the words left open,
    offered as a question that asks it (decision D23, revised 2026-10-23;
    D25's classes): which default it reads the other way (``kind``), the
    :class:`Span` it reads instead - what changes, said as the span itself
    (the seasons, the career, both season types) - and the ready
    ``question``: the asker's own words with that span stated, a wording the
    parser reads to exactly that alternative. Written by the parser's last
    step (``parse._reading_alternatives``); offered only once the answering
    loop has read the wording again and found it reaches what it says
    (``agent._offered``).

    .. versionadded:: 7.0.0
    """

    kind: AlternativeKind
    span: Span
    question: str

    def reached_by(self, asked: Filtered, read: Filtered, asked_key: PointShape | None, read_key: PointShape | None) -> bool:
        """Whether ``read`` - the parser's reading of :attr:`question` -
        reads exactly this alternative of ``asked``, the reading it was
        offered beside: the same key (``read_key`` against ``asked_key``),
        every filter as it stood and :attr:`span` as its span (and, for the
        latest game, the one game it keeps). A wording that reads the
        default again, or anything else beside it, re-asks some other
        question, and is never offered.

        .. versionadded:: 7.0.0
        """
        if read_key != asked_key and not (self.kind == "latest" and read_key in (PLAYER_LOG, PERIOD_LOG)):
            # (One game of his, the latest: a log of that game, where the
            # words asked his line or a quarter's figure over the career.)
            return False
        kept = ("who", "cuts", "companions", "lines", "split", "period", "minimum")
        if any(getattr(read, name) != getattr(asked, name) for name in kept) or read.span != self.span:
            return False
        if read.measure != asked.measure and not _reached_by_most(asked, read):
            return False
        if self.kind == "latest":
            return read.window.count == 1 and read.window.order == "recent"
        return read.window == asked.window


def _reached_by_most(asked: Filtered, read: Filtered) -> bool:
    """Whether ``read``'s measure is ``asked``'s but for the season total
    "most" reads over ONE season alone (``point.most_under``, ISSUES.md
    #596): "nba most steals 2023 2024" ranks the season's total
    (``Measure.how`` "total") and its alternative "... 2023 and 2024" the
    same measure bare over a range, which ranks by the total already - one
    measure, read in the form each span takes it. Only that pair: the
    total on the one season, the bare name over a career or a range."""
    one, over = (asked, read) if asked.measure is not None and asked.measure.how == "total" else (read, asked)
    if one.measure is None or over.measure is None or one.measure.how != "total" or over.measure.how is not None:
        return False
    if replace(one.measure, how=None) != over.measure:
        return False
    spans_seasons = over.span.career or over.span.since is not None or over.span.until is not None
    return spans_seasons and not (one.span.career or one.span.since is not None or one.span.until is not None)


@dataclass(frozen=True)
class PointShape:
    """What a planned point is read and said as (``ROADMAP-TYPES.md``: the
    draft's ``Query.relation``, ``shape`` and ``by``): the ``relation`` it reads (:data:`PointRelation`),
    its ``shape`` (:data:`Shape`) and what one row is ``by`` (or, for a
    scalar, how it is reduced; ``""`` for a point no reader takes). The
    answer side chooses a reader, its stated scoping and the coverage
    floor by this and by nothing else (``compose.answer``, ``coverage``).
    Declared by the point reader as the point's one field
    (:attr:`Reading.read_as`) and planned by the planner as it stands, the
    one place the planned key differs being a season-line point re-planned
    at the game level (:func:`~association.query.compose.plan.point_shape`).

    .. versionadded:: 5.0.0

    .. versionchanged:: 6.0.0
       In ``reading``, built from the point's own fields; ``compose.plan``'s,
       translated from the intent by ``shape_of``, until Phase 3, step 1.

    .. versionchanged:: 6.0.0
       The point's own field, :attr:`Reading.read_as`, where the planner
       built it from three (Phase 5, step 4, D9).
    """

    relation: PointRelation
    shape: Shape
    by: str = ""


# What a question's words ask for: the shape the grammar
# names - the parent grammar by the subject's kind
# (``parse.PARENT_GRAMMAR``), the child grammars (``subject._CHILD_GRAMMARS``)
# and the grammar's rules before the taggers (``grammar.settle``) - as the
# point it means before any typed filter moves it, in the target's own
# vocabulary: the relation its reader reads first, the shape and what it is
# ``by``: the key's own default point (a player's, where a team's reads
# another relation: the point reader moves a team's log to ``team_games``,
# an unnarrowed line stays on the season line and a narrowed one moves to
# the games). Measured on the 2,710 readings
# (``~/association-research/stages/intent_family.py``): a key the words ask
# reaches up to four planned keys, since ``on`` and sometimes the shape
# follow the typed filters, and two planned keys are reached from more than
# one asked key - so the key is what the words ASK, and the planned key
# what the point IS.
# ``None`` is the grammar's "no shape": the words name nothing a reader
# reads (``other``).

PLAYER_LOG = PointShape("player_games", "rows", "date")
"""A player's games, newest first: a team's log moves to
``team_games``, the league's or a position group's stays here.

.. versionadded:: 6.0.0
"""
PLAYER_LINE = PointShape("player_seasons", "scalar", "line")
"""A player's line: the season line unnarrowed, his games
narrowed or windowed.

.. versionadded:: 6.0.0
"""
PLAYER_SPLITS = PointShape("player_games", "split", "splits")
"""A player's (or a team's) four splits.

.. versionadded:: 6.0.0
"""
LINE_RECORD = PointShape("player_games", "split", "line")
"""A record above and below a line.

.. versionadded:: 6.0.0
"""
PERIOD_LOG = PointShape("player_periods", "rows", "date")
"""A player's quarter or half.

.. versionadded:: 6.0.0
"""
GAMES_COUNTED = PointShape("player_games", "scalar", "count")
"""A count of games over a line.

.. versionadded:: 6.0.0
"""
GAME_HIGHS = PointShape("player_games", "rows", "measure")
"""Single games ranked by a measure.

.. versionadded:: 6.0.0
"""
LINE_RUNS = PointShape("player_games", "runs", "line")
"""The longest runs of games a predicate holds along.

.. versionadded:: 6.0.0
"""
PLAYER_MEETINGS = PointShape("player_games", "comparison", "met")
"""Two players' meetings.

.. versionadded:: 6.0.0
"""
PRESENCE_SPLIT = PointShape("team_games", "split", "presence")
"""A team's record with and without named teammates.

.. versionadded:: 6.0.0
"""
TEAM_MEETINGS = PointShape("team_games", "comparison", "opponent")
"""Two teams' meetings.

.. versionadded:: 6.0.0
"""
TEAM_PERIOD_TOTAL = PointShape("team_periods", "scalar", "total")
"""A team's quarter or half.

.. versionadded:: 6.0.0
"""
PERIOD_RANKING = PointShape("player_periods", "ranking", "player")
"""Players ranked by a quarter or half.

.. versionadded:: 6.0.0
"""
TEAM_RECORD = PointShape("team_games", "scalar", "record")
"""A team's record.

.. versionadded:: 6.0.0
"""
TEAM_GAME_HIGHS = PointShape("team_games", "rows", "measure")
"""A team's own games, or every team's, ranked by one box-score figure - a
team's best single game ("most 3s made in a game by the 76ers", "most 3s
made in a single game by a team"; ISSUES.md #364).

.. versionadded:: 6.0.0
"""
NETPOINTS_RATINGS = PointShape("netpoints", "scalar", "ratings")
"""A player's NetPoints.

.. versionadded:: 6.0.0
"""
NETPOINTS_FINGERPRINT = PointShape("netpoints", "chart", "fingerprint")
"""A player's fingerprint, drawn.

.. versionadded:: 6.0.0
"""
SHOT_CHART = PointShape("shots", "chart", "shots")
"""A player's shot chart, drawn.

.. versionadded:: 6.0.0
"""
SHOT_DISTANCE = PointShape("shots", "scalar", "distance")
"""A player's average shot distance.

.. versionadded:: 6.0.0
"""
PLAYER_RANKING = PointShape("player_seasons", "ranking", "player")
"""Players ranked by a measure: the season line, or the
games where the line does not read it.

.. versionadded:: 6.0.0
"""
PLAYERS_COUNTED = PointShape("player_seasons", "scalar", "count")
"""How many players a season line holds ("how many players averaged 30 ppg
in 2026", ISSUES.md #390): the season ranking kept past the line, counted
Read as the ranking is (``point``'s keyed readings), said as a count.

.. versionadded:: 6.0.0
"""
PLAYER_COMPARISON = PointShape("player_seasons", "comparison", "subject")
"""Two or more players' lines side by side.

.. versionadded:: 6.0.0
"""
SEASON_HISTORY = PointShape("player_seasons", "split", "season")
"""A player's stat season by season.

.. versionadded:: 6.0.0
"""
TEAM_LINE = PointShape("team_seasons", "scalar", "line")
"""A team's own season line.

.. versionadded:: 6.0.0
"""
TEAM_SEASON_HISTORY = PointShape("team_seasons", "split", "season")
"""A team's season line season by season over a range or every season on
record, with the range's total beneath - the team counterpart of
:data:`SEASON_HISTORY` ("raptors last 5 seasons", "ppg season bulls
all-time", "how many games did the heat play 2009 to 2023"; ISSUES.md
#372). Named by the
child grammar under a team's season line and by the point reader for a
team's season line whose span is more than one season.

.. versionadded:: 6.0.0
"""
TEAM_RANKING = PointShape("team_seasons", "ranking", "team")
"""Teams ranked by a season metric or the standings.

.. versionadded:: 6.0.0
"""
TEAM_OUTLOOK = PointShape("team_snapshots", "scalar", "projection")
"""A team's place in ESPN's power index.

.. versionadded:: 6.0.0
"""
TEAM_COACH = PointShape("team_seasons", "scalar", "coach")
"""A team's coach: a fact of a team's season the warehouse holds
no column for, so its point is refused by that cause (``no_coach_table``)
and no reader takes it.

.. versionadded:: 6.0.0
"""


def key_path(shape: PointShape | None) -> str:
    """A shape as the trace and the records name it: ``relation/shape/by``
    ("player_games/scalar/count"), ``"none"`` where the words name no shape -
    the decisions' values and reasons about what the words ask, and the
    trace's ``(parser)`` and ``(compose)`` lines; a sentence names a shape
    in its words (``compose.say.asked_as``).

    .. versionadded:: 6.0.0
    """
    return "none" if shape is None else f"{shape.relation}/{shape.shape}/{shape.by}"


class DeclineReason(StrEnum):
    """Why a shape cannot honor a cell the point sets - the ``reason`` fact of
    a ``cannot_honor`` :class:`Cause`, and the value of each cell a shape's
    row does not state (:attr:`ShapeCells.unstated`): a closed set, each
    member said by ONE phrase of the sayer's
    (``compose.say.decline_reason_phrase``), a reason about the answer,
    never about the code. A member is its own value as text, so a record
    or a page reads the key, never a sentence.

    .. versionadded:: 6.0.0
    """

    #: The planner's own: a cell the shape's words do not state, declined where
    #: its reader is the point's only answer (``compose.plan.beyond_words``),
    #: and the relation's check of a cell it does not carry.
    BEYOND_WORDS = "beyond_words"
    #: A cell the relation's table does not carry at all.
    NOT_THE_RELATIONS = "not_the_relations"
    #: The bare starter/bench category on a reader of one named half.
    BOTH_HALVES = "both_halves"
    #: A cell only a named player's games can be narrowed by (``ShapeCells.named_player``).
    NEEDS_NAMED_PLAYER = "needs_named_player"
    #: A cell the league's own run has no single subject for (``ShapeCells.named_subject``).
    NO_SINGLE_SUBJECT = "no_single_subject"
    #: The cell tables' rows (``RELATION_SCOPING_EXCLUDED``,
    #: ``TEAM_RELATION_SCOPING_EXCLUDED``), one per sentence a row gave.
    LOG_WHOLE_GAMES = "log_whole_games"
    LINE_WHOLE_GAMES = "line_whole_games"
    SPLITS_ONE_GAME = "splits_one_game"
    SPLITS_RECENT_GAMES = "splits_recent_games"
    SPLITS_WHOLE_GAMES = "splits_whole_games"
    BOTH_TYPES_ASIDE = "both_types_aside"
    RECORD_ONE_GAME = "record_one_game"
    RECORD_RECENT_GAMES = "record_recent_games"
    RECORD_WHOLE_GAMES = "record_whole_games"
    RUN_ONE_GAME = "run_one_game"
    RUN_EVERY_GAME = "run_every_game"
    RUN_WHOLE_GAMES = "run_whole_games"
    PERIOD_ONE_PERIOD = "period_one_period"
    PERIOD_ROUND = "period_round"
    MEETINGS_TALLY_ROUND = "meetings_tally_round"
    TEAM_RANKING_ROUND = "team_ranking_round"
    MEETINGS_NO_THIRD_TEAM = "meetings_no_third_team"
    MEETINGS_AVERAGES = "meetings_averages"
    MEETINGS_WHOSE_SEASON = "meetings_whose_season"
    MEETINGS_PERIOD = "meetings_period"
    MEETINGS_PERIOD_LINE = "meetings_period_line"
    HIGH_RANGE_ASIDE = "high_range_aside"
    HIGH_CUTS_ASIDE = "high_cuts_aside"
    HIGH_NARROWINGS_ASIDE = "high_narrowings_aside"
    COUNT_RANGE_ASIDE = "count_range_aside"
    COUNT_CUTS_ASIDE = "count_cuts_aside"
    COUNT_NARROWINGS_ASIDE = "count_narrowings_aside"
    SEASON_RANKING_RANGE = "season_ranking_range"
    SEASON_RANKING_BOTH = "season_ranking_both"
    SEASON_LINE_CUTS_ASIDE = "season_line_cuts_aside"
    SEASON_LINE_NARROWINGS_ASIDE = "season_line_narrowings_aside"
    SEASONS_COUNTED_RANGE = "seasons_counted_range"
    SEASON_COUNT_BOTH = "season_count_both"
    SEASON_COUNT_RANGE = "season_count_range"
    HISTORY_RANGE = "history_range"
    HISTORY_BOTH = "history_both"
    COMPARISON_SPAN = "comparison_span"
    COMPARISON_NARROWINGS = "comparison_narrowings"
    QUARTER_RANKING_SEASON = "quarter_ranking_season"
    QUARTER_RANKING_TYPE = "quarter_ranking_type"
    QUARTER_RANKING_CUTS = "quarter_ranking_cuts"
    QUARTER_RANKING_NARROWINGS = "quarter_ranking_narrowings"
    NETPOINTS_CAREER = "netpoints_career"
    NETPOINTS_RANGE = "netpoints_range"
    NETPOINTS_BOTH = "netpoints_both"
    NETPOINTS_CUTS = "netpoints_cuts"
    NETPOINTS_NARROWINGS = "netpoints_narrowings"
    FINGERPRINT_SPAN = "fingerprint_span"
    FINGERPRINT_BOTH = "fingerprint_both"
    FINGERPRINT_CUTS = "fingerprint_cuts"
    FINGERPRINT_NARROWINGS = "fingerprint_narrowings"
    SHOT_CHART_PERIOD = "shot_chart_period"
    SHOT_DISTANCE_PERIOD = "shot_distance_period"
    PRESENCE_RANGE = "presence_range"
    PRESENCE_BOTH = "presence_both"
    PRESENCE_CUTS = "presence_cuts"
    PRESENCE_WINDOW = "presence_window"
    PRESENCE_PERIOD = "presence_period"
    MEETINGS_TALLY_GAME_N = "meetings_tally_game_n"
    MEETINGS_TALLY_SITUATION = "meetings_tally_situation"
    MEETINGS_TALLY_PERIOD = "meetings_tally_period"
    TEAM_RECORD_ONE_GAME = "team_record_one_game"
    TEAM_RECORD_RECENT_GAMES = "team_record_recent_games"
    TEAM_RECORD_WHOLE_GAMES = "team_record_whole_games"
    TEAM_HIGH_WINDOW = "team_high_window"
    TEAM_HIGH_PERIOD = "team_high_period"
    TEAM_HIGH_BOTH = "team_high_both"
    TEAM_HIGH_ONE_GAME = "team_high_one_game"
    TEAM_LINE_CAREER = "team_line_career"
    TEAM_LINE_RANGE = "team_line_range"
    TEAM_LINE_BOTH = "team_line_both"
    TEAM_LINE_CUTS = "team_line_cuts"
    TEAM_LINE_WINDOW = "team_line_window"
    TEAM_LINE_PERIOD = "team_line_period"
    TEAM_LINE_RATE = "team_line_rate"
    TEAM_HISTORY_BOTH = "team_history_both"
    TEAM_HISTORY_CUTS = "team_history_cuts"
    TEAM_HISTORY_WINDOW = "team_history_window"
    TEAM_HISTORY_PERIOD = "team_history_period"
    TEAM_HISTORY_RATE = "team_history_rate"
    PROJECTION_SPAN = "projection_span"
    PROJECTION_BOTH = "projection_both"
    PROJECTION_CUTS = "projection_cuts"
    PROJECTION_WINDOW = "projection_window"
    PROJECTION_PERIOD = "projection_period"
    PROJECTION_RATE = "projection_rate"
    TEAM_RANKING_OPPONENT = "team_ranking_opponent"
    TEAM_RANKING_DATE = "team_ranking_date"
    TEAM_RANKING_CAREER = "team_ranking_career"
    TEAM_RANKING_BOTH = "team_ranking_both"
    TEAM_RANKING_WINDOW = "team_ranking_window"
    TEAM_RANKING_GAME_N = "team_ranking_game_n"
    TEAM_RANKING_SITUATION = "team_ranking_situation"
    TEAM_RANKING_PERIOD = "team_ranking_period"
    TEAM_RANKING_RATE = "team_ranking_rate"


@dataclass(frozen=True, kw_only=True)
class ShapeCells:
    """One shape's row of its relation's cell table
    (``player_relation.RELATION_SCOPING_EXCLUDED``,
    ``team_relation.TEAM_RELATION_SCOPING_EXCLUDED``, keyed by the
    :class:`PointShape` a planned point is read and said as): what its
    reader's words state of the relation's cells, and what the planner does
    with a cell they do not. The shape states its relation's table, and
    :attr:`taken` beside it, less :attr:`unstated`
    (:func:`~association.query.compose.plan.cells_stated`); the planner's
    one check reads a point's cells against that
    (:func:`~association.query.compose.plan.cells_unhonored`), in the order
    the slot-era checks it replaced read them.

    .. versionadded:: 6.0.0
    """

    #: The cells this shape's words do not state, each with why - a
    #: :class:`DeclineReason`, about the answer, never about the code - in
    #: the order a refusal lists them. Where the relation's table carries the
    #: cell and the shape neither refuses nor declines it, the reader steps
    #: aside and the compiler's own sentence, which states every narrowing
    #: the relation applied, answers.
    unstated: Mapping[str, DeclineReason] = field(default_factory=dict)
    #: Of :attr:`unstated`, the cells nothing answers: the planner refuses
    #: them outright, saying the first one's reason ("the game on 2026-01-02
    #: cannot be read here - one game is not a run").
    refused: frozenset[str] = frozenset()
    #: Cells beyond the relation's table the planner lets through to this
    #: shape: ones its reader reads (a season-line ranking's unit, a team
    #: record's month), or refuses in its own words, which say where the
    #: question belongs (a teammate on a team's log).
    taken: frozenset[str] = frozenset()
    #: Where a cell the words do not state is declined in the sentence
    #: "<shape> cannot honor [...] - it would answer for a different span than
    #: was asked", when this shape's reader is the point's only answer: by
    #: the planner, before any reader runs (``"plan"``), or by the reader
    #: when it is asked (``"read"``: a team's own season, whose point the team
    #: compiler's sum may still answer). None where the reader steps aside.
    declined: Literal["plan", "read"] | None = None
    #: Whether the reader honors one named half of the starter/bench split
    #: and not the bare category, a table of both halves it does not produce.
    sides: bool = False
    #: Cells only a named player's games can be narrowed by: refused where the
    #: point's subject is no named player ("... without a named player -
    #: only his own games can be narrowed that way").
    named_player: frozenset[str] = frozenset()
    #: Cells a run's games can be narrowed by only for a named team or
    #: player: refused for the league's own run ("... without a named team
    #: or player - the league-wide streak has no single subject to narrow").
    named_subject: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        """A row's reasons are :class:`DeclineReason` members, never a
        sentence: the sayer words each."""
        for cell, why in self.unstated.items():
            if not isinstance(why, DeclineReason):
                raise TypeError(f"the reason for {cell!r} is {why!r}, not a DeclineReason")


@dataclass(frozen=True, kw_only=True)
class Reading(Filtered):
    """One question, read. The point fields (measures, group, predicates,
    order, direction, limit) mirror
    :class:`~association.query.compose.core.Query` on purpose: the planner
    is a copy, not a second decision; what it is read as (:attr:`read_as`:
    its relation, shape and ``by``) is the target's own vocabulary, from which the planner derives the compiler's
    skeleton and source. Every construction names its fields.

    .. versionadded:: 5.0.0

    .. versionchanged:: 6.0.0
       ``shape`` takes the target's vocabulary, and ``by`` and ``on`` are
       named beside it (Phase 3, step 1); ``source`` is gone - the season
       line is ``on="player_seasons"``.

    .. versionchanged:: 6.0.0
       ``shape``, ``by`` and ``on`` are one field, :attr:`read_as`, a
       :class:`PointShape` (Phase 5, step 4, D9).

    .. versionchanged:: 6.0.0
       Breaking: ``aggregate`` is gone (Phase 5, step 4, D5): the planner
       derives it from :attr:`read_as` and the measure
       (``compose.plan.aggregate_of``).

    .. versionchanged:: 6.0.0
       The filters are the Reading's own fields (:class:`Filtered`: ``who``,
       ``cuts``, ``companions``, ``lines``, ``measure``, ``span``, ``split``,
       ``period``, ``window``), where they stood on a ``scope`` record until
       Phase 3, step 4, slice (b); ``Reading.from_slots`` went with the
       slot door.

    .. versionchanged:: 6.0.0
       Breaking: ``intent`` is gone (Phase 4, step 2) - the retired
       intent's name, the page's label for :attr:`asked`, with the table
       that named it (``SHAPE_NAMES``, ``asked_label``, ``labeled``). What
       the words ask is :attr:`asked`; :func:`key_path` names it in the
       trace and the records.

    .. versionchanged:: 7.0.0
       Breaking: one Reading per question. ``point``, the compiler's point
       nested as a second Reading, and ``point_declined`` and
       ``point_refusal`` beside it are gone: the point reader writes the
       point's fields (:data:`POINT_FIELDS`) and its filters onto the
       Reading itself, and its verdict is one field,
       :attr:`point_verdict` (Phase 6, the order of work after step 5,
       item 2).
    """

    #: What the point IS read as (:class:`PointShape`): the relation it is
    #: read on, its shape and what one row is ``by`` - the key the answer
    #: side chooses a reader, its stated scoping and its floor by, declared
    #: by the point reader alone, beside :attr:`asked`, what the words ask
    #: (one of the grammar's keys, which the point reader may move: a team's
    #: log to the team games, a narrowed line to the player's games). The
    #: planner plans it as it stands but in one place
    #: (:func:`~association.query.compose.plan.point_shape`: a season-line
    #: point re-planned at the game level). ``by`` is what one row is for a
    #: grouped shape (``player``, ``season``, ``subject``, ``presence``,
    #: ...), how a scalar is reduced or what rows are ordered by for a
    #: reader's shape (``line``, ``count``, ``date``, ``measure``), and
    #: ``""`` where no reader takes the point and the compiler's own
    #: sentence states what the query reads.
    #:
    #: .. versionadded:: 6.0.0
    read_as: PointShape = PointShape("player_games", "rows")
    #: What the point measures, typed (:class:`Measure`, by the catalog's
    #: key): the box-score columns or derived measures a read reports,
    #: which the compiler names once, as the planner hands it the point
    #: (``compose.core.measure_names``).
    #:
    #: .. versionchanged:: 6.0.0
    #:    A tuple of :class:`Measure` where it was a list of the compiler's names.
    measures: tuple[Measure, ...] = ()
    group: Group = "none"
    #: Row predicates: ``(measure, op, value)``.
    predicates: list[tuple[str, str, Any]] = field(default_factory=list)
    order: Literal["date", "measure"] = "date"
    direction: Literal["asc", "desc"] = "desc"
    #: Row count for a ``rows`` read, or the number of groups for a ``grouped`` one.
    limit: int | None = None
    #: The minimum games a group needs to be kept, for a ranking.
    minimum_games: int | None = None
    #: Which table narrows an ambiguous name to the players with rows in it
    #: (game logs or box scores; see :class:`~association.query.compose.core.Query`).
    available: Availability | None = None
    #: The span the subject is settled in and his games read over, where
    #: the point reader settles it apart from the scope's own: over the
    #: career for a date that names its own game (the name settled over
    #: every season, the date the scope), this season outright for a run
    #: (never a defaulted one, so an empty run is refused and not
    #: redirected). ``None`` is the scope's own span.
    #:
    #: .. versionadded:: 6.0.0
    subject_span: Span | None = None
    relation: Relation = "player"
    #: What the question's words ask for (:class:`PointShape`, one of the
    #: grammar's keys - :data:`PLAYER_LOG`, :data:`PLAYER_LINE`, ...), named
    #: by the parent grammar, the child grammars or the grammar's rules, and read by
    #: the point reader, the subject reading's sets and the answering loop;
    #: ``None`` where the words name no shape.
    #:
    #: .. versionadded:: 6.0.0
    asked: PointShape | None = None
    #: Who the question is about, as the subject reading read it.
    subject: subject_reading.Subject | None = None
    #: One line per finding, for the trace.
    evidence: tuple[str, ...] = ()
    #: What the parser decided on the way, as values - who the question is
    #: about, and each name, role, tenure or position group it wrote into
    #: the scope (in the parser's last step, ``parse._reading``) - kept
    #: on the answer beside the trace line each one prints.
    decisions: tuple[Decision, ...] = ()
    #: The model's names the question never held that nothing in it could
    #: replace ("Jusuf Nurkic" on "compare sga and embiid"): the answering
    #: loop refuses by name rather than answer about somebody the question
    #: never mentioned (AGENTS.md: "When it cannot be repaired, say so by name").
    misread: tuple[str, ...] = ()
    #: The characters of the question each reader rule read
    #: (:class:`Claim`), in the question's order: each tagger's, cut to what
    #: its reading depends on, and the grammars', the grammar's rules' and
    #: the point reader's. What they
    #: leave unclaimed is :attr:`unread`.
    #:
    #: .. versionadded:: 6.0.0
    claims: tuple[Claim, ...] = ()
    #: The content words of the question no claim covers, in the question's
    #: order, as the claims ledger spells a word (lowercased, its edge
    #: punctuation dropped): the words nothing read (``ROADMAP.md``,
    #: contract 2). Counted by the ledger's own rule
    #: (:func:`~association.query.lexicon.content_words` - a function word
    #: is no content word, nor a word the model's reply accounts for: a word
    #: of a name it copied or the reading settled on, a word of the stat it
    #: picked), by the parser's last step (``parse._reading``), so
    #: ``scripts/claims_ledger.py`` - which deletes each content word in
    #: turn and asks whether the reading moved - checks it from outside. An
    #: unread word is recorded, never a refusal: the roadmap measures them
    #: before anything acts on one.
    #:
    #: .. versionadded:: 6.0.0
    unread: tuple[str, ...] = ()
    #: The point reader's verdict on the question
    #: (:func:`~association.query.point.read_point`, read once, by the parser,
    #: ``parse.with_point``, so the compiler only plans and runs it): ``"read"``
    #: where the Reading IS the compiler's point - its filters as the point
    #: reader read them (its span may carry a career the question's "ever" or
    #: "how many times" implies) and the point's own fields beside them
    #: (:data:`POINT_FIELDS`) - or the :class:`Cause` the reading refuses by
    #: (a stat nothing ranks, a floor no ranking applies, a player's line
    #: with no player),
    #: which the planner says
    #: (:func:`~association.query.compose.plan.refusal_result`). ``None``
    #: before the point is read: a Reading the parser is still reading, or
    #: one a caller built by hand.
    #:
    #: .. versionadded:: 7.0.0
    point_verdict: PointVerdict | None = None
    #: A refusal the question's words come to that no point answers past -
    #: a championship, or a player named on a question whose shape has no
    #: reading for one (:data:`CAUSES`: ``championship``,
    #: ``no_player_reading``) - said before any reader runs, by the planner
    #: (:func:`~association.query.compose.plan.plan_point`). Read by the
    #: parser (``parse._reading_from_route_refused``); nothing after the
    #: parser reads the question for one.
    #:
    #: .. versionadded:: 6.0.0
    refused: Cause | None = None
    #: What the words name that nothing here reads - ``ROADMAP-TYPES.md``'s
    #: ``Unsupported(what, as_typed)`` filter, carried as causes whose kind
    #: is the ``what`` and whose facts hold the words as typed (a playoff
    #: round, an age, a stat a quarter does not rebuild, bench points, ...;
    #: :data:`CAUSES`), in the order the answering loop asked
    #: ``refusals.unanswerable``'s checks. Recognized whatever answers: the
    #: first is said, by the planner's sentence, only where the answer side
    #: declined and the coverage floor did not refuse, so a question the
    #: compiler answers is answered.
    #:
    #: .. versionadded:: 6.0.0
    unsupported: tuple[Cause, ...] = ()
    #: A fingerprint's "vs" the reading holds one side of
    #: (:class:`LeftOut`): which names the question's words name beyond the
    #: players it holds, said beside the polygon it draws. Read by the
    #: parser.
    #:
    #: .. versionadded:: 6.0.0
    left_out: LeftOut | None = None
    #: A word that carries a meaning the reading defaulted past: an unread
    #: number that is no unit, season or read line
    #: (``unread_number``), an unread stat word naming a measure other than
    #: the one read (``unread_stat``), an unread window word where no window
    #: was read (``unread_window``), an unread month or slashed day where no
    #: calendar narrowing was (``unread_date``), an unread word that keeps
    #: a line at or under its number where no line read it
    #: (``unread_comparison``) - one :class:`Cause`, the
    #: first class by that order, its facts the words by class and what was
    #: read instead. Read by the parser's last step after the unread words
    #: are known (``parse._reading_from_route_defaulted``), which then claims
    #: them; said by the planner only where the planning produced a query
    #: (:func:`~association.query.compose.plan.plan_point`), so a decline or
    #: a refusal the words came to otherwise keeps its own sentence, and a
    #: question that would have been answered fluently past the word is
    #: refused by name instead - the project's worst shape, closed.
    #:
    #: .. versionadded:: 6.0.0
    defaulted: Cause | None = None
    #: The other readings of a span the words left open, each a question
    #: that asks it (:class:`Alternative`, decision D23): the season a
    #: career D13's words imply could have been, or the career a defaulted
    #: season could have been. Read by the parser's last step; none where
    #: the words named the span.
    #:
    #: .. versionadded:: 7.0.0
    alternatives: tuple[Alternative, ...] = ()

    @property
    def has_point(self) -> bool:
        """Whether the point reader read the question's point
        (:attr:`point_verdict` ``"read"``): the Reading is the point the
        planner plans.

        .. versionadded:: 7.0.0
        """
        return self.point_verdict == "read"

    def describe(self) -> str:
        """The one trace line: every field that decides the answer, the
        filters as :meth:`Filtered.stated` prints them."""
        window = f"{self.order}/{self.direction}" + (f"/{self.limit}" if self.limit is not None else "")
        who = self.subject.kind if self.subject is not None else "?"
        return (
            f"relation={self.relation} subject={who} shape={self.read_as.shape} by={self.read_as.by} on={self.read_as.relation} measures={[m.key for m in self.measures]} "
            f"group={self.group} predicates={self.predicates} window={window} filters={self.stated()}"
        )


# What the subject reading needs to know about what the words ask, here so
# the reader does not import the answer side for them: sets of the
# grammar's keys (:class:`PointShape`).

PLAYER_REQUIRED_ASKS: frozenset[PointShape] = frozenset({LINE_RECORD, PERIOD_LOG, SHOT_DISTANCE, SEASON_HISTORY})
"""What the words ask that no reader answers at all without a player
(``LINE_RECORD``, ``PERIOD_LOG``, ``shot_distance``, ``SEASON_HISTORY``),
so a player the model left out is worth restoring from the question.

Deliberately not every shape that reads one: where the player is optional -
``GAMES_COUNTED``, ``GAME_HIGHS`` - an empty slot means "the league", and
filling it would turn a league question into a question about somebody the
question may only appear to name ("best" is Travis Best).

``LINE_RECORD`` has a team branch too (ISSUES.md #144) - a threshold on a
TEAM's own scoring is a real, player-less question - which is why the restore
that reads this set (``subject._apply_restored_player``) puts a name back
only where the reading settled on exactly ONE player, subject or companion,
and never a stray name found elsewhere in the question.

.. versionadded:: 2.1.0

.. versionchanged:: 5.0.0
   ``shot_distance`` and ``player_history`` added: each refuses outright
   without a player ("shot_distance needs a player name"), and each is now
   assigned from the question's words under a parent whose own stages may
   have dropped the player (``subject.KIND_ASSIGNED_ASKS``: a
   ``leaderboard`` drops the filler player a distance question arrives with).

.. versionchanged:: 6.0.0
   ``PLAYER_REQUIRED_INTENTS`` until Phase 3, step 4: the grammar's keys.
"""

SUBJECT_RESTORABLE_ASKS: frozenset[PointShape] = frozenset({GAME_HIGHS, GAMES_COUNTED, PLAYER_SPLITS})
"""What the words ask where a player left out changes the answer
(a single game's high, a count over a line, a player's splits), but is not
required - no player means "the league" (or, for splits, the team's own
splits: "show me Embiid's splits against boston" can arrive as the 76ers
and the Celtics meeting with Embiid dropped from the model's names) - so a name is restored only where the
question's own words name exactly one player and that naming survives
:func:`~association.query.subject._named_only_by_a_team_word` and
:func:`~association.query.subject._named_only_by_a_common_word`.

Separate from :data:`PLAYER_REQUIRED_ASKS` on purpose: those shapes'
readers cannot answer at all without a player, while these two have a real,
different answer with none (the league's leaders) - "kawhi most threes in a
game" (yardstick-v2 F093) names Kawhi Leonard with no scoring verb and no
possessive, which :data:`~association.query.lexicon.SUBJECT_OF_HIGH`
needs, and unrestored answers the league ranking, his own 7 never
mentioned.

Measured per AGENTS.md's own discipline for this exact trap ("best" is
Travis Best): a corpus of real questions with
``/home/jeff/association-research/statmuse-2026-09/feed_queries.txt`` (380
questions together) run through the restoring grammar (the subject
reading) with the shapes here as the only ones it could touch. 5 false-positive candidates turned up in the
WHOLE corpus - "Best true shooting percentage last season?" (Travis Best),
"Best record from 2010-11 to 2018-19 nba" and "Best NBA record since
January 31st 201" (both Travis Best again), "Celtics vs Bulls head to head
record" (Luther Head), and "Aaron gordan vs 76ers log" (a typo landing on
Gordan Giricek instead of Aaron Gordon) - and NONE of the five asks for a
single game's high or a count over a line, so restricting to this pair
alone clears the measured corpus with zero false positives. The
``best``/``head`` pair is still excluded by
:func:`~association.query.subject._named_only_by_a_common_word` as a
forward-looking gate, since a future question asking either could still
collide with one of them; the typo case is not addressed here (a wrong
candidate, not an ungrounded one - the entity index's near-spelling pass is
the tool for that: :func:`~association.query.entities.read_near_spelling`
reads a single near spelling as that player and says so, and asks about two
or more).

.. versionadded:: 4.4.0

.. versionchanged:: 6.0.0
   ``SUBJECT_RESTORABLE_INTENTS`` until Phase 3, step 4: the grammar's keys.
"""

TEAM_ONLY_ASKS: frozenset[PointShape] = frozenset({TEAM_RECORD, TEAM_RANKING, TEAM_LINE, TEAM_SEASON_HISTORY, TEAM_OUTLOOK})
"""What the words ask with no player-shaped reading at all (a team's
record, its season line or history, teams ranked, a team's outlook) - absent from
:data:`PLAYER_ASKS`, and so never checked by
``subject.apply_subject`` or the answering loop against a stray player name.

A question naming exactly one real player and no team, read as one of
these, is answering a different subject than the one named -
yardstick-v2 F111, "alperen şengün alltime record" read as teams ranked
with no player and no team would answer the league standings, entirely
off Sengun. AGENTS.md's "When it cannot be repaired, say so by name" is
exactly this shape;
``subject.player_named_on_a_team_only_question`` is the check, read by the
parser into the Reading's ``no_player_reading`` refusal
(:attr:`Reading.refused`), which the planner says before any reader runs -
naming the player it read rather than answering the wrong one.

Deliberately not every team-shaped key: two teams' meetings
(``TEAM_MEETINGS``) are only ever two teams - the parser reads a player's
record against a team as his own games (``PLAYER_SPLITS``, #163) from the
subject's kind - and a coach (``TEAM_COACH``) reads no point (a cause,
``no_coach_table``) and already refuses on its own terms -
neither needs a second, more general check that could only disagree with
the first.

.. versionadded:: 2.1.0

.. versionchanged:: 5.0.0
   Lives on the reader's side (``templates.common`` re-exported it until Phase 2, step 6).

.. versionchanged:: 6.0.0
   ``TEAM_ONLY_INTENTS`` until Phase 3, step 4: the grammar's keys.
"""

DECLARED_RELATIONS: frozenset[PointRelation] = frozenset({"netpoints", "shots"})
"""The declared relations (the decision "Charts are declared shapes"):
what the words ask on one of them is read from its own default point - a
player's NetPoints (a scalar and a split by category) and his fingerprint
(a chart), each on ``netpoints``; a player's shot chart (a chart) and his
average shot distance (a scalar), each on ``shots``. No word of the question
moves their point, so it is
the asked shape's default (:data:`~association.query.point.DEFAULT_POINTS`),
before any move that reads a player's games (:func:`on_a_declared_relation`).

.. versionadded:: 6.0.0
"""


def on_a_declared_relation(asked: PointShape | None) -> bool:
    """Whether the words ask for a shape on a declared relation
    (:data:`DECLARED_RELATIONS`): ``NETPOINTS_RATINGS``, ``fingerprint``,
    ``shot_chart``, ``shot_distance``.

    .. versionadded:: 6.0.0
    """
    return asked is not None and asked.relation in DECLARED_RELATIONS


DEFAULT_LIMIT = 5
"""How many rows a shape lists where the question named no count.

.. versionchanged:: 5.0.0
   Lives on the reader's side (``templates.common`` re-exported it until Phase 2, step 6).
"""

MAX_LIMIT = 50
"""The most rows a question's ``limit`` reaches (:func:`_clamp_limit`): the
players or teams a ranking lists, the runs a streak listing shows. One cap
for every listing but a log; the season-line ranking
(``season_line.ranking_statement``) applies it to its SQL as well. A log
is no listing of leaders: it shows every game its reading selects, and a
count is only a window its words state (decision D24), uncapped.

.. versionchanged:: 5.0.0
   Lives on the reader's side, and is the only one: ``leaderboard`` had a
   ``MAX_LIMIT`` of its own (100, for the retired agent's model-supplied
   count) that no answer reached, since every ranking's count was clamped
   to this one first.

.. versionchanged:: 7.0.0
   No longer caps a log (decision D24): ``DEFAULT_GAME_LOG_LIMIT``, the ten
   games a log listed where its words stated no window, is gone with it.
"""

DEFAULT_SINGLE_GAME_LIMIT = 3
"""How many games a single-game high lists by default.

.. versionchanged:: 5.0.0
   Lives on the reader's side (``templates.players`` re-exported it until Phase 2, step 6).
"""

DEFAULT_STREAK_LIMIT = 5
"""How many runs the league's longest streaks list by default - one per
player, or one per team-season.

.. versionadded:: 5.0.0
"""

DEFAULT_NAMED_RUNS = 3
"""How many runs a named player's or team's streak reads: the longest, plus
two to tie it (the sayer shows the ties).

.. versionadded:: 5.0.0
"""


def _clamp_limit(limit: int | None, default: int = DEFAULT_LIMIT) -> int:
    if limit is None:
        return default
    return min(limit, MAX_LIMIT)


def ordinal_word(n: int) -> str:
    """``1`` -> ``"1st"``, ``12`` -> ``"12th"``, ``23`` -> ``"23rd"``."""
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")  # codespell:ignore nd - an ordinal suffix
    return f"{n}{suffix}"


def _career_scope(scope: Filtered) -> Filtered:
    """The point reader's rule for a count by a player
    (:data:`~association.query.lexicon.HOW_MANY_OR_OFTEN`): with no season named, "how many ...
    has he" is his career."""
    return scope if scope.span.named else replace(scope, span=scope.span.as_career())


def named_player_in(scope: Filtered) -> bool:
    """Whether ``scope`` names one player (:attr:`Subject.player`): the
    player a reader on his games reads - not a pair or a comparison.

    .. versionadded:: 5.0.0

    .. versionchanged:: 6.0.0
       Reads the typed subject (the ``player`` slot until Phase 3, step 2).
    """
    return scope.who.player is not None


class Unsupported(Exception):
    """The reader has no reading of this point, or the planner cannot say
    this query - a dimension value it lacks, or a scoping slot the relation
    does not narrow by. The agent may still be able to answer it; this is
    not a claim that nothing can.

    .. versionadded:: 4.4.0

    .. versionchanged:: 5.0.0
       Declared on the reader's side, which raises it as a decline
       (``compose.core`` re-exports it).
    """


class PointRefused(Unsupported):
    """The point reader's refusal, carrying its :class:`Cause`: raised where
    the reading comes to one, caught by the parser (``parse.with_point``),
    which puts the cause on the Reading as its :attr:`Reading.point_verdict`.

    A kind of :class:`Unsupported`, so the reader's shared helpers that
    raise it (``lines.measure_filters``, ``measures.streak_column``,
    ``measures.log_extras``, ``measures.period_split_measure``,
    ``lines.threshold_count_line``) stay declines to the answer side's
    callers, which catch ``Unsupported`` and read ``message`` - the sentence
    those callers have always said; the point reader's caller reads the
    cause.

    .. versionadded:: 5.0.0
    """

    def __init__(self, cause: Cause, message: str | None = None) -> None:
        """Wrap ``cause``; ``message`` is what an answer-side caller that
        catches it as a decline says (the kind where none is given)."""
        super().__init__(message or cause.kind)
        self.cause = cause


class ShapeDeclined(Unsupported):
    """A shape's decline by a :class:`Cause` the planner says: a narrowing
    the point's shape cannot honor (``cannot_honor``), or a point its only
    reader reads nothing of (``no_reading_of_point``) - raised by the
    planner (``compose.plan.cells_declined``) and by the answer side where
    the shape's reader is asked (``compose._read``), with the decline's
    sentence as its message, so every caller that catches
    :class:`Unsupported` reads what it always read. The cause's facts lack
    the key the words ask (``shape``), which its sentence names the shape
    by and the answering loop adds (:meth:`under`).

    .. versionadded:: 6.0.0
    """

    def __init__(self, kind: str, facts: Mapping[str, Any], message: str) -> None:
        """The cause's ``kind`` and ``facts`` but the label, and the decline's sentence."""
        super().__init__(message)
        #: The decline's cause, without the page's label.
        self.cause: Cause = Cause(kind=kind, facts=dict(facts))

    @staticmethod
    def under(cause: Cause, asked: PointShape | None) -> Cause:
        """``cause`` under the key the words ask (``asked``), which the
        sentence names in the shape's words (``"Nothing here answers this
        question as a ranking of teams: ..."``, ``compose.say.asked_as``).

        .. versionchanged:: 6.0.0
           ``labeled(cause, intent)``, which carried the label itself, until
           the Phase 3 review's cleanup: the sayer keys on the shape, and
           names it by the label only where the sentence prints it.
        """
        return Cause(kind=cause.kind, facts={"shape": asked, **cause.facts})


_HALF_PERIODS: dict[int, tuple[int, ...]] = {1: (1, 2), 2: (3, 4)}


def period_label(period: int) -> str:
    """``1`` -> ``"1st quarter"``, ``5`` -> ``"overtime"``, ``6`` -> ``"2nd overtime"``.

    .. versionadded:: 5.0.0
    """
    if 1 <= period <= 4:
        return f"{ordinal_word(period)} quarter"
    ot = period - 4
    return "overtime" if ot == 1 else f"{ordinal_word(ot)} overtime"


def period_narrowing(scope: Filtered) -> tuple[tuple[int, ...], str] | None:
    """The periods a question's ``period`` cell narrows each game to, and
    how an answer names them - ``((3, 4), "2nd half")`` - or None for the
    whole game (:meth:`Period.narrowing`; a period outside 1-10 is no
    period either).

    .. versionadded:: 5.0.0

    .. versionchanged:: 5.0.0
       On the reader's side (``templates.common.period_narrowing`` was this).

    .. versionchanged:: 6.0.0
       Reads the typed :class:`Period` (the slots ``period`` and ``half``
       until Phase 3, step 2).
    """
    return scope.period.narrowing() if scope.period is not None else None


STARTER_SIDES: dict[str, bool] = {"starter": True, "bench": False}
"""A ``split`` naming one half of the starter/bench split, and whether that
half started (``player_games.STARTER_SIDES`` is this).

.. versionadded:: 5.0.0
"""


def scope_reads_box_scores(scope: Filtered, measures: list[Any]) -> bool:
    """Whether ANY narrowing sends a player's average to box scores rather
    than the season line: the opponent, venue and absent teammates; a named
    half of the starter/bench split (it narrows the GAMES - the season line
    has no such column); a line on a box-score column ("under 14 fta",
    ``measures``); a game of each playoff series; a range of seasons; a
    calendar ``situation``; a playoff round; a season type left unstated (the season line is
    one row per type and has no "both at once" reading); his own team
    ("lebron stats as a starter for Miami" keeps the games he played for
    that team); a teammate's role; a quarter held as a condition. The
    narrowings themselves are applied by the relation's shared steps.

    .. versionadded:: 5.0.0
    """
    split_side = scope.split if scope.split in STARTER_SIDES else None
    cuts = scope.cuts
    return any(
        (
            cuts.opponent,
            cuts.venue,
            split_side,
            scope.span.since,
            measures,
            cuts.game_n,
            cuts.round,
            cuts.situation,
            scope.span.both,
            cuts.tenure,
            scope.companions,
            any(line.period is not None for line in scope.lines),
        )
    )


# The cells that narrow WHICH games an answer covers, every one a typed
# value's (:attr:`Filtered.CELLS`). A reader that ignores
# one gives a different answer, not a broader one, and says nothing -
# confirmed three times ("his last game" charting a whole season, and so
# on). The reader reads these CORRECTLY in each case, so nothing upstream
# can catch a reader dropping them; only the planner's check of each cell
# against the relation's table and the shape's row can
# (``compose.plan.cells_unhonored``, over ``player_relation.RELATION_SCOPING``
# and ``team_relation.TEAM_RELATION_SCOPING`` with their per-shape rows).
#
# They are read from the question's words, never asked of the model, for
# the same reason. Measured against real StatMuse queries before they were:
# "jaylen brown last 8 games vs pistons" answered with the Celtics' last 8
# games, "Knicks home record" with their overall record, "career points
# leaders" with this season's, and "Podziemski game log without curry" with
# his whole log. Each was fast, fluent and about something else. The split
# and a range of seasons are read for every shape for the same reason: a
# reader that is not about splits or ranges answered them with one season.
# A line kept under or over a number ("under 14 FTA", "with 25 minutes") is
# read onto the relation by `measure_filters`; a unit asked of a measure
# ("points per 100 possessions", a season total) is the `Measure`'s one
# cell, `rate`, which no relation table declares (a unit narrows no games)
# and two shapes take beyond their relation's (the season line's ranking,
# the team compiler's total). The split - the role family's one cell, whose
# value is not typed yet (:data:`Split`) - is set by any split asked for;
# the bare starter/bench category is a table of both halves, which a shape
# that honors one named half (``ShapeCells.sides``) does not state.


def unhonored_cells(scope: Filtered, honored: frozenset[str]) -> list[str]:
    """The cells ``scope`` sets that ``honored`` does not hold, in the order
    a decline names them (:meth:`Filtered.cells`, :data:`CELL_ORDER`): the
    relation's own check of a cell set against its table
    (``compose.core._check_relation_scoping``).

    Over :meth:`Filtered.cells`, every family's and the split's.

    .. versionadded:: 6.0.0
    """
    held = scope.cells() - honored
    return [cell for cell in CELL_ORDER if cell in held]


# What the words ask whose reader reads a player name at all - resolving it,
# filtering on it, or refusing because of it. A name the question does not
# support is only worth refusing over where the answer would actually be about
# that player; for a team's record and two teams' meetings the name is not
# read, so a stray one changes nothing. No test reads the readers' source
# for it.
PLAYER_ASKS: frozenset[PointShape] = frozenset(
    {
        NETPOINTS_FINGERPRINT,
        PLAYER_LOG,
        PLAYER_RANKING,
        PLAYER_COMPARISON,
        SEASON_HISTORY,
        PLAYER_MEETINGS,
        NETPOINTS_RATINGS,
        PLAYER_SPLITS,
        PERIOD_LOG,
        PLAYER_LINE,
        LINE_RECORD,
        SHOT_CHART,
        SHOT_DISTANCE,
        GAME_HIGHS,
        LINE_RUNS,
        TEAM_PERIOD_TOTAL,
        GAMES_COUNTED,
        PRESENCE_SPLIT,
    }
)
"""What the words ask whose reader reads a ``player`` or ``players`` slot.

.. versionadded:: 2.1.0

.. versionchanged:: 6.0.0
   ``PLAYER_INTENTS`` until Phase 3, step 4: the grammar's keys.
"""

OWN_TEAM_RESTORABLE_ASKS: frozenset[PointShape] = PLAYER_ASKS - {PLAYER_RANKING, PLAYER_COMPARISON, PLAYER_MEETINGS, TEAM_PERIOD_TOTAL}
"""What the words ask where a player's OWN team, named beside him, is his
tenure (``Cuts.tenure``): every
shape a reader reads one player by - never a ranking, a comparison or a
pair's meetings, whose players are several. The relation narrows by it
(``player_relation._narrow_player_games``), and a shape whose words do not
state it is declined by the planner's one check by the cell
(``compose.plan.cells_unhonored``), naming the team - never answered over
every game.

"lebron stats as a starter for Miami" (yardstick-v2 F166) is his Miami
seasons, never his current (Lakers) one with "Miami" unread. The subject reading
reads "for <team>", "with <team>", "as a <team>", the team beside his name
(``subject._team_after_for``, ``_team_beside_player``) and, with no season
also named, defaults ``span`` to "career" too - a historical team names a
tenure, not "now" (``subject._apply_own_team``). Written to the tenure,
never the model's team, which a game log still reads its own way
(:func:`~association.query.player_relation.team_slot_for_player`).

.. versionadded:: 4.4.0

.. versionchanged:: 6.0.0
   ``OWN_TEAM_RESTORABLE_INTENTS`` until Phase 3, step 4: the grammar's keys.
   Every single player's shape since Phase 5, step 6 (ISSUES.md #436),
   where it was ``player_stat``'s and the high's alone.
"""
