"""Reproduce the dashboard evaluation offline from a read-only cache."""
import argparse
import asyncio
import csv
import json
import random
import sqlite3
from collections import defaultdict
from contextlib import closing
from math import sqrt
from pathlib import Path

from .cache import Store
from .first_period_model import advanced_inputs, metrics, over, replay
from .first_period_stats import VERSION, team_games
from .providers import Providers
from .service import today_et
from .stats import season_for_date, in_season


class ReadOnlyCache(Store):
    def __init__(self, path):
        self.db = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)


def paired_interval(rows, model, baseline, repeats=5000):
    """Approximate paired 95% RMSE interval, resampling whole game dates."""
    dates = defaultdict(lambda: [0, 0., 0.])
    for r in rows:
        group = dates[r['date']]
        group[0] += 1
        group[1] += (r[model] - r['actual']) ** 2
        group[2] += (r[baseline] - r['actual']) ** 2
    by_date = list(dates.values())
    rng = random.Random(7)
    diff = []
    for _ in range(repeats):
        n, a, b = map(sum, zip(*rng.choices(by_date, k=len(by_date))))
        diff.append(sqrt(a / n) - sqrt(b / n))
    diff.sort()
    return [diff[int(repeats * .025)], diff[int(repeats * .975)]]


async def evaluate(store, cutoff, output=None):
    season = season_for_date(cutoff)
    feed = await Providers(store).stats('team/goalsbyperiod', season, cache_only=True)
    if not feed.data:
        raise SystemExit('Missing cached NHL period summaries for this season.')
    games, rejected = team_games([r for r in feed.data if in_season(r.get('gameId'), season)], cutoff)
    saved = {gid: {'body': json.loads(body)} for gid, body in store.db.execute(
        'SELECT game_id,body FROM first_period_games WHERE season=? AND version=? AND body IS NOT NULL',
        (season, VERSION))}
    state, rows = replay(games, saved, advanced_inputs(store, season))
    if not rows:
        raise SystemExit('Too few games after the warm-up.')
    _, basic = replay(games, saved, ({}, {}))
    if output:
        matchups = {g['gameId']: g for g in games}
        with output.open('w', newline='') as file:
            writer = csv.writer(file)
            writer.writerow(['date', 'game_id', 'away', 'home', 'actual_1p_goals', 'both_starters_verified',
                             'league_mean', 'team_projection', 'rotation_projection', 'starter_scenario',
                             'league_2plus_rate', 'rotation_over_1_5', 'starters_over_1_5'])
            for r in rows:
                game = matchups[r['id']]
                values = [r[k] for k in ('league', 'teams', 'rotation', 'starters', 'empirical')]
                values.extend([over(r['rotation']), over(r['starters'])])
                writer.writerow([r['date'], r['id'], game['away']['abbrev'], game['home']['abbrev'],
                                 r['actual'], r['known'], *(round(x, 6) for x in values)])
    ordered = sorted(rows, key=lambda r: r['rotation'])
    n = len(rows)
    return {'cutoff_exclusive': cutoff, 'excluded_pairs': rejected, 'coverage': state.coverage(),
            'backtest': metrics(rows), 'without_moneypuck': metrics(basic)['models']['rotation'],
            'rmse_delta_95pct': {a + '_minus_' + b: paired_interval(rows, a, b) for a, b in [
                ('rotation', 'league'), ('starters', 'league'), ('starters', 'teams')]},
            'rotation_quartiles': [dict(games=stats['games'], predicted=stats['models']['rotation']['mean'],
                                         actual=stats['actual'], predicted_over=stats['models']['rotation']['p_over'],
                                         actual_over=stats['hit_rate'])
                                   for i in range(4) if (stats := metrics(ordered[i*n//4:(i+1)*n//4]))]}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, default=Path('data/dashboard.sqlite3'))
    parser.add_argument('--before', default=today_et(), help='Exclusive date, YYYY-MM-DD')
    parser.add_argument('--csv', type=Path)
    args = parser.parse_args()
    cache = ReadOnlyCache(args.db)
    with closing(cache.db):
        print(json.dumps(asyncio.run(evaluate(cache, min(args.before, today_et()), args.csv)), indent=2))
