import asyncio

import httpx
import pytest
from fastapi import HTTPException

from backend.cache import Store
from backend.puckapi import PuckMarkets, MAX_LOOKUPS


def test_deployment_is_explicit_cached_and_budgeted(tmp_path, monkeypatch):
    monkeypatch.setenv('PUCKAPI_API_KEY', 'test-only')
    calls = []

    def respond(request):
        calls.append(request)
        assert request.headers['x-api-key'] == 'test-only'
        return httpx.Response(200, json={'data': {'team': 'EDM', 'games': [{'game_date': '2026-12-27'}]}})

    async def check():
        store = Store(tmp_path / 'markets.sqlite3')
        await store.client.aclose()
        store.client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        tracker = PuckMarkets(store)
        args = ('EDM', '2026-12-29', '2026-12-28')
        assert (await tracker.deployment(*args, True))['report'] is None
        with pytest.raises(HTTPException) as e:
            await tracker.deployment(*args, False, load=True)
        assert e.value.status_code == 403 and not calls
        a, b = await asyncio.gather(*(tracker.deployment(*args, True, load=True) for _ in range(2)))
        assert len(calls) == 1 and a == b and b['remaining'] == MAX_LOOKUPS - 1
        assert b['cutoff'] == '2026-12-28'
        store.db.execute('UPDATE puck_lookups SET calls=?', (MAX_LOOKUPS,))
        store.db.commit()
        with pytest.raises(HTTPException) as e:
            await tracker.deployment('VAN', *args[1:], True, load=True)
        assert e.value.status_code == 429 and len(calls) == 1
        assert (await tracker.deployment(*args, False))['report'] == a['report']
        await store.close()
    asyncio.run(check())


def test_market_features_ignore_final_scores_and_leave_v3_unchanged():
    pytest.importorskip('sklearn')
    from backend.period_market import with_market

    original = {s: dict(back_to_back=0, goalie_full_gsax=.1) for s in ('home', 'away')}
    row = dict(rotation=original, starters=original,
               game={'away': {'abbrev': 'EDM'}, 'home': {'abbrev': 'WSH'}})
    quote = dict(home='WSH', away='EDM', home_ml=-180, away_ml=160, closing_total=6)
    result = with_market(row, quote, True)
    assert result == with_market(row, dict(quote, away_score=6, home_score=0), True)
    assert result['rotation']['home']['market_strength'] > 0
    assert result['rotation']['away']['market_strength'] < 0
    assert 'market_strength' not in original['home']
    assert with_market(row, dict(quote, away_ml=None), False) is None
    assert with_market(row, dict(quote, closing_total=None), True) is None
