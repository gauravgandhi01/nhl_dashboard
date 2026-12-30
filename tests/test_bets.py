import asyncio

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from backend.bet_api import Ledger, enabled
from backend.bets import parse_csv, parse_legs, summary, breakdown
from backend.bet_context import Context
from backend.bet_live import live_board, progress
from backend.cache import Feed

HEADER = 'D,Pick,Odds,Risk,Wins,R,Net,Book,League,Type\n'
OLD = '12/31,AAA ML,-105,$1,$1,L,-$1,Book,NFL,ML\n'
LINE = '10/4,MIN/SJ 1P o1.5,-110,$110,$100,W,$100,Book,NHL,Total\n'
PROP = '10/4,Smith o2.5 SOG,+110,$100,$110,,,Book,NHL,Player Prop\n'


def raw(*rows):
    return (HEADER + OLD + OLD.replace('12/31','1/1') + ''.join(rows)).encode()


def setup_context():
    c = Context()
    for i in range(1, 5):
        c.games[i] = dict(id=i, date=f'2026-10-0{i}', away='SJS', home='MIN', first=i, state='OFF')
        c.appearances[i] = {10: 'SJS', 11: 'MIN'}
    c.names = {10: ('A Smith', 'Smith'), 11: ('B Smith', 'Smith')}
    c.index('2026-12-01')
    return c


def test_accounting_and_selection():
    c = setup_context()
    rows = c.join(parse_csv(raw(LINE, LINE, PROP, LINE.replace('$110', '$0'),
        LINE.replace('W,$100', 'P,$0'), LINE.replace('W,$100', 'CO,-$5'),
        LINE.replace('10/4', '9/20'), LINE.replace('NHL', 'NFL'),
        LINE.replace('10/4', '12/31'), LINE.replace('10/4', '1/1'))), {})
    assert len(rows) == len({t['id'] for t in rows}) == 8
    assert rows[-1]['date'] == '2027-01-01'
    s = summary(rows)
    assert (s['net'], s['profit'], s['exposure'], s['cashouts'], s['pushes']) == (49500, 39500, 10000, 1, 1)
    assert s['roi'] == 395/660 and s['hit'] == 1 and s['selections'] == 4
    comp = c.comparison(rows, '2026-10-04')
    assert comp['selected'] == [1, 1] and comp['passed'] == [2, 3]
    assert not rows[2]['legs'][0].get('pid')
    assert breakdown(rows, 'Player') == []


def test_shared_lines_and_specials():
    picks = parse_legs('Smith o1.5, Stone & DeBrincat o2.5 Pts', 'Parlay')
    assert [(p['name'], p['line']) for p in picks] == [('Smith', 1.5), ('Stone', 2.5), ('DeBrincat', 2.5)]
    assert all(l['market'] == '1P total' for l in parse_legs('MIN/SJ, DET/BOS & TB NJ 1P o2.5', 'Round Robin'))
    assert parse_legs('7th Goal - Smith', 'Player Prop')[0]['line'] == 7
    assert parse_legs('Smith & Eriksson Ek ATG', 'Parlay')[1]['name'] == 'Eriksson Ek'
    assert parse_legs('unusual prop', 'Game Prop')[0]['market'] == 'Other'


def test_mappings_survive_grades_deletions_and_atomic_rollback(tmp_path):
    path = tmp_path/'private.sqlite3'
    s = Ledger(None, path=path)
    s.ctx = setup_context()
    s.replace(raw(PROP, LINE), 'CSV', 100)
    s.join()
    uid = s.rows[0]['legs'][0]['id']
    with pytest.raises(HTTPException):
        s.save([uid, 'missing'], 11, None)
    assert not s.db.execute('select * from mappings').fetchall()
    s.save([uid], 10, None)
    asyncio.run(s.close())
    s = Ledger(None, path=path)
    s.ctx = setup_context()
    s.replace(raw(PROP.replace(',,,', ',W,$110,')), 'CSV', 101)
    s.join()
    assert s.rows[0]['legs'][0]['player'] == 'A Smith' and len(s.rows) == 1
    with pytest.raises(ValueError):
        s.replace(b'bad sheet', 'CSV', 102)
    assert s.updated == 101
    asyncio.run(s.close())


def test_csv_fallback_freshness(tmp_path, monkeypatch):
    path = tmp_path/'input.csv'
    path.write_bytes(raw(LINE))
    monkeypatch.setenv('NHL_BETS_SHEET_URL', '')
    monkeypatch.setenv('NHL_BETS_CSV', str(path))
    s = Ledger(None, path=tmp_path/'private.db')
    asyncio.run(s.sync())
    assert len(s.raw) == 1
    s.replace(raw(LINE, PROP), 'Google Sheet', path.stat().st_mtime + 100)
    asyncio.run(s.sync())
    assert s.source == 'Google Sheet' and len(s.raw) == 2
    asyncio.run(s.close())


def test_stale_csv_prefix_cannot_hide_open_wagers_on_one_refresh(tmp_path, monkeypatch):
    path = tmp_path/'input.csv'
    monkeypatch.setenv('NHL_BETS_SHEET_URL', '')
    monkeypatch.setenv('NHL_BETS_CSV', str(path))
    db = tmp_path/'private.db'
    s = Ledger(None, path=db)
    s.replace(raw(LINE, PROP), 'Google Sheet', 100)
    path.write_bytes(raw(LINE))
    asyncio.run(s.sync())
    assert s.warning and s.updated == 100 and [t['result'] for t in s.raw] == ['W', '']
    asyncio.run(s.close())
    s = Ledger(None, path=db)
    assert [t['result'] for t in s.raw] == ['W', '']
    asyncio.run(s.sync())
    path.write_bytes(raw(LINE, PROP.replace(',,,', ',W,$110,')))
    asyncio.run(s.sync())
    assert not s.warning and [t['result'] for t in s.raw] == ['W', 'W']
    asyncio.run(s.close())


def test_removing_last_open_wager_requires_two_matching_imports(tmp_path):
    s = Ledger(None, path=tmp_path/'private.db')
    for stamp, rows in enumerate([(LINE, PROP), (LINE,), (LINE, PROP), (LINE,), (LINE,)], 1):
        s.replace(raw(*rows), 'Google Sheet', stamp)
        assert len(s.raw) == (1 if stamp == 5 else 2)
    asyncio.run(s.close())


def test_local_gate(monkeypatch):
    def request(host='localhost', ip='127.0.0.1', headers=()):
        return Request(dict(type='http', method='GET', path='/api/bets', scheme='http', query_string=b'',
                            headers=[(b'host',host.encode()), *headers], client=(ip, 8080)))
    monkeypatch.delenv('RENDER', raising=False)
    monkeypatch.setenv('NHL_BETS_LOCAL', '1')
    assert enabled(request())
    assert not enabled(request(ip='192.0.2.1'))
    assert not enabled(request('example.org'))
    assert not enabled(request(headers=[(b'origin', b'https://example.org')]))
    monkeypatch.setenv('RENDER', 'true')
    assert not enabled(request())


def test_pregame_features_exclude_current_game():
    c = Context()
    c.names[10] = ('A Smith', 'Smith')
    for i in range(1, 12):
        day = f'2026-10-{i:02}'
        c.games[i] = dict(id=i, date=day, away='MIN', home='SJS', state='OFF')
        c.appearances[i] = {10:'MIN'}
        c.logs[10][i] = dict(gameDate=day, shots=99 if i == 11 else i)
    c.index('2026-12-01')
    leg = c.join(parse_csv(raw(PROP.replace('10/4','10/11'))), {})[0]['legs'][0]
    assert (leg['last5'],leg['last10'],leg['actual']) == (8,5.5,99)
    assert leg['venue'] == 'Away' and leg['rest'] == 'Back-to-back'


def game():
    return dict(id=4, gameDate='2026-10-04', gameState='LIVE', period=2,
                homeTeam=dict(abbrev='MIN', id=1, score=1), awayTeam=dict(abbrev='SJS', id=2, score=1),
                goals=[dict(teamAbbrev='MIN', playerId=10, period=1),
                       dict(teamAbbrev='SJS', playerId=11, period=2)])


def test_period_regulation_and_scorers():
    g = game()
    def read(text):
        leg = parse_legs(text, 'Total')[0]
        return progress(dict(leg, pid=10, team='MIN'), g, {})
    assert read('MIN/SJS 1P o1.5') == '1 / 2 · Short'
    assert read('Smith 1st Goal') == 'Scored'
    g.update(gameState='FINAL', period=5, periodDescriptor=dict(number=5, periodType='SO'))
    g['homeTeam']['score'] = 2
    assert read('MIN ML (REG)') == 'Tied after regulation'
    assert read('MIN ML') == 'Leading by 1'
    assert read('Smith OTGWG') == 'Awaiting grade'
    g['gameScheduleState'] = 'PPD'
    assert read('MIN ML') == 'Postponed / canceled'


def test_live_deduplicates_reads_and_updates_corrected_stats():
    c = setup_context()
    rows = c.join(parse_csv(raw(PROP, PROP, LINE)), {})
    for t in rows[:2]:
        t['legs'][0].update(issue=None, game=c.games[4], pid=10)
    class Provider:
        shots = 3
        calls = []
        async def nhl(self, url, ttl):
            self.calls.append(url)
            if url.startswith('score/'):
                return Feed({'games':[game()]}, 'NHL', url)
            stats = {'homeTeam':{'forwards':[{'playerId':10,'sog':self.shots}]}}
            return Feed(dict(game(), playerByGameStats=stats), 'NHL', url)
    p = Provider()
    board = asyncio.run(live_board(p, rows))
    assert len(p.calls)==2 and board['seconds']==20 and len(board['updates'])==2
    assert all('Reached' in s for s in board['updates'].values())
    p.shots=2
    assert all('Needs 1' in s for s in asyncio.run(live_board(p, rows))['updates'].values())
    assert all(t['net'] is None for t in rows[:2])


def test_correct_team_without_rewriting_sheet_and_comparable_prices(tmp_path):
    s = Ledger(None, path=tmp_path/'private.db')
    s.ctx = setup_context()
    s.ctx.prices.update({(4, 'betonlineag'): -125, (1, 'betonlineag'): -120})
    s.replace(raw(LINE.replace('MIN/SJ 1P o1.5', 'DET ML').replace('Total', 'ML'), LINE), 'CSV', 101)
    s.join()
    leg = s.rows[0]['legs'][0]
    assert leg['issue'] == 'Check matchup'
    s.save([leg['id']], None, 4, 'MIN')
    assert s.rows[0]['legs'][0]['team'] == 'MIN' and s.rows[0]['pick'] == 'DET ML'
    sim = s.ctx.comparison(s.rows, '2026-10-04')['simulated']
    assert sim['selected']['roi'] == pytest.approx(.8) and sim['passed']['roi'] == -1
    assert sim['passed']['n'] == 1
    asyncio.run(s.close())


def test_schedule_state_and_roster_for_midnight_game():
    c = Context()
    c.names[10] = ('A Smith', 'Smith')
    c.rosters['MIN'].add(10)
    c.add_game(game())
    c.index('2026-10-05')
    assert c.join(parse_csv(raw(PROP)), {})[0]['legs'][0]['pid'] == 10


def test_live_stats_unavailable_stay_unknown():
    g = game()
    leg = dict(parse_legs('Smith o2.5 SOG', 'Player Prop')[0], pid=10)
    assert progress(leg, g, {}) == 'Player stats pending'
    assert progress(leg, g, {10: {'sog': 0}}) == '0 / 3 · Needs 3'
    assert progress(leg, None, {}) == 'Score unavailable'


def test_review_resolutions_preserve_grades_survive_refresh_and_undo(tmp_path):
    path = tmp_path/'ledger.db'
    parlay = '10/4,Missing & A Smith ATG,800,$10,$80,W,$20,Test,NHL,Parlay\n'
    standalone = '10/4,Unusual shots prop,-120,$12,$10,W,$10,Test,NHL,Game Prop\n'
    sheet = raw(parlay, standalone)
    s = Ledger(None, path=path)
    s.ctx = setup_context()
    s.replace(sheet, 'CSV', 101)
    s.join()
    before = summary(s.rows)
    leg, prop = [t['legs'][0]['id'] for t in s.rows]
    with pytest.raises(HTTPException):
        s.save([leg, prop], None, None, resolution='void')
    assert not s.db.execute('SELECT * FROM mappings').fetchall()
    s.save([leg], None, None, resolution='void')
    s.save([prop], None, None, resolution='standalone')
    asyncio.run(s.close())
    s = Ledger(None, path=path)
    s.ctx = setup_context()
    s.replace(sheet, 'CSV', 102)
    s.join()
    assert summary(s.rows) == before
    assert not any(l.get('issue') for t in s.rows for l in t['legs'])
    assert s.rows[0]['legs'][0]['resolution'] == 'void'
    assert s.rows[0]['legs'][1]['player'] == 'A Smith'
    assert s.rows[1]['legs'][0]['resolution'] == 'standalone'
    assert s.rows[1]['dims']['Market'] == ['Game Prop'] and 'Team' not in s.rows[1]['dims']
    assert not any('resolution' in l for t in s.raw for l in t['legs'])
    with s.db:
        s.db.execute('DELETE FROM mappings WHERE leg IN (?,?)', (leg, prop))
    s.join()
    assert all(t['legs'][0].get('issue') for t in s.rows)
    assert summary(s.rows) == before
    asyncio.run(s.close())


def test_live_defensemen_resolve_from_roster_before_game_logs(tmp_path):
    import json
    import sqlite3
    from backend.bet_context import load_context

    path = tmp_path/'cache.db'
    slate = dict(game(), gameType=2, season=20262027)
    roster = {'defensemen': [{'id': 123, 'firstName': {'default': 'A'}, 'lastName': {'default': 'Smith'}}]}
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE responses(url TEXT, body TEXT, fetched REAL)')
        db.executemany('INSERT INTO responses VALUES(?,?,1)', [
            ('https://test/score/2026-10-04', json.dumps({'games':[slate]})),
            ('https://test/roster/MIN/current', json.dumps(roster)),
        ])
    ctx = load_context(path, None, '2026-10-04')
    leg = ctx.join(parse_csv(raw(PROP)), {})[0]['legs'][0]
    assert (leg['pid'], leg['team'], leg['game']['id']) == (123, 'MIN', 4)


def test_recent_box_requests_are_limited_to_missing_prop_appearances():
    c = setup_context()
    c.rosters['MIN'].add(11)
    c.appearances[4].pop(11)
    tickets = parse_csv(raw(PROP, PROP, LINE))
    assert list(c.missing_boxes(tickets, '2026-10-05')) == [4]
    assert not list(c.missing_boxes(tickets, '2026-10-06'))
    assert not list(c.missing_boxes(parse_csv(raw(LINE)), '2026-10-04'))
    c.appearances[4][11] = 'MIN'
    assert not list(c.missing_boxes(tickets, '2026-10-04'))


@pytest.mark.parametrize('position', ['forwards', 'defense'])
def test_final_before_logs_keeps_confirmed_players_only(tmp_path, position):
    import json
    import sqlite3
    from backend.bet_context import load_context

    path = tmp_path/'cache.db'
    final = dict(game(), gameType=2, season=20262027, gameState='OFF')
    roster = {'forwards': [{'id': i, 'firstName': {'default': name}, 'lastName': {'default': 'Smith'}}
                           for i, name in [(10, 'A'), (11, 'B')]]}
    stats = {'homeTeam': {position: [{'playerId': 10, 'toi': '12:33'}, {'playerId': 11, 'toi': '00:00'}]}}
    box = dict(game(), playerByGameStats=stats)
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE responses(url TEXT, body TEXT, fetched REAL)')
        db.executemany('INSERT INTO responses VALUES(?,?,1)', [
            ('https://test/score/2026-10-04', json.dumps({'games':[final]})),
            ('https://test/roster/MIN/current', json.dumps(roster)),
            ('https://test/gamecenter/4/boxscore', json.dumps(box)),
        ])
    ctx = load_context(path, None, '2026-10-05')
    original = parse_csv(raw(PROP, PROP.replace(',,,', ',W,$110,')))
    rows = ctx.join(original, {})
    assert [t['legs'][0]['pid'] for t in rows] == [10, 10]
    assert all(t['legs'][0]['actual'] is None for t in rows)
    assert [t['result'] for t in rows] == ['', 'W']
    assert ctx.appearances[4] == {10: 'MIN'}
    with sqlite3.connect(path) as db:
        db.execute("UPDATE responses SET body=? WHERE url LIKE '%boxscore'",
                   (json.dumps(dict(box, gameDate='2026-10-03')),))
    assert not load_context(path, None, '2026-10-05').appearances[4]


def test_source_snapshot_retires_when_export_catches_up(tmp_path):
    import json
    s = Ledger(None, path=tmp_path/'ledger.db')
    s.ctx = setup_context()
    old = LINE.replace('10/4','10/3')
    s.replace(raw(old), 'Google Sheet', 100)
    with s.db:
        s.db.execute('INSERT INTO supplemental VALUES(1,101,?)', (json.dumps(parse_csv(raw(PROP))),))
    s.join()
    assert s.view()['totals']['opened'] == 1 and s.supplemented_at
    s.replace(raw(old, PROP.replace(',,,', ',W,$110,')), 'Google Sheet', 102)
    s.join()
    assert not s.supplemented_at and len(s.rows) == 2 and s.view()['totals']['opened'] == 0
    assert not s.db.execute('SELECT * FROM supplemental').fetchall()
    asyncio.run(s.close())
