# First Period V2

These notes describe the original V2 experiment. See [V3](first-period-v3.md) for the current local model and shared cache.

V2 estimates the probability of at least two goals in the first period, plus
each team's expected goals and the probabilities of 0, 1, 2 and 3+ goals. It remains a reference for eligible regular-season games. Open **First Period → View
results** for the tests, or a matchup to change starters. Scenario changes are
computed locally and do not change recorded pregame predictions.

**The evidence does not establish an advantage over V1 or the league rate.**
The biggest current issue is underprediction. Through December 18, 2026, the
model predicted 52.5% Over 1.5 and 58.6% of the evaluated games went over.
Treat the fair prices and market differences as experimental estimates.

## Historical evaluation

| Sample | Games | Observed 2+ | V2 forecast | League Brier | V1 Brier | V2 Brier | V2 with starters |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2025–26 holdout | 1,147 | 54.3% | 52.0% | 0.24880 | 0.24971 | 0.24876 | 0.24876 |
| 2026–27 through Dec 18 | 401 | 58.6% | 52.5% | 0.24350 | 0.24371 | 0.24433 | 0.24405 |

Brier is the average squared difference between the predicted probability and the
0/1 result. Lower is better. The league benchmark is the running share of games
with two or more goals. V1 and V2 use recent goalie rotations. The last column
assumes both starters were known before the game. All 1,548 pairs were verified,
but historical pregame announcement times are unavailable.

The 95% interval for V2 minus V1 Brier was −0.00246 to +0.00052 on the holdout
and −0.00243 to +0.00381 this season. Each estimate resamples 5,000 sets of
whole game dates, preserving same-day dependence. The holdout AUC was 0.502,
close to chance. The current AUC of 0.586 suggests some ranking ability, but
the probabilities remain too low. Mean absolute errors in projected goals were
1.063 and 1.056 respectively.

Removing special teams raised holdout Brier by 0.00014. Removing shot quality
raised it by 0.00004. Omitting goalie or schedule features lowered it by
0.00003 or 0.00009 respectively. These small changes come from refitting with
each group removed. The groups overlap, so the changes do not add up. The next
useful test is whether the underprediction persists in newly recorded games.
Collecting timestamped lineup changes and starter confirmations would also let
us measure the forecast with information actually available at each refresh.

## Reproduce locally

From the project root, with the normal dashboard virtual environment ready, run

```sh
.venv/bin/python -m pip install -r requirements-research.txt
.venv/bin/python -m backend.period_research
.venv/bin/python -m backend.period_shots
.venv/bin/python -m backend.train_period
.venv/bin/python run.py
```

The first command installs the extra offline training tools. The next two
perform network imports, then training runs offline. The importers default to
five preceding seasons and the current season. The V2 trainer uses only the last three completed seasons. Use `--season 20262027` to
limit either import and `--force` to re-fetch completed inputs. A forced NHL
import downloads a play-by-play feed for every selected game. Normal retries
resume at missing games. A training run publishes a new version and replaces
the local report and CSV exports. Archive those exports before retraining if
you need a separate copy.

| Local file | Contents |
| --- | --- |
| `data/first_period_research.sqlite3` | Compact game summaries, checkpoints, fitted models, reports, forecasts and prices |
| `data/period-v2-report.json` | Coverage, validation scores, calibration, intervals, feature tests and splits by season stage and goalie sample |
| `data/period-v2-holdout.csv` | One prediction and outcome per tested 2025–26 game |
| `data/period-v2-current.csv` | One prediction and outcome per current-season test game at training time |

The research database was about 10 MiB after the initial import. It is separate
from dashboard cache cleanup and ignored by Git. To back it up while running,
use SQLite's backup command, for example
`sqlite3 data/first_period_research.sqlite3 ".backup 'data/period-backup.sqlite3'"`.
Raw play-by-play is discarded after normalization. MoneyPuck archives are now retained in the shared cache.
The local runtime loads saved JSON weights without scikit-learn. Render and
custom dashboard database paths do not activate this local store.

## Input and validation rules

- The initial import contained 1,312 regular-season games in each of 2023–24,
  2024–25 and 2025–26, plus 566 games in 2026–27. All 4,502 had NHL period
  records, play-by-play and MoneyPuck shot summaries.
- NHL team goal totals determine outcomes. NHL goalie summary records identify
  starters via `gamesStarted`. Play-by-play supplies first-period shots,
  attempts, early pace, penalties, manpower and goalie attribution. An empty-net
  goal counts toward the team result and is excluded from goalie metrics.
- MoneyPuck's annual shot archive supplies first-period expected goals, chance
  quality, rebounds, rushes, 5-on-5 and power-play xG. High danger means at
  least 0.20 xG per attempt. Game and goalie IDs are normalized before joining.
  Six games had inconsistent goal totals and 305 goalie records disagreed on
  shots or goals. We retained NHL outcomes and excluded the affected advanced
  inputs. Corrected historical feeds can differ from their original publication.
- V2 uses season and recent form, opponent and venue adjustments, rest,
  schedule density, goalie workload, adjusted goals saved above expected and
  save rates. The matchup display compares adjusted actual and expected save
  rates over matched samples. Thin samples shrink toward baseline rates.
  Upcoming games use roster-matched confirmed Daily Faceoff starters or the
  frequency of starts over the team's last ten games. The Season/L5/L10
  controls change the form tables only.
- Each season starts fresh. All games on a date are forecast before that date
  updates the features. Forecasts begin on the first date with at least 160
  earlier games. Only fitted model parameters carry across seasons.
- Fit on 2023–24. Tune regularization and optional probability calibration in
  the first part of 2024–25, then select by rotation Brier in its second part.
  Regularized Poisson won against logistic regression, gradient boosting,
  a weighted blend and their calibrated versions. Refit the chosen specification
  on those two seasons for the 2025–26 holdout. Finally fit on all three
  completed seasons to evaluate and serve 2026–27. The current season supplies
  rolling statistics and evaluation outcomes only.

## Updates and pregame prices

While the local app runs, a background check every 30 minutes targets 8 a.m.
Eastern and catches up on startup. It shares the dashboard's NHL history build
and refreshes the current MoneyPuck shot archive in a worker thread. Failures
leave the last verified records in place. Model fitting remains manual. The
historical test results reflect the training date. Saved pregame results are
graded against newly imported completed games.

Existing manual or enabled automatic first-period odds refreshes save paired
Over/Under history only for sharp books in `movement_bookmakers`. Current odds
keep the full eligible shopping list. For model grading, each saved forecast
retains the aggregate benchmark at 1.5 across all eligible pairs when available.
No historical odds are requested and no new paid refresh is scheduled. A local
forecast accompanies each observation when available. Unchanged prices share
storage while preserving each collection time, provider time and forecast link.
An earlier cached card price can exist before recording starts.

The matchup history compares first and last observations at the same book
and total. The last observed price can precede the actual close. To remove the
margin, divide the implied Over probability by the sum of the two implied
probabilities. Only a paired 1.5 line is compared with V2 Over 1.5. The saved
forecast scorecard uses the last eligible pregame refresh per game for the
active model version and the median no-vig probability of books seen together
at that refresh. A result appears once the NHL record is imported. This
comparison measures probability error and does not establish betting returns.
