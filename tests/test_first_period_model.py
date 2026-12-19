from copy import deepcopy
from math import exp

import pytest

from backend import first_period_model as model
from backend.backtest_first_period import paired_interval


def game(gid, day, away=1, home=2):
    return {'gameId': gid, 'date': day, 'away': {'id': 1, 'abbrev': 'A', 'gf': away},
            'home': {'id': 2, 'abbrev': 'B', 'gf': home}}


def goalie(pid, tid, ga, shots=10, starter=True):
    return {'teamId': tid, 'playerId': pid, 'starter': starter, 'ga': ga, 'sa': shots}


def matchup():
    return {'game': {'game_type': 2, 'schedule_state': 'OK'},
            'away': {'team': {'id': 1}, 'starter': {'player_id': 11, 'status': 'Confirmed'},
                     'goalies': [{'id': 11}, {'id': 12}]},
            'home': {'team': {'id': 2}, 'starter': {'player_id': 21, 'status': 'Likely'},
                     'goalies': [{'id': 21}, {'id': 22}]}}


def history():
    first = [goalie(11, 1, 3), goalie(21, 2, 1)]
    second = [goalie(12, 1, 0), goalie(22, 2, 0)]
    games = [game(1, '2026-10-01', 1, 3), game(2, '2026-10-02', 0, 0),
             game(3, '2026-10-03'), game(4, '2026-10-03'), game(5, '2026-10-04')]
    saved = {i: {'body': {'goalies': first if i % 2 else second}} for i in range(1, 6)}
    return games, saved


def test_same_day_results_and_start_assignments_do_not_enter_rotation(monkeypatch):
    monkeypatch.setattr(model, 'WARMUP', 2)
    games, saved = history()
    _, rows = model.replay(games[::-1], saved, ({}, {}))
    assert [r['id'] for r in rows] == [3, 4, 5]
    assert rows[0]['league'] == rows[1]['league'] == 2
    assert rows[0]['rotation'] == rows[1]['rotation']
    assert rows[0]['starters'] != rows[1]['starters']
    games[2]['away']['gf'] = 9
    saved[3] = deepcopy(saved[4])
    _, changed = model.replay(games, saved, ({(3, 'A'): 20}, {(3, 22): (3, 6)}))
    for key in ['teams', 'league', 'rotation', 'empirical']:
        assert rows[0][key] == changed[0][key]
        assert rows[1][key] == changed[1][key]
    assert changed[2]['rotation'] != rows[2]['rotation']


def test_slate_and_replay_use_identical_forecasts(monkeypatch):
    monkeypatch.setattr(model, 'WARMUP', 2)
    games, saved = history()
    advanced = ({(1, 'A'): 1.5, (2, 'B'): 3.5}, {(1, 11): (5, 2.5)})
    state, _ = model.replay(games[:2], saved, advanced)
    _, rows = model.replay(games, saved, advanced)
    m = matchup()
    projection = state.project(m)
    assert projection['home']['confirmed'] is None
    assert projection['home']['rotation'] == projection['home']['allowed']
    assert projection['away']['choices']['11'] > projection['away']['choices']['12']
    assert projection['away']['allowed'] == projection['away']['choices']['11']
    m['home']['starter']['status'] = 'Confirmed'
    assert state.project(m)['total'] == pytest.approx(rows[0]['starters'])
    m['away']['starter']['status'] = m['home']['starter']['status'] = 'Unknown'
    assert state.project(m)['total'] == pytest.approx(rows[0]['rotation'])
    m['game']['schedule_state'] = 'PPD'
    assert state.project(m) is None
    m['game'] = {'game_type': 1}
    assert state.project(m) is None


def test_warmup_missing_inputs_and_partial_appearances(monkeypatch):
    games, saved = history()
    state, rows = model.replay(games, saved, ({}, {}))
    assert state.project(matchup()) is None and model.metrics(rows) is None
    monkeypatch.setattr(model, 'WARMUP', 1)
    saved = {1: {'body': {'goalies': [goalie(11, 1, 1, 4), goalie(12, 1, 2, 6, False)]}}}
    state, rows = model.replay(games, saved, ({}, {}))
    assert state.attack[2].shots.mean == 10 and state.attack[1].shots.n == 0
    assert list(state.starts[1]) == [11]
    assert state.goalie_factor(2) == state.goalie_factor(1, 55) == 1
    assert model.metrics(rows)['known'] == 0
    assert all(r['rotation'] == r['starters'] for r in rows)
    assert state.coverage()['team_xg'] == 0


def test_probability_scores_and_paired_interval():
    rows = [{'date': day, 'league': 2, 'teams': 2, 'rotation': 2, 'starters': 2,
             'known': True, 'actual': value, 'empirical': .5}
            for day, value in [('2026-10-03', 1), ('2026-10-04', 3)]]
    m = model.metrics(rows)
    assert m['models']['rotation']['rmse'] == m['models']['rotation']['mae'] == 1
    p = 1 - 3 * exp(-2)
    assert m['models']['rotation']['brier'] == pytest.approx((p*p + (1-p)**2) / 2)
    assert m['empirical_brier'] == .25
    assert paired_interval(rows, 'rotation', 'league', 100) == [0, 0]
