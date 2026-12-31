import asyncio
import hashlib
import json
import time
from datetime import datetime, timezone

import httpx

from backend.cache import Store
from backend.player_props import PlayerProps, VERSION, normalize_props
from backend.prop_history import MAX_ARCHIVED, archive_previous, encode_snapshot, history
from backend.providers import Providers, WEB
from backend.props_research import board, opponent_ranks
from backend.retention import compact

GAME = 2026020321
DATE = '2026-11-28'


def snapshot(price):
    event = {'bookmakers': [{'key': 'novig', 'title': 'Novig', 'markets': [
        {'key': 'player_shots_on_goal', 'last_update': '2026-11-28T13:00:00Z', 'outcomes': [
            {'name': 'Over', 'point': 2.5, 'price': price, 'description': 'Test Skater'}]}]}]}
    return normalize_props(event, [{'id': 18, 'name': 'Test Skater', 'team': 'BOS'}], {})


def save(store, game, price, clock, legacy=False):
    body = snapshot(price)
    with store.db as db:
        archive_previous(db, game, VERSION)
        db.execute('INSERT OR REPLACE INTO player_prop_odds VALUES(?,?,?,?,?,NULL)',
                   (game, VERSION, json.dumps(body) if legacy else encode_snapshot(body), clock, clock))


def test_history_upgrades_deduplicates_caps_and_expires(tmp_path, monkeypatch):
    store = Store(tmp_path / 'props.db')
    service = PlayerProps(Providers(store))
    now = datetime(2026, 11, 28, 13, tzinfo=timezone.utc).timestamp()
    save(store, GAME, -125, now, legacy=True)
    save(store, GAME, -125, now+1)
    save(store, GAME, -115, now+2)
    frames = history(store.db, GAME, VERSION)
    assert len(frames) == 1 and frames[0]['at'] == now
    assert frames[0]['prices']['18']['shots'][0][2][0][:3] == ['novig', 'over', -125]
    assert not history(store.db, GAME, 'unsupported')
    for i in range(3, 20):
        save(store, GAME, 100 + i, now + i)
    frames = history(store.db, GAME, VERSION)
    assert len(frames) == MAX_ARCHIVED
    assert [frames[0]['at'], frames[-1]['at']] == [now, now + 18]
    old_frame = json.loads(json.dumps(frames[0]['prices']))
    old_frame['18']['shots'][0][2].append(['fanduel', 'over', 130, 130, False])
    old_frame['18']['shots'][0][2].append(['ballybet', 'over', 130, 130, False])
    store.db.execute('UPDATE player_prop_history SET prices=? WHERE game_id=? AND version=? AND fetched=?',
                     (encode_snapshot(old_frame), GAME, VERSION, now))
    store.db.commit()
    service.failure({'id': GAME}, 'Offline')
    assert frames == history(store.db, GAME, VERSION)
    game = service.cached({'id': GAME})
    assert game['status'] == 'stale'
    assert game['players']['18']['markets']['shots'][0]['quotes'][0]['price'] == 119
    monkeypatch.setattr('backend.retention.today_et', lambda: '2027-07-01')
    assert compact(store)['player_prop_history'] == MAX_ARCHIVED
    assert not history(store.db, GAME, VERSION)
    asyncio.run(store.close())


def test_board_uses_saved_data_and_refreshes_only_requested_nhl_logs(tmp_path, monkeypatch):
    monkeypatch.setattr('backend.props_research.today_et', lambda: DATE)
    monkeypatch.setattr('backend.player_props.odds_configured', lambda: True)

    async def run():
        store = Store(tmp_path / 'props.db')
        service = PlayerProps(Providers(store))
        calls = []

        def put(path, body, age=0):
            url = WEB + '/' + path
            store.db.execute('INSERT OR REPLACE INTO responses VALUES(?,?,?,?,?,0,NULL)',
                             (hashlib.sha256(url.encode()).hexdigest(), url, 'NHL',
                              json.dumps(body).encode(), time.time() - age))

        game = {'id': GAME, 'gameState': 'OFF', 'homeTeam': {'abbrev': 'BOS', 'id': 6},
                'awayTeam': {'abbrev': 'MTL', 'id': 8}}
        put('score/' + DATE, {'games': [game]})
        put('roster/BOS/current', {'forwards': [{'id': 18, 'positionCode': 'C'}]})
        log = {'gameId': 2026020310, 'gameDate': '2026-11-27', 'toi': '15:10', 'homeRoadFlag': 'R',
               'opponentAbbrev': 'TOR', 'shots': 4}
        put('player/18/game-log/20262027/2', {'gameLog': [
            log, log, {**log, 'gameId': GAME, 'gameDate': DATE},
            {**log, 'gameId': 2025020001}, {**log, 'gameId': 2026020311, 'toi': '00:00'}]}, 30000)
        save(store, GAME, -115, time.time(), legacy=True)

        def respond(request):
            calls.append(request.url.path)
            return httpx.Response(200, json={'gameLog': [{**log, 'shots': 2}]})

        await store.client.aclose()
        store.client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        data = await board(service, DATE)
        skater = data['players']['18']
        assert skater['ice_time'] is None
        assert skater['log']['shots'] == [4] and skater['log']['home'] == [False]
        assert skater['log']['shot_attempts'] == [None]
        assert skater['position'] == 'C' and skater['needs_log']
        assert not data['games'][str(GAME)]['eligible']
        assert len(data['games'][str(GAME)]['frames']) == 1
        current = data['games'][str(GAME)]['frames'][0]
        assert current['prices']['18']['shots'][0][2][0][5:] == [None, '2026-11-28T13:00:00Z']
        assert not history(store.db, GAME, VERSION)
        await board(service, DATE, update_logs=True, game_id=GAME + 1)
        assert not calls
        for _ in range(2):
            updated = await board(service, DATE, update_logs=True, game_id=GAME)
            assert updated['players']['18']['log']['shots'] == [2]
        assert calls == ['/v1/player/18/game-log/20262027/2']

        # A locked game with only excluded prices must not fall back to an older frame.
        now = time.time()
        save(store, GAME, -1501, now)
        hidden = await board(service, DATE)
        assert hidden['games'][str(GAME)]['ids'] == []
        assert hidden['games'][str(GAME)]['frames'] == []
        assert not hidden['players'] and not hidden['books']
        save(store, GAME, -1500, now + 1)
        # The raw boundary is below the cutoff after Novig's pregame taker fee.
        assert not (await board(service, DATE))['games'][str(GAME)]['frames']
        save(store, GAME, -1456, now + 2)
        assert not (await board(service, DATE))['games'][str(GAME)]['frames']
        save(store, GAME, -1455, now + 3)
        boundary = await board(service, DATE, update_logs=True)
        frames = boundary['games'][str(GAME)]['frames']
        assert [f['prices']['18']['shots'][0][2][0][2] for f in frames] == [-115, -1455]
        await store.close()
    asyncio.run(run())


def test_attempts_follow_last_ten_nhl_appearances_by_player_and_game(tmp_path, monkeypatch):
    monkeypatch.setattr('backend.props_research.today_et', lambda: DATE)

    async def run():
        store = Store(tmp_path / 'props.db')
        service = PlayerProps(Providers(store))
        save(store, GAME, -115, time.time())
        game = {'id': GAME, 'gameState': 'OFF', 'homeTeam': {'abbrev': 'BOS', 'id': 6},
                'awayTeam': {'abbrev': 'MTL', 'id': 8}}
        logs = [{'gameId': GAME - i, 'gameDate': f'2026-11-{28 - i:02d}', 'shots': i % 3,
                 'toi': '30:00' if i == 0 or i > 20 else '18:02' if i <= 5 else '17:01'}
                for i in reversed(range(22))]
        for path, payload in [('score/' + DATE, {'games': [game]}),
                              ('player/18/game-log/20262027/2', {'gameLog': logs})]:
            url = WEB + '/' + path
            store.db.execute('INSERT INTO responses VALUES(?,?,?,?,?,0,NULL)',
                             (hashlib.sha256(url.encode()).hexdigest(), url, 'NHL',
                              json.dumps(payload).encode(), time.time()))
        def row(i, count, pid=18, situation='all'):
            return {'gameId': GAME - i, 'playerId': pid, 'situation': situation, 'I_F_shotAttempts': count}

        store.save_moneypuck('skaters', 20262027, [
            row(0, 99), row(11, 22), row(10, 5), row(3, '0.0'), row(1, '7.0'),
            row(2, 4, pid=19), row(2, 3, situation='5on5'), row(4, -1), row(5, 1),
        ], 'playerId')
        result = await board(service, DATE)
        log = result['players']['18']['log']
        assert log['shots'] == [i % 3 for i in range(1, 22)]
        assert result['players']['18']['ice_time'] == {'recent': 1082, 'baseline': 1021}
        assert log['shot_attempts'] == [7, None, 0, None, None, None, None, None, None, 5]
        await store.close()
    asyncio.run(run())


def test_opponent_rank_uses_only_earlier_games():
    row = {'teamId': 1, 'gameId': GAME, 'gamesPlayed': 1, 'shotsAgainstPerGame': 29,
           'goalsAgainst': 4, 'gameDate': '2026-11-01'}
    ranks = opponent_ranks([row, {**row, 'teamId': 2, 'shotsAgainstPerGame': 30, 'goalsAgainst': 3},
                            {**row, 'gameDate': DATE, 'gameId': GAME+1, 'shotsAgainstPerGame': 55}], DATE)
    assert ranks[1]['shots'] == {'rank': 2, 'eligible': 2}
    assert ranks[1]['goals']['rank'] == 1
