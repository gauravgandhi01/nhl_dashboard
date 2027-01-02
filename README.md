# NHL Matchup Dashboard

Local daily slate and matchup research: comparison cards with season scoring,
last-five form, and goalie statistics; season/last-10 team statistics, MoneyPuck
5-on-5 metrics, goalie comparisons, current rosters, projected lines, and injuries.

Slate cards show league ranks between each stat and its label. Team ranks cover
5-on-5 expected-goal share, goals for/against per game, shots per game, and power
play, using every NHL team, including teams off the slate. Goalie ranks cover
save percentage, GAA, total GSAx, GSAx/60 and adjusted GSAx/60. Cards and
the Goalies tab use the same league pool, including goalies off the slate or
no longer on a current roster. SV% and GAA require five appearances. GSAx
metrics require five matched appearances. Lower goals against and lower GAA
rank better. Ties share a rank (1, 1, 3). Missing and unqualified values
remain unranked. Hover a rank to see the number of eligible peers.

The slate keeps the Upcoming / Started / Final control. Back-to-back and
confirmed-starter filters combine with it. Back-to-back matches either team’s
existing flag; a missing flag does not match and is not a claim that the schedule
was checked. Confirmed starter matches when at least one reported starter’s card
basis is Confirmed. Postponed and canceled games stay off the slate. These
filters reset when the date changes. A date with no playable
game keeps the empty state and, when known, a button to the next date that has
one. `next_date` comes from the NHL schedule week, skipping postponed-only days
and looking at most four weeks ahead. A failed schedule read leaves the button off.

Upcoming cards show scheduled puck drop in Eastern time between the teams’ flags.
The scoreboard above Upcoming shows compact live and final scores. Started
shows live games, and Final shows completed games. Both list goals in scoring
order with assists. Once the last upcoming game starts, the default tab is
Started while games are live and Final once they are complete.
Shootouts count toward the official score but do not add player goals.
The visible home page checks the NHL score feed every 20 seconds during live
play and every minute while waiting for today's games or final confirmation.
Failed updates keep the last scores visible with a warning.

## Start

From this folder:

```sh
python3 run.py
```

Python 3.11+ and npm are required. The launcher installs Python dependencies into
`.venv`, uses Node.js 22+ (or installs a project-local runtime when needed), builds
the React UI, and starts FastAPI on `http://127.0.0.1:8000`. If occupied, it selects
the next free port and prints the URL. Stop with Ctrl+C. Use `--port 8100` to change
the preferred port. First startup and the first matchup can take longer while
dependencies and the published MoneyPuck game dataset are downloaded.

## Data

The **Players** tab (`/players?date=YYYY-MM-DD`) lists current-roster skaters.
It opens on **On slate**: skaters whose current teams play that night, excluding
postponed and canceled games. **All players** lists every forward and defenseman
on a current NHL roster. On slate is not a confirmed lineup, particularly during
preseason; goalies are on the Goalies tab. A skater who is not playing has no
matchup link and no odds. Search, team and position filters, sortable columns, and
Last 5 / Last 10 / Season controls are available. Each stat header has a small arrow
that opens a greater-than or less-than box. A column box applies to the selected
window. TOI/G is minutes. An empty box does not filter, and a missing value does not pass.
Reset clears the search, team, position, and every column box.
Expanding a player compares all three windows together.
Scoring totals, points/shots per game, average TOI, power-play points and point-game
frequency come from official NHL regular-season appearance logs, across teams.
Season is the default window. Season colors rank scoring, usage and advanced
metrics against same-position-group peers in the list on screen (forwards/defense, 5+ GP):
the whole league on All players, and that night's skaters on On slate.
Top/bottom quartiles are green/red; top/bottom deciles have stronger shading.
Benchmarks do not change when filtering and split-squad duplicates count once.
Recent colors compare with the player's season pace (counting stats normalized
per appearance): 10% changes are colored, 25% changes have stronger shading.
Recent performance colors require 3+ appearances and a 5+ game season baseline;
MoneyPuck metrics use their own coverage counts. Amber marks small samples or
incomplete advanced coverage. Missing values and ties remain neutral. Cell
tooltips identify the comparison; high ice time means more usage, not better play.

iCF/G is MoneyPuck individual shot attempts per matched appearance. iCF/60,
SOG/60, P/60, ixG/60 and high-danger shots/60 use MoneyPuck's published
skater game ZIP, **all strengths**, with totals divided by total covered ice time.
MP GP shows the actual matched-game coverage; hover for covered minutes. Missing
data is never zero-filled, and stale/partial providers are marked beside players.
Windows end before the selected night (or today for future nights), never cross
statistical seasons, and show smaller samples explicitly. Only the selected slate’s
season is used (2026–27 for current slates); empty samples never fall back to an older season.
Current rosters are not historical roster snapshots. The first All players load
builds in the background: one regular-season game log for each roster skater who
has played, eight at a time, and the page checks every few seconds until that
snapshot is ready. On slate stays a direct request. The season ZIP and game logs
then stay in SQLite.

The **Goalies** tab (`/goalies?date=YYYY-MM-DD`) lists current-roster goalies with
at least one appearance and opens on the full league. On slate means the goalie's current team plays that
night, not that the goalie is the announced starter. When one goalie on that team
is Confirmed, On slate keeps that goalie and leaves off the other goalies from his
team. A Confirmed or Likely tag
appears only when Daily Faceoff names that goalie for the game. The name column
includes the win-loss-overtime record for the selected window. Season sorts on ranked
metrics put qualifiers first. **Qualified only** applies the five-game minimum,
using matched appearances for GSAx sorts. Neither team filters nor On slate
change league ranks. Last 5 and Last 10 compare rates with the goalie's own
season. NHL totals weight SV% by shots and GAA by ice time.

- **GSAx/60** divides all-strength MoneyPuck goals saved above expected by
  matched NHL ice time in hours. Each regular-season appearance needs a unique
  MoneyPuck game with both expected and actual goals. Expand a row for matched
  games and minutes. Missing coverage contributes neither goals nor minutes.
- **Adj/60** adds 600 minutes at zero GSAx to the denominator. This dampens
  short samples using the same prior as the player prop goalie adjustment.
  It is a comparison statistic. No prediction or pricing model changes.
- **L5 Δ** is last-five GSAx/60 minus season GSAx/60, including those five in
  the baseline. It requires five matched recent appearances and at least one
  earlier match. Positive values indicate an improvement over the season rate.
- **Rest** counts full days since the most recent appearance, including relief.
  **GS 7d** counts starts and **SA 7d** counts all shots faced in the prior
  seven calendar days. Workload and L5 Δ stay fixed across window changes.
  All full-game goalie views use games strictly before the selected date or
  today (Eastern), whichever comes first. Future slates show known rest only.

- NHL Web/Stats: schedules, scores, regular-season statistics, and current rosters.
- [MoneyPuck](https://moneypuck.com/data.htm): published team game CSV and goalie
  game ZIP. Advanced team metrics are 5-on-5; goalie GSAx uses all strengths.
  MoneyPuck data is for personal/noncommercial use with attribution.
- Daily Faceoff: public starting-goalie and lineup page parsers. Robots rules are
  checked; blocks or schema changes produce unavailable states and source links.
  No browser challenge bypass, hidden API, or guessed goalie confirmations.
- ESPN: team injury lists, joined to NHL players only when names uniquely match
  within the current team's roster. Provider IDs are never assumed equivalent.

Comparison statistics use completed regular-season games in the displayed season.
Before regular-season data exists, statistics remain empty. Last 10
uses up to ten games from that season only. Goalies use their last 10 appearances across teams.
Daily cards use reported starters when available. Otherwise they show the most-used
goalie on the current roster in the displayed season, labeled "Roster leader";
this is a comparison profile, not a predicted starter. Team and goalie colors
follow the season ranks above, not the other side of the matchup. Ties and
missing values stay neutral. L5 excludes preseason and unfinished games
and runs oldest to newest, with up to five results from the displayed season.
Older results are dimmer. The rightmost result is the most recent.

### Matchup flags

The main and First Period cards show every active flag. On the main slate,
each team's flags sit above its logo and wrap within its half of the card.
Hover, tap or focus a flag for the team and evidence. Moneyline movement
and regression flags appear first.

Open **Flags** on either slate to change thresholds and turn individual rules
on or off. **Apply flags** saves these preferences in the current browser.
**Reset defaults** restores the values in the editor. These full-game indicators
are separate from first-period forecasts and use no paid odds requests.

- **Results vs. expected goals** flags a 5v5 expected-goal share of at least
  55% with at most 40% wins over the last ten regular-season games, or at most
  45% with at least 60% wins. Overtime and shootout losses count as losses.
- **Hot or cold shooting** requires a gap of at least four percentage points
  between the last ten games and the earlier season. Shooting percentage uses
  total goals divided by total shots on goal and excludes shootout tallies.
- **Improving or declining xGF%** requires a seven-point change in total 5v5
  expected goals for divided by expected goals for plus against. Both gap
  rules require at least ten earlier games by default. Missing observations
  suppress the affected flag. These are descriptive comparisons.
- **Schedule and rest** includes two or more extra days off, three games in
  four nights, four in six, a fourth consecutive road game, the return home
  after at least four away games and overtime or a shootout the previous night.
  Overlapping workload flags share one badge. Schedule counts include the
  selected game and skip cancellations and postponements.

Other existing flags include
- **B2B:** a game on the preceding calendar night, using the selected matchup's
  season schedule, including scheduled games. Postponed/canceled games are excluded.
- **Moneyline shortened** (green dollar sign) highlights a team when its best
  available moneyline has shortened and its normalized implied win probability
  has risen by at least 2 percentage points. The comparison uses both Pinnacle
  opening prices (or the first saved pair) and the best current price for each
  side. It requires fresh, complete pregame odds. Price movement alone cannot
  establish how much money was wagered.
- **Winning team / L3+:** current-season regular-season wins exceed all losses
  (regulation plus OT/SO), and the team has lost at least three consecutive completed
  games. Overtime/shootout losses count; the streak is not limited to L5.
  Results are taken before the matchup date.

Unavailable or stale schedules suppress schedule/record flags; no flag is not a
claim that every signal could be evaluated.

Current-roster skater tables always show full-season totals across teams, even
when the comparison window is Last 10. Rates use summed denominators, not averages
of percentages. NHL statistical goals exclude the shootout-deciding goal.

Upcoming games use the latest available data, not historical pregame snapshots.
Projected lines are latest publications, not promises for the selected game.
No matching confirmation means starter unknown; inspecting a roster goalie does
not change the reported starter. Future rest includes scheduled intervening games.

SQLite (`data/dashboard.sqlite3`) holds the current season's provider responses,
normalized MoneyPuck rows, and first-period goalie extracts. Raw play-by-play is
reduced to those extracts and is not kept. The separate local research store retains prior seasons. Player
snapshots older than one hour, and streak snapshots from before today, are removed
and rebuilt from the retained season logs. Schedule/game details and goalie news cache for 10
minutes, rosters/injuries for one hour, statistics for six hours. Provider failures
back off for 10 minutes and retain dated last-good data. The source disclosure
shows freshness and individual failures.

## First Period

The **First Period** tab (`/first-period?date=YYYY-MM-DD`) provides comparison
cards, dedicated matchup URLs, goalie inspection, head-to-head scores and sortable
league team and goalie rankings. The goalie table sits beside the team table and
lists goalies with at least one verified first-period appearance, ordered by
goals against per appearance. Combined goals per game, L5, L10, and allow-1+
frequency hide when a ranking panel is narrower than 560px. Only Season (default),
Last 5 and Last 10 are supported.
The statistical baseline is completed regular-season games before the selected
date, capped before today for future slates, within that slate’s season only.
Teams and goalies with no appearances retain empty samples. The separate legacy league-trends
report, custom matchups and live tracking are not migrated.

The local page uses the latest published research model for the selected season.
[First Period V3](docs/first-period-v3.md) adjusts the goal distribution for
league scoring changes. Open a matchup to compare against [V2](docs/first-period-v2.md),
change goalies or inspect saved prices. The results panel distinguishes historical
replays from forecasts saved before puck drop. Training is local and manual.
The [original V1 model](docs/first-period-model.md) remains available without
the research database, including on Render. No model adds paid odds requests.

Run `.venv/bin/python -m backend.moneypuck_raw` to populate the shared
`../data/moneypuck/` directory. Add `--verify` to check stored SHA-256 digests.
See the [V3 setup and data notes](docs/first-period-v3.md) for the full workflow.

NHL `team/goalsbyperiod` supplies team counts; inconsistent/missing paired rows are
excluded rather than zero-filled. Goalie first-period stats are independently
reconstructed from official play-by-play and starter records, across traded teams.
Unlike the legacy shortcut, team empty-net goals are never charged to a goalie.
Verified zero-shot starters count as appearances, but zero-shot SV% is unavailable.
Multiple verified first-period participants are flagged as partial appearances.
A full-game relief appearance without a first-period shot cannot prove whether
that goalie played in period one; these games receive an attribution caveat and
unverified relief appearances are not invented. Known ambiguous goalie events
exclude the affected team's goalie sample. Windows refer to verified appearances;
coverage warnings remain visible while records are missing or rebuilding.

Goalie GA/appearance, weighted SV%, and allow-1+ frequency are ranked among
goalies with at least one verified first-period appearance. Ties share a rank.
A goalie with no appearances stays unranked, and save percentage stays unranked
when that goalie faced no shots. Those three rates are colored from the league
rank for the displayed window on the card and in the goalie form table. They are
not colored by the opposing goalie. GP under 5 stays an amber small-sample mark.
League Allow 1+% is pooled from each goalie's selected appearance window, not an
average of individual percentages. Team rankings default to season 2+ count with
competition ties. Team cards use league rank; recent team form tables compare
against the team's season baseline. Amber identifies elevated goals allowed,
small samples and incomplete coverage. Ranking frequency colors mark 65%+ green
and below 45% red; these are observed rates, not predictions.

SQLite stores versioned normalized first-period records. One background job per
season builds goalie history while team data remains usable. New/missing games
are fetched incrementally; games in the last seven days refresh every six hours,
older finalized games every seven days. Failed records retain last-good results
and back off ten minutes. Progress polls every three seconds only while building,
and pauses in hidden tabs. There is no live-score polling. Initial uncached season
builds can take a few minutes; no legacy folder/cache is required.

### Optional First-Period Prices

Add The Odds API credentials to the workspace-level `../keys.json` file before
launching locally, or mount the same JSON as Render secret file
`/etc/secrets/keys.json`. The application reads the `api_keys` array from those
files, or from `NHL_ODDS_KEYS_PATH` if set, and does not read
`firstperiodstats/key.json` or any other legacy credential file.
With keys configured, the backend loads today's `totals_p1` prices in the
background on startup, using the Eastern date. It reuses snapshots less than an
hour old. Opening the tab reads the cache and waits for any startup load for
that date. Further refreshes come from the optional schedule or an authorized
manual refresh. By default odds
requests use the configured US regions (`us,us2,us_ex`). Edit
`config/odds.json` and set `"bookmakers": ["fanduel", "draftkings", "kalshi"]`
to request only specific supported bookmaker keys instead. Refreshes are serialized and deduplicated, stop on
exhausted quota and skip started, postponed and canceled games. No subscriptions
or keys are required for stats.
The cards and matchup view show the best Over and Under independently at 1.5
or the nearest available total. Only books quoting both sides at that exact
line in the same snapshot qualify. Prices are ranked by payout after configured
fees. The displayed odds are the quoted prices, with book codes for each side
when they differ. Hover for estimated odds after fees.
The model comparison uses the median of each eligible book’s no-vig probability.
No historical odds are fetched.
Credentials never enter the response cache or public source metadata.

API additions:
- `GET /api/first-period?date=YYYY-MM-DD&window=season|last5|last10`
- `GET /api/first-period/matchups/{gameId}?window=season|last5|last10`
- `GET /api/first-period/odds?date=YYYY-MM-DD` (cache only)
- `GET /api/first-period/odds/history/{gameId}` (local observations and final 1P result)
- `POST /api/first-period/odds/refresh?date=YYYY-MM-DD` (explicit opt-in)

## Streaks and Leaders

The **Streaks** tab (`/streaks?date=YYYY-MM-DD`) contains ten top-10 boards:
points, goals and shots in the last ten appearances; active point and goal
streaks; consecutive goalie wins; starts allowing 0-1 goals in the last ten starts;
official shutouts in those starts; and separate average TOI boards for forwards
and defensemen. Each average-TOI board has a **TOI span** control for Last 5,
Last 10 (default), or Season. Both boards share that span. TOI/G is total all-strengths ice time divided by actual
appearances in that span, displayed as minutes:seconds with the sample GP and
recent game TOI. These are averages, not cumulative minutes. All spans reuse
the same season snapshot without extra history requests.

The page defaults to **On slate**, which
recomputes the top ten among players whose current teams play on the selected
date. Scheduled-team badges are not player/goalie participation confirmations.

On slate shows 🔒 for live and completed games. Skater odds stay at the most
recent saved pregame snapshot, with its time available on hover. A final ✓
means at least one point or goal on the corresponding board, regardless of
the displayed betting line. ✕ means zero. Shots on goal show only the final
count, including zero. Goalie results use
the decision, 0–1 goals allowed in a start, or an official shutout in a start.
No result is shown for TOI, missing stats, or players without an applicable
appearance. The selected game's result stays separate from pregame rankings.

Only NHL regular-season appearances count, before the selected date (capped before
today for future dates). Last ten and active streaks stay within the selected
season and follow players across trades; postseason and preseason are excluded. Missed games
do not break appearance-based streaks. Goalie wins are consecutive decisions:
no-decisions are skipped, regulation and overtime/shootout losses end the streak.
The low-GA and shutout boards use starts, excluding short relief appearances.
Short last-ten samples show their actual appearance count; dates are available on hover.

Eligibility uses current NHL rosters and regular-season activity in the selected
season only. These are not historical roster snapshots. Each eligible player needs
only that season’s game log; older-season manifests are not followed. Active streaks
stop at the season boundary. Missing logs exclude the affected player and mark
coverage partial. Current-roster ID collisions remain unresolved.

Ranks share ties by value, but lists are capped at ten rows. Ties are ordered by
larger sample, latest appearance date, name, then ID. Boards with no positive
results remain empty. Short season samples are not inflated to ten appearances.

`GET /api/streaks?date=YYYY-MM-DD&scope=league|tonight` serves a project-local SQLite
snapshot. Player and streak snapshots carry a version so older cross-season payloads
are rebuilt rather than displayed. A single background build per cutoff reuses the NHL game-log cache,
persists normalized records, and refreshes every six hours. Failures/partial data
retry after ten minutes and retain last-good snapshots. The page polls during
builds and checks today's On slate game states once a minute until games are
official. Hidden tabs pause updates. Game status changes only read cached odds.
Date/scope changes
do not mutate any upstream data. First league-wide loads may take a minute.

## My Bets

Start the dashboard with `python3 run.py` and open **My Bets** at `/bets`.
The local launcher enables the tab on loopback only. Set `NHL_BETS_LOCAL=0`
to disable it. Render always disables the API and hides the tab. Keep the
local server private. This setting does not change sharing on the source sheet.

The backend reads the published CSV URL from the existing betting report's
`~/betting_report/betting_analysis/run_betting_cron.sh` without executing it.
Set `NHL_BETS_SHEET_URL` to override it or leave that variable explicitly
empty to use the local CSV alone. The fallback is
`~/betting_report/betting_analysis/bets.csv`, configurable via `NHL_BETS_CSV`.
The source dates are M/D in chronological order beginning in 2025.
Only NHL rows dated September 29, 2026 through June 30, 2027 are imported.
The optional Live column accepts Yes, True, 1 or Live. Other rows have
unknown placement timing. The sheet is the sole source of grades and money.

- **Overview** shows paid results and all-in net. Flat ROI averages each
  settled positive-risk ticket's net divided by its risk. Pushes and cash-outs
  contribute to profit and stake. Hit rate uses only wins and losses.
- **Trends & Spots** filters tickets by market, line, player, team, sportsbook
  and month. **More filters** contains game context and ticket details. Choices
  narrow as you filter. Open the ticket count to see matches in History.
  **Group rows by** and the minimum sample size affect only the breakdown.
  The unfiltered view starts at ten distinct settled paid picks per row.
  Filtered views show all rows unless you set a minimum. **Show all** removes
  the minimum. Team splits for game totals overlap. Parlays and
  round robins carry one financial result each. Their legs are counted separately.
  The first-period over 1.5 comparison uses verified period results through
  the latest ticket date and follows only the team and rest filters.
  Simulated returns use one unit per available
  BetOnline quote. Archived forecasts use the last recorded pregame snapshot,
  which can be later than ticket placement.
- **Live** shows provisional progress for recognized open selections.
  Expand a pick to see the book, odds, stake, potential profit and full ticket.
  Matching player lines of the same ticket type share a progress row. The
  stacked icon shows how many tickets it represents. PAR marks a parlay and
  RR marks a round robin.
  The visible page checks the sheet each minute and NHL feeds every 20 seconds
  during games. Publication delays, official corrections, missing players
  and book-specific rules can affect the display. No odds refresh is triggered.
- **History** expands individual tickets and groups repeated selections.
  **Review** lets you assign players or correct a matchup on its recorded date,
  including several tickets together. **Void leg** excludes a scratched parlay
  or round-robin leg from live tracking and leg statistics. **Mark as standalone**
  keeps a single ticket without a matchup or player assignment. Both preserve
  the full ticket's stake and sheet result. Undo either action under **Saved**.

The ignored local file `data/my-bets.sqlite3` holds the latest NHL snapshot
and manual assignments. Keep it when clearing other caches. Grades survive
a rematch because assignments use date, pick, market type, book, odds, stake
and duplicate occurrence. Editing those fields can require a new assignment.
On a fresh install, allow the NHL caches to populate before reviewing matches.

## Closing Lines

Open `/closing-lines` for both teams’ median closing moneylines from PuckAPI,
listed in American odds with the away score first. The team filter includes
home and away games. A dash means PuckAPI supplied no price.

For example, [Vancouver as a home underdog above +150](/closing-lines?team=VAN&venue=home&role=underdog&min=150&strict=1)
matches Vancouver's own price. **Above** excludes the cutoff and **At least**
includes it. Maximum prices are inclusive. Favorites have a higher normalized
win probability than the opponent. Equal probabilities are pick'ems. The recent
window counts a team's latest completed games before applying the other filters.
A back-to-back means the team also played on the previous calendar day.

**Teams → Teams vs. market** ranks teams by actual wins minus expected wins.
Convert each closing moneyline to an implied probability, divide by the sum of
both sides' probabilities, then sum over priced games. Overtime and shootout
results count as wins or losses. The comparison and scenario records exclude
unpaired prices. Selecting a team opens its matching games.

The tab reads a one-time snapshot of completed regular-season and playoff games
from the dashboard SQLite database. To populate a new database, put the key in
`config/key.txt` or set `PUCKAPI_API_KEY`, then run `.venv/bin/python -m backend.closing_lines`.
The importer uses `get_games` in pages of up to 500 games. It skips a season
already saved unless you pass `--replace` to explicitly import a newer snapshot.
Opening the tab and filtering only read saved data.

### PuckAPI research and pregame prices

- Run `.venv/bin/python -m backend.closing_lines --history` to load the three
  previous seasons once. New imports also save game totals for research.
  After setting up the [V3 data](docs/first-period-v3.md), run
  `.venv/bin/python -m backend.period_market` to reproduce the market study.
  **First Period → Closing market study** compares rolling season replays on
  matched games with and without closing prices. The study writes an offline
  report and leaves the published forecasts alone.
- **Matchup → Comparison → Pregame movement** shows each sharp book’s moneyline,
  no-vig home win probability and main total with both prices. Use **Moneylines + totals**
  on the slate to capture pregame quotes. The slate still shops every configured book.
  The first observation may come after market open. Repeated quotes update the last
  seen time. This uses existing odds refreshes and costs no additional credits.
- `movement_bookmakers` in `config/odds.json` selects the books whose individual
  prices are archived for game lines, first-period totals and props. The default
  order is Pinnacle, Novig, BetOnline.ag. Only available quotes from each feed
  can be recorded. This setting never adds books to a provider request.
  The seasonal Closing Lines tab continues to use its separate PuckAPI snapshot.
- Expand deployment on **Lines & injuries** or a **Props** detail row for
  five recent games of actual shift combinations and individual special teams
  shares. A new team lookup costs 10 credits only when explicitly loaded.
  Cached reports are shared by team and cutoff date, which excludes the day
  selected and never includes today's games. The dashboard limits requests
  to 12 per calendar month per database, including attempts that time out.
  Setting `NHL_MANUAL_ODDS_REFRESH_ENABLED=false` disables the load button.
  These lookups do not update the separate closing-lines snapshots.

## Matchup Moneylines, Game Totals, and Player-Prop Coverage

Matchup cards show the best available moneyline for each side across the
configured books, with a code identifying the book beside each price.
Before puck drop the muted **open** row above the best prices shows Pinnacle’s
verified openers or, if unavailable, the earliest saved Pinnacle pair.
Hover over the row to check the source. The row is hidden if neither is available.
The matchup detail retains the full movement comparison and timestamps.

For a verified baseline, use **Pregame movement → Load game openers** on the
matchup page. This optional request costs 10 PuckAPI credits for one game and
requires manual odds refreshes to be enabled. It caches only paired first-posted
moneylines from tracked books. **Open** appears on the card for verified
Pinnacle openers. PuckAPI’s morning snapshot is excluded.
Navigation and routine odds refreshes never trigger the opener request.

Cards also show a game total and both Over/Under prices from the same configured
bookmakers. Among returned main `totals` lines, select the line whose median
same-book, no-vig Over probability is closest to 50%; ties prefer more paired
books, then the smaller line. Best Over and Under prices are selected separately
at that exact threshold using the same fee adjustments as moneylines. Each side
shows its book; integer totals can push. Unpaired and mismatched lines are excluded.

Use **Refresh → Moneylines + totals** for the selected date. Both markets share one
provider request and cache; old moneyline-only snapshots show totals as not loaded
until refreshed. Navigation reads the 30-minute
SQLite cache only; there is no automatic polling or quota spend. Missing, stale,
and pregame-snapshot prices are labeled. Market favorites use a separate highlight
from statistical advantages.

Hover over a Novig price or focus it with the keyboard to see the dollar amount
available at that price when the quote was recorded. Moneylines, game totals,
first-period totals and player props request [per-outcome limits](https://the-odds-api.com/releases/deep-links.html#bet-limits)
with their ordinary refreshes. The tooltip reads the saved quote without a new
request. Liquidity can change between refreshes. Missing limits and older
snapshots show “Liquidity unavailable” while a reported zero displays $0.00.

Add keys to the workspace-level `../keys.json` file before launching
`python3 run.py`. On Render, create a secret file named `keys.json`; it is read
from `/etc/secrets/keys.json` at runtime:

```json
{
  "api_keys": ["..."]
}
```

Restart the backend after changing the file. The backend uses free `/sports` checks for daily balance reconciliation and adaptive pool changes, records quota headers after requests, and selects
keys with sufficient remaining balance, rotating equal balances. It can try another
key when one is rejected, rate-limited, or out of credits. When no individual key
can cover a request but the pool can, it splits markets and bookmaker groups into
single-credit requests and merges their quotes. Hashed key identifiers, per-key
balances, and charged requests persist in SQLite; raw keys are never stored there. No key is included in frontend assets, source, cached URLs,
or application logs. First Period uses the same key file. Manual odds refresh
buttons are enabled by default; set `NHL_MANUAL_ODDS_REFRESH_ENABLED=false` to
disable the POST refresh routes while keeping cached odds reads available.
Set optional `config/odds.json` `"bookmakers"` to a supported-key subset to
request those books directly instead of all configured US regions. Supported keys
include `fanduel`, `draftkings`, `espnbet`, `fanatics`, `bovada`,
`betonlineag`, `hardrockbet`, `williamhill_us`, `betparx`, `betus`, `fliff`,
`lowvig`, `betanysports`, `betopenly`, `kalshi`, `novig`, `pinnacle`,
`polymarket`, and `prophetx`. Pinnacle is requested for game lines, first-period
totals, and Stanley Cup futures when available.

- `GET /api/odds/moneyline?date=YYYY-MM-DD` (cache only)
- `GET /api/odds/moneyline/history/{gameId}` (saved sharp-book prices only)
- `POST /api/odds/moneyline/refresh?date=YYYY-MM-DD` (explicit loading)
- `POST /api/odds/moneyline/openers/{gameId}` (optional, cached per game)

See [the odds coverage report](docs/odds-markets.md) for the live probe, actual
player-prop coverage, quota costs, and identity caveats.

## Props research

Open **Props** at `/props?date=YYYY-MM-DD` to compare shots, points, goals and assists.
Choose Over or Under to set the side used for hit rates and probabilities. Expand a row
for individual books, saved prices and the skater’s last ten appearances. Stars save
only NHL player IDs in this browser. The date picker also supports earlier slates
in the current season.

- In expanded shots-on-goal rows, the smaller number below each SOG count shows
  all-strength individual shot attempts from the MoneyPuck cache, including missed
  and blocked shots. A dash means the count is missing or falls below the NHL
  shot total for that appearance.
  Only NHL shots on goal count toward the hit rate.
- The Props board excludes individual quotes shorter than −1500 before or after
  fees, including alternate lines, book comparisons and saved observations.
  Exactly −1500 qualifies. The opposite side stays visible if eligible.
- L5, L10 and season use regular-season appearances strictly before the selected
  date or today, whichever is earlier. Rates exclude pushes and missing values.
  The denominator shows the actual sample. Opponent rank 1 means the most shots
  allowed per game for shots, or the most goals allowed per game for scoring markets.
  Red marks opponents that allow more shots or goals and green marks those that
  allow fewer. The outer fifths use stronger shades and middle ranks stay neutral.
  Colors stay the same for Over and Under. Missing ranks show a dash.
- Price selection favors quotes fresh at capture and then payout after configured fees.
  Novig prop prices include the estimated [pregame taker fee](https://support.novig.com/en/articles/16195057-fees-on-novig).
  For raw implied probability P, the all-in cost is P + 0.03 × P × (1 − P).
  Hover to see the original quote. Implied probability uses the displayed price.
  No-vig takes the median after normalizing
  each book’s qualifying two-sided market, with one pair per book. Historical rates
  describe observed results and do not predict outcomes.
- **Market confidence** appears below no-vig alongside the number of qualifying books.
  Both raw prices must belong to the same book, source market and threshold, pass
  the price and Novig size checks, and be under an hour old at capture. The margin
  is the sum of the two raw implied probabilities minus 100%. Exactly 20% qualifies.
  A wider pair can still supply an individual price, but cannot influence consensus
  or count toward Suggested’s three-book minimum. Expand **All books** to see
  margins and exclusions (Wide, Size or Older). A dash in the margin column
  means no matching pair. With no qualifying pairs, no-vig stays blank.
- **High** requires at least three qualifying books and a median margin at or
  below 10%. **Low** means fewer than two qualifying books or a stale pregame
  snapshot. Other markets are **Medium**. Locked games use freshness at capture.
  **Hide low confidence** filters locally. These labels measure market coverage,
  not the chance of a hit. The sportsbook filter affects the displayed price
  independently. Set `maxPairMarginPct`, `highConfidenceMarginPct` and
  `minimumOdds` in `config/prop_model.json`, then rebuild and restart to change
  the defaults.
- Movement compares the first retained and latest implied probabilities for the
  same sharp book, player, game, source market, threshold and side. The Move column
  names the first tracked book with a matching comparison. Select a book to
  follow it alone. A change to the main threshold appears separately.
  Prices overwritten before history tracking began cannot be recovered.
- `GET /api/props` reuses the NHL schedule and reads the shared odds, rosters,
  player logs and team data from SQLite. Filtering, sorting and expanding rows
  are local. The optional NHL logs button calls `POST /api/props/stats` for
  priced skaters, honoring the six-hour cache. Select one game to limit either
  stats or odds updates. Only the explicit odds button requests paid prices
  from this page, using the existing manual refresh policy.
- Successful odds refreshes archive only the previous sharp-book prices in the same transaction.
  Each game keeps the earliest observation and up to eight more recent changes
  plus the current snapshot. Identical consecutive archive entries are skipped.
  SQLite stores compressed history and compresses new current snapshots, while
  existing JSON snapshots remain readable. Season cleanup removes both tables’
  older rows. No additional polling or scheduled work is required.

### Board scores

Sort by **Score** or set a minimum score to compare the selected side at the
displayed book or best price. Expand a row to see how many points came from
price, earlier appearances, the last ten, opponent rank and ice time. Scoring
uses saved data and never records a paper pick.

The scale runs from 0 to 100. It starts at 50 for break-even after fees and
adds five points per percentage point of estimated edge. The weights in
`config/prop_model.json` also drive Suggested. The board admits both favorable
and unfavorable matchups and usage changes, plus alternate and integer lines.
Pushes and missing stats are excluded from their own windows. A score of 65
at full weight corresponds to about three percentage points of estimated edge.
The score is a ranking, not a win probability or a guarantee of selection.

An asterisk indicates reduced weight. Thin markets, limited history, missing
context, older data or an outlying price pull the
score toward 50. The strongest reduction applies once. Without paired books,
the selected net price anchors the estimate and contributes zero price points.
A dash means neither a paired market nor any prior decisions were available.

**Novig liquidity.** Best odds, board scores and Suggested require a verified
potential net win of at least $150 on the exact outcome. The estimate multiplies
the reported amount available by the unrounded after-fee decimal price minus one.
Both sides must pass for that book to influence consensus. Smaller and unknown
sizes are visible in All books or the Novig filter for comparison. Hover or
focus the price for the saved size and estimated maximum net win. Available
size can change after capture. Earlier paper picks keep their original evidence.

**Additional factors.** The board and new Suggested picks share these inputs.
Adjustments below are for overs and reverse for unders. Missing inputs contribute zero.

- Shots use MoneyPuck individual attempts per 60 minutes in the last five
  appearances versus the preceding 15. Require four and ten usable games
  respectively. A 25% change moves the estimate by one percentage point,
  capped there to limit the influence of short streaks.
- Goals, assists and points use estimated team scoring. From the latest
  pregame snapshot of tracked books within an hour, take the median total
  and median win probability after removing each paired moneyline's margin.
  These historical quotes lack size, so Novig is excluded. Team goals equal
  half the game total plus 3.111053 times the team's win probability above
  0.50. Use an even split when only the total is available. Each goal above
  or below the training mean of 3.046303 moves the estimate one percentage
  point, capped at one. This is a derived estimate, not a quoted team total.
- Only confirmed or likely/probable opposing starters in a Daily Faceoff
  report under 20 minutes old qualify. **Refresh → Starting goalies** checks
  the report without odds credits. Match team and name to a unique NHL ID
  and use that goalie's earlier regular-season games with both NHL ice time
  and MoneyPuck goals saved above expected. Require 180 minutes, shrink
  toward zero with ten equivalent games, and subtract two percentage points
  per adjusted goal saved per 60 minutes, capped at ±0.75. Halve the effect
  for likely starters and halve it again when a market estimate is present.

Run `python -m backend.backtest_team_totals` for the [offline evaluation](docs/prop-projections.md).

### Suggested props

Open **Props → Suggested** on game day (`/props?view=suggested`). Opening
or refreshing the tab calls `POST /api/props/suggested?date=YYYY-MM-DD`.
It uses saved prices, screens the full slate independently of Board filters,
and saves qualifying picks in the dashboard SQLite table `prop_suggestions`.
**Refresh → NHL stats** updates expired player logs and team summaries.
Only **Slate odds** requests paid prices. No picks are added on days the
screen isn't run. Past dates show the original selections.

- The screen considers regular-season half lines on shots, assists, points and goals,
  including equivalent anytime scorer quotes. Both the snapshot and the
  quotes must be less than an hour old. At least three distinct books must
  have matching two-sided markets. Starting with V4, pairs must pass the same
  margin and minimum odds checks as the Board. Saved picks retain their original
  estimates and book counts. The median no-vig probability anchors
  the estimate. The best after-fee payout must be between 1.50 and 3.50
  decimal. Its break-even probability may be at most one percentage point
  above consensus or seven below it.
- Skaters need 20 prior appearances, a game within ten days and at least
  12 minutes per game over the last five. Usage compares those five to
  the previous 15. A change over 5% against the side disqualifies the pick.
  The opponent must be in the favorable 37.5% of the league by shots or
  goals allowed. Both last-ten and season hit rates must clear break-even
  by at least eight and three percentage points respectively.
- The estimate weights consensus 65%, games preceding the last ten 20%
  and the latest ten 15%. Each observed rate is shrunk toward consensus
  with 15 equivalent games. Opponent and usage adjustments each contribute
  up to 1.5 percentage points. This heuristic has no established calibration.
  Picks need an estimated edge of at least three percentage points. Each
  scan saves qualifying picks in descending edge order, one per player and
  game. There is no daily minimum or maximum. Saved picks are never replaced.
  The card shows the latest cached net price and its edge against the original
  estimate. Saved odds and grading use the original quote after fees. Pre-fee
  V1 Novig selections retain their raw snapshot and use the corrected fee
  for display and settlement.
- Each visit checks pending games across all dates against final NHL box
  scores by game and player ID. A win earns the saved net decimal payout
  less one unit. A loss costs one unit. Scratches and canceled or postponed
  games are void when confirmed. Missing results stay open. ROI divides
  net units by wins plus losses. The paper record is separate from My Bets.

## Shared Player Props

Player odds appear in expanded Players rows (assists, goals/anytime, points,
shots on goal), compact Lines tiles, and the relevant
On-slate skater Streaks rows. League-wide streaks and goalie boards do not load
player props. Goalies remain outside this skater integration.

Prop requests and responses are restricted to `betonlineag`,
`draftkings`, `fanatics`, `fanduel`, `kalshi`, `novig`, `prophetx`, and
`williamhill_us`. This dedicated allowlist does not change the broader moneyline
or first-period configuration. Prices may be missing at any of these books.

**Load game props** fetches one event; **Load slate props** fetches uncached
eligible games for the selected date. Navigation/expansion only reads the shared
SQLite cache. When `NHL_AUTOMATIC_ODDS_REFRESH_ENABLED` is on, today's eligible
games have scheduled refreshes at 11:00, 15:00, and 18:00 Eastern. Adaptive mode also refreshes individual games before puck drop. Seven requested markets
across eight books cost at most seven credits per game. Only shots on goal and
points include alternate markets. Standard assists, standard goals and anytime
goalscorer remain available. Previously saved alternate prices remain readable.
Cached prices are shared between views; scheduled refreshes reuse the current slot across process restarts. Concurrent and repeated manual refreshes deduplicate for five minutes; failures back off
for ten minutes, and last-good quotes remain visibly stale. Started games do
not fetch new prices. Postponed/canceled games suppress cached player quotes.

Canonical identity is `(NHL game ID, NHL player ID)`. Both event rosters must be
current before fetching paid prices. Match complete normalized names only,
with accent/punctuation normalization; never guess from surnames or initials.
`config/player_aliases.json` optionally maps verified alternate full names to NHL
IDs, for example `{"Verified Alternate Name": 1234567}`. An alias is accepted
only when that ID uniquely belongs to the event rosters and does not conflict
with an exact match. Ambiguous and out-of-roster names are excluded and counted.
Daily Faceoff line entries use the same resolver to expose `lineup_player_ids`.

Expanded rows default to the best available price on each side of the displayed
line, with alternative thresholds and individual books selectable. Same-stat,
same-threshold standard/alternate prices can compete; different thresholds never
do. Anytime Yes/No and goals Over/Under 0.5 share one option and compete for the
best price; higher goal thresholds stay separate. Original provider markets
remain in the cache, with source details retained in quote tooltips. Points default to
the lowest offered threshold; SOG defaults to the most widely offered standard
threshold. Lines use only standard SOG prices, lowest-threshold points Over, and
the best Anytime/goals Over 0.5 price. Missing sides stay unavailable.
Book/time and stale status are exposed on quotes; exchanges may have liquidity
or settlement conditions not captured by their listed price. No bets are placed.

- `GET /api/player-props?date=YYYY-MM-DD&game_id=...` reads cached props; game ID optional.
- `POST /api/player-props/refresh?date=YYYY-MM-DD&game_id=...` explicitly fetches props.

Expanded rows show how often the player went over the selected shots, points,
assists, or goals line in last 5, last 10, and the season. Anytime goal and
goals Over 0.5 use the same goals count. The figure is appearances over the
line, with pushes separated on integer lines. It is a count of regular-season
appearances before the selected date, not a probability. A missing stat drops
that game from that count only. On-slate skater
streaks show the price only. Goalie rows and league-wide streaks do not show
player odds.

Line tiles keep those counts off the card. Hovering or focusing a price shows
the newest regular-season games for that stat, up to ten, each with the opponent
(`@` away, `vs` home) and the stat. A missing opponent or stat is a dash. Older
games are noted as a count, not listed.

Projected line names, matched injury names, and skater streak names open that
player’s expanded Players row. Goalie streak names stay plain text. An id that
is not on the night’s skater list leaves the table unchanged and says so.

Player prop provider names are matched to the current NHL rosters by normalized
name. When a provider name is ambiguous or does not match the roster, its prices
are excluded and the UI reports names needing aliases. Add explicit mappings in
`config/player_aliases.json` as provider display name to NHL player ID:

```json
{
  "Provider Name": 8480018
}
```

## Render Deployment

Deploy as a Docker web service. The Docker build creates a compact
`data/seed.sqlite3` with normalized MoneyPuck rows for the previous NHL season
and the current season when MoneyPuck has published it.
At runtime the app copies that seed to `NHL_DASHBOARD_DB`, which should stay on
Render's writable ephemeral disk:

```text
NHL_DASHBOARD_DB=/tmp/dashboard.sqlite3
```

Optional build/runtime settings:

- `NHL_SEED_SEASONS=20262027` seeds the selected season during Docker
  build. If omitted, only the current season is attempted.
- `NHL_MONEYPUCK_REFRESH_HOURS=24` controls how long normalized MoneyPuck rows
  are trusted before a runtime refresh attempt. Use `0` to trust seeded rows
  indefinitely and skip MoneyPuck downloads on the web service. The Docker image
  defaults to `0`. MoneyPuck's team game file is one career CSV of about 127 MB;
  a 512 MB instance should not download it. A non-zero refresh streams that file
  to disk and keeps only the current season's 5-on-5 rows.
- `NHL_DFO_TTL=120` controls the Daily Faceoff starting-goalie and projected-line
  caches in seconds. The default is two minutes so confirmed starters and line
  changes appear quickly. `NHL_DFO_GOALIES_TTL` is still accepted for backwards
  compatibility. Use **Refresh → Starting goalies** on the slate, matchup,
  first-period or Goalies page to check Daily Faceoff for that date immediately.
  This uses no odds credits and respects source failure cooldowns. In uploaded
  mode the action reads the latest laptop snapshot.
- `../keys.json`, `/etc/secrets/keys.json`, or `NHL_ODDS_KEYS_PATH` with an
  `api_keys` array enables moneylines, player props, and first-period odds.
- `NHL_MANUAL_ODDS_REFRESH_ENABLED=false` disables manual odds refresh requests.
  The default is enabled.
- `NHL_FIRST_PERIOD_ODDS_ON_STARTUP=false` disables the one-time first-period
  load at backend startup. It defaults to enabled, including before 11:00 Eastern,
  and works independently of scheduled refreshes.
- `NHL_ODDS_REFRESH_MODE=adaptive` selects [adaptive odds scheduling](docs/adaptive-odds.md)
  when automatic refresh is enabled. Set `NHL_ODDS_TARGET_UTILIZATION=0.825`
  for the standard monthly target and `NHL_ODDS_MEMORY_LIMIT_MB=512` on Render.
  Visible tabs check cached versions once per minute and on focus.
- `NHL_AUTOMATIC_ODDS_REFRESH_ENABLED=true` in legacy mode checks today's odds once a minute,
  refreshing moneylines + totals only when their 30-minute cache expires.
  First-period odds and player props refresh at 11:00, 15:00, and 18:00 Eastern.
  The scheduler skips snapshots already fetched since the last slot and does
  not run props or first-period refreshes before 11:00. The scheduler defaults to off.
  Started games are not requested. Stanley Cup odds use the same key pool and ledger.
- `NHL_ODDS_ADMIN_TOKEN` enables the hidden admin trigger (Alt+Shift+O).
  The panel requires this token, keeps it in memory only, and clears it on close.
  It can check all key balances for free and refresh one feed or all three feeds
  for the selected date even when public manual refresh is disabled. Requests
  still observe the five-minute refresh cooldown, ten-minute failure backoff,
  and daily spending cap. Escape closes the panel.
- `NHL_ODDS_DAILY_BUDGET` optionally overrides the automatic daily credit cap.
  Legacy pacing allocates 90% of the pool's monthly allowance across the days
  of the month, reducing the cap further when remaining balance is low. Daily
  accounting and the monthly reset use UTC. Set to `0` to stop paid requests.

Daily Faceoff access can differ between your machine and the hosted server.
In direct mode, a failed `robots.txt` request is logged and the page fetch is
still attempted; an explicit robots disallow prevents the fetch. The app
retains a dated last-good projection when available; otherwise Lines shows an
explicit NHL roster-only fallback, not inferred line assignments. Server logs
identify the failing stage and HTTP status when available.
The default `/tmp` database does not survive instance replacement. Set
`NHL_DASHBOARD_DB` to a persistent mounted path (for example
`/var/data/dashboard.sqlite3`) to preserve odds snapshots, refresh cooldowns,
per-key budgets, usage history, and last-good feeds across deployments. The
header balance check still recovers provider balances after a cache loss, but
the local daily-spend ledger cannot be recovered from provider totals alone.

If Render cannot fetch lineups, use the [laptop lineup uploader](docs/lineup-uploader.md).
It collects all 32 teams and starting-goalie pages for yesterday, today, and
tomorrow (Eastern time) locally and sends authenticated snapshots to Render
every five minutes, without a GitHub commit or redeploy for each update.
Set `NHL_DFO_LINEUP_MODE=uploaded` and a private `NHL_LINEUP_UPLOAD_TOKEN` on
Render. Local fetching remains the default. Uploaded lineups are marked stale
after 20 minutes and expire after 24 hours; the original source and collection
timestamps are preserved. The same settings also route starting-goalie names,
confirmation strengths, and news timestamps through the uploader for the slate,
matchup, and first-period views. Goalie snapshots expire after 20 minutes and
then return Unknown, so old confirmations are not silently retained.

Player-prop failures are independent of lineup availability. Responses and logs
distinguish roster/event validation, rejected credentials, provider errors, and
insufficient odds quota without exposing the API key. A multi-market request can
exceed the remaining quota even when the account still has some credits.

The daily slate is designed to render from small NHL/Daily Faceoff/odds feeds
plus normalized MoneyPuck rows when available. Large MoneyPuck CSV/ZIP files are
not stored as raw SQLite response blobs, and they are not loaded into process
memory. Team expected goals come from the current season only. Skater rows are
read for the players on the page, not the whole league. Those game rows are
published after games, typically overnight, so the seeded copy is enough between
image builds.

The Players page stores a built dashboard snapshot by date and list (all players
or the night's slate) for one hour. The Goalies page stores one snapshot per date
for one hour. The Stats button reloads that snapshot and does not skip the hour.
Browser navigation also reuses the current date's last payload in memory, so
returning to the tab should not rebuild every skater game log. The all-players
list keeps polling only while its background build is still running.

## Development and Checks

```sh
.venv/bin/python -m pytest -q
npm run build
npm run test:browser
.venv/bin/python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
npm run dev
```

The last two commands run in separate terminals; Vite proxies `/api` to port 8000.
Browser tests use a running dashboard at port 8001 by default; set `DASHBOARD_URL`
to its actual URL. Install Chromium once with `npx playwright install chromium`.
Use Node.js 22+ for npm commands. The project-local fallback binaries are under
`.runtime/node_modules/node/bin` and `.runtime/node_modules/npm/bin`.

Read-only API: `/api/slate?date=YYYY-MM-DD`, `/api/scores?date=YYYY-MM-DD`,
`/api/players?date=YYYY-MM-DD&scope=league|tonight`,
`/api/goalies?date=YYYY-MM-DD`,
`/api/matchups/{gameId}?window=season|last10`, and `/api/health`.
The starter refresh uses `POST /api/starting-goalies/refresh?date=YYYY-MM-DD`
and returns the source status. Reload the current view to read the report.
FastAPI's schema and interactive reference are available at `/docs`.

Futures models and historical research are intentionally deferred. Existing
sibling projects remain independently runnable and are not runtime dependencies.
Home score updates use a separate read-only request. They leave comparison
stats and saved odds in place and do not spend odds credits.

Lineup TOI is joined by NHL player ID using the shared verified name aliases (including
Gabe/Gabriel Perreault). Missing TOI labels distinguish unmatched lineup names, no
prior regular-season appearances, NHL feed failures, and missing MoneyPuck 5v5
coverage. Hover a missing-value label for details.

### Odds refresh operations

Use the [Render rollout and rollback checklist](docs/adaptive-odds.md) for the
adaptive scheduler, memory limits, credit forecast and laptop archive.
For legacy scheduling use these settings:

```text
NHL_AUTOMATIC_ODDS_REFRESH_ENABLED=true
NHL_MANUAL_ODDS_REFRESH_ENABLED=false
NHL_ODDS_ADMIN_TOKEN=<a private random token>
```

After deploying the code and setting the token, press **Alt+Shift+O** (Option+Shift+O
on Mac) anywhere on the site, enter the token, and choose **Check budget** or a
feed to refresh. Budget inspection shows the number of configured and checked
keys so the deployed secret file can be compared with the local pool. All keys
in the selected `api_keys` file participate; duplicate key strings count once.
`NHL_ODDS_KEYS_PATH` takes precedence over the workspace and Render paths.

The hidden endpoints are `GET /api/admin/odds/budget` and
`POST /api/admin/odds/refresh?feed=moneylines|props|first-period|all&date=YYYY-MM-DD`.
Both require `Authorization: Bearer <NHL_ODDS_ADMIN_TOKEN>`. Props optionally
accept `game_id` for a single game. Public odds reads remain cache-only except
for the existing initial Stanley Cup load. The admin panel uses no paid odds
while closed or when opened; only the explicit refresh action requests prices.
