"""Portable scoring shared by historical tests and the local dashboard."""

from math import exp, log

from .first_period_model import over
from .period_features import combine, day_number, Form
from .period_research import SIDES


def sigmoid(x):
    return 1 / (1 + exp(-max(-30, min(30, x))))


def linear(spec, features):
    return spec['bias'] + sum(features[k] * v for k, v in spec['weights'].items())


def boosted(spec, features):
    value = spec['bias']
    for nodes in spec['trees']:
        i = 0
        while nodes[i][0]:
            name, threshold, left, right = nodes[i]
            i = left if features[name] <= threshold else right
        value += nodes[i][1]
    return sigmoid(value)


def rescale(away, home, probability):
    """Preserve the Poisson shape conditional on 0–1 and 2+; derive the new mean."""
    rate = away + home
    z = exp(-rate)
    low = (1 - probability) / (1 + rate)
    high = probability / over(rate)
    two = high * z * rate * rate / 2
    mean = low * rate + high * rate * (1 - z)
    return dict(
        total=mean,
        over=probability,
        goals=[low, low * rate, two, probability - two],
        away_goals=mean * away / rate,
        home_goals=mean * home / rate,
    )


def predict(model, features):
    means = [exp(max(-2.0, min(1.0, linear(model['counts'], features[k])))) for k in SIDES]
    if 'blend' not in model or model['blend'] == {'poisson': 1} and model['calibration'] == [0, 1]:
        return rescale(*means, over(sum(means)))
    game = combine(features)
    candidates = {
        'poisson': over(sum(means)),
        'logistic': sigmoid(linear(model['logistic'], game)),
        'boosted': boosted(model['boosted'], game),
    }
    p = sum(candidates[k] * weight for k, weight in model['blend'].items())
    intercept, slope = model['calibration']
    p = sigmoid(intercept + slope * log(p / (1 - p)))
    return rescale(*means, p)


def offsets(model, buckets):
    """Estimate the current 0/1/2/3+ distribution with a regularized training prior."""
    prior = model['prior']
    denominator = prior + sum(buckets)
    return [
        (n + prior * historic) / denominator - expected
        for n, historic, expected in zip(buckets, model['historic'], model['expected'])
    ]


def adjust(forecast, offsets):
    if not offsets:
        return forecast
    # Preserve the conditional mean within 3+ and the two clubs' scoring shares.
    _, one, two, tail = forecast['goals']
    tail_mean = (forecast['total'] - one - 2 * two) / tail
    weights = [max(0.0001, p + d) for p, d in zip(forecast['goals'], offsets)]
    mass = sum(weights)
    probs = [w / mass for w in weights]
    total = probs[1] + 2 * probs[2] + tail_mean * probs[3]
    ratio = total / forecast['total']
    return dict(
        goals=probs,
        over=probs[2] + probs[3],
        total=total,
        away_goals=forecast['away_goals'] * ratio,
        home_goals=forecast['home_goals'] * ratio,
    )


def prepare_state(games, model):
    state = Form(enriched=model.get('enriched', False))
    for game, period, shots in games:
        state.add(game, period, shots)
    if 'prior' in model:
        model = {**model, 'offsets': offsets(model, state.buckets), 'calibrated_games': state.games}
    return state, model


def project(state, matchup, model):
    game = matchup['game']
    date = game['date']
    if game['game_type'] != 2 or game['schedule_state'] in ('CNCL', 'PPD') or not date:
        return None
    ids, options = {}, {}
    for key in SIDES:
        club = matchup[key]
        starter = club['starter']
        pid = starter.get('player_id') if starter.get('status') == 'Confirmed' else None
        ids[key] = pid
        options[key] = [None] + [p['id'] for p in club['goalies']]
    scenarios = {}
    for away in options['away']:
        for home in options['home']:
            features = state.features(game, {'home': home, 'away': away})
            forecast = adjust(predict(model, features), model.get('offsets'))
            if 'v2' in model:
                ref = predict(model['v2'], features)
                forecast = {**forecast, 'v2': {'over': ref['over'], 'total': ref['total']}}
            scenarios[f'{away or 0}/{home or 0}'] = forecast
    main = scenarios[f'{ids["away"] or 0}/{ids["home"] or 0}']
    result = {**main, 'version': model['version'], 'scenarios': scenarios, 'profiles': {}}
    for key, other in [('away', 'home'), ('home', 'away')]:
        result[key] = {
            'confirmed': ids[key],
            'allowed': main[other + '_goals'],
            'rotation': scenarios['0/0'][other + '_goals'],
            'choices': {},
        }
        team = game[key]['id']
        result['profiles'][key] = {
            **state.team_summary(team),
            'nets': {str(pid or 0): state.net(team, pid, day_number(date)) for pid in options[key]},
        }
    return result
