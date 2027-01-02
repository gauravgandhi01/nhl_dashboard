import asyncio
import json
import sqlite3
from types import SimpleNamespace
from datetime import datetime, timezone

import pytest

from backend import prop_suggestions as suggestions
from backend.cache import Feed
from backend.props_research import board

DAY = '2026-12-30'
STAMP = DAY + 'T20:00:00Z'
NOW = datetime.fromisoformat(STAMP.replace('Z', '+00:00')).timestamp()
START = DAY + 'T23:00:00Z'
GID = 2026020610


def player():
    quotes = [dict(bookmaker=book, book=book, side=side, price=-110, effective_price=-110, updated_at=STAMP)
              for book in ('a', 'b', 'c') for side in ('over', 'under')]
    return dict(id=1, team='TOR', name='Skater', markets={'shots': [
        dict(point=2.5, alternate=False, quotes=quotes + [
            dict(bookmaker='d', book='d', side='over', price=120, effective_price=110, updated_at=STAMP),
            dict(bookmaker='e', book='e', side='over', price=130, effective_price=105, updated_at=STAMP)])]})


def logs(shots=4):
    return [dict(gameDate='2026-12-29', gameId=2026020100 + i, shots=shots, toi='18:00') for i in range(25)]


def evaluate(rows=None, rank=3, side='over', skater=None):
    group = suggestions.prices(skater or player(), NOW)['shots', 2.5]
    return suggestions.evaluate(rows or logs(), 'shots', 2.5, side, group, dict(rank=rank, eligible=32))


def test_selection_balances_form_sample_usage_price_and_direction():
    pick = evaluate()
    assert pick['books'] == 3 and pick['fair'] == .5
    assert pick['quote']['bookmaker'] == 'd' and pick['threshold'] == pytest.approx(1/2.1)
    assert evaluate(rank=19) is None
    assert evaluate(logs()[:19]) is None
    assert evaluate(logs(0)[:7] + logs()) is None
    assert evaluate(logs()[:10] + logs(0)) is None
    assert evaluate([dict(r, toi='14:00') for r in logs()[:5]] + logs()) is None
    assert evaluate([dict(r, toi='11:00') for r in logs()]) is None
    assert evaluate([dict(r, toi='19:00') for r in logs()[:5]] + logs()[5:])['edge'] > pick['edge']
    assert evaluate(logs(0), rank=31, side='under') is None  # -110 fails the price gate
    skater = player()
    for q in skater['markets']['shots'][0]['quotes']:
        q['side'] = 'over' if q['side'] == 'under' else 'under'
    assert evaluate(logs(0), rank=31, side='under', skater=skater)
    assert evaluate(logs(0), rank=1, side='under', skater=skater) is None


def test_no_stale_or_zero_size_quotes_no_synthetic_pairs_or_integer_lines():
    skater = player()
    lines = skater['markets']['shots']
    quotes = lines[0]['quotes']
    quotes[-1]['bet_limit'] = 0
    quotes[-2]['updated_at'] = DAY + 'T19:00:00Z'
    assert not evaluate(skater=skater)
    lines.append(dict(point=2.5, alternate=True, quotes=[quotes.pop(1)]))
    lines.append(dict(point=2, alternate=True, quotes=quotes))
    groups = suggestions.prices(skater, NOW)
    assert list(groups) == [('shots', 2.5)]
    assert len(groups['shots', 2.5]['pairs']) == 2
    assert not suggestions.prices(skater, NOW + 3600)['shots', 2.5]['over']


def test_margin_cap_applies_to_pairs_only_and_allows_an_independent_alternate():
    skater = player()
    lines = skater['markets']['shots']
    quotes = lines[0]['quotes']

    def group():
        return suggestions.prices(skater, NOW)['shots', 2.5]

    for q in quotes[:2]:
        q.update(price=-150, effective_price=-150)
    assert group()['pairs']['a'] == pytest.approx(.5)  # 120% qualifies
    assert evaluate(skater=skater)['version'] == 4
    quotes[0].update(price=-151, effective_price=-151)
    assert set(group()['pairs']) == {'b', 'c'}
    assert evaluate(skater=skater) is None
    quotes[0].update(price=-390, effective_price=-398)
    quotes[1].update(price=-335, effective_price=-342)
    assert quotes[0] in group()['over'] and quotes[1] in group()['under']
    assert 'a' not in group()['pairs']
    lines.append(dict(point=2.5, alternate=True, quotes=[
        dict(q, price=-110, effective_price=-110) for q in quotes[:2]]))
    for _ in range(2):
        assert group()['pairs']['a'] == pytest.approx(.5)
        assert evaluate(skater=skater)['books'] == 3
        lines.reverse()


def test_suggestion_pairs_use_the_board_cutoff_even_on_the_opposite_side():
    skater = player()
    over, under = skater['markets']['shots'][0]['quotes'][:2]
    over.update(price=1200, effective_price=1200)
    for raw, net, eligible in [(-1500, -1500, True), (-1501, -1500, False), (-1450, -1510, False)]:
        under.update(price=raw, effective_price=net)
        group = suggestions.prices(skater, NOW)['shots', 2.5]
        assert ('a' in group['pairs']) is eligible
        assert over in group['over']


def test_equivalent_goals_pair_counts_once_with_anytime_priority_and_fallback():
    def line(point, sides, prices):
        return [dict(point=point, quotes=[dict(bookmaker='a', updated_at=STAMP, price=p, side=s)
                                         for s, p in zip(sides, prices)])]

    anytime = line(None, ['yes', 'no'], [150, -200])
    goals = line(.5, ['over', 'under'], [-110, -110])
    for markets in [dict(anytime=anytime, goals=goals), dict(goals=goals, anytime=anytime)]:
        assert suggestions.prices(dict(markets=markets), NOW)['goals', .5]['pairs'] == {'a': pytest.approx(.375)}
    anytime[0]['quotes'][0]['price'] = -200
    assert suggestions.prices(dict(markets=markets), NOW)['goals', .5]['pairs'] == {'a': .5}


def box():
    return dict(id=GID, gameState='OFF', homeTeam={'abbrev': 'TOR'}, awayTeam={'abbrev': 'MTL'},
                playerByGameStats={'homeTeam': {'forwards': [dict(playerId=1, sog=3, toi='20:04')]}})


def test_only_final_verified_stats_count():
    pick = dict(evaluate(), game_id=GID, player_id=1, team='TOR', home='TOR', away='MTL')
    assert suggestions.grade(pick, box()) == ('win', 3, pytest.approx(1.1))
    assert suggestions.grade(dict(pick, side='under'), box()) == ('loss', 3, -1)
    assert suggestions.grade(pick, dict(box(), gameState='LIVE')) is None
    assert suggestions.grade(pick, dict(box(), id=1)) is None
    assert suggestions.grade(pick, dict(box(), awayTeam={'abbrev': 'BOS'})) is None
    assert suggestions.grade(dict(pick, market='goals'), box()) is None
    data = box()
    roster = data['playerByGameStats']['homeTeam']
    roster['forwards'][0]['toi'] = '00:00'
    assert suggestions.grade(pick, data) == ('void', None, 0)
    roster['forwards'] = [{'playerId': 2}]
    assert suggestions.grade(pick, data) is None
    roster['forwards'] += [{'playerId': i} for i in range(3, 14)]
    roster['defense'] = [{'playerId': i} for i in range(14, 20)]
    assert suggestions.grade(pick, data) == ('void', None, 0)
    assert suggestions.grade(pick, dict(id=GID, gameScheduleState='PPD')) == ('void', None, 0)


def test_forward_only_board_persists_across_visits_and_grades_on_a_later_day(tmp_path, monkeypatch):
    monkeypatch.setattr('backend.props_research.today_et', lambda: DAY)
    monkeypatch.setattr(suggestions, 'today_et', lambda: DAY)
    monkeypatch.setattr('time.time', lambda: NOW)
    db = sqlite3.connect(tmp_path / 'picks.db')
    calls = []

    async def cached(*args):
        rows = logs() + [dict(logs()[0], gameId=GID, gameDate=DAY, shots=0)]
        return Feed({'gameLog': rows}, 'NHL', '', STAMP)

    async def stats(*args, **kwargs):
        assert kwargs['cache_only']
        return Feed([dict(teamId=i, gamesPlayed=1, gameId=GID-i, gameDate='2026-12-29',
                          shotsAgainstPerGame=42-i, goalsAgainst=3) for i in range(1,33)], 'NHL', '', STAMP)

    async def nhl(path, ttl):
        calls.append(path)
        return Feed(box(), 'NHL', '', STAMP)

    service = SimpleNamespace(p=SimpleNamespace(store=SimpleNamespace(
        db=db, last_good=cached, load_shot_attempts=lambda *args: {}), stats=stats, nhl=nhl))
    game = dict(game_id=GID, start=START, eligible=True, home_id=2, away_id=1, away='MTL', home='TOR',
                status='available', retrieved_at=STAMP, players={'1': player()})

    async def view(day):
        return dict(date=day, games={str(GID): dict(game)})

    service.view = view

    def report(day=DAY):
        return asyncio.run(board(service, day, suggested=True))['suggestions']

    assert not report('2026-12-29')['picks'] and not report('2026-12-31')['picks']
    game['status'] = 'stale'
    assert not report()['picks']
    game.update(status='available', start=STAMP)
    assert not report()['picks']
    game['start'] = START
    game['players']['1']['markets']['shots'][0]['point'] = 4.5
    empty = report()
    assert empty['scanned'] == 1 and not empty['picks']
    game['players']['1']['markets']['shots'][0]['point'] = 2.5
    first, = report()['picks']
    assert first['games'] == 25 and first['hits'] == 25
    assert first['current']['price'] == 120 and first['result'] is None
    game['players']['1']['markets']['shots'][0]['quotes'][-2]['price'] = 115
    again, = report()['picks']
    assert again['current']['price'] == 115 and again['quote']['price'] == 120
    assert calls == []
    monkeypatch.setattr('time.time', lambda: NOW + 86400)
    later, = report('2026-12-31')['picks']
    assert later['result'] == 'win' and later['units'] == pytest.approx(1.1)
    assert report()['picks'][0]['actual'] == 3
    assert calls == [f'gamecenter/{GID}/boxscore']

    # A busy slate can exceed three picks. Repeated scans and duplicate players still count once.
    others = [dict(first, game_id=GID+i, player_id=i) for i in range(1, 7)]
    for _ in range(2):
        suggestions.record(db, others, NOW)
    saved = [json.loads(row[0]) for row in db.execute('SELECT snapshot FROM prop_suggestions')]
    assert len(saved) == 6
    assert {p['player_id'] for p in saved} == set(range(1, 7))
    db.close()


def test_original_novig_price_recovered_without_replacing_decision():
    raw = dict(evaluate(), game_id=GID, player_id=1, team='TOR', home='TOR', away='MTL', version=1,
               estimate=.3922, quote=dict(bookmaker='novig', price=182, effective_price=182))
    pick = suggestions.saved_pick(json.dumps(raw))
    assert pick['quote']['price'] == 182 and round(pick['quote']['effective_price']) == 177
    assert pick['threshold'] == pytest.approx(.361476, abs=.00001)
    assert round(100*pick['edge'], 1) == 3.1
    assert suggestions.grade(pick, box()) == ('win', 3, pytest.approx(1.766437, abs=.00001))
    # Newer records retain the fee rate in effect when they were captured.
    raw.update(version=2)
    raw['quote']['effective_price'] = 171
    assert suggestions.saved_pick(json.dumps(raw))['quote']['effective_price'] == 171
