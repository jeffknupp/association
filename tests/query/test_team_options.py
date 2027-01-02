"""A team's option by his place ("who is the sixers second option"): its Nth
player by usage rate over his games for that team, under a floor of games and
minutes the answer states (Jeff's ruling, 2027-01-02, ``ROADMAP.md``)."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import duckdb
import pytest
import reader_cases
from warehouse_rows import insert_rows

from association.query.agent import Agent
from association.query.answer import Answer
from association.query.compose.plan import plan_point
from association.query.lexicon import option_named
from association.query.normalizer import Normalized
from association.query.reading import PLAYER_RANKING, Cause
from association.query.season_line import LeaderboardError, run_leaderboard

#: Each of the 76ers' players: id, name, games for the team, and his minutes,
#: attempts from the floor, free throws and turnovers in each.
SIXERS = (
    ("1", "Joel Embiid", 25, 36, 24, 10, 4),
    ("2", "Tyrese Maxey", 30, 38, 20, 5, 3),
    ("3", "Paul George", 30, 32, 12, 3, 2),
    # Traded in the season: 25 games here at a low usage, 25 in Boston at a
    # high one. His season's row would place him second.
    ("4", "Anfernee Simons", 25, 30, 6, 1, 1),
    # A reserve who shoots whenever he is on the floor, and a starter of 5 games.
    ("5", "Jared McCain", 30, 12, 14, 2, 1),
    ("6", "Lonnie Walker", 5, 35, 26, 8, 4),
)


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    path = tmp_path / "options.duckdb"
    con = duckdb.connect(str(path))
    con.execute("CREATE TABLE players (athlete_id VARCHAR, display_name VARCHAR)")
    con.execute("CREATE TABLE teams (team_id VARCHAR, abbreviation VARCHAR, display_name VARCHAR)")
    con.execute("CREATE TABLE real_games (event_id VARCHAR, season INTEGER, season_type INTEGER)")
    con.execute("CREATE TABLE games (event_id VARCHAR, season INTEGER, season_type INTEGER)")
    con.execute("CREATE TABLE player_season_advanced_stats (season INTEGER, season_type INTEGER, athlete_id VARCHAR, games_played INTEGER, usage_pct DOUBLE)")
    con.execute("CREATE TABLE player_season_stats (season INTEGER, season_type INTEGER, athlete_id VARCHAR, team_id VARCHAR)")
    con.execute("CREATE TABLE player_game_log (event_id VARCHAR, season INTEGER, season_type INTEGER, athlete_id VARCHAR, team_id VARCHAR, minutes INTEGER, did_not_play BOOLEAN)")
    con.execute(
        "CREATE TABLE player_box_stats (event_id VARCHAR, season INTEGER, season_type INTEGER, team_id VARCHAR, athlete_id VARCHAR, minutes INTEGER, "
        "fieldGoalsAttempted INTEGER, freeThrowsAttempted INTEGER, turnovers INTEGER, points INTEGER, did_not_play BOOLEAN)"
    )
    insert_rows(con, "teams", [("20", "PHI", "Philadelphia 76ers"), ("2", "BOS", "Boston Celtics"), ("4", "CHI", "Chicago Bulls")])
    insert_rows(con, "players", [(each[0], each[1]) for each in SIXERS] + [("9", "Derrick Rose")])
    box: list[tuple[str | int | bool | None, ...]] = [
        (f"phi{game}", 2026, 2, "20", athlete, minutes, fga, fta, tov, 10, False)
        for athlete, _, games, minutes, fga, fta, tov in SIXERS
        # Embiid misses the first five: a line with no minutes, its stats zero.
        for game in range(30 - games, 30)
    ]
    box += [(f"phi{game}", 2026, 2, "20", "1", None, 0, 0, 0, 0, True) for game in range(5)]
    # A game ESPN serves empty: every player's minutes NULL.
    box += [("phi99", 2026, 2, "20", each[0], None, 0, 0, 0, 0, False) for each in SIXERS[:3]]
    box += [(f"bos{game}", 2026, 2, "2", "4", 36, 30, 10, 4, 40, False) for game in range(25)]
    box += [(f"bos{game}", 2026, 2, "2", "9", 204, 60, 10, 8, 40, False) for game in range(25)]
    # The Bulls' whole season is empty.
    box += [(f"chi{game}", 2026, 2, "4", "9", None, 0, 0, 0, 0, False) for game in range(40)]
    # The postseason: two games.
    box += [(f"po{game}", 2026, 3, "20", athlete, minutes, fga, fta, tov, 10, False) for athlete, _, _, minutes, fga, fta, tov in SIXERS[1:3] for game in range(2)]
    insert_rows(con, "player_box_stats", box)
    insert_rows(con, "player_season_advanced_stats", [(2026, 2, "1", 31, 30.0), (2026, 2, "2", 31, 25.0), (2026, 2, "4", 50, 29.0)])
    insert_rows(con, "player_season_stats", [(2026, 2, each[0], "20") for each in SIXERS])
    insert_rows(con, "games", [("phi29", 2026, 2)])
    insert_rows(con, "real_games", [("phi29", 2026, 2)])
    con.close()
    return path


@pytest.fixture
def ask(db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[str], Answer]:
    """The whole answering loop on a question, the model copying the team's word."""

    def asked(question: str, names: tuple[str, ...] = ("sixers",), stat: str = "") -> Answer:
        monkeypatch.setattr("association.query.normalizer.normalize", lambda model, text: Normalized(list(names), stat))
        return Agent(str(db_path), tmp_path / "out", history_dir=tmp_path / ".history", trace=lambda _line: None).ask(question)

    return asked


@pytest.fixture(scope="module")
def names() -> Iterator[duckdb.DuckDBPyConnection]:
    con = reader_cases.warehouse()
    yield con
    con.close()


def leaders(answer: Answer) -> list[dict[str, Any]]:
    """The ranking's rows, as the page reads them."""
    assert answer.data is not None
    return list(answer.data["leaders"])


def test_the_second_option_is_second_by_usage_over_his_games_for_the_team(ask: Callable[[str], Answer]) -> None:
    """The reserve (12 minutes a game), the five-game starter and the traded
    player's figure with his other team are each higher than Maxey's: the
    floor and the team's own games keep him second."""
    answer = ask("who is the sixers second option")
    assert answer.refusal is None
    assert [row["display_name"] for row in leaders(answer)] == ["Joel Embiid", "Tyrese Maxey", "Paul George", "Anfernee Simons"]
    assert answer.data is not None and answer.data["place"] == 2
    # Maxey over his 30 games: 25 with Embiid and Simons beside him, 5 with
    # neither, 5 of them with the short-term starter.
    used = 20 + 0.44 * 5 + 3
    team = {"with": (36 + 38 + 32 + 30 + 12, 24 + 20 + 12 + 6 + 14, 10 + 5 + 3 + 1 + 2, 4 + 3 + 2 + 1 + 1), "alone": (38 + 32 + 12, 20 + 12 + 14, 5 + 3 + 2, 3 + 2 + 1)}
    short = (35, 26, 8, 4)
    with_short = tuple(a + b for a, b in zip(team["with"], short, strict=True))
    games = [team["alone"]] * 5 + [team["with"]] * 20 + [with_short] * 5
    expected = 100 * sum(used * minutes / 5 for minutes, *_ in games) / sum(38 * (fga + 0.44 * fta + tov) for _, fga, fta, tov in games)
    assert leaders(answer)[1]["value"] == pytest.approx(expected, abs=0.01)
    assert answer.text.startswith(
        f"Tyrese Maxey was the Philadelphia 76ers' 2nd option by usage rate in the 2026 regular season (minimum 20 games and 24 minutes a game), at {expected:.1f}%. In order: Joel Embiid ("
    )
    minimum = next(each for each in answer.decisions if each.kind == "minimum")
    assert (minimum.after, minimum.facts["minutes_per_game"]) == (20, 24)


def test_an_empty_box_score_is_counted_and_an_empty_season_named(ask: Callable[..., Answer]) -> None:
    answer = ask("who is the sixers second option")
    assert "1 game in 2025-26 has an empty box score in this warehouse" in answer.text
    empty = ask("who is the bulls second option", names=("bulls",))
    assert empty.refusal == "team_box_scores_empty"
    assert "40 of the Chicago Bulls' games in the 2026 regular season have an empty box score here" in empty.text


def test_a_postseason_option_takes_the_postseasons_floor(ask: Callable[[str], Answer]) -> None:
    answer = ask("who was the sixers first option in the playoffs")
    assert answer.text.startswith("Tyrese Maxey was the Philadelphia 76ers' 1st option by usage rate in the 2026 postseason (minimum 2 games and 20 minutes a game)")


def test_a_place_past_who_qualified_names_nobody(ask: Callable[[str], Answer]) -> None:
    answer = ask("who is the sixers 5th option")
    assert answer.text.startswith("4 of the Philadelphia 76ers' players qualified by usage rate in the 2026 regular season (minimum 20 games and 24 minutes a game), so no 5th option is named.")


def test_a_stated_minimum_replaces_the_floor(ask: Callable[[str], Answer]) -> None:
    answer = ask("sixers second option minimum 30 games")
    assert "(minimum 30 games)" in answer.text
    assert [row["display_name"] for row in leaders(answer)] == ["Jared McCain", "Tyrese Maxey", "Paul George"]


def test_a_teams_usage_ranking_reads_its_own_games(ask: Callable[[str], Answer]) -> None:
    """A traded player's usage under a team's name is his usage there, so the
    ranking asked by the stat's name and the option agree."""
    answer = ask("who are the sixers top 10 players by usage rate")
    assert [row["display_name"] for row in leaders(answer)][-1] == "Anfernee Simons"


def test_an_option_ranks_one_teams_players_alone(db_path: Path) -> None:
    with duckdb.connect(str(db_path), read_only=True) as con, pytest.raises(LeaderboardError, match="name the team"):
        run_leaderboard(con, metric="option_usage")


@pytest.mark.parametrize(
    ("question", "names_copied", "stat", "place"),
    [
        ("who is the sixers second option", ["sixers"], "", 2),
        ("who is the sixers second option", ["sixers"], "points", 2),
        ("nuggets first option 2024", ["nuggets"], "", 1),
        ("lakers 2nd option this season", ["lakers"], "", 2),
        ("who was the second option on the 2016 warriors", ["warriors"], "", 2),
        ("which player is the third option on the nuggets", ["nuggets"], "", 3),
        ("who is the celtics second scoring option", ["celtics"], "points", 2),
        ("who was the spurs #1 option in 2005", ["spurs"], "", 1),
        ("who is the sixers number two option", ["sixers"], "", 2),
        ("who is the sixers primary option", ["sixers"], "", 1),
        ("who is the sixers main option", ["sixers"], "", 1),
        ("who is the sixers top option", ["sixers"], "", 1),
        ("who is the sixers go-to option", ["sixers"], "", 1),
        ("who is the sixers go to guy", ["sixers"], "", 1),
        ("who is the sixers secondary option", ["sixers"], "", 2),
        ("sixers second option by usage rate", ["sixers"], "usage_pct", 2),
    ],
)
def test_an_option_is_a_teams_players_ranked_at_the_place_named(names: duckdb.DuckDBPyConnection, question: str, names_copied: list[str], stat: str, place: int) -> None:
    """The words decide, whatever stat the model files, and each is claimed."""
    reading = reader_cases.read(names, question, names_copied, stat)
    assert reading.asked == PLAYER_RANKING and len(reading.who.teams) == 1
    assert reading.measure is not None and reading.measure.key == "option"
    assert reading.window.place == place
    assert reading.refused is None and reading.unread == ()
    assert not isinstance(plan_point(reading), Cause)


@pytest.mark.parametrize(
    ("question", "names_copied", "words", "team"),
    [
        # No team, or a player named where the team stands.
        ("highest scoring 2nd options in the nba this year", [], "2nd options", None),
        ("best first option in the nba", [], "first option", None),
        ("is maxey the second option", ["maxey"], "second option", None),
        ("is maxey the sixers second option", ["maxey", "sixers"], "second option", "sixers"),
        ("who is the lakers second option behind luka", ["lakers", "luka"], "second option", "lakers"),
        # Another stat, a narrower set of games, a record, more seasons than one.
        ("how many points does the sixers second option average", ["sixers"], "second option", "Philadelphia 76ers"),
        ("who is the sixers second option in the 4th quarter", ["sixers"], "second option", "Philadelphia 76ers"),
        ("sixers second option last 10 games", ["sixers"], "second option", "Philadelphia 76ers"),
        ("sixers second option without embiid", ["sixers", "embiid"], "second option", "Philadelphia 76ers"),
        ("sixers second option in january", ["sixers"], "second option", "Philadelphia 76ers"),
        ("sixers second option on the road", ["sixers"], "second option", "Philadelphia 76ers"),
        ("sixers second option vs celtics", ["sixers", "celtics"], "second option", "Philadelphia 76ers"),
        ("sixers record without their second option", ["sixers"], "second option", "Philadelphia 76ers"),
        ("sixers second option since 2020", ["sixers"], "second option", "Philadelphia 76ers"),
        ("sixers second option all time", ["sixers"], "second option", "Philadelphia 76ers"),
        # Two places at once.
        ("who are the sixers first and second options", ["sixers"], "second options", "Philadelphia 76ers"),
    ],
)
def test_an_option_nothing_places_is_refused_by_name(names: duckdb.DuckDBPyConnection, question: str, names_copied: list[str], words: str, team: str | None) -> None:
    """Never answered past the place: the team's whole line, its log and its
    record each answered fluently before."""
    reading = reader_cases.read(names, question, names_copied)
    assert reading.refused == Cause(kind="option_unread", facts={"words": words, "team": team})


@pytest.mark.parametrize("question", ["who are the sixers top options", "best go-to scorer on the sixers", "sixers team option contracts", "draft options for the sixers"])
def test_words_that_name_no_place_are_no_option(question: str) -> None:
    assert option_named(question) is None


def test_the_place_is_the_windows_and_the_option_the_measures(names: duckdb.DuckDBPyConnection) -> None:
    """Disjoint claims: a joined one fails the claims ledger."""
    named = option_named("who is the sixers second scoring option")
    assert named is not None
    assert [("who is the sixers second scoring option")[slice(*at)] for at in (named.place_at, named.option_at)] == ["second ", "scoring option"]
    with pytest.raises(ValueError, match="below 1"):
        dataclasses.replace(reader_cases.read(names, "who is the sixers second option", ["sixers"]).window, place=0)
