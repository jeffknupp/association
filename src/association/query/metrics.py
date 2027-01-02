"""The leaderboard metric registry: everything needed to build a correct
"top N players by X" query for a fixed, known set of metrics, decided once
here in code instead of re-derived by the model from prose on every query.

Standalone (it imports nothing from the rest of query/) so every consumer can
read it without a cycle: season_line.py builds the ranking's SQL from it, and
the point reader, the ranking's reader and the sayer read a metric's facts
from it."""

from __future__ import annotations

from dataclasses import dataclass, field

from association.nba.netpoints import FINGERPRINT_CATEGORIES, FINGERPRINT_SIDE_LABELS

__all__ = [
    "BOX_SCORE_METRIC_NAMES",
    "CORE_METRIC_NAMES",
    "EXTRA_FIELD_COLUMNS",
    "FINGERPRINT_METRIC_NAMES",
    "LEADERBOARD_METRICS",
    "SEASON_TYPE_LABELS",
    "CareerAggregate",
    "LeaderboardMetric",
]

SEASON_TYPE_LABELS = {1: "Preseason", 2: "Regular Season", 3: "Postseason"}

# Extra display-only columns get_leaderboard can join in on request - a small,
# fixed whitelist (name -> the real player_season_stats column) rather than an
# arbitrary "fields" passthrough, so the model can't reintroduce a column-
# guessing/injection surface the tool exists to close off. All sourced from
# player_season_stats since that's the one table every metric can join to on
# (athlete_id, season, season_type) regardless of which table the ranked
# metric itself lives in.
EXTRA_FIELD_COLUMNS = {
    "points": "avgPoints",
    "rebounds": "avgRebounds",
    "assists": "avgAssists",
    "steals": "avgSteals",
    "blocks": "avgBlocks",
    "minutes": "avgMinutes",
}


SEASON_FIGURES: dict[str, tuple[str | None, str | None]] = {
    "points": ("avgPoints", "points"),
    "rebounds": ("avgRebounds", "totalRebounds"),
    "assists": ("avgAssists", "assists"),
    "steals": ("avgSteals", "steals"),
    "blocks": ("avgBlocks", "blocks"),
    "turnovers": ("avgTurnovers", "turnovers"),
    "minutes": ("avgMinutes", None),
    "threePointFieldGoalsMade": ("avgThreePointFieldGoalsMade", "threePointFieldGoalsMade"),
    "fieldGoalsMade": ("avgFieldGoalsMade", "fieldGoalsMade"),
    "fieldGoalsAttempted": ("avgFieldGoalsAttempted", "fieldGoalsAttempted"),
    "freeThrowsMade": ("avgFreeThrowsMade", "freeThrowsMade"),
    "freeThrowsAttempted": ("avgFreeThrowsAttempted", "freeThrowsAttempted"),
}
"""The season line's columns a line on a season figure is kept by
(``reading.Line.per``, ISSUES.md #390), by the line's measure: the
per-game average and the season total in ``player_season_stats``. A
career's per-game figure is the total's sum over the games', and its total
the total's sum; a measure with no total column (minutes) has no total
line.

.. versionadded:: 6.0.0
"""


@dataclass(frozen=True)
class CareerAggregate:
    """How one metric adds up over a whole career rather than one season.

    Summed from a player's per-team season rows, never from the row that
    combines a traded player's stints. That combined row is sometimes empty -
    Moses Malone's 1976-77 one is all NULL, which silently dropped the season
    and 1,083 points from his total - and in 1995-96 a dozen of them disagree
    with their own stints (Eric Murdock's says 9 games; his two stints say 73).

    ``numerator`` is summed. With a ``denominator`` the value is the ratio of
    the two sums - games for a per-game average, attempts for a percentage -
    which weights each season by its volume instead of averaging averages.
    ``weighted`` is for a per-game column with no season total behind it
    (minutes): it is multiplied back out by games before it is summed.

    ``min_sample`` and ``postseason_min_sample`` are the career qualifiers,
    compared against the career SUM of the metric's ``min_sample_column``.

    .. versionadded:: 2.1.0
    """

    numerator: str
    denominator: str | None = None
    weighted: bool = False
    min_sample: int | None = None
    postseason_min_sample: int | None = None


@dataclass(frozen=True)
class LeaderboardMetric:
    """`column` is what gets ranked; `season_type_is_string` routes to
    net_points_player's own string season_type instead of the numeric one
    every other table uses; `min_sample_column`/`default_min_sample` bake in
    the qualifying threshold that keeps small-sample flukes (a garbage-time
    cameo, a 1-game call-up) from dominating a rate/percentage ranking -
    confirmed live necessary for usage_pct and NetPoints per-100-possession
    values, and necessary for every per-game average too, where the fewest
    games is the easiest way to the top of a board.

    A COUNT is the exception and the only one: a season total, a
    double-double count and a cumulative NetPoints figure all need volume to
    rank at all, so they carry ``min_sample_column`` (a question may still
    give its own minimum) and no floor of their own.

    ``min_sample_column`` without a ``default_min_sample`` therefore means
    "ranked unqualified unless asked otherwise", which is a claim about the
    metric - not an omission to be read as one. It was read as one for the
    five original per-game averages, and they ranked unqualified for as long
    as it was.

    ``ratio`` ranks makes over attempts, computed from the two season totals,
    instead of ``column``. ESPN's percentage columns are rounded to one decimal
    (46.7), which ties players who are not tied; the computed value is a 0-1
    fraction the answer prints as a percentage.

    ``postseason_min_sample`` replaces ``default_min_sample`` in the postseason,
    where a season-sized qualifier would leave only the two finalists. Unset,
    the regular-season qualifier applies to both, as it always did.

    ``career`` says how the metric sums over a career. A metric without one has
    no career ranking: usage and true shooting need team context the season
    rows do not carry, and NetPoints starts in 2019, so a "career" of it would
    be seven seasons presented as a career.

    ``scales_with_schedule`` says ``default_min_sample`` was calibrated
    against an 82-game season and should be scaled down for a shorter one
    (``season_line.default_min_sample`` does the scaling, from the warehouse's
    own team-game count for that season - see its docstring). Unset for every
    metric whose floor is not calibrated this way: a games-played floor
    already reads the actual games column, and a postseason floor is already
    its own scaled-to-ten-games constant rather than a fraction of this one.

    ``by_team`` says the figure under a team filter is the player's over his
    games FOR that team, recomputed from them, where the season's row holds
    one figure across every team he played for: a traded player's usage is
    each team's own (``season_line.ranking_statement``).

    ``min_minutes_per_game`` and ``postseason_min_minutes_per_game`` are a
    second qualifier beside the first, the minutes a game a player needs to
    be ranked - read over a team's games alone, so on a ``by_team`` metric.

    .. versionchanged:: 2.1.0
       Added ``ratio``, ``postseason_min_sample`` and ``career``.

    .. versionchanged:: 7.0.0
       Added ``by_team``, ``min_minutes_per_game`` and
       ``postseason_min_minutes_per_game``.

    .. versionchanged:: 2.2.0
       Every per-game average now carries the games qualifiers, so a ranking
       by one is qualified in both season types.

    .. versionchanged:: 4.1.0
       Added ``scales_with_schedule``.
    """

    table: str
    column: str
    label: str
    id_column: str = "athlete_id"
    season_column: str = "season"
    season_type_column: str = "season_type"
    season_type_is_string: bool = False
    has_season_type: bool = True
    dedup_traded: bool = False
    extra_columns: tuple[str, ...] = field(default_factory=tuple)
    min_sample_column: str | None = None
    default_min_sample: int | None = None
    requires: str | None = None
    ratio: tuple[str, str] | None = None
    postseason_min_sample: int | None = None
    career: CareerAggregate | None = None
    scales_with_schedule: bool = False
    by_team: bool = False
    min_minutes_per_game: int | None = None
    postseason_min_minutes_per_game: int | None = None


# The career-average qualifier: 400 games is the long-standing record-book
# minimum for a career per-game leader, and 50 postseason games is the same
# eighth of it a postseason is of a season. Without one, a player with a single
# 40-point season tops "career points per game".
CAREER_MIN_GAMES = 400
CAREER_MIN_POSTSEASON_GAMES = 50


def _career_per_game(total: str) -> CareerAggregate:
    return CareerAggregate(numerator=total, denominator="gamesPlayed", min_sample=CAREER_MIN_GAMES, postseason_min_sample=CAREER_MIN_POSTSEASON_GAMES)


# The season qualifier for a per-game rate: the same 20 games usage and true
# shooting already use. Measured on 2025-26 without one, "fouls per game" was
# led by a player with three games and "minutes per game" had a six-game
# player fourth. The postseason's is 5 - more than a first-round sweep.
#
# Both are flat, not scaled to the schedule, and measured against the whole
# warehouse that holds: over 1994-2026 the thinnest regular season still
# qualifies 336 players (1999, the 50-game lockout year) of 440, and the
# thinnest postseason 92 of 185. No board anywhere goes empty at these floors,
# so the cost of applying them is a small-sample leader and nothing else.
PER_GAME_MIN_GAMES = 20
PER_GAME_MIN_POSTSEASON_GAMES = 5


def _per_game(column: str, total: str | None, label: str) -> LeaderboardMetric:
    # `total` is the season-total column behind the average; minutes has none,
    # so its career value is games-weighted from the averages instead.
    return LeaderboardMetric(
        table="player_season_stats",
        column=column,
        label=label,
        dedup_traded=True,
        extra_columns=("gamesPlayed",),
        min_sample_column="gamesPlayed",
        default_min_sample=PER_GAME_MIN_GAMES,
        postseason_min_sample=PER_GAME_MIN_POSTSEASON_GAMES,
        career=_career_per_game(total) if total else CareerAggregate(numerator=column, weighted=True, min_sample=CAREER_MIN_GAMES, postseason_min_sample=CAREER_MIN_POSTSEASON_GAMES),
    )


LEADERBOARD_METRICS: dict[str, LeaderboardMetric] = {
    "usage_pct": LeaderboardMetric(
        table="player_season_advanced_stats",
        column="usage_pct",
        label="usage rate",
        extra_columns=("games_played",),
        min_sample_column="games_played",
        default_min_sample=20,
        # The per-game floor a postseason takes: its longest run is 28 games,
        # and at the season's 20 a whole bracket but the finalists is cut.
        postseason_min_sample=PER_GAME_MIN_POSTSEASON_GAMES,
        by_team=True,
        requires="warehouse rebuilt with `association data load` after player_box_stats was fetched",
    ),
    # A team's options: its players by usage rate (Jeff's ruling, 2027-01-02),
    # under a floor of minutes as well as games, since a rate ranks a reserve
    # who shoots whenever he is on the floor above a starter. Measured over the
    # 117 team-seasons of 1996, 2006, 2016 and 2026 with box scores, as the
    # teams whose top three hold a player outside the team's top eight in
    # minutes a game, and the teams that lose one of their top two scorers:
    # 20 games alone 47 and 0; 20 games and 20 minutes 6 and 0; and 24 minutes
    # 0 and 0; and 26 minutes 0 and 3; 30 games and 24 minutes 0 and 9; the
    # team's top eight in total minutes 11 and 13 (Giannis Antetokounmpo's 36
    # games of 2026 among the 13). Over all 963 team-seasons since 1994, 10
    # and 5 at 24 minutes. The postseason's two games keep a swept team's
    # options; 20 minutes drops no top-two scorer there, 24 drops 6 of 519.
    "option_usage": LeaderboardMetric(
        table="player_season_advanced_stats",
        column="usage_pct",
        label="usage rate",
        extra_columns=("games_played",),
        min_sample_column="games_played",
        default_min_sample=20,
        postseason_min_sample=2,
        by_team=True,
        min_minutes_per_game=24,
        postseason_min_minutes_per_game=20,
        requires="warehouse rebuilt with `association data load` after player_box_stats was fetched",
    ),
    # Hollinger's single-game composite, already computed per game and averaged
    # per season by `fetch/advanced_stats.py`. It was reachable only by the SQL
    # agent of the time and by nothing on the fast path, so "game
    # score nba leader" was answered with POINTS PER GAME - a different metric,
    # printed as fluently as the right one. That is the substitution this
    # project refuses everywhere else, and it is what this entry closes.
    #
    # Qualified on games like every other per-game average, not left
    # unqualified: measured over 1994-2026, 28 season boards are led by a
    # player with under 20 games and ALL 28 are postseasons, where a short run
    # is the format rather than a fluke - which is exactly the split
    # PER_GAME_MIN_POSTSEASON_GAMES already encodes. At 5 games the postseason
    # board loses the ones that are really small-sample (Kawhi Leonard's 2
    # games leading 2023, Charles Barkley's 4 in 1996 and 1999, Tracy
    # McGrady's 4 in 2001) and keeps the rest. No REGULAR-season board is led
    # from under 20 games in any season on record, so that floor is there for
    # consistency with the other per-game metrics rather than to correct
    # anything measured.
    #
    # No `career`, for the same reason usage and true shooting have none: the
    # career SQL multiplies a per-game column back out by `t.gamesPlayed`
    # (`season_line._career_value_sql`), which is player_season_stats' spelling of
    # that column and does not exist on this table.
    "avg_game_score": LeaderboardMetric(
        table="player_season_advanced_stats",
        column="avg_game_score",
        label="game score",
        extra_columns=("games_played",),
        min_sample_column="games_played",
        default_min_sample=PER_GAME_MIN_GAMES,
        postseason_min_sample=PER_GAME_MIN_POSTSEASON_GAMES,
        requires="warehouse rebuilt with `association data load` after player_box_stats was fetched",
    ),
    # The two shooting percentages qualify on ATTEMPTS, each on its own
    # denominator, not on games. Twenty games let Kai Jones top 2025's true
    # shooting at .804 on 109 shots, with Patrick Baldwin Jr.'s 35 third.
    #
    # Both floors were calibrated against StatMuse's published 2025 and 2026
    # top 15s, whose rules are 725 points (TS%) and 300 made field goals (eFG%)
    # per 82 games:
    # - 550 true-shooting attempts reproduces 2026's TS% list exactly, and
    #   2025's but for rank 15, where Okongwu's .6341 and SGA's .6338 swap - the
    #   725-point rule makes the same swap on these numbers. Anything from 520 to
    #   576 does the same; 550 is the middle of that, not a measured optimum.
    # - 480 field-goal attempts puts every published eFG% top-12 player on the
    #   board in both seasons. The band is 475-491, and its top is 2026's
    #   leader, Rudy Gobert, at 491 - a round 500 drops the league leader. What
    #   still differs is the rule and not noise: 3-point shooters with the
    #   attempts but under 300 makes (2026's Sam Merrill and Isaiah Joe, 7th
    #   and 8th here, and AJ Green), who push published ranks 13-15 out.
    # Not the made-shot rules themselves, because a made-shot minimum leans on
    # the thing it ranks: a better shooter qualifies on fewer attempts.
    #
    # The postseason floors are the same per-game rate over 10 games rather
    # than 82. No published postseason list is qualified at all (StatMuse's
    # 2025 leader shot 150% on two attempts), so those are scaled, not
    # calibrated, and stay flat constants - a postseason's length is not "the
    # schedule" the way a regular season's is.
    #
    # The season floors ARE scaled to the schedule (`scales_with_schedule`),
    # because 550/480 are calibrated against an 82-game season and nothing
    # else: unscaled, the shortened 2020 and 2021 seasons qualified ~155
    # players against 174-184 in every other measured season, and the 2012
    # lockout season (66 games) qualified 127 - a published rule scales per
    # team game, so this was a stricter qualifier than the one it claimed to
    # be, not a missing one. See `season_line.default_min_sample` for how.
    "ts_pct": LeaderboardMetric(
        table="player_season_advanced_stats",
        column="ts_pct",
        label="true shooting %",
        extra_columns=("games_played", "true_shooting_attempts"),
        min_sample_column="true_shooting_attempts",
        default_min_sample=550,
        postseason_min_sample=67,
        requires="warehouse rebuilt with `association data load` after player_box_stats was fetched",
        scales_with_schedule=True,
    ),
    "efg_pct": LeaderboardMetric(
        table="player_season_advanced_stats",
        column="efg_pct",
        label="effective FG%",
        extra_columns=("games_played", "field_goals_attempted"),
        min_sample_column="field_goals_attempted",
        default_min_sample=480,
        postseason_min_sample=59,
        requires="warehouse rebuilt with `association data load` after player_box_stats was fetched",
        scales_with_schedule=True,
    ),
    # Built by the same helper the newer per-game metrics use, so there is one
    # definition of "a per-game metric" rather than two that can disagree.
    # These five were the two: each carried min_sample_column with no floor to
    # apply to it, which reads as deliberate and ranked every board
    # unqualified. Danny Fortson's 6 games led 2001 rebounding at 16.3 (it was
    # Dikembe Mutombo) and Kawhi Leonard's 2 led 2023 playoff scoring.
    "avg_points": _per_game("avgPoints", "points", "points per game"),
    "avg_rebounds": _per_game("avgRebounds", "totalRebounds", "rebounds per game"),
    "avg_assists": _per_game("avgAssists", "assists", "assists per game"),
    "avg_steals": _per_game("avgSteals", "steals", "steals per game"),
    "avg_blocks": _per_game("avgBlocks", "blocks", "blocks per game"),
    # ESPN precomputes these as a season COUNT of such games, so "most
    # triple-doubles" is a leaderboard, not a per-game threshold recount. A
    # double-double is >=10 in TWO of {points, rebounds, assists, steals,
    # blocks} in one game, a triple-double >=10 in THREE - settled, and
    # already applied upstream in these columns.
    #
    # No games floor, unlike the averages above, because a count is
    # self-limiting: nobody records more triple-doubles than he plays games.
    # Measured over 1994-2026, no double-double board and no season-total
    # board was ever led from under these floors, and the two triple-double
    # boards that were are right - Kevin Garnett's 2 in the 2000 playoffs beat
    # everybody else's 1. A floor here would delete a true answer rather than
    # correct a wrong one.
    "double_doubles": LeaderboardMetric(
        table="player_season_stats", column="doubleDouble", label="double-doubles", dedup_traded=True, min_sample_column="gamesPlayed", career=CareerAggregate(numerator="doubleDouble")
    ),
    "triple_doubles": LeaderboardMetric(
        table="player_season_stats", column="tripleDouble", label="triple-doubles", dedup_traded=True, min_sample_column="gamesPlayed", career=CareerAggregate(numerator="tripleDouble")
    ),
    "netpoints_total": LeaderboardMetric(
        table="net_points_player",
        column="overall",
        label="NetPoints (season total)",
        season_type_column="net_points_season_type",
        season_type_is_string=True,
    ),
    "netpoints_offense": LeaderboardMetric(
        table="net_points_player",
        column="offense",
        label="offensive NetPoints (season total)",
        season_type_column="net_points_season_type",
        season_type_is_string=True,
    ),
    "netpoints_defense": LeaderboardMetric(
        table="net_points_player",
        column="defense",
        label="defensive NetPoints (season total)",
        season_type_column="net_points_season_type",
        season_type_is_string=True,
    ),
    "netpoints_per_100": LeaderboardMetric(
        table="net_points_player",
        column="overall_per_100_poss",
        label="NetPoints per 100 possessions",
        season_type_column="net_points_season_type",
        season_type_is_string=True,
        extra_columns=("total_minutes",),
        min_sample_column="total_minutes",
        default_min_sample=500,
    ),
    "netpoints_offense_per_100": LeaderboardMetric(
        table="net_points_player",
        column="offense_per_100_poss",
        label="offensive NetPoints per 100 possessions",
        season_type_column="net_points_season_type",
        season_type_is_string=True,
        extra_columns=("total_minutes",),
        min_sample_column="total_minutes",
        default_min_sample=500,
    ),
    "netpoints_defense_per_100": LeaderboardMetric(
        table="net_points_player",
        column="defense_per_100_poss",
        label="defensive NetPoints per 100 possessions",
        season_type_column="net_points_season_type",
        season_type_is_string=True,
        extra_columns=("total_minutes",),
        min_sample_column="total_minutes",
        default_min_sample=500,
    ),
}

CORE_METRIC_NAMES = frozenset(LEADERBOARD_METRICS)

# net_points_player_fingerprint's 22 shot/play-type categories x 3 sides
# (offense/defense/total) = 66 more metrics, generated from the same category
# list parse.py uses to build the columns in the first place - one source of
# truth for both. The table has no season_type column at all (has_season_type
# =False), unlike every other metric above. No default_min_sample: these are
# season CUMULATIVE totals in the same units as netpoints_total/offense/
# defense above, not a rate - same reasoning, no floor needed by default, but
# `minutes` is still exposed as min_sample_column for a question that gives
# its own minimum. Kept out of CORE_METRIC_NAMES (tracked separately as
# FINGERPRINT_METRIC_NAMES) so prompt.py can describe this whole group by its
# <category>_<side>_net_pts naming pattern instead of spelling out all 66
# names in prose - the tool's JSON schema enum still lists every one.
for _our_prefix in FINGERPRINT_CATEGORIES.values():
    for _side, _side_label in FINGERPRINT_SIDE_LABELS.items():
        _metric_name = f"{_our_prefix}_{_side}_net_pts"
        LEADERBOARD_METRICS[_metric_name] = LeaderboardMetric(
            table="net_points_player_fingerprint",
            column=_metric_name,
            label=f"{_our_prefix.replace('_', ' ')} NetPoints ({_side_label})",
            has_season_type=False,
            min_sample_column="minutes",
        )

FINGERPRINT_METRIC_NAMES = frozenset(LEADERBOARD_METRICS) - CORE_METRIC_NAMES


def _season_total(column: str, label: str) -> LeaderboardMetric:
    # No qualifier: a season total needs volume to rank at all.
    return LeaderboardMetric(table="player_season_stats", column=column, label=label, dedup_traded=True, min_sample_column="gamesPlayed", career=CareerAggregate(numerator=column))


def _percentage(column: str, made: str, attempted: str, label: str, qualifiers: tuple[int, int, int, int], *, scales_with_schedule: bool = False) -> LeaderboardMetric:
    """A shooting percentage, qualified on ATTEMPTS.

    ``qualifiers`` is (season, postseason, career, postseason career), and each
    set comes from one per-game attempt rate scaled to 82, 10, 400 and 50 games
    - so the four agree with each other rather than being four guesses. On
    attempts rather than the league's own made-shot minimums because a
    made-shot minimum lets a poor shooter qualify on volume that a better one
    with the same attempts does not: the qualifier leans on the thing it
    ranks. Measured on 2025-26, the season values still name the same three
    leaders the made-shot rule does (Gobert, Kennard, Cam Spencer).

    ``scales_with_schedule`` carries through to the metric the same way it does
    for ``ts_pct``/``efg_pct`` - see ``LeaderboardMetric.scales_with_schedule``.
    All three set it: ``fg_pct`` with the floors ISSUES.md #13 measured, and
    ``three_pt_pct`` and ``ft_pct`` since #104 measured them the same way.
    """
    season, postseason, career, postseason_career = qualifiers
    return LeaderboardMetric(
        table="player_season_stats",
        column=column,
        label=label,
        dedup_traded=True,
        extra_columns=(made, attempted),
        min_sample_column=attempted,
        default_min_sample=season,
        postseason_min_sample=postseason,
        ratio=(made, attempted),
        career=CareerAggregate(numerator=made, denominator=attempted, min_sample=career, postseason_min_sample=postseason_career),
        scales_with_schedule=scales_with_schedule,
    )


# The box-score stats as ranking metrics. Kept out of CORE_METRIC_NAMES,
# because the core set is what an unknown metric's error lists.
_BOX_SCORE_METRICS: dict[str, LeaderboardMetric] = {
    "total_points": _season_total("points", "total points"),
    "total_rebounds": _season_total("totalRebounds", "total rebounds"),
    "total_assists": _season_total("assists", "total assists"),
    "total_steals": _season_total("steals", "total steals"),
    "total_blocks": _season_total("blocks", "total blocks"),
    "total_three_pointers_made": _season_total("threePointFieldGoalsMade", "3-pointers made"),
    "total_field_goals_made": _season_total("fieldGoalsMade", "field goals made"),
    "total_free_throws_made": _season_total("freeThrowsMade", "free throws made"),
    "total_turnovers": _season_total("turnovers", "total turnovers"),
    "avg_three_pointers_made": _per_game("avgThreePointFieldGoalsMade", "threePointFieldGoalsMade", "3-pointers made per game"),
    "avg_turnovers": _per_game("avgTurnovers", "turnovers", "turnovers per game"),
    "avg_minutes": _per_game("avgMinutes", None, "minutes per game"),
    "avg_fouls": _per_game("avgFouls", "fouls", "fouls per game"),
    # About 6, 2.5 and 1.5 attempts a game, over 82 / 10 / 400 / 50 games,
    # rounded. fg_pct's 480 is eFG%'s floor, and the attempts floor that best
    # matches the league's own 300-made rule (ISSUES.md #12, measured
    # on 2019 and 2022-2026: a 400-attempt floor put 4, 5, 2, 1, 5
    # and 4 players into the top 15 that the rule leaves out, 480 put 2, 1, 0,
    # 0, 2 and 1, and 500 or 550 more again). All five scale to the schedule.
    "fg_pct": _percentage("fieldGoalPct", "fieldGoalsMade", "fieldGoalsAttempted", "field-goal percentage", (480, 59, 2400, 300), scales_with_schedule=True),
    # Scaled to the schedule like the three floors #13 measured, on the same
    # measurement (ISSUES.md #104): at the flat floors 2020 and
    # 2021 qualified 149 and 161 for 3-point percentage against 163-197 in
    # every full season from 2019 on, and 128 and 129 for free-throw
    # percentage against 146-166; scaled (176 and 110 attempts) they
    # qualify 164/177 and 153/153. The 66-game 2012 season qualified 67 and
    # 125 flat against its neighbours' 102-105 and 169-178; scaled (161 and
    # 101) it qualifies 89 and 171.
    "three_pt_pct": _percentage("threePointFieldGoalPct", "threePointFieldGoalsMade", "threePointFieldGoalsAttempted", "3-point percentage", (200, 25, 1000, 125), scales_with_schedule=True),
    "ft_pct": _percentage("freeThrowPct", "freeThrowsMade", "freeThrowsAttempted", "free-throw percentage", (125, 15, 600, 75), scales_with_schedule=True),
}
LEADERBOARD_METRICS.update(_BOX_SCORE_METRICS)

BOX_SCORE_METRIC_NAMES = frozenset(_BOX_SCORE_METRICS)
"""Season totals, per-game rates and shooting percentages from
``player_season_stats``, beyond the core set.

Rankable exactly like the core metrics, but not in the core set an unknown
metric's error lists - see the note above ``_BOX_SCORE_METRICS``.

.. versionadded:: 2.1.0
"""


QUALIFIER_UNITS: dict[str, tuple[str, str | None]] = {
    "gamesPlayed": ("games", None),
    "games_played": ("games", None),
    "minutes": ("minutes", None),
    "total_minutes": ("minutes", None),
    "fieldGoalsAttempted": ("attempts", "fg"),
    "field_goals_attempted": ("attempts", "fg"),
    "threePointFieldGoalsAttempted": ("attempts", "3pt"),
    "freeThrowsAttempted": ("attempts", "ft"),
    "true_shooting_attempts": ("attempts", "ts"),
}
"""What each metric's qualifying column (``min_sample_column``) counts: the
unit and, for attempts, which kind - what a qualifier the question states
(``reading.Minimum``) is matched against (:func:`qualifies_by`).

.. versionadded:: 6.0.0
"""


def qualifies_by(metric: str, unit: str, of: str | None) -> bool:
    """Whether the season-line ranking by ``metric`` qualifies its players
    by ``unit`` (``"games"``, ``"attempts"``) - and, for attempts of a kind
    the question named (``of``: "fg", "3pt", "ft", "ts"), by that kind - so
    a stated minimum in that unit is one it applies as asked ("minimum 100
    games played" on a per-game ranking, "with at least 1000 fg attempted"
    on field-goal percentage). ``False`` for a metric with no qualifying
    column, or one in another unit: the game-level ranking qualifies by
    games, and a floor no ranking applies is refused by name.

    .. versionadded:: 6.0.0
    """
    spec = LEADERBOARD_METRICS.get(metric)
    if spec is None or spec.min_sample_column is None:
        return False
    counted = QUALIFIER_UNITS.get(spec.min_sample_column)
    if counted is None or counted[0] != unit:
        return False
    return of is None or counted[1] == of
