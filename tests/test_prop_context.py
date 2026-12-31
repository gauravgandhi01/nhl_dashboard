import sqlite3

import pytest

from backend.backtest_team_totals import examples, fit, player_check
from backend.prop_context import attempt_trend, goalie_effect, markets, team_market
from backend.prop_suggestions import evaluate, prices
from backend.team_projection import home_probability

DAY = '2026-12-31'
NOW = 1798718400


def test_attempts_use_matched_minutes_and_require_coverage():
    rows = [dict(toi='20:00')] * 5 + [dict(toi='10:00')] * 15
    assert attempt_trend(rows, [4]*5 + [2]*15) == dict(recent=12, baseline=12, delta=0)
    assert attempt_trend(rows, [8]*4 + [None] + [2]*10 + [None]*5)['delta'] == 1
    assert attempt_trend(rows, [2]*5 + [4]*15)['delta'] == -1
    assert attempt_trend(rows, [None]*2 + [4]*18) is None
    assert attempt_trend(rows, [4]*14) is None
    assert attempt_trend(rows, [4]*5 + [0]*15) is None


def test_goalie_verified_team_and_status_cutoff_and_shrinkage():
    rows = [dict(teamAbbrev='TOR', goalieFullName='Test Goalie', playerId=1, gameId=i,
                 timeOnIce=3600, gameDate='2026-12-30' if i < 5 else DAY) for i in range(6)]
    mp = {('1', str(i)): dict(xGoals=3, goals=2 if i < 5 else 80) for i in range(6)}

    def effect(status='Confirmed', team='TOR', market=None):
        return goalie_effect(dict(name='Test Goalie', status=status), team, rows, mp, DAY, market)

    assert effect()['gsax60'] == 1
    assert effect()['delta'] == pytest.approx(-2/3)
    assert effect('Likely')['delta'] == pytest.approx(-1/3)
    assert effect('Probable', market={'total': 6})['delta'] == pytest.approx(-1/6)
    assert effect('Unconfirmed') is None
    assert effect('Unknown') is None
    assert effect(team='BOS') is None
    rows.append(dict(rows[0], playerId=2))
    assert effect() is None


def test_team_estimate_preserves_total_and_only_uses_fresh_paired_inputs():
    db = sqlite3.connect(':memory:')
    db.execute('CREATE TABLE moneyline_movement (date, game_id, book, away, home, total, first_at, last_at)')
    for book, age, total in [('pinnacle', 2, 6), ('novig', 2, 9), ('stale', 3601, 8), ('future', -5, 8)]:
        db.execute('INSERT INTO moneyline_movement VALUES(?,?,?,?,?,?,?,?)',
                   (DAY, 1, book, 150, -150, total, NOW-age, NOW-age))
    inputs = markets(db, DAY, NOW)
    assert inputs[1] == pytest.approx((6, .6))
    h = team_market(*inputs[1], True)
    a = team_market(*inputs[1], False)
    assert h['goals'] + a['goals'] == 6 and h['goals'] > 3 > a['goals']
    assert team_market(6, None, False)['goals'] == 3
    assert home_probability(-110, -110) == .5
    assert home_probability(None, 100) is None
    db.close()


def test_holdout_removes_shootout_and_requires_prior_player_history():
    game = dict(id='2025020001', home='TOR', away='BUF', closing_total=6, home_ml=-150, away_ml=150,
                ended_in='SO', home_score=4, away_score=3)
    rows = list(examples([game, dict(game, id='2025030001')]))
    assert [r[-1] for r in rows] == [3, 3] and fit(rows) == 0
    samples = [dict(day=i, team='TOR', gid=str(i), pid='p', outcomes={'point': i%2 == 0},
                    attempts=1, toi='15:00') for i in range(21)]
    result = player_check(reversed(samples), {str(i): game for i in range(21)})['point']
    assert result['n'] == 1 and result['base_brier'] == .25 and result['adjusted_brier'] < .25


def test_novig_needs_150_net_each_side_and_suggested_uses_next_price():
    q = dict(bookmaker='novig', updated_at='2026-12-31T12:00:00Z', side='over',
             price=210, effective_price=200, bet_limit=75)
    other = dict(q, side='under', price=-190, effective_price=-200, bet_limit=299.99)
    quotes = [q, other]
    player = dict(markets={'shots':[dict(point=2.5, quotes=quotes)]})

    def group():
        return prices(player, NOW)['shots', 2.5]

    assert group()['over'] and not group()['pairs'] and not group()['under']
    other['bet_limit'] = 300
    assert len(group()['pairs']) == 1
    for size in [None, 0, 74.99]:
        q['bet_limit'] = size
        assert not group()['over'] and not group()['pairs']
    for book in 'abc':
        for side in ('over', 'under'):
            quotes.append(dict(q, bookmaker=book, side=side, price=-110, effective_price=-110))
    quotes.append(dict(q, bookmaker='d', price=110, effective_price=110))
    rows = [dict(shots=4, toi='15:00', points=1)] * 20
    defense = dict(rank=2, eligible=32)
    base = evaluate(rows, 'shots', 2.5, 'over', group(), defense)
    assert base['quote']['bookmaker'] == 'd'
    context = dict(attempts=dict(delta=.8), team=dict(delta=.3), goalie=dict(delta=-.2))
    shot = evaluate(rows, 'shots', 2.5, 'over', group(), defense, context)
    point = evaluate(rows, 'points', .5, 'over', group(), defense, context)
    assert shot['estimate'] == pytest.approx(base['estimate'] + .008)
    assert point['estimate'] == pytest.approx(base['estimate'] + .001)
    assert set(shot['context']) == {'attempts'} and set(point['context']) == {'team','goalie'}
