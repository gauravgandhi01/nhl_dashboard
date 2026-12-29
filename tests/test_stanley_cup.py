import asyncio
from types import SimpleNamespace

from backend.cache import Store
from backend.stanley_cup import StanleyCup


def test_cup_keeps_the_better_eligible_quote_per_team(tmp_path):
    async def scenario():
        store = Store(tmp_path / 'odds.sqlite3')
        service = StanleyCup(SimpleNamespace(store=store))

        def book(key, boston, toronto):
            return {'key': key, 'markets': [{'key': 'outrights', 'outcomes': [
                {'name': 'Boston Bruins', 'price': boston},
                {'name': 'Toronto Maple Leafs', 'price': toronto},
            ]}]}

        class Client:
            async def request(self, path, params, sport):
                assert path == '/odds/' and sport == 'icehockey_nhl_championship_winner'
                assert params['bookmakers'] == 'fanduel,pinnacle'
                return [{'bookmakers': [book('fanduel', 500, 600), book('pinnacle', 525, 575),
                                        book('betmgm', 900, 900)]}]

        service.client = Client()
        prices, _, status = await service.fetch_odds()
        assert status == 'fresh'
        assert (prices['bostonbruins']['odds'], prices['bostonbruins']['bookmaker']) == ('+525', 'pinnacle')
        assert (prices['torontomapleleafs']['odds'], prices['torontomapleleafs']['bookmaker']) == ('+600', 'fanduel')
        assert service.cached_odds()[0] == prices
        await store.close()

    asyncio.run(scenario())
