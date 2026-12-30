import asyncio
import json
import time
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from backend.cache import Store, Feed
import backend.moneyline as moneyline_module
import backend.odds_client as odds_client_module
from backend.moneyline import Moneylines, moneyline_prices
from backend.odds_config import configured_bookmakers
from backend.odds_client import odds_client


def fixture():
    start = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    game = {'id': 2026020001, 'startTimeUTC': start, 'awayTeam': {'abbrev': 'CHI'},
            'homeTeam': {'abbrev': 'FLA'}, 'gameState': 'FUT', 'gameScheduleState': 'OK'}
    event = {'id': 'abcd123', 'commence_time': start, 'away_team': 'Chicago Blackhawks', 'home_team': 'Florida Panthers',
             'bookmakers': [{'key': 'fanduel', 'title': 'FanDuel', 'last_update': start, 'markets': [{'key': 'h2h',
                'outcomes': [{'name': 'Florida Panthers', 'price': -140}, {'name': 'Chicago Blackhawks', 'price': 120}]},
                {'key': 'totals', 'outcomes': [{'name': 'Over', 'point': 6.5, 'price': -110},
                                             {'name': 'Under', 'point': 6.5, 'price': -110}]}]}]}
    return game, event


def test_novig_liquidity_follows_the_winning_side_only():
    game, event = fixture()
    novig = fixture()[1]['bookmakers'][0]
    novig.update(key='novig', title='Novig')
    home, away = novig['markets'][0]['outcomes']
    home.update(price=-150, bet_limit=792)
    away.update(price=125, bet_limit='124.50')
    event['bookmakers'].append(novig)
    quote = moneyline_prices(event, game)[0]
    assert (quote['away'], quote['away_bet_limit']) == (125, 124.5)
    assert quote['home_bookmaker'] == 'fanduel' and 'home_bet_limit' not in quote
    for value in (None, False, -1, 'invalid', 'inf', 'NaN'):
        away['bet_limit'] = value
        quote = moneyline_prices(event, game)[0]
        assert quote['away'] == 125 and 'away_bet_limit' not in quote


def test_paired_moneylines_and_reject_ambiguous_markets():
    game, event = fixture()
    assert moneyline_prices(event, game)[0]['away'] == 120
    assert moneyline_prices(event, game)[0]['home'] == -140
    event['bookmakers'].append({'key': 'pinnacle', 'title': 'Pinnacle', 'last_update': event['commence_time'], 'markets': [{'key': 'h2h',
        'outcomes': [{'name': 'Florida Panthers', 'price': -130}, {'name': 'Chicago Blackhawks', 'price': 115}]}]})
    best = moneyline_prices(event, game)[0]
    assert best['away'] == 120 and best['away_name'] == 'FanDuel'
    assert best['home'] == -130 and best['home_name'] == 'Pinnacle'
    event['bookmakers'].append({'key': 'prophetx', 'title': 'ProphetX', 'last_update': event['commence_time'], 'markets': [{'key': 'h2h',
        'outcomes': [{'name': 'Florida Panthers', 'price': -128}, {'name': 'Chicago Blackhawks', 'price': 122}]}]})
    best = moneyline_prices(event, game)[0]
    assert best['away'] == 120 and best['away_name'] == 'FanDuel'
    assert best['home'] == -130 and best['home_name'] == 'Pinnacle'
    event['bookmakers'] = event['bookmakers'][:1]
    market = event['bookmakers'][0]['markets'][0]
    market['outcomes'].append({'name': 'Draw', 'price': 250})
    assert moneyline_prices(event, game) == []
    market['outcomes'].pop()
    for invalid in [0, None, 99, float('inf'), -100.5]:
        market['outcomes'][0]['price'] = invalid
        assert moneyline_prices(event, game) == []
    market['outcomes'][0]['price'] = -140
    market['outcomes'][0]['name'] = 'Chicago Blackhawks'
    assert moneyline_prices(event, game) == []


@pytest.mark.parametrize('mode', ['success', 'bookmaker_filter', 'totals_only', 'no_totals', 'missing', 'duplicate', 'started', 'postponed', 'empty', 'schedule_failure', 'no_key', 'quota', 'failure'])
def test_cache_and_failure_isolation(tmp_path, monkeypatch, mode):
    keys_path = tmp_path / 'keys.json'
    keys_path.write_text(json.dumps({'api_keys': [] if mode == 'no_key' else ['TEST_SECRET']}))
    monkeypatch.setattr(odds_client_module, 'KEYS_PATH', keys_path)
    if mode == 'bookmaker_filter':
        monkeypatch.setattr(moneyline_module, 'market_params',
                            lambda extra=None: {**(extra or {}), 'bookmakers': 'fanduel,espnbet'})
        monkeypatch.setattr(moneyline_module, 'odds_scope',
                            lambda: {'regions': 'us,us2,us_ex', 'bookmakers': ['fanduel', 'espnbet'], 'mode': 'bookmakers'})
    async def run():
        store = Store(tmp_path / 'test.sqlite3')
        game, event = fixture()
        if mode == 'started': game['gameState'] = 'LIVE'
        if mode == 'postponed': game['gameScheduleState'] = 'PPD'
        if mode == 'missing': event['bookmakers'] = []
        if mode == 'totals_only': event['bookmakers'][0]['markets'] = event['bookmakers'][0]['markets'][1:]
        if mode == 'no_totals': event['bookmakers'][0]['markets'] = event['bookmakers'][0]['markets'][:1]
        calls = []
        class Providers:
            async def nhl(self, *args):
                return Feed(None if mode == 'schedule_failure' else {'games': [] if mode == 'empty' else [game]}, 'NHL', 'safe')
        p = Providers(); p.store = store
        def respond(request):
            calls.append(request)
            assert request.url.params['markets'] == 'h2h,totals'
            assert request.url.params['oddsFormat'] == 'american'
            assert request.url.params['includeBetLimits'] == 'true'
            if mode == 'bookmaker_filter':
                assert request.url.params['bookmakers'] == 'fanduel,espnbet'
                assert 'regions' not in request.url.params
            else:
                assert request.url.params['bookmakers'] == ','.join(configured_bookmakers())
                assert 'regions' not in request.url.params
            assert request.url.params['commenceTimeFrom'] == '2026-11-01T04:00:00Z'
            assert request.url.params['commenceTimeTo'] == '2026-11-02T04:59:59Z'
            if mode in ['quota', 'failure']:
                return httpx.Response(429 if mode == 'quota' else 403)
            return httpx.Response(200, json=[event, event] if mode == 'duplicate' else [event], headers={'x-requests-remaining': '100'})
        await store.client.aclose()
        store.client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        service = Moneylines(p)
        assert not service.cached('2026-11-01')['prices'] and not calls
        results = await asyncio.gather(service.refresh('2026-11-01'), service.refresh('2026-11-01'))
        if mode in ['success', 'bookmaker_filter']:
            assert results[0]['prices']['2026020001'][0]['away'] == 120
            assert results[0]['prices']['2026020001'][0]['name'] == 'Best available'
            assert results[0]['odds_scope']['mode'] == 'bookmakers'
            assert results[0]['totals']['2026020001']['total'] == 6.5
            assert results[0]['totals_loaded'] is True
            assert len(calls) == 1
            forced = await service.refresh('2026-11-01', force=True)
            assert forced['prices']['2026020001'][0]['away'] == 120
            assert len(calls) == 1  # forced clicks share the five-minute cooldown
            store.db.execute('UPDATE moneyline_odds SET fetched=0,attempted=0'); store.db.commit()
            async def fail(request): raise httpx.ConnectError('Secret-bearing URL must not escape', request=request)
            await store.client.aclose()
            store.client = httpx.AsyncClient(transport=httpx.MockTransport(fail))
            stale = await service.refresh('2026-11-01')
            assert stale['status'] == 'stale' and stale['prices']
            assert stale['totals']['2026020001']['over'] == -110
        elif mode == 'totals_only':
            assert not results[0]['prices']
            assert results[0]['totals']['2026020001']['total'] == 6.5
            assert len(calls) == 1
        elif mode == 'no_totals':
            assert results[0]['prices'] and not results[0]['totals']
            assert results[0]['totals_loaded'] is True
            assert len(calls) == 1
        else:
            assert not results[0]['prices']
            assert not results[0]['totals']
        if mode in ['no_key', 'started', 'postponed', 'empty', 'schedule_failure']:
            assert not calls
        if mode == 'quota':
            assert odds_client(store) is service.client
            assert service.client.exhausted_until > time.time()
            with pytest.raises(ValueError): await service.client.request('/events')
            assert len(calls) == 1
        assert 'TEST_SECRET' not in json.dumps(results)
        assert 'TEST_SECRET' not in '\n'.join(store.db.iterdump())
        await store.close()
    asyncio.run(run())


def test_last_pregame_markets_survive_later_refreshes(tmp_path, monkeypatch):
    monkeypatch.setattr(moneyline_module, 'odds_configured', lambda: True)

    async def run():
        store = Store(tmp_path / 'test.sqlite3')
        date = '2026-11-01'
        game, event = fixture()
        other = {**game, 'id': 2026020002, 'awayTeam': {'abbrev': 'TOR'}}
        slate, events = [game], [event]
        calls = []

        class Providers:
            async def nhl(self, *_):
                return Feed({'games': slate}, 'NHL', 'safe')

        async def request(*_):
            calls.append(1)
            return events

        providers = Providers()
        providers.store = store
        service = Moneylines(providers)
        monkeypatch.setattr(service.client, 'request', request)
        gid = str(game['id'])
        other_id = str(other['id'])

        # Simulate an existing database without stored pregame snapshots.
        old = {'prices': {gid: moneyline_prices(event, game)},
               'totals': {gid: moneyline_module.total_price(event)}}
        store.db.execute('INSERT INTO moneyline_odds VALUES(?,?,?,?,NULL)',
                         (date, json.dumps(old), time.time(), 0))
        store.db.commit()

        book = event['bookmakers'][0]
        market, _ = book['markets']
        market['outcomes'][1]['price'] = 125
        book['markets'] = [market]
        updated = await service.refresh(date, force=True)
        assert updated['prices'][gid][0]['away'] == 125
        assert updated['totals'] == {}
        assert updated['pregame']['totals'][gid]['total'] == 6.5

        game['gameState'] = 'LIVE'
        slate.append(other)
        events.append({**event, 'id': 'abcd456', 'away_team': 'Toronto Maple Leafs',
                       'bookmakers': [{**book, 'markets': [{**market, 'outcomes': [
                           market['outcomes'][0], {'name': 'Toronto Maple Leafs', 'price': 110},
                       ]}]}]})
        market['outcomes'][1]['price'] = 180
        store.db.execute('UPDATE moneyline_odds SET attempted=0')
        store.db.commit()
        refreshed = await service.refresh(date, force=True)
        assert set(refreshed['prices']) == {other_id}
        assert refreshed['pregame']['prices'][gid][0]['away'] == 125
        assert refreshed['pregame']['totals'][gid]['total'] == 6.5

        other['gameState'] = 'OFF'
        store.db.execute('UPDATE moneyline_odds SET attempted=0')
        store.db.commit()
        ended = await service.refresh(date, force=True)
        assert ended['prices'] == {}
        assert ended['pregame'] == refreshed['pregame']
        assert Moneylines(providers).cached(date)['pregame'] == refreshed['pregame']
        assert len(calls) == 2
        await store.close()

    asyncio.run(run())


def test_current_and_last_pregame_cache_omit_only_removed_quotes(tmp_path):
    async def run():
        from types import SimpleNamespace
        store = Store(tmp_path / 'cache.sqlite3')
        service = Moneylines(SimpleNamespace(store=store))
        date = '2026-12-20'
        moneyline = {'bookmaker': 'best', 'name': 'Best available', 'away': 125, 'home': -130,
                     'away_bookmaker': 'ballybet', 'away_name': 'Bally Bet', 'home_bookmaker': 'pinnacle'}
        total = {'total': 6.5, 'over': 105, 'under': -115,
                 'over_bookmaker': 'fanatics', 'under_bookmaker': 'mybookieag', 'under_name': 'MyBookie.ag'}
        snapshot = {'prices': {'1': [moneyline]}, 'totals': {'1': total}}
        service.save_snapshot(date, snapshot, time.time(), time.time())
        data = service.cached(date)
        for markets in [data, data['pregame']]:
            assert markets['prices']['1'] == [
                {'bookmaker': 'best', 'name': 'Best available', 'home': -130, 'home_bookmaker': 'pinnacle'}]
            assert markets['totals']['1'] == {'total': 6.5, 'over': 105, 'over_bookmaker': 'fanatics'}
        await store.close()

    asyncio.run(run())


def test_sharp_history_uses_same_book_quotes_and_skips_repeated_prices(tmp_path, monkeypatch):
    monkeypatch.setattr(moneyline_module, 'odds_configured', lambda: True)

    async def run():
        store = Store(tmp_path / 'movement.sqlite3')
        game, event = fixture()
        gid = game['id']
        date = '2026-12-28'
        retail = event['bookmakers'][0]
        _, totals = retail['markets']
        away = {'name': 'Chicago Blackhawks', 'price': 115}
        home = {'name': 'Florida Panthers', 'price': -130}
        event['bookmakers'].extend([
            {'key': 'pinnacle', 'title': 'Pinnacle',
             'markets': [{'key': 'h2h', 'outcomes': [away, home]}]},
            {'key': 'novig', 'title': 'Novig', 'markets': [totals]},
        ])
        calls = []

        class Providers:
            async def nhl(self, *_):
                return Feed({'games': [game]}, 'NHL', 'safe')

        async def request(*args):
            calls.append(args)
            return [event]

        p = Providers()
        p.store = store
        service = Moneylines(p)
        monkeypatch.setattr(service.client, 'request', request)
        for price in (115, 115, 112, 115):
            away['price'] = price
            store.db.execute('UPDATE moneyline_odds SET attempted=0')
            store.db.commit()
            result = await service.refresh(date, force=True)
            best = result['prices'][str(gid)][0]
            assert (best['away_name'], best['home_name']) == ('FanDuel', 'Pinnacle')
            retail['markets'][0]['outcomes'][1]['price'] += 1

        game['gameState'] = 'LIVE'
        store.db.execute('UPDATE moneyline_odds SET attempted=0')
        store.db.commit()
        await service.refresh(date, force=True)
        books = service.history(gid)
        assert [b['key'] for b in books] == ['pinnacle', 'novig']
        lines = books[0]['observations']
        assert [q['away'] for q in lines] == [115, 112, 115]
        assert lines[0]['last_at'] > lines[0]['at']
        assert all(q['home'] == -130 and q['total'] is None for q in lines)
        [total] = books[1]['observations']
        assert total['total'] == 6.5 and total['over'] == -110 and total['away'] is None
        assert store.db.execute('SELECT count(*) FROM moneyline_movement').fetchone()[0] == 4
        assert len(calls) == 4
        monkeypatch.setattr(moneyline_module, 'movement_bookmakers', lambda: ['novig'])
        assert service.history(gid) == [books[1]]
        assert service.history(gid + 1) == []
        await store.close()

    asyncio.run(run())


def test_openers_only_compare_verified_prices_from_the_same_book(tmp_path, monkeypatch):
    from fastapi import HTTPException
    from backend.openers import load_openers
    from backend.puckapi import PuckMarkets

    monkeypatch.setenv('PUCKAPI_API_KEY', 'test-only')
    game_id = 2026020622
    day = '2026-12-28'
    quote = dict(bookmaker='pinnacle', name='Pinnacle', away=145, home=-160)
    first = dict(bookmaker='pinnacle', snapshotType='first', mlAway=136, mlHome=-151,
                 capturedAt='2026-12-28T14:05:00Z', is_pregame=True)
    calls = []

    def respond(request):
        calls.append(request)
        assert json.loads(request.content) == {'game_id': str(game_id)}
        return httpx.Response(200, json={'data': dict(
            game_id=str(game_id), game_date=day, starts_at='2026-12-29T00:00:00Z',
            odds=[first, dict(first, snapshotType='opening', mlAway=127),
                  dict(first, bookmaker='novig', mlHome=None),
                  dict(first, bookmaker='fanduel'), dict(first, bookmaker='betonlineag', is_pregame=False)])})

    async def run():
        class Providers:
            pass

        store = Store(tmp_path / 'openers.db')
        await store.client.aclose()
        store.client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        p = Providers()
        p.store = store
        service = Moneylines(p)
        tracker = PuckMarkets(store)
        stamp = datetime.fromisoformat('2026-12-28T17:00:00+00:00').timestamp()
        service.save_snapshot(day, {}, stamp, stamp, [(game_id, quote)])
        baseline = {'source': 'first', 'away': 145, 'home': -160}
        assert service.cached(day)['pinnacle_openers'] == {str(game_id): baseline}
        latest = dict(quote, away=148, home=-165)
        service.save_snapshot(day, {}, stamp+60, stamp+60, [(game_id, latest)])
        assert service.cached(day)['pinnacle_openers'] == {str(game_id): baseline}
        assert not calls
        with pytest.raises(HTTPException) as err:
            await load_openers(tracker, game_id+1)
        assert err.value.status_code == 404
        await asyncio.gather(load_openers(tracker, game_id), load_openers(tracker, game_id))
        assert len(calls) == 1
        verified = {'source': 'open', 'away': 136, 'home': -151}
        assert service.cached(day)['pinnacle_openers'] == {str(game_id): verified}
        body = store.db.execute('SELECT body FROM moneyline_openers').fetchone()[0]
        assert list(json.loads(body)) == ['pinnacle']
        assert service.history(game_id)[0]['opener']['home'] == -151
        # A Novig-only refresh preserves Pinnacle's opener and supplies no substitute for the second game.
        novig = dict(quote, bookmaker='novig', name='Novig')
        service.save_snapshot(day, {}, stamp+120, stamp+120, [(game_id, novig), (game_id+1, novig)])
        assert service.cached(day)['pinnacle_openers'] == {str(game_id): verified}
        await store.close()

    asyncio.run(run())
