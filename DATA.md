# What the source does

A catalog of the data faults and limits on **ESPN's side**. Each entry is a
fact about what the source serves, with the evidence for it.

**This file and `ISSUES.md` are two halves of one finding, and they are not
interchangeable.**

- **`DATA.md` is what the source does.** Wrong values, missing games, odd
  labeling, where each table's history starts, conventions that mislead. Facts
  about ESPN, each with evidence.
- **`ISSUES.md` is what we do about it.** The fix, the workaround, the caveat.
  Entries there link back to the `DATA.md` section they come from.
- **A `DATA.md` entry is not a task.** It gets no GitHub issue and nothing
  closes it, because nothing we write changes what the source serves. The
  actionable half lives in `ISSUES.md`. An entry here whose "Tracked in" reads
  "no action needed" is finished as it is.

Why the split is worth the trouble: almost every entry below was first written
as a bug in our own code. Reading a fault as ours costs a refetch that cannot
work, and the strongest evidence that a fault is ESPN's is a fresh pull that
reproduces it. **On 2026-09-11 a full 1988-2026 pull with current code was made
into a separate warehouse and compared table by table against the existing one
(`out_old_vs_new/report.md`): 18 of 23 objects were byte-identical, including
`games`, `plays`, `shot_chart`, `player_box_stats`, `team_box_stats`,
`standings` and every per-game NetPoints table.** Where an entry below says a
refetch does not fix it, that comparison is why.

Numbers here were measured read-only against
`/home/jeff/code/association/nba.duckdb` on 2026-09-11, and re-verified the
same day for this file. Where a re-measurement disagreed with what was
previously recorded, the entry says so.

Entry format, and it leads with what ESPN does rather than with our code:

```
### Short title
- **What ESPN does:** one or two sentences
- **Evidence:** numbers, seasons, example ids
- **Does a refetch fix it?** yes / no, proven by the 2026-09-11 fresh pull / untested
- **How we handle it:** what the code does today, or "nothing yet"
- **Tracked in:** ISSUES.md entry title + GitHub issue number, or "no action needed"
```

Groups are ordered by how many answers they touch, and entries within a group
likewise.

---

## Missing data

### Every Chicago and New Orleans game from 2013 to 2018 has an empty box score

- **What ESPN does:** serves a box score in which every player on both teams is
  listed as having played with NULL minutes and every stat zero, and the team
  line all NULL. It is not scattered games: it is two franchises for six
  straight seasons, playoffs included.
- **Evidence:** 978 regular-season events and 47 postseason events. Per season
  the empty share of regular-season team-games is 332 (13.51%), 326 (13.25%),
  324 (13.17%), 322 (13.09%), 326 (13.25%) and 326 (13.25%) for 2013-2018, and
  exactly 0 in 2011, 2012, 2019 and 2020. New Orleans owns 492 of the empty
  team-games (82 of 82 in each of the six seasons) and Chicago 491 (81 in
  2016); every other team's 35-37 are its games against those two, but for seven
  games involving neither (re-measured 2026-10-15 from the feed sample's key:
  400278127 MIA-OKC 2012-12-25, 400278386/387/388 on 2013-01-29 and -30,
  400489088 CHA-IND 2013-11-27, 400900132 ATL-NY 2017-01-29, 400975285
  BOS-BKN 2017-12-31; every player row NULL minutes and 0 points, rebuilt
  from the plays like the rest). All 978 are
  empty on *both* sides — there are no half-empty games in this range.
  Box-score points come to 86.5-87.3% of ESPN's own season totals across the
  six seasons (86.95, 87.31, 86.94, 86.81, 86.92, 86.45). The plays and shots
  for those games survived, and `player_season_stats` and `team_season_stats`
  are unaffected.
- **Does a refetch fix it?** **No, proven by the 2026-09-11 fresh pull.**
  `player_box_stats` and `team_box_stats` came back byte-identical, 1,100,170
  and 86,988 rows with zero differences. ESPN still serves the zeroed lines.
- **Is it anywhere else on ESPN? No — four independent sources probed live on
  2026-09-14, and none has it.**
  - The **game summary** (what the pull reads) serves the zeros.
  - The **CDN box score**, `cdn.espn.com/core/nba/boxscore?xhr=1&gameId=...`, a
    different host and a different path, serves the *same* zeros. So the zeros
    are ESPN's, not an artifact of how `fetch/parse.py` reads the summary.
  - The **core API** exposes no per-athlete, per-game statistics at all.
    `events/{id}/competitions/{id}/competitors/{team}/roster` returns each
    player with `starter`, `didNotPlay` and `reason` but no statistics
    reference, and `.../roster/{athlete}/statistics` is a 404.
  - The **athlete gamelog**
    (`WEB_V3/athletes/{id}/gamelog?season=`) does not serve them empty — it
    **omits the games entirely**.
- **The gap follows the franchise, not the season or the player**, which the
  gamelog shows cleanly. Regular-season events it returns, 2013 through 2018:
  Anthony Davis (New Orleans throughout) 0, 1, 0, 1, 1, 1; **Derrick Rose 0, 0,
  0, 1, 61, 25**; **Aaron Brooks 51, 65, 0, 1, 60, 26**. Rose's and Brooks's
  zero years are exactly their Chicago years, and both have full gamelogs for
  the seasons they played elsewhere. LeBron James, on neither team, reads 70,
  73, 64, 71, 70, 77. Where our box scores are good the gamelog agrees with
  them to within a game, so it is a sound source that simply lacks this data
  too.
- **How we handle it:** `_empty_box_scores` (`query/templates/players.py`) counts the
  games a per-game answer could not see and says so; the caveat gives a count,
  not "every Bulls and Pelicans game". Since 2026-09-14 `single_game_high` also
  refuses to read these lines at all, because a stat column on them is `0`
  rather than NULL and the maximum over a wholly empty season was one of those
  zeros.
- **It costs a league-wide shooting board its qualifiers, and not only the two
  rosters'.** `player_season_advanced_stats` sums its attempts out of these box
  scores, so a player is short every game he played against Chicago or New
  Orleans as well as every game he played for them. Measured 2026-09-17 against
  ESPN's own season totals at the 550-attempt qualifying floor: **21, 26, 33,
  22, 27 and 24 players a season clear it there and fall under it in the
  advanced table** (2013-2018), 153 player-seasons in all - of which 70 are
  Bulls and Pelicans and **83 are on the other 28 teams**, each having lost the
  4-7 games he played against them. The 2015 TS% board omits Tyson Chandler,
  who is second by ESPN's own line (.6970 against Kyle Korver's .6987 - the
  leader is right, the runner-up is absent). Those seasons are declared
  `partial` on that table so the board says who is not in it. The rebuilt box
  is deliberately NOT used to fill the gap: a rebuilt season total is exact
  about half the time and biased low, and no attempt column was ever measured
  against ESPN's.
- **Tracked in:** ISSUES.md, "Nearly every Bulls and Pelicans box score from
  2013 to 2018 is zeros" (#1).

### ESPN files one player under two athlete ids in the same box score

- **What ESPN does:** lists the same person twice in one team's box score,
  under two different `athlete_id`s, sometimes with identical stat lines,
  sometimes with one side a fabricated all-zero blank.
- **Evidence (2026-09-15, re-measured and extended 2026-09-17):** grouping
  `player_box_stats` by `(event_id, team_id, display_name)` and counting
  distinct `athlete_id` finds **8 players, 69 team-games** - four more players
  than first recorded, each a single 2019 game:
  - **Isaiah Canaan** (`2490589`, `4412182`) in 20 Phoenix and Minnesota
    team-games in 2019, with identical lines in 18 of them.
  - **Corey Brewer** (`3191`, `4415554`) in 8 of 8 in 2019.
  - **Daryl Macon** (`4066243`, `4610145`) in 3 of 4 in 2020.
  - **Ken Johnson** 2003 (`1008`, `1972`, 33 games).
  - **Tahjere McCall**, **John Jenkins**, **Mitchell Creek** and **Henry
    Ellenson**, one 2019 game each.
  - Classifying what each side of the pair holds (real minutes and stats, an
    explicit `did_not_play` blank with every stat NULL, or an all-zero row with
    no minutes and `did_not_play = false` - a shape ESPN never uses for a
    player who was actually benched) accounts for all 69 with nothing left
    over: **29 are both sides real and IDENTICAL** (18 of Canaan's 20, all 8 of
    Brewer's, 3 of Macon's 4), **21 are one real side beside the fabricated
    zero** (the four single-game players among them), and **17 are both sides
    blank** (all Ken Johnson - one flagged `did_not_play`, the other the same
    fabricated zero). The losing id never once carries a real appearance
    anywhere in its own history, shared game or not - Ken Johnson's `1008` has
    34 total rows and zero with minutes.
  - The team box is not affected: its derived points (2·FGM + 3PM + FTM) equal
    the final score in every row of 2019, 2021 and 2026. The player sums
    overshoot in 23 team-games in 2019 — 15 Phoenix, 7 Philadelphia — which is
    most of the disagreement recorded under "Team box scores disagree slightly
    with player-box sums".
  - `player_season_stats` (ESPN's separate career endpoint) is NOT split the
    same way - checked for all 8 players, it uses only the established id,
    never the fabricated one. The splitting is confined to the box scores and
    anything built from them.
  - It crosses tables: `net_points_player` keys off ESPN's `dot_com_id`
    (`3059316` for Wayne Selden 2022) while the box scores and the name-matched
    fingerprint use the other id, so 8 `net_points_player_fingerprint` rows have
    no `net_points_player` row of the same id and season, and a join drops them.
    Wayne Selden himself is a DIFFERENT shape from the 8 above: his two ids
    (`3059316` 2017-2019, `4895499` 2022) never share a game, so this entry's
    detection rule does not - and should not - touch him; see ISSUES.md #21.
- **Does a refetch fix it?** Not tested. The ids come back the way ESPN serves
  them, and both are real athlete records on its side.
- **How we handle it:** merged at load time into `player_box_stats_deduped`,
  wired into `player_game_log` - see ISSUES.md for what still reads the raw,
  unmerged table.
- **Tracked in:** ISSUES.md, "ESPN files one player under two athlete ids in the
  same box score" (#87).

### Vancouver 1996 is an empty TEAM box, not an empty player box

- **What ESPN does:** serves an all-NULL `team_box_stats` row for every
  Vancouver game in 1995-96, while serving that season's **player** box scores
  normally. This is a different fault from the Chicago and New Orleans entry
  above, where both tables are empty, and it was recorded here as the same one
  until 2026-09-14.
- **Evidence (re-measured on BOTH tables, 2026-09-14):**
  - `team_box_stats`: 82 of 82 Vancouver rows are all-NULL. The original entry
    was right about this half, and it was measured on this table alone.
  - `player_box_stats`: 936 rows across 78 of the 82 games, 12 rows a game —
    the league-normal roster size that season, since 2,189 of 1996's
    team-games have exactly 12 — and only 151 of the 936 rows lack minutes.
    **The player box is real.** For contrast, Chicago and New Orleans across
    2013-2018 have *zero* player rows with minutes.
  - Vancouver's box points total 7,030 against ESPN's own season table's 7,362.
    That gap is the 4 games absent from `player_box_stats` entirely, not a
    zeroed season.
  - Only **5** of 1,189 games in 1996 have no player box rows at all: 160127072,
    160207100, 160324082, 160329100 and 160405003. That is the "5 in 1996"
    figure this entry was written to overturn, and it was correct.
- **The Chicago pair was wrong, and is removed (2026-09-15).** Chicago 2000's
  82 all-NULL rows and 1999's 50 sit on **zero** `real_games` events: they are
  the 0-0 `T17:00Z` placeholder rows catalogued below, which `real_games`
  already drops. Chicago's real games carry normal team rows (80 in 2000, 50 in
  1999). Those seasons are not this fault.
- **Vancouver's opponents are hit too**, which had never been recorded: in 41
  of its 82 games the *opponent's* team row is all-NULL as well, and 37 of those
  sit beside real player rows, spread over 25 teams at 1-2 games each.
  League-wide, 115 all-NULL team rows on real 1996 games have real player rows
  beside them; with one 2000 game (`191102003`, ORL@NO) that makes the 117 the
  comment at `fetch/repairs/team_box_repair.py:108` counts.
- **Does a refetch fix it?** **No, proven by the 2026-09-11 fresh pull**, which
  reproduced `team_box_stats` exactly.
- **How we handle it (fixed and backfilled 2026-09-17):**
  `fetch/repairs/team_box_repair.py` rebuilds an all-NULL team row from its
  game's real player rows, for every column a player sum proves exactly -
  field goals, three-pointers, free throws and their percentages, assists,
  steals, blocks, fouls, individual turnovers, and the offensive/defensive
  rebound split. Measured exact (100%) against all 2,387 surviving 1996
  regular-season team rows and all 2,472 surviving 2000 ones.
  `totalRebounds` is left NULL on a rebuilt row: it runs 8.80 a game above the
  player oreb+dreb sum on those same rows (see "The team `totalRebounds`
  column stops including team rebounds in 2022", below) and matches it in
  only 1 of 2,387, so there is nothing to rebuild it from - and nothing
  user-facing reads it any more: `_TEAM_LINE` and `_team_games` read
  `offensiveRebounds + defensiveRebounds`, which the rebuild fills (see "The
  team `totalRebounds` column stops including team rebounds in 2022", below).
  The two remaining `totalRebounds` reads are on `player_season_stats`, where
  a player's rebounds carry no team bucket.
- **Confirmed against the rebuilt warehouse, 2026-09-17:** the 117 rows are
  now zero, the row count is conserved at 87,008, Vancouver holds 78 of its 82
  team rows populated (the other 4 being the games with no player rows at all,
  the same 4 counted above), and 1996's league means read normally - 80.19
  field goals attempted, 22.68 assists, 41.26 offensive plus defensive
  rebounds a game. `_empty_box_scores` still does not catch these rows (it
  tests player minutes, which are present here), which is now moot: the
  columns carry real values instead of a silent NULL.
- **Tracked in:** nothing open. Fixed in code and in the warehouse; the fault
  above is ESPN's and permanent, so this entry stays as the record of it.

### Team season NetPoints: the bucket's file is stale, the site's endpoint is not

- **What ESPN does:** the bucket file `net-pts/team_nba.json` holds ONE
  season and is rebuilt when ESPN gets to it: last modified 2026-05-04 and
  still 2025-26 on 2026-12-14, with the player files beside it modified that
  day. The site's team page (`espnanalytics.com/nba-teams`) does not read it:
  it asks its own server, `espnanalytics.com/api/team-data?league=nba&season=<start
  year>`, which returns the same four blocks (`team4f`, `team_stats`,
  `plyr_stats`, an empty `bpi_stats`), live (cached five minutes), for each
  season from 2019 (2019-20) to the current one; 2018 answers 400.
- **Evidence:** every request of the page traced in Chromium, 2026-12-14.
  `season=2025` from the endpoint against the bucket file: the same 90 rows,
  every component equal but the free-throw one (within 0.01).
- **`Total` is ESPN's own figure, not a sum.** Over the seven finished
  seasons a side's `Total` is not the sum of its seven components (Offense
  and Defense sit 0.5 to 1.0 from that sum on average, 1.5 at most; the
  Total side within 0.8) and not the five half-court ones; on the Total side
  it is the scoring margin within 0.1 to 0.34 a season, and Offense plus
  Defense is the Total side within 0.04. For the season in progress the
  endpoint serves `Total` null (all 90 rows of 2026-27), and the page shows
  the seven components added up, a figure no finished season's `Total`
  equals.
- **The season components are not the per-game table's.** A team's season
  `fg2` against the average of its games' `net_pts_2pt` differs by up to 5
  points a game (4 to 5 every season, 2020-2027); the page heads the season
  columns "Half-Court" and "Other" (fast break, putback), so the season
  twos are presumably the half-court ones. Not verified.
- **Does a refetch fix it?** The endpoint is the fix.
- **How we handle it:** the pipeline reads the endpoint, one request per
  season (`Pipeline._fetch_net_points_team`), and stores `total` as served,
  null for the season in progress. Nothing on the query side reads
  `net_points_team` yet.
- **The response's other two blocks are tables too** (2026-12-14), neither
  naming its season, so each row takes the season the request asked for.
  Nothing on the query side reads either yet.
  - `team_stats` is `net_points_team_rates`, a row per team: 240 rows,
    2020-2027, 30 teams a season, no null. Against the box scores of the
    2025-26 regular season: `effective_fg_pct` is the percentage (within 0.1
    of 100 x (FGM + 0.5 x 3PM) / FGA) and `free_throw_rate` is free throws
    MADE per field goal attempt (within 0.0012; attempts per attempt is 0.08
    off). `games` is within one of the regular season's. `assist_rate` and
    `turnover_rate` are per something the source does not state: neither is
    per estimated possession (0.03 to 0.04 off) and the assist rate is not
    per made field goal. `rebound_rate` beside the offensive and defensive
    rates is unidentified. Not verified further.
  - `plyr_stats` is `net_points_player_components`, a row per player per
    season (never two for a traded player; the team is one of his): 4,431
    rows, 2020-2027. Every NetPoints figure is per GAME, and
    `offense_net_pts + defense_net_pts = total_net_pts` on every row.
    Against `net_points_player_fingerprint` for 2025-26 (554 players in
    both, games equal on all): offense per game equals the fingerprint's
    `total_o_net_pts / games` on 339, `two_pt_net_pts` and
    `three_pt_net_pts` are the fingerprint's two- and three-point SHOOTING
    offense per game (470 and 479), `turnover_committed_net_pts` its
    offensive turnovers (342); the defense figure equals the fingerprint's
    on none (median 0.10 a game apart), so the two files do not share a
    defensive total. The components do not add up to the total (median 1.4
    a game off). The effective field goal percentage and the free-throw
    rate arrive as numbers for a finished season and as strings for the one
    in progress; both are stored as floats.
  - A player is keyed by NBA.com's id, kept as `nba_com_id`, and resolved
    to ESPN's by display name as the fingerprint's is. 28 of the 4,431 rows
    resolve to nobody (Jaylin Williams and Brandon Williams, each a name two
    players share, are 6 of them) and are kept with a null `athlete_id`.

### NetPoints season files are rewritten in place, past seasons included

- **What:** the season-level NetPoints files are not final for a finished
  season. Read again on 2026-12-15, the player totals and per-100 files and
  the season fingerprints no longer held the figures fetched as 2023-24,
  2024-25 and 2025-26 were played.
- **Evidence:** against the rows on disk, the flat player file differed on
  888 of 897 player-season rows of 2024, 900 of 905 of 2025 and 920 of 921
  of 2026 (a median 1.7 to 2.2 NetPoints over the season, more than 5 on
  721 rows, at most 52.1), and on none of 2019-2023 or 2027; the season
  fingerprint differed for every matched player of 2024, 2025 and 2026 and
  none before. The bucket's own headers: all nine fingerprint files last
  modified 2026-10-21 within twenty seconds of each other (2026-27's on
  2026-11-13, a month stale on 2026-12-15); the two flat player files
  modified daily.
- **How to tell without downloading:** both buckets answer a header-only
  request and a conditional one (`If-None-Match` with the `ETag` held: 304
  and no body). The per-game bucket's 3,882 objects were asked in 14
  seconds; it refuses a listing. Their last-modified times: every per-game
  file of 2018-19 to 2022-23 in October 2025, nearly every one of 2023-24
  to 2025-26 in October 2026, and of 2026-27's 56 dates, 34 within four
  days of the games and the rest up to 41 days after. A date's two objects
  were modified within a minute of each other on all 1,700 dates holding
  both. ESPN Analytics' team endpoint (`api/team-data`) serves no `ETag`
  and answers a header-only request 404.
- **How we handle it:** every NetPoints file is asked for on every pull by
  the version held of it (`AGENTS.md`, "Working on the fetch path"), and
  the team endpoint asked outright; a table is rewritten only where its
  rows changed. Run on 2026-12-15 over 2019-2027: the three seasons above
  rewritten, every other table unchanged, and a second pull downloaded and
  wrote nothing.

### Per-game NetPoints: ESPN rewrites a date's file after it is published

- **What:** a date's daily file is not final. Read again on 2026-12-14, the
  files of 2024-25 and part of 2023-24 no longer hold the team figures
  fetched when those seasons were played, and twelve 2025-26 games the
  first fetch did not find are in their dates' files now.
- **Evidence:** the file's `four_factors` block (a team's offense by action
  type, `net_points_team_game_fingerprint`, fetched whole on 2026-12-14)
  against its `team_box` block as stored (`net_points_team_game`, fetched
  as each season was pulled), the two-point NetPoints of 21,104 team-games
  in both: equal on every row of 2019-2023, 2026 and 2027; different on 322
  of 2,626 in 2024 (by up to 1.8) and on 2,629 of 2,630 in 2025 (up to
  1.9). In today's file the two blocks agree exactly (2023-10-24 and
  2024-10-23 read: Lakers 2.3565 in both, 1.2657 stored; Toronto -4.3637
  in both, -3.6678 stored). The twelve games: 2025-11-05's file holds
  Sacramento and Golden State in all three blocks, and the new table holds
  all 1,316 games of 2025-26 where the stored box tables hold 1,304.
- **Does a refetch fix it?** Yes, for as long as ESPN leaves the file alone.
  Every date was asked again on 2026-12-15 (1,940 dates, both objects);
  since then every pull asks for each by the version held (the entry above).
  After it: every game since 2018-19 has rows in all four per-game tables
  (2025-26: 1,316 of 1,316), and the file's two team blocks agree on all
  21,150 team-games. What moved against the rows fetched as the seasons
  were played: every team-game of 2024-25 and 2,357 of 2,626 in 2023-24;
  27,130 of 27,248 player-games in 2023-24, 27,040 of 27,078 in 2024-25 and
  28,451 of 28,587 in 2025-26 (a median 0.34 to 0.42 NetPoints, more than a
  point on 9,537), none before 2023-24. A handful of 2025-26 player rows
  served as zeros were filled in (Shai Gilgeous-Alexander's 17.2 in game
  401810480).
- **The rewritten files spell names as ESPN does** ("Nikola Jokić", "Jimmy
  Butler III", "Bub Carrington", "Alex Sarr") where the first versions did
  not, which resolves the nickname and short-name rows by itself. A name
  two players of `players` share is settled per game by who is in that
  game's box score (`Pipeline._resolve_by_game`). Unresolved player-game
  rows: 711 before the refetch, 197 after (Omari Spellman 95, Nene 49,
  Nathan Mensah 25, Cam Reynolds 24, Cameron McGriff 3, Ernest Udeh Jr. 1).
- **The block itself:** a row per team per game per action type (two,
  three, free throw, turnover, rebound, and the dead-ball types - period,
  timeout, stoppage, jump ball, violation - served with zeros): the
  possessions, the scoring possessions, the points produced and the
  NetPoints, all the team's offense. 187,275 rows, 10,564 games, 2019-2027;
  a game's points produced add up to the team's final score on 20,470 of
  21,128 team-games. Nothing on the query side reads it yet.

### ESPN's main API host refuses hosting-provider addresses (since late 2026)

- **What ESPN does:** `site.api.espn.com` (schedules, scoreboards, game
  summaries, standings) and `www.espn.com` answer **403 "Access Denied"**
  from this server (OVH), whatever browser fingerprint the client presents;
  `sports.core.api.espn.com` and `site.web.api.espn.com` answer 200 from
  the same client. The refusal is the CDN's (Akamai), by the requesting
  address.
- **Evidence:** the pull of 2026-12-13 failed on its first request
  (standings); six endpoints on the host refused through the project's
  client; eleven fingerprints (Chrome, Safari, Firefox, Edge) all 403 on the
  scoreboard, the other two hosts 200. The same pull from a residential
  connection the same day fetched all 364 games of 2026-27 with no refusal.
  The last pull from this server that worked was 2026-10-20. Other
  projects report the same from August to December 2026 (GitHub issues on
  ha-teamtracker #398, touch-bar #9 and others), most fixing it by reading
  `site.web.api.espn.com`, the host ESPN's own pages call - and noting that
  each host has been refused at different times.
- **Does a refetch fix it?** Yes, since 2026-12-14, through the other host.
- **How we handle it:** the client sends a request to `site.web.api.espn.com`
  when `site.api.espn.com` answers 403, and every later request of the run
  straight there (`fetch.client.FALLBACK_HOSTS`; one warning in the log).
  Measured 2026-12-14 from this server: the five endpoints the pull reads on
  the main host (teams, a team's schedule, a game's summary, the scoreboard,
  the standings) answer 200 on the other; a pull of 2026-27's regular season
  through it wrote 370 games, and the 364 a residential pull of the day
  before had written through the main host parse to the same rows - every
  play (179,989), shot (81,556) and win-probability row, every game row, and
  the box scores but six rows of one game played the night before the first
  pull (a rebound, a shot attempt, a technical: ESPN's own next-day
  corrections). Should the other host refuse too, the 403 is raised as
  before and the pull runs on a residential connection (`--fetch-only`,
  over a copy of `data/parquet`, synced back, then `association data load`
  here).

### The 2000 and 2001 playoffs stop before the Finals

- **What ESPN does:** its team schedules simply do not list the last rounds of
  those two postseasons, so the games are undiscoverable from the endpoint the
  pull walks. The rows are not wrong; they are absent.
- **Evidence, as first found (2026-09-11), before the recovery below fixed
  2000:** the 2000 postseason held 70 games and ended on 2000-06-01; the 2001
  postseason held 60 and ended on 2001-05-28. Missing from 2000: the whole
  LAL-IND Final (6 games), WCF LAL-POR games 6-7, ECF IND-NY game 6. Missing
  from 2001: the Final (5), ECF MIL-PHI games 5-7, WCF LAL-SA game 4, and 2
  games of MIL-CHA. The Lakers had 15 postseason games in 2000 and 10 in 2001,
  against 23 and 16 really played. Neighboring seasons are intact (1999 ends
  1999-06-26, 2002 ends 2002-06-13, 2003 ends 2003-06-15). **Re-measured
  2026-09-16, after the discovery-pass recovery: `real_games` now holds 75 for
  2000 and 61 for 2001, and the Lakers hold 23 postseason games in 2000 (all of
  them) and 11 in 2001 (still 5 short of 16).**
- **Does a refetch fix it?** **No, proven by the 2026-09-11 fresh pull**, which
  returned the same 70 rows for the 2000 postseason, ending on the same date,
  with `games` matching across all 43,494 rows.
- **How we handle it:** the daily scoreboard is a second, independent list of
  what was played, and it HAS the games the schedules drop - so a postseason
  pull makes a second discovery pass over it once the schedule's games are on
  disk, scanning forward from the latest date stored (`POSTSEASON_SCAN_DAYS`,
  28 days). That recovered all nine missing 2000
  games, including the whole LAL-IND Final. It recovers only ONE of 2001's:
  probed live through the project's own client, 23 days across that
  postseason's conference finals and Final return no events at all, so ESPN
  does not have them anywhere. `coverage.postseason_partial` declares the 2001
  postseason partial so answers say what is missing rather than stating a short
  series as fact.
- **The gap reaches the player tables too, and it is a different sentence.**
  The missing games take their box scores with them: measured 2026-09-17
  against `player_season_stats`, ESPN's own per-player season line - which is
  complete - **40 of the 190 players with a 2001 postseason line hold fewer
  playoff box scores than it gives them, 152 player-games in all**, spread over
  exactly the five affected teams (PHI 8 players / 50 games, LAL 9 / 41, MIL
  9 / 40, CHA 7 / 14, SA 7 / 7). Shaquille O'Neal has 11 box scores against the
  16 games ESPN credits him with. So a count or a single-game high can be low
  where the season line is right, which is what makes the two tables a
  cross-check on each other. `player_box_stats`, `player_game_log` and
  `player_season_advanced_stats` each declare the postseason partial in the
  player's words; `player_season_stats` does not, because it is not short.
- **Tracked in:** ISSUES.md, "The 2000 and 2001 playoffs stop before the
  Finals" (#6).

### The 2000 regular season is short, and the 2000 standings share the gap

- **What ESPN does:** omits 23 real regular-season games from 2000, and its
  *standings* for that season agree with the short game list rather than with
  reality — so the two sources corroborate each other while both being wrong.
- **Evidence:** `games` holds 1,248 rows for the 2000 regular season, of which
  82 are scoreless placeholders (below), leaving 1,166 real games against
  1,189 really played. 18 teams have 80 of their 82, 10 have 81, LAC has all
  82. For all 29 teams the standings' W-L equals the W-L counted from `games`,
  while `team_season_stats` gives every team 82 games: the Lakers are 67-13 in
  both standings and the game tally, against a real 67-15. The 1999 lockout
  season is consistent by the same arithmetic (775 rows less 50 placeholders =
  725 real games, which is 29 teams x 50 / 2).
- **Does a refetch fix it?** **No, proven by the 2026-09-11 fresh pull**
  (`games` and `standings` both reproduced exactly).
- **How we handle it:** `team_metrics` refuses to rate the 2000 regular season
  — points allowed are used only where the game count equals the team's own,
  which fails for 28 of 29 teams there.
- **Tracked in:** ISSUES.md, "Smaller game and box-score gaps, 1994-2003"
  (#14).

### Real postseason games with no box score

- **What ESPN does:** serves an empty box for a scattering of real playoff
  games, including an entire conference finals and two Finals games.
- **Evidence:** the whole 1997 ECF CHI-MIA (`170520014`, `170522014`,
  `170524004`, `170526004`, `170528014`); `150614019`, a 1995 Finals game;
  `160502025` (1996 SAC-SEA); `230503026` (1998 UTAH-HOU). Every pre-1994
  postseason is empty in bulk as well — 62 games in 1988, 72 in 1989, 68 in
  1990, 73 in 1991, 76 in 1992 — which is the box-score floor below, not a
  scattering.
- **Does a refetch fix it? No — tested per event, 2026-09-17.** Every one of
  the 32 games listed here and in the regular-season entry above was probed
  live through the project's own client: **all 32 return a summary carrying a
  `boxscore` object with zero athlete lines.** The probe is not vacuous, which
  is the part worth recording — six control games in the same six seasons
  (1994 `131105001`, 1996 `151103001`, 1997 `161101002`, 1998 `171031002`, 2000
  `191102003`, and 1997 postseason `170424010`) each return 24 athlete lines
  through the identical code path. Two further sources agree: the athlete
  gamelog omits them (Michael Jordan's 1997 log holds 96 events and none of the
  five ECF games), and `plays` has nothing for any of the 32, so a
  play-by-play rebuild is impossible as well - they are all before 2002, which
  is where `plays` starts. The `cdn.espn.com` box score answered HTTP 202 for
  the controls too, so that host proved nothing either way.
- **The team line is empty as well.** All 32 events have `team_box_stats` rows
  - 74 of them, since the 1994 events carry the duplicate rows the phantom
  season produces - and **not one has a non-NULL `fieldGoalsAttempted`**.
- **What it costs, measured against ESPN's own per-player season line:** 1995
  loses one Finals game (Game 4, ORL at HOU) and 12 players are a game short;
  1996 one game (SAC-SEA, 2 May) and 13 players; 1998 one (HOU at UTAH, 3 May)
  and 16 players; **1997 loses all five games of the CHI-MIA conference final,
  leaving 19 players short 84 games between them** - Michael Jordan's 1997
  postseason reads 14 games and 439 points against ESPN's own 19 and 590.
- **How we handle it:** `_empty_box_scores` counts them, and
  `coverage.postseason_partial` now declares 1995-1998 on the box tables so a
  playoff count or single-game high says which games it could not see. The game
  LIST is deliberately not caveated: ESPN lists all eight of these games with
  scores and a winner, so a playoff game count or head-to-head record over them
  is right.
- **Tracked in:** ISSUES.md, "Smaller game and box-score gaps, 1994-2003"
  (#14).

### The career endpoint drops its totals category, unpredictably and in part

- **Re-measured 2026-09-14**, which rewrote this entry. It used to say the
  career endpoint returns the averages category and nothing else for these
  lines, permanently, and that a refetch does not fix it. Both halves were
  wrong; what was right is that 246 season lines carry `avgPoints` beside a
  NULL `points`.
- **What ESPN does:** its per-player career endpoint
  (`WEB_V3/athletes/{id}/stats?seasontype=`) publishes three categories —
  `averages`, `totals`, `miscellaneous` — and **two different things go wrong
  with the last two.**
  - **It sometimes serves the averages category alone.** Not per player and not
    permanently: **53** of the 107 affected files were stored that way (26
    columns instead of 51 — no `points` column at all), and re-requested on
    2026-09-14, **33 of those 53 now come back with all three categories**. The
    other 20 still do not. No file went the other way.
  - **Even a complete answer omits some lines from `totals`.** 62 of the NULL
    rows sit in files that DO have the category. **55 of those 62 scored
    nothing** (`avgPoints` 0 or NULL — a 1-2 game call-up), and the remaining
    **7 are traded players' combined rows**. Seth Curry's 2014 shows both: the
    `averages` category lists team 29, team 5 and the combined row, while
    `totals` lists team 5 alone, dropping his scoreless 1-game stint and the
    combined row with it.
- **Evidence:** 104 regular-season rows across 42 players and 142 postseason
  rows across 65 players have every counting total NULL, over 107
  (athlete, season_type) files. Seth Curry reads `avgPoints` 15.0 beside a NULL
  `points` for 2022, and all 18 of his regular-season rows from 2014 on are
  NULL-totaled. Lou Amundson (2007-2016) and David Wood (1989-1997) recur the
  same way, as do postseason lines for Nazr Mohammed (12 rows), Zach Randolph
  (9), Theo Ratliff (8) and Gabe Vincent (7). Six of the 246 are the all-NULL
  combined rows in the traded-players entry below.
- **Does a refetch fix it? On 2026-09-14, yes for 123 of the 246 rows — and
  that is ESPN changing, not the old measurement being wrong.** Re-requested
  live on 2026-09-14 and parsed with the real parser, the career endpoint
  serves a `totals` category for 87 of the 107 affected files; a 20-player
  sample taken independently the same day split 16 with totals, 4 without.
  **The earlier "no, proven by the 2026-09-11 fresh pull" was sound evidence
  for the day it was taken**, and was re-checked on 2026-09-14 against the
  warehouse that pull actually produced
  (`/home/jeff/association-fresh/nba.duckdb`): it holds `player_season_stats`
  with 29,780 rows and **the same 246 NULLs**, and 22 of its 23 objects match
  the live warehouse row for row. So that pull did fetch these files, and did
  get NULLs back. **The fact to carry forward is that this endpoint answered
  differently on two days three days apart** — a "does a refetch fix it"
  finding about it has a shelf life, and this one expired in three days.
- **A second endpoint has the rest**, found live 2026-09-14:
  `CORE_V2/seasons/{season}/types/{season_type}/athletes/{id}/statistics`
  answers with a real `points` for these lines, back to at least 1989 (David
  Wood 1991 → 432), and 404s only for the six all-NULL combined rows. It is a
  much wider source than the career endpoint — 112 stat names against the 51
  columns stored here, including `PER`, `RPM`, `ORPM`, `DRPM`, `VORP`, `WARP`
  and a whole `avg48*` family.
- **But it has no team dimension.** Keyed by (season, season_type, athlete)
  alone, so a player traded mid-season gets his COMBINED figure back against
  every one of his stint rows: all three of David Wood's 1995-96 stints (21, 4
  and 37 games) answer 208 points. It can fill a whole-season line; it cannot
  split one.
- **How we handle it:** `Pipeline._repair_season_totals` fetches the second
  endpoint for any line the career endpoint left totals-less, and
  `fill_missing_season_totals` matches on games played before using it — one
  row per season, refusing when two tie. 110 requests fill 226 of the 246 rows.
  The 20 left are 14 scoreless one-game stints and the 6 all-NULL combined
  rows.
- **Tracked in:** ISSUES.md, "246 season lines have NULL totals" (#5).

### The career endpoint drops its whole `miscellaneous` category for thin careers

- **What ESPN does:** serves `averages` and `totals` but no `miscellaneous`
  category for players with very little on record, so the line arrives without
  the ten fields that category carries.
- **Evidence:** of 4,937 career files on disk, **152 hold 41 columns** against
  the usual 51, and the ten they lack are exactly `doubleDouble`,
  `tripleDouble`, `technicalFouls`, `flagrantFouls`, `disqualifications`,
  `ejections`, `assistTurnoverRatio`, `stealTurnoverRatio`,
  `scoringEfficiency` and `shootingEfficiency`. All 152 keep `points`, so this
  is **not** the write truncation described in `CHANGES.md` ("A row narrower
  than the rows after it no longer truncates the whole file", fixed in
  `dc3e03a`, GitHub #80); it is the source omitting a category. 104 of the 152
  are postseason files, and the sample checked is a single 1-game 2021 line.
- **Does a refetch fix it?** Untested. It correlates with how little the player
  has on record, which suggests the source rather than the request.
- **How we handle it:** nothing needed. `union_by_name=true` at load means the
  missing columns read as NULL beside every other file's, and no template reads
  the ten.
- **Tracked in:** no action needed.

### NetPoints publishes a display name, not a player id

- **What ESPN does:** keys its NetPoints files by `displayName` alone, with no
  athlete id, so a name shared by two players cannot be resolved from the row.
- **Evidence:** 2,190 rows in `net_points_player_game` and 64,210 in
  `net_points_player_game_fingerprint` carry a NULL `athlete_id` because the
  name matched no single player. 21 display names in `players` are shared by 42
  players. 159 keys in the first table and 4,657 in the second hold two or more
  rows that differ only in their values, and 701 of those groups are exact
  copies — both warehouses show identical counts.
- **Does a refetch fix it?** **No, proven by the 2026-09-11 fresh pull**: the
  per-game NetPoints tables matched exactly, duplicate keys included.
- **How we handle it:** the parser stores `athlete_id = None` and drops the
  name, so nothing on the row says who it was.
- **Tracked in:** ISSUES.md, "Per-game NetPoints rows whose name did not match
  keep no name" (#22), and "The NetPoints season fingerprint matches players
  mid-pull, so a name can be lost" (#21).

### NetPoints spells 2026's names with diacritics, and ESPN does not

- **What NetPoints does:** serves the same player under two spellings depending
  on the season's files. Its 2026 files say `Nikola Jokić`, `Kristaps
  Porziņģis`, `Bogdan Bogdanović`, `Pacôme Dadiet`; its 2019-2025 files say
  `Nikola Jokic` and so on, un-accented, which is what ESPN's `players` table
  holds. It also spells some players without the suffix ESPN gives them -
  `Jimmy Butler` against ESPN's `Jimmy Butler III`.
- **Evidence, measured 2026-09-18** against a warehouse re-fetched that day:
  unmatched rows in `net_points_player_game` run 86-400 a season from 2019 to
  2025 and **1,106 in 2026**. Nikola Jokic matches in every season 2019-2025
  (94, 92, 82, 79, 89, 91, 84 rows) and **none** in 2026, where his 71 rows are
  filed under `Nikola Jokić`. Folding diacritics (NFKD, dropping combining
  marks) makes **20 of the 33 distinct unmatched names** resolve to exactly one
  ESPN name; 4 more are a suffix mismatch; 9 are genuinely absent from
  `players` (`Cui Yongxi`, `Rondae Hollis-Jefferson`, `Carlton Carrington`).
- **It changed under us.** Those same 2026 rows matched before the re-fetch:
  comparing the pre-refetch warehouse with the post, **682 (event_id,
  athlete_id) pairs resolved before and do not now**, against 344 newly
  resolved - so the source re-spelled files this project had already fetched.
  A "does a refetch fix it" answer for this endpoint has a shelf life, which
  this file already says of the career endpoint.
- **Does a refetch fix it?** **No - a refetch is what causes it.** Any pull of
  2026, wide or narrow, gets the accented spellings.
- **How we handle it:** nothing yet. `Pipeline._name_to_athlete_id` matches
  exactly, so these rows keep a NULL `athlete_id` and their source
  `display_name` (which is how they were identified at all).
- **Tracked in:** ISSUES.md, "A NetPoints name spelled with diacritics matches
  nothing, so 2026 loses those players' per-game rows".

### ESPN's power index is a paged collection, and holds all 30 teams

**This entry said the opposite until 2026-09-15, and the correction is the
lesson.** It read "ESPN's power index keeps only postseason teams", on evidence
that `team_power_index` held exactly 25 rows a season. 25 is the page size of
ESPN's core API. The missing rows were never missing from ESPN.

- **What ESPN does:** answers `seasons/<s>/powerindex` as a *collection* —
  `{count, pageIndex, pageSize: 25, pageCount, items}` — and publishes one
  snapshot per season per season type rather than a dated series.
- **Evidence (probed live, 2026-09-15):** 2024 answers `count: 90,
  pageSize: 25, pageCount: 4`; with `limit=1000` it returns all 90. Across
  2017-2026 ESPN holds **630 rows, 30 teams in every snapshot**: preseason and
  regular season in 2017-18, regular only in 2019-21, regular and postseason in
  2022, and regular, postseason and play-in from 2023. ESPN's own rank columns
  still hold values like 26,058 before 2022.
- **What is still true:** there is no dated series. Each (season, season type)
  is written within a single calendar **day** and ESPN overwrites it. Not a
  single stamp, though — measured 2026-09-15, 7 of the 21 groups carry between
  2 and 9 distinct `lastUpdated` values, minutes apart, and the ranges of two
  snapshots on one day **interleave**: 2018's preseason runs 07:41Z-07:47Z and
  its regular season 07:39Z-07:48Z, both on 2020-10-12, the day ESPN
  backfilled them. So `max(last_updated)` is the only ordering that means
  anything, which is what the query uses, and the one-minute gap between the
  two maxima is what separates them. 2017's preseason carries 2019-11-22
  against its regular season's 2020-10-12. A snapshot's date says when ESPN
  last wrote it, not when it described.
- **Does a refetch fix it?** **Yes** — this was our read, not ESPN's data.
  `ESPNClient.get_collection` pages it, and
  `scripts/backfill_power_index.py` re-fetched 2017-2026.
- **How we handle it:** `team_outlook` names its snapshot, date and size in
  every answer, counts a team's standing within the snapshot rather than
  trusting ESPN's rank columns, and tells a missing team which snapshots exist.
- **The 2026 regular-season snapshot carries no BPI rating for any team.**
  Measured read-only against the live warehouse, 2026-09-18:
  `SELECT season, season_type, count(*), sum(bpi IS NULL) FROM
  team_power_index GROUP BY 1, 2` shows zero NULL `bpi` in every one of the
  other 20 `(season, season_type)` groups the table holds (2017-2026), and 30
  of 30 NULL in `season=2026, season_type=2` (stamped `2026-04-13T09:43Z`) -
  `bpioffense` and `bpidefense` are NULL on the same 30 rows. The same rows'
  win/loss, projected record, playoff/title chances and strength-of-schedule
  columns are all populated, so it is specifically the rating that is missing,
  not the row. Not re-probed against a live ESPN request (no network here);
  unknown whether a refetch fills it in the way `scripts/backfill_power_index.py`
  fixed the paging fault above. **A 2026 regular-season answer says the rating
  is absent** rather than dropping the line, since the power index is that
  answer's headline and the season's other snapshots do carry one.
- **Tracked in:** ISSUES.md, "The power index has no dated series" (#27) and
  "The 2026 regular-season power index snapshot carries no BPI rating for any
  team".

### Birth dates are published; the pull does not read the endpoint that holds them

**Corrected 2026-10-17 (Jeff).** This entry used to say ESPN "publishes no
birth date through any endpoint" and that "there is no endpoint left to try".
Both were wrong: ESPN's own player page (for example
`https://www.espn.com/nba/player/_/id/3945274/luka-doncic`) shows a birth
date, height, weight, draft and college, so an endpoint serves them - Jeff
confirmed one independently. What is true is narrower: the pull reads a
player's bio only from the athlete block embedded in each game's box score
(`fetch/parse.py`'s `players_seen`, cached by
`Pipeline._cache_player_bio`), and that block carries no birth date. Nobody
looked further. The lesson is the one AGENTS.md states under "Do not
conclude a source does not publish something from one file's schema": the
entry concluded it from the files the pull happened to read.

- **What ESPN does:** publishes birth dates (and height, weight, draft,
  college) on its athlete pages and, by them, through an athlete endpoint the
  pull does not call. `games.conference_game` is separately False on all
  43,504 rows checked - the per-game flag is useless regardless of the
  standings' own grouping, covered below.
- **The endpoint** (probed 2026-12-19, Phase 8 step 0):
  `sports.core.api.espn.com/v2/sports/basketball/leagues/nba/athletes/{id}`
  holds `dateOfBirth`, `height` (inches), `weight`, `birthPlace` (city, state,
  country), `draft` (year, round, selection, team), a `college` reference,
  `debutYear`, `jersey` and `position` - checked on Luka Doncic and on Michael
  Jordan (1963-02-17; 1984, round 1, pick 3). It answers this server and
  carries no `ETag` (a `cache-control` max-age only). `jersey`, `position`,
  `age` and `experience` are point-in-time even under
  `seasons/{year}/athletes/{id}`: Jordan's 1995 record says 23 (he wore 45)
  and Doncic's 2019 record says age 27. A season's draft is also its own
  collection, `seasons/{year}/draft/rounds`, every pick.
- **Does a refetch fix it?** A fetch of the athlete endpoint would; a refetch
  of what the pull reads today would not. Data completeness is the theme
  after the query pipeline (ROADMAP.md, Phase 8).
- **How we handle it:** anything by age is refused as a fact no table holds
  (`lexicon.ABSENT_FACTS`) - true of the warehouse, not of the source.
- **Tracked in:** ISSUES.md, "Shapes deferred for lack of data or logic" (#32).

### The standings endpoint holds conference and division, at two different request shapes

**Found 2026-09-11; corrected 2026-09-15 that it goes unread at all; read as
of 2026-09-24 (`team_alignment`, ISSUES.md #25).** ESPN serves the grouping
two ways, and a pull now makes both requests per season - re-verify anything
here against a live probe before changing which one `fetch_standings`/
`fetch_team_alignment` reads, since the shapes below were measured live across
the table's 1988 floor and are easy to get wrong from the response alone.

- **The default request (`standings?season=<year>`, no `level` param) groups
  by CONFERENCE ONLY**, with each team's full stat line an entry directly
  under its conference - no division level at all, at every season probed
  (1988, 1990, 1994, 2000, 2003, 2004, 2005, 2015, 2026). `fetch_standings`
  reads this one; it is what `standings` (wins, losses, streak, seed, the
  "Home"/"Road" split) has always come from.
- **`&level=3` nests a division level under each conference instead**, with
  entries at the division leaves and the conference nodes holding none of
  their own. `fetch_team_alignment` reads this one, purely for the grouping:
  see `fetch.parse.parse_team_alignment` for how the tree is walked (a node's
  own `isConference` flag says which level it is, not its depth - the root
  itself sets it false, same as a division).
- **The two requests are NOT interchangeable for anything beyond the
  grouping**, checked field by field on the same team in the same season
  (2026, Boston Celtics): 21 of 23 stat fields are byte-identical, and the
  other two differ in a way that would silently change an existing answer if
  the two reads were ever folded into one. `gamesBehind` is behind the
  CONFERENCE leader on the default request and behind the DIVISION leader at
  `level=3` (0.0 for a team that leads its division but trails its
  conference); and the field ESPN itself names the aggregate W-L record stat
  changes from `overall` (default) to `Division Standings` (`level=3`). This
  project's own parser does not read the second field either way (its `name` in the API is
  the display label, not a value), but `gamesBehind` is read as "games back"
  in `templates/teams.py` - conference-relative, the meaning the default
  request alone gives it. This is why `fetch_team_alignment` is a SECOND
  request rather than a re-read of `fetch_standings`'s own response: reusing
  it would change what "games back" means, silently - both requests return a
  field literally named `gamesBehind`, so nothing about reading it would look
  wrong.
- **Two conferences, four divisions before the 2004-05 realignment, six
  after** - matches NBA history. Probed live: `season=2004` (2003-04, the
  last old-alignment year) holds Atlantic/Central (East) and Midwest/Pacific
  (West), 29 teams; `season=2005` (2004-05, the realignment year) already
  holds the current six (Atlantic/Central/Southeast, Northwest/Pacific/
  Southwest), 30 teams. **A transitional season's tree can carry an extra,
  EMPTY division shell** - `season=2004` at `level=3` includes a
  zero-entry "Southeast" node beside the four real divisions, apparently
  because the endpoint's own division list is not season-versioned the way
  its entries are. It contributes no rows (nothing is ever entered under it),
  so it needs no special case, but it would be surprising to someone
  expecting the tree's shape to match the season's own team count.
- **Division names across the whole floor:** Atlantic, Central, Southeast,
  Northwest, Pacific, Southwest, and (pre-2004-05 only) Midwest - seven in
  total, never renamed within an era. Conference names are always "Eastern
  Conference"/"Western Conference", full text, at both request shapes.
- **Unlike a player's bio** (see "A player's bio is point-in-time" below),
  alignment is read PER SEASON - the `team_alignment` table's own key - not
  fetched once and assumed constant, so a franchise that moved conference or
  division mid-history would be read correctly for each season on its own.
  None has since 1988 (the realignment above moved every division at once,
  not one team at a time), but the code makes no assumption that none ever
  will.
- **Tracked in:** ISSUES.md, "Conference and division are in the standings we
  fetch, and the parser drops them" (#25, now closed - see that entry's
  history) and the coverage floor in `nba/coverage.py` (`team_alignment`,
  1988, the same as `standings` since it is the same endpoint).

### No award, All-Star or All-NBA selection anywhere, and `teams.is_all_star` is a franchise flag

**Corrected 2026-12-19 and 2027-01-02.** "Anywhere" in this heading was true
of the files the pull reads and false of ESPN: the awards are published
(below). The heading is kept because `ISSUES.md` cites it.

- **What ESPN does (as far as the pull reads):** no endpoint the pull reads
  serves an MVP, Rookie of the Year, Sixth Man, Defensive Player of the Year,
  All-NBA, All-Defensive or All-Star *selection* for a player-season, nor a
  vote share. Checked column by column on 2026-09-18 against `players`,
  `net_points_player`, `player_season_stats`, `player_season_advanced_stats`,
  `team_season_stats`, `standings` and `teams`: the only column with "all
  star" in its name is `teams.is_all_star`.
- **`teams.is_all_star`** (`fetch/parse.py:109`, `team.get("isAllStar")`) is
  a *franchise* flag, not a player selection - it marks the placeholder
  conference All-Star "teams" the athlete gamelog files All-Star games under
  (see "The athlete gamelog ... counts All-Star games", below). It is false on
  all 30 rows of the warehouse's `teams` table and nothing on the query side
  reads it.
- **All-Star games are on the scoreboard, and their box scores are the
  rosters** (probed 2026-12-20): the scoreboard serves each as a
  regular-season event whose competition type is `ALLSTAR` (id 4) - 2003
  (`230209031`), 2010 (`300214032`), three games of the 2025 tournament
  (`401752955` to `401752957`); none on the dates of the 1998 and 2001 games.
  The 2010 summary's box score lists twelve players a side with the starters
  flagged. The warehouse holds no such game. A box score lists who PLAYED:
  a player selected and injured is not in it.
- **ESPN publishes honors, through two collections the pull does not read**
  (probed 2026-12-19, Phase 8 step 0). The core API's
  `seasons/{year}/awards` lists a season's awards and
  `seasons/{year}/awards/{id}` its winners (athlete and team references): 20
  awards in 2024, 14 in 1996, 9 in 1980, 5 in 1960. The ids seen: MVP (33),
  Rookie of the Year (35), Most Improved (36), Defensive Player (39), Sixth
  Man (40), Finals MVP (43), All-NBA 1st/2nd/3rd (44-46), All-Rookie 1st/2nd
  (47, 48), All-Defensive 1st/2nd (49, 50), All-Star MVP (53), Teammate of
  the Year (77), the conference finals MVPs (217, 218), Clutch Player (297),
  NBA Cup MVP and All-Tournament Team (377, 378). And
  `site.web.api.espn.com/apis/common/v3/sports/basketball/nba/athletes/{id}/bio`
  lists one player's awards with their seasons (Michael Jordan: MVP 5x, Finals
  MVP 6x, All-NBA 1st Team 10x, ...) beside a `teamHistory` by season range.
  **No All-Star SELECTION is among them** - only the game's MVP; the All-Star
  game itself is on the scoreboard (2025-02-16, filed as regular season), so a
  selection would be read from its box score, not checked. One 2024 winner
  carries the note "Test Note": the collection is not clean.
- **What we do about it:** the question is refused by name
  (`lexicon.ABSENT_FACTS`' `award`); ISSUES.md, "Awards and All-Star
  selections are refused by name; whether ESPN serves an honors collection
  anywhere is unprobed".

### ESPN publishes coaches, and the collection that looks league-wide is not historical

**Probed live 2026-09-17**, to settle a question that had been asserted both
ways without being checked: whether ESPN serves a coach anywhere. It does, and
the useful half of this entry is what is wrong with it.

- **What ESPN does:** serves two coach collections under the core API, and they
  behave differently.
  - `seasons/{year}/coaches` **ignores the season**. Its 21 items for 1977 and
    27 for 1994 are every one a subset of its 2026 list: asked for 1977 it
    answers with Doug Christie and JJ Redick. So the endpoint that looks like a
    league-wide historical index is a list of today's staff wearing a season in
    its path, which is the same shape as the phantom 1993 season - a
    full-looking response that is not the season it names.
  - `seasons/{year}/teams/{team}/coaches` **does** honor the season, and is the
    only one worth reading. It returns at most one coach.
- **Evidence, oracle-free:** all 30 teams probed for three seasons. A coach
  comes back for **12 of 30 teams in 1996, 29 of 30 in 2010 and 30 of 30 in
  2024**, and in **none of those 90 team-seasons are there two coaches** - so a
  mid-season change is never represented. Sacramento 2021-22 (Luke Walton
  fired in November, Alvin Gentry after him) returns exactly one name, and
  Golden State 2015-16 gives Steve Kerr with no sign of Luke Walton's 39-game
  interim spell.
- **Evidence, spot-checked against known history** (a weak oracle, so read it
  as a smell rather than a rate): the Lakers are right for all nine seasons
  sampled 1994-2026 (Magic Johnson 1994, Del Harris 1998, Phil Jackson 2002-10,
  D'Antoni 2014, Walton 2018, Vogel 2022, Redick 2026). Detroit is wrong or
  empty in all nine - empty for 1994, 1998 and 2002, then Brendan Malone for
  2006 and 2010, Mike Brown for 2014, Tyronn Lue for 2018 - none of whom
  coached Detroit in those seasons. Chicago 2002 returns Bill Berry.
- **Does a refetch fix it?** **No.** The sparseness and the wrong names are
  what the endpoint serves; there is no second coach source here, and no
  parameter that asks for the season's actual staff.
- **How we handle it:** nothing is fetched today, so no table holds a coach and
  a coach question is refused by name (the `no_coach_table` cause, whose
  sentence states the findings above; not re-probed since 2026-09-17). Deciding whether to fetch a column this
  unreliable is an open question, not an oversight - the cost of fetching it is
  that "Nick Nurse's coaching record" would be answered from a source that is
  wrong about Detroit for two decades and cannot see a mid-season change.
- **Tracked in:** ISSUES.md, "Whether ESPN publishes coaches is unverified"
  (#97).

### The athlete gamelog is a second source for per-game lines, and it counts All-Star games

- **What ESPN does:** `WEB_V3/athletes/{id}/gamelog?season=` returns one row
  per game for a player, carrying exactly the box line we store — MIN, FG,
  FG%, 3PT, 3P%, FT, FT%, REB, AST, BLK, STL, PF, TO, PTS — grouped under
  `seasonTypes`. Nothing in the pull reads it today; box lines come from the
  game summary instead.
- **Evidence it agrees with us:** for players on unaffected teams its
  regular-season counts match `player_box_stats` to within a game (LeBron James
  2013-2018: 70, 73, 64, 71, 70, 77 against our 69, 72, 63, 70, 69, 76 — the
  difference is the All-Star game, below). So it is a usable cross-check, and a
  candidate source if the summary is ever wrong in a *recoverable* way.
- **Two quirks to know before reading it.**
  - **It files the All-Star game under the regular season.** Anthony Davis's
    stray "regular-season" events in 2014, 2016, 2017 and 2018 are All-Star
    games, including `400935635`, his 52-point record. None of them is in our
    `games`, and they should not be: their team ids (31 and 32, Eastern and
    Western Conf All-Stars) are the same non-franchise ids that make the
    phantom rows in "`games` carries placeholder, duplicate and phantom rows".
  - **The `seasontype` parameter is ignored.** `?season=2015&seasontype=2`
    returns byte-identical JSON to `?season=2015`, as do `seasonType`, `type`
    and `split`. The only way to select is to read the `seasonTypes` array out
    of the response.
- **Does a refetch fix anything with it?** For the empty 2013-2018 Chicago and
  New Orleans box scores, **no** — it omits those games entirely (see that
  entry).
- **Tracked in:** nothing yet; recorded so the next reader does not have to
  re-probe it.

### The current season's roster carries generic position codes, not the specific ones earlier seasons have

- **What ESPN does:** `players.position_abbr` (fetched per athlete, kept as
  the warehouse's one copy — it is not season-specific in the schema) reads
  mostly `G`/`F`/`C` for players active in the season in progress, where the
  same players' specific codes (`SG`, `PG`, `PF`, `SF`) show up for a
  completed season.
- **Evidence:** measured 2026-09-24 against `nba.duckdb`, joining
  `player_game_log` to `players` and grouping by `position_abbr` per
  season: season 2026 (2025-26, the season in progress today) is `G` 15,350
  player-games, `F` 12,085, `C` 4,643, and only `PF` 75, `PG` 31, `SF` 4 -
  the specific guard code `SG` does not appear at all. Season 2025
  (2024-25, complete) over the same query: `G` 14,408, `F` 11,822, `C`
  4,662, `SG` 552, `PG` 498, `PF` 357, `SF` 311 - a normal mix. Since
  `players` carries one row per athlete rather than one per season, this
  is not "position_abbr is missing for some players" but "the CURRENT
  value for a player active this season reads generically, and the same
  row will presumably specialize once ESPN's own roster data catches up" -
  unverified whether that happens automatically on a later pull or needs
  one.
- **Does a refetch fix it?** Unmeasured - a refetch reads whatever ESPN
  currently serves for each athlete, and whether ESPN's own generic-to-specific
  transition happens over the season or only between seasons is not known
  from one snapshot.
- **How we handle it:** a position-group question ("shooting guards")
  answered for the CURRENT season under-counts or returns nothing, even
  though the same players correctly resolve to `SG` a season later; a
  broader group word (`G`/`F`/`C`) is unaffected. `query.compose.move`'s
  `POSITION_CODES`-driven position reading (F056) is exact about the code
  it filters on, so this is a source gap it inherits rather than a bug in
  the filter itself.
- **Tracked in:** ISSUES.md, "A position group as the subject has no
  template, and six corpus questions want one" (#160).

---

### Transactions are published as dated sentences, from 2000

- **What ESPN does** (every year read 2027-01-02):
  `site.web.api.espn.com/apis/site/v2/sports/basketball/nba/transactions?season={year}`
  serves a CALENDAR year's transactions, newest first, each a date, a team
  (its franchise id) and a sentence ("Acquired G Kris Dunn and Fs Rui
  Hachimura and Derrick Jones Jr. from the L.A. Clippers in exchange for
  ..."). It pages at 25 and honors `limit=1000`, which holds any year whole
  (2004, the largest, is 646). It answers with no `ETag`. The core API's
  `transactions` collection is empty. Entries by year: 2000 103 (the first
  is dated 2000-11-02), 2001 513, 517, 633, 646, 624 (2005), 488, 455, 443,
  364, 441 (2010), 310, 444, 454, 477, 414 (2015), 372, 352, 248, 288, 82
  (2020), 452, 312, 385, 537, 481 (2025), 462 (2026); none before 2000,
  where the answer has no `transactions` key at all.
- **What it is not:** structured. No athlete id, no "from" or "to" team as a
  field: the players and the other team are words in the sentence, positions
  abbreviated before the names. Early 2007's entries are in a form of their
  own ("G Juan Dixon Traded for G Fred Jones", "J Tsakalidis"), filed under
  the team the player came TO.
- **What it is not, either: complete.** Of 1,686 in-season changes of team in
  the box scores of 2001 to 2026, 1,189 (71%) have an entry putting the
  player on his new team between his last game for the old one and his first
  for the new. By season it runs from 9 in 10 (2001 to 2008) to 9 of 57 in
  2018 and 20 of 63 in 2020. The trade of Domantas Sabonis to Sacramento (his
  first game there 2022-02-09) has no entry, nor Jameer Nelson's to Denver in
  January 2015: an absent entry is not evidence that a player stayed.
- **Its faults:** names misspelled ("Hamed Haddadi", "Ryan Collins" for
  Ryan Hollins) or given another way than the player's own record
  ("Penny Hardaway", "Vasa Micic"), team names cut short ("from Pho"), 18
  entries of 2003 served twice word for word, two sports' wire copy run on
  into an entry, and a three-team trade that leaves out who came from whom.
- **The date** is the day it happened or was announced, midnight Pacific
  stored in UTC. Doncic's trade is dated 2025-02-02 (Eastern; the deal broke
  late on February 1).
- **How we handle it:** `transactions` holds the sentences verbatim;
  `player_transactions`, built from it at every load, a row per player named
  with his kind of move, his two teams where the sentence states them and his
  athlete id where the box scores settle it (NULL where they do not).
  Nothing in `query/` reads either yet, so a stint still ends at the player's
  next team's first game (ISSUES.md #510).

### The injury report is today's, with no history

- **What ESPN does** (probed 2026-12-19):
  `site.web.api.espn.com/apis/site/v2/sports/basketball/nba/injuries` serves
  each team's current injuries - a status, a date and two comments per
  player. No parameter was found that asks for a past date.
- **How we handle it:** nothing is fetched. Why a player sat a past game is
  not answerable from it; a history would have to be collected from now on.

### ESPN Analytics serves the fingerprint through its own API, with a category the warehouse lacks

- **What the site does** (probed 2026-12-19): the page
  `espnanalytics.com/nba-fingerprint` reads
  `espnanalytics.com/api/fingerprint-data?league=nba&season={year}`, one
  object per player keyed by NBA.com id, 81 fields. **Its `season` is the
  year the season STARTS**: 2018 through 2026 answer (2026 is 2026-27, 25
  games in), 2017 and 2027 are 404 - the same seasons the bucket holds, not
  one more.
- **What it holds that we do not:** a `clutch` category (offense, defense,
  total) beside the 22 in `nba.netpoints.FINGERPRINT_CATEGORIES`; and `dob`,
  `height` and `draftYear` per player. **The bucket's season file carries
  `clutch` too** (`net-pts/fingerprint-files/nbafingerprint_2025.json`, read
  2026-12-20: the same 81 fields, 23 categories), so the category is missing
  from the warehouse by the parser's list, not by the source.
- **`average_position` is already held**: a decimal position 1.0-5.0 per
  player-season, in `net_points_player_fingerprint` (every row, 2019-2026)
  and `net_points_player_components`; no reader uses it.
- **The other NBA views, by the request each makes** (the page scripts read
  2026-12-20; files in the bucket `nfl-player-metrics`, under `net-pts/`,
  unless a path under `espnanalytics.com/api/` is given):
  - `nba-net-ptsWAR`: `nba_net_ptsWAR_data.json`, wins above replacement
    (`tWAR`, `oWAR`, `dWAR`) per player, team, season and season type, 7,365
    rows, seasons 2018-2026 by starting year. Its season types are "Regular
    Season", "Playoffs", "PlayIn" and "IST Championship". Not fetched.
  - `nba-wpa_net`: `nba_wpa_data.json`, win probability added (`overall`,
    `offense`, `defense`), the same rows and keys. Not fetched.
  - `nba-team-4FA` and `-game`: `nba-tmseas4FA_data.json`, each TEAM GAME's
    net points by eight factors (fast break, twos, threes, free throws,
    putbacks, rebounds, turnovers, miscellaneous) for offense, defense and
    total, 18,668 team-games, 2019-2026, keyed by NBA.com's game id with the
    date, both abbreviations and the score. Not fetched.
  - `nba-lineups`: despite its name, no five-man lineups.
    `nba-plyrmeanseas4FA_data.json` is each PLAYER-season's mean by the same
    eight factors (3,858 player-seasons, 2019-2024 only), with a decimal
    `position`. Not fetched.
  - `nba-teams`: `api/team-data?league=nba&season=`, which the pull reads.
  - `nba-net-pts`, `-100`, `-Day`: the two flat files the pull reads.
  - `nba-player-gamelog`: `api/kleya/nba_game_log` and
    `api/kleya/nbaplayerlist` (752 players, id and name); `nba-box` and
    `nba-daily-summary` read the per-game bucket the pull reads.
  - `nba-award-leaders`: `api/kleya/nba_award_leaderboard`, which refuses a
    request without a game-code range, an action type, a season and a
    playoff flag (their values not worked out), beside the WAR file.
  - `api/nba-salaries`: the CURRENT season's contracts alone (949 players and
    assets by team, the cap and apron thresholds; "2026-27", regenerated the
    day it was read), with no past season. The draft and trade simulators
    read it.
    **Each player carries a role tier** (`ROSTER_TYPE`, the badge on the
    trade builder's player card; Jeff, read 2027-01-02): 613 player rows
    under `teams`, 549 with an id, keyed by `PERSON_ID`, which is ESPN's
    athlete id (Doncic 3945274, Wembanyama 5104157). The tiers and their
    counts that day: Franchise 8, All-NBA 10, All-Star 15, Top Starter 49,
    Starter 77, Key Reserve 123, Rotation 190, Development 90, Draft Rights
    11 (the page's script also names "End of Bench", held by nobody that
    day). It is ESPN Analytics' judgment of a player's standing, not a
    depth chart: Atlanta has 14 players at Starter or above, and Embiid is
    "All-Star" where Maxey is "All-NBA". The file is regenerated daily (its
    `ETag` is its `generatedAt`), holds the current season alone, and 64
    rows carry no id. A history would have to be collected from now on.

### What was looked for on 2026-12-19 and not found

- **`www.espn.com` pages answer this server with an empty 202**, so a page's
  own requests cannot be watched from here; the API hosts answer.
- **Player efficiency rating:** not in
  `common/v3/.../statistics/byathlete` (three categories, none Hollinger's);
  the Hollinger pages could not be read from this server. **Found
  2027-01-02** in the core API's season statistics (the audit below).
- **A jersey or a position by season:** not in the athlete record (above).
- **Tracking figures** (defended shots, double teams): NBA.com's, not
  ESPN's (Dean Oliver, to Jeff).

### The absence audit: what "not held" means, claim by claim (2027-01-02)

Phase 8, step 1. Every place that says a fact is not held - the 16 kinds of
`lexicon.ABSENT_FACTS` (17 until a team's option was read, the `role` row), the
coach refusal and this file's own entries - set
against what ESPN and ESPN Analytics serve, each with the date it was last
checked. Four verdicts: **published, not read** (a fetch would hold it),
**derivable** (the warehouse holds what it is computed from; nothing
computes it), **not published** (neither source serves it) and **not a
stored fact** (no source could). Every refusal sentence says "on file
here", which is true of the warehouse in each case; the column "sentence"
marks the one whose stated REASON is false.

| kind | verdict | evidence | checked | sentence |
| --- | --- | --- | --- | --- |
| `draft` | published, not read | the athlete record's `draft` (year, round, selection, team); `seasons/{year}/draft/rounds`, every pick | 2026-12-19 | true |
| `award` | published, not read; an All-Star SELECTION not published | `seasons/{year}/awards` and `/{id}` (20 awards in 2024, 5 in 1960), the athlete `bio`'s awards; All-Star games are scoreboard events (2003, 2010, 2025 seen; not 1998, 2001), whose box scores list who played | 2026-12-19, 2026-12-20 | true |
| `birth`, `age` | published, not read | the athlete record's `dateOfBirth`; its `age` is today's, whatever season is asked | 2026-12-19 | true |
| `death` | published, not read | the athlete record's `dateOfDeath` (Kobe Bryant, athlete 110: `2020-01-26T08:00Z`) | 2027-01-02 | true |
| `height` | published, not read; today's value only | the athlete record's `height` in inches, `weight` | 2026-12-19 | true |
| `jersey` | not published by season | the athlete record is point-in-time even under `seasons/{year}/athletes/{id}` (Jordan's 1995 record says 23) | 2026-12-19 | true |
| `player efficiency rating` | published from 2002-03, not read | `seasons/{year}/types/2/athletes/{id}/statistics`, category `general`, stat `PER`: Luka Doncic 2024 28.164; Kobe Bryant 2003 27.071, 2004 23.666, 2006 28.107, 2010 21.945, and 0.0 for 2001 and 2002; Michael Jordan 1996 0.0. No PER column in `player_season_stats` or `player_season_advanced_stats` | 2027-01-02 | true since 2027-01-02: it said the rating "needs league pace and team factors the warehouse does not hold per season", a false cause, and now says ESPN publishes one per season from 2002-03 that is not fetched |
| `betting line` | published for recent games, not read; not supported (Jeff, 2026-12-19) | `events/{id}/competitions/{id}/odds`: 11 providers on a 2018 game (`400975770`, "MEM -2.5", total 210.0), 2 on a 2025 play-in game (`401766458`, "ORL -6.5", 220.5), none on the 2010 and 2003 All-Star games. The first season with odds not found | 2027-01-02 | true |
| `clutch` | derivable (the plays hold the clock); a different figure is published | ESPN Analytics' fingerprint carries a `clutch` NetPoints category the parser drops (above) - a model's credit, not a box score over the last minutes | 2026-12-20 | true |
| `lead` | derivable | the plays carry the running score; `leadChanges` and `largestLead` columns exist in 2026 alone ("`pointsInPaint` is -1 before 2009 ...") | 2027-01-02, by this file | true |
| `four-point play` | derivable | the plays hold each shot and the free throw after it | by this file | true |
| `wins` | derivable | `standings` holds each opponent's wins; no cell narrows by them | by this file | true |
| `a figure less one of its parts` | derivable | box-score arithmetic nothing computes | - | true |
| `defended shots`, `double team` | not published | tracking is NBA.com's, not ESPN's (Dean Oliver, to Jeff); NBA.com is no source | 2026-12-19 | true |
| `role` | derivable; a tier is also published for the current season | a team's Nth option is its Nth player by usage rate (`player_season_advanced_stats.usage_pct`, 1994-2026; 2025-26: Embiid 34.3, Maxey 29.8; Jokic 30.2, Murray 28.0), under a minutes floor, since a rate ranks a low-minute reserve high (Valanciunas third for Denver at 26.1) - Jeff, 2027-01-02. ESPN Analytics' `ROSTER_TYPE` tier (`api/nba-salaries`, below) is a standing, not an ordering | 2027-01-02 | none: read since 2027-01-02 (`lexicon.OPTION`), no longer a kind |
| a coach (`no_coach_table`) | published, unreliable | "ESPN publishes coaches ...", above | 2026-09-17, not re-probed | true as of that date |

This file's own claims, by the same four verdicts:

| entry | verdict | checked |
| --- | --- | --- |
| birth dates | published, not read (corrected 2026-10-17) | 2026-12-19 |
| awards, All-Star, All-NBA | published, not read, but for the All-Star selection | 2026-12-20 |
| transactions | published as sentences from 2000; read into `transactions` and `player_transactions` | 2027-01-02 |
| injuries | today's only; no history published | 2026-12-19 |
| play-in games | published as season type 5, not read | 2026-12-19 |
| the 2000 and 2001 Finals; seasons before 1993-94 | not published; a recorded gap (Jeff, 2026-12-19) | as those entries say |
| a position or jersey by season | not published | 2026-12-19 |
| five-man lineups | not published by either source ("nba-lineups" is player means); derivable from the plays | 2026-12-20 |
| salaries | the current season's only | 2026-12-20 |
| WAR, WPA, four factors, `clutch` | published by ESPN Analytics, not read | 2026-12-20 |

What the audit left for the code, done 2027-01-02: the efficiency rating's
sentence named a false cause and now names the true one; `ABSENT_FACTS`'
docstring says which kinds the source publishes; and
`tests/query/test_unsupported.py` holds the kinds to the first table - a
kind with no row, a row for no kind, a verdict outside the four or a
sentence marked false fails the suite.

## Wrong values

### 2018 team box scores hold values under the wrong column names

- **What ESPN does:** serves the 2018 team box line with its values shifted
  across the column names, so each column holds a *different real statistic*.
  The values are right; the labels are wrong. Real team assists appear nowhere
  in the row.
- **Evidence:** every non-empty 2018 regular-season row (2,134 of 2,134)
  matches player-box sums this way, and 144 of 146 postseason rows:

  | Column | Actually holds | Matching rows |
  | --- | --- | --- |
  | `assists` | blocks | 2,134 / 2,134 |
  | `steals` | turnovers | 2,132 / 2,134 |
  | `blocks` | fouls | 2,134 / 2,134 |
  | `flagrantFouls` | steals | 2,134 / 2,134 |
  | `fieldGoalPct` | FT% | 2,134 / 2,134 |
  | `freeThrowPct` | 3P% | 2,134 / 2,134 |
  | `fouls` | flagrant fouls | — |
  | `technicalFouls` | flagrant fouls | — |
  | `pointsInPaint` | nothing: **-1** | 2,134 / 2,134 |

  `assists` equals the real assist sum in 1 row of 2,134. No turnover or foul
  column is right either: `turnovers` averages 0.585 a game, `totalTurnovers`
  1.181 (and equals the player-box figure in 1 row of 2,134), `fouls` 0.043
  against a real 19.99. FGM, FGA, 3PM, FTM and rebounds are correct, and so is
  `threePointFieldGoalPct` — which is why 3P% appears twice in the row and FG%
  not at all. The control seasons prove it is ESPN and not a parser column
  order: in 2017, `assists` is the real assist sum in 2,134 of 2,134 rows, and
  in 2019 in 2,436 of 2,460 — the same code, the same column order, the right
  values.

  **Re-measured 2026-09-14, and the block is wider than first recorded.** The
  league means put each displacement beside its neighbors (2017 → 2018 → 2019):
  `technicalFouls` and `totalTechnicalFouls` 0.646 → **0.037** → 0.639, which is
  a flagrant-foul magnitude rather than a technical one; `pointsInPaint` 43.455
  → **-1.000** → 48.600, a sentinel in every row rather than a displaced value.
  The postseason moves identically (144 of 146 rows): `assists` 22.074 → 5.000 →
  23.012, `blocks` 4.716 → 20.740 → 4.872.

  **Two columns in the block that nothing proves wrong.** `teamTurnovers` means
  0.596 against 0.586 in 2017 and 0.548 in 2019, and the value standing in
  `turnovers` (0.585) matches *it* rather than any other statistic — the
  simplest reading is that the team-turnover value was written to both names.
  `fastBreakPoints` means 11.933 against 13.045 and 13.797, low but inside
  normal drift. Neither can be checked against the player box, which has
  neither statistic. `totalTurnovers` is not in this group: ESPN keeps it equal
  to `turnovers + teamTurnovers` in all 2,134 rows (and in every other season),
  so it inherits the wrong half and means 1.181 against a real ~14.
- **Does a refetch fix it?** **No, proven by the 2026-09-11 fresh pull**, which
  reproduced `team_box_stats` exactly.
- **How we handle it:** corrected at load by
  :mod:`association.fetch.repairs.team_box_repair` — the five summable columns are
  re-derived from the game's own player rows (a team's assists ARE the sum of
  its players'; ESPN's own column equals that sum in 2,134 of 2,134 rows in
  2017), the two percentages are recomputed from the made/attempted columns
  beside them, and the columns with no source become NULL rather than keep
  another statistic's number. An empty team-game is left exactly as stored.
- **Tracked in:** ISSUES.md, "2018 team box scores have values under the wrong
  column names" (#8) — fixed in code, awaiting a backfill load.

### The team box `turnovers` column is zero before 2013

- **What ESPN does:** leaves the team box `turnovers` column at 0 and copies
  `totalTurnovers` into `teamTurnovers` for every season up to 2012. Only
  `totalTurnovers` carries a usable number.
- **Evidence:** measured per season over non-empty regular-season rows,
  `turnovers = 0` in 2,322 of 2,322 rows in 2000, 2,459 of 2,460 in 2011, 1,976
  of 1,980 in 2012 — and in **0** of 2,126 rows in 2013 and 0 of 2,134 in 2014.
  The changeover is exactly at 2013. `teamTurnovers = totalTurnovers` in the
  same rows, season for season.

  **`totalTurnovers` itself is right in that era**, measured 2026-09-14: it
  runs 0.549 a game above the player-box turnover sum in 1994 and 0.585 in
  2000, which is what the team turnovers it includes are worth in a season
  where the columns work (0.590 in 2013, 0.585 in 2017, 0.702 in 2026). So only
  two of the three turnover columns are wrong here — unlike
  `team_season_stats`, where the same shape does inflate the season total (see
  "ESPN's `possessions` counts every turnover twice before 2013"). The two
  tables need opposite rules, which is why each states its own.
- **Does a refetch fix it?** **No, proven by the 2026-09-11 fresh pull.**
- **How we handle it:** two places, for two tables. In `team_box_stats`,
  :mod:`association.fetch.repairs.team_box_repair` sums `turnovers` from the player
  rows at load (13.59 a game in 2011, against a stored 0.002) and clears
  `teamTurnovers`, leaving `totalTurnovers` alone. In `team_season_stats`,
  `team_metrics` recomputes possessions as FGA - OREB + TOV + 0.44 x FTA using
  the turnover column that is right in each era, rather than trusting ESPN's
  own `possessions`.

  **Re-measured 2026-09-20, against the same warehouse `record_when`'s team
  branch reads (ISSUES.md #144):** the backfill has run - `turnovers` averages
  14.75/game in 1998 and 13.49 in 2010, not the stored 0/0.002 this entry's
  evidence quotes, so "awaiting a backfill load" below is stale and the fix is
  complete in both places.

  **`totalTurnovers` is NULL, not repaired, for the whole 2018 regular season
  and its postseason** (2,134 of 2,134 non-empty regular-season rows, 146 of
  146 postseason) - the same season "2018 team box scores have values under
  the wrong column names" (closed GitHub issue #8) covers. That fix remapped
  `assists`, `steals`, `blocks` and `fouls` back to their real values
  (measured: 22.98/7.72/4.83/19.99 a game in the 2018 regular season, matching
  #8's own "real 19.99" for fouls) but left `totalTurnovers` NULL rather than
  serve the wrong figure #8 recorded (1.18/game, matching the player-box sum
  in 1 row of 2,134) - the conservative choice, and the right one, since
  nothing here can rebuild a team's own turnovers from player rows the way
  `team_box_repair` does for the pre-2013 seasons (a team-credited turnover
  belongs to no player to sum from). Template code reading `totalTurnovers`
  (`record_when`'s team branch) already treats a NULL as "not seen" rather
  than zero, so this needs no further fix - noted here so the next column that
  reads `totalTurnovers` does not read the 2018 NULL as "the Warriors forced
  zero turnovers all season." A much smaller, unexplained version of the same
  gap sits outside 2018: 115 rows in the 1996 regular season and 2 in 2000
  have `totalTurnovers` NULL beside a populated `assists`, not investigated
  further since it is three orders of magnitude smaller and already caveated
  the same way.
- **Tracked in:** ISSUES.md, "2018 team box scores have values under the wrong
  column names" (#8, closed) - fixed in code and backfilled.

### ESPN's `possessions` counts every turnover twice before 2013

- **What ESPN does:** publishes a `possessions` figure in `team_season_stats`
  that double-counts turnovers for the pre-2013 seasons.
- **Evidence:** 114 possessions a game in 1994, against a real figure around
  96. From 2009 onward the recomputation reproduces ESPN's own number exactly.
- **Does a refetch fix it?** **No, proven by the 2026-09-11 fresh pull**
  (`team_season_stats` reproduced exactly).
- **How we handle it:** possessions are recomputed rather than read
  (`query/team_metrics.py`); neither input is taken as stored.
- **Tracked in:** no action needed — handled where the data is read.

### 2008's team rebound columns hold something other than rebounds

- **What ESPN does:** serves the 2008 team box line with `offensiveRebounds`,
  `defensiveRebounds` and `totalRebounds` all wrong, while every other column in
  the row is right. A different fault from 2018's, in a different season, and
  rebounds only.
- **Evidence:** measured 2026-09-14 over non-empty regular-season rows.
  `offensiveRebounds` equals the player-box sum in **188 of 2,460** rows,
  against 2,458 of 2,460 in 2007 and 2,454 of 2,460 in 2009;
  `defensiveRebounds` in **1 of 2,460**, against 2,453 and 2,458. The means say
  the same (2007 → 2008 → 2009): OREB 11.122 → **8.364** → 11.039, DREB 29.933
  → **11.200** → 30.256, totalRebounds 49.638 → **61.543** → 49.470. The player
  rows are fine — the player rebound sum is 41.98 a game, between 2007's 41.05
  and 2009's 41.29 — and 2008's `assists`, `steals`, `blocks` and `fouls` each
  match their player sums in 2,443 to 2,460 of 2,460 rows, so nothing else in
  the row moved. The team total sits **19.57** a game above the player sum,
  against about 8.2 in every neighboring season — and the arithmetic is exact:
  `totalRebounds` equals the player rebound sum plus the row's own stored OREB
  and DREB in **2,452 of 2,460** rows, so whatever those two columns hold is
  being added to the total on top of the players' rebounds. The **postseason is
  clean** (172 rows: 49.55 total, 11.08 offensive, 29.58 defensive), so the
  fault is the 2008 regular season alone.
- **What the stored columns hold.** `defensiveRebounds` is the team's real
  OFFENSIVE rebounds - it equals the player-box offensive sum in **2,458 of
  2,460** rows. `offensiveRebounds` is the rebounds credited to the team rather
  than a player: it means **8.36** a game, against a total-minus-players gap of
  8.59 in 2007 and 8.18 in 2009, and it matches a play-by-play count of
  player-less rebounds in 461 of 2,454 rows, the same weak rate the gap itself
  manages in 2007 (418) and 2009 (507). So the total is the players' rebounds
  plus the team's, plus the offensive boards a second time.
- **Does a refetch fix it?** **No.** `271107026` refetched on 2026-09-16 still
  serves Cleveland `totalRebounds` 70, `offensiveRebounds` 8,
  `defensiveRebounds` 15 - and even the box score's own totals line reads
  REB 23 / OREB 8 / DREB 15, beside player rows summing to 47 / 15 / 32.
- **How we handle it:** `fetch/repairs/team_box_repair.py` rebuilds the three columns
  at load time for the 2008 regular season: the splits from the player sums,
  and `totalRebounds` as the player rebound sum plus the stored
  `offensiveRebounds` (the team figure), so 2008 follows the same definition
  as the seasons either side. Rebuilt means: OREB 11.20, DREB 30.78, total 50.34.
- **Tracked in:** no action needed - repaired at load time.

### 1990 Finals Game 5 is served with the wrong home team and winner

- **What ESPN does:** serves `100614008`, Detroit's 92-90 title-clinching win
  at Portland on 14 June 1990, as Detroit at HOME scoring 90 and Portland the
  winner with 92.
- **Evidence:** summary refetched 2026-09-16: `home DET 90 winner False`,
  `away POR 92 winner True`, no linescores, no venue. The stored `games` row
  matches it field for field, so it is not the parser. The 1990 Finals reads
  3-2 from the stored winners against a real 4-1; no other Finals from 1989 to
  1996 is miscounted. 1988-1992 has no box scores or plays to cross-check
  against. The home/away flags, scores and winner flag agree with each other
  (a 90-92 away win); only the two team ids sit on the wrong competitors, and
  the event id encodes Detroit as home the same wrong way.
- **Is it the only one?** Every postseason pairing in `real_games` (570 series)
  was checked on 2026-09-16 for a series that ends when one team reaches the
  wins it needs and for home games in that era's format (2-2-1 first rounds
  through 2002, 2-2-1-1-1, 2-3-2 Finals 1985-2013). This game is the only
  failure outside 2001, whose failures are all games ESPN is missing. The
  1988-1992 regular seasons cannot be checked the same way: `real_games` holds
  only 28 of their games.
- **Does a refetch fix it?** **No** (above).
- **How we handle it:** `fetch/repairs/game_repair.py` swaps the two team ids at load
  time (and `team_box_stats.home_away`), keyed on the event id and only while
  the row still holds what ESPN serves.
- **Tracked in:** no action needed - repaired at load time.

### The team `totalRebounds` column stops including team rebounds in 2022

- **What ESPN does:** through 2020 the team box `totalRebounds` is the players'
  rebounds plus the team's own — the ones credited to no player; from 2022 it is
  exactly `offensiveRebounds + defensiveRebounds`, with the team rebounds gone.
  2021 is half and half. The column name does not change, so nothing marks the
  season the definition moved.
- **Evidence:** measured 2026-09-14, re-measured 2026-09-17 against the same
  warehouse (`totalRebounds` = `offensiveRebounds + defensiveRebounds` in
  `team_box_stats`, regular season, `fieldGoalsAttempted IS NOT NULL`): equal
  in 0 to 9 of about 2,200-2,460 rows a season from 1993 to 2018, then 332 of
  2,460 (2019), 314 of 2,118 (2020), 1,158 of 2,160 (2021), and **every row**
  (2,460-2,462 of 2,462) from 2022 through 2026. `offensiveRebounds` and
  `defensiveRebounds` are never NULL in any row `totalRebounds` is not, in any
  season, in either season type. The average gap (`totalRebounds` minus the
  split sum) closes the same way: +8.07 a game in 2018, +7.30 in 2019, +7.10 in
  2020, +3.66 in 2021, **+0.00** from 2022 - the postseason moves the same way
  but one season EARLIER: its 2020 gap is still 7.95 (2 of 166 games matched),
  and by 2021 it has already reached **+0.00** (170 of 170), a full season
  before the regular season gets there.
- **`team_season_stats` carries the SAME fault under a DIFFERENT column, and
  is clean under a third.** Its season-total `totalRebounds` column (raw,
  divided by `gamesPlayed`) reproduces the exact numbers this entry's title
  names: 53.17 rebounds a game in 2020, 49.00 in 2021, 44.45 in 2022. But its
  `avgRebounds` column - a separate, already-averaged figure ESPN publishes
  alongside it - is NOT this fault: measured 2026-09-17, `avgRebounds` equals
  `avgOffensiveRebounds + avgDefensiveRebounds` (rounded) in 974 of 975
  team-seasons from 1994 to 2026, 2008 included (the one miss, team_id `5` in
  2021 at 42.75 vs 42.749998, is float rounding at the 6th decimal, not a real
  disagreement), with no NULLs and no drop across 2021-2022 (44.3 in 2021,
  44.45 in 2022). So `team_season_stats` holds one column with this
  fault (`totalRebounds`, the season total) and one without it (`avgRebounds`)
  - a second instance of "the column name does not change, so nothing marks
  which one moved," this time between two columns in the same row rather than
  between two seasons of the same column.
- **Does a refetch fix it?** **No** — a change of definition, not a bad value.
- **How we handle it:** `query/conditions.py`'s `_team_games` and `_TEAM_LINE`
  (which feed `player_splits` and `streak` for a team subject) read
  `offensiveRebounds + defensiveRebounds` instead of `totalRebounds`, which
  substitutes cleanly (see the NULL claim above) and is comparable in every
  season. `query/team_metrics.py`'s `TEAM_METRICS["rebounds"]` (`team_stat`,
  `team_leaderboard`) needed no change - it already reads `avgRebounds`, which
  this entry's second bullet shows was never exposed. The raw
  `team_season_stats.totalRebounds` column is unread by any template and
  reachable only through the SQL agent's `run_sql` tool - see ISSUES.md, "The
  SQL agent can read a team-rebounds column with the 2021/2022 discontinuity".
- **Tracked in:** fixed in `association.query.conditions` (`_team_games`,
  `_TEAM_LINE`); the `run_sql` exposure of `team_season_stats.totalRebounds`
  is tracked in ISSUES.md.

### `pointsInPaint` is -1 before 2009, and two lead columns exist only in 2026

- **What ESPN does:** fills the team box `pointsInPaint` with **-1** rather than
  leaving it empty, for every season through 2008 and again for all of 2018.
  `leadChanges` and `leadPercentage` are columns it has only just started
  publishing.
- **Evidence:** 41,417 team rows hold `pointsInPaint = -1` — every non-empty row
  from 1993 to 2008 (2,358 in 1994, 2,632 in 2008) and every one of 2018's
  2,280. `fastBreakPoints` and `turnoverPoints` never carry the sentinel.
  `leadChanges` and `leadPercentage` are non-null in 2,018 of 86,988 rows: 2 in
  2020 and 2,016 in 2026. Note the two tables use different sentinels for the
  same gap — `team_season_stats` uses 0 for the same era (see the docstring of
  :mod:`association.query.team_metrics`), `team_box_stats` uses -1.
- **Does a refetch fix it?** Not tested.
- **How we handle it:** 2018's are set to NULL by
  :mod:`association.fetch.repairs.team_box_repair`, because that season's whole block is
  displaced. Nothing handles the pre-2009 ones.
- **Tracked in:** ISSUES.md, "`pointsInPaint` is -1 for every team-game before
  2009".

### ESPN's career endpoint copies regular seasons into the postseason

- **What ESPN does:** files some regular seasons a second time as that player's
  postseason, producing playoff lines for runs that never happened.
- **Evidence:** Eddy Curry has 527 "playoff games" across 11 postseason rows in
  `player_season_stats` — seven regular seasons each filed twice. Across the
  table, the deduplicating view drops **436 of 7,941 postseason rows**, which
  is **340 of 7,845 player-seasons**. The two units are easy to conflate, and
  were: re-measured 2026-09-11 and again 2026-09-16, 436/7,941 is the row
  figure and 340/7,845 the player-season figure.
- **Does a refetch fix it?** **No, proven by the 2026-09-11 fresh pull**, which
  reproduced `player_season_stats` exactly apart from 13 `position` values.
- **How we handle it:** `player_season_stats_deduped` drops a postseason line
  claiming more than 28 games (four best-of-seven rounds) or repeating that
  season's regular-season games and points exactly. Every real run checked was
  kept. **Read the deduped view for postseason lines; the raw table still has
  them.**
- **Tracked in:** no action needed. The unit-confusion docs bug this pointed to
  was ISSUES.md #43, "Three wrong statements in the docs," fixed 2026-09-16 (see
  ISSUES.md #93's note that both comments now give the re-measured 436/7,941
  and 340/7,845 figures); the dedup itself needed no further action either way.
- **Seen elsewhere (2026-10-20):** a commercial ESPN scraper's FAQ documents the same leak as a known quirk ("a run asking for the postseason may occasionally include a regular-season game ... filter on each row's season_type yourself"); nobody names the cause.

### `disqualifications` in the season table undercounts foul-outs
ESPN's career endpoint carries a `disqualifications` total per season, and it
does not agree with its own box scores. Victor Wembanyama (athlete 5104157):
`SELECT season, season_type, count(*) FROM player_box_stats WHERE athlete_id =
'5104157' AND fouls >= 6 GROUP BY 1, 2` returns one game in 2024 and two in the
2026 regular season - three foul-outs - while
`player_season_stats.disqualifications` is 1 for 2024 and 0 for 2025 and 2026.
Measured 2026-09-21 on one player; how widely the column is short is not yet
measured. Count foul-outs from the box score.

### Traded players' combined season rows disagree with their own stints

- **What ESPN does:** returns a combined (team-less) season line for a traded
  player that does not equal the sum of that season's stints — sometimes
  copying a single stint, sometimes all NULL.
- **Evidence:** re-verified 2026-09-11: of 2,062 combined rows (`team_id`
  NULL), **26** disagree with the sum of that season's stints. 6 are entirely
  NULL (Moses Malone 1977, James Edwards 1978 and 1983, Bill Laimbeer 1982,
  Danny Schayes 1983, Sleepy Floyd 1983). 12 from 1996 copy a single stint,
  losing 3,042 points between them — Eric Murdock's combined row reads 9 games
  and 62 points against stints totaling 73 and 647. Jevon Carter 2023 drops a
  1-game stint. 7 have NULL points because a stint's totals are NULL.
- **Does a refetch fix it?** **No, proven by the 2026-09-11 fresh pull**, which
  reproduced every one of these rows.
- **How we handle it:** before 2026-09-15, `player_season_stats_deduped` and
  the leaderboard's `dedup_traded` both *preferred* the combined row, which
  meant the wrong line was the one that showed. `fetch/repairs/season_totals_repair.py`
  now rebuilds a combined row from its own stints at load time wherever the
  two disagree, so every reader sees the summed line rather than ESPN's. 19
  rows as of 2026-09-15. `avgMinutes` is NULLed on a rebuilt row: it has no
  season total behind it and both approximations were fitted and rejected (81%
  and 61% exact).
- **Tracked in:** no action needed — repaired at load time. ISSUES.md, "One
  rule, two hand-maintained copies: the traded-player dedup" (#83) tracks the
  separate risk that the "prefer the combined row" rule is still hand-written
  in two other places (`player_season_stats_deduped` and `dedup_traded`).

### `games` carries placeholder, duplicate and phantom rows

- **What ESPN does:** serves three distinct kinds of junk row alongside real
  games, all of which look like games.
- **Evidence:**
  - **Placeholders** — 134 regular-season rows with no score and no winner
    (1999: 50, 2000: 82, 2001: 1, 2002: 1), **133 of which involve Chicago**.
    Most are stamped 16:00Z or 17:00Z beside the real game, e.g. `400216711`
    (1999-02-05 UTAH v CHI 0-0) next to `190205026`. Their opponents are often
    team ids that do not exist in `teams` at all (`1202`, `1300`).
  - **Duplicates** — the same game under two event ids. 2003-01-04 DAL-PHI
    102-83 is stored as both `230104006` (17:30Z) and `400222658` (18:30Z),
    same teams, same score, one hour apart.
  - **Phantoms that carry a winner** — a date-only stamp, no PLAYER box rows,
    often a team id missing from `teams`: `131205075` (team 75, filed under
    *both* 1993 and 1994), `150611014` (MIA-ORL, actually Houston's 1995 Finals
    Game 3, and Miami has no 1995 postseason), `170429031` and `170501031`
    (team 31), `171209083` (team 83), `190612021` (PHX-POR),
    `200422100`/`200424100`/`200505100` (team 100) and `200501028` (a copy of
    TOR-NY). They make 1994 and 1998 one game long against `team_season_stats`,
    by exactly 225 and 175 points.
  - **A date-only stamp is `T04:00Z` OR `T05:00Z`** — midnight US Eastern under
    EDT and under EST. This entry read "`T04:00Z`" until 2026-09-14, which is
    four of the eleven phantoms short: `131205075`, `171209083` and the two
    1992 team-75 rows are winter games and carry `T05:00Z`.
  - **The date-only stamp is not only a phantom marker.** ESPN stores every
    1988-1992 game (and 12 more in 2000-2001) with no real tip time, at
    midnight Eastern, and for these the written date genuinely IS the game
    date - re-measured 2026-09-16, `real_games` holds **379** `T04:00Z` rows in
    1988-1992 alone (1988 RS 11 / PO 62, 1989 PO 72, 1990 PO 68, 1991 RS 8 / PO
    73, 1992 RS 9 / PO 76). A fixed five-hour shift meant for a real tip time
    moved every summer (`T04:00Z`, EDT) one to the day BEFORE, and did so until
    2026-09-16: `nba/season.py` now reads the real Eastern clock, which puts all
    391 (these 379 plus 2000-2001's 12) on their written date - 318 of 318
    whose old-format event id encodes the date agree with it. The same stamp
    in 2026 is not date-only: its ten `T04:00Z` rows all fall in November-March,
    where that is a real 11pm EST tip, and the clock dates them the day before.
  - **Every `games` row has `team_box_stats` rows**, phantoms and placeholders
    included — measured 2026-09-14, 43,494 of 43,494 (both figures now read
    43,504 of 43,504, +10 since the 2000 playoff discovery pass, `72b599c`,
    which added real games rather than junk ones and did not change the ratio).
    Only the PLAYER box is
    absent. This entry used to say the team `game_log` was safe "because it
    joins `team_box_stats`, which the phantoms lack"; that was wrong on its
    facts, and the log listed them. The 302 `team_box_stats` rows belonging to
    the 151 junk rows are **entirely NULL** — 0 of 302 carry rebounds or field
    goals — so nothing that SUMS that table was ever inflated by them; what
    they did was make the rows exist for a join to find.
  - **No other table has rows for them.** `player_box_stats`, `plays` and
    `shot_chart` hold **0** rows against the 151 dropped events, which is why
    every player-level path was already immune.
  - **"No box score" is not by itself evidence of a phantom.** All 595 games
    from 1988-1992 are stored date-only and have no player box score, because
    ESPN publishes none before 1993-94 — and 30-odd real games from 1994 on
    have no box score either (the whole 1997 ECF, the 1995 Finals Game 5, 1996
    SAC-SEA, 1998 UTAH-HOU). Every one of those real games carries a real tip
    time; only the phantoms carry both a date-only stamp and no box score in a
    season that has box scores.
  - **Team ids absent from `teams`**, re-counted 2026-09-11: `1202` (7 rows,
    1999-2000), `75` (6 rows, 1992-1994), `1300` (3, 1999-2000), `100` (3,
    2000), `31` (2, 1997), `125` (1, 1988), `83` (1, 1998).
- **Does a refetch fix it?** **No, proven by the 2026-09-11 fresh pull**, which
  reproduced `games` exactly — placeholders, duplicates and phantoms included.
- **How we handle it:** one shared filtered list. `real_games`
  (`fetch/repairs/real_games.py`) is built at load time and keeps 43,343 of the 43,494
  rows (now 43,353 of 43,504, +10 each since the 2000 playoff discovery pass,
  `72b599c` — the 151-row gap is unchanged); `head_to_head`, `conditions`,
  `team_metrics.TEAM_GAMES_SQL`, the team
  `game_log` and `team_quarter_points` all read it instead of `games`. It does
  NOT collapse season 1993, which is a phantom SEASON rather than a phantom row
  — that stays with `nba/coverage.py` and the cross-season `QUALIFY` in
  `TEAM_GAMES_SQL`. Until 2026-09-14 each path filtered a different subset:
  `TEAM_GAMES_SQL` dropped placeholders and same-day duplicates but kept every
  phantom that had a winner, `conditions` filtered only on
  `winner_team_id IS NOT NULL`, and `head_to_head` and the team `game_log`
  filtered nothing.
- **Tracked in:** ISSUES.md, "The SQL agent and the web health line still read
  raw `games`" — what remains after the load-time list.

### The 2026 shot chart holds more shots than the box score

- **What ESPN does:** logs every end-of-period heave in 2026's play-by-play,
  typed `Heave Jump Shot`, and does not credit a missed one as a field goal
  attempt in its own box score.
- **Evidence:** re-verified 2026-09-11 with free throws excluded — **1,165
  player-games** have more field goals in `shot_chart` than the box score's
  FGA, **1,207 extra shots** in total (Stephen Curry: **488** charted threes
  against **484** 3PA). Neither `plays` nor `shot_chart` holds a duplicate
  `play_id`. Measured 2026-09-29: 2026 is the only season with the type -
  1,153 `Heave Jump Shot` rows, none of them made - and leaving the missed
  heaves out leaves **61 player-games, 62 shots** over. Per player-game,
  attempts then agree with the box score 99.6% of the time against 95.8%.
- **Does a refetch fix it?** **No, proven by the 2026-09-11 fresh pull**
  (`plays` and `shot_chart` both reproduced exactly).
- **How we handle it:** the period line leaves a missed heave out of its
  attempts (`nba.period_line.period_line_sql`); the shot chart and shot-distance
  reads still count it.
- **Tracked in:** ISSUES.md, "The 2026 shot chart holds more shots than the box
  score" (#15).

### A play's type does not always say what the box score counts it as

- **What ESPN does:** types some plays in words a box score column does not
  use, and splits one event into two plays. Five shapes matter to anything
  that rebuilds a line from `plays`:
  - `Traveling` is a turnover whose type does not say "turnover" (the other
    turnover types do): of the 1,289 2026 player-games one turnover short of
    the box score when counting `%Turnover%` types, 1,366 plays of the type
    fall in those games.
  - `Shooting Block` (2005-2018), `Personal Block` (2011-2017) and
    `Offensive Charge` (2011-2026) are personal fouls whose types never say
    "foul".
  - An offensive foul is two plays, `Offensive Foul` and `Offensive Foul
    Turnover`: the first is the foul, the second the turnover, and counting
    both as fouls double-counts.
  - A play's type can say the opposite of what happened, and its text is
    then right: 2018 types 436 real turnovers `No Turnover` ("Andre Drummond
    turnover"; 104 more in 2019, 54 in 2020), beside the 23 plays in
    2013-2017 whose text really is "Tyler Zeller no turnover Ray Allen" (an
    overturned call), and types 89 fouls `Not Available` ("Isaiah Taylor
    personal blocking foul"), every one of that type in 2018.
  - Before 2006 a play's second participant - the assister, the stealer, the
    blocker - is mostly absent: summed over a game, rebuilt assists equal the
    box score in about 31% of 2002-2005 player-games, steals about 51%,
    blocks about 69% (88%, 92% and 95% in 2006, 99%+ from 2007).
- **Evidence:** measured 2026-09-29 over every player-game 2002-2026 in a
  game the shot table covers (628,103), summed over all periods against the
  game's box score; the per-game gap is the load-time table `plays_complete`
  (`fetch/repairs/plays_complete.py`), and `scripts/check_period_lines.py
  --print-table` re-measures it per season and column. With the rules above,
  fouls agree with the box score in 99.0-99.9% of player-games from 2007
  (2015: 88.6% before `Shooting Block` was counted, 99.7% after), turnovers
  98.3-99.9% (2026: 95.2% before `Traveling`, 99.7% after).
- **Does a refetch fix it?** untested; it is how the play types are named,
  not a gap in a pull.
- **How we handle it:** `nba.period_line.period_line_sql` counts by these rules;
  `fetch/repairs/reconstructed_box` (the empty 2013-18 box scores) still uses
  the older `%Turnover%` / `%Foul%` rules.
- **Tracked in:** ISSUES.md, "The empty-box rebuild counts turnovers and
  fouls by the older rules".

### A team's play-by-play does not add up to its box score in six seasons

- **What ESPN does:** serves play-by-play that, summed over a whole game, is
  short of (or over) the same game's box score often enough that a team's
  per-quarter figure cannot be trusted in some seasons. A team-level check is
  stricter than a player one - one player's missing play breaks his team's
  game - so a season right in 99% of player-games is right in ~90% of
  team-games.
- **Evidence:** measured 2026-09-29 over 60,422 team-games 2002-2026 (both
  season types, a team box score, a game the shot table covers), each
  team's players' period lines plus its own plays summed over every period
  against `team_box_stats` (`scripts/check_team_period_lines.py`; the table
  is `team_games.TEAM_PERIOD_AGREEMENT`). 70 of 375 season-columns agree in
  under 90% of team-games; by cause:
  - **2002-2006: second participants and attempts.** Assists, steals and
    blocks agree in 0.0-2.2% of 2002-2005 team-games (the assister, stealer
    and blocker are mostly absent - "A play's type does not always say what
    the box score counts it as", above) and 77-80% in 2006. Field goal
    attempts agree in 70-80% of 2002-2006 team-games and free throw attempts
    in 68-88%: the plays are over the box by one free throw attempt in 500
    of 2005's 2,628 team-games ("Free Throw - 2 of 2" outnumbers "1 of 2" by
    146 that season) and short a field goal attempt in 325.
  - **2013 and 2016: made shots the plays do not hold.** The plays are short
    a made field goal against the box in 304 of 2013's 2,272 team-games
    (13.4%) and 985 of 2016's 2,310 (42.6%), while their own running score
    reaches the final score in 299 and 975 of those games: the points are
    scored, the shot that scored them is not a make. In 2016 it is typed a
    miss ("Kyle Korver misses three point jumper", the score rising by
    three); 2013's plays are also out of order around the gaps. Field goals
    agree in 83.1% (2013) and 56.7% (2016) of team-games, 2016 assists
    65.6%, 2013 rebounds 81.2%.
  - **2007-2008 turnovers, 2018 fouls: plays that are not there.** In 2007,
    434 player-games' rebuilt turnovers differ from the box score, 380 of them
    one short, and none of those players' plays that the rules leave out is a
    turnover; in 2018, 481 player-games are still a personal foul short once
    the mislabeled types above are read. Team turnovers agree in 86.2% (2007)
    and 89.4% (2008) of team-games, 2018 fouls in 83.2%.
- **Does a refetch fix it?** **No - tested 2026-10-20** on `400827996` (TOR at
  NYK, 2016-02-22, Toronto 37 made field goals in the box and 24 in the
  plays): ESPN's summary served the same 477 rows the warehouse holds, row
  for row. The fault is at the source.
- **What the 2016 fault is (measured 2026-10-20, the lead):** the rows are
  ABSENT, not mistyped. Toronto's running score steps with no row to explain
  it (28 at 9:48 of the 2nd, 32 on the next row at 8:19; 34 then 36; 37 then
  39) - a made shot, its assist and its rebound simply missing - and the
  misses are missing too: the box's attempts exceed the plays' shot rows in
  nearly every 2016 team-game (4-12 short), where 2015 and 2017 agree.
  Season-wide: 984 of 2,458 non-empty team-games are short a make (2,852
  makes), and by player-game the figures are COMPLETE (box equals plays) for
  87.6% on points, makes and free throws (2015: 98.3%, 2017: 96.5%), 99.3%
  on rebounds and 90.6% on assists; by team-quarter, 6,107 of 8,552 carry
  no missing point against the linescore and the rest are short by a known
  amount (1,315 short exactly 2, 453 exactly 4). Two repairs measured and
  rejected: a "miss" row whose score steps by the shot's value (#278's
  proposal) recovers about 420 of the 2,852 and makes 2015 and 2017 WORSE
  (the running score lags a row on a few percent of rows, so it fires on
  real misses); the simulation branch's rebuild meets the same fault and
  excludes 2013 and 2016 from its estimates. What recovers: a player's
  period figure is exact wherever his GAME figure is complete, which is the
  box score's to say per stat (and all six 2016 games behind the yardstick's
  F028, F058 and F059 are complete for Jokic, Barnes and Durant on points,
  makes, rebounds and assists); a team's period points are the linescore's;
  a team's missing makes per quarter are an integer partition of the
  linescore's gap, the box's missing 2s and 3s and each short player's own
  missing 2s and 3s - unique in some games, bounded in the rest.
- **Seen elsewhere (searched 2026-10-20):** nobody has written the fault up
  as absent rows. The one project loading the same feed at scale,
  sportsdataverse's hoopR/sportsdataverse-py, landed a running-score rebuild
  in August 2026 (hoopR PR #237, sportsdataverse-py PR #830) for late-keyed
  rows that ESPN never re-bases (401766458 ends 119-95 against 120-95),
  stale duplicated rows (hoopR issue #146, 401616465: part of a period
  recorded twice), neutral-site home/away swaps, and made free throws
  shipped with ``scoreValue: 0`` across 2013-19 (400829116, a 2016 game:
  counted by its text here, so unaffected); its sweep rebuilds the final
  from the scoring plays in 653 of 2016's 1,317 games and falls back on 661,
  the outlier among its seasons, with no explanation offered - the same
  count as the simulation branch's 657 of 1,315 and this entry's 984 short
  team-games, seen from the score's side. A second source that covers
  2015-16 and 2012-13: stats.nba.com's play-by-play and shot details from
  1996-97 (archived with playoffs at github.com/shufinskiy/nba_data), the
  candidate for filling the absent rows under Phase 8.
- **How we handle it:** a team's per-quarter points are its linescore's; any
  other team column is caveated with its season's measured agreement and
  refused under 90% (`compose.periods._team_quarter_points_rebuilt`). A
  player's period figure, in every season, counts every game and bounds
  each column it shows by what the plays miss of the box score in each game
  - the load-time table `plays_complete` (`fetch/repairs/plays_complete.py`),
  the gap per player-game and per column - naming the games
  (`player_games.period_counted`); where more than one game in ten of those
  read miss in a column asked for, it refuses by the column and the share
  (`player_games.PERIOD_MISSING_ABOVE`, Jeff's ruling of 2026-10-23).
- **Tracked in:** ISSUES.md, "A quarter or half is answered for a player or
  a team, and for nobody else".

### 2018's `teamTurnovers` is not the game's own

- **What ESPN does:** fills the 2018 team box `teamTurnovers` with a value
  that averages right (0.60 a game, against 0.59 in 2017 and 0.55 in 2019)
  but is not that game's count.
- **Evidence:** measured 2026-09-29 against the turnovers the plays charge to
  the team itself (shot-clock, 8-second and the rest - `plays` rows with a
  `team_id` and no athlete): equal in 986 of 2018's 2,280 team-games
  (43.2%), and equal to the OPPONENT's in 965 - no better than chance -
  against 99.9-100% in 2016, 2017 and 2019. `fetch/repairs/team_box_repair.py`
  keeps the column, on the reasoning that "nothing proves [it] wrong"; this
  does.
- **Does a refetch fix it?** untested.
- **How we handle it:** `scripts/check_team_period_lines.py` checks a 2018
  team's turnovers on the players' share alone (`team_games.TEAM_PERIOD_BOX`).
  The column itself is still stored and served as ESPN sent it.
- **Tracked in:** ISSUES.md, "2018's `teamTurnovers` is kept though it is not
  the game's".

### Team box scores disagree slightly with player-box sums in some seasons

- **What ESPN does:** publishes a team line and player lines for the same game
  that do not quite add up, in a handful of games a season. Which side is wrong
  is not known.
- **Evidence:** re-verified 2026-09-11 over non-empty regular-season rows —
  2019: `assists` agrees in 2,436 of 2,460, `steals` in 2,445, `turnovers` in
  2,440, `blocks` in 2,459. 2021: `blocks` in 2,139 of 2,160, `steals` in
  2,142, `assists` in 2,158, `turnovers` in 2,137. 2026: `assists` in 2,450 of
  2,462, `steals` in 2,459, `blocks` in 2,461, `turnovers` in 2,458.
- **Does a refetch fix it?** **No, proven by the 2026-09-11 fresh pull.**
- **How we handle it:** nothing. No template reads the team columns in a way
  that surfaces it yet.
- **Tracked in:** ISSUES.md, "Team box scores disagree slightly with player-box
  sums in 2019, 2021 and 2026" (#54).

### A NetPoints date is not an ESPN date

- **What ESPN does:** names each daily NetPoints file for the **US Eastern**
  date the games were played on, while storing a **UTC** tip timestamp in
  `games` that rolls over to the next day for anything tipping after 7pm
  Eastern. The two conventions are both internally consistent and cannot be
  matched on the calendar day.
- **Evidence:** matching on the UTC date meant choosing between `date + 1` and
  `date`, and *both orderings are wrong for some real schedule*: `date`-first
  steals a back-to-back's first night, `date + 1`-first steals the next night,
  after which that night's own file claims the same game again. 505 doubly
  claimed team-games since 2019, 611 disagreeing `(event_id, athlete_id)` pairs
  in 2026's `net_points_player_game` alone, with no error anywhere — the row
  count looked right and every event_id was a real game the player really
  played in. Separately, four games in late February 2020 are stored hours from
  when they were played (Detroit at Portland, a 6pm Pacific tip, is recorded as
  `2020-02-24T12:00Z`), so their Eastern date is meaningless while their stored
  date is still right. 126 `(team, UTC date)` keys were shadowed in the
  NetPoints era by ESPN clock errors putting two of one team's games on one
  date.
- **Does a refetch fix it?** **Not applicable** — this is a convention
  mismatch between two of ESPN's own products, not a bad value.
- **How we handle it:** `NetPointsGameIndex` (`fetch/parse.py`) reads the
  game's own Eastern date off the timestamp (`season.eastern_date`, the real
  Eastern clock - it was a fixed five-hour shift, which is identical for every
  real tip and wrong only for date-only stamps), does **one exact lookup** since a team
  plays at most one game per Eastern date, resolves a date holding two of one
  team's games to **neither**, and keeps the UTC window as a fallback in the
  old order for the February 2020 games. The daily file's `pts` column is
  dropped by the parser deliberately, which makes it a free independent
  cross-check that a row landed on the right game;
  `scripts/check_net_points_games.py` runs that over a whole season.
- **Tracked in:** no action needed — fixed in `f152b5e`.

### The playoff round and the series' game number

- **What ESPN does:** labels a postseason game's place in its series in
  every season, and its round only from 2004. Each game summary's header
  competition carries a `series` list whose `playoff` entry (`"NY leads
  series 3-2"`, `competitors[].wins`) is as of that game, so the two wins
  summed are its number in the series - served for every postseason on
  record (the 1989 playoffs on). The round is named by the scoreboard's
  competition `type.abbreviation` (`RD16`, `QTR`, `SEMI`, `FINAL`) from
  2004, by the summary's `gameNote` / the scoreboard's `notes[].headline`
  as "PLAYOFFS" or "FINALS" in 2004-2008 and as the round and game ("NBA
  FINALS - GAME 7", "West 1st Round - Game 1", "EASTERN CONFERENCE
  SEMIFINALS - GAME 1") from 2009. Before 2004 the type is `STD` and there
  is no note: ESPN names no round. Two 2013 and 2015 East semifinal series
  are typed `STD` though their notes name the round.
- **Evidence:** measured 2026-10-17 through `association.fetch`'s own client
  (lane p6-round): every postseason day's scoreboard 1989-2026 (1,627 days,
  3,006 postseason events) and a first-round and a Finals summary per
  season. The wins summed equal each game's place by date within its series
  in `real_games` on all 3,006; the bracket's round (below) agrees with the
  competition type on all 1,915 typed games and with the note on all 1,610
  that name a round, none disagreeing. Every postseason 1988-2026 in
  `real_games` holds 15 series, 8, 4, 2 and 1 by round, both teams of each
  placing it alike; rounds 1-3 are played inside one conference
  (`team_alignment`, 2,861 games) and the Finals across. The 2001 series
  ESPN serves short (DATA.md, "The 2000 and 2001 playoffs stop before the
  Finals") are short in its series counts too: its one 2001 Finals game
  reads "LAL lead series 1-0".
- **Does a refetch fix it?** A pull since 2026-10-17 writes `games.series_game`
  (the wins summed) and `games.series_note` (the note as served); a tree
  pulled before has neither until `scripts/backfill_series_games.py`
  re-fetches its postseason summaries (3,022 on disk).
- **How we handle it:** `real_games` places each postseason game
  (`fetch/repairs/real_games.py`): `playoff_round` is the series' place
  among each team's series by the day it opened (NULL where the two teams
  disagree), `series_game` ESPN's count where the game carries it and its
  place by date otherwise, `playoff_conference` the two teams' shared
  conference in rounds 1-3. `scripts/check_playoff_rounds.py` holds the
  bracket to ESPN's labels on a built warehouse.
- **Tracked in:** ISSUES.md, "A named playoff round is refused" (#10).

### Play-in games are not in `games` at all

- **What ESPN does:** the schedule endpoint the pull reads serves regular
  season and playoffs; the play-in tournament (since 2021) is in neither.
- **Evidence:** measured 2026-10-15 (the feed sample's keyer, re-run by the
  lead): from 2021 on, no postseason pairing in `real_games` has fewer than
  four games, and no game falls on the 2023 play-in dates (April 11-14, 0
  of 0); `net_points_player` holds 545 `PlayIn` rows for the same seasons.
- **Does a refetch fix it?** Yes, with a request the pull does not make
  (probed 2026-12-19): the play-in is its own SEASON TYPE, 5 ("Play-In
  Season", `seasons/{year}/types/5`, six events in 2025). The scoreboard
  serves the games by date with `season.type` 5 (2025-04-15: ATL @ ORL
  `401766458`, MEM @ GS `401766459`; 2021-05-18: CHA @ IND, WSH @ BOS), each
  with a note naming the seeds. The pull asks for types 2 and 3 only.
- **How we handle it:** nothing - a play-in game is in no answer. Tracked in
  ISSUES.md ("Play-in games are in no answer").

### `player_season_stats.doubleDouble` is 0, not NULL, in every season before 1993-94

- **What ESPN does:** serves a 0 double-double count on every pre-1994
  season line where it has no count (the 152 short career files above lack
  the column instead).
- **Evidence:** measured 2026-10-15: the regular-season sum of
  `doubleDouble` is 0 for 1990, 1991, 1992 and 1993 against 2,474 in 1994
  and 2,259 in 1995; Karl Malone's 1988 line reads 0 beside 12.0 rebounds a
  game.
- **Does a refetch fix it?** Not tested.
- **How we handle it:** nothing yet; tracked in ISSUES.md ("A double-double
  count reaching before 1994 reads ESPN's zeros").

### `player_season_advanced_stats` holds 0.0 game score where the box scores were empty

- **What ESPN does:** nothing - the table is built here from box scores, and
  a season whose box scores are the empty Chicago and New Orleans ones gets
  a game score of 0.0 with NULL true shooting and usage.
- **Evidence:** measured 2026-10-15: 762 rows with `avg_game_score = 0.0` and
  `ts_pct` NULL; DeMarcus Cousins 2018 reads 48 games played, NULL ts_pct,
  NULL usage_pct, 0.0 game score.
- **Does a refetch fix it?** Not applicable - the build's.
- **How we handle it:** tracked in ISSUES.md ("A game score over empty box
  scores reads 0.0"); the fix is NULL where no box score was read.

### 31 real games from 1994 to 2000 lack a full linescore

- **What ESPN does:** serves fewer than four period scores for one side or
  both.
- **Evidence:** measured 2026-10-15 (`len(home_linescores) < 4 or
  len(away_linescores) < 4`): 5 games in 1994, 1 in 1995, 5 in 1996, 11 in
  1997, 5 in 1998, 4 in 2000; none after 2000 by this measure (the keyer's
  looser count found 37 through 2005).
- **Does a refetch fix it?** Not tested.
- **How we handle it:** a quarter, half or overtime read over those games
  cannot see them; tracked in ISSUES.md ("A period read cannot see the 31
  games without a full linescore").

### Isiah Thomas has no postseason line in `player_season_stats`

- **What ESPN does:** the career endpoint serves his 13 regular seasons
  (1982-1994) and no playoff line, though he played in nine postseasons.
- **Evidence:** measured 2026-10-15: `athlete_id = '3507'` has 13 rows, all
  `season_type = 2`.
- **Does a refetch fix it?** Not tested.
- **How we handle it:** nothing; one player, recorded so a playoff question
  about him is not mistaken for a reader fault.

### `player_box_stats.plusMinus` is 0, never NULL, on every played row before 2008-09

- **What ESPN does:** serves a plus-minus of 0 for every player who played,
  in every box score before the 2008-09 season; real values start in 2009.
- **Evidence:** measured 2026-10-15 (the feed sample's keyer, re-run by the
  lead): of the rows with real minutes, 26,424 in 2006, 26,436 in 2007 and
  26,502 in 2008 have a non-zero plus-minus in none; 24,544 of 26,235 in
  2009 and 25,105 of 26,312 in 2010 do. No row holds NULL. The first season
  with a non-zero value is 2009.
- **Does a refetch fix it?** Not tested; the value is what the endpoint
  serves for those seasons, as the team placeholder below is.
- **How we handle it:** nothing yet - a read of plus-minus before 2009 sums
  or ranks zeros as if they were figures. Tracked in ISSUES.md ("A plus-minus
  read before 2008-09 reads ESPN's zeros as figures").

### `standings.pointsFor` and `avgPointsFor` are 0 for every team from 1988 to 1993

- **What ESPN does:** fills wins and losses but no points in the standings
  of 1987-88 through 1992-93.
- **Evidence:** measured 2026-10-15: every team's `pointsFor` is 0 in each of
  the six seasons (23, 25, 27, 27, 27, 27 teams), with the wins real (62, 63,
  63, 63, 67, 62 the maxima); 0 of 27 teams in 1994 and 1995.
- **Does a refetch fix it?** Not tested.
- **How we handle it:** nothing reads a team's points from `standings` on
  purpose; tracked in ISSUES.md ("A team's points before 1994 may reach
  the standings' zeros") until the reads are checked.

### `player_season_stats` labels a pre-1993-94 season by the year it ENDS, unlike `games`

- **What ESPN does:** the career endpoint names 1988-89 "1989" (Patrick
  Ewing's 22.7 points per game sits under 1989), where the schedule
  endpoint names the same season 1988 ("Before 1993-94, ESPN labels a season
  by the year it STARTED", above). `standings` uses the ending year too.
- **Evidence:** measured 2026-10-15: `player_season_stats` holds 240 rows
  under 1988, 293 under 1989, 344 under 1990, 409, 464, 527 and 668 under
  1994 - a continuous survivor sample with no phantom year, so its labels
  are the ending-year convention throughout.
- **Does a refetch fix it?** Not applicable - a convention.
- **How we handle it:** a season line asked by year answers the right
  season; a read joining `player_season_stats` to `games` before 1994 by
  `season` is off by one year. Tracked in ISSUES.md ("A pre-1994 season
  named in a question reaches two different seasons by table").

### `team_season_stats.plusMinus` is a placeholder

- **What ESPN does:** returns -1.0 rather than a real plus-minus for much of
  the table.
- **Evidence:** re-measured 2026-09-11 — **828 of 1,503 rows** are exactly
  -1.0, not all of them as previously recorded.
- **Does a refetch fix it?** **No, proven by the 2026-09-11 fresh pull.**
- **How we handle it:** nothing reads it.
- **Tracked in:** ISSUES.md, "Columns that look wrong but that nothing reads"
  (#53).

---

## Labeling and conventions

### One player's display name ends in a space: "Nene "

- **What ESPN does** (found 2026-12-20, lane `p8-rulings`, the frozen
  warehouse): the `players` row for Nene (once Nene Hilario) holds
  `display_name` "Nene " with a trailing space, the only such row.
- **What we do:** nothing at load; `entities.FORMER_NAMES` names the row as
  it stands, and an answer prints the space (`ISSUES.md`).

These mislead rather than being wrong. Each is a convention ESPN applies
consistently, which is exactly what makes it dangerous: the data looks healthy.

### A season is named for the year it ends

- **What ESPN does:** labels 2023-24 as season `2024`.
- **Evidence:** consistent across every table from 1994 on. See `nba/season.py`.
- **Does a refetch fix it?** **Not applicable** — a convention, not a fault.
- **How we handle it:** `nba/season.py` is the single place that knows.
- **Tracked in:** no action needed.

### Before 1993-94, ESPN labels a season by the year it STARTED

- **What ESPN does:** switches labeling convention between 1993 and 1994. The
  postseason it files under 1990 is the 1991 playoffs.
- **Evidence:** re-verified 2026-09-11 — the postseason labeled 1988 runs
  1989-04-27 to 1989-06-13; 1989 runs 1990-04-26 to 1990-06-14; **1990 runs
  1991-04-25 to 1991-06-12, the 1991 Finals**; 1991 runs 1992-04-23 to
  1992-06-14; 1992 runs 1993-04-29 to 1993-06-20. From 1994 the label and the
  calendar year agree. Matched by label, "the 1991 playoffs" answered 1992's.
- **Does a refetch fix it?** **Not applicable** — a convention.
- **How we handle it:** **a postseason is selected by the calendar year it was
  played in, never by label** (`templates._season_games`,
  `team_metrics.games_scope`, `check_coverage.py`). That is exact for every
  season, because every postseason is played inside the year its season is
  named for.
- **Tracked in:** no action needed.

### Season 1993 is a phantom: its rows are a copy of 1994

- **What ESPN does:** answers `season=1993` and `season=1994` with the
  **identical** set of events, so 1993 looks like a complete season by every
  row count and is not the 1992-93 season at all. It is the labeling change
  above, seen from the other side.
- **Evidence:** re-verified 2026-09-11 — 1,185 distinct events under 1993,
  1,185 under 1994, and **1,185 shared**: a total overlap. Both run 1993-11-06
  to 1994-06-23. `player_box_stats` holds 28,195 rows under each label. It is
  the only duplicated pair in the warehouse — every other season's event ids
  are disjoint. It is confined to `games` and what derives from it;
  `standings` comes from a different endpoint and its 1993 rows are genuinely
  the 1992-93 season.
- **Does a refetch fix it?** **No, proven by the 2026-09-11 fresh pull**, which
  reproduced `games` exactly.
- **How we handle it:** `nba/coverage.py` declares 1993 a `phantom` rather than
  merely excluding it, so `check_coverage.py` can verify the duplication
  instead of reading a full-looking season as a floor set too high. **Joins
  over this era must key on `season` as well as `event_id`** — a game log that
  joined on `event_id` alone listed every 1993-94 player-game four times
  (112,780 rows for 28,195 games).
- **The duplication is not confined to the regular season.** Re-checked
  2026-09-23 while building `team_record`'s combined-season-types reading
  (ISSUES.md, F116): of the 1,185 events shared between `season=1993` and
  `season=1994`, 1,108 are regular-season and **77 are postseason** (the whole
  1994 playoffs) — every one of them double-labeled the same way, confirmed
  by `SELECT event_id FROM games WHERE season IN (1993,1994) AND season_type=3
  GROUP BY event_id HAVING count(distinct season) = 2` returning all 77. A
  count against the raw `games`/`real_games` tables that does not key on
  `season` as well as `event_id` double-counts these 77 games for EVERY team
  that played in the 1994 postseason, not only in the regular season the
  original entry above measured. Golden State alone has 2 such games among
  its road playoff games (`140429021`, `140501021`, both road losses to
  Phoenix) — raw, undeduped counts of GSW's all-time road postseason record
  read 105 games / 51-54 where the deduped figure (`team_games`'s own
  `QUALIFY ... ORDER BY season DESC`, `query/team_games.py`) reads 103 / 51-52.
- **Tracked in:** no action needed (regular season); the postseason extension
  is handled the same way `team_games` already handles the regular season -
  see ISSUES.md's F116 entry for where a raw, undeduped count was measured
  disagreeing with it.

### The NBA Cup final is stored as a regular-season game

- **What ESPN does:** files the in-season tournament final with `season_type`
  2 and no flag of any kind, though the league does not count it in the
  standings. It is marked only by being at a neutral site in Las Vegas.
- **Evidence:** re-verified 2026-09-11 — `401607495` (2024, LAL-IND, 123-109),
  `401734908` (2025, OKC-MIL, 81-97) and `401809839` (2026, NY-SA, 124-113),
  all `season_type` 2, `neutral_site` true, `venue_city` Las Vegas. Leaving it
  out makes the numbers agree: with it in, exactly the two finalists are a game
  off the standings in each of 2024, 2025 and 2026 (IND 47-35 in standings
  against a 47-36 tally, LAL 47-35 against 48-35, and so on for MIL/OKC and
  NY/SA); games-derived season points exceed `team_season_stats` by exactly the
  final's points (232, 178, 237). NetPoints names it explicitly — its
  `net_points_season_type` column carries an `IST Championship` value on 69
  rows, beside `Regular Season` (4,465), `Playoffs` (1,765) and `PlayIn` (545).
- **Does a refetch fix it?** **No, proven by the 2026-09-11 fresh pull.**
- **How we handle it:** `team_record` excludes it (`NOT cup_final`, derived as
  "the last Las Vegas game"). `conditions._Scope.where`, `head_to_head` and
  every box-derived player aggregate do not.
- **Tracked in:** ISSUES.md, "The NBA Cup final is counted as a regular-season
  game in most answers" (#11).

### The NetPoints tables disagree with each other about `season_type`

- **What ESPN does:** uses a different season-type convention in each NetPoints
  product.
- **Evidence:** `net_points_player` has its own **string** column
  (`net_points_season_type`), whose values are `Regular Season` (4,465),
  `Playoffs` (1,765), `PlayIn` (545) and `IST Championship` (69).
  `net_points_player_game` and `net_points_player_game_fingerprint` use the
  normal **numeric** 2/3. `net_points_player_fingerprint` has **no season_type
  column at all**.
- **Does a refetch fix it?** **Not applicable** — a convention.
- **How we handle it:** nothing central. **Filtering the string column with a
  numeric matches nothing, with no error** — this is the trap.
- **Tracked in:** no action needed; the rule is repeated in `AGENTS.md`.

### `points_attempted = 0` means unlabeled, not zero points

- **What ESPN does:** leaves its own shot-value label at 0 for whole seasons
  rather than omitting it, so the column reads as a real value.
- **Evidence:** re-verified 2026-09-11 — 0 for **every** shot of 2002 and 2003
  (218,635 rows in 2003 alone), 96% of 2022's, and 22.8% of 2010's field goals
  (48,621 of 213,554), which is within the 23-28% recorded for 2004-2012. Every
  one of those is a miss, so reading the label as a value gives a 72% field
  goal percentage. 2026 has no 0 rows at all. Filtering on it charted 38 of
  Stephen Curry's 751 threes in 2022, all misses; Kobe Bryant's 2003 threes
  came back as "No 3-point shots".
- **Does a refetch fix it?** **No, proven by the 2026-09-11 fresh pull.**
- **How we handle it:** **never filter `points_attempted` for a shot's value.**
  `nba.shot_value.SHOT_VALUE_SQL` derives it: the label where there is one, else
  `shot_type` for a free throw, else the description where it says "three
  point" or "two point", else — through 2012, whose descriptions name every
  three — a two, else the shot's position against the line. Counted against the
  box score it matches 99.6-100% of player-games from 2003 on and 99.3% in
  2022. 2002 does not get there (99.05%), so a two-or-three question about 2002
  is refused (`UNSEPARABLE_SHOT_VALUES`), and 2003 and 2022 answer with a note
  (`DERIVED_SHOT_VALUES`).
- **Tracked in:** no action needed.

### Shot coordinates measure y from the rim, not the baseline

- **What ESPN does:** puts the origin of `coordinate_y` at the rim. Assuming
  the baseline breaks nothing visibly — distances stay plausible, just three
  feet short, and a court drawn around the same wrong point looks
  self-consistent.
- **Evidence:** the rim is at `(25, 0)` (`nba.court.HOOP_X`, `nba.court.HOOP_Y`). Most
  shot descriptions carry their own distance ("makes 26-foot three point
  jumper"), and from 2002 through 2012 that distance equals
  `round(hypot(x - 25, y))` for all 1.3 million of them; later seasons agree to
  within a foot on 99.8%. With the old `(25, 5.25)`, Stephen Curry's 2026
  threes averaged 23.6 feet — inside a 23.75-foot line — where from the rim
  they average 27.6. One thing that looks like a counterexample and is not:
  from 2023-11-02 the descriptions run 0.64 feet short of the rim, as if it had
  moved; the coordinates did not, since the three-point line separates ESPN's
  own labels 99.93% of the time after that date and only 99.72% from a rim a
  foot out. **ESPN changed its prose, not its frame.**
- **Does a refetch fix it?** **Not applicable** — a convention, and it was our
  reading of it that was wrong.
- **How we handle it:** `court.py` holds the geometry in the data's own frame
  (`HOOP_Y = 0`, baseline at -5.25), and `SHOT_DISTANCE_SQL`,
  `BEYOND_THE_ARC_SQL` and `HAS_POSITION_SQL` live beside it so a shot and the
  lines it is judged against share one origin.
- **Tracked in:** no action needed. The method is worth keeping: **where a
  column has a sibling that restates it — a described distance, a box score's
  attempts — fit against the sibling before trusting a constant.**

### Free throws carry a court position from 2002 to 2018

- **What ESPN does:** gives every free throw a position under the rim for those
  seasons, and stops doing so afterwards.
- **Evidence:** re-verified 2026-09-17 — free throws with coordinates: 25,992
  of 25,992 in 2002 (this read "26,092 of 26,092" until then, which does not
  reproduce; the claim it was making - every 2002 free throw carries a
  position - does), 64,775 of 64,775 in 2010, 56,988 of 56,988 in 2018, then
  **93 of 60,813 in 2019, 0 of 52,906 in 2020 and 0 of 62,023 in 2026**. It
  stops for good after 2019: every season from 2020 on is a clean zero. So
  "has coordinates" never
  excluded them: an unfiltered chart drew them as shots, and Curry's 2010 shot
  distance averaged in all 200 of his free throws among 1,343 "attempts".
  Separately, `(0, 0)` — a point on the sideline — is used for 7,109 of 2002's
  shots and counts as no position.
- **Does a refetch fix it?** **No, proven by the 2026-09-11 fresh pull.**
- **How we handle it:** free throws are excluded by value rather than by
  missing coordinates, and a free-throw chart is refused rather than drawn as a
  dot.
- **Tracked in:** no action needed.

### `dnp_reason` is set on players who played

- **What ESPN does:** fills the did-not-play reason on box rows for players who
  were on the floor, so the column does not mean what its name says.
- **Evidence:** re-verified 2026-09-11 — of 1,100,170 box rows, 464,814 carry a
  `dnp_reason` and **382,435 of those are rows where `did_not_play` is false**;
  361,335 have real minutes. "COACH'S DECISION" accounts for 451,282 of all
  such rows, at 22.7 minutes on average. `did_not_play` is the field that
  actually says whether a player sat.
- **Does a refetch fix it?** **No, proven by the 2026-09-11 fresh pull.**
- **How we handle it:** only `fetch/parse.py` touches the column; nothing reads
  it.
- **Tracked in:** ISSUES.md, "Columns that look wrong but that nothing reads"
  (#53).

### NULL minutes mean "did not appear", and NULL `plusMinus` is a subset of them

- **What ESPN does:** omits minutes rather than sending zero for a player who
  did not appear, and omits plus-minus for some but not all of those rows.
- **Evidence:** **re-measured 2026-09-11, and the previously recorded
  relationship does not hold.** `plusMinus` is NULL on 156,918 rows (14.26%)
  and `minutes` on 240,142. The NULL-plusMinus rows are a **strict subset** of
  the NULL-minutes rows, not the same set: 156,918 have both, **0** have a NULL
  plus-minus with real minutes, and **83,224 have NULL minutes but a real
  plus-minus**. `ISSUES.md` records these as "exactly the rows with NULL
  minutes", which is wrong in one direction. NULL minutes run 15-17% of rows in
  2004-2005 and 27-31% from 2006 to 2014.
- **Does a refetch fix it?** **No, proven by the 2026-09-11 fresh pull.**
- **How we handle it:** `conditions._played` narrows on minutes. Dropping
  NULL-minute rows raised 2009's games-played agreement from 30 to 378 of 445
  players.
- **Tracked in:** ISSUES.md, "Smaller game and box-score gaps, 1994-2003" (#14)
  and "Columns that look wrong but that nothing reads" (#53) — the latter's
  claim this entry corrects.

### Only six of the 21 fingerprint categories partition the total

- **What ESPN does:** publishes 21 play-type categories of which only six
  partition the season total; the other 15 are overlapping slices.
- **Evidence:** the six (`FINGERPRINT_PARTITION`) are two_pt, three_pt,
  free_throw, turnover, rebound and foul, and they sum to the season average
  almost exactly. Summing all 21 is meaningless.
- **Does a refetch fix it?** **Not applicable** — a taxonomy, not a fault.
- **How we handle it:** `FINGERPRINT_PARTITION` names the six.
- **Tracked in:** no action needed.

### The play-type split exists per game as well as per season, in a second file

- **What ESPN does:** publishes **two** objects per date —
  `NBA/netpts/<season>/<date>.json` and
  `NBA/netpts/<season>/<date>_player.json`. The first carries 57 fields per
  player-game with exactly three NetPoints values among them (offense, defense,
  total) and counting stats for the rest; the second is long format, one row
  per player per game per action type, 31 types covering every category the
  season file holds plus nine it does not (`atb`, `bank`, `dunk`, `grenade`,
  and the dead-ball ones).
- **Evidence:** the second file went unread for months. The season file's
  absence of a game id was read as "the source does not publish this per game",
  and the daily file's `assister` / `putback` / `corner`-shaped field **names**
  were read as the taxonomy — but their **values** are integer counts
  (`pts: 36`, `assister: 4`), not net points. The site's own per-game awards
  ("Facilitator" for net points passing, "Corner Pocket" for corner 3s) were
  visible evidence against that reading the whole time.
- **Does a refetch fix it?** **Yes — and it did.** The second file is now
  fetched behind `--include-net-points-daily`.
- **How we handle it:** `net_points_player_game_fingerprint` holds it, **long**
  rather than wide — one row per player per game per `category`, because the
  wide shape would be 93 columns and would change again the next time ESPN adds
  a category. Categories are normalized to the season file's own column
  prefixes on the way in, so one skill list drives both tables; the query side
  pivots.
- **Tracked in:** no action needed. Worth recording as a **method** failure:
  checking one file's schema and one file's field names, without checking a
  value against the season columns or looking at what the site's own page
  fetches, produced a confident and wrong claim about what exists.

### `teams` holds only the 30 current franchises

- **What ESPN does:** serves a current-teams endpoint with no historical
  franchise names, so a relocated or renamed team is unidentifiable from it.
- **Evidence:** `teams` has exactly 30 rows. The 1993 Charlotte Hornets are
  labeled "New Orleans Pelicans", and 1996 Vancouver appears as Memphis.
  Separately, seven team ids appearing in `games` are absent from `teams`
  entirely (see the placeholder/phantom entry).
- **But the ids are stable, because they belong to the FRANCHISE.** Measured
  2026-09-16 from the city each team's home games were played in: id 17 plays
  in East Rutherford and Newark, then Brooklyn from 2013 - one id, New Jersey
  and Brooklyn Nets alike. Id 25 moves from Seattle to Oklahoma City in 2009.
  Id 3 is in Charlotte through 2002, New Orleans from 2003 (Oklahoma City for
  2006 and 2007) - the Charlotte Hornets, New Orleans Hornets and Pelicans are
  one id. Id 30 first appears in 2005 and id 29 in 1996, their expansion years.
  So every game is filed under the right franchise; only the NAME is missing.
  The three pure renames (Bullets to Wizards, Hornets to Pelicans, Bobcats to
  Hornets) moved no arena, so nothing in the warehouse records their years.
- **Does a refetch fix it?** **No, proven by the 2026-09-11 fresh pull**
  (`teams` reproduced exactly, 30 rows).
- **How we handle it:** `entities.FRANCHISE_ERAS` lists every name the renamed
  and relocated franchises have carried, with the seasons they carried it, and
  team names are resolved for the season asked about. That matters more than
  it sounds: "Hornets" moved BETWEEN franchises, so matching today's names
  answered "Hornets record 2008" with the 2008 Charlotte Bobcats (id 30),
  where the Hornets that season were New Orleans (id 3). Every team name an
  answer prints is its name for the season of that row - the named team, a game
  log's opponents, standings, streaks, a matchup log's abbreviations, and the
  `player_game_log` view's `team_abbr`/`opponent_abbr` - through
  `franchises.season_name` and `season_name_sql`. The one exception is the SQL
  agent's own example queries in `query/prompt.py`, which print whatever
  `teams` holds, because changing them spends the preamble's token budget.
- **Tracked in:** nothing open; #17 was closed by the fix.

### A player's bio is point-in-time, stored as if it were static

- **The season table inherits it unchanged** (measured 2026-10-15): all
  3,038 players in `player_season_stats_deduped` carry exactly one position
  across every season, the bio's current label - Shawn Marion "SG", Kobe
  Bryant "SF", Ron Harper "F", Jordan and Dwyane Wade a generic "G". A
  position group over seasons rests on that label (ISSUES.md, "A position
  group reads one point-in-time label").

- **What ESPN does:** serves whatever jersey number, short name and position
  are current on the day the bio is fetched, with no effective date.
- **Evidence:** against the 2026-09-11 pull, **270 of 3,101 `players` rows
  differ** from the existing warehouse: 265 jersey numbers, 8 short names (Enes
  Kanter is now "E. Freedom", Jimmy Butler "J. Butler III", Kevin Knox
  "K. Knox II") and one position. The same reclassification moves 13
  `player_season_stats` rows and 11 of `player_season_stats_deduped` (`PG` to
  `G`, athlete 3907387). This is the **only** substantive difference the whole
  fresh-pull comparison found outside the NetPoints fingerprint name-matching.
- **Does a refetch fix it?** **Yes** — but it replaces one point-in-time value
  with another, so it is not a fix so much as a re-snapshot.
- **How we handle it:** `Pipeline._cache_player_bio` returns early when the
  file exists, so a bio is whatever ESPN said the day that player was first
  seen. No template reads these columns today.
- **Tracked in:** ISSUES.md, "A player's bio is fetched once and never
  refreshed" (#64).

### One stat key is described differently by two endpoints

- **What ESPN does:** describes the same `stat_key` differently depending on
  which endpoint returns it.
- **Evidence:** both warehouses hold 211 glossary keys and exactly one differs:
  `points` is label "Points", description "Total Points", source `standings` in
  the existing warehouse, and "PTS", "Points", source `player_box_stats` in the
  fresh one — whichever ran last wins.
- **Does a refetch fix it?** **No** — the outcome depends on pull order, not on
  freshness.
- **How we handle it:** `Pipeline.write_glossary` merges
  `{**existing, **self.glossary}`. Nothing reads the glossary.
- **Tracked in:** ISSUES.md, "The stat glossary keeps whichever source
  described a key last" (#65).

---

## Coverage floors

**Each table starts in a different year, and the gaps are ESPN's.** A question
is only answerable as far back as its *narrowest* table, and **there is no pull
that fills these in** — verified live against three endpoints (the game
summary, `core/.../plays`, and the athlete gamelog), all of which return empty
for the years below. `data check` reporting zeros there is correct.

"Usable" is deliberately not "present": 82 games where a league plays 1,100 is
rows, not a season.

| Table | Usable from | What is before it |
| --- | --- | --- |
| `standings`, `team_alignment` | 1988 | — league-wide and real all the way back (23 teams in 1988, 27 by 1990) - same endpoint, same floor |
| `games`, `team_box_stats` (postseason) | 1989 | — full brackets all the way back; the 1987-88 playoffs are not in ESPN's archive |
| `games` (regular), `player_box_stats`, `team_box_stats`, `team_season_stats` | **1994** | one team's 82 games per season, and nothing at all for 1989-90 |
| `player_season_stats` (one named player) | 1977 | nothing — but see the survivor-sample note below |
| `player_season_stats` (rankings) | **1994** | a survivor sample, not a league |
| `plays` | 2003 (2002 is ~half) | nothing |
| `shot_chart` | 2002, caveated for 2002 (509 of 1,190 games) and 2003 (986) | nothing |
| `team_power_index` | 2017 | nothing |
| `win_probability` | 2018 | nothing |
| NetPoints (all five tables) | 2019 | the bucket answers 403 |

Re-verified 2026-09-11: pre-1996 `games` holds 82 regular-season games in each
of 1988, 1991 and 1992 and **none at all** in 1989 and 1990, against 1,108 in
1994; `standings` starts at 1988 with 23 teams and reaches 27 by 1990; `plays`
holds 244,717 rows in 2002 against 469,429 in 2003; `shot_chart` covers 509 of
1,190 games in 2002, 986 of 1,190 in 2003 and 1,175 of 1,189 in 2004;
`team_power_index` starts at 2017 and `win_probability` at 2018; every
NetPoints table starts at 2019 except `net_points_team`, which starts at
**2020** (re-measured 2026-12-14: 90 rows a season, 2020-2027; ESPN
Analytics' team endpoint answers 400 for 2018-19).

Three traps in that table.

**`shot_chart` is derived from `plays`.** Both come out of the same game
summary, so there is no separate shot source to fetch for 2002 and earlier.

**Season 1993 is a phantom** — see the labeling section. Treat 1994 as the
earliest real regular season and 1993 as a copy of it, not as evidence of a
fetch bug.

**`player_season_stats` looks like an exception and is not.** It reaches back to
1977 because it is fetched per player over a whole career once that player is
discovered — and players are discovered from box scores, which start in 1994.
So the deep history is only the handful of careers that lasted into 1993-94.
Re-verified 2026-09-11, counting **distinct regular-season players**: **2 in
1977, 7 in 1980, 141 in 1988, 217 in 1990, 403 in 1994**. (`AGENTS.md`
previously gave "5 in 1977, 240 in 1988, 668 in 1994"; those are *row* counts
across both season types — confirmed: 5, 240 and 668 rows respectively — and
the distinct-player figures are the ones `nba/coverage.py` uses.) It is a survivor
sample, not league-wide coverage: a leaderboard over it before ~1994 measures
who played longest. Kareem Abdul-Jabbar, Larry Bird and Julius Erving are not
in `players` at all, and before the floors existed "who led the league in
scoring in 1980" answered "Moses Malone, at 25.8. Next: Bill Cartwright (21.7)"
— drawn from a league of seven.

**A lookup and a ranking have different floors**, which is why the table lists
`player_season_stats` twice. ESPN holds Michael Jordan's real 1990 line, so his
own average is answerable; ranking that season is not.

These floors are **enforced, not just documented** — `association/nba/coverage.py`
holds them as a table and `templates.check_coverage()` refuses a question that
lands under one. `scripts/check_coverage.py` verifies every floor against a
built warehouse. See `AGENTS.md` for the rules an agent must follow when adding
one.

### A player's season table and his box scores disagree on games and attempts

ESPN's per-season totals (`player_season_stats_deduped`) and the box scores
(`player_game_log`) are two sources, and they differ for a long career.
Measured 2026-10-17 for LeBron James, regular season: the season table sums
31,502 field-goal attempts over 1,622 games; the box scores 31,520 over 1,646
games played (58 of them rebuilt from play-by-play with no minutes). A career
line read from the season table ("lebron career shot attempts": 31,502) and a
log or a count read from the box scores can therefore differ by a game or a
few dozen attempts; the answer names its source's span, not which source.

