"""One row per player per transaction, read from ESPN's sentences at load time:
the ``player_transactions`` table.

ESPN publishes a transaction as a date, a team and a sentence
(:mod:`association.fetch.transactions`), and this table is what the sentences
say: who, what kind of move, the team he left, the team he joined, and the
athlete id his name resolves to. It is built here rather than at the fetch
because both halves of it improve without a request: a better grammar re-reads
the sentences on disk, and a name settles as games are played. A rookie signed
in July has no box score until October, and a player traded in February none
for his new team until he plays; an id resolved once, on the day of the pull,
would stay missing.

**A name is never guessed at** (:func:`resolve`). Of the athletes who could
hold it as written, the one with a box score for a team the move names within
:data:`NEAR_DAYS` of it is the player; none or two there, and the one with a
box score for anybody in that time is. Otherwise the row keeps the name as
written and a NULL ``athlete_id``. That covers the name one athlete on record
holds too: a training-camp signing named Charles Smith is not the Charles
Smith who retired years before. A name nobody holds is read as a near spelling
only against the players of the teams the move names ("Jimmy Butle" signed by
Miami), and only where one is near. ``resolved_by`` says which it was.

.. versionadded:: 7.0.0
"""

from __future__ import annotations

import logging
from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

import duckdb
import pyarrow as pa
from rapidfuzz.distance import DamerauLevenshtein

from association.fetch.parse import match_key
from association.fetch.transactions import MOVES, Mention, read_sentence
from association.nba.season import eastern_date_sql

log: logging.Logger = logging.getLogger("association.fetch.repairs.player_transactions")

PLAYER_TRANSACTIONS = "player_transactions"
"""The table this module builds.

.. versionadded:: 7.0.0
"""

PLAYER_TRANSACTIONS_NEEDS: frozenset[str] = frozenset({"transactions", "players", "player_box_stats", "games"})
"""The tables it is built from: the sentences, the names, and who played for whom and when.

.. versionadded:: 7.0.0
"""

NEAR_DAYS = 365
"""How far from a transaction a box score may be and still say who was meant.

A year, because a player who misses a season to an injury is traded and
waived all the same, and a summer signing first plays months later.

.. versionadded:: 7.0.0
"""

_SPELLING_EDITS = 2
_SPELLING_MIN_LENGTH = 8
# A player waived is off the team: one who plays for it again inside this
# many days, past the day itself, is not the one the entry misspelled.
_STILL_THERE_DAYS = 60

OTHER_NAMES: dict[str, str] = {
    "Aleksandar Pavlovic": "Sasha Pavlovic",
    "Bill Walker": "Henry Walker",
    "Carlton Carrington": "Bub Carrington",
    "D.J. Mbenga": "Didier Ilunga-Mbenga",
    "Emanuel Ginobili": "Manu Ginobili",
    "Flip Murray": "Ronald Murray",
    "Guillermo Hernangomez": "Willy Hernangomez",
    "Iffe Lundberg": "Gabriel Lundberg",
    "Isaac Fontaine": "Ike Fontaine",
    "James Huff": "Jay Huff",
    "Jose Barea": "J.J. Barea",
    "Jose Juan Barea": "J.J. Barea",
    "Lorinza Harrington": "Junior Harrington",
    "Marcelo Huertas": "Marcelinho Huertas",
    "Mike Sweetney": "Michael Sweetney",
    "Moe Harkless": "Maurice Harkless",
    "Moe Wagner": "Moritz Wagner",
    "Muggsy Bogues": "Tyrone Bogues",
    "Omari Spellman": "Omari Rasulala Spellman",
    "Patrick Mills": "Patty Mills",
    "Penny Hardaway": "Anfernee Hardaway",
    "Pooh Jeter": "Eugene Jeter",
    "Roddy Beaubois": "Rodrigue Beaubois",
    "Roko Ukic": "Roko-Leni Ukic",
    "Ron Artest": "Metta World Peace",
    "Saer Sene": "Mouhamed Sene",
    "Stanislav Medvedenko": "Slava Medvedenko",
    "Toko Shengelia": "Tornike Shengelia",
    "Ty Ty Washington Jr.": "TyTy Washington Jr.",
    "Valdez Edgecombe": "VJ Edgecombe",
    "Vasa Micic": "Vasilije Micic",
    "Vassilis Spanoulis": "Vasileios Spanoulis",
    "Viacheslav Kravtsov": "Slava Kravtsov",
    "Vyacheslav Kravtsov": "Slava Kravtsov",
    "Walter Tavares": "Edy Tavares",
}
"""A name the entries use for a player ``players`` holds under another: a
nickname, a given name in full, a former name.

Each was met in an entry of 2000-2026 and read off the squad of the team that
announced it; it is one more holder of the name, held to the same box scores
as any other, so an entry here can settle a name and never force one. It is
not :data:`association.query.entities.PLAYER_NICKNAMES`, which reads what a
person types: these are how ESPN's own copy writes them.

.. versionadded:: 7.0.0
"""


def _player_transactions_key(name: str) -> str:
    """``name`` as two sources can be compared on it: :func:`~association.fetch.parse.match_key`, its apostrophes, full stops and case dropped ("PJ Washington", "P.J. Washington Jr.")."""
    return "".join(c for c in match_key(name.replace("\u2019", "'")).lower() if c not in "'.").strip()


_OTHER_BY_KEY = {_player_transactions_key(written): held for written, held in OTHER_NAMES.items()}


@dataclass
class Roster:
    """Who holds each name, and when each player had a box score for each team.

    .. versionadded:: 7.0.0
    """

    #: athlete id -> his name as ESPN's ``players`` holds it.
    names: dict[str, str]
    #: (athlete id, team id) -> the days of his box scores for it, in order.
    days: dict[tuple[str, str], list[int]]
    by_name: dict[str, set[str]] = field(init=False)
    by_key: dict[str, set[str]] = field(init=False)
    teams: dict[str, set[str]] = field(init=False)
    squads: dict[str, set[str]] = field(init=False)

    def __post_init__(self) -> None:
        """Index the names and the appearances both ways."""
        self.by_name, self.by_key, self.teams, self.squads = defaultdict(set), defaultdict(set), defaultdict(set), defaultdict(set)
        for athlete, name in self.names.items():
            self.by_name[" ".join(name.split())].add(athlete)
            self.by_key[_player_transactions_key(name)].add(athlete)
        for athlete, team in self.days:
            self.teams[athlete].add(team)
            self.squads[team].add(athlete)

    def played_near(self, athlete: str, team: str, day: int) -> bool:
        """Whether he has a box score for the team within :data:`NEAR_DAYS` of the day."""
        days = self.days.get((athlete, team), [])
        at = bisect_left(days, day - NEAR_DAYS)
        return at < len(days) and days[at] <= day + NEAR_DAYS

    def still_there(self, athlete: str, team: str, day: int) -> bool:
        """Whether he plays for the team in the weeks after the day."""
        days = self.days.get((athlete, team), [])
        at = bisect_left(days, day + 2)
        return at < len(days) and days[at] <= day + _STILL_THERE_DAYS

    def near(self, athletes: set[str], teams: set[str], day: int) -> set[str]:
        """Those of ``athletes`` who played for one of ``teams`` near the day."""
        return {athlete for athlete in athletes if any(self.played_near(athlete, team, day) for team in teams & self.teams.get(athlete, set()))}

    def active(self, athletes: set[str], day: int) -> set[str]:
        """Those of ``athletes`` who played for anybody near the day."""
        return {athlete for athlete in athletes if self.near({athlete}, self.teams.get(athlete, set()), day)}


def resolve(mention: Mention, teams: set[str], day: date, roster: Roster) -> tuple[str | None, str | None]:
    """The athlete a mention means and how his name settled, or ``(None, None)``.

    ``teams`` are the teams the move names, the one that announced it
    included. ``"team"``: the one holder of the name with a box score for one
    of them near the day. ``"season"``: the one with a box score for anybody.
    ``"spelling"``: nobody holds the name, and one player of those teams near
    the day is a near spelling of it. Two who could each be meant are never
    chosen between.

    .. versionadded:: 7.0.0
    """
    at = day.toordinal()
    key = _player_transactions_key(mention.name)
    exact = roster.by_name.get(mention.name, set())
    loose = roster.by_key.get(key, set()) | roster.by_name.get(_OTHER_BY_KEY.get(key, ""), set())
    for how, found in (
        ("team", roster.near(exact, teams, at)),
        ("team", roster.near(loose, teams, at)),
        ("season", roster.active(exact, at)),
        ("season", roster.active(loose, at)),
    ):
        if found:
            return (next(iter(found)), how) if len(found) == 1 else (None, None)
    squad = roster.near({athlete for team in teams for athlete in roster.squads.get(team, set())}, teams, at)
    alike = {athlete for athlete in squad if _player_transactions_alike(mention.name, roster.names.get(athlete, ""))}
    if mention.from_team_id and not mention.to_team_id:
        alike = {athlete for athlete in alike if not roster.still_there(athlete, mention.from_team_id, at)}
    return (next(iter(alike)), "spelling") if len(alike) == 1 else (None, None)


def _player_transactions_alike(written: str, held: str) -> bool:
    """Whether ``written`` is a slip for ``held``, or its surname behind a
    shorter or longer given name ("J Tsakalidis", "Wes Matthews", "Gustavo Ayon" for Gustavo Alfonso Ayon)."""
    ours, theirs = _player_transactions_key(written), _player_transactions_key(held)
    ours_words, their_words = ours.split(), theirs.split()
    if len(ours_words) > 1 and len(their_words) > 1 and ours_words[-1] == their_words[-1]:
        first, given = ours_words[0], their_words[0]
        if given.startswith(first) or first.startswith(given):
            return True
    return len(ours) >= _SPELLING_MIN_LENGTH and DamerauLevenshtein.distance(ours, theirs) <= _SPELLING_EDITS


def _player_transactions_roster(con: duckdb.DuckDBPyConnection, loaded: set[str]) -> Roster:
    """The names and appearances on ``con``: a person ESPN lists twice read
    once, where the merged box table is built."""
    box = "player_box_stats_deduped" if "player_box_stats_deduped" in loaded else "player_box_stats"
    names = {str(athlete): str(name) for athlete, name in con.execute("SELECT athlete_id, display_name FROM players WHERE display_name IS NOT NULL").fetchall()}
    epoch = date(1, 1, 1)
    days = con.execute(
        f"""
        SELECT b.athlete_id, b.team_id, list(DISTINCT date_diff('day', CAST(? AS DATE), g.day) + 1 ORDER BY date_diff('day', CAST(? AS DATE), g.day) + 1)
        FROM {box} b JOIN (SELECT event_id, season, {eastern_date_sql("date")} AS day FROM games WHERE date IS NOT NULL) g ON g.event_id = b.event_id AND g.season = b.season
        WHERE b.team_id IS NOT NULL AND b.athlete_id IS NOT NULL AND b.season >= 2000 GROUP BY ALL""",
        [epoch.isoformat(), epoch.isoformat()],
    ).fetchall()
    return Roster(names, {(str(athlete), str(team)): list(found) for athlete, team, found in days})


_SCHEMA = pa.schema(
    [
        ("year", pa.int64()),
        ("sequence", pa.int64()),
        ("transaction_date", pa.date32()),
        ("team_id", pa.string()),
        ("kind", pa.string()),
        ("is_move", pa.bool_()),
        ("contract", pa.string()),
        ("player_name", pa.string()),
        ("position", pa.string()),
        ("athlete_id", pa.string()),
        ("resolved_by", pa.string()),
        ("from_team_id", pa.string()),
        ("to_team_id", pa.string()),
    ]
)


def build_table(con: duckdb.DuckDBPyConnection, loaded: set[str]) -> None:
    """(Re)build ``player_transactions`` on ``con``, if the tables it reads are there (:data:`PLAYER_TRANSACTIONS_NEEDS`).

    An entry ESPN serves twice, word for word on one day for one team, is read
    once. Skipped, with a log line, where a table is absent.

    Args:
        con: An open, writable warehouse connection.
        loaded: The tables and views that currently exist in it.

    .. versionadded:: 7.0.0
    """
    if not loaded >= PLAYER_TRANSACTIONS_NEEDS:
        log.info("skip %s (needs %s)", PLAYER_TRANSACTIONS, ", ".join(sorted(PLAYER_TRANSACTIONS_NEEDS - loaded)))
        return
    roster = _player_transactions_roster(con, loaded)
    entries = con.execute(
        "SELECT min(year), min(sequence), transaction_date, team_id, description FROM transactions WHERE description IS NOT NULL GROUP BY transaction_date, team_id, description ORDER BY 1, 2"
    ).fetchall()
    rows = []
    for year, sequence, day, team_id, description in entries:
        when = date.fromisoformat(str(day))
        for mention in dict.fromkeys(read_sentence(description, team_id, str(day)).mentions):
            teams = {team for team in (team_id, mention.from_team_id, mention.to_team_id) if team}
            athlete, how = resolve(mention, teams, when, roster)
            rows.append((year, sequence, when, team_id, mention.kind, mention.kind in MOVES, mention.contract, mention.name, mention.position, athlete, how, mention.from_team_id, mention.to_team_id))
    table = pa.Table.from_arrays([pa.array(column, type=f.type) for column, f in zip(zip(*rows, strict=True), _SCHEMA, strict=True)], schema=_SCHEMA) if rows else _SCHEMA.empty_table()
    con.register("_player_transactions", table)
    try:
        con.execute(f"CREATE OR REPLACE TABLE {PLAYER_TRANSACTIONS} AS SELECT * FROM _player_transactions")
    finally:
        con.unregister("_player_transactions")
    log.info("%s: %d rows, %d with an athlete id", PLAYER_TRANSACTIONS, len(rows), sum(1 for row in rows if row[9]))
