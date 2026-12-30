import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from backend.cache import Feed, Store
import backend.odds_client as odds_client_module
from backend.player_identity import resolve_player
from backend.player_props import BOOKS, MARKETS, VERSION, PlayerProps, normalize_props
from backend.prop_history import history


def test_player_identity_requires_unique_game_roster_member():
    players = [{'id': 1, 'name': 'Tim Stutzle', 'team': 'OTT'}, {'id': 2, 'name': 'John Smith', 'team': 'NYR'}]
    assert resolve_player('Tim Stützle', players, {})['id'] == 1
    assert resolve_player('J. Smith', players, {}) is None
    assert resolve_player('Johnny Smith', players, {'Johnny Smith': 2})['id'] == 2
    assert resolve_player('Johnny Smith', players, {'Johnny Smith': 3}) is None
    assert resolve_player('John Smith', players, {'John Smith': 1}) is None
    assert resolve_player('John Smith', players + [{'id': 3, 'name': 'John Smith'}], {}) is None
    assert resolve_player('John Smith', players + [{'id': 2, 'name': 'John Smith', 'team': 'CAR'}], {}) is None


def test_player_identity_alias_disambiguates_duplicate_roster_names():
    players = [
        {'id': 8480012, 'name': 'Elias Pettersson', 'team': 'VAN'},
        {'id': 8483678, 'name': 'Elias Pettersson', 'team': 'VAN'},
    ]
    aliases = {'Elias Pettersson': 8480012, 'Elias Pettersson (2004)': 8483678}
    assert resolve_player('Elias Pettersson', players, aliases)['id'] == 8480012
    assert resolve_player('Elias Pettersson (2004)', players, aliases)['id'] == 8483678
    assert resolve_player('Elias Pettersson', players, {}) is None


def event():
    start = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    return {'id': 'abc123', 'commence_time': start, 'away_team': 'Florida Panthers', 'home_team': 'Carolina Hurricanes',
        'bookmakers': [{'key': 'fanduel', 'title': 'FanDuel', 'last_update': start, 'markets': [
            {'key': 'player_points', 'outcomes': [{'description': 'Sam Reinhart', 'name': 'Over', 'point': 0.5, 'price': -120},
                {'description': 'Sam Reinhart', 'name': 'Under', 'point': 0.5, 'price': 100},
                {'description': 'Wrong Player', 'name': 'Over', 'point': 0.5, 'price': 110}]},
            {'key': 'player_points_alternate', 'outcomes': [{'description': 'Sam Reinhart', 'name': 'Over', 'point': 1.5, 'price': 200}]},
            {'key': 'player_goal_scorer_anytime', 'outcomes': [{'description': 'Sam Reinhart', 'name': 'Yes', 'price': 160}]},
        ]}]}


def test_prop_liquidity_uses_exact_threshold_and_is_excluded_from_movement():
    from backend.prop_history import price_frame

    body = event()
    book = body['bookmakers'][0]
    book.update(key='novig', title='Novig')
    book['markets'][0]['outcomes'][0]['bet_limit'] = 15
    book['markets'][1]['outcomes'][0]['bet_limit'] = 42.75
    players = normalize_props(body, [{'id': 13, 'name': 'Sam Reinhart', 'team': 'FLA'}], {})['players']
    assert players['13']['markets']['points'][1]['quotes'][0]['bet_limit'] == 42.75
    main, alt = price_frame(players, 0, include_liquidity=True)['13']['points']
    assert main[2][0][5:] == [15, book['last_update']]
    assert main[2][1][5:] == [None, book['last_update']]
    assert alt[2][0][5:] == [42.75, book['last_update']]
    assert len(price_frame(players, 0)['13']['points'][0][2][0]) == 5


def test_normalization_filters_books_invalid_prices_and_preserves_market_sides():
    body = event()
    body['bookmakers'].append({**body['bookmakers'][0], 'key': 'hardrockbet'})
    body['bookmakers'][0]['markets'][0]['outcomes'].extend([
        {'description': 'Sam Reinhart', 'name': 'Over', 'point': 2.5, 'price': float('inf')},
        {'description': 'Sam Reinhart', 'name': 'Over', 'price': 120},
    ])
    result = normalize_props(body, [{'id': 13, 'name': 'Sam Reinhart', 'team': 'FLA'}], {})
    p = result['players']['13']
    assert result['unmatched_names'] == ['Wrong Player']
    assert len(p['markets']['points']) == 2
    assert p['markets']['points'][1]['alternate']
    assert {q['side'] for q in p['markets']['points'][0]['quotes']} == {'over', 'under'}
    assert {q['bookmaker'] for line in p['markets']['points'] for q in line['quotes']} == {'fanduel'}
    assert p['markets']['anytime'][0]['point'] is None
    assert p['markets']['anytime'][0]['quotes'][0]['side'] == 'yes'


@pytest.mark.parametrize('mode', ['success', 'no_key', 'started', 'postponed', 'schedule_failure', 'roster_failure', 'mismatch', 'ambiguous', 'quota', 'empty'])
def test_explicit_fetch_cache_rosters_identity_and_provider_failures(tmp_path, monkeypatch, mode):
    keys_path = tmp_path / 'keys.json'
    keys_path.write_text(json.dumps({'api_keys': [] if mode == 'no_key' else ['SECRET']}))
    monkeypatch.setattr(odds_client_module, 'KEYS_PATH', keys_path)
    async def run():
        store = Store(tmp_path / 'test.sqlite3')
        e = event()
        game = {'id': 2026020001, 'startTimeUTC': e['commence_time'], 'awayTeam': {'abbrev': 'FLA'},
                'homeTeam': {'abbrev': 'CAR'}, 'gameState': 'LIVE' if mode == 'started' else 'FUT',
                'gameScheduleState': 'PPD' if mode == 'postponed' else 'OK'}
        class Providers:
            async def nhl(self, path, ttl):
                if path.startswith('score'):
                    return Feed(None if mode == 'schedule_failure' else {'games': [game]}, 'NHL', 'safe')
                name = ('Sam', 'Reinhart') if '/FLA/' in path else ('Sebastian', 'Aho')
                return Feed(None if mode == 'roster_failure' else {'forwards': [
                    {'id': 13 if '/FLA/' in path else 20, 'firstName': {'default': name[0]}, 'lastName': {'default': name[1]}}]}, 'NHL', 'safe-roster')
        p = Providers(); p.store = store
        calls = []
        def respond(request):
            calls.append(request)
            if mode == 'quota': return httpx.Response(429)
            if request.url.path.endswith('/events'):
                return httpx.Response(200, json=[e, e] if mode == 'ambiguous' else [e])
            assert request.url.params['bookmakers'].split(',') == list(BOOKS)
            assert request.url.params['includeBetLimits'] == 'true'
            assert 'regions' not in request.url.params
            assert request.url.params['markets'].split(',') == list(MARKETS)
            payload = {**e, 'home_team': 'Boston Bruins'} if mode == 'mismatch' else e
            if mode == 'empty': payload = {**e, 'bookmakers': []}
            return httpx.Response(200, json=payload, headers={'x-requests-remaining': '10000', 'x-requests-used': '7'})
        await store.client.aclose(); store.client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        service = PlayerProps(p)
        initial = await service.view('2026-09-29')
        assert initial['max_credits_per_game'] == 7
        a, b = await asyncio.gather(service.view('2026-09-29', refresh=True), service.view('2026-09-29', refresh=True))
        if mode == 'success':
            assert set(a['games']['2026020001']['players']) == {'13'}
            assert len(calls) == 2
            assert history(store.db, game['id'], VERSION) == []
            e['bookmakers'][0]['markets'][0]['outcomes'][0]['price'] = -135
            await service.refresh_game(game, [e])
            original = service.cached(game)
            assert original['players']['13']['markets']['points'][0]['quotes'][0]['price'] == -135
            saved = history(store.db, game['id'], VERSION)
            assert saved == []
            assert store.db.execute('SELECT count(*) FROM player_prop_history').fetchone()[0] == 0
            # A later empty market cannot erase the last available pregame prices.
            e['bookmakers'] = []
            await service.refresh_game(game, [e])
            latest = service.cached(game)
            assert history(store.db, game['id'], VERSION) == saved
            assert latest['status'] == 'stale' and latest['players'] == original['players']
            assert latest['retrieved_at'] == original['retrieved_at']
            count = len(calls)
            for state in ('LIVE', 'CRIT', 'FINAL', 'OFF'):
                game['gameState'] = state
                result = await service.view('2026-09-29', refresh=True, force=True)
                locked = result['games']['2026020001']
                assert not locked['eligible'] and locked['players'] == original['players']
                assert len(calls) == count
            game['gameState'] = 'FUT'
            store.db.execute('UPDATE player_prop_odds SET fetched=0,attempted=0'); store.db.commit()
            def fail(request): return httpx.Response(403)
            await store.client.aclose(); store.client = httpx.AsyncClient(transport=httpx.MockTransport(fail))
            stale = await service.view('2026-09-29', refresh=True)
            assert stale['games']['2026020001']['status'] == 'stale'
            assert stale['games']['2026020001']['players']
            game['gameScheduleState'] = 'PPD'
            assert not (await service.view('2026-09-29'))['games']['2026020001']['players']
        elif mode != 'schedule_failure':
            assert not a['games']['2026020001']['players']
        if mode in ['no_key', 'started', 'postponed', 'schedule_failure']: assert not calls
        if mode == 'quota': assert len(calls) == 1
        if mode in ['roster_failure', 'ambiguous']: assert len(calls) == 1
        assert 'SECRET' not in json.dumps([initial, a, b])
        assert 'SECRET' not in '\n'.join(store.db.iterdump())
        await store.close()
    asyncio.run(run())


def test_props_only_request_alternates_for_shots_and_points():
    assert set(MARKETS) == {
        'player_assists', 'player_goals', 'player_goal_scorer_anytime',
        'player_shots_on_goal', 'player_shots_on_goal_alternate',
        'player_points', 'player_points_alternate',
    }


def test_retired_first_scorer_is_neither_requested_nor_exposed_from_old_cache(tmp_path):
    async def run():
        store = Store(tmp_path / 'props.sqlite3')
        from types import SimpleNamespace
        service = PlayerProps(SimpleNamespace(store=store))
        kept = {'bookmaker': 'fanduel', 'price': -110}
        removed = {'bookmaker': 'ballybet', 'price': 125}
        body = {'players': {'13': {'markets': {'first_goal': [{'quotes': []}],
                                               'points': [{'quotes': [kept, removed]}],
                                               'shots': [{'quotes': [removed]}]}}}}
        store.db.execute('INSERT INTO player_prop_odds VALUES(?,?,?,?,?,NULL)',
                         (2026020001, VERSION, json.dumps(body), 1, 1))
        store.db.commit()
        result = service.cached({'id': 2026020001})
        assert result['players']['13']['markets'] == {'points': [{'quotes': [kept]}]}
        await store.close()
    asyncio.run(run())
