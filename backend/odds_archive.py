"""Short-lived server outbox and idempotent, laptop-only odds archive."""
import base64
import json
import sqlite3
import time
import uuid
import zlib
from datetime import datetime

WINDOW = 7 * 86400
PAGE = 20


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS odds_stream (stream TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS odds_outbox (
            seq INTEGER PRIMARY KEY AUTOINCREMENT, observed REAL, feed TEXT,
            game_id INTEGER, start REAL, payload BLOB);
        CREATE INDEX IF NOT EXISTS odds_outbox_time ON odds_outbox(observed);
        CREATE TABLE IF NOT EXISTS odds_charges (
            usage_id INTEGER PRIMARY KEY, feed TEXT, bucket TEXT);
        CREATE TABLE IF NOT EXISTS odds_updates (
            day TEXT, feed TEXT, game_id INTEGER, fetched REAL, attempted REAL, failed INTEGER,
            PRIMARY KEY(day, feed, game_id));
    """)
    with db:
        db.execute('INSERT INTO odds_stream SELECT ? WHERE NOT EXISTS (SELECT 1 FROM odds_stream)',
                   (uuid.uuid4().hex,))
        prune(db)


def prune(db):
    db.execute('DELETE FROM odds_outbox WHERE observed < ?', (time.time() - WINDOW,))
    db.execute("DELETE FROM odds_updates WHERE day < date('now','-8 days')")


def enqueue(db, observed, feed, data, game=None):
    start = datetime.fromisoformat(game['startTimeUTC'].replace('Z', '+00:00')).timestamp() if game else None
    if start is not None and observed >= start:
        return
    blob = zlib.compress(json.dumps(data, separators=(',', ':')).encode(), 1)
    db.execute('INSERT INTO odds_outbox(observed,feed,game_id,start,payload) VALUES(?,?,?,?,?)',
               (observed, feed, game['id'] if game else None, start, blob))


def update(db, day, feed, gid, attempted, fetched=None, failed=False):
    db.execute('''INSERT INTO odds_updates VALUES(?,?,?,?,?,?)
        ON CONFLICT(day,feed,game_id) DO UPDATE SET
        fetched=coalesce(excluded.fetched,odds_updates.fetched),
        attempted=excluded.attempted,failed=excluded.failed''',
        (day, feed, gid, fetched, attempted, int(failed)))


def versions(db, day):
    result = {'date': day, 'moneylines': None, 'first-period': {}, 'props': {}}
    for feed, gid, fetched, attempted, failed in db.execute(
            'SELECT feed,game_id,fetched,attempted,failed FROM odds_updates WHERE day=?', (day,)):
        stamp = {'fetched': fetched, 'attempted': attempted, 'failed': bool(failed),
                 'stale': bool(failed or not fetched or attempted > fetched or time.time()-fetched >= (1800 if not gid else 3600))}
        if gid:
            result[feed][str(gid)] = stamp
        else:
            result[feed] = stamp
    return result


def export_page(db, stream, after):
    current = db.execute('SELECT stream FROM odds_stream').fetchone()[0]
    if stream != current:
        after = 0
    rows = db.execute('''SELECT seq, observed, feed, game_id, start, payload FROM odds_outbox
        WHERE seq>? AND observed>=? ORDER BY seq LIMIT ?''', (after, time.time()-WINDOW, PAGE+1)).fetchall()
    return {'stream': current, 'more': len(rows) > PAGE,
            'rows': [[*row[:-1], base64.b64encode(row[-1]).decode('ascii')] for row in rows[:PAGE]]}


def prepare_local(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS cursor (id INTEGER PRIMARY KEY, stream TEXT, seq INTEGER);
        CREATE TABLE IF NOT EXISTS observations (
            stream TEXT, seq INTEGER, observed REAL, feed TEXT, game_id INTEGER,
            start REAL, payload BLOB, PRIMARY KEY(stream,seq));
        CREATE INDEX IF NOT EXISTS archive_game ON observations(game_id,feed,observed);
        CREATE TABLE IF NOT EXISTS gaps (noticed REAL, previous TEXT, current TEXT, after_seq INTEGER);
        CREATE VIEW IF NOT EXISTS closing_prices AS
            SELECT * FROM observations a WHERE game_id IS NOT NULL AND observed < start
            AND observed=(SELECT max(observed) FROM observations b WHERE b.game_id=a.game_id
                AND b.feed=a.feed AND b.observed<b.start);
    """)


def import_page(db, page):
    stream, seq = db.execute('SELECT stream,seq FROM cursor WHERE id=1').fetchone() or ('', 0)
    changed = bool(stream and stream != page['stream'])
    previous = seq
    if changed:
        seq = 0
    with db:
        for idx, at, feed, gid, start, encoded in page['rows']:
            if idx <= seq:
                continue
            changed |= idx > seq + 1
            blob = base64.b64decode(encoded, validate=True)
            db.execute('INSERT OR IGNORE INTO observations VALUES(?,?,?,?,?,?,?)',
                       (page['stream'], idx, at, feed, gid, start, blob))
            seq = idx
        if changed:
            db.execute('INSERT INTO gaps VALUES(?,?,?,?)', (time.time(), stream, page['stream'], previous))
        db.execute('INSERT OR REPLACE INTO cursor VALUES(1,?,?)', (page['stream'], seq))
    return changed


async def sync(client, config, path):
    db = sqlite3.connect(path)
    try:
        prepare_local(db)
        gap = False
        for _ in range(100):  # Bound recovery work per collector invocation.
            stream, seq = db.execute('SELECT stream,seq FROM cursor WHERE id=1').fetchone() or ('', 0)
            response = await client.get(config['site'] + '/api/admin/lineups/odds-export',
                                        params={'stream': stream, 'after': seq},
                                        headers={'Authorization': 'Bearer ' + config['token']})
            if response.status_code == 404:
                break  # Older server.
            response.raise_for_status()
            page = response.json()
            gap |= import_page(db, page)
            if not page['more']:
                break
        return gap
    finally:
        db.close()
