import pytest

from backend.signals import matchup_signals


def game(n, win=True, **changes):
    return {'id': n, 'season': 20262027, 'gameDate': f'2026-10-{n:02}', 'gameType': 2,
            'gameState': 'OFF', 'gameScheduleState': 'OK',
            'homeTeam': {'id': 1, 'abbrev': 'HME', 'score': 3 if win else 1},
            'awayTeam': {'id': 2, 'abbrev': 'AWY', 'score': 1 if win else 3}, **changes}


TARGET = game(20, gameState='FUT')
UNKNOWN = {'name': None, 'status': 'Unknown'}
CONFIRMED = {'name': 'Test Goalie', 'status': 'Confirmed'}


def ids(flags):
    return [f['id'] for f in flags]


@pytest.mark.parametrize('state', ['OFF', 'FINAL', 'FUT', 'PRE'])
def test_second_night_includes_played_and_scheduled_previous_night(state):
    assert 'back_to_back' in ids(matchup_signals(TARGET, 1, [game(19, gameState=state)]))


def test_second_night_detail_is_opponent_and_score():
    flags = matchup_signals(TARGET, 1, [game(19)])
    assert flags[0]['detail'] == 'vs AWY: 3-1'
    flags = matchup_signals(TARGET, 2, [game(19)])
    assert flags[0]['detail'] == '@ HME: 1-3'


def test_b2b_excludes_postponed_same_day_and_two_days_ago():
    rows = [game(19, gameScheduleState='PPD'), game(18), game(20)]
    assert 'back_to_back' not in ids(matchup_signals(TARGET, 1, rows))
    assert matchup_signals({**TARGET, 'gameScheduleState': 'PPD'}, 1, [game(19)]) == []


def test_winning_record_with_three_losses_including_overtime():
    rows = [game(n) for n in range(1, 6)] + [game(n, False) for n in range(6, 9)]
    rows[-1]['gameOutcome'] = {'lastPeriodType': 'SO'}
    flags = matchup_signals(TARGET, 1, rows)
    assert flags[0]['label'] == 'Winning team / L3'
    assert '5-2-1' in flags[0]['detail']
    assert matchup_signals(TARGET, 2, rows) == []


def test_two_losses_ties_and_broken_streak_do_not_trigger():
    rows = [game(n) for n in range(1, 6)] + [game(n, False) for n in range(6, 8)]
    assert matchup_signals(TARGET, 1, rows) == []
    tied_record = [game(n) for n in range(1, 4)] + [game(n, False) for n in range(4, 7)]
    assert matchup_signals(TARGET, 1, tied_record) == []
    broken = [game(n) for n in range(1, 6)] + [game(n, False) for n in range(6, 9)] + [game(9)]
    assert matchup_signals(TARGET, 1, broken) == []


def test_streak_is_not_capped_at_five_and_does_not_cross_seasons():
    rows = [game(n) for n in range(1, 8)] + [game(n, False) for n in range(8, 14)]
    assert matchup_signals(TARGET, 1, rows)[0]['label'] == 'Winning team / L6'
    assert matchup_signals(TARGET, 1, [{**r, 'season': 20252026} for r in rows]) == []
    assert matchup_signals(TARGET, 1, [{**r, 'gameType': 1} for r in rows]) == []


def test_future_selected_game_and_incomplete_scores_not_in_streak():
    rows = [game(n) for n in range(1, 6)] + [game(n, False) for n in range(6, 9)]
    assert 'losing_streak' in ids(matchup_signals(TARGET, 1, rows + [TARGET, game(21)]))
    rows[-1]['homeTeam']['score'] = None
    assert matchup_signals(TARGET, 1, rows) == []


def test_flag_context_preserves_missing_stats_and_excludes_future_or_invalid_games():
    from backend.signals import flag_context

    rows = [game(21), TARGET, game(19, gameOutcome={'lastPeriodType': 'SO'}),
            game(18, gameScheduleState='PPD'), game(17, gameState='FUT'),
            game(16, False), game(15, gameScheduleState='CNCL'),
            game(14, season=20252026), game(13, gameType=1), game(16, False)]
    expected = {(1, 16): {'xGoalsFor': '2.1', 'xGoalsAgainst': '3.2'},
                (2, 19): {'xGoalsFor': 7, 'xGoalsAgainst': 2}}
    c = flag_context(TARGET, 1, rows, expected, {(1, 19): 32, (2, 16): 30})
    assert c['nights'] == [1, 3, 4]
    assert c['road'] == 0 and c['overtime'] == 'SO'
    assert c['results'] == [
        dict(win=1, gf=2, shots=32, xgf=None, xga=None),
        dict(win=0, gf=1, shots=None, xgf=2.1, xga=3.2)]
    away = flag_context(TARGET, 2, rows, expected, {})
    assert away['road'] == 4 and away['results'][0]['gf'] == 1
    assert away['results'][0]['xgf'] == 7
    assert flag_context(TARGET, 2, [], {}, {}) is None
    assert flag_context({**TARGET, 'gameScheduleState': 'CNCL'}, 1, rows, {}, {}) is None


def test_flag_inputs_do_not_use_stale_schedules_or_unplayed_overtime():
    import asyncio
    from backend.cache import Feed
    from backend.service import card_flags

    schedule = {'games': [game(19, gameState='PRE', gameOutcome={'lastPeriodType': 'OT'})]}
    schedules = {1: Feed(schedule, 'NHL', '', stale=True), 2: Feed(schedule, 'NHL', '')}
    data = asyncio.run(card_flags(None, [TARGET], TARGET['season'], [], schedules))
    assert data[TARGET['id'], 1] == {'signals': [], 'flag_context': None}
    ctx = data[TARGET['id'], 2]['flag_context']
    assert ctx['nights'] == [1] and ctx['overtime'] is None and ctx['results'] == []
