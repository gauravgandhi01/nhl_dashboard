"""Walk-forward comparison of first-period calibration, shot context and goalie workload."""

import argparse
import json
import time
from itertools import groupby

import numpy as np
from sklearn.linear_model import PoissonRegressor
from threadpoolctl import threadpool_limits

from .period_features import samples
from .period_predict import offsets, predict, adjust
from .period_research import DEFAULT, connect, encode, years
from .service import today_et
from .train_period import design, regress, evaluate, score


# About one season of prior weight, to damp early swings. The earlier
# residual-only experiment is reported independently for comparison.
PRIOR = 1000
BLOCKS = {
    'calibrated': ('_context_', 'goalie_full_'),
    'shot_context': ('goalie_full_',),
    'goalie_workload': ('_context_',),
    'both': (),
}


class Calibration:
    """Season-local observed minus expected counts, with a zero-centered prior."""

    def __init__(self, prior):
        self.prior = prior
        self.n = 0
        self.residuals = [0.0] * 4

    def record(self, forecast, actual):
        for i, p in enumerate(forecast['goals']):
            self.residuals[i] += int(min(actual, 3) == i) - p
        self.n += 1

    def offsets(self):
        return [x / (self.n + self.prior) for x in self.residuals]


def fit_counts(rows, variant):
    _, sides, _, goals = design(rows, BLOCKS[variant])
    spec = regress(sides, goals, PoissonRegressor(alpha=5, max_iter=500))
    model = {'counts': spec, 'prior': PRIOR, 'enriched': variant != 'calibrated'}
    model['historic'] = (
        np.bincount([min(r['base']['actual'], 3) for r in rows], minlength=4) / len(rows)
    ).tolist()
    model['expected'] = np.mean([predict(model, r['rotation'])['goals'] for r in rows], axis=0).tolist()
    return model


def replay(model, rows):
    calibration = Calibration(200)
    results = {'rotation': [], 'starters': [], 'raw': [], 'rolling': []}
    for _, games in groupby(rows, lambda r: r['game']['date']):
        rolling = calibration.offsets()
        for r in games:
            raw = predict(model, r['rotation'])
            results['raw'].append(raw)
            delta = offsets(model, r['buckets'])
            results['rolling'].append(adjust(raw, rolling))
            results['rotation'].append(adjust(raw, delta))
            results['starters'].append(adjust(predict(model, r['starters']), delta))
            calibration.record(raw, r['base']['actual'])
    return results


def metrics(rows, predictions):
    y = np.array([r['base']['actual'] for r in rows])
    return score(y, np.array([p['over'] for p in predictions]), np.array([p['total'] for p in predictions]))


def compare(training, rows):
    fitted = {name: fit_counts(training, name) for name in BLOCKS}
    outputs = {name: replay(model, rows) for name, model in fitted.items()}
    scores = {name: metrics(rows, p['rotation']) for name, p in outputs.items()}
    scores['v2'] = metrics(rows, outputs['calibrated']['raw'])
    scores['rolling200'] = metrics(rows, outputs['calibrated']['rolling'])
    return scores, fitted, outputs


def train(db, folder, publish=False):
    seasons = years(5)
    cutoff = today_et()
    report = {'seasons': seasons, 'coverage': {}, 'comparisons': {}, 'cutoff': cutoff}
    data = []
    for season in seasons:
        state, rows = samples(db, season, cutoff, enriched=True)
        coverage = {'games': state.games, 'issues': dict(state.issues)}
        report['coverage'][str(season)] = coverage
        print(season, coverage, flush=True)
        if (
            not rows
            or state.issues['missing play-by-play']
            or state.issues['missing shots'] > state.games * 0.01
        ):
            raise ValueError(f'Incomplete season {season}. Run the NHL and shot importers first.')
        if not db.execute(
            "SELECT 1 FROM imports WHERE source=? AND json_extract(info,'$.schema')=3", (f'shots:{season}',)
        ).fetchone():
            raise ValueError('Rebuild the shot summaries with backend.period_shots first.')
        data.append(rows)
    for i in (1, 2, 3):
        scores, _, _ = compare(sum(data[:i], []), data[i])
        report['comparisons'][str(seasons[i])] = scores

    def validation(name):
        return sum(s[name]['brier'] * s[name]['n'] for s in report['comparisons'].values())

    variant = min(BLOCKS, key=validation)
    report['params'] = {
        'family': 'adaptive_poisson',
        'variant': variant,
        'prior': PRIOR,
        'history': 'all_completed',
    }
    print('Frozen feature choice', variant, flush=True)
    for i, key in [(4, 'holdout'), (5, 'current')]:
        # Same fitting seasons and alpha as V2 for a matched comparison.
        scores, fitted, outputs = compare(sum(data[2:i], []), data[i])
        extended = fit_counts(sum(data[:i], []), variant)
        extended_predictions = replay(extended, data[i])
        scores['long_history'] = metrics(data[i], extended_predictions['rotation'])
        report['comparisons'][str(seasons[i])] = scores
        model = {**extended, 'v2': {'counts': fitted['calibrated']['counts']}}
        report[key] = evaluate(
            model,
            data[i],
            folder / f'period-v3-{key}.csv',
            predictions=extended_predictions,
            reference=outputs['calibrated']['raw'],
        )
    for season, scores in report['comparisons'].items():
        print(season, {k: round(v['brier'], 6) for k, v in scores.items()})
    trained = time.time()
    model['version'] = f'v3-{int(trained)}'
    report.update(version=model['version'], trained=trained)
    (folder / 'period-v3-report.json').write_text(json.dumps(report, indent=2) + '\n')
    if publish:
        with db:
            db.execute(
                'INSERT INTO models VALUES(?,?,?,?,?)',
                (model['version'], seasons[-1], trained, encode(model), encode(report)),
            )
        print('Published', model['version'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        '--publish', action='store_true', help='Activate this version locally and retain earlier versions'
    )
    args = parser.parse_args()
    db = connect()
    try:
        with threadpool_limits(limits=1):
            train(db, DEFAULT.parent, args.publish)
    finally:
        db.close()
