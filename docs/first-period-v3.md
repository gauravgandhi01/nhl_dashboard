# First Period V3

V3 forecasts first-period goals and the chance of Over 1.5. Each matchup
includes the V2 estimate for the same goalie choices. The expanded results panel
shows the league adjustment, historical errors, calibration by probability range,
goal counts and a separate scorecard for predictions actually saved before a game.

## December 21, 2026 evaluation

These are retrospective rotation forecasts using games through December 20.
The rotation uses each team's previous ten starts. Both versions see the same
games, and the separate known-starter scenario uses verified NHL records.

| Replay | Games | Actual 2+ | V2 predicted | V3 predicted | League Brier | V2 Brier | V3 Brier |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2025–26 | 1,147 | 54.3% | 52.0% | 53.5% | 0.24880 | 0.24876 | 0.24862 |
| 2026–27 | 419 | 58.7% | 52.5% | 55.2% | 0.24327 | 0.24437 | 0.24156 |

Lower Brier scores mean smaller squared probability errors. This season V3
projected 1.803 goals versus 1.864 observed. V2 projected 1.759. V3 still
overestimated exactly one goal at 28.7% versus 25.1% observed. Ranking by
AUC slipped from 0.586 to 0.577. The improvement was primarily in calibration.

**The evidence is mixed.** V3's Brier score was slightly worse than the
equivalent V2 specification on each development season from 2022–23 to
2024–25. The 2025–26 difference was tiny. The current-season difference
versus V2 had a paired 95% interval of −0.00545 to −0.00019, resampling
whole dates. The interval versus the league rate included zero. These
intervals do not account for trying several changes on the same data.
We inspected the recent seasons during development and chose the longer
history after comparing the results. Neither replay is a fresh independent test.

A separate check used the last eligible local quote per game on December 20–21
and the starter choices stored at that refresh. Across 13 games, mean absolute
distance from the median no-vig Over 1.5 probability fell from 2.68 percentage
points for V2 to 1.57 for reconstructed V3. That measures price agreement only.
V3 was not running when those prices were captured. No reconstructed predictions
were added to the prospective scorecard.

## What changed

1. The fitted team-goal model uses regularized Poisson regression. Feature tests
   start with 2021–22 and walk forward into 2022–23, 2023–24 and 2024–25.
   Each fit uses only earlier seasons. The additional feature groups are compared
   by pooled Brier score among calibrated variants. The combination of shot context
   and workload narrowly won. Neither group showed a large standalone benefit.
2. Shot context includes attempts within 20 feet, xG within ten seconds of a
   faceoff, rush and rebound xG, xG before and after the first goal, goals inside
   five minutes and five-on-five goals minus xG. Goalie inputs add minutes in the
   last seven days, shots faced in the last three and regularized full-game goals
   saved above expected. They include relief appearances. Only earlier games count.
3. The 2025–26 replay fits on four previous seasons. The published 2026–27 model
   fits on five. The V2 comparison reproduces its original two- and three-season
   fits on the same dates. Active team and goalie histories reset each season.
4. For each goal count (0, 1, 2, 3+), blend this season's earlier counts with a
   prior equivalent to 1,000 games at the training frequency. Subtract the mean
   fitted probability for that count in training. Add this difference to the
   matchup probability, floor each weight at 0.0001 and normalize. Preserve the
   expected goals conditional on 3+ and each team's share of total goals. The
   model starts once the league has 160 prior games. All games on a date use
   the same history cutoff. The raw correction and prior are independent of odds.
5. Existing first-period odds refreshes save both versions for the same starter
   choices. Grading uses the last paired 1.5 refresh per game for the active
   version and the median no-vig probability of eligible books in that refresh.
   Previous versions retain their original observations. No historical odds
   requests, new paid schedules or market inputs are involved.

## Data and operation

From the dashboard repository on macOS or Linux, use the project virtual environment.

```sh
.venv/bin/python -m pip install -r requirements-research.txt
.venv/bin/python -m backend.moneypuck_raw --verify
.venv/bin/python -m backend.period_research
.venv/bin/python -m backend.period_shots
.venv/bin/python -m backend.train_period_v3 --publish
```

The local app reads the latest published version for the season. Start or restart
it after initial setup. Omit `--publish` to rerun an offline experiment without
changing the active model. Experiments overwrite the CSV and JSON exports.
Published reports and model weights are retained in the local SQLite database.

- [MoneyPuck](https://moneypuck.com/data.htm) supplies 24 annual ZIPs under
  `../data/moneypuck/{shots,goalies,skaters,lines}/`, one combined team CSV
  under `teams/` and two dictionaries under `reference/`. The initial cache
  totaled 388 MiB. The training pipeline uses the shots and goalies, plus the
  team file for V1. Skater and line archives are available for later lineup
  studies. Actual game participants cannot substitute for historical pregame
  lineup announcements.
- `manifest.json` records URLs, timestamps, SHA-256 checksums, byte sizes,
  row counts and game counts. The downloader locks concurrent writers, validates
  ZIP contents and CSV schema, checks season identity and rejects a decline in
  game coverage before replacing a file. Use `--year 2026` for a single start
  year. Use `--force` on the downloader to refresh complete archives explicitly.
  The shot importer’s `--force` rebuilds summaries using the cache.
- The running local dashboard checks every 30 minutes for the 8 a.m. Eastern
  refresh and catches up on startup. Current-season files and the combined team
  file are reusable throughout that daily window. Model fitting is manual.
  The hosted dashboard continues to use its existing data path.
- The first import covered 7,144 official NHL regular-season games. The
  MoneyPuck shot archive lacked Washington at Buffalo on March 25, 2022
  (2021021028). Nine more games had mismatched goal totals. Advanced shot
  inputs were excluded for those games while official outcomes were preserved.
  Individual mismatched goalie samples were also excluded from advanced rates.
  Source revisions and changes to MoneyPuck's xG model limit direct comparisons.
- Local artifacts are `data/first_period_research.sqlite3`,
  `data/period-v3-report.json`, `data/period-v3-holdout.csv` and
  `data/period-v3-current.csv`. The report includes the earlier rolling
  correction experiment, feature comparisons and 5,000 date-bootstrap samples
  summarized as intervals. Files stay outside Git.
