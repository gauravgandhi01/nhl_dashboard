import asyncio
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import time
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import odds_archive as archive
from backend.app import app, lifespan
from backend.cache import Feed
from backend.odds_client import OddsError, spending
from backend.odds_forecast import ET, Slot, allocate, day_slots, costs, starts, summary
from backend.odds_memory import MemoryGuard
from backend.odds_scheduler import News, Scheduler, due_slots


def test_january_pacing_and_closing_priority():
    data = json.loads(Path(__file__).with_name('january_starts.json').read_text())
    calendar = {day: {i: int(datetime.fromisoformat(day+'T'+t).replace(tzinfo=ET).timestamp())
                      for i, t in enumerate(times, 1)} for day, times in data.items()}
    now = datetime(2027, 1, 1, tzinfo=timezone.utc)
    assert sum(len(v) for d, v in calendar.items() if d.startswith('2027')) == 231
    baseline = summary([s for s in allocate(calendar, now, 10**9) if s.priority < 10])
    assert baseline['by_feed'] == {'moneylines': 6462, 'props': 13090, 'first-period': 2798}
    assert baseline['peak'] == 1142
    plan = allocate(calendar, now, 22275)
    assert summary(plan)['total'] == 22275
    assert all(now.timestamp() <= s.at < datetime(2027, 2, 1, tzinfo=timezone.utc).timestamp() for s in plan)
    assert len(plan) == len({(s.at, s.feed, s.gid) for s in plan})
    bigger = allocate(calendar, now, 26000)
    assert summary(bigger)['total'] > 22275
    assert any(s.priority == 10 for s in bigger)
    tight = allocate(calendar, now, 4000)
    assert {s for s in plan if s.priority == 0}.issubset(tight)
    assert summary(allocate(calendar, now, 22275, daily_cap=650))['peak'] <= 650
    assert not allocate(calendar, now, 22275, daily_cap=0)


@pytest.mark.parametrize('day', ['2027-03-14', '2027-11-07'])
def test_game_offsets_use_instants_across_dst(day):
    start = int(datetime.fromisoformat(day+'T19:00').replace(tzinfo=ET).timestamp())
    slots = list(day_slots(day, {1: start}, costs()))
    assert {s.feed for s in slots if s.at == start-300} == {'moneylines', 'props', 'first-period'}
    assert all(s.at < start for s in slots)
    assert starts([dict(id=1, gameScheduleState='PPD'), dict(id=2, gameScheduleState='CNCL')]) == {}


def test_missed_slots_cooldowns_and_news():
    key = ('props', 3)
    slots = [Slot(t, *key, 7, 1) for t in (200, 500, 800)]
    assert due_slots(slots, {}, {}, 990) == [(slots[-1], 'routine')]
    assert not due_slots(slots, {}, {key: (795, 795, False)}, 990)
    assert not due_slots(slots, {}, {key: (100, 700, True)}, 990)
    assert not due_slots(slots, {key: 600}, {key: (500, 500, False)}, 675)
    assert not due_slots([], {key: 900}, {}, 930)
    assert due_slots([], {key: 900}, {}, 961)[0][1] == 'news'
    assert not due_slots([slots[-1]], {key: 510}, {}, 600)


def test_memory_hysteresis(monkeypatch):
    monkeypatch.setenv('NHL_ODDS_MEMORY_LIMIT_MB', '512')
    guard = MemoryGuard()
    samples = iter([401, 405, 441, 399, 374, 380])
    monkeypatch.setattr('backend.odds_memory.memory_mb', lambda: next(samples))
    assert not guard.allow() and guard.allow(essential=True)
    assert not guard.allow(essential=True) and not guard.allow(essential=True)
    assert guard.allow()
    assert guard.report() == dict(current_mb=380, peak_mb=441, limit_mb=512, state='normal',
                                  deferred=3, recoveries=1)


def test_export_auth_resume_gaps_and_versions(tmp_path, monkeypatch):
    token = 'x'*40
    monkeypatch.setenv('NHL_LINEUP_UPLOAD_TOKEN', token)
    monkeypatch.setenv('NHL_DASHBOARD_DB', str(tmp_path/'server.sqlite3'))
    with TestClient(app) as client, sqlite3.connect(':memory:') as local:
        db = app.state.dashboard.p.store.db
        route = '/api/admin/lineups/odds-export'
        assert client.get(route).status_code == 401
        now = time.time()
        game = dict(id=3, startTimeUTC=datetime.fromtimestamp(now+60, timezone.utc).isoformat())
        for i in range(23):
            archive.enqueue(db, now-i, 'props', {'quote': i}, game)
        archive.enqueue(db, now+120, 'props', {'quote': -1}, game)
        archive.update(db, '2027-01-07', 'props', 3, now, now)
        db.commit()
        assert client.get('/api/odds/versions?date=2027-01-07').json()['props']['3']['fetched'] == now
        headers = {'Authorization': 'Bearer '+token}
        page = client.get(route, headers=headers).json()
        assert page['more'] and len(page['rows']) == archive.PAGE
        archive.prepare_local(local)
        assert not archive.import_page(local, page)
        assert not archive.import_page(local, page)
        second = client.get(route, headers=headers, params={'stream':page['stream'], 'after':archive.PAGE}).json()
        assert not second['more'] and len(second['rows']) == 3
        archive.import_page(local, second)
        assert local.execute('SELECT count(*) FROM observations').fetchone()[0] == 23
        assert local.execute('SELECT observed FROM closing_prices').fetchall() == [(now,)]
        assert archive.import_page(local, {'stream':'reset', 'rows':[]})
        assert local.execute('SELECT count(*) FROM gaps').fetchone()[0] == 1
        assert token not in json.dumps(page)


def test_adaptive_tick_with_mock_provider(tmp_path, monkeypatch):
    monkeypatch.setenv('NHL_DASHBOARD_DB', str(tmp_path/'cache.sqlite3'))
    monkeypatch.setenv('NHL_ODDS_DAILY_BUDGET', '1000')
    monkeypatch.setattr('backend.odds_client.odds_api_keys', lambda: ['fake'])
    keys = ['fake']
    monkeypatch.setattr('backend.odds_scheduler.odds_api_keys', lambda: keys)
    # Keep the mock puck drop away from both Eastern and UTC day boundaries.
    now = datetime.now(timezone.utc).replace(hour=17, minute=1, second=0, microsecond=0)
    clock = type('Clock', (datetime,), {'now': staticmethod(lambda tz: now.astimezone(tz))})
    monkeypatch.setattr('backend.odds_scheduler.datetime', clock)
    monkeypatch.setattr(time, 'time', now.timestamp)
    start = now + timedelta(minutes=4)
    game = dict(id=2026020001, gameState='FUT', startTimeUTC=start.isoformat(),
                awayTeam={'abbrev':'FLA'}, homeTeam={'abbrev':'CAR'})
    event = dict(id='abc', away_team='Florida Panthers', home_team='Carolina Hurricanes',
                 commence_time=game['startTimeUTC'])
    prices = [{'name':'Over', 'price':110, 'point':1.5, 'description':'Sam Reinhart'},
              {'name':'Under', 'price':-120, 'point':1.5, 'description':'Sam Reinhart'}]
    calls = []
    def respond(request):
        path = request.url.path
        calls.append(path)
        markets = request.url.params.get('markets', '').split(',')
        cost = len(markets) if markets[0] else 0
        data = []
        if path.endswith('/events'):
            data = [event]
        elif path.endswith('/events/abc/odds'):
            data = {**event, 'bookmakers':[{'key':'fanduel','markets':[
                {'key':m, 'outcomes':prices} for m in markets]}]}
        return httpx.Response(200, json=data, headers={'x-requests-used':str(cost),
            'x-requests-remaining':str(500-cost),'x-requests-last':str(cost)})

    async def nhl(path, ttl):
        if path.startswith('schedule'):
            day = datetime.fromisoformat(path.split('/')[1])
            result = {'gameWeek':[{'date':(day+timedelta(days=i)).date().isoformat(),'games':[]} for i in range(7)]}
        elif path.startswith('score'):
            result = {'games':[game]}
        else:
            result = {'forwards':[{'id':13 if 'FLA' in path else 14, 'firstName':{'default':'Sam'}, 'lastName':{'default':'Reinhart' if 'FLA' in path else 'Test'}}]}
        return Feed(result, 'NHL', 'fixture')

    async def run():
        async with lifespan(app):
            scheduler = Scheduler(app)
            p = scheduler.p
            p.nhl = nhl
            await p.store.client.aclose()
            p.store.client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
            monkeypatch.setattr(app.state.player_props, 'cached', lambda g: pytest.fail('expanded full slate'))
            await scheduler.tick()
            assert scheduler.client.plan['mode'] == 'adaptive'
            status = scheduler.client.status()
            assert status['feeds'] == {'first-period':1, 'moneylines':2, 'props':7}
            assert status['buckets']['routine'] == 10
            assert calls.count('/v4/sports/icehockey_nhl/events') == 1
            before = len(calls)
            await scheduler.tick()
            assert len(calls) == before
            db = p.store.db
            assert db.execute('SELECT count(*) FROM odds_updates').fetchone()[0] == 3
            assert db.execute("SELECT count(*) FROM odds_outbox WHERE feed='props'").fetchone()[0] == 1
            monkeypatch.setenv('NHL_ODDS_DAILY_BUDGET', '0')
            with pytest.raises(OddsError, match='daily budget'):
                await scheduler.client.request('/odds')
            assert spending.get() == 'manual'
    asyncio.run(run())


def test_news_changes_require_fresh_meaningful_differences(monkeypatch):
    import backend.odds_scheduler as scheduler
    g = dict(id=1, homeTeam={'abbrev':'CAR'}, awayTeam={'abbrev':'FLA'})
    goalie = {'name':'Starter','status':'Likely'}
    lines = {'Forward line 1':['Alice','Bob'], 'Forward line 3':['Carol'], 'Power play 1':['Eve']}
    data = Feed({'sections':lines}, 'test', 'test')
    monkeypatch.setattr(scheduler, 'starter_for', lambda *_: dict(home=goalie, away=goalie))
    monkeypatch.setattr(scheduler, 'uploaded_goalies', lambda *_: data)
    monkeypatch.setattr(scheduler, 'uploaded_lineup', lambda *_: data)
    news = News()
    news.observe(None, 'day', [g], 0)
    lines['Forward line 1'].reverse()
    lines['Forward line 3'] = ['New']
    data.retrieved_at = 'new'
    news.observe(None, 'day', [g], 60)
    assert not news.pending
    lines['Power play 1'] = ['New']
    goalie.update(status='Confirmed')
    news.observe(None, 'day', [g], 120)
    assert news.pending == {('moneylines', 0):120, ('first-period', 1):120, ('props', 1):120}
    data.stale = True
    lines['Forward line 1'] = ['New']
    news.observe(None, 'day', [g], 160)
    assert news.pending['props', 1] == 120


def test_targeted_period_refresh_keeps_other_games_and_cooldown(tmp_path, monkeypatch):
    from backend.first_period_odds import FirstPeriodOdds
    from backend.cache import Store
    from backend.providers import Providers
    monkeypatch.setattr('backend.first_period_odds.odds_configured', lambda: True)
    start = (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat()
    games = [dict(id=gid, gameState='FUT', startTimeUTC=start,
                  awayTeam={'abbrev':away}, homeTeam={'abbrev':'CAR'}) for gid, away in [(1,'FLA'),(2,'BOS')]]
    event = dict(id='abc', away_team='Florida Panthers', home_team='Carolina Hurricanes', commence_time=start)
    quotes = [{'key':'fanduel','markets':[{'key':'totals_p1', 'outcomes':[
        {'name':'Over', 'point':1.5, 'price':-120}, {'name':'Under', 'point':1.5, 'price':100}]}]}]

    async def run():
        store = Store(tmp_path/'period.sqlite3')
        provider = Providers(store)
        provider.nhl = AsyncMock(return_value=Feed({'games':games},'mock','mock'))
        odds = FirstPeriodOdds(provider)
        odds.client.request = AsyncMock(return_value={**event, 'bookmakers':quotes})
        old = {'quotes':{'2':[{'bookmaker':'fanduel','name':'FanDuel','total':1.5,
                                'over':100,'under':-120,'updated_at':None}]}}
        store.db.execute('INSERT INTO first_period_odds VALUES(?,?,1,1,NULL)', ('day',json.dumps(old)))
        for _ in range(2):
            result = await odds.refresh('day', game_id=1, events=[event], refresh_after=time.time()-1)
            assert set(result['prices']) == {'1','2'}
            assert result['prices']['2']['over'] == 100
        odds.client.request.assert_awaited_once()
        await store.close()
    asyncio.run(run())


def test_game_wise_encoding_matches_existing_wire_format(tmp_path, monkeypatch):
    from backend.player_props import VERSION, encode_response
    from backend.prop_history import encode_snapshot
    from backend.props_research import board
    monkeypatch.setenv('NHL_DASHBOARD_DB', str(tmp_path/'cache.sqlite3'))
    games = [dict(id=i, gameState='OFF', startTimeUTC='2026-12-01T00:00:00Z',
                  awayTeam={'abbrev':'FLA'}, homeTeam={'abbrev':'CAR'}) for i in (11, 12)]

    async def run():
        async with lifespan(app):
            props = app.state.player_props
            props.p.nhl = AsyncMock(return_value=Feed({'games':games},'test','test'))
            props.p.stats = AsyncMock(return_value=Feed([],'test','test'))
            snap = {'players': {'1': {'id':1, 'team':'FLA','name':'René', 'markets':{'shots':[
                {'market':'player_shots_on_goal', 'point':1.5, 'quotes':[{'side':'over', 'price':100,
                 'bookmaker':'fanduel', 'book':'FanDuel'}]}]}}}}
            props.p.store.db.execute('INSERT INTO player_prop_odds VALUES(?,?,?,1,1,NULL)', (11,VERSION,encode_snapshot(snap)))
            day = '2026-12-01'
            assert json.loads(encode_response(await props.view(day,encode=True))) == await props.view(day)
            assert json.loads(encode_response(await board(props,day,encode=True))) == await board(props,day)
            single = json.loads(encode_response(await board(props,day,only_game=11,encode=True)))
            assert set(single['games']) == {'11'}
    asyncio.run(run())


def test_collector_resumes_after_interrupted_transfer(tmp_path):
    server = sqlite3.connect(':memory:')
    archive.initialize(server)
    for n in range(25):
        archive.enqueue(server, time.time(), 'usage', {'cost': n})
    dest = tmp_path/'archive.sqlite3'
    calls = []

    def respond(request):
        assert request.headers['authorization'] == 'Bearer upload-only'
        assert request.url.path == '/api/admin/lineups/odds-export'
        after = int(request.url.params['after'])
        calls.append(after)
        if len(calls) == 2:
            return httpx.Response(503)
        return httpx.Response(200, json=archive.export_page(server, request.url.params['stream'], after))

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            config = {'site':'https://example.org', 'token':'upload-only'}
            with pytest.raises(httpx.HTTPStatusError):
                await archive.sync(client, config, dest)
            assert not await archive.sync(client, config, dest)
            assert not await archive.sync(client, config, dest)
    asyncio.run(run())
    assert calls == [0, 20, 20, 25]
    with sqlite3.connect(dest) as local:
        assert local.execute('SELECT count(*) FROM observations').fetchone()[0] == 25
    server.close()


def test_incomplete_forecast_falls_back_and_retries(tmp_path, monkeypatch):
    monkeypatch.setenv('NHL_DASHBOARD_DB', str(tmp_path/'cache.sqlite3'))
    monkeypatch.setattr('backend.odds_scheduler.odds_api_keys', lambda: ['fake'])

    async def run():
        async with lifespan(app):
            scheduler = Scheduler(app)
            scheduler.p.nhl = AsyncMock(return_value=Feed({'games':[]},'mock','mock'))
            scheduler.client.sync_budgets = AsyncMock(return_value={'keys':[]})
            assert await scheduler.tick() is False
            assert scheduler.client.plan['mode'] == 'fallback'
            assert await scheduler.tick() is False
            scheduler.client.sync_budgets.assert_awaited_once()
            scheduler.retry = 0
            scheduler.client.sync_budgets.return_value = {'keys':[dict(invalid=False, used=0, remaining=500)]}
            # No weekly schedule in this response, so still use the conservative policy.
            assert await scheduler.tick() is False
            assert scheduler.client.sync_budgets.await_count == 2
    asyncio.run(run())


def test_adaptive_reconciliation_responds_to_key_changes(tmp_path, monkeypatch):
    from backend.cache import Store
    from backend.odds_client import OddsClient
    keys = ['fake1']
    monkeypatch.setattr('backend.odds_client.odds_api_keys', lambda: keys)

    async def run():
        store = Store(tmp_path/'db')
        await store.client.aclose()
        calls = []
        def respond(request):
            calls.append(request.url.path)
            return httpx.Response(200, json=[], headers={'x-requests-remaining':'490','x-requests-used':'10'})
        store.client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        client = OddsClient(store)
        assert (await client.sync_budgets(reconcile=True))['remaining'] == 490
        await client.sync_budgets(reconcile=True)
        assert len(calls) == 1
        keys.append('fake2')
        assert (await client.sync_budgets(reconcile=True))['remaining'] == 980
        assert calls == ['/v4/sports/'] * 3
        client.plan = dict(utc_day=datetime.now(timezone.utc).date().isoformat(), limit=500,
                           ceilings={'news':7, 'manual':100, 'routine':825}, reserve=175)
        token = spending.set('news')
        try:
            with pytest.raises(OddsError, match='allocation'):
                await client.request('/odds', {'markets': 'a,b,c,d,e,f,g,h'})
        finally:
            spending.reset(token)
        assert len(calls) == 3
        await store.close()
    asyncio.run(run())
