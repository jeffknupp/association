"""Regression and sanity tests for ``run_leaderboard`` and the season lines a
ranking of players reads.

``lb`` returns ``run_leaderboard``'s result as a dict, or a LeaderboardError's
message.
"""

import json
from pathlib import Path
from typing import Any

import duckdb
import pytest

from association.query.compose.say import season_lines_phrase
from association.query.connection import connect_read_only
from association.query.reading import Line, LineOp
from association.query.season_line import LeaderboardError, rank_seasons_counted, run_leaderboard


@pytest.fixture
def db_path(tmp_path: Path) -> str:
    path = tmp_path / "test.duckdb"
    con = duckdb.connect(str(path))
    con.execute("CREATE TABLE players (athlete_id VARCHAR, display_name VARCHAR)")
    con.execute("INSERT INTO players VALUES ('1', 'Stephen Curry'), ('2', 'Klay Thompson')")
    con.execute("CREATE TABLE teams (team_id VARCHAR, abbreviation VARCHAR, display_name VARCHAR)")
    con.execute("INSERT INTO teams VALUES ('9', 'GS', 'Golden State Warriors'), ('20', 'ATL', 'Atlanta Hawks')")
    con.execute(
        "CREATE TABLE shot_chart (event_id VARCHAR, athlete_id VARCHAR, team_id VARCHAR, "
        "period INTEGER, clock VARCHAR, made BOOLEAN, shot_type VARCHAR, "
        "coordinate_x INTEGER, coordinate_y INTEGER, points_attempted INTEGER, season INTEGER, description VARCHAR)"
    )
    con.execute(
        "INSERT INTO shot_chart VALUES "
        "('100', '1', '9', 1, '10:00', true, 'Jump Shot', 25, 26, 3, 2026, 'Stephen Curry makes 26-foot three point jumper'), "
        "('100', '1', '9', 1, '9:00', false, 'Jump Shot', 24, 25, 3, 2026, 'Stephen Curry misses 25-foot three point jumper'), "
        "('100', '1', '9', 2, '8:00', true, 'Layup', 25, 1, 2, 2026, 'Stephen Curry makes layup')"
    )
    con.execute("CREATE TABLE player_season_advanced_stats (season INTEGER, season_type INTEGER, athlete_id VARCHAR, games_played INTEGER, usage_pct DOUBLE)")
    con.execute(
        "INSERT INTO player_season_advanced_stats VALUES "
        "(2026, 2, '1', 60, 30.0), "  # Curry: sustained role, real leader once qualified
        "(2026, 2, '2', 3, 90.0)"  # Klay: tiny sample, extreme value - must be excluded by default
    )
    con.execute(
        "CREATE TABLE player_season_stats (season INTEGER, season_type INTEGER, athlete_id VARCHAR, "
        "team_id VARCHAR, gamesPlayed INTEGER, avgPoints DOUBLE, avgRebounds DOUBLE, avgAssists DOUBLE, "
        "avgSteals DOUBLE, avgBlocks DOUBLE, avgMinutes DOUBLE)"
    )
    con.execute(
        "INSERT INTO player_season_stats VALUES "
        "(2026, 2, '1', '9', 55, 28.5, 5.5, 6.0, 1.0, 0.4, 34.0), "  # Curry, one team all season
        "(2026, 2, '2', '9', 30, 15.0, 3.0, 2.0, 0.8, 0.3, 28.0), "  # Klay, team stint 1
        "(2026, 2, '2', '20', 20, 12.0, 2.5, 1.5, 0.6, 0.2, 25.0), "  # Klay, team stint 2 (traded)
        "(2026, 2, '2', NULL, 50, 13.8, 2.8, 1.8, 0.7, 0.25, 27.0)"  # Klay, combined row - survives dedup
    )
    con.execute("CREATE TABLE net_points_player (athlete_id VARCHAR, season INTEGER, net_points_season_type VARCHAR, overall DOUBLE, overall_per_100_poss DOUBLE, total_minutes INTEGER)")
    con.execute(
        "INSERT INTO net_points_player VALUES "
        "('1', 2026, 'Regular Season', 300.0, 9.9, 2200), "  # Curry: high total, high rate, real sample
        "('2', 2026, 'Regular Season', 50.0, 15.0, 40)"  # Klay: tiny minutes, extreme rate - excluded by default
    )
    con.execute(
        "CREATE TABLE net_points_player_fingerprint (athlete_id VARCHAR, season INTEGER, team_id VARCHAR, "
        "games INTEGER, minutes DOUBLE, rim_o_net_pts DOUBLE, rim_d_net_pts DOUBLE, turnover_o_net_pts DOUBLE)"
    )
    con.execute(
        "INSERT INTO net_points_player_fingerprint VALUES "
        "('1', 2026, '9', 55, 1900.0, 50.0, -5.0, 3.0), "  # Curry
        "('2', 2026, '9', 30, 800.0, 10.0, -2.0, 1.0)"  # Klay
    )
    con.execute("CREATE TABLE games (event_id VARCHAR, season INTEGER, home_team_id VARCHAR, away_team_id VARCHAR, home_score INTEGER, away_score INTEGER, winner_team_id VARCHAR)")
    con.execute("INSERT INTO games VALUES ('100', 2026, '9', '20', 120, 110, '9')")
    con.execute("CREATE TABLE player_game_log (athlete_id VARCHAR, event_id VARCHAR, season INTEGER, team_id VARCHAR, opponent_abbr VARCHAR, game_date VARCHAR)")
    con.execute("INSERT INTO player_game_log VALUES ('1', '100', 2026, '9', 'ATL', '2026-01-02T00:30Z')")
    con.close()
    return str(path)


@pytest.fixture
def con(db_path: str) -> duckdb.DuckDBPyConnection:
    return connect_read_only(db_path)


def lb(con: duckdb.DuckDBPyConnection, **kwargs: Any) -> Any:
    """run_leaderboard's result as a dict (through JSON, so a Decimal or a
    date reads as the page would read it), or the error's message."""
    try:
        result = run_leaderboard(con, **kwargs)
    except LeaderboardError as exc:
        return str(exc)
    return json.loads(
        json.dumps(
            {
                "metric": result.metric,
                "label": result.label,
                "season": result.season,
                "season_type": result.season_type,
                "min_sample_applied": result.min_sample_applied,
                "min_sample_column": result.min_sample_column,
                "team": result.team,
                "rows": result.rows,
                "row_count": len(result.rows),
            },
            default=str,
        )
    )


# ---------------- get_leaderboard ----------------


def test_run_leaderboard_unknown_metric_is_rejected(con: duckdb.DuckDBPyConnection) -> None:
    result = lb(con, metric="not_a_real_metric")
    assert "unknown metric" in result


def test_run_leaderboard_unknown_metric_suggests_closest_match(con: duckdb.DuckDBPyConnection) -> None:
    """Regression: a real run guessed metric='points' instead of the actual
    enum value 'avg_points', which sent the model on an unrelated multi-turn
    detour that eventually recovered but dropped the team/fields it had
    originally asked for. A close-match suggestion should make this a
    one-turn fix instead."""
    result = lb(con, metric="points")
    assert "Did you mean 'avg_points'?" in result


def test_run_leaderboard_invalid_season_type_is_rejected(con: duckdb.DuckDBPyConnection) -> None:
    result = lb(con, metric="usage_pct", season_type=7)
    assert "season_type must be" in result


def test_run_leaderboard_applies_default_minimum_sample(con: duckdb.DuckDBPyConnection) -> None:
    """Regression: a real query for top usage rate with no minimum surfaced a
    3-game stint at 90% ahead of a real, sustained 30% leader (confirmed live
    with Izaiah Brockington). Klay's 3-game/90% row must not outrank or even
    appear ahead of Curry's real, qualified 30% once the default floor applies."""
    result = lb(con, metric="usage_pct", season=2026)
    names = [r["display_name"] for r in result["rows"]]
    assert names == ["Stephen Curry"]
    assert result["min_sample_applied"] == 20
    assert result["min_sample_column"] == "games_played"  # the unit: ts_pct's floor is attempts


def test_a_postseasons_usage_ranking_takes_the_postseasons_floor(db_path: str) -> None:
    """At the season's 20 games a first-round team has nobody to rank: "no
    players qualified" for the Celtics' 2025 postseason of 11."""
    with duckdb.connect(db_path) as writer:
        writer.execute("INSERT INTO player_season_advanced_stats VALUES (2026, 3, '1', 11, 31.0), (2026, 3, '2', 4, 50.0)")
    with connect_read_only(db_path) as con:
        out = lb(con, metric="usage_pct", season=2026, season_type=3)
    assert [row["display_name"] for row in out["rows"]] == ["Stephen Curry"] and out["min_sample_applied"] == 5


def test_run_leaderboard_min_sample_override_widens_the_pool(con: duckdb.DuckDBPyConnection) -> None:
    result = lb(con, metric="usage_pct", season=2026, min_sample=1)
    names = [r["display_name"] for r in result["rows"]]
    assert names == ["Klay Thompson", "Stephen Curry"]  # at a floor of 1, Klay's 90% qualifies and ranks first
    assert result["min_sample_applied"] == 1


def test_run_leaderboard_defaults_to_current_season(monkeypatch: pytest.MonkeyPatch, con: duckdb.DuckDBPyConnection) -> None:
    # the season default lives in season_line.run_leaderboard
    monkeypatch.setattr("association.query.season_line.current_season", lambda: 2026)
    result = lb(con, metric="usage_pct")
    assert result["season"] == 2026
    assert [r["display_name"] for r in result["rows"]] == ["Stephen Curry"]


def test_run_leaderboard_dedups_traded_player_to_one_combined_row(con: duckdb.DuckDBPyConnection) -> None:
    """Regression: player_season_stats gives a traded player one row per team
    stint plus one combined row (team_id IS NULL) - without dedup a traded
    player is double/triple-counted. Only the combined row should survive."""
    result = lb(con, metric="avg_points", season=2026, min_sample=1)
    klay_rows = [r for r in result["rows"] if r["display_name"] == "Klay Thompson"]
    assert len(klay_rows) == 1
    assert klay_rows[0]["value"] == 13.8


def test_run_leaderboard_netpoints_total_translates_season_type_to_string(con: duckdb.DuckDBPyConnection) -> None:
    """net_points_player uses its own string net_points_season_type column, not
    the numeric season_type every other table uses - run_leaderboard translates
    the model's normal integer season_type (2) to 'Regular Season' itself."""
    result = lb(con, metric="netpoints_total", season=2026, season_type=2)
    names = [r["display_name"] for r in result["rows"]]
    assert "Stephen Curry" in names
    assert "Klay Thompson" in names  # no minimum sample for a season total


def test_run_leaderboard_netpoints_per_100_applies_default_minimum_minutes(con: duckdb.DuckDBPyConnection) -> None:
    """Regression: NetPoints per-100-possessions is a rate too - a live rerun of
    the same question with --think produced a leaderboard dominated by tiny-
    minutes players once this column was used unqualified. Klay's 40 minutes
    must not qualify at the 500-minute default."""
    result = lb(con, metric="netpoints_per_100", season=2026)
    names = [r["display_name"] for r in result["rows"]]
    assert names == ["Stephen Curry"]
    assert result["min_sample_applied"] == 500


def test_run_leaderboard_fingerprint_metric_has_no_season_type(con: duckdb.DuckDBPyConnection) -> None:
    """Regression: a real query for a NetPoints fingerprint category (e.g. rim
    scoring) never used net_points_player_fingerprint at all - it isn't
    exposed as a get_leaderboard metric, so the model fell back to an
    unrelated per-game NetPoints leaderboard. This table also has no
    season_type column at all (unlike every other metric), so get_leaderboard
    must skip that filter entirely rather than trying to apply one."""
    result = lb(con, metric="rim_o_net_pts", season=2026)
    names = [r["display_name"] for r in result["rows"]]
    assert names[0] == "Stephen Curry"
    assert result["season_type"] is None  # not applicable for this metric
    assert result["min_sample_applied"] is None  # no default floor for a fingerprint total


def test_run_leaderboard_fingerprint_metric_accepts_explicit_min_sample(con: duckdb.DuckDBPyConnection) -> None:
    result = lb(con, metric="rim_o_net_pts", season=2026, min_sample=1000)
    names = [r["display_name"] for r in result["rows"]]
    assert names == ["Stephen Curry"]  # Klay's 800 minutes do not qualify at 1000
    assert result["min_sample_applied"] == 1000


def test_run_leaderboard_fields_adds_box_score_columns(con: duckdb.DuckDBPyConnection) -> None:
    result = lb(con, metric="usage_pct", season=2026, fields=["points", "rebounds"])
    row = result["rows"][0]
    assert row["display_name"] == "Stephen Curry"
    assert row["points"] == 28.5


def test_run_leaderboard_unknown_field_is_rejected(con: duckdb.DuckDBPyConnection) -> None:
    result = lb(con, metric="usage_pct", fields=["not_a_real_field"])
    assert "unknown field" in result


def test_run_leaderboard_team_filter_by_abbreviation(con: duckdb.DuckDBPyConnection) -> None:
    """Both Curry and Klay played for the Warriors that season (Klay's first
    of two stints) - both should show up, ranked by their season value."""
    result = lb(con, metric="avg_points", season=2026, min_sample=1, team="Warriors")
    names = [r["display_name"] for r in result["rows"]]
    assert names == ["Stephen Curry", "Klay Thompson"]


def test_run_leaderboard_team_filter_includes_traded_player_who_stopped_there(con: duckdb.DuckDBPyConnection) -> None:
    """A traded player's DEDUPED/combined row has team_id IS NULL (see the
    dedup test above) - filtering on that column directly would wrongly
    exclude them from every team's roster even though they really did play
    for one of their stint teams. Klay's team_id='20' stint means he must
    still show up (with his combined season row's value) when filtered to
    that team, not be silently dropped."""
    result = lb(con, metric="avg_points", season=2026, min_sample=1, team="20")
    names = [r["display_name"] for r in result["rows"]]
    assert names == ["Klay Thompson"]
    assert result["rows"][0]["value"] == 13.8


def test_run_leaderboard_unknown_team_is_rejected(con: duckdb.DuckDBPyConnection) -> None:
    result = lb(con, metric="avg_points", team="Not A Real Team")
    assert "no team found" in result


def test_run_leaderboard_missing_table_reports_requires_hint(con: duckdb.DuckDBPyConnection) -> None:
    """usage_pct/ts_pct/efg_pct need player_advanced_stats, which needs a
    warehouse rebuild after player_box_stats was fetched - if that view is
    missing, say so instead of a bare DuckDB error the model has no way to
    act on."""
    result = lb(con, metric="ts_pct", season=2026)
    assert "requires: warehouse rebuilt with `association data load`" in result


def test_double_and_triple_doubles_are_registered_metrics() -> None:
    from routed import measure_of

    from association.query.measures import resolve_metric
    from association.query.metrics import LEADERBOARD_METRICS

    assert resolve_metric(measure_of("triple_double")) == "triple_doubles"
    assert resolve_metric(measure_of("double_double")) == "double_doubles"
    assert LEADERBOARD_METRICS["triple_doubles"].column == "tripleDouble"
    assert LEADERBOARD_METRICS["double_doubles"].dedup_traded is True


@pytest.fixture
def seeded(db_path: str) -> duckdb.DuckDBPyConnection:
    """A connection over a db with bulky fixture tables. They have to be
    created before the read-only connection opens the file."""
    con = duckdb.connect(db_path)
    con.execute("CREATE TABLE wide AS SELECT i AS id, repeat('x', 400) AS padding FROM range(300) t(i)")
    con.execute("CREATE TABLE narrow AS SELECT i AS id FROM range(300) t(i)")
    con.execute("CREATE TABLE huge AS SELECT repeat('z', 40000) AS blob, 1 AS keep")
    con.execute("INSERT INTO players (athlete_id, display_name) SELECT 'x' || i, 'P' || i FROM range(200) t(i)")
    con.execute("INSERT INTO player_season_stats (athlete_id, season, season_type, avgPoints, gamesPlayed) SELECT 'x' || i, 2026, 2, i, 40 FROM range(200) t(i)")
    con.close()
    return connect_read_only(db_path)


def test_run_leaderboard_limit_is_clamped(seeded: duckdb.DuckDBPyConnection) -> None:
    """A direct caller's count is held to the reader's one cap
    (``reading.MAX_LIMIT``) in the SQL itself - 200 players qualify."""
    from association.query.reading import MAX_LIMIT

    result = lb(seeded, metric="avg_points", season=2026, min_sample=1, limit=5000)
    assert result["row_count"] == MAX_LIMIT == 50


def test_the_season_lines_door_ranks_with_ties_sharing_a_place(db_path: str) -> None:
    """``rank_season_line``, the door the ranking reader calls: a row per
    player, the ranked figure under the metric's name, and a competition
    rank - two players on one figure share it, and the next takes the place
    after both. The traded player still counts once, through his combined row."""
    from association.query.season_line import rank_season_line

    writer = duckdb.connect(db_path)
    writer.execute("INSERT INTO players VALUES ('3', 'Draymond Green')")
    writer.execute("INSERT INTO player_season_stats VALUES (2026, 2, '3', '9', 55, 28.5, 7.0, 6.0, 1.0, 0.4, 30.0)")
    writer.close()
    ranking = rank_season_line(connect_read_only(db_path), "avg_points", career=False, season=2026, season_type=2, team=None, fields=[], limit=10)
    assert ranking.body.by == "player" and ranking.body.ranked_by == "avg_points"
    assert [(row["key"], row["rank"], row["values"]["avg_points"]) for row in ranking.body.rows] == [
        ("Draymond Green", 1, 28.5),
        ("Stephen Curry", 1, 28.5),
        ("Klay Thompson", 3, 13.8),
    ]
    assert not ranking.traded


# ---------------- a ranking kept past season lines (#390) ----------------


def _season_line(measure: str, op: LineOp, value: float, typed: str) -> Line:
    return Line(measure=measure, op=op, value=value, as_typed=typed, per="season")


def test_a_season_line_keeps_the_players_past_it_and_counts_them(con: duckdb.DuckDBPyConnection) -> None:
    """ "players who averaged 20 ppg" answered the unfiltered ranking; the
    ranking keeps the players over the season's average, and says how many
    there were before the cut (``pool``)."""
    result = run_leaderboard(con, "avg_points", season=2026, min_sample=1, lines=(_season_line("points", ">=", 20, "averaged 20 ppg"),))
    assert [row["display_name"] for row in result.rows] == ["Stephen Curry"] and result.pool == 1
    under = run_leaderboard(con, "avg_points", season=2026, min_sample=1, lines=(_season_line("points", "<", 20, "averaged under 20 ppg"),))
    assert [row["display_name"] for row in under.rows] == ["Klay Thompson"] and under.pool == 1
    assert run_leaderboard(con, "avg_points", season=2026, min_sample=1).pool is None


def test_a_season_line_reads_a_traded_players_combined_row(con: duckdb.DuckDBPyConnection) -> None:
    """Klay's two stints average 15.0 and 12.0 and his season 13.8: the line
    is kept on the season's combined row, so "over 14 ppg" leaves him out
    though one stint clears it, and "over 13" keeps him once."""
    over_14 = run_leaderboard(con, "avg_points", season=2026, min_sample=1, lines=(_season_line("points", ">", 14, "averaged over 14 ppg"),))
    assert [row["display_name"] for row in over_14.rows] == ["Stephen Curry"]
    over_13 = run_leaderboard(con, "avg_points", season=2026, min_sample=1, lines=(_season_line("points", ">", 13, "averaged over 13 ppg"),))
    assert [row["display_name"] for row in over_13.rows] == ["Stephen Curry", "Klay Thompson"] and over_13.pool == 2


def test_a_season_line_on_another_table_than_the_ranked_one(con: duckdb.DuckDBPyConnection) -> None:
    """A ranking by an advanced metric kept past a box-score average ("usage
    rate among players averaging 20 ppg") joins the season's box row."""
    result = run_leaderboard(con, "usage_pct", season=2026, min_sample=1, lines=(_season_line("assists", ">=", 2, "averaging 2 apg"),))
    assert [row["display_name"] for row in result.rows] == ["Stephen Curry"] and result.pool == 1


def test_season_lines_are_said_as_what_the_players_did() -> None:
    assert season_lines_phrase([("points", ">=", 30, "season")]) == "averaged 30+ points per game"
    assert season_lines_phrase([("points", ">=", 16, "season"), ("rebounds", "<", 3.5, "season")]) == "averaged 16+ points per game and under 3.5 rebounds per game"
    assert season_lines_phrase([("points", ">=", 10000, "total")], career=True) == "had 10,000+ points in their careers"


def test_players_are_ranked_by_how_many_of_their_seasons_a_season_line_holds(tmp_path: Path) -> None:
    """#391: "most seasons averaging 25 ppg" - each season's
    deduped row (a traded player's combined one), a season average held to
    the per-game ranking's floor of games, most first, with how many
    players held one at all."""
    path = tmp_path / "seasons.duckdb"
    con = duckdb.connect(str(path))
    con.execute("CREATE TABLE players (athlete_id VARCHAR, display_name VARCHAR)")
    con.execute("INSERT INTO players VALUES ('1', 'Stephen Curry'), ('2', 'Klay Thompson')")
    con.execute("CREATE TABLE player_season_stats_deduped (athlete_id VARCHAR, season INTEGER, season_type INTEGER, team_id VARCHAR, gamesPlayed INTEGER, avgPoints DOUBLE, points INTEGER)")
    con.execute(
        "INSERT INTO player_season_stats_deduped VALUES "
        "('1', 2024, 2, '9', 70, 26.0, 1820), ('1', 2025, 2, '9', 60, 25.5, 1530), ('1', 2026, 2, '9', 10, 30.0, 300), "  # 2026: too few games
        "('2', 2024, 2, '9', 40, 27.0, 1080), ('2', 2024, 2, '20', 30, 20.0, 600), ('2', 2024, 2, NULL, 70, 24.0, 1680)"  # traded: the combined row reads 24
    )
    con.close()
    found = rank_seasons_counted(connect_read_only(str(path)), (Line(measure="points", op=">=", value=25, as_typed="averaging 25 ppg", per="season"),), season_type=2, limit=10)
    assert [(row["display_name"], row["value"]) for row in found.rows] == [("Stephen Curry", 2)] and found.pool == 1 and found.min_games == 20
    totals = rank_seasons_counted(connect_read_only(str(path)), (Line(measure="points", op=">=", value=1500, as_typed="seasons with 1500 points", per="total"),), season_type=2, limit=10)
    assert [(row["display_name"], row["value"]) for row in totals.rows] == [("Stephen Curry", 2), ("Klay Thompson", 1)] and totals.min_games is None


def test_a_ranking_from_the_bottom_orders_the_lowest_first(con: duckdb.DuckDBPyConnection) -> None:
    """#350: the season ranking orders by the figure the way the words ask -
    "the lowest" is lowest first, never the leaders."""
    assert [row["display_name"] for row in run_leaderboard(con, "avg_points", season=2026, min_sample=1, ascending=True).rows] == ["Klay Thompson", "Stephen Curry"]
    assert [row["display_name"] for row in run_leaderboard(con, "avg_points", season=2026, min_sample=1).rows] == ["Stephen Curry", "Klay Thompson"]
