# Prop projection checks

Run `python -m backend.backtest_team_totals` from the dashboard directory.
It reads the imported closing lines and, when available, the shared 2025–26
MoneyPuck skater archive. It makes no network requests or paper picks.

## Team scoring

Fit a single coefficient on 2,624 regular-season games from 2023–24 and
2024–25. Use both sides of each game and remove shootout deciding goals
from the targets. The coefficient minimizes squared team-goal error while
keeping the home and away estimates equal to the posted game total in sum.
Normalize each pair of closing moneyline probabilities to sum to one.

`team goals = game total / 2 + 3.111053 × (team win probability − 0.5)`

In 1,312 held-out 2025–26 regular-season games, the moneyline split reduced
mean absolute error by about 0.007 goals per team. Both methods had the same
average bias because the combined goal estimate was unchanged.

| Method | Mean absolute error | Root mean squared error | Mean error |
| --- | ---: | ---: | ---: |
| Even split | 1.3734 | 1.7233 | −0.0424 |
| Moneyline split | 1.3662 | 1.7039 | −0.0424 |

## Player outcomes

For each 2025–26 appearance after 20 earlier appearances, start with the
player's hit rate in prior games that season. Add just the team-goal adjustment
for scoring markets or the attempts-per-60 adjustment for shots. Compare
squared probability error on the same observations. Lower Brier scores are
better. Each row includes 31,406 appearances.

| Outcome | Prior hit rate | With adjustment |
| --- | ---: | ---: |
| At least one point | 0.211219 | 0.211196 |
| At least one goal | 0.127607 | 0.127583 |
| At least one assist | 0.178562 | 0.178554 |
| At least three shots | 0.155228 | 0.155200 |

The differences are small. These checks isolate the added signals against
a simple historical baseline. Live prop consensus may already reflect them.
The evaluation uses closing game lines, which can differ from earlier quotes.
It does not reconstruct historical prop availability, Novig size, or pregame
starter confirmations. It cannot establish profitability, validate the full
board score, or estimate the goalie effect. The forward paper record remains
the place to evaluate saved picks at actual observed prices.
