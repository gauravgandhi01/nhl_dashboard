"""Offline walk-forward tests of closing markets. Never publishes a live forecast."""
import json
import sqlite3

import numpy as np
from threadpoolctl import threadpool_limits

from .closing_lines import snapshot
from .period_features import samples
from .period_research import DEFAULT, SIDES, years
from .puckapi import ROOT
from .runtime_db import database_path
from .service import today_et
from .train_period import paired
from .train_period_v3 import fit_counts, metrics, replay


def implied(price):
    return 100 / (100 + price) if price > 0 else -price / (100 - price)


def with_market(row, game, use_total):
    """Only the paired quote and optional total may enter a feature row."""
    if not game or not game['home_ml'] or not game['away_ml']:
        return None
    if use_total and not game.get('closing_total'):
        return None
    if any(game[s] != row['game'][s]['abbrev'] for s in SIDES):
        raise ValueError(f"Team mismatch for {game['id']}")
    raw = {s: implied(game[s + '_ml']) for s in SIDES}
    result = dict(row)
    for mode in ('rotation', 'starters'):
        result[mode] = {}
        for side, features in row[mode].items():
            advantage = raw[side] / sum(raw.values()) - 0.5
            result[mode][side] = {
                **features,
                'market_strength': advantage,
                'market_gap': abs(advantage) * 2,
                'market_rest': advantage * features['back_to_back'],
                'market_goalie': advantage * features['goalie_full_gsax'],
            }
            if use_total:
                result[mode][side]['market_total'] = game['closing_total']
    return result


def compare(data, lines, use_total):
    matched = []
    for season in data:
        pairs = []
        for row in season:
            extra = with_market(row, lines.get(str(row['game']['gameId'])), use_total)
            if extra:
                pairs.append((row, extra))
        matched.append(pairs)
    test = matched[-1]
    train = sum(matched[:-1], [])
    if not train or not test:
        return None
    rows = [r for r, _ in test]

    def forecast(training, target):
        return replay(fit_counts(training, 'both'), target)['rotation']

    full = forecast(sum(data[:-1], []), rows)
    base = forecast([r for r, _ in train], rows)
    candidate = forecast([r for _, r in train], [r for _, r in test])
    y = np.array([r['base']['actual'] >= 2 for r in rows], dtype=float)

    def errors(forecasts):
        return (np.array([f['over'] for f in forecasts]) - y) ** 2

    return dict(training=len(train), eligible=len(data[-1]), total=use_total,
                v3=metrics(rows, full), matched=metrics(rows, base), market=metrics(rows, candidate),
                interval=paired(rows, errors(candidate) - errors(full)))


def study(db, research):
    cutoff = today_et()
    seasons = years(5)
    lines, data, results = {}, [], []
    for year in seasons:
        state, rows = samples(research, year, cutoff, enriched=True)
        if not rows or state.issues['missing play-by-play'] or state.issues['missing shots'] > state.games * .01:
            raise ValueError(f'Incomplete first-period data for {year}')
        data.append(rows)
        lines.update({str(g['id']): g for g in snapshot(db, year)['games']})
        if year >= seasons[-3]:
            for total in (False, True):
                comparison = compare(data, lines, total)
                if comparison:
                    results.append(dict(season=year, **comparison))
                    print(year, 'ML + total' if total else 'ML', comparison['market']['n'],
                          *(round(comparison[k]['brier'], 6) for k in ('v3', 'matched', 'market')), flush=True)
    if not results:
        raise ValueError('Import closing history before running this study.')
    with db:
        db.execute('CREATE TABLE IF NOT EXISTS period_market (season INTEGER PRIMARY KEY, report TEXT)')
        db.execute('INSERT OR REPLACE INTO period_market VALUES (?,?)',
                   (seasons[-1], json.dumps(dict(cutoff=cutoff, results=results), allow_nan=False)))


if __name__ == '__main__':
    with sqlite3.connect(database_path(ROOT)) as db, sqlite3.connect(f'file:{DEFAULT}?mode=ro', uri=True) as research:
        with threadpool_limits(limits=1):
            study(db, research)
