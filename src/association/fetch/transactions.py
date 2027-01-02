"""ESPN's transactions: dated English sentences, and the grammar that reads them.

``transactions?season={year}`` serves a CALENDAR year's transactions from 2000
on, each a date, the team that announced it and a sentence - "Acquired G Seth
Curry, F Grant Williams and a 2027 first-round pick from Dallas in exchange for
F P.J. Washington Jr." - with no athlete id and no other team as a field
(``DATA.md``, "Transactions are published as dated sentences, from 2000").

Two halves. :func:`parse_transactions` keeps what ESPN served, verbatim: the
``transactions`` table. :func:`read_sentence` reads one sentence into a
:class:`Mention` per player it names: what happened to him, and the team he
left and the team he joined where the sentence states them. The second is run
at load time (:mod:`association.fetch.repairs.player_transactions`), over the
rows as stored, so a better grammar needs a ``data load`` and no request.

**How a sentence is read.** It is cut into segments, one per verb
(:func:`_transaction_segments`): "Waived F Georges Niang. Acquired G Eric
Gordon from Philadelphia" is two, and so is "sent G Jeff Teague to Indiana,
which sent G George Hill to Utah", whose second verb's subject is Indiana.
Inside a segment the players, the teams and the word that turns a trade round
("for") are read off in order (:class:`_Events`), and the verb says which way
the players ahead of that word went. A team a sentence does not state is left
None - "Acquired G James Harden in exchange for C Jarrett Allen" names no
other team, and a multi-team trade that says only who came leaves where the
outgoing players went unsaid.

.. versionadded:: 7.0.0
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from association.nba.season import eastern_date

log: logging.Logger = logging.getLogger("association.fetch.transactions")

TRANSACTIONS_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/transactions"
"""One calendar year's transactions, newest first, asked with ``season`` and ``limit``.

.. versionadded:: 7.0.0
"""

TRANSACTIONS_FIRST_YEAR = 2000
"""The first calendar year ESPN serves transactions for: 1999 and before answer a count of 0, and 2000 begins on November 2.

.. versionadded:: 7.0.0
"""

TRANSACTIONS_PAGE_SIZE = 1000
"""Rows asked for per page. The endpoint pages at 25 by default and honors more: the largest year on record (2004) holds 646, so a year is one request.

.. versionadded:: 7.0.0
"""

TRANSACTIONS_SETTLE_DAYS = 31
"""How many days after a calendar year ends its transactions are still asked for.

ESPN dates an entry by the day it happened and may file it later, so a year
read on its last evening is not yet the whole year.

.. versionadded:: 7.0.0
"""


def transaction_years(seasons: list[int], today: date) -> list[int]:
    """The calendar years a season's transactions fall in - the one it begins in and the one it ends in - that ESPN serves and have begun.

    .. versionadded:: 7.0.0
    """
    return sorted({year for season in seasons for year in (season - 1, season) if TRANSACTIONS_FIRST_YEAR <= year <= today.year})


def transactions_settled(year: int, today: date) -> bool:
    """Whether a calendar year's transactions are all in: :data:`TRANSACTIONS_SETTLE_DAYS` past its end.

    .. versionadded:: 7.0.0
    """
    return today > date(year, 12, 31) + timedelta(days=TRANSACTIONS_SETTLE_DAYS)


def fetch_transactions_year(get_json: Callable[[str, dict[str, Any]], Any], year: int) -> list[dict[str, Any]] | None:
    """Every entry ESPN serves for one calendar year, newest first, or None where it did not serve them all.

    Pages until the response's own ``pageCount`` is read. A page that is no
    answer, or fewer entries than the ``count`` declared, is None with a
    warning rather than a short list: the caller holds an earlier read of the
    year, and a short one written over it would lose entries with no error.

    .. versionadded:: 7.0.0
    """
    found: list[dict[str, Any]] = []
    page, pages, declared = 1, 1, 0
    while page <= pages:
        data = get_json(TRANSACTIONS_URL, {"season": year, "limit": TRANSACTIONS_PAGE_SIZE, "page": page})
        if not isinstance(data, dict) or not isinstance(data.get("count"), int):
            log.warning("transactions %d: page %d was no answer - keeping what is on disk", year, page)
            return None
        declared, pages = data["count"], int(data.get("pageCount") or 0)
        # A year with none has no such key at all.
        found.extend(data.get("transactions") or [])
        page += 1
    if len(found) != declared:
        log.warning("transactions %d: ESPN declared %d entries and served %d - keeping what is on disk", year, declared, len(found))
        return None
    return found


def parse_transactions(served: list[dict[str, Any]], year: int) -> list[dict[str, Any]]:
    """The ``transactions`` rows of one calendar year, as ESPN served them.

    ``sequence`` numbers the year's entries oldest first, so a new entry at the
    end of a growing year leaves the numbers before it alone (one ESPN files
    late, under an earlier day, does not). ``date`` is the stamp
    as served (midnight Pacific, in UTC) and ``transaction_date`` the day it
    names. The sentence is verbatim, its spelling and doubled spaces included.

    .. versionadded:: 7.0.0
    """
    rows: list[dict[str, Any]] = []
    for sequence, item in enumerate(reversed(served), start=1):
        team = item.get("team") or {}
        stamp = str(item.get("date") or "")
        rows.append(
            {
                "year": year,
                "sequence": sequence,
                "date": stamp,
                "transaction_date": eastern_date(stamp),
                "team_id": str(team["id"]) if team.get("id") is not None else None,
                "team_name": team.get("displayName"),
                "description": item.get("description"),
            }
        )
    return rows


# ---------------- what a sentence says ----------------

MOVES: frozenset[str] = frozenset({"traded", "signed", "re_signed", "claimed", "waived", "released", "bought_out", "contract_expired", "contract_ended"})
"""The kinds that put a player on a team or take him off one.

Every other kind (an assignment to the G League, the injured list, an option,
an offer sheet, a trade of draft rights) leaves him where he was, and its
:class:`Mention` states no team for an ordinary one.

.. versionadded:: 7.0.0
"""


@dataclass(frozen=True)
class Mention:
    """One player named in one transaction, and what it says happened to him.

    ``kind`` is a closed set (:data:`KINDS`). ``contract`` is the contract the
    words name (``ten_day``, ``two_way``, ``rest_of_season``, ``rookie_scale``,
    ``multi_year``) and None where they name none. ``from_team_id`` and ``to_team_id`` are the teams he left
    and joined where the sentence states them, None where it does not.
    ``name`` is as written, a surname standing for a player the same entry
    named in full excepted, and a curly apostrophe straightened.

    .. versionadded:: 7.0.0
    """

    kind: str
    name: str
    position: str | None = None
    contract: str | None = None
    from_team_id: str | None = None
    to_team_id: str | None = None


@dataclass(frozen=True)
class SentenceReading:
    """Every player one entry names, and the clauses nothing here reads.

    ``unread`` holds a clause whose verb is unknown, or whose verb is about a
    player and names none: what the grammar missed, for the coverage measure.
    A clause about staff, or a trade of picks alone, is read and names nobody.

    .. versionadded:: 7.0.0
    """

    mentions: tuple[Mention, ...]
    unread: tuple[str, ...]


# ---------------- teams ----------------

_NICKNAMES: dict[str, str] = {
    "Hawks": "1", "Celtics": "2", "Pelicans": "3", "Bulls": "4", "Cavaliers": "5", "Cavs": "5", "Mavericks": "6", "Nuggets": "7", "Pistons": "8", "Warriors": "9",
    "Rockets": "10", "Pacers": "11", "Clippers": "12", "Lakers": "13", "Heat": "14", "Bucks": "15", "Timberwolves": "16", "Nets": "17", "Knicks": "18", "Magic": "19",
    "76ers": "20", "Sixers": "20", "Suns": "21", "Trail Blazers": "22", "Blazers": "22", "Kings": "23", "Spurs": "24", "Thunder": "25", "SuperSonics": "25", "Sonics": "25",
    "Jazz": "26", "Wizards": "27", "Raptors": "28", "Grizzlies": "29", "Grizzles": "29", "Bobcats": "30",
}  # fmt: skip
_CITIES: dict[str, str] = {
    "Atlanta": "1", "Boston": "2", "New Orleans": "3", "Chicago": "4", "Cleveland": "5", "Dallas": "6", "Denver": "7", "Detroit": "8", "Golden State": "9", "Houston": "10",
    "Indiana": "11", "Miami": "14", "Milwaukee": "15", "Minnesota": "16", "New Jersey": "17", "Brooklyn": "17", "New York": "18", "N.Y.": "18", "Orlando": "19", "Philadelphia": "20",
    "Phoenix": "21", "Portland": "22", "Sacramento": "23", "San Antonio": "24", "Seattle": "25", "Oklahoma City": "25", "Utah": "26", "Washington": "27", "Toronto": "28",
    "Memphis": "29", "Vancouver": "29",
}  # fmt: skip
# Two franchises have been Charlotte and two the Hornets: the first Charlotte
# team moved to New Orleans in the summer of 2002 and dropped the nickname in
# 2013, and the one founded in 2004 took it up in May 2014.
_CHARLOTTE_LEFT = "2002-07-01"
_HORNETS_RETURNED = "2014-05-20"
# Los Angeles is two teams; which one is read off the rest of the entry.
_LOS_ANGELES = ("Los Angeles", "L.A.", "LA")
_LA_TEAMS = {"Clippers": "12", "Lakers": "13"}

_BY_LENGTH = sorted([*_NICKNAMES, "Hornets"], key=len, reverse=True)
_NICKNAME = "|".join(re.escape(n) for n in _BY_LENGTH)
_CITY = "|".join(re.escape(c) for c in sorted([*_CITIES, "Charlotte", *_LOS_ANGELES], key=len, reverse=True))
# A city with or without its nickname, a nickname alone, or a nickname after a
# word that is no city as spelled ("Sacaramento Kings").
_TEAM = re.compile(rf"(?:(?P<city>{_CITY})(?:\s+(?P<nick>{_NICKNAME}))?|(?:[A-Z][a-z]+\s+)?(?P<alone>{_NICKNAME}))(?P<owns>'s?)?(?![\w'-])")


def _transaction_team(match: re.Match[str], day: str, text: str, own: str | None) -> str | None:
    """The franchise a matched team name meant on ``day``; None for a Los Angeles the entry does not settle."""
    nick, city = match["nick"] or match["alone"], match["city"]
    if nick == "Hornets" and city != "New Orleans":
        return "3" if day < (_CHARLOTTE_LEFT if city else _HORNETS_RETURNED) else "30"
    if nick and nick != "Hornets":
        return _NICKNAMES[nick]
    if city == "Charlotte":
        return "3" if day < _CHARLOTTE_LEFT else "30"
    if city in _LOS_ANGELES:
        named = {team for word, team in _LA_TEAMS.items() if word in text} or ({own} & set(_LA_TEAMS.values()))
        return named.pop() if len(named) == 1 else None
    return _CITIES[city]


# ---------------- words ----------------

# Every verb an entry is written with, misspellings as ESPN serves them.
# "in" and "out" are a trade's two ways round.
_VERBS: dict[str, str] = {
    **dict.fromkeys(["acquired", "aacquired", "acquire", "received", "receives", "obtained", "acquiring"], "in"),
    **dict.fromkeys(["traded", "trades", "sent", "sends", "sending", "send", "dealt"], "out"),
    **dict.fromkeys(["signed", "singed", "signs", "agreed", "added", "inked"], "signed"),  # codespell:ignore singed - as ESPN spells it
    **dict.fromkeys(["re-signed", "resigned"], "re_signed"),
    **dict.fromkeys(["waived", "waives", "waiverd", "waive", "waiving", "waoved", "cut"], "waived"),
    **dict.fromkeys(["released"], "released"),
    **dict.fromkeys(["claimed", "awarded"], "claimed"),
    **dict.fromkeys(["placed", "place", "plced", "placced", "paced", "transferred", "moved", "deactivated"], "injured_list"),
    **dict.fromkeys(["activated", "removed", "actviated", "actiavted"], "activated"),  # codespell:ignore actiavted - as ESPN spells it
    **dict.fromkeys(["assigned", "re-assigned", "reassigned", "returned"], "assigned"),
    **dict.fromkeys(["recalled", "recall", "reacalled", "called"], "recalled"),
    **dict.fromkeys(["exercised", "excercised", "picked"], "option_exercised"),  # codespell:ignore excercised - as ESPN spells it
    **dict.fromkeys(["declined", "elected", "did", "decided", "opt"], "option_declined"),
    **dict.fromkeys(["matched", "retained"], "offer_matched"),
    **dict.fromkeys(["offered", "made", "tendered"], "qualifying_offer"),
    **dict.fromkeys(["extended"], "extended"),
    **dict.fromkeys(["withdrew", "renounced", "rennounced"], "renounced"),
    **dict.fromkeys(["rescinded"], "rescinded"),
    **dict.fromkeys(["suspended", "suspension"], "suspended"),
    **dict.fromkeys(["reinstated"], "reinstated"),
    **dict.fromkeys(["fined"], "fined"),
    **dict.fromkeys(["converted"], "converted"),
    **dict.fromkeys(["bought", "negotiated"], "bought_out"),
    **dict.fromkeys(["voided", "terminated", "ended"], "contract_ended"),
    **dict.fromkeys(["expired"], "contract_expired"),
    **dict.fromkeys(["announced", "reached", "designated", "requested"], "announced"),
    **dict.fromkeys(["named", "nameed", "fired", "hired", "promoted", "demoted", "appointed", "renewed", "purchased", "entered", "approved", "relieved"], "staff"),
}

KINDS: frozenset[str] = (frozenset(_VERBS.values()) - {"in", "out", "announced", "staff"}) | {"traded", "rights_traded", "offer_sheet", "retired", "other"}
"""Every kind a :class:`Mention` may be of.

``rights_traded`` is a trade of a player's draft rights, who was on neither
team; ``offer_sheet`` is signed and not yet a move (the old team may match);
``extended`` and ``converted`` change a contract and no roster.

.. versionadded:: 7.0.0
"""

# A verb inside one of these is a word about a player already named, not the
# start of a clause: "who had been waived by Cleveland", "the trade that sent".
_NOT_A_CLAUSE = frozenset({"been", "was", "were", "be", "not", "to", "had", "a", "an", "the", "undisclosed"})
_POSITION_WORD = r"(?:[Gg]uards?|gaurd|guart|[Ff]orwards?|foward|forwartd|[Cc]enters?|ceneter|cemter|cetner|swingm[ae]n)"  # codespell:ignore gaurd,foward - as ESPN spells them
_POSITION = re.compile(rf"(?:{_POSITION_WORD}(?:[-/]{_POSITION_WORD})*|(?:PG|SG|SF|PF|GF|FG|FC|CF|[GFCDK](?:[-/][GFC])*)s?|[gfc](?:-[gfc])?)$")
_ABBREVIATION = re.compile(r"(?:Jr|Sr|St|Dr|Mr|No|Jan|Feb|Aug|Sept|Oct|Nov|Dec|vs|[A-Z]|(?:[A-Z]\.)+[A-Z]?)\.$")
_SUFFIX = re.compile(r"(?:Jr|Sr|I{2,3}|IV|V)\.?$")
# The lower-case words an entry puts beside a name, which are none of it.
_FUNCTION_WORDS = frozenset(
    "a after all allowing also an and as at before both but by cash during effective for from had has his in indefinitely is it its making more of off on one option options or out over remainder "
    "rights sent signed since the their then three through to traded two under until via was waived were which who whose will with without".split()
)
# Lower-case words inside a name, read as part of it only before another word of it.
_PARTICLES = frozenset({"de", "da", "van", "von", "der", "la", "le", "du", "el", "al", "bin", "a", "dos", "di"})
# Capitalized words that are nobody's name.
_NO_NAME = frozenset(
    "NBA NBADL NBAGL NBDL WNBA League Team Terms Free Agent Agents Rookie Restricted Unrestricted Player Contract Development Two Achilles Traded One Along January February March April "
    "May June July August September October November December Exhibit Rest-of-Season Rest Bird MLE The BRK Also Draft Not For Scale".split()
)
# Of those, the ones that end a name already begun; the rest are somebody's surname ("Sean May").
_ENDS_A_NAME = frozenset("NBA NBADL NBAGL NBDL WNBA League Team Terms Free Agent Contract Traded One Along Not For".split())
_STAFF = re.compile(
    r"\b(?:coach\w*|trainer\w*|manager\w*|director\w*|president\w*|scout\w*|coordinator\w*|executive\w*|consultant\w*|broadcast\w*|analyst\w*|owner\w*|chairman|counsel|physician\w*|officer\w*|assistants?|advis[eo]r\w*)\b",
    re.IGNORECASE,
)
_DEVELOPMENT_LEAGUE = re.compile(r"NBADL|NBAGL|NBDL|D-League|G[ -]League|Development League", re.IGNORECASE)
_MANY_TEAMS = re.compile(r"\b(?:three|four|five|six|seven|multi|[3-7])[- ]?(?:team|way|player)\b", re.IGNORECASE)
_OTHER_PARTIES = re.compile(rf"(?:as part of|in)\s+(?:a\s+)?{_MANY_TEAMS.pattern}\s+\w+\s+(?:with|involving)\b.*$", re.IGNORECASE)
# What ESPN's wire copy ran on into: another sport's heading ("HOCKEY ------").
_NEXT_SPORT = re.compile(r"\s+[A-Z]{6,}\s+-{3,}.*$", re.DOTALL)
# Another team's entry inside this one ("PORTLAND TRAIL BLAZERS - Acquired").
_HEADING = re.compile(r"(?:^|(?<=[.\s]))(?![Rr]e-)((?:[A-Z][\w'/]*\s+){0,3}[A-Z][\w'/]*)\s*(?:\([^)]*\)\s*)?-{1,2}\s*(?=(?:Signed|Acquired|Released|Waived|Named|Traded|Re-signed)\b)")
_TOKEN = re.compile(r"[,;()]|[^\s,;()]+")
# What a person is called between the verb and his name.
_BEFORE_A_NAME = frozenset({"and", "for", "with", "of", "on", "agent", "agents", ",", "&", "him", "free", "both", "as", "rookie", "along", "ad", "then"})


@dataclass(frozen=True)
class _Segment:
    """One verb of an entry with the words it governs, and whose verb it is."""

    verb: str | None
    tokens: tuple[str, ...]
    #: The team the clause names as its subject ("Cleveland received"), else None.
    subject: str | None = None
    #: Whether the subject is the team the clause before ended on ("who sent").
    relative: bool = False

    @property
    def text(self) -> str:
        """The clause as words."""
        return " ".join(self.tokens)


def _transaction_tokens(text: str) -> list[str]:
    """The words of an entry, its brackets, commas and semicolons apart, a quoted nickname dropped."""
    text = re.sub(r"\s*[\"\u201c][^\"\u201d]*[\"\u201d]\s*", " ", text)
    text = re.sub(r"\bthe (warriors|pacers)\b", lambda m: f"the {m[1].title()}", text)
    text = re.sub(r"\b([GFC])'s\b", r"\1s", text)
    text = re.sub(r"\b([GFC]s)\.", r"\1", re.sub(r"\.\.+", ".", text))
    tokens = _TOKEN.findall(text)
    if tokens and not _ABBREVIATION.match(tokens[-1]):
        tokens[-1] = tokens[-1].rstrip(".") or "."
    return tokens


def _transaction_verb(tokens: list[str], i: int) -> str | None:
    """The kind of verb at ``i``, None where the word is none or only describes somebody already named."""
    if i >= len(tokens):
        return None
    verb = _VERBS.get(tokens[i].rstrip(".").lower())
    if verb is None or (i and tokens[i - 1].lower() in _NOT_A_CLAUSE):
        return None
    return verb


def _transaction_sentences(tokens: list[str]) -> Iterator[list[str]]:
    """The entry's sentences. A full stop ends one unless it belongs to the
    word ("Jr.", "L.A."), and after such a word where a clause begins next
    ("Signed F Kelly Oubre Jr. Waived ..."). A semicolon does where a clause
    begins next and is a comma elsewhere ("... Dario Saric; G Jerryd Bayless")."""
    start = 0
    for i, token in enumerate(tokens[:-1]):
        following = _transaction_opens(tokens, i + 1)
        ends = following if token == ";" or _ABBREVIATION.match(token) else token.endswith(".") and tokens[i + 1][0].isupper()
        if ends:
            yield [*tokens[start:i], token.rstrip(";") if _ABBREVIATION.match(token) else token.rstrip(".;")]
            start = i + 1
    yield tokens[start:]


def _transaction_opens(tokens: list[str], i: int) -> bool:
    """Whether a clause begins at ``i``: a verb, or a position, a name and then a verb ("G Von Wafer Waived")."""
    if _transaction_verb(tokens, i) is not None:
        return True
    if not _POSITION.match(tokens[i]):
        return False
    _name, after = _transaction_name(tokens, i + 1)
    return any(_transaction_verb(tokens, j) is not None for j in range(after, min(after + 4, len(tokens)))) and after > i + 1


def _transaction_segments(text: str, day: str, own: str | None) -> Iterator[_Segment]:
    """The entry's clauses, one per verb, each with the team that did it."""
    for sentence in _transaction_sentences(_transaction_tokens(text)):
        words = [t for t in sentence if t]
        if not words:
            continue
        starts = list(_transaction_starts(words, text, day, own))
        if not starts:
            yield _Segment(None, tuple(words))
            continue
        for index, (at, verb_at, subject, relative) in enumerate(starts):
            end = starts[index + 1][0] if index + 1 < len(starts) else len(words)
            verb = _transaction_verb(words, verb_at)
            if verb == "out" and at == 0 and verb_at and subject is None and _POSITION.match(words[0]):
                # Early 2007's entries put the player first ("G Juan Dixon
                # Traded for G Fred Jones") and file him under the team he
                # came TO: the box scores say so of every one of them.
                verb = "in"
            yield _Segment(verb, tuple([*words[at:verb_at], *words[verb_at + 1 : end]] if subject is None and not relative else words[verb_at + 1 : end]), subject, relative)


def _transaction_starts(words: list[str], text: str, day: str, own: str | None) -> Iterator[tuple[int, int, str | None, bool]]:
    """Where each clause of a sentence begins, where its verb stands, its named
    subject team, and whether its subject is a "who" or "which"."""
    previous = -1
    for i in range(len(words)):
        if _transaction_verb(words, i) is None:
            continue
        if previous < 0:
            team = _TEAM.fullmatch(" ".join(w for w in words[:i] if w not in ("The", "the", "also")))
            yield (0, i, _transaction_team(team, day, text, own) if team else None, False)
        elif (named := _transaction_named_before(words, i, previous)) is not None:
            yield (named[0], i, _transaction_team(named[1], day, text, own), False)
        elif words[i - 1].lower() in ("who", "which"):
            yield (i - 1, i, None, True)
        elif _transaction_verb(words, previous) in ("in", "out") and words[i].lower() in ("sending", "sends", "sent"):
            # "... as part of a seven-team deal that sends F Kevin Durant to Houston".
            yield (i, i, None, False)
        elif words[i - 1].lower() in ("and", ",", "also", "then", ";"):
            yield (i - 1, i, None, False)
        else:
            continue
        previous = i


def _transaction_named_before(words: list[str], i: int, after: int) -> tuple[int, re.Match[str]] | None:
    """The team standing between "and", "while" or a comma and the verb at ``i`` ("and Boston sent"), with where the clause begins."""
    for at in range(i - 2, max(after, i - 6), -1):
        if words[at].lower() in ("and", "while", ","):
            team = _TEAM.fullmatch(" ".join(w for w in words[at + 1 : i] if w.lower() != "the"))
            return (at, team) if team else None
    return None


# ---------------- who and where, in order ----------------


@dataclass
class _Player:
    """A name as it is met, with what the words around it have said so far."""

    name: str
    position: str | None
    rights: bool
    #: Where his name ended, for the contract the words after it name.
    end: int
    begin: int
    #: The team said of him alone: "(Portland)", "who had been with the Nets".
    beside: str | None = None


@dataclass
class _Events:
    """A segment read left to right: players, teams by the word before each, and "for"."""

    players: list[_Player] = field(default_factory=list)
    #: ("player", index), ("from" | "to" | "with" | "team", id) or ("for", None), as met.
    order: list[tuple[str, Any]] = field(default_factory=list)


def _transaction_slipped(tokens: list[str] | tuple[str, ...], i: int, read: int) -> bool:
    """Whether a lower-case word is the surname of a name one word long, its capital dropped ("Smush parker")."""
    return read == 1 and tokens[i].isalpha() and tokens[i].islower() and tokens[i] not in _FUNCTION_WORDS


def _transaction_name(tokens: list[str] | tuple[str, ...], i: int, positioned: bool = False) -> tuple[str, int]:
    """The name beginning at ``i`` and where it ends; "" where none does.
    After a position (``positioned``) its first word may have lost its capital ("guard carlos Delfino")."""
    words: list[str] = []
    if positioned and _transaction_uncapitalized(tokens, i):
        words, i = [tokens[i].capitalize()], i + 1
    while i < len(tokens) and len(words) < 5:
        token = tokens[i]
        if token == "," and words and _SUFFIX.match("".join(tokens[i + 1 : i + 2])):
            i += 1
            continue
        if words and token.endswith("'s") and token[0].isupper():
            return " ".join([*words, token[:-2]]), i + 1
        read = _transaction_name_word(tokens, i, len(words))
        if read is None:
            break
        words.append(read)
        i += 1
        if _SUFFIX.match(token) and len(words) > 1:
            break
    return _transaction_name_closed(words), i


def _transaction_uncapitalized(tokens: list[str] | tuple[str, ...], i: int) -> bool:
    """Whether a lower-case word is a given name, a surname standing after it."""
    return i + 1 < len(tokens) and tokens[i].isalpha() and tokens[i].islower() and tokens[i] not in _FUNCTION_WORDS and _transaction_names(tokens[i + 1], True)


def _transaction_name_word(tokens: list[str] | tuple[str, ...], i: int, read: int) -> str | None:
    """The word at ``i`` as the next of a name ``read`` words long, None where it is none of it."""
    token = tokens[i]
    if read and token in _PARTICLES and i + 1 < len(tokens) and tokens[i + 1][0].isupper():
        return token
    if _transaction_slipped(tokens, i, read) or _transaction_names(token, bool(read)):
        return token[0].upper() + token[1:]
    return None


def _transaction_name_closed(words: list[str]) -> str:
    """The name its words make, a sentence's full stop dropped and its own ("Jr.", "A. B.") kept."""
    name = " ".join(words)
    return name if not words or _ABBREVIATION.search(name) or _SUFFIX.search(words[-1]) else name.rstrip(".")


def _transaction_names(token: str, inside: bool) -> bool:
    """Whether a word can be one of a name's: capitalized, and no verb, position, league or month."""
    if not token[0].isalpha() or not token[0].isupper() or token in (_ENDS_A_NAME if inside else _NO_NAME) or token.endswith("'s"):
        return False
    if token.lower() in _VERBS:
        return False
    return not _POSITION.match(token)


def _transaction_events(segment: _Segment, text: str, day: str, own: str | None, known: list[str]) -> _Events:
    """Read a segment's players and teams in order.

    A name is read after a position, or bare where a name may stand (after the
    verb, a list's comma or "and", "the rights to"): never beside a staff
    title, and one bare word only as the surname of somebody the entry has
    already named in full (``known``).
    """
    events = _Events()
    tokens = _transaction_read_to(segment)
    staff = bool(_STAFF.search(segment.text))
    rights = False
    position: str | None = None
    origin: str | None = None
    i = 0
    while i < len(tokens):
        token = tokens[i]
        lowered = token.lower()
        if _POSITION.match(token) and not (token == "G" and tokens[i + 1 : i + 2] == ("League",)):
            position, i = token, i + 1
            continue
        team = _transaction_team_at(tokens, i) if position is None else None
        if team is not None:
            found, i = team
            named = _transaction_team(found, day, text, own)
            at = i - len(found.group().split())
            if i < len(tokens) and _POSITION.match(tokens[i]) and not (at and tokens[at - 1].lower() in ("from", "to", "with", "the")):
                # "Acquired Minnesota G Mike Conley Jr. and Detroit G Jaden Ivey".
                origin = named
            elif not found["owns"]:
                _transaction_add_team(events, tokens, at, named)
                rights = False
            continue
        name, after = _transaction_name(tokens, i, position is not None)
        name = _transaction_allowed(name, position, tokens, i, staff, known)
        if name:
            events.order.append(("player", len(events.players)))
            events.players.append(_Player(name, position, rights, after, i, origin if origin != own else None))
            origin = None
            i = after
            position = None
            continue
        if name or after > i:
            i = max(after, i + 1)
            position = None
            continue
        rights = _transaction_word(events, tokens, i, lowered, rights)
        position = position if token == "," else None
        i += 1
    return events


def _transaction_team_at(tokens: tuple[str, ...], i: int) -> tuple[re.Match[str], int] | None:
    """The team named from token ``i`` and where its name ends."""
    if not (tokens[i][0].isupper() or tokens[i][0].isdigit()):
        return None
    found = _TEAM.match(" ".join(tokens[i : i + 4]))
    return (found, i + len(found.group().split())) if found else None


def _transaction_add_team(events: _Events, tokens: tuple[str, ...], at: int, team: str | None) -> None:
    """A team as the word before it says it: from, to, with, or beside one player."""
    before = at - 1 if at and tokens[at - 1].lower() != "the" else at - 2
    word = tokens[before].lower() if before >= 0 else ""
    earlier = " ".join(tokens[max(0, before - 3) : before]).lower()
    bracket = before if word == "(" else before - 1 if word == "from" and before and tokens[before - 1] == "(" else None
    if events.players and (events.players[-1].end == bracket or earlier.endswith(("had been", "been waived", "was waived"))):
        events.players[-1].beside = team
        return
    if bracket is not None or word == "via":
        return  # whose pick it was: "a first-round pick (via Detroit)"
    events.order.append((word if word in ("from", "to", "with") else "team", team))


def _transaction_allowed(name: str, position: str | None, tokens: tuple[str, ...], i: int, staff: bool, known: list[str]) -> str:
    """The name where one may stand, "" where the words are no player's."""
    if not name or position is not None:
        return name
    before = tokens[i - 1].lower() if i else ","
    if staff or not (before in _BEFORE_A_NAME or (before == "to" and i > 1 and tokens[i - 2].lower() == "rights")):
        return ""
    if " " in name:
        return name
    return next((full for full in reversed(known) if full.split()[-1] == name or _SUFFIX.sub("", full).strip().endswith(f" {name}")), "")


def _transaction_word(events: _Events, tokens: tuple[str, ...], i: int, lowered: str, rights: bool) -> bool:
    """A word that is no name, team or position: "for", "him", "rights to". Whether the list after it is of draft rights."""
    following = tokens[i + 1].lower() if i + 1 < len(tokens) else ""
    if lowered == "for" and not (following == "the" and tokens[i + 2 : i + 3] and tokens[i + 2].lower() in ("remainder", "rest")):
        events.order.append(("for", None))
        return False
    if lowered in ("him", "them"):
        events.order.append(("him", lowered))
    if lowered == "rights":
        return following in ("to", "of", "for")
    return rights


# ---------------- what each clause says of its players ----------------


@dataclass
class _Trade:
    """A trade read left to right, each player settled as the team that gave or took him is met.

    The verb says which way the players ahead of "for" went and "for" turns
    it round. "from X" settles the arriving players not yet settled and "to X"
    the leaving ones, so a list with two teams reads each player with his own.
    """

    subject: str | None
    arriving: bool
    players: list[_Player]
    settled: dict[int, tuple[str | None, str | None]] = field(default_factory=dict)
    pending: dict[bool, list[int]] = field(default_factory=lambda: {True: [], False: []})
    partners: set[str | None] = field(default_factory=set)
    #: Whether a list has already been sent somewhere.
    gone: bool = False

    def named_before(self, mentions: list[Mention]) -> None:
        """ "him" and "them": the players of the clause before, moving this way."""
        for mention in mentions:
            self.pending[self.arriving].append(len(self.players))
            self.players.append(_Player(mention.name, mention.position, False, 0, 0))

    def team(self, word: str, team: str | None) -> None:
        """A team met after ``word``: the other end of the players waiting for one."""
        self.partners.add(team)
        incoming = word != "to"
        if self.gone and not incoming and self.arriving and not self.pending[False]:
            # "... to Washington for G Gilbert Arenas and G Vince Carter and C
            # Marcin Gortat to Phoenix for ...": which of them came and which
            # went on, the words do not say.
            self.settled.update(dict.fromkeys(self.pending[True], (None, None)))
            self.pending[True], self.arriving = [], False
        for index in self.pending[incoming]:
            self.settled[index] = (team, self.subject) if incoming else (self.subject, team)
        self.pending[incoming] = []
        self.gone = self.gone or not incoming

    def close(self, several: bool) -> None:
        """Settle who is left: he went to or came from the one other team,
        where the clause names exactly one and the trade is not said to be
        among ``several``."""
        others = self.partners - {self.subject}
        only = next(iter(others)) if len(others) == 1 and not several else None
        for index in self.pending[True]:
            self.settled[index] = (self.players[index].beside or only, self.subject)
        for index in self.pending[False]:
            # After a list already sent somewhere, a player with no team of his
            # own is as likely what came back, the "for" left out.
            self.settled[index] = (None, None) if self.gone else (self.subject, self.players[index].beside or only)

    def mentions(self) -> list[Mention]:
        """Each player, from the team that gave him to the team that took him."""
        found = []
        for index, player in enumerate(self.players):
            origin, destination = self.settled[index]
            origin = player.beside or origin if destination == self.subject else origin
            found.append(Mention("rights_traded" if player.rights else "traded", player.name, player.position, None, origin, destination))
        return found


def _transaction_trade(segment: _Segment, events: _Events, subject: str | None, before: list[Mention]) -> list[Mention]:
    """A trade's players, by what stands around each (:class:`_Trade`)."""
    trade = _Trade(subject, segment.verb == "in", list(events.players))
    for what, value in events.order:
        if what == "player":
            trade.pending[trade.arriving].append(value)
        elif what == "him":
            trade.named_before(before[-1:] if value == "him" else before)
        elif what == "for":
            trade.arriving = not trade.arriving
        else:
            trade.team(what, value)
    trade.close(bool(_MANY_TEAMS.search(segment.text)))
    return trade.mentions()


_CONTRACTS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("offer_sheet", re.compile(r"offer sheet")),
    ("extension", re.compile(r"extension")),
    ("ten_day", re.compile(r"\b(?:10|ten)[- ]day", re.IGNORECASE)),
    ("two_way", re.compile(r"two-way|2-way", re.IGNORECASE)),
    ("rest_of_season", re.compile(r"(?:rest|remainder)[- ]of[- ](?:the[- ])?season", re.IGNORECASE)),
    ("rookie_scale", re.compile(r"rookie", re.IGNORECASE)),
    ("multi_year", re.compile(r"(?:multi|two|three|four|five|six|seven|\d)-?year")),
)
# What may stand between two players one contract covers.
_LIST_ONLY = re.compile(rf"(?:[\s,&]|\band\b|\bfree agents?\b|{_POSITION_WORD}|\b(?:PG|SG|SF|PF|FC|GF|[GFC])s?\b|[-/])*$")


def _transaction_contracts(segment: _Segment, events: _Events) -> list[str | None]:
    """The contract each player signed: the words after his name, or after the
    list he stands in ("Signed C Robin Lopez to a four-year contract and G
    Arron Afflalo and F Derrick Williams to two-year contracts")."""
    found: list[str | None] = [None] * len(events.players)
    later: str | None = None
    for index in range(len(events.players) - 1, -1, -1):
        begins = events.players[index + 1].begin if index + 1 < len(events.players) else len(segment.tokens)
        between = " ".join(segment.tokens[events.players[index].end : begins])
        if index + 1 == len(events.players) or not _LIST_ONLY.match(between):
            later = next((kind for kind, pattern in _CONTRACTS if pattern.search(between)), None)
        found[index] = later
    return found


def _transaction_read_to(segment: _Segment) -> tuple[str, ...]:
    """The clause's words up to where its players end: the other parties to a
    trade among several teams are named after it, and nothing says which of
    them gave whom."""
    if segment.verb in ("in", "out"):
        several = _OTHER_PARTIES.search(segment.text)
        return tuple(segment.text[: several.start()].split()) if several else segment.tokens
    if segment.verb in ("injured_list", "activated"):
        return tuple(_ENDS_AT.sub("", segment.text).split())
    return segment.tokens


_JOINS = frozenset({"signed", "re_signed", "claimed"})
_LEAVES = frozenset({"waived", "released", "bought_out", "contract_expired", "contract_ended"})


def _transaction_signed(segment: _Segment, events: _Events, subject: str | None, kind: str) -> list[Mention]:
    """The players who joined ``subject``: an extension and an offer sheet are kinds of their own and move nobody."""
    teams = [value for what, value in events.order if what == "from"]
    found = []
    for player, contract in zip(events.players, _transaction_contracts(segment, events), strict=True):
        said = {"offer_sheet": "offer_sheet", "extension": "extended"}.get(contract or "", kind)
        joins = said in _JOINS
        origin = player.beside or (teams[0] if len(teams) == 1 else None)
        found.append(Mention(said, player.name, player.position, None if said in ("offer_sheet", "extended") else contract, origin if joins else None, subject if joins else None))
    return found


def _transaction_kind(segment: _Segment) -> str:
    """What the clause says happened, its verb read with the words that change it."""
    verb, text = segment.verb or "other", segment.text.lower()
    if verb in ("announced", "qualifying_offer", "option_declined", "option_exercised") or (verb == "injured_list" and "waivers" in text):
        return next((kind for kind, pattern in _SAID if pattern.search(text)), "other" if verb == "announced" else verb)
    if verb == "injured_list" and not re.search(r"list|reserve|injured|\bil\b", text):
        return "assigned"
    if verb == "rescinded" and "qualifying" in text:
        return "renounced"
    if _DEVELOPMENT_LEAGUE.search(segment.text) and verb in ("out", "injured_list", "assigned"):
        return "assigned"
    return verb


# What a clause that only announces, declines or offers is about, in the order asked.
_SAID: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("waived", re.compile(r"waiver|waived|amnesty")),
    ("retired", re.compile(r"retire")),
    ("bought_out", re.compile(r"buyout|bought out")),
    ("offer_sheet", re.compile(r"match")),
    ("qualifying_offer", re.compile(r"qualifying offer|required tender")),
    ("signed", re.compile(r"agreement with (?:g|f|c|guard|forward|center)\b")),
    ("option_declined", re.compile(r"declin|opt(?:ed)? out|not (?:to )?(?:exercise|pick)|re-sign")),
    ("option_exercised", re.compile(r"option")),
)


def _transaction_mentions(segment: _Segment, events: _Events, subject: str | None, before: list[Mention]) -> list[Mention]:
    """The :class:`Mention` of each player in one clause."""
    kind = _transaction_kind(segment)
    if kind in ("in", "out"):
        return _transaction_trade(segment, events, subject, before)
    if kind in _JOINS:
        return _transaction_signed(segment, events, subject, kind)
    leaves = subject if kind in _LEAVES else None
    found = [Mention(kind, player.name, player.position, None, leaves, None) for player in events.players]
    meant = next((value for what, value in events.order if what == "him"), None)
    if not found and meant:
        return [Mention(kind, mention.name, mention.position, None, leaves, None) for mention in (before[-1:] if meant == "him" else before)]
    return found


# What a clause may be about that is no player.
_PICKS_OR_CASH = re.compile(r"\b(?:picks?|cash|considerations?|selections?|exception|refusal)\b", re.IGNORECASE)
# The player ends the clause's business at these words: what follows is the injury, the offense, the reason.
_ENDS_AT = re.compile(
    r"\b(?:on|from|off|to)\s+(?:from\s+)?(?:the\s+|their\s+)?(?:(?:injur\w*|injued|inactive|suspended|disabled)\s+(?:list|reserve|lift)|IL)\b[^,;]*?"
    rf"(?=\s+and\s+(?:(?:small|power)\s+)?(?:{_POSITION_WORD}|[GFC]s?)\s|$)",
    re.IGNORECASE,
)


def _transaction_entries(text: str, day: str, own: str | None) -> Iterator[tuple[str, str | None]]:
    """The entry's text by the team it is about: nearly always one, and where
    the wire copy ran on into another team's entry, that one too; another
    league's or sport's is left out."""
    text = " ".join(_NEXT_SPORT.sub("", text).replace("\u2019", "'").split())
    at, team = 0, own
    for heading in _HEADING.finditer(text):
        if team is not None or own is None:
            yield text[at : heading.start()], team
        named = _TEAM.fullmatch(heading[1].title().replace("76Ers", "76ers")) if "(" not in heading.group() else None
        at, team = heading.end(), _transaction_team(named, day, text, own) if named else None
        if team is None:
            return
    yield text[at:], team


def read_sentence(description: str, team_id: str | None, day: str) -> SentenceReading:
    """Read one entry: every player it names, and the clauses nothing reads.

    Args:
        description: The sentence as ESPN serves it.
        team_id: The team the entry is filed under, whose verbs these are.
        day: Its date, ``YYYY-MM-DD``: which franchise "Charlotte" was.

    .. versionadded:: 7.0.0
    """
    mentions: list[Mention] = []
    unread: list[str] = []
    for text, own in _transaction_entries(description, day, team_id):
        last_team: str | None = own
        subject = own
        before: list[Mention] = []
        for segment in _transaction_segments(text, day, own):
            subject = segment.subject or (last_team if segment.relative else own)
            if segment.verb == "staff":
                continue
            events = _transaction_events(segment, text, day, own, [m.name for m in mentions])
            found = _transaction_mentions(segment, events, subject, before)
            mentions.extend(found)
            teams = [value for what, value in events.order if what in ("from", "to", "with", "team")]
            last_team = teams[-1] if teams else last_team
            before = found or before
            if segment.verb is None or (not found and not _STAFF.search(segment.text) and not _PICKS_OR_CASH.search(segment.text)):
                unread.append(f"{segment.verb or ''}: {segment.text}".strip(": "))
    return SentenceReading(tuple(mentions), tuple(unread))
