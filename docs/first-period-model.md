# First-period goal projections · V1

See [V3](first-period-v3.md) for the current local forecast and [V2](first-period-v2.md) for its predecessor.

**Use this model as an experimental matchup comparison.** The first replay found
a small reduction in total-goal error, with no clear evidence that the gain will
persist. The 2+ goal probabilities were too low on average.

## First evaluation

The local 2026–27 cache held 566 verified regular-season games through December 18.
The first 165 established the baseline. Each subsequent game used only games
dated before its own Eastern calendar date. This left 401 forecasts from October 23
through December 18, with 1.870 goals per first period and 58.6% reaching two goals.

| Estimate | Mean goals | MAE | RMSE | Mean P(2+) | Brier |
| --- | ---: | ---: | ---: | ---: | ---: |
| Running league average | 1.843 | 1.050 | 1.345 | 55.0% | 0.2442 |
| Teams only | 1.844 | 1.045 | 1.337 | 55.0% | 0.2430 |
| Teams and recent goalie rotation | 1.836 | 1.047 | 1.338 | 54.7% | 0.2437 |
| Teams with actual starters assumed known | 1.834 | 1.045 | 1.337 | 54.6% | 0.2430 |

MAE is the mean absolute miss in goals. RMSE gives more weight to large
misses. Brier is the mean squared error of the 2+ probability, scored against a
zero or one. Lower is better for all three errors. The running league 2+ rate,
used directly without a Poisson assumption, scored 0.2435 Brier.

The rotation model reduced RMSE by 0.0069 goals, about 0.5%. A paired bootstrap
of 5,000 samples of game dates gave an approximate 95% interval of −0.0150 to
+0.0012 goals for model minus league RMSE. Both improvement and slight worsening
are plausible. The method keeps each day's games together but does not capture
all dependence across dates. The starter scenario barely changed RMSE versus
teams alone (−0.0001, interval −0.0049 to +0.0050).

The highest projected quarter averaged 2.15 actual goals versus 1.83 in the
lowest quarter. The second quarter averaged 1.65, so ordering was inconsistent.
Removing both MoneyPuck inputs raised rotation RMSE slightly to 1.339 and
improved Brier slightly to 0.2433. There is no reliable profitability result.

## How the forecast works

- The model starts on the first date with at least 160 earlier games in that
  season. Each team starts at its league home or away scoring rate, pulled toward
  the overall per-team rate by 40 games. No previous season fills a gap.
- Attack and opposing defense each contribute a fractional adjustment to that
  rate. The weights are 35% first-period goals, 30% first-period shots on goal
  and 35% full-game five-on-five expected goals. Goals blend season, venue and
  last-ten rates with weights 65%, 20% and 15%. The respective prior sample
  sizes are 45, 35 and 35 games. Shots and expected goals use 16 and 20 games.
  Each rate is shrunk toward its running league average. Missing data adds
  zero adjustment. The combined team multiplier has a floor of 0.5.
- Each opposing goalie multiplies this estimate by one plus a weighted relative
  deviation from league performance. First-period goals per shot carry 35%
  weight with a 600-shot prior. Full-game goals per expected goal carry 65%
  weight with a 90-expected-goal prior. These fixed weights are modeling
  choices. They have not been optimized against the test results.
- The default forecast uses a confirmed starter matched to the roster, otherwise
  the average goalie adjustment from up to ten earlier verified starts for that
  team. A new goalie without history receives a neutral adjustment. Each
  scenario changes how many goals the other team is projected to score.
- The sum of the two means is the expected first-period total. For a Poisson
  count with mean λ, the chance of at least two goals is 1 − exp(−λ)(1 + λ).
  Fair American odds are a direct conversion of that probability. Prices never
  enter the model. Historical team frequencies, forecast probabilities and
  sportsbook prices measure different things.

## What the replay can verify

The primary rotation test never reads the identity of that game's starter as
an input. The second scenario uses verified starters from completed games but
only earlier performance. Both starters were identified in all 401 games.
It measures what might have been possible with perfect lineup information.
Historical pregame starter announcements were largely unavailable. The replay
uses the current versions of earlier games' statistics. Provider corrections
and publication delays may differ from what was visible at the original time.

The team shot input sums first-period shots faced by all verified opposing
goalies, including relief appearances. It excludes shots without a goalie.
There were 1,132 team shot records and 1,116 team expected-goal records at
evaluation. MoneyPuck expected goals cover entire games. A changing cache can
change a replay, even for the same cutoff.

## Next data to test

1. Retain compact first-period shot location, shot type, rebound and manpower
   summaries during existing NHL play-by-play processing. This would separate
   shot volume from chance quality and isolate early power plays.
2. Save timestamped pregame starter reports, lineup changes, predictions and
   paired market prices at each existing refresh. Compare the frozen forecasts
   to outcomes and the no-vig market on the same games.
3. Validate on more independent games, ideally additional seasons replayed
   separately with season resets. Test probability calibration on earlier
   games before evaluating it on untouched later dates.

## Reproduce offline

From the project root, with the season's NHL summaries in the local cache, run

```sh
.venv/bin/python -m backend.backtest_first_period --before 2026-12-19 --csv data/first-period-replay.csv
```

The cutoff is exclusive and defaults to today Eastern. The command opens SQLite
read-only, makes no network calls, prints metrics and intervals, and writes one
row per evaluated game if a CSV path was supplied. Use `--db` for another
dashboard database. The page recalculates the comparison from available records
for the selected date. The date bootstrap runs only in the offline command.
