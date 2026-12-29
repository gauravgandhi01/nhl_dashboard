"""Explicit offline fitting, model selection, evaluation and export. No network access."""

import csv
import json
import time
from math import log

import numpy as np
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.linear_model import LogisticRegression, PoissonRegressor
from sklearn.metrics import roc_auc_score
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from .first_period_model import over
from .period_features import combine, samples
from .period_predict import predict
from .period_research import DEFAULT, connect, encode, years, SIDES
from .service import today_et

GROUPS = {
    'goalies': ('goalie_',),
    'special_teams': ('pp', 'drawn', 'penalties'),
    'schedule': ('rest', 'trip', 'back_to_back', 'three_in_four'),
    'shot_quality': ('xg', 'danger', 'rush', 'rebound', 'quality', 'adjusted', 'gsax', 'xsv'),
}


def design(rows, exclude=()):
    # Each game contributes both information sets, with equal weight.
    games, sides, labels, goals = [], [], [], []
    for r in rows:
        for mode in ('rotation', 'starters'):
            features = r[mode]
            games.append(combine(features))
            labels.append(r['base']['actual'] >= 2)
            for k in SIDES:
                sides.append(features[k])
                goals.append(r['game'][k]['gf'])

    def matrix(data):
        names = [k for k in data[0] if not any(token in k for token in exclude)]
        return names, np.array([[x[k] for k in names] for x in data])

    return matrix(games), matrix(sides), np.array(labels, dtype=int), np.array(goals)


def regress(matrix, target, estimator):
    names, x = matrix
    scale = StandardScaler()
    estimator.fit(scale.fit_transform(x), target)
    coeff = estimator.coef_.ravel() / scale.scale_
    return {
        'weights': dict(zip(names, coeff.tolist())),
        'bias': float(np.asarray(estimator.intercept_).item() - coeff @ scale.mean_),
    }


def fit(rows, params, exclude=()):
    x, sides, y, goals = design(rows, exclude)
    counts = regress(sides, goals, PoissonRegressor(alpha=params['alpha'], max_iter=500))
    logistic = regress(x, y, LogisticRegression(alpha=1 / params['C'], max_iter=500))
    names, values = x
    gb = GradientBoostingClassifier(
        n_estimators=40, learning_rate=0.035, max_depth=2, min_samples_leaf=90, random_state=5
    ).fit(values, y)
    trees = []
    for tree in gb.estimators_.ravel():
        t = tree.tree_
        nodes = []
        for i, j in enumerate(t.feature):
            if j < 0:
                nodes.append([None, float(t.value[i, 0, 0] * gb.learning_rate)])
            else:
                nodes.append(
                    [names[j], float(t.threshold[i]), int(t.children_left[i]), int(t.children_right[i])]
                )
        trees.append(nodes)
    return {
        'counts': counts,
        'logistic': logistic,
        'boosted': {'trees': trees, 'bias': log(y.mean() / (1 - y.mean()))},
        'blend': params['blend'],
        'calibration': params['calibration'],
    }


def probs(model, rows):
    return np.array([predict(model, r['rotation'])['over'] for r in rows])


def labels(rows):
    return np.array([float(r['base']['actual'] >= 2) for r in rows])


def loss(y, p):
    return float(np.mean((p - y) ** 2))


def select(train, validation):
    split = validation[len(validation) // 2]['game']['date']
    first = [r for r in validation if r['game']['date'] < split]
    second = [r for r in validation if r['game']['date'] >= split]
    params = {'alpha': 20, 'C': 0.001, 'blend': {}, 'calibration': [0.0, 1.0]}
    for key, choices, kind in [('C', [0.0001, 0.001, 0.01], 'logistic'), ('alpha', [5, 25, 100], 'poisson')]:

        def score(value):
            candidate = fit(train, {**params, key: value, 'blend': {kind: 1}})
            return loss(labels(first), probs(candidate, first))

        params[key] = min(choices, key=score)
    fitted = fit(train, params)
    scores, choices = {}, {}
    for name, blend in [
        ('logistic', {'logistic': 1}),
        ('poisson', {'poisson': 1}),
        ('boosted', {'boosted': 1}),
        ('ensemble', {'logistic': 0.4, 'poisson': 0.4, 'boosted': 0.2}),
    ]:
        fitted.update(blend=blend, calibration=[0.0, 1.0])
        p = probs(fitted, first)
        # Regularized Platt adjustment on the first validation block only.
        calibration = LogisticRegression(alpha=2).fit(np.log(p / (1 - p))[:, None], labels(first))
        for suffix, cal in [
            ('', [0.0, 1.0]),
            ('_calibrated', [float(calibration.intercept_[0]), max(0.0, float(calibration.coef_[0, 0]))]),
        ]:
            fitted['calibration'] = cal
            scores[name + suffix] = loss(labels(second), probs(fitted, second))
            choices[name + suffix] = {**params, 'blend': blend, 'calibration': cal}
    winner = min(scores, key=scores.get)
    return {**choices[winner], 'family': winner}, scores


def score(y, p, means=None):
    hit = (y >= 2).astype(float)
    metrics = dict(
        n=len(y),
        brier=loss(hit, p),
        log_loss=float(-np.mean(hit * np.log(p) + (1 - hit) * np.log1p(-p))),
        observed=float(hit.mean()),
        predicted=float(p.mean()),
        auc=float(roc_auc_score(hit, p)) if len(set(hit)) > 1 else None,
    )
    if means is not None:
        metrics.update(
            mae=float(np.mean(abs(y - means))),
            rmse=float(np.sqrt(np.mean((y - means) ** 2))),
            goals=float(means.mean()),
            actual=float(y.mean()),
        )
    return metrics


def paired(rows, delta):
    groups = {}
    for r, d in zip(rows, delta):
        groups.setdefault(r['game']['date'], []).append(d)
    values = np.array([[sum(x), len(x)] for x in groups.values()])
    rng = np.random.default_rng(42)
    sample = values[rng.integers(len(values), size=(5000, len(values)))].sum(axis=1)
    return np.quantile(sample[:, 0] / sample[:, 1], [0.025, 0.975]).tolist()


def evaluate(model, rows, path=None, intervals=True, *, predictions=None, reference=None):
    y = np.array([r['base']['actual'] for r in rows])
    hit = labels(rows)
    v1 = np.array([r['base']['rotation'] for r in rows])
    league = np.array([r['base']['empirical'] for r in rows])
    old = np.array([over(v) for v in v1])
    result = {'league': score(y, league), 'v1': score(y, old, v1)}
    values = {}
    for mode in ('rotation', 'starters'):
        forecasts = predictions[mode] if predictions else [predict(model, r[mode]) for r in rows]
        p = np.array([f['over'] for f in forecasts])
        means = np.array([f['total'] for f in forecasts])
        result[mode] = score(y, p, means)
        values[mode] = (p, means)
    p, means = values['rotation']
    if intervals:
        result['intervals'] = {
            k: paired(rows, (p - hit) ** 2 - (b - hit) ** 2) for k, b in [('v1', old), ('league', league)]
        }
    if reference:
        ref_p = np.array([f['over'] for f in reference])
        result['v2'] = score(y, ref_p, np.array([f['total'] for f in reference]))
        result['intervals']['v2'] = paired(rows, (p - hit) ** 2 - (ref_p - hit) ** 2)
        result['counts'] = {
            'observed': [float(np.mean(np.minimum(y, 3) == i)) for i in range(4)],
            'v2': np.mean([f['goals'] for f in reference], axis=0).tolist(),
            'v3': np.mean([f['goals'] for f in predictions['rotation']], axis=0).tolist(),
        }
    bins = (p * 20).astype(int)
    result['calibration'] = [
        dict(
            lower=int(k) * 5,
            n=int((bins == k).sum()),
            predicted=float(p[bins == k].mean()),
            observed=float(hit[bins == k].mean()),
        )
        for k in sorted(set(bins))
    ]
    result['segments'] = {}
    sample = np.array([r['sample'] for r in rows])
    stage = np.array([(int(r['game']['date'][5:7]) - 10) % 12 for r in rows])
    for key, mask in [
        ('starter_under_5', sample < 5),
        ('starter_5_plus', sample >= 5),
        ('oct_dec', stage <= 2),
        ('jan_apr', stage > 2),
    ]:
        if mask.any():
            mode = 'starters' if key.startswith('starter') else 'rotation'
            result['segments'][key] = score(y[mask], values[mode][0][mask], values[mode][1][mask])
    result['verified_pairs'] = sum(r['base']['known'] for r in rows)
    if path:
        with path.open('w', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(
                [
                    'date',
                    'game_id',
                    'away',
                    'home',
                    'actual_goals',
                    'over_1_5',
                    'league_p',
                    'v1_p',
                    'v3_rotation_p' if reference else 'v2_rotation_p',
                    'v3_rotation_goals' if reference else 'v2_rotation_goals',
                    'v3_starter_p' if reference else 'v2_starter_p',
                    'v3_starter_goals' if reference else 'v2_starter_goals',
                    'both_verified',
                    *(['v2_rotation_p', 'v2_rotation_goals'] if reference else []),
                ]
            )
            for i, r in enumerate(rows):
                g = r['game']
                writer.writerow(
                    [
                        g['date'],
                        g['gameId'],
                        g['away']['abbrev'],
                        g['home']['abbrev'],
                        y[i],
                        int(hit[i]),
                        league[i],
                        old[i],
                        p[i],
                        means[i],
                        values['starters'][0][i],
                        values['starters'][1][i],
                        r['base']['known'],
                        *([reference[i]['over'], reference[i]['total']] if reference else []),
                    ]
                )
    return result


def train(db, folder):
    seasons = years()
    sets, coverage = [], {}
    for season in seasons:
        state, rows = samples(db, season, today_et())
        coverage[str(season)] = {'games': state.games, 'issues': dict(state.issues)}
        print(season, len(rows), coverage[str(season)], flush=True)
        if not rows or state.issues['missing play-by-play'] or state.issues['missing shots']:
            raise ValueError('Complete the research import before training')
        sets.append(rows)
    a, b, c, current = sets
    params, scores = select(a, b)
    print('Frozen specification', params, scores, flush=True)
    report = {'params': params, 'validation': scores, 'coverage': coverage}
    holdout = fit(a + b, params)
    report['holdout'] = evaluate(holdout, c, folder / 'period-v2-holdout.csv')
    report['ablations'] = {
        key: loss(labels(c), probs(fit(a + b, params, group), c)) - report['holdout']['rotation']['brier']
        for key, group in GROUPS.items()
    }
    model = fit(a + b + c, params)
    report['current'] = evaluate(model, current, folder / 'period-v2-current.csv')
    model['version'] = 'v2-' + str(int(time.time()))
    report.update(version=model['version'], trained=time.time(), seasons=seasons)
    with db:
        db.execute(
            'INSERT INTO models VALUES(?,?,?,?,?)',
            (model['version'], seasons[-1], report['trained'], encode(model), encode(report)),
        )
    (folder / 'period-v2-report.json').write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    db = connect()
    try:
        with threadpool_limits(limits=1):
            train(db, DEFAULT.parent)
    finally:
        db.close()
