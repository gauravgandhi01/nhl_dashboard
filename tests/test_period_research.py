import asyncio
from datetime import datetime, timezone

import pytest

from backend.period_features import reconcile, samples
from backend.period_local import LocalResearch, due_after
from backend.period_predict import predict, rescale
from backend.period_research import connect, encode, period_data
from backend.period_shots import shot_summaries
from backend.first_period_odds import market_pairs


def shot(**replace):
    row = dict(
        isPlayoffGame='0',
        period='1',
        game_id='20001',
        season='2023',
        team='AWAY',
        teamCode='CHI',
        goal='0',
        xGoal='.22',
        event='SHOT',
        time='254',
        shotRush='1',
        shotRebound='0',
        homeSkatersOnIce='5',
        awaySkatersOnIce='5',
        shotOnEmptyNet='0',
        goalieIdForShot='11.0',
        shotGeneratedRebound='1',
        xShotWasOnGoal='.8',
    )
    return {**row, **replace}


def game():
    return dict(
        gameId=2023020001,
        date='2023-10-10',
        away=dict(id=1, abbrev='CHI', gf=1),
        home=dict(id=2, abbrev='TOR', gf=0),
    )


def test_shots_normalization_reconciliation_and_empty_net():
    rows = [
        shot(),
        shot(time='333', homeSkatersOnIce='4', event='MISS', shotRebound='1'),
        shot(time='1110', shotOnEmptyNet='1', goal='1', event='GOAL', xGoal='.95'),
        shot(isPlayoffGame='1'),
        shot(period='2'),
    ]
    record = shot_summaries(rows, 2023)[2023020001]
    a = record['away']
    assert (a['attempts'], a['sog'], a['even'], a['rebound'], a['goals']) == (3, 2, 1, 1, 1)
    assert a['xg5'] == a['pp_xg'] == 0.22 and a['xg10'] == 0.44
    net = record['nets']['11']
    assert net['ga'] == 0 and net['xga'] == 0.44
    p = {'goalies': [dict(playerId=11, sa=1, ga=0)]}
    assert reconcile(game(), p, record)[1][11] == net
    p['goalies'][0]['sa'] = 2
    assert reconcile(game(), p, record)[1] == {}
    record['home']['goals'] = 2
    assert reconcile(game(), p, record) == ({}, {}, ['goal mismatch'])


def test_pbp_block_shooter_and_manpower():
    g = game()
    g['away']['gf'] = 0

    def play(kind, **details):
        return dict(
            periodDescriptor=dict(number=1),
            typeDescKey=kind,
            timeInPeriod='03:30',
            situationCode='1541',
            details=details,
        )

    pbp = dict(
        id=g['gameId'],
        gameState='FINAL',
        homeTeam={'id': 2},
        awayTeam={'id': 1},
        rosterSpots=[dict(playerId=5, teamId=1)],
        plays=[
            play('blocked-shot', eventOwnerTeamId=2, shootingPlayerId=5),
            play('penalty', eventOwnerTeamId=2),
            play('period-end'),
        ],
    )
    official = [dict(playerId=10 + i, teamAbbrev=team, gamesStarted=1) for i, team in enumerate(['CHI', 'TOR'])]
    result = period_data(g, pbp, official)
    assert result['teams']['home']['penalties'] == 1
    assert result['teams']['away']['early5'] == result['teams']['away']['pp_attempts'] == 1
    assert len(result['goalies']) == 2 and all(p['sa'] == 0 for p in result['goalies'])


def test_rotation_date_isolation_and_season_reset(tmp_path):
    db = connect(tmp_path / 'test.db')
    for i in range(163):
        g = game()
        g['date'] = '2023-10-10' if i < 160 else '2023-10-11'
        g['gameId'] += i
        db.execute(
            'INSERT INTO games(id,season,day,game) VALUES(?,?,?,?)',
            (g['gameId'], 20232024, g['date'], encode(g)),
        )
    state, rows = samples(db, 20232024, '2023-10-12')
    assert len(rows) == 3 and rows[0]['rotation'] == rows[2]['rotation']
    g['home']['gf'] = 7
    db.execute('UPDATE games SET game=? WHERE id=2023020161', (encode(g),))
    assert samples(db, 20232024, '2023-10-12')[1][-1]['rotation'] == rows[-1]['rotation']
    assert samples(db, 20242025, '2025-04-01')[0].games == 0
    assert state.games == 163
    db.close()


def test_portable_scoring_and_distribution():
    f = {'away': {'x': 1}, 'home': {'x': 2}}
    m = {
        'counts': {'bias': 0, 'weights': {'x': 0.1}},
        'logistic': {'bias': 0, 'weights': {}},
        'boosted': {'bias': 0, 'trees': [[['x', 2, 1, 2], [None, -0.2], [None, 0.2]]]},
        'calibration': [0, 1],
        'blend': {'logistic': 1},
    }
    pred = predict(m, f)
    assert pred['over'] == 0.5 and sum(pred['goals'][2:]) == pytest.approx(0.5)
    assert pred['away_goals'] + pred['home_goals'] == pytest.approx(pred['total'])
    assert pred['away_goals'] < pred['home_goals']
    m['blend'] = {'boosted': 1}
    assert predict(m, f)['over'] > 0.5
    for p in [0.05, 0.55, 0.95]:
        result = rescale(0.7, 1.2, p)
        assert sum(result['goals']) == pytest.approx(1)
        assert sum(result['goals'][:2]) == pytest.approx(1 - p)
        assert result['total'] >= 2 * p


def test_prospective_observations_deduplicate_retain_and_lock(tmp_path):
    research = LocalResearch(tmp_path / 'test.db')
    g = dict(id=1, gameState='FUT', startTimeUTC='2026-12-20T00:00:00Z')
    payload = {
        'bookmakers': [
            {
                'key': key,
                'markets': [
                    {
                        'key': 'totals_p1',
                        'outcomes': [
                            dict(name=s, price=-110, point=t) for s in ('Over', 'Under') for t in (1.5, 2.5)
                        ],
                    }
                ],
            }
            for key in ('novig', 'pinnacle')
        ]
    }
    pairs = market_pairs(payload)
    assert len(pairs) == 4
    for t in (10, 20):
        research.observe(g, t, pairs, {'over': t / 100})
    assert research.db.execute('SELECT count(*) FROM quotes').fetchone()[0] == 4
    pairs[0]['over'] = 125
    research.observe(g, 30, pairs, {'over': 0.55})
    research.observe({**g, 'gameState': 'LIVE'}, 40, pairs, None)
    research.observe(g, 2000000000, pairs, None)
    h = research.history(1)
    assert len(h['pairs']) == 4 and h['actual'] is None
    assert h['pairs'][0]['first']['forecast']['over'] == 0.1
    assert h['pairs'][0]['latest']['forecast']['over'] == 0.55
    assert h['pairs'][0]['latest']['over'] == 125
    assert research.db.execute('SELECT count(*) FROM forecasts').fetchone()[0] == 3
    asyncio.run(research.close())


def test_once_daily_catchup():
    first = datetime(2026, 12, 19, 8, tzinfo=timezone.utc)
    assert due_after(first) == first.timestamp()
    assert due_after(first.replace(hour=7)) == first.timestamp() - 86400


def test_last_eligible_snapshot_graded_once_against_same_books(tmp_path):
    r = LocalResearch(tmp_path / 'observed.db')
    g = dict(id=1, gameState='PRE', startTimeUTC='2026-12-20T00:00:00Z')

    def pair(book, o, u):
        return dict(bookmaker=book, name=book, over=o, under=u, total=1.5, updated_at=None)

    a, b = pair('novig', -150, 150), pair('pinnacle', 100, -100)
    for t, books in [(1, [a, b]), (2, [a]), (3, [a])]:
        r.observe(g, t, books, {'over': 0.1 * t, 'version': 'v2'})
    assert r.db.execute('SELECT count(*) FROM observations').fetchone()[0] == 4
    assert r.db.execute('SELECT count(*) FROM quotes').fetchone()[0] == 2
    assert r.grade('v2', '2026-12-20') == {'n': 0}
    r.db.execute('INSERT INTO games(id,day,game) VALUES(?,?,?)', (1, '2026-12-19', encode(game())))
    assert r.grade('v2', '2026-12-19') == r.grade('other', '2026-12-20') == {'n': 0}
    result = r.grade('v2', '2026-12-20')
    assert result == pytest.approx(
        {'n': 1, 'observed': 0, 'predicted': 0.3, 'brier': 0.09, 'market_brier': 0.36}
    )
    assert r.history(1)['actual'] == 1
    r.observe(g, 4, [pair('fanduel', 100, -100)], {'over': 0.4, 'version': 'v2'})
    assert r.grade('v2', '2026-12-20')['market_brier'] == pytest.approx(0.25)
    assert r.db.execute('SELECT count(*) FROM quotes').fetchone()[0] == 2
    asyncio.run(r.close())


def test_adaptive_distribution_and_scenario_consistency():
    from backend.period_predict import adjust, offsets, prepare_state, project

    model = {
        'version': 'v3-1',
        'counts': {'bias': 0, 'weights': {}},
        'prior': 1000,
        'expected': [0.2, 0.3, 0.25, 0.25],
        'historic': [0.2, 0.3, 0.25, 0.25],
        'v2': {'counts': {'bias': 0, 'weights': {}}},
    }
    current = [(game(), {}, {}) for _ in range(200)]
    state, prepared = prepare_state(current, model)
    assert 'offsets' not in model
    assert prepared['offsets'] == pytest.approx([-0.2 / 6, 0.7 / 6, -0.25 / 6, -0.25 / 6])
    assert offsets(model, [0] * 4) == pytest.approx([0] * 4)
    raw = rescale(1, 1, 0.5)
    for change in (prepared['offsets'], [-0.8, 0.4, 0.1, 0.3]):
        result = adjust(raw, change)
        assert min(result['goals']) > 0 and sum(result['goals']) == pytest.approx(1)
        assert sum(result['goals'][2:]) == pytest.approx(result['over'])
        assert result['total'] == pytest.approx(result['home_goals'] + result['away_goals'])
    matchup = {'game': dict(game(), game_type=2, schedule_state='OK', date='2023-10-11')}
    for k in ('away', 'home'):
        matchup[k] = {'goalies': [{'id': 10}], 'starter': {'status': 'Expected', 'player_id': 10}}
    result = project(state, matchup, prepared)
    assert result['over'] == result['scenarios']['0/0']['over']
    assert result['v2']['over'] - result['over'] == pytest.approx(1 / 12)
    assert result['away']['confirmed'] is None


def test_new_features_only_see_prior_appearances_and_attempts():
    from backend.period_features import Form, day_number

    records = shot_summaries(
        [
            shot(arenaAdjustedShotDistance='12', timeSinceFaceoff='4', homeTeamGoals='0', awayTeamGoals='0'),
            shot(time='500', goal='1', event='GOAL', homeTeamGoals='0', awayTeamGoals='0'),
            shot(time='700', goal='0', homeTeamGoals='0', awayTeamGoals='1'),
        ],
        2023,
    )
    raw = records[2023020001]
    assert raw['away']['close'] == 1
    assert raw['away']['off_draw_xg'] == pytest.approx(0.22)
    assert raw['away']['before_goal_xg'] == pytest.approx(0.44)
    assert raw['away']['after_goal_xg'] == pytest.approx(0.22)
    raw['workload'] = {'11': [3600, 31, 1.1]}
    form = Form(enriched=True)
    form.add(game(), {}, raw)
    net = form.goalie(11, day_number('2023-10-11'))
    assert net['full_shots_3'] == 31 and net['full_minutes_7'] == 60
    assert form.goalie(11, day_number('2023-10-18'))['full_minutes_7'] == 0


def test_v3_scores_paired_v2_only_at_saved_refresh(tmp_path):
    r = LocalResearch(tmp_path / 'paired.db')
    g = dict(id=1, gameState='PRE', startTimeUTC='2026-12-20T00:00:00Z')
    price = dict(bookmaker='novig', name='Novig', over=-120, under=120, total=1.5, updated_at=None)
    r.observe(g, 1, [price], {'over': 0.9, 'version': 'v2'})
    r.observe(g, 2, [price], {'over': 0.45, 'version': 'v3', 'v2': {'over': 0.55}})
    r.db.execute('INSERT INTO games(id,day,game) VALUES(?,?,?)', (1, '2026-12-19', encode(game())))
    scores = r.grade('v3', '2026-12-20')
    assert scores['n'] == 1
    assert scores['v2_brier'] == pytest.approx(0.55**2)
    assert scores['brier'] == pytest.approx(0.45**2)
    asyncio.run(r.close())
