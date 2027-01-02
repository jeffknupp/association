"""Usage rate: the share of his team's possessions a player ended while he
was on the floor, as the one SQL definition both sides read.

The warehouse's advanced-stat views (:mod:`association.fetch.advanced_stats`)
compute it per game and per season; a ranking of one team's players
(:mod:`association.query.season_line`) computes it over his games for that
team, which a season's row cannot give for a player traded in it.

.. versionadded:: 7.0.0
"""

from __future__ import annotations

TEAM_TOTALS_CTE = """
    team_totals AS (
        SELECT event_id, season, team_id,
               SUM(minutes) AS team_minutes,
               SUM(fieldGoalsAttempted) AS team_fga,
               SUM(freeThrowsAttempted) AS team_fta,
               SUM(turnovers) AS team_tov
        FROM player_box_stats
        -- season too: the phantom 1993 season shares its event ids with 1994
        -- (see nba/coverage.py), and grouping on event_id alone summed both copies.
        GROUP BY event_id, season, team_id
    )
"""
"""Each team's totals in each game, by event, season and team: a CTE named
``team_totals``. Every team's player-minutes sum to exactly 5x the game's
minutes (five players on court at all times), so they are summed from
``player_box_stats`` itself, with no join to ``team_box_stats`` (or its
differently-shaped column names).

.. versionadded:: 7.0.0
"""

USAGE_OVER_GAMES_SQL = """CAST(100.0 * SUM((pbs.fieldGoalsAttempted + 0.44 * pbs.freeThrowsAttempted + pbs.turnovers) * (tt.team_minutes / 5.0))
                / NULLIF(SUM(pbs.minutes * (tt.team_fga + 0.44 * tt.team_fta + tt.team_tov)), 0) AS DOUBLE)"""
"""A player's usage rate over a group of his games: summed then divided,
never averaged game to game. Read over ``player_box_stats pbs`` joined to
:data:`TEAM_TOTALS_CTE` as ``tt`` on the event, the season and the team.

.. versionadded:: 7.0.0
"""
