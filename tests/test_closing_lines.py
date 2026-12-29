import json
import sqlite3

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app import app
from backend.closing_lines import import_season, snapshot


def game(game_id, **changes):
    return dict({
        'id': game_id, 'season': '20262027', 'gameDate': '2026-10-13',
        'gameType': 'regular', 'gameState': 'OFF', 'homeTeam': 'SJS', 'awayTeam': 'BOS',
        'homeScore': 3, 'awayScore': 6, 'endedIn': 'REG',
        'closing_line': {'home_ml': 105.5, 'away_ml': -125.5, 'total': 6},
    }, **changes)


def test_paginated_import_and_cache_only_view(tmp_path, monkeypatch):
    path = tmp_path / 'dashboard.sqlite3'
    monkeypatch.setenv('NHL_DASHBOARD_DB', str(path))
    monkeypatch.setattr('backend.app.today_et', lambda: '2027-01-15')
    offsets = []

    def respond(request):
        args = json.loads(request.content)
        assert args['season'] == '20262027' and args['game_state'] == 'FINAL'
        offsets.append(args['offset'])
        if args['offset'] == 0:
            return httpx.Response(200, json={'data': {
                'games': [game('1'), game('2', gameType='preseason'), game('3', gameState='LIVE')],
                'next_offset': 3,
            }})
        return httpx.Response(200, json={'data': {'games': [
            game('4', gameDate='2026-10-14', gameState='FINAL', closing_line=None),
        ]}})

    with TestClient(app) as client, httpx.Client(transport=httpx.MockTransport(respond)) as api:
        assert client.get('/api/closing-lines').json()['games'] == []
        with sqlite3.connect(path) as db:
            import_season(db, api, 20262027)
            assert snapshot(db, 20252026)['games'] == []
        data = client.get('/api/closing-lines').json()
        assert data['season_label'] == '2026-27'
        missing, priced = data['games']
        assert missing['id'] == '4' and missing['away_ml'] is None
        assert (priced['home_ml'], priced['away_ml']) == (105.5, -125.5)
        assert 'total' not in priced
        assert offsets == [0, 3]


def test_failed_second_page_keeps_previous_snapshot():
    def respond(request):
        if json.loads(request.content)['offset']:
            return httpx.Response(429)
        return httpx.Response(200, json={'data': {'games': [game('1')], 'next_offset': 1}})

    with sqlite3.connect(':memory:') as db, httpx.Client(transport=httpx.MockTransport(respond)) as api:
        snapshot(db, 20262027)
        db.execute("""INSERT INTO closing_lines VALUES (20262027, 'previous', '[{"id":"old"}]')""")
        db.commit()
        with pytest.raises(httpx.HTTPStatusError):
            import_season(db, api, 20262027)
        assert snapshot(db, 20262027)['games'] == [{'id': 'old'}]
