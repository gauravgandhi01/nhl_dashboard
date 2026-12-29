import asyncio

from backend.cache import Feed
from backend.service import Dashboard, scoring_summary


def game(state='LIVE'):
    return {'id': 2026020001, 'gameDate': '2026-12-19', 'gameState': state, 'gameScheduleState': 'OK',
            'awayTeam': {'id': 1, 'abbrev': 'BOS', 'score': 2},
            'homeTeam': {'id': 2, 'abbrev': 'BUF', 'score': 0},
            'periodDescriptor': {'number': 2, 'periodType': 'REG'},
            'clock': {'timeRemaining': '04:17', 'inIntermission': False}}


def test_scoring_summary_preserves_order_duplicates_and_unassisted_goals():
    goal = {'name': {'default': 'A. Player'}, 'playerId': 10, 'teamAbbrev': 'BOS',
            'assists': [{'name': {'default': 'R. Smith'}, 'playerId': 11},
                        {'playerId': 12}, {'name': {'default': 'J. Jones'}}]}
    data = {**game(), 'goals': [goal, {**goal, 'assists': []},
                                {**goal, 'periodDescriptor': {'periodType': 'SO'}},
                                {**goal, 'teamAbbrev': 'CAR'}, None]}
    assert scoring_summary(data) == [
        {'team': 'BOS', 'scorer': 'A. Player', 'scorer_id': 10,
         'assists': ['R. Smith', 'J. Jones'], 'assist_ids': [11, None]},
        {'team': 'BOS', 'scorer': 'A. Player', 'scorer_id': 10, 'assists': [], 'assist_ids': []}]
    assert scoring_summary(game()) is None
    assert scoring_summary({**game(), 'goals': [{**goal, 'assists': None}]})[0]['assists'] is None


def test_lightweight_scores_only_read_nhl_and_stop_after_official(monkeypatch):
    monkeypatch.setattr('backend.service.today_et', lambda: '2026-12-19')

    class Fake:
        games = [{**game('CRIT'), 'goals': [{'teamAbbrev': 'BOS', 'period': n} for n in (1, 2)]}]
        stale = False

        async def nhl(self, path, ttl):
            assert path == 'score/2026-12-19' and ttl < 20
            return Feed({'games': self.games}, 'NHL', path, stale=self.stale)

    async def scenario():
        p = Fake()
        service = Dashboard(p)
        current = await service.scores('2026-12-19')
        assert current['score_refresh_seconds'] == 20
        info = current['games'][0]
        assert info['period'] == 2 and info['clock']['timeRemaining'] == '04:17'
        assert info['away']['score'] == 2 and info['home']['score'] == 0
        assert info['first_period_result'] == {'away': 1, 'home': 0}
        for state in ('PRE', 'FUT', 'FINAL'):
            p.games = [game(state)]
            assert (await service.scores('2026-12-19'))['score_refresh_seconds'] == 60
        p.stale = True
        p.games = [game('OFF'), {**game('FUT'), 'gameScheduleState': 'PPD'}]
        done = await service.scores('2026-12-19')
        assert done['score_refresh_seconds'] is None and done['scores_stale']
        p.games = None
        assert (await service.scores('2026-12-19'))['error']

    asyncio.run(scenario())
