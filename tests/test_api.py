import asyncio

import httpx
from fastapi.testclient import TestClient

from backend.app import app, automatic_odds_refresh, automatic_odds_refresh_enabled, manual_odds_refresh_enabled
from backend.cache import Feed, Store
from backend.service import Dashboard
from backend.providers import Providers


def test_cache_retains_last_good_response_and_backs_off(tmp_path):
    async def scenario():
        store = Store(tmp_path / 'cache.sqlite3')
        calls = []
        def respond(request):
            calls.append(request)
            return httpx.Response(200, json={'value': 7}) if len(calls) == 1 else httpx.Response(403)
        await store.client.aclose()
        store.client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        first = await store.fetch('https://test.local/data', 'Test', 3600)
        assert first.data == {'value': 7}
        second = await store.fetch('https://test.local/data', 'Test', 3600)
        assert len(calls) == 1
        assert second.retrieved_at == first.retrieved_at
        stale = await store.fetch('https://test.local/data', 'Test', -1)
        assert stale.stale and stale.data == first.data
        assert stale.meta()['status'] == 'stale'
        await store.fetch('https://test.local/data', 'Test', -1)
        assert len(calls) == 2
        await store.close()
    asyncio.run(scenario())


def test_schema_failure_does_not_replace_good_cache(tmp_path):
    async def scenario():
        store = Store(tmp_path / 'cache.sqlite3')
        count = 0
        def respond(request):
            nonlocal count
            count += 1
            return httpx.Response(200, content=b'{"data":1}' if count == 1 else b'<html>broken</html>')
        await store.client.aclose()
        store.client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        await store.fetch('https://test.local/data', 'Test', 0)
        stale = await store.fetch('https://test.local/data', 'Test', -1)
        assert stale.data == {'data': 1}
        assert stale.stale
        await store.close()
    asyncio.run(scenario())


def test_next_date_skips_postponed_days_and_stops_after_four_weeks():
    class Fake:
        calls = 0
        fail = False
        endless = False

        async def nhl(self, path, *args):
            self.calls += 1
            if path.startswith('score/'):
                return Feed({'games': []}, 'NHL', path)
            if self.fail:
                return Feed(None, 'NHL', path)
            if self.endless:
                from datetime import date as day, timedelta
                start = day.fromisoformat(path.rsplit('/', 1)[-1])
                return Feed({'gameWeek': [{'date': start.isoformat(), 'games': []}],
                             'nextStartDate': (start + timedelta(days=7)).isoformat()}, 'NHL', path)
            if path.endswith('2026-10-04'):
                return Feed({'nextStartDate': '2026-10-11', 'gameWeek': [
                    {'date': '2026-10-04', 'games': []},
                    {'date': '2026-10-05', 'games': [{'gameScheduleState': 'PPD'}]},
                    {'date': '2026-10-06', 'games': [{'gameScheduleState': 'CNCL'}]},
                ]}, 'NHL', path)
            return Feed({'gameWeek': [
                {'date': '2026-10-11', 'games': []},
                {'date': '2026-10-12', 'games': [{'gameScheduleState': 'OK'}]},
            ]}, 'NHL', path)

        async def goalies(self, *args):
            return Feed([], 'Daily Faceoff', 'goalies')

    async def scenario():
        found = Fake()
        assert await Dashboard(found).next_game_date('2026-10-04') == '2026-10-12'
        assert found.calls == 2
        slate = await Dashboard(found).slate('2026-10-04')
        assert slate['games'] == [] and slate['next_date'] == '2026-10-12' and slate['error'] is None
        failed = Fake()
        failed.fail = True
        assert await Dashboard(failed).next_game_date('2026-10-04') is None
        capped = Fake()
        capped.endless = True
        assert await Dashboard(capped).next_game_date('2026-10-04') is None
        assert capped.calls == 4
    asyncio.run(scenario())


def test_no_games_and_source_failure_are_distinct():
    class Fake:
        unavailable = False
        async def nhl(self, *args):
            return Feed(None if self.unavailable else {'games': []}, 'NHL', 'https://test.local')
        async def goalies(self, *args):
            return Feed(None, 'Daily Faceoff', 'https://test.local/goalies')
    async def scenario():
        p = Fake()
        service = Dashboard(p)
        assert (await service.slate('2026-09-27'))['error'] is None
        p.unavailable = True
        assert (await service.slate('2026-09-27'))['error'] is not None
    asyncio.run(scenario())


def test_slate_card_goalie_includes_normalized_gsax():
    class Fake:
        store = None

        async def nhl(self, path, *args):
            if path.startswith('score'):
                return Feed({'games': [{
                    'id': 2026020001, 'season': 20262027, 'gameDate': '2026-09-29',
                    'startTimeUTC': '2026-09-29T23:00:00Z', 'gameState': 'FUT',
                    'gameScheduleState': 'OK', 'gameType': 2, 'venue': {'default': 'Test'},
                    'awayTeam': {'id': 1, 'abbrev': 'MTL', 'name': {'default': 'Canadiens'}},
                    'homeTeam': {'id': 2, 'abbrev': 'TOR', 'name': {'default': 'Maple Leafs'}},
                }]}, 'NHL', path)
            if path.startswith('roster/MTL'):
                return Feed({'goalies': [{'id': 10, 'firstName': {'default': 'Jakub'}, 'lastName': {'default': 'Dobes'}}]}, 'NHL', path)
            if path.startswith('roster/TOR'):
                return Feed({'goalies': [{'id': 20, 'firstName': {'default': 'Sergei'}, 'lastName': {'default': 'Bobrovsky'}}]}, 'NHL', path)
            if path.startswith('club-schedule-season'):
                return Feed({'games': []}, 'NHL', path)
            if path.startswith('player/'):
                return Feed({'playerId': 10, 'featuredStats': {'regularSeason': {'career': {'gamesPlayed': 10}}}}, 'NHL', path)
            return Feed({}, 'NHL', path)

        async def goalies(self, *args):
            return Feed([{'awayTeamName': 'Montreal Canadiens', 'homeTeamName': 'Toronto Maple Leafs',
                          'dateGmt': '2026-09-29T23:00:00Z', 'awayGoalieName': 'Jakub Dobes',
                          'awayNewsStrengthName': 'Confirmed', 'homeGoalieName': 'Sergei Bobrovsky',
                          'homeNewsStrengthName': 'Likely'}], 'Daily Faceoff', 'goalies')

        async def stats(self, report, *args, **kwargs):
            if report == 'team/summary':
                return Feed([{'teamId': 1, 'gamesPlayed': 1}, {'teamId': 2, 'gamesPlayed': 1}], 'NHL Stats', report)
            if report == 'goalie/summary':
                assert kwargs['is_game']
                return Feed([dict(playerId=pid, gameId=2026020000+i, gameDate=f'2026-09-{i:02}',
                                  timeOnIce=3600, saves=saves, shotsAgainst=100, goalsAgainst=100-saves)
                             for pid, saves in [(10, 91), (20, 90), (30, 95), (40, 99)]
                             for i in range(1, 2 if pid == 40 else 6)], 'NHL Stats', report)
            return Feed([], 'NHL Stats', report)

        async def mp(self, kind, *args):
            data = [dict(playerId=str(pid), gameId=str(2026020000+i), xGoals=xg if i == 1 else 1, goals=1)
                    for pid, xg in [(10, 3), (20, 0), (30, 4)] for i in range(1, 6)] if kind == 'goalies' else []
            return Feed(data, 'MoneyPuck', kind)

    async def scenario():
        slate = await Dashboard(Fake()).slate('2026-09-29')
        card = slate['comparisons']['2026020001']
        assert card['away']['goalie']['stats']['gsax'] == 2
        assert card['away']['goalie']['advanced_games'] == 5
        assert card['away']['goalie']['stats']['gsax60'] == .4
        assert card['away']['goalie']['ranks']['adjusted_gsax60'] == {'rank': 2, 'eligible': 3}
        assert card['home']['goalie']['stats']['gsax'] == -1
        assert card['away']['goalie']['ranks']['sv'] == {'rank': 2, 'eligible': 3}
        assert card['home']['goalie']['ranks']['gaa'] == {'rank': 3, 'eligible': 3}
        assert card['away']['goalie']['ranks']['gsax'] == {'rank': 2, 'eligible': 3}
        assert card['home']['goalie']['ranks']['gsax']['rank'] == 3
    asyncio.run(scenario())


def test_api_validation_and_spa_routes(tmp_path, monkeypatch):
    monkeypatch.setenv('NHL_DASHBOARD_DB', str(tmp_path / 'api.sqlite3'))
    with TestClient(app) as client:
        assert client.get('/api/health').json()['status'] == 'ok'
        assert client.get('/api/slate?date=not-a-date').status_code == 422
        assert client.get('/api/player-props?date=not-a-date').status_code == 422
        assert client.post('/api/player-props/refresh?game_id=invalid').status_code == 422
        assert client.get('/api/odds/moneyline?date=not-a-date').status_code == 422
        assert client.post('/api/odds/moneyline/refresh?date=not-a-date').status_code == 422
        assert client.get('/api/odds/moneyline?date=2026-09-28').json()['prices'] == {}
        assert client.get('/api/streaks?date=not-a-date').status_code == 422
        assert client.get('/api/streaks?scope=invalid').status_code == 422
        assert client.get('/api/streaks?toi_window=invalid').status_code == 422
        assert client.get('/api/first-period?date=not-a-date').status_code == 422
        assert client.get('/api/first-period?window=last20').status_code == 422
        assert client.get('/api/first-period/matchups/123').status_code == 404
        assert client.get('/api/first-period/odds?date=bad').status_code == 422
        assert client.post('/api/first-period/odds/refresh?date=bad').status_code == 422
        assert client.get('/api/matchups/123').status_code == 404
        assert client.get('/api/matchups/2026010001?window=invalid').status_code == 422
        assert client.get('/api/missing').status_code == 404


def test_manual_odds_refresh_gate_defaults_on_and_can_disable_posts(tmp_path, monkeypatch):
    monkeypatch.setenv('NHL_DASHBOARD_DB', str(tmp_path / 'api.sqlite3'))
    monkeypatch.delenv('NHL_MANUAL_ODDS_REFRESH_ENABLED', raising=False)
    monkeypatch.delenv('NHL_AUTOMATIC_ODDS_REFRESH_ENABLED', raising=False)
    assert manual_odds_refresh_enabled()
    assert not automatic_odds_refresh_enabled()
    with TestClient(app) as client:
        assert client.get('/api/odds/moneyline?date=2026-09-28').json()['manual_refresh_enabled'] is True
    monkeypatch.setenv('NHL_MANUAL_ODDS_REFRESH_ENABLED', 'false')
    assert not manual_odds_refresh_enabled()
    assert not automatic_odds_refresh_enabled()
    monkeypatch.setenv('NHL_AUTOMATIC_ODDS_REFRESH_ENABLED', 'true')
    assert automatic_odds_refresh_enabled()
    monkeypatch.setenv('NHL_AUTOMATIC_ODDS_REFRESH_ENABLED', 'false')
    with TestClient(app) as client:
        assert client.post('/api/odds/moneyline/refresh?date=2026-09-28').status_code == 403
        assert client.post('/api/first-period/odds/refresh?date=2026-09-28').status_code == 403
        assert client.post('/api/player-props/refresh?date=2026-09-28').status_code == 403
        assert client.get('/api/odds/moneyline?date=2026-09-28').json()['manual_refresh_enabled'] is False
        assert client.get('/api/first-period/odds?date=2026-09-28').json()['manual_refresh_enabled'] is False


def test_automatic_odds_refresh_includes_player_props(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    calls = []

    class Moneylines:
        async def refresh(self, date, force=False):
            calls.append(('moneylines', date, force))
            raise RuntimeError('moneyline failed')

    class FirstPeriod:
        async def refresh(self, date, force=False, refresh_after=None):
            calls.append(('first_period', date, force, refresh_after))

    class Props:
        async def view(self, date, game_id=None, refresh=False, refresh_after=None, background=False):
            assert background
            calls.append(('props', date, game_id, refresh, refresh_after))

    budget = SimpleNamespace(sync_budgets=AsyncMock())
    fake_app = SimpleNamespace(state=SimpleNamespace(
        moneylines=Moneylines(), first_period_odds=FirstPeriod(), player_props=Props(),
        dashboard=SimpleNamespace(p=SimpleNamespace(store=None))))
    monkeypatch.setattr('backend.app.odds_client', lambda store: budget)
    monkeypatch.setattr('backend.app.expensive_refresh_after', lambda: 12345)

    async def stop(_interval):
        raise asyncio.CancelledError

    monkeypatch.setattr('backend.app.today_et', lambda: '2026-10-05')
    monkeypatch.setattr('backend.app.asyncio.sleep', stop)

    async def once(configured):
        monkeypatch.setattr('backend.app.odds_configured', lambda: configured)
        try:
            await automatic_odds_refresh(fake_app, interval=60)
        except asyncio.CancelledError:
            return
        raise AssertionError('refresh loop should stop after one pass')

    async def scenario():
        await once(False)
        assert calls == []
        await once(True)
        assert calls == [('moneylines', '2026-10-05', False),
            ('first_period', '2026-10-05', False, 12345),
            ('props', '2026-10-05', None, True, 12345)]
        calls.clear()
        monkeypatch.setattr('backend.app.expensive_refresh_after', lambda: None)
        await once(True)
        assert calls == [('moneylines', '2026-10-05', False)]

    asyncio.run(scenario())


def test_pagination_advances_by_actual_page_size(tmp_path):
    async def scenario():
        store = Store(tmp_path / 'pagination.sqlite3')
        seen = []
        def respond(request):
            params = request.url.params
            assert params['isAggregate'] == params['isGame'] == 'false'
            assert params['sort'] == '[{"property":"playerId","direction":"ASC"}]'
            assert params['cayenneExp'] == 'gameTypeId=2 and seasonId<=20252026 and seasonId>=20252026'
            offset = int(params['start'])
            seen.append(offset)
            return httpx.Response(200, json={'data': [{'playerId': n} for n in range(offset, min(offset + 2, 5))], 'total': 5})
        await store.client.aclose()
        store.client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        feed = await Providers(store).stats('skater/summary', 20252026, is_game=False)
        assert [r['playerId'] for r in feed.data] == [0, 1, 2, 3, 4]
        assert seen == [0, 2, 4]
        await store.close()
    asyncio.run(scenario())


def test_daily_faceoff_goalies_and_lineups_use_short_configurable_ttl(tmp_path, monkeypatch):
    async def scenario():
        monkeypatch.setenv('NHL_DFO_TTL', '1')
        store = Store(tmp_path / 'dfo.sqlite3')
        calls = []
        goalie_html = b'<script id="__NEXT_DATA__" type="application/json">{"props":{"pageProps":{"data":[]}}}</script>'
        lineup_html = b'<script id="__NEXT_DATA__" type="application/json">{"props":{"pageProps":{"combinations":{"updatedAt":"2026-09-29T12:00:00Z","players":[{"categoryIdentifier":"ev","groupIdentifier":"f1","name":"Player A"}]}}}}</script>'
        robots = b'User-agent: *\nAllow: /\n'
        def respond(request):
            url = str(request.url)
            calls.append(url)
            content = robots if url.endswith('/robots.txt') else lineup_html if 'line-combinations' in url else goalie_html
            return httpx.Response(200, content=content)
        await store.client.aclose()
        store.client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        providers = Providers(store)
        await providers.goalies('2026-09-29')
        await providers.goalies('2026-09-29')
        await providers.lineup('TOR')
        await providers.lineup('TOR')
        assert sum('/starting-goalies/' in url for url in calls) == 1
        assert sum('/line-combinations' in url for url in calls) == 1
        store.db.execute("UPDATE responses SET fetched=0 WHERE url LIKE '%starting-goalies%' OR url LIKE '%line-combinations%'")
        store.db.commit()
        await providers.goalies('2026-09-29')
        await providers.lineup('TOR')
        assert sum('/starting-goalies/' in url for url in calls) == 2
        assert sum('/line-combinations' in url for url in calls) == 2
        await store.close()
    asyncio.run(scenario())


def test_moneypuck_rows_are_normalized_without_raw_blob(tmp_path, monkeypatch):
    monkeypatch.setenv('NHL_MONEYPUCK_REFRESH_HOURS', '24')

    async def scenario():
        store = Store(tmp_path / 'mp.sqlite3')
        body = (
            'team,gameId,gameDate,season,situation,playoffGame,iceTime,xGoalsFor,xGoalsAgainst,shotAttemptsFor,shotAttemptsAgainst\n'
            'CAR,2025020001,2025-10-10,2025,5on5,0,3000,2.1,1.4,41,30\n'
            'CAR,2025030001,2025-05-10,2025,5on5,1,3000,2.1,1.4,41,30\n'
        ).encode()
        await store.client.aclose()
        store.client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, content=body)))
        providers = Providers(store)
        feed = await providers.mp('teams', 20252026)
        assert len(feed.data) == 1
        rows, fetched = store.load_moneypuck('teams', 20252026)
        assert len(rows) == 1
        assert fetched is not None
        raw = store.db.execute("SELECT body FROM responses WHERE source='MoneyPuck'").fetchone()
        assert raw is None or raw[0] is None
        await store.client.aclose()
        store.client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: (_ for _ in ()).throw(AssertionError('network should not be used'))))
        providers = Providers(store)
        cached = await providers.mp('teams', 20252026)
        assert cached.data == rows
        await store.close()
    asyncio.run(scenario())


def test_disabled_moneypuck_refresh_does_not_download_the_career_file(tmp_path, monkeypatch):
    monkeypatch.setenv('NHL_MONEYPUCK_REFRESH_HOURS', '0')

    async def scenario():
        store = Store(tmp_path / 'mp-seed.sqlite3')
        await store.client.aclose()
        store.client = httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: (_ for _ in ()).throw(AssertionError('network should not be used'))))
        feed = await Providers(store).mp('teams', 20262027)
        assert feed.data is None
        assert feed.error == 'MoneyPuck rows are not seeded'
        store.save_moneypuck('skaters', 20262027, [
            {'playerId': '1', 'gameId': '2026020001', 'situation': 'all', 'icetime': '10'},
            {'playerId': '2', 'gameId': '2026020001', 'situation': 'all', 'icetime': '20'},
        ], 'playerId')
        providers = Providers(store)
        one = await providers.mp('skaters', 20262027, entities=['1'])
        assert [row['playerId'] for row in one.data] == ['1']
        assert sum(1 for _ in store.db.execute('SELECT 1 FROM responses')) == 0
        await store.close()
    asyncio.run(scenario())


def test_empty_moneypuck_extract_is_not_downloaded_again(tmp_path, monkeypatch):
    monkeypatch.setenv('NHL_MONEYPUCK_REFRESH_HOURS', '24')
    calls = []

    def respond(request):
        calls.append(str(request.url))
        body = (
            'team,gameId,gameDate,season,situation,playoffGame,iceTime,xGoalsFor,xGoalsAgainst,shotAttemptsFor,shotAttemptsAgainst\n'
            'CAR,2025020001,2025-10-10,2025,5on5,0,3000,2.1,1.4,41,30\n'
        ).encode()
        return httpx.Response(200, content=body)

    async def scenario():
        store = Store(tmp_path / 'mp-empty.sqlite3')
        await store.client.aclose()
        store.client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        providers = Providers(store)
        first = await providers.mp('teams', 20262027)
        assert first.data == []
        providers.memo.clear()
        second = await Providers(store).mp('teams', 20262027)
        assert second.data == []
        assert len(calls) == 1
        await store.close()
    asyncio.run(scenario())


def test_last_ten_excludes_live_game_and_preserves_advanced_coverage():
    from unittest.mock import Mock
    class Fake:
        store = Mock()
        async def stats(self, report, *args, **kwargs):
            rows = [{'gameId': i, 'gameDate': f'2025-12-{i:02}', 'teamId': 12, 'playerId': 5,
                     'wins': 1, 'losses': 0, 'otLosses': 0, 'goalsFor': 3, 'goalsAgainst': 1,
                     'shotsForPerGame': 30, 'shotsAgainstPerGame': 20, 'powerPlayGoalsFor': 1,
                     'ppOpportunities': 4, 'ppGoalsAgainst': 0, 'timesShorthanded': 2,
                     'timeOnIce': 3600, 'saves': 19, 'shotsAgainst': 20}
                    for i in range(1, 13)]
            rows += [{**r, 'teamId': 6, 'playerId': 99, 'powerPlayGoalsFor': 0, 'ppGoalsAgainst': 2}
                     for r in rows]
            if report == 'goalie/summary':
                for row in rows:
                    row['gameId'] += 2025020000
            return Feed(rows, 'NHL Stats', 'https://test.local/' + report)
        async def nhl(self, path, *args):
            data = {'goalies': [{'id': 5, 'firstName': {'default': 'Test'}, 'lastName': {'default': 'Goalie'}, 'positionCode': 'G'}]}
            if path.startswith('club-schedule-season'):
                data = {'games': [{'id': i, 'gameDate': f'2025-12-{i:02}', 'gameState': 'LIVE' if i == 12 else 'OFF'} for i in range(1, 13)]}
            return Feed(data, 'NHL', 'https://test.local/' + path)
        async def lineup(self, *args):
            return Feed(None, 'Daily Faceoff', 'https://test.local/lineup')
    async def scenario():
        advanced = [{'team': 'CAR', 'gameId': str(i), 'xGoalsFor': 2, 'xGoalsAgainst': 1,
                     'iceTime': 3000, 'shotAttemptsFor': 40, 'shotAttemptsAgainst': 30} for i in range(1, 10)]
        goalie_advanced = [{'playerId': '5', 'gameId': str(2025020000+i), 'xGoals': 1.5, 'goals': 1} for i in range(1, 10)]
        result, _ = await Dashboard(Fake()).team(
            {'id': 12, 'season': 20252026, 'gameDate': '2025-12-12', 'gameState': 'LIVE', 'awayTeam': {'id': 12, 'abbrev': 'CAR'}},
            'away', 20252026, 'last10', Feed(advanced, 'MP', 'mp'), Feed(goalie_advanced, 'MP', 'mp-g'), Feed([], 'MP', 'mp-s'),
            Feed([], 'NHL', 'skaters'), Feed({}, 'ESPN', 'injuries'), {'name': None, 'status': 'Unknown'})
        assert result['summary']['games'] == 10
        assert result['summary']['pp'] == 25 and result['summary']['pk'] == 100
        assert all(r['teamId'] == 12 for r in result['recent'])
        assert result['recent'][0]['gameId'] == 11
        assert result['advanced']['games'] == 8
        assert result['goalies'][0]['summary']['games'] == 10
        assert result['goalies'][0]['summary']['advanced_games'] == 8
        assert result['goalies'][0]['summary']['gsax'] == 4
    asyncio.run(scenario())


def test_hidden_odds_admin_requires_token_and_works_when_public_refresh_is_disabled(tmp_path, monkeypatch):
    from unittest.mock import AsyncMock
    monkeypatch.setenv('NHL_DASHBOARD_DB', str(tmp_path / 'admin.sqlite3'))
    monkeypatch.setenv('NHL_AUTOMATIC_ODDS_REFRESH_ENABLED', 'false')
    monkeypatch.setenv('NHL_MANUAL_ODDS_REFRESH_ENABLED', 'false')
    monkeypatch.delenv('NHL_ODDS_ADMIN_TOKEN', raising=False)
    with TestClient(app) as client:
        assert client.post('/api/admin/odds/refresh').status_code == 503
        monkeypatch.setenv('NHL_ODDS_ADMIN_TOKEN', 'PRIVATE_ADMIN')
        for headers in [{}, {'Authorization': 'Bearer wrong'}]:
            assert client.post('/api/admin/odds/refresh', headers=headers).status_code == 403
            assert client.get('/api/admin/odds/budget', headers=headers).status_code == 403
        refresh = AsyncMock(return_value={'prices': {}, 'status': 'available'})
        monkeypatch.setattr(app.state.moneylines, 'refresh', refresh)
        result = client.post('/api/admin/odds/refresh?feed=moneylines&date=2026-10-30',
                             headers={'Authorization': 'Bearer PRIVATE_ADMIN'})
        assert result.status_code == 200
        refresh.assert_awaited_once_with('2026-10-30', force=True)
        assert 'budget' in result.json()
        assert 'PRIVATE_ADMIN' not in result.text
        assert client.post('/api/odds/moneyline/refresh').status_code == 403
        schema = client.get('/openapi.json').json()['paths']
        assert '/api/admin/odds/refresh' not in schema and '/api/admin/odds/budget' not in schema


def test_manual_starters_refresh_bypasses_only_the_selected_page_cache(tmp_path, monkeypatch):
    monkeypatch.setenv('NHL_DASHBOARD_DB', str(tmp_path / 'goalies.sqlite3'))
    monkeypatch.setenv('NHL_DFO_LINEUP_MODE', 'direct')
    monkeypatch.setenv('NHL_DFO_TTL', '600')
    monkeypatch.setenv('NHL_MANUAL_ODDS_REFRESH_ENABLED', 'false')
    path = '/starting-goalies/2026-10-02'
    endpoint = '/api/starting-goalies/refresh?date=2026-10-02'
    calls = []

    async def respond(url, **kwargs):
        request = httpx.Request('GET', url)
        calls.append(request.url.path)
        if request.url.path == '/robots.txt':
            return httpx.Response(200, request=request, text='User-agent: *\nAllow: /\n')
        assert request.url.path == path
        if calls.count(path) > 2:
            return httpx.Response(403, request=request)
        status = 'Likely' if calls.count(path) == 1 else 'Confirmed'
        html = ('<script id="__NEXT_DATA__">{"props":{"pageProps":{"data":'
                '[{"awayNewsStrengthName":"' + status + '"}]}}}</script>')
        return httpx.Response(200, request=request, text=html)

    with TestClient(app) as client:
        p = app.state.dashboard.p
        monkeypatch.setattr(p.store.client, 'get', respond)
        assert client.post('/api/starting-goalies/refresh?date=bad').status_code == 422
        assert asyncio.run(p.goalies('2026-10-02')).data[0]['awayNewsStrengthName'] == 'Likely'
        result = client.post(endpoint).json()
        assert result['mode'] == 'direct' and result['status'] == 'available'
        assert asyncio.run(p.goalies('2026-10-02')).data[0]['awayNewsStrengthName'] == 'Confirmed'
        assert calls == ['/robots.txt', path, path]
        for _ in range(2):
            assert client.post(endpoint).json()['status'] == 'stale'
        assert calls.count(path) == 3
        assert asyncio.run(p.goalies('2026-10-02')).data[0]['awayNewsStrengthName'] == 'Confirmed'
