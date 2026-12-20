"""The sayer takes a Result and nothing else (``compose.say``), and the game
log's reader returns one (``compose.logs``). Each sentence here is asserted
word for word on a Result built by hand, with no warehouse behind it."""

from __future__ import annotations

from dataclasses import replace

from routed import said

from association.query.compose.say import mixed_where, note_phrase, phrase_player_stat, refusal_phrase, say, say_career_implied, say_period_split, say_player_log, say_spelling_read, say_team_log
from association.query.notes import Note, collect
from association.query.result import CountFacts, Line, LogFacts, Narrowing, Part, Period, PeriodFacts, RankingFacts, RecordFacts, Refusal, Result, Rows, Span, Window


def _player_result(**changes: object) -> Result:
    games = (
        {"date": "2026-04-10", "season": 2026, "opponent": "BOS", "home_away": "home", "result": "W", "reconstructed": False, "minutes": 34, "points": 30, "rebounds": 5, "assists": 7},
        {"date": "2026-04-08", "season": 2026, "opponent": "NYK", "home_away": "away", "result": "L", "reconstructed": True, "minutes": None, "points": 22, "rebounds": 4, "assists": 9},
    )
    base = Result(
        subject="Tyrese Maxey",
        relation="player",
        span=Span(season=2026, season_type=2, first=2026, last=2026, years="2026 regular season"),
        narrowing=Narrowing(phrase=" vs the Boston Celtics", opponent="Boston Celtics"),
        window=Window(limit=10, asked=10, ascending=False),
        parts=(Part(body=Rows(columns=("MIN", "PTS", "REB", "AST"), rows=games, total_before_window=7, summary={"minutes": 34.0, "points": 26.0, "rebounds": 4.5, "assists": 8.0})),),
        notes=(Note("window_short", {"found": 2, "asked": 10, "season": 2026, "season_type": 2}), Note("lines_rebuilt", {"games": 1, "what": "shown"})),
    )
    return Result(**{**base.__dict__, **changes})


def test_a_players_log_is_said_with_its_cut_its_table_and_its_notes() -> None:
    """The heading names the cut ("last 2 of 7 games"), the table is aligned
    with the per-game row last, and each note follows in its one phrase."""
    spoken = said(say_player_log(_player_result()))
    lines = spoken.text.split("\n")
    assert lines[0] == "Tyrese Maxey vs the Boston Celtics, last 2 of 7 games of the 2026 regular season:"
    assert lines[1].split() == ["date", "opp", "W/L", "MIN", "PTS", "REB", "AST"]
    assert lines[2].split() == ["2026-04-10", "vs", "BOS", "W", "34", "30", "5", "7"]
    assert lines[3].split() == ["2026-04-08", "@", "NYK", "L", "-", "22", "4", "9"]
    assert lines[4].split() == ["per", "game", "34.0", "26.0", "4.5", "8.0"]
    assert lines[5] == "Only 2 games vs the Boston Celtics in the 2026 regular season - ask about his career to reach earlier seasons."
    assert lines[6] == "1 of these games has no box score from ESPN: its figures are rebuilt from play-by-play, and minutes cannot be recovered at all."
    assert spoken.data["player"] == "Tyrese Maxey" and spoken.data["qualifying_games"] == 7 and spoken.data["headline"] == lines[0].rstrip(":")
    assert spoken.data["notes"] == lines[5:7] and spoken.data["columns"] == ["MIN", "PTS", "REB", "AST"]


def test_saying_a_result_records_each_note_once_under_its_kind() -> None:
    """The sayer records what it says (``notes.note``), so the answer's
    remarks are the Result's notes - the check contract 5 rests on."""
    with collect() as collected:
        say(_player_result())
    assert [(each.kind, dict(each.facts)) for each in collected.notes] == [
        ("window_short", {"found": 2, "asked": 10, "season": 2026, "season_type": 2}),
        ("lines_rebuilt", {"games": 1, "what": "shown"}),
    ]


def test_a_log_with_no_rows_says_why() -> None:
    empty = Refusal(kind="no_game_on_date", facts={"player": "Tyrese Maxey", "kind": "regular season", "date": "2026-04-11", "narrowing": ""})
    spoken = said(say(_player_result(parts=(Part(body=Rows()),), notes=(), empty=empty)))
    assert spoken.text == "No regular season game on 2026-04-11 found for Tyrese Maxey." and spoken.data["games"] == [] and spoken.data["message"] == spoken.text


def test_the_career_the_words_imply_is_said_by_whose_it_is() -> None:
    """Decision D13's default, said with the wording that reaches one
    season: a player's career, two players' careers, or every season on
    record for a team or the league."""
    assert say_career_implied("player", 2026) == '(No season was named, so this reads his career - add one, "in 2026", to ask about that season alone.)'
    assert "reads their careers" in say_career_implied("pair", 2026)
    assert "reads every season on record" in say_career_implied("team", 2026)


def test_a_near_spelling_read_as_a_word_is_said_with_the_wording_that_leaves_it_out() -> None:
    """#457: "first quater" is the 1st quarter, said as read, with the
    wording that reaches the whole game instead."""
    assert say_spelling_read("quater", "quarter") == "('quater' was read as 'quarter' - leave the quarter out to ask about whole games.)"


def test_each_note_kind_has_one_phrase() -> None:
    assert note_phrase(Note("window_short", {"found": 3, "asked": 5, "season_type": [2, 3]}), narrowing=" at home") == "Only 3 games at home found across the regular season and postseason."
    assert note_phrase(Note("window_short", {"found": 1, "asked": 5, "season": None, "season_type": 2})) == "Only 1 game in his box scores."
    assert note_phrase(Note("definition", {"term": "without", "names": ["Joel Embiid", "Paul George"]})).startswith("Without Joel Embiid and Paul George means games neither of them played")
    # D15: over one season no tenure bounds the absence, and the sentences say so.
    assert note_phrase(Note("definition", {"term": "without", "names": ["Dejounte Murray"], "what": "season"})).startswith(
        "Without Dejounte Murray means games he did not play for his team, traded or injured alike - "
    )
    assert note_phrase(Note("definition", {"term": "without", "names": ["Dejounte Murray"]})).startswith("Without Dejounte Murray means games he did not play while on the same team - ")
    assert (
        note_phrase(Note("definition", {"term": "without", "names": ["LeBron James"], "what": "elsewhere", "whose": "Anthony Davis"}))
        == "LeBron James played no game for Anthony Davis's team in the season asked, so every game is without him."
    )
    assert (
        note_phrase(
            Note("definition", {"term": "tenure_counted", "names": ["Dejounte Murray"], "stints": [], "what": "season"}),
            about="every game Jeremiah Fears's team played in the 2026 regular season while he was on it",
        )
        == "Counted: every game Jeremiah Fears's team played in the 2026 regular season while he was on it; out is a game Dejounte Murray did not play for his team, traded or injured alike."
    )
    assert note_phrase(Note("games_unseen", {"games": 2, "why": "empty_box_score"})) == "Not counted: 2 games in this span whose box score lists him with no minutes and no stats."
    # #282: the comparison's missing-season note says "have" of two names, joined by "and".
    assert note_phrase(Note("no_data_for", {"names": ["Joel Embiid"], "period": "2027 regular season"})) == "(Joel Embiid has no 2027 regular season numbers in the warehouse.)"
    assert (
        note_phrase(Note("no_data_for", {"names": ["Shai Gilgeous-Alexander", "Joel Embiid"], "period": "2027 regular season"}))
        == "(Shai Gilgeous-Alexander and Joel Embiid have no 2027 regular season numbers in the warehouse.)"
    )
    assert note_phrase(Note("floor", {"table": "box_scores", "first": 1994, "earliest": 1990})) == "Box scores begin with the 1993-94 season, so his 1990-1993 seasons are not counted."
    assert mixed_where(2026, {3: 5}) == " of the 2026 postseason" and mixed_where(2026, {2: 2, 3: 3}) == " (2 regular season and 3 postseason)"


def test_a_teams_log_is_said_with_its_record_and_the_total_asked_for() -> None:
    games = (
        {"date": "2026-04-10", "home_away": "home", "opponent": "Boston Celtics", "team_score": 110, "opponent_score": 100, "won": True, "season": 2026},
        {"date": "2026-04-08", "home_away": "away", "opponent": "Brooklyn Nets", "team_score": 95, "opponent_score": 99, "won": False, "season": 2026},
        {"date": "2026-04-06", "home_away": "home", "opponent": "Miami Heat", "team_score": 101, "opponent_score": 101, "won": None, "season": 2026},
    )
    result = Result(
        subject="New York Knicks",
        relation="team",
        span=Span(season=2026, season_type=2, first=2026, last=2026),
        window=Window(limit=3, ascending=False),
        parts=(Part(body=Rows(rows=games, summary={"wins": 1, "losses": 1, "unknown": 1})),),
        facts=LogFacts(stat="pointsDifference"),
    )
    spoken = said(say_team_log(result))
    lines = spoken.text.split("\n")
    assert lines[0] == "New York Knicks, last 3 games of the 2026 regular season (1-1, 1 with no recorded result):"
    assert lines[1] == "  2026-04-10  W 110-100  vs Boston Celtics" and lines[3] == "  2026-04-06  ? 101-101  vs Miami Heat"
    assert lines[4] == "  Point differential: +6 (+2.00 per game)."
    assert spoken.data["wins"] == 1 and spoken.data["losses"] == 1 and spoken.data["differential"] == 6 and spoken.data["differential_per_game"] == 2.0


def test_a_teams_log_says_a_neutral_site_game_as_neither_home_nor_road() -> None:
    """ "knicks first 30 games this season" listed the NBA Cup semifinal in Las
    Vegas as "at Orlando Magic" - ESPN's side, a label - where the record
    counts it as neither home nor away (ISSUES.md #173). The game is said
    "vs" with "(neutral site)", as a record's listed meetings say it."""
    from association.query.compose.logs import _team_log_games

    row = {"day": "2025-12-13", "side": "away", "opponent": "Orlando Magic", "team_score": 132, "opponent_score": 120, "won": True, "season": 2026, "neutral": True}
    games = tuple(_team_log_games([row, {**row, "day": "2025-12-10", "side": "away", "neutral": False}]))
    assert games[0]["neutral"] is True and "neutral" not in games[1]
    result = Result(
        subject="New York Knicks",
        relation="team",
        span=Span(season=2026, season_type=2, first=2026, last=2026),
        window=Window(limit=2, ascending=False),
        parts=(Part(body=Rows(rows=games, summary={"wins": 2, "losses": 0, "unknown": 0})),),
        facts=LogFacts(stat=None),
    )
    lines = said(say_team_log(result)).text.split("\n")
    assert lines[1] == "  2025-12-13  W 132-120  vs Orlando Magic (neutral site)" and lines[2] == "  2025-12-10  W 132-120  at Orlando Magic", lines


def test_a_teams_log_names_the_games_its_window_cut_from() -> None:
    """ISSUES.md #402: the newest three of a season's 82 say so in the heading."""
    games = ({"date": "2026-04-10", "home_away": "home", "opponent": "Boston Celtics", "team_score": 110, "opponent_score": 100, "won": True, "season": 2026},)
    result = Result(
        subject="New York Knicks",
        relation="team",
        span=Span(season=2026, season_type=2, first=2026, last=2026),
        window=Window(limit=1, ascending=False),
        parts=(Part(body=Rows(rows=games, total_before_window=82, summary={"wins": 1, "losses": 0, "unknown": 0})),),
        facts=LogFacts(stat=None),
    )
    assert said(say_team_log(result)).text.split("\n")[0] == "New York Knicks, most recent of 82 games of the 2026 regular season (1-0):"
    three = replace(result, window=Window(limit=3, ascending=True), parts=(Part(body=Rows(rows=games * 3, total_before_window=82, summary={"wins": 3, "losses": 0, "unknown": 0})),))
    assert said(say_team_log(three)).text.split("\n")[0] == "New York Knicks, first 3 of 82 games of the 2026 regular season (3-0):"


def test_a_record_over_a_line_is_said_as_its_table_and_its_caveats() -> None:
    """The three-row table under its heading, then the pool and the caveats
    in one paragraph in the sayer's order (pool, floor, unseen, blank),
    while the notes are recorded in the Result's order."""
    from association.query.result import Grouped

    result = Result(
        subject="Tyrese Maxey",
        relation="player",
        span=Span(career=True, first=2022, last=2026, phrase="since 2022 (2022-2026 regular seasons)"),
        narrowing=Narrowing(phrase=" vs the Boston Celtics"),
        parts=(
            Part(
                body=Grouped(
                    by="threshold",
                    of=Line(column="points", value=20),
                    rows=(
                        {"key": "reached", "games": 4, "wins": 3, "losses": 1, "avg_margin": 6.25},
                        {"key": "short", "games": 6, "wins": 2, "losses": 4, "avg_margin": -3.5},
                        {"key": "all", "games": 11, "wins": 5, "losses": 6, "avg_margin": 0.0},
                    ),
                )
            ),
        ),
        notes=(
            Note("games_unseen", {"games": 2, "why": "no_box_score", "whose": "his team's"}),
            Note("stat_blank", {"games": 1, "stat": "points", "whose": "player"}),
            Note("definition", {"term": "pool", "games": 11, "what": "games_he_played"}),
            Note("floor", {"table": "box_scores", "first": 2022, "what": "regular season"}),
        ),
        facts=RecordFacts(teams=("Philadelphia 76ers",)),
    )
    with collect() as collected:
        spoken = said(say(result))
    lines = spoken.text.split("\n")
    assert lines[0] == "Philadelphia 76ers record when Tyrese Maxey had 20+ points vs the Boston Celtics, since 2022 (2022-2026 regular seasons):"
    assert lines[2].split() == ["20+", "points", "4", "3-1", ".750", "+6.2"]
    assert lines[4].split() == ["all", "his", "games", "11", "5-6", ".455", "+0.0"]
    assert lines[5] == (
        "Over the 11 games he played; a game he missed is in neither row. Box scores start with the 2022 regular season; anything earlier is not counted."
        " The warehouse has no box score for 2 of his team's games in that span - ESPN lacks about one game in eight from 2013 to 2018 - so any of them he played are not counted."
        " 1 of his games in that span have no points figure on record, so they are in neither row."
    )
    assert [each.kind for each in collected.notes] == ["games_unseen", "stat_blank", "definition", "floor"]
    assert spoken.data["reached"] == {"games": 4, "wins": 3, "losses": 1, "avg_margin": 6.25} and spoken.data["notes"] == [lines[5]]


def test_a_named_players_count_over_a_line_says_his_careers_floor_first() -> None:
    """A named player's count: his career's floor said first, the count,
    then the leader's rebuilt games - every counted game rebuilt is said
    outright, not "2 of those 2"."""
    from association.query.compose.say import say_threshold_count
    from association.query.result import Scalar

    result = Result(
        subject="Michael Jordan",
        relation="player",
        span=Span(season=None, season_type=2, career=True, first=1985, last=2003),
        parts=(Part(body=Scalar(games=2, sums={"rebuilt": 2}, how="count")),),
        notes=(
            Note("floor", {"table": "box_scores", "first": 1994, "earliest": 1985, "whose": "Michael Jordan", "season_type": 2, "what": "career_began_earlier"}),
            Note("lines_rebuilt", {"games": 2, "total": 2, "whose": None, "what": "counted"}),
        ),
        narrowing=Narrowing(cells=(Line(column="points", value=50),)),
        facts=CountFacts(stat="points", box_scores_from=1994, empty_box_scores=0),
    )
    with collect() as collected:
        spoken = said(say(result))
    assert spoken.text == (
        "Box scores here begin in 1993-94, and Michael Jordan's regular season career began in 1984-85, so his whole career is not in them. "
        "Michael Jordan had 2 games with 50+ points in the regular season since 1993-94. "
        "None of those 2 games has a box score from ESPN - those figures are rebuilt from play-by-play, so treat the count as close rather than exact."
    )
    assert spoken.data["question_shape"] == "games with 50+ points, regular season since 1993-94"
    assert spoken.data["rebuilt_games"] == 2
    assert [each.kind for each in collected.notes] == ["floor", "lines_rebuilt"]
    assert say_threshold_count(result).text == spoken.text


def test_a_league_count_names_the_leaders_and_the_rest() -> None:
    """The league's count by player: the leader, "Next: ...", and a leader's
    rebuilt games said by his name."""
    from association.query.result import Grouped

    rows = ({"key": "Luka Doncic", "games": 4, "rebuilt": 1}, {"key": "Shai Gilgeous-Alexander", "games": 2, "rebuilt": 0})
    result = Result(
        subject="every player",
        relation="everyone",
        span=Span(season=2026, season_type=2),
        parts=(Part(body=Grouped(by="player", ranked_by="games", rows=rows)),),
        notes=(Note("lines_rebuilt", {"games": 1, "total": 4, "whose": "Luka Doncic", "what": "counted"}),),
        narrowing=Narrowing(cells=(Line(column="points", value=30), Line(column="turnovers", op="<", value=5, label="under 5 turnovers"))),
        facts=CountFacts(stat="points", box_scores_from=1994, empty_box_scores=0),
    )
    assert say(result).text == (
        "Luka Doncic had the most games with 30+ points and under 5 turnovers in the 2026 regular season, with 4. Next: Shai Gilgeous-Alexander (2). "
        "1 of Luka Doncic's 4 games has no box score from ESPN - that figure is rebuilt from play-by-play, so treat the count as close rather than exact."
    )


def test_a_postseason_netpoints_split_is_labeled_the_whole_seasons() -> None:
    """ISSUES.md #299: ESPN's fingerprint table has no season type, so a
    postseason question's play-type split was headed "in the 2025
    postseason" over the whole season's 5,387 possessions. The reader notes
    the term and the headline names the season whole, with why."""
    from association.query.compose.say import _say_netpoints_headline
    from association.query.result import NetPointsFacts, Scalar

    result = Result(
        subject="Nikola Jokic",
        relation="player",
        span=Span(season=2025, season_type=3, phrase="2025 postseason", source="netpoints"),
        parts=(Part(body=Scalar(games=0, how="per_100")),),
        notes=(Note("part_missing", {"what": "season_totals"}), Note("definition", {"term": "fingerprint_per_season"})),
        facts=NetPointsFacts(per_100=True, possessions=5387),
    )
    assert _say_netpoints_headline(result, None) == [
        "Nikola Jokic, NetPoints fingerprint in the 2025 season (no season totals on record)"
        " - ESPN publishes the play-type split per season, with no postseason breakout, so this is the whole season's:"
    ]


def test_a_gap_note_claims_only_what_a_narrowed_tally_can() -> None:
    """#298: a season's game list short by a game does not make a narrowed
    tally (an October road record) "off by those games", since the missing
    game may be neither; a narrowed tally says the games may or may not be among those
    tallied, an unnarrowed one keeps its claim."""
    from association.query.compose.say import note_phrase

    seasons = [{"season": 2000, "listed": 81, "played": 82}]
    whole = note_phrase(Note("game_list_disagrees", {"team": "Philadelphia 76ers", "what": "regular-season", "narrowed": False, "seasons": seasons}))
    assert whole.endswith("in 2000 (81 listed, 82 played), so this tally is off by those games.")
    part = note_phrase(Note("game_list_disagrees", {"team": "Philadelphia 76ers", "what": "regular-season", "narrowed": True, "seasons": seasons}))
    assert part.endswith("in 2000 (81 listed, 82 played), those games may or may not be among the ones tallied here.")


def test_the_other_matched_names_are_joined_not_printed_as_a_list() -> None:
    """#308: the shot chart's note joins the other names, never printing the list itself."""
    from association.query.compose.say import decision_phrase
    from association.query.result import Decided

    spoken = decision_phrase(Decided(kind="also_matched", field="player", chose="Stephen Curry", instead_of=("Seth Curry", "Dell Curry")))
    assert spoken == ". Note: other players also matched: Seth Curry, Dell Curry"


def test_a_named_players_top_games_asked_by_count_are_listed_beneath_the_high() -> None:
    """#445: "steph curry top 5 games this season" asks for his top games,
    which the high lists beneath its top one; the high alone says one."""
    games = (
        {"player": "Stephen Curry", "value": 49, "date": "2025-11-14", "opponent": "SA", "reconstructed": False},
        {"player": "Stephen Curry", "value": 48, "date": "2025-12-14", "opponent": "POR", "reconstructed": False},
        {"player": "Stephen Curry", "value": 46, "date": "2025-11-12", "opponent": "", "reconstructed": False},
    )
    high = Result(
        subject="Stephen Curry",
        relation="player",
        span=Span(season=2026, season_type=2, first=2026, last=2026, years="2026 regular season"),
        parts=(Part(body=Rows(columns=("points",), rows=games, by="points")),),
        facts=CountFacts(stat="points", box_scores_from=1994, empty_box_scores=0, listed=3),
    )
    top = "Stephen Curry's highest point total in a single game in the 2026 regular season was 49, on 2025-11-14 vs SA."
    assert say(high).text == top + " Next: 48 on 2025-12-14 vs POR, 46 on 2025-11-12."
    assert say(replace(high, facts=CountFacts(stat="points", box_scores_from=1994, empty_box_scores=0))).text == top


def test_a_single_game_high_is_said_with_its_floor_its_tie_and_its_redirect() -> None:
    """The league's high over a career: a tie said as a tie, then the floor
    a league career is under. A named player's defaulted season that held
    nothing: the plain "no games", then where he IS on record, as a
    decision on the same line and in ``data["notes"]``."""
    from association.query.result import Decided

    tied = (
        {"player": "A Guard", "value": 23, "date": "2026-04-12", "opponent": "CHI", "reconstructed": False},
        {"player": "B Guard", "value": 23, "date": "2026-03-01", "opponent": "", "reconstructed": False},
    )
    league = Result(
        subject="every player",
        relation="everyone",
        span=Span(season=None, season_type=2, career=True),
        parts=(Part(body=Rows(columns=("assists",), rows=tied, by="assists")),),
        notes=(Note("floor", {"table": "box_scores", "first": 1994, "what": "league_record"}),),
        facts=CountFacts(stat="assists", box_scores_from=1994, empty_box_scores=0),
    )
    assert say(league).text == (
        "A Guard and B Guard tied for the most assists in a single game in the regular season since 1993-94, with 23 each."
        " Box scores begin in 1993-94, so this is not an all-time record: earlier games are not in this warehouse."
    )
    # ISSUES.md #262: a player tied with himself ("Stephen Curry and Stephen
    # Curry tied for the most 3-pointers") is named once, with his games.
    twice = (
        {"player": "A Guard", "value": 12, "date": "2025-02-27", "opponent": "ORL", "reconstructed": False},
        {"player": "A Guard", "value": 12, "date": "2025-04-01", "opponent": "MEM", "reconstructed": False},
        {"player": "B Guard", "value": 10, "date": "2025-03-01", "opponent": "", "reconstructed": False},
    )  # the sayer's label is the stat's own; "assists" keeps the case about the tie
    alone = Result(
        subject="every player",
        relation="everyone",
        span=Span(season=2025, season_type=2),
        parts=(Part(body=Rows(columns=("assists",), rows=twice, by="assists")),),
        facts=CountFacts(stat="assists", box_scores_from=1994, empty_box_scores=0),
    )
    assert say(alone).text == "A Guard had the most assists in a single game in the 2025 regular season: 12, twice - on 2025-02-27 vs ORL and on 2025-04-01 vs MEM. Next: B Guard (10)."
    beside = Result(
        subject="every player",
        relation="everyone",
        span=Span(season=2025, season_type=2),
        parts=(Part(body=Rows(columns=("assists",), rows=(*twice[:2], {"player": "B Guard", "value": 12, "date": "2025-03-01", "opponent": "", "reconstructed": False}), by="assists")),),
        facts=CountFacts(stat="assists", box_scores_from=1994, empty_box_scores=0),
    )
    assert say(beside).text == "A Guard (twice) and B Guard tied for the most assists in a single game in the 2025 regular season, with 12 each."
    redirect = Decided(kind="season_redirected", field="season", chose=None, why="the season read by default holds nothing for him", facts={"first": 1990, "last": 1999, "what": "regular season"})
    retired = Result(
        subject="Old Timer",
        relation="player",
        span=Span(season=2026, season_type=2),
        parts=(Part(body=Rows(columns=("points",), rows=(), by="points")),),
        decisions=(redirect,),
        facts=CountFacts(stat="points", box_scores_from=1994, empty_box_scores=0),
    )
    with collect() as collected:
        spoken = said(say(retired))
    assert spoken.text == "Old Timer has no 2026 regular season games in the warehouse. He last appears in 1999. The warehouse holds his 1990-1999 regular seasons; name one, or ask for his career."
    assert spoken.data["notes"] == ["He last appears in 1999. The warehouse holds his 1990-1999 regular seasons; name one, or ask for his career."]
    assert spoken.data["question_shape"] == "most points in a single game, Old Timer, 2026 regular season"
    assert [each.kind for each in collected.decisions] == ["season_redirected"]


def test_a_stat_ranking_and_a_count_ranking_are_told_apart_by_the_body() -> None:
    """Two rankings by ``player``: the league's count over a line ranks by
    ``games``, a season-line ranking by its metric (``Grouped.ranked_by``).
    The ranking is said with the qualifier it already was (a ``minimum``
    decision), its percentage with the makes and attempts behind it, and the
    most-recent-team remark on its own line, recorded once each."""
    from association.query.result import Decided, Grouped

    rows = (
        {"key": "Nikola Jokic", "rank": 1, "values": {"ts_pct": 0.6612, "points": 2071, "true_shooting_attempts": 1566, "team": "Denver Nuggets"}},
        {"key": "Shai Gilgeous-Alexander", "rank": 2, "values": {"ts_pct": 0.6421, "points": 2484, "true_shooting_attempts": 1934, "team": "Oklahoma City Thunder"}},
    )
    result = Result(
        subject="every player",
        relation="everyone",
        span=Span(season=2026, season_type=2),
        parts=(Part(body=Grouped(by="player", ranked_by="ts_pct", rows=rows)),),
        notes=(Note("definition", {"term": "most_recent_team"}),),
        decisions=(Decided(kind="minimum", field="minimum", chose=550, facts={"of": "true-shooting attempts", "column": "true_shooting_attempts"}),),
        facts=RankingFacts(label="true shooting %", ratio=("points", "true_shooting_attempts"), fields=("team",)),
    )
    with collect() as remarks:
        spoken = said(say(result))
    lines = spoken.text.split("\n")
    assert lines[0] == "true shooting %, the league, 2026 regular season (minimum 550 true-shooting attempts):"
    assert lines[2].split() == ["Nikola", "Jokic", "66.1%", "Denver", "Nuggets"]
    assert lines[-1] == "Team is each player's most recent team that season."
    assert spoken.data["leaders"][0] == {"display_name": "Nikola Jokic", "value": 0.6612, "points": 2071, "true_shooting_attempts": 1566, "team": "Denver Nuggets"}
    assert spoken.data["min_sample"] == 550 and spoken.data["notes"] == ["Team is each player's most recent team that season."]
    assert [n.kind for n in remarks.notes] == ["definition"] and [d.kind for d in remarks.decisions] == ["minimum"]
    # Without the team column, a sentence naming the leader, and its makes over attempts.
    sentence = say(Result(**{**result.__dict__, "notes": (), "facts": RankingFacts(label="true shooting %", ratio=("points", "true_shooting_attempts"))})).text
    assert sentence == (
        "Nikola Jokic led the league in true shooting % in the 2026 regular season (minimum 550 true-shooting attempts), at 66.1% (2,071 of 1,566). Next: Shai Gilgeous-Alexander (64.2%)."
    )


def test_a_career_ranking_says_its_pool_every_time() -> None:
    """A career list is never all-time: the pool's floor is a note on the
    season line, said after the names - and with nobody qualified, after
    the empty sentence."""
    from association.query.result import Grouped

    rows = ({"key": "LeBron James", "rank": 1, "values": {"total_points": 43440, "games": 1622, "first_season": 2004, "last_season": 2026}},)
    result = Result(
        subject="every player",
        relation="everyone",
        span=Span(season_type=2, career=True, first=1994, source="seasons"),
        parts=(Part(body=Grouped(by="player", ranked_by="total_points", rows=rows)),),
        notes=(Note("floor", {"table": "season_line", "first": 1994, "what": "career_pool"}),),
        facts=RankingFacts(label="total points"),
    )
    assert say(result).text == (
        "Among players active in 1993-94 or later, LeBron James leads in career points in the regular season: 43,440, over 1,622 games (2003-04 through 2025-26). "
        "Careers that ended before 1993-94 are not in this warehouse, so this is not an all-time list."
    )
    empty = said(say(Result(**{**result.__dict__, "parts": (Part(body=Grouped(by="player", ranked_by="total_points")),)})))
    assert empty.text == "No player qualified for career points in the regular season. Careers that ended before 1993-94 are not in this warehouse, so this is not an all-time list."
    assert empty.data["leaders"] == [] and empty.data["pool_first_season"] == 1994


def test_a_reads_causes_and_a_readings_are_two_closed_sets_said_by_one_table() -> None:
    """A cause found at RUN (a fact in the warehouse) and a cause found at
    READ (the words alone) are disjoint closed sets, so a kind says which
    stage refused; one :class:`Refusal` type carries either, and the sayer
    has a phrase for every kind a read can refuse by - an unknown kind is
    refused at construction, never said as nothing."""
    import importlib

    import pytest

    from association.query.reading import CAUSES
    from association.query.result import RUN_CAUSES

    # The package's ``say`` is the function; the module holds the tables.
    sayer = importlib.import_module("association.query.compose.say")
    assert not RUN_CAUSES & CAUSES
    assert set(sayer._RUN_PHRASES) | set(sayer._FINGERPRINT_PHRASES) == RUN_CAUSES
    with pytest.raises(ValueError, match="not a cause"):
        Refusal(kind="no_such_cause")


def test_a_refusal_is_said_from_its_facts_beside_the_pages_values() -> None:
    """The reader hands the cause and its facts; the sentence is the sayer's,
    and the page reads it under the keys the Refusal names, beside the
    values it shows - none, for a relation's "no games" whose page held
    only the counts."""
    from association.query.result import Clarify

    shown = {"team": "Boston Celtics", "span": "2026 regular season", "games": 0}
    spoken = say(Refusal(kind="no_team_games", facts={"team": "Boston Celtics", "where": "in the 2026 regular season"}, shown=shown, under=()))
    assert spoken.text == "The warehouse has no games with a result for the Boston Celtics in the 2026 regular season." and spoken.data == shown
    listed = say(Refusal(kind="listed_not_played", facts={"player": "Joel Embiid", "team": None, "where": "in the 2026 regular season", "games": 1}))
    assert listed.text == "Joel Embiid was listed in 1 box score in the 2026 regular season but did not play in it." and listed.data == {"message": listed.text}
    asked = say(Clarify(asked="Curry", candidates=("Seth Curry", "Stephen Curry")))
    assert asked.text == "'Curry' matches more than one player - did you mean Seth Curry or Stephen Curry?"
    assert asked.data == {"ambiguous": "Curry", "candidates": ["Seth Curry", "Stephen Curry"]}
    near = say(Clarify(asked="embid", candidates=("Joel Embiid",), why="near_spelling"))
    assert near.text == "No player found matching 'embid' - did you mean Joel Embiid?" and near.data == {"unmatched": "embid", "suggestions": ["Joel Embiid"]}
    # ISSUES.md #2003: a full name nothing matches names the one cause the warehouse cannot rule out; a lone word, initials or a team says nothing of the kind.
    assert refusal_phrase("name_unmatched", {"asked": "wilt chamberlain"}) == (
        "No player found matching 'wilt chamberlain'. ESPN's box scores, which the warehouse's players come from, start with 1993-94, so a player whose career ended before then may not be on record."
    )
    assert refusal_phrase("name_unmatched", {"asked": "mpj"}) == "No player found matching 'mpj'."
    # #598: nor an epithet an article leads, which no box score holds - its man is on record.
    assert refusal_phrase("name_unmatched", {"asked": "The Glove"}) == "No player found matching 'The Glove'."
    assert refusal_phrase("name_unmatched", {"asked": "Las Vegas Aces", "kind": "team"}) == "No team found matching 'Las Vegas Aces'."


def test_the_cells_a_read_applied_are_typed_and_read_by_type() -> None:
    """What ``Result.facts`` carried as untyped keys - a period, a date, the
    lines, a role, a series game - is a typed cell on the narrowing, read
    by its type; and a shape's record is its own, so a sayer handed
    another shape's is a bug that raises, never an answer said from
    missing keys."""
    import importlib

    import pytest

    from association.query.result import GameOfSeries, LineFacts, OnDate, Period, Role

    narrowing = Narrowing(cells=(Period(label="1st quarter", periods=(1,)), Role(started=True), Line(column="points", value=30, label="30+ points"), GameOfSeries(n=4), OnDate(day="2026-04-11")))
    assert narrowing.period == Period(label="1st quarter", periods=(1,))
    assert narrowing.cell(Role) == Role(started=True) and narrowing.cell(GameOfSeries) == GameOfSeries(n=4)
    assert [line.label for line in narrowing.lines()] == ["30+ points"]
    assert Narrowing().period is None and Narrowing().cell(OnDate) is None
    sayer = importlib.import_module("association.query.compose.say")
    with pytest.raises(TypeError, match="LogFacts sayer was handed LineFacts"):
        sayer._facts(Result(subject="New York Knicks", relation="team", parts=(Part(body=Rows()),), facts=LineFacts()), LogFacts)


def test_the_answer_side_chooses_by_shape_and_never_by_intent() -> None:
    """``compose.answer`` picks a reader by the planned point's shape
    (``plan.PointShape``) and ``say`` a sayer by the body - neither reads a
    label of what the question is. Every reader's shape has its words'
    scoping, every scalar's reduction a sayer, and neither module's code
    names ``intent``: a branch on it would be a dispatch by label."""
    import ast
    import importlib
    import typing
    from pathlib import Path

    from association.query.coverage import SOURCES
    from association.query.player_relation import RELATION_SCOPING_EXCLUDED
    from association.query.reading import TEAM_COACH
    from association.query.result import Scalar
    from association.query.team_relation import TEAM_RELATION_SCOPING_EXCLUDED

    compose = importlib.import_module("association.query.compose")
    sayer = importlib.import_module("association.query.compose.say")
    # One key: the routes, the shapes' rows of the two cell tables and the floor's tables; and every
    # key the words ask has a route but the coach's, which names a shape no reader takes.
    assert set(compose._ROUTES) == set(RELATION_SCOPING_EXCLUDED) | set(TEAM_RELATION_SCOPING_EXCLUDED) == set(SOURCES)
    assert set(sayer._ASKED_AS) - {TEAM_COACH} <= set(compose._ROUTES)
    assert set(sayer._SCALAR_SAYERS) == set(typing.get_args(typing.get_type_hints(Scalar)["how"]))
    for module in (compose, sayer):
        tree = ast.parse(Path(module.__file__ or "").read_text())
        named = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)} | {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
        arguments = {arg.arg for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) for arg in node.args.args}
        assert "intent" not in named and "intent" not in arguments, module.__name__


def test_every_key_the_grammar_names_is_said_in_words() -> None:
    """A decline says what the words were read as asking in the shape's
    words ("Nothing here answers this question as a ranking of teams: ..."):
    every key the grammar
    can name has its phrase, and so does every shape whose reader is the
    point's only answer, which a ``no_reading_of_point`` decline names."""
    from association.query.compose import _ROUTES
    from association.query.compose.say import asked_as, nothing_answers
    from association.query.grammar import CODE_ASSIGNED_ASKS
    from association.query.parse import PARENT_GRAMMAR
    from association.query.reading import TEAM_RANKING
    from association.query.subject import KIND_ASSIGNED_ASKS

    asked = set(CODE_ASSIGNED_ASKS) | set(KIND_ASSIGNED_ASKS) | {row[-1] for row in PARENT_GRAMMAR} | {shape for shape, route in _ROUTES.items() if route.only}
    phrases = {shape: asked_as(shape) for shape in asked}
    assert len(set(phrases.values())) == len(phrases), "two keys said in the same words"
    assert all(phrase.startswith(("a ", "an ", "two ")) for phrase in phrases.values()), phrases
    assert nothing_answers("no team metric for stat 'rebounds allowed'", TEAM_RANKING) == "Nothing here answers this question as a ranking of teams: no team metric for stat 'rebounds allowed'."
    assert nothing_answers("the normalizer returned no usable reply") == "Nothing here answers this question: the normalizer returned no usable reply."


def test_every_decline_reason_is_given_somewhere() -> None:
    """A reason no row, cell or reader gives is dead weight a dead-code gate
    cannot see (vulture reads no enum member): ``MEETINGS_TALLY_BOTH`` and
    ``MEETINGS_TALLY_WINDOW`` outlived the declines they named (decision D14,
    #446) until this. Every member is named in the package's source beside
    its definition and its one phrase."""
    import re
    from pathlib import Path

    from association.query.reading import DeclineReason

    package = Path(__file__).resolve().parents[2] / "src" / "association"
    source = "\n".join(path.read_text() for path in package.rglob("*.py"))
    for member in DeclineReason:
        given = re.findall(rf"DeclineReason\.{member.name}\b(?!:)", source)
        assert given, f"DeclineReason.{member.name} is given by nothing: delete it and its phrase"


def test_every_decline_reason_is_said_by_one_phrase_and_a_row_holds_no_sentence() -> None:
    """A shape's reason for a cell it cannot honor is a closed key
    (``reading.DeclineReason``), worded once by the sayer, never a sentence
    on a cell-table row: every member has its phrase, the
    phrase table names nothing else, and a row given a sentence is refused
    where it is built."""
    import pytest

    from association.query.compose.say import _DECLINE_REASONS, decline_reason_phrase
    from association.query.reading import DeclineReason, ShapeCells

    assert set(_DECLINE_REASONS) == set(DeclineReason)
    assert all(phrase.strip() and not phrase.endswith(".") for phrase in _DECLINE_REASONS.values())
    assert decline_reason_phrase("run_one_game") == "one game is not a run"
    assert ShapeCells(unstated={"date": DeclineReason.RUN_ONE_GAME}).unstated == {"date": "run_one_game"}
    with pytest.raises(TypeError, match="not a DeclineReason"):
        ShapeCells(unstated={"date": "one game is not a run"})  # type: ignore[dict-item]


def test_a_per_game_figure_rounded_to_zero_is_said_from_its_total() -> None:
    """ISSUES.md #478, the feed sample's FS292 ("tim duncan threes made"): the
    season line stores a per-game figure to a tenth, so 30 threes over 1,392
    games read "averaged 0 3-pointers per game" before "That is 30 of 168".
    The figure is said from the total, as small as it is; a real zero stays 0."""
    values = {"gamesPlayed": 1392, "avgThreePointFieldGoalsMade": 0.0, "threePointFieldGoalsMade": 30}
    said = phrase_player_stat("Tim Duncan", "career", values, ["threePointFieldGoalsMade"], when="over his career", attempted=168)
    assert said.startswith("Tim Duncan averaged 0.022 3-pointers per game in 1,392 games over his career.")
    assert "That is 30 of 168 (17.9%)." in said
    none = phrase_player_stat("Tim Duncan", "career", {**values, "threePointFieldGoalsMade": 0}, ["threePointFieldGoalsMade"], when="over his career")
    assert none.startswith("Tim Duncan averaged 0 3-pointers per game")


def test_a_period_log_lists_every_game_where_the_words_stated_no_window() -> None:
    """Decision D24 (ISSUES #503): a quarter's log beneath its figure lists
    every game the figure is over - twelve here, where the newest ten were
    listed - and a window the words stated still cuts it."""
    games = tuple({"date": f"2026-01-{n + 1:02d}", "home_away": "home", "opponent": "Boston Celtics", "points": n} for n in range(12))
    result = Result(
        subject="Stephen Curry",
        relation="player",
        span=Span(season=2026, season_type=2),
        narrowing=Narrowing(cells=(Period(label="1st quarter"),)),
        window=Window(limit=None),
        parts=(Part(body=Rows(rows=games, summary={"total": 66, "average": 5.5})),),
        facts=PeriodFacts(stat="points", per_game=True),
    )
    every = said(say_period_split(result)).text.split("\n")
    assert every[0] == "Stephen Curry scored 66 points in the 1st quarter over 12 games of the 2026 regular season, averaging 5.5."
    assert every[1] == "  1st quarter points, every game:" and len(every) == 14
    five = said(say_period_split(replace(result, window=Window(limit=5, asked=5)))).text.split("\n")
    assert five[1] == "  1st quarter points, the 5 most recent:" and len(five) == 7


def test_a_matchup_lists_every_meeting_where_the_words_stated_no_count() -> None:
    """Decision D24: two players' meetings are listed whole beneath their
    averages - "All 7 meetings" - where the newest five were ("Most recent
    5 of 7"); a count the words stated still cuts, and says of how many."""
    from association.query.compose.say import say_player_matchup
    from association.query.result import Grouped, MatchupFacts, Met

    line = {"minutes": 30.0, "points": 20.0, "rebounds": 5.0, "assists": 4.0, "fg_pct": 50.0}
    lines = ({"key": "Jay Huff", "wins": 4, **line}, {"key": "Joel Embiid", "wins": 3, **line})
    side = {"points": 10, "rebounds": 5, "assists": 2}
    meetings = tuple({"day": f"2026-01-{n + 1:02d}", "team": "IND", "team_score": 110, "opponent_score": 100, "opponent": "PHI", "won": True, "a": side, "b": side} for n in range(7))

    def matchup(shown: int) -> list[str]:
        result = Result(
            subject="Jay Huff",
            relation="player",
            span=Span(season=2026, season_type=2, phrase="in the 2026 regular season"),
            narrowing=Narrowing(cells=(Met(other="Joel Embiid"),)),
            window=Window(limit=shown),
            parts=(Part(body=Grouped(by="subject", rows=lines)), Part(role="detail", body=Rows(rows=meetings[:shown], total_before_window=7))),
            facts=MatchupFacts(teammate_games=0),
        )
        return said(say_player_matchup(result)).text.splitlines()

    every = matchup(7)
    assert "All 7 meetings (points/rebounds/assists):" in every and len([x for x in every if x.lstrip().startswith("2026-01-")]) == 7
    assert "Most recent 3 of 7 (points/rebounds/assists):" in matchup(3)
