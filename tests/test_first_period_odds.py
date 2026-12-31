import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from backend.cache import Store, Feed
import backend.first_period_odds as first_period_module
import backend.odds_client as odds_client_module
from backend.first_period_odds import FirstPeriodOdds, event_game, market_price
from backend.odds_config import configured_bookmakers


def test_startup_loads_today_once_and_first_read_waits_for_prices(tmp_path, monkeypatch):
    from backend.app import app, first_period_odds, lifespan, today_et

    monkeypatch.setenv('NHL_DASHBOARD_DB', str(tmp_path / 'dashboard.sqlite3'))
    monkeypatch.delenv('NHL_FIRST_PERIOD_ODDS_ON_STARTUP')
    monkeypatch.delenv('NHL_AUTOMATIC_ODDS_REFRESH_ENABLED')
    monkeypatch.setattr(odds_client_module, 'odds_api_keys', lambda: ['TEST_KEY'])
    day = today_et()
    calls = []

    async def schedule(self, path, ttl):
        assert path == f'score/{day}'
        return Feed({'games': [game()]}, 'NHL', 'schedule')

    async def request(self, path, params=None):
        calls.append(path)
        if path == '/events':
            await asyncio.sleep(0)
            return [event()]
        assert params['markets'] == 'totals_p1'
        return {**event(), **market()}

    monkeypatch.setattr('backend.app.Providers.nhl', schedule)
    monkeypatch.setattr(odds_client_module.OddsClient, 'request', request)

    async def scenario():
        async with lifespan(app):
            assert app.state.automatic_odds_refresh is None
            await asyncio.sleep(0)
            assert calls == ['/events']
            assert (await first_period_odds())['prices']['2026020001']['total'] == 1.5
        async with lifespan(app):
            assert (await first_period_odds())['status'] == 'available'
            assert calls == ['/events', '/events/abc123/odds']
            db = app.state.dashboard.p.store.db
            db.execute('UPDATE first_period_odds SET fetched=fetched-3601, attempted=attempted-3601')
            db.commit()
        async with lifespan(app):
            assert (await first_period_odds())['status'] == 'available'
            assert calls == ['/events', '/events/abc123/odds'] * 2

    asyncio.run(scenario())


def test_startup_skips_first_period_without_keys_or_when_disabled(tmp_path, monkeypatch):
    from backend.app import app, lifespan

    monkeypatch.setenv('NHL_DASHBOARD_DB', str(tmp_path / 'dashboard.sqlite3'))

    async def scenario():
        monkeypatch.setattr(odds_client_module, 'odds_api_keys', lambda: ['TEST_KEY'])
        monkeypatch.setenv('NHL_FIRST_PERIOD_ODDS_ON_STARTUP', 'false')
        async with lifespan(app):
            assert app.state.startup_first_period_odds is None
        monkeypatch.setattr(odds_client_module, 'odds_api_keys', lambda: [])
        monkeypatch.delenv('NHL_FIRST_PERIOD_ODDS_ON_STARTUP')
        async with lifespan(app):
            assert app.state.startup_first_period_odds is None

    asyncio.run(scenario())


def event():
    return {'id':'abc123','commence_time':(datetime.now(timezone.utc)+timedelta(days=1)).isoformat(),
            'away_team':'Chicago Blackhawks','home_team':'Florida Panthers'}


def game():
    e=event()
    return {'id':2026020001,'startTimeUTC':e['commence_time'],'awayTeam':{'abbrev':'CHI'},'homeTeam':{'abbrev':'FLA'},'gameState':'FUT','gameScheduleState':'OK'}


def market(point=1.5):
    return {'bookmakers':[{'key':'fanduel','last_update':'2026-09-27T12:00:00Z','markets':[{'key':'totals_p1',
        'outcomes':[{'name':'Over','point':point,'price':-110},{'name':'Under','point':point,'price':100}]}]}]}


def test_market_matching_and_actual_total():
    assert event_game(event(),[game()])['id']==2026020001
    assert event_game(event(),[game(),game()]) is None
    assert event_game({**event(),'away_team':'Unknown'},[game()]) is None
    assert event_game({**event(),'commence_time':'2020-01-01T00:00:00Z'},[game()]) is None
    assert market_price(market(2.5))['total']==2.5
    assert market_price({'bookmakers':[{**market()['bookmakers'][0],'key':'draftkings','title':'DraftKings'}]}, ['fanduel']) is None
    assert market_price({'bookmakers':[{**market()['bookmakers'][0],'key':'draftkings','title':'DraftKings'}]}, ['draftkings'])['name']=='DraftKings'
    assert market_price({'bookmakers':[]}) is None
    m=market();m['bookmakers'][0]['markets'][0]['outcomes'].pop()
    assert market_price(m) is None


@pytest.mark.parametrize('mode',['success','bookmaker_filter','no_key','quota','missing','mismatch','failure','started'])
def test_odds_opt_in_caching_quota_and_secret_redaction(tmp_path,monkeypatch,mode):
    keys_path = tmp_path / 'keys.json'
    keys_path.write_text(json.dumps({'api_keys': [] if mode == 'no_key' else ['SECRET_TEST_KEY']}))
    monkeypatch.setattr(odds_client_module, 'KEYS_PATH', keys_path)
    if mode=='bookmaker_filter':
        monkeypatch.setattr(first_period_module, 'market_params',
                            lambda extra=None: {**(extra or {}), 'bookmakers': 'fanduel,espnbet'})
        monkeypatch.setattr(first_period_module, 'configured_bookmakers',
                            lambda: ['fanduel', 'espnbet'])
        monkeypatch.setattr(first_period_module, 'odds_scope',
                            lambda: {'regions': 'us,us2,us_ex', 'bookmakers': ['fanduel', 'espnbet'], 'mode': 'bookmakers'})
    async def scenario():
        store=Store(tmp_path/'odds.sqlite3');calls=[]
        g=game()
        if mode=='started': g['gameState']='LIVE'
        class Fake:
            async def nhl(self,*args):return Feed({'games':[g]},'NHL','safe-schedule')
        fake=Fake();fake.store=store
        def respond(request):
            calls.append(request.url)
            if mode=='failure':return httpx.Response(403)
            if request.url.path.endswith('/events'):
                return httpx.Response(200,json=[event()],headers={'x-requests-remaining':'0' if mode=='quota' else '100'})
            assert request.url.params['includeBetLimits'] == 'true'
            if mode=='bookmaker_filter':
                assert request.url.params['bookmakers']=='fanduel,espnbet'
                assert 'regions' not in request.url.params
            else:
                assert request.url.params['bookmakers']==','.join(configured_bookmakers())
                assert 'regions' not in request.url.params
            body={**event(),**market()}
            if mode=='missing':body['bookmakers']=[]
            if mode=='mismatch':body['home_team']='Boston Bruins'
            return httpx.Response(200,json=body)
        await store.client.aclose();store.client=httpx.AsyncClient(transport=httpx.MockTransport(respond))
        odds=FirstPeriodOdds(fake)
        assert not odds.cached('2026-09-28')['prices'] and not calls
        results=await asyncio.gather(odds.refresh('2026-09-28'),odds.refresh('2026-09-28'))
        if mode in ['success','bookmaker_filter']:
            assert results[0]['prices']['2026020001']['total']==1.5
            assert results[0]['odds_scope']['mode']=='bookmakers'
            assert len(calls)==2
            forced=await odds.refresh('2026-09-28', force=True)
            assert forced['prices']['2026020001']['total']==1.5
            assert len(calls)==2
            store.db.execute('UPDATE first_period_odds SET fetched=0,attempted=0');store.db.commit()
            async def fail(request):return httpx.Response(403)
            await store.client.aclose();store.client=httpx.AsyncClient(transport=httpx.MockTransport(fail))
            stale=await odds.refresh('2026-09-28')
            assert stale['status']=='stale' and stale['prices']
        elif mode in ['no_key','started']:assert not calls
        elif mode=='quota':assert len(calls)==1 and not results[0]['prices']
        else:assert not results[0]['prices']
        assert 'SECRET_TEST_KEY' not in json.dumps(results)
        assert 'SECRET_TEST_KEY' not in '\n'.join(store.db.iterdump())
        await store.close()
    asyncio.run(scenario())


def test_recording_all_pairs_uses_only_existing_requests_and_preserves_started_prices(tmp_path, monkeypatch):
    from backend.period_local import LocalResearch

    monkeypatch.setattr(first_period_module, 'odds_configured', lambda: True)
    monkeypatch.setattr(first_period_module, 'configured_bookmakers', lambda: ['pinnacle', 'draftkings', 'ballybet'])
    g = game()
    calls = []

    class Fake:
        async def nhl(self, path, ttl):
            assert path == 'score/2026-12-20'
            return Feed({'games': [g]}, 'NHL', path)

    class Client:
        exhausted_until = 0

        async def request(self, path, params):
            calls.append(path)
            if path == '/events':
                return [event()]
            assert params['markets'] == 'totals_p1'
            one = market()['bookmakers'][0]
            return {**event(), 'bookmakers': [
                {**one, 'key': 'draftkings'}, {**one, 'key': 'ballybet'}, {**one, 'key': 'pinnacle'},
            ]}

    async def scenario():
        providers = Fake()
        providers.store = Store(tmp_path / 'cache.db')
        r = LocalResearch(tmp_path / 'local.db')
        odds = FirstPeriodOdds(providers)
        odds.client = Client()
        odds.research = r
        initial = await odds.refresh('2026-12-20')
        gid = str(g['id'])
        assert initial['prices'][gid]['bookmaker'] == 'pinnacle'
        assert {p['book'] for p in r.history(g['id'])['pairs']} == {'pinnacle'}
        assert r.db.execute('SELECT DISTINCT book FROM quotes').fetchall() == [('pinnacle',)]
        assert r.history(g['id'])['pairs'][0]['latest']['forecast'] is None
        legacy = {'prices': {gid: {**initial['prices'][gid], 'bookmaker': 'betrivers'}}}
        providers.store.db.execute('UPDATE first_period_odds SET body=?', (json.dumps(legacy),))
        providers.store.db.commit()
        assert odds.cached('2026-12-20')['prices'] == initial['prices']
        g['gameState'] = 'LIVE'
        providers.store.db.execute('UPDATE first_period_odds SET fetched=0,attempted=0')
        refreshed = await odds.refresh('2026-12-20')
        assert initial['prices'] == refreshed['prices']
        assert calls == ['/events', '/events/abc123/odds']
        await r.close()
        await providers.store.close()

    asyncio.run(scenario())


def test_best_1p_prices_use_same_line_fee_adjusted_payouts_and_real_pairs():
    def book(key, over, under, point=1.5):
        row = market(point)['bookmakers'][0]
        row.update(key=key, title=key.title(), last_update=key + '-time')
        for side, value in zip(row['markets'][0]['outcomes'], (over, under)):
            side['price'] = value
        return row

    duplicate = book('fanatics', 175, -200)
    duplicate['markets'][0]['outcomes'].append({'name': 'Over', 'price': 175, 'point': 1.5})
    books = [book('prophetx', 102, -102), book('fanduel', 101, -110), duplicate,
             book('pinnacle', 220, -260, 2.5), book('unrequested', 190, -230)]
    allowed = ['fanduel', 'prophetx', 'pinnacle', 'fanatics']
    price = market_price({'bookmakers': books}, allowed)
    assert market_price({'bookmakers': books[::-1]}, allowed) == price
    assert price['total'] == 1.5 and price['paired_books'] == 2
    assert price['over'] == 101 and price['over_bookmaker'] == 'fanduel'
    assert price['under'] == -102 and price['under_bookmaker'] == 'prophetx'
    assert price['under_effective'] < -102
    assert price['over_updated_at'] == 'fanduel-time' and price['under_updated_at'] == 'prophetx-time'
    assert 'bookmaker' not in price
    assert price['fair_over'] == pytest.approx((100 / 202 + (100 / 201) / (100 / 201 + 110 / 210)) / 2)


def test_split_prices_upgrade_legacy_cache_and_replace_whole_snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(first_period_module, 'odds_configured', lambda: True)
    monkeypatch.setattr(first_period_module, 'configured_bookmakers', lambda: ['draftkings', 'pinnacle', 'fanduel'])
    g = game()
    gid = str(g['id'])
    date = '2026-12-22'
    calls = []

    class Provider:
        async def nhl(self, path, ttl):
            return Feed({'games': [g]}, 'NHL', path)

    class Client:
        exhausted_until = 0

        async def request(self, path, params):
            calls.append(path)
            if path == '/events':
                return [event()]
            return {**event(), **market()}

    async def scenario():
        from types import SimpleNamespace

        provider = Provider()
        provider.store = Store(tmp_path / 'cache.sqlite3')
        odds = FirstPeriodOdds(provider)
        odds.client = Client()
        saved = first_period_module.market_pairs(market())[0]
        other = dict(saved, bookmaker='pinnacle', name='Pinnacle', over=-120, under=110)
        hidden = dict(saved, bookmaker='draftkings', name='DraftKings', over=130, under=125)
        odds.research = SimpleNamespace(latest_prices=lambda game_id: [hidden, saved, other])
        provider.store.db.execute('INSERT INTO first_period_odds VALUES(?,?,0,0,NULL)',
                                  (date, json.dumps({'prices': {gid: saved}})))
        initial = odds.cached(date)['prices'][gid]
        assert initial['over_bookmaker'] == 'fanduel' and initial['under_bookmaker'] == 'pinnacle'
        assert initial['paired_books'] == 2 and not calls
        g['gameState'] = 'LIVE'
        assert (await odds.refresh(date))['prices'][gid] == initial
        odds.research = None
        assert odds.cached(date)['prices'][gid] == initial and not calls
        g['gameState'] = 'FUT'
        provider.store.db.execute('UPDATE first_period_odds SET fetched=0,attempted=0')
        refreshed = await odds.refresh(date)
        assert 'quotes' not in refreshed
        assert refreshed['prices'][gid]['bookmaker'] == 'fanduel'
        assert refreshed['prices'][gid]['under'] == 100
        assert calls == ['/events', '/events/abc123/odds']
        await provider.store.close()

    asyncio.run(scenario())
