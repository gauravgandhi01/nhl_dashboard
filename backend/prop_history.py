"""Small, bounded observations from the existing pregame odds refresh."""
import json
import zlib
from datetime import datetime

# The current observation already lives in player_prop_odds.
MAX_ARCHIVED = 9


def encode_snapshot(snapshot):
    return zlib.compress(json.dumps(snapshot, separators=(',', ':')).encode())


def decode_snapshot(body):
    # New snapshots are blobs. Existing databases have plain JSON text.
    return json.loads(zlib.decompress(body) if isinstance(body, bytes) else body)


def initialize(db):
    db.execute('''CREATE TABLE IF NOT EXISTS player_prop_history (
        game_id INTEGER, version TEXT, fetched REAL, prices BLOB NOT NULL,
        PRIMARY KEY (game_id, version, fetched))''')


def stale_at_capture(quote, fetched):
    try:
        stamp = datetime.fromisoformat(quote['updated_at'].replace('Z', '+00:00'))
        return fetched - stamp.timestamp() >= 3600
    except (KeyError, ValueError, AttributeError):
        return True


def price_frame(players, fetched):
    """Drop names, metadata and changing timestamps. Keep book, line and source market."""
    result = {}
    for pid, player in players.items():
        markets = {}
        for family, lines in player['markets'].items():
            if family == 'first_goal':
                continue
            entries = []
            for line in lines:
                quotes = sorted([q['bookmaker'], q['side'], q['price'],
                                 round(q.get('effective_price') or q['price'], 6),
                                 stale_at_capture(q, fetched)] for q in line['quotes'])
                entries.append([line['market'], line['point'], quotes])
            markets[family] = sorted(entries)
        result[pid] = markets
    return result


def archive_previous(db, game_id, version):
    """Called inside the same transaction as a successful replacement, including on upgrade."""
    row = db.execute('SELECT body,fetched FROM player_prop_odds WHERE game_id=? AND version=?',
                     (game_id, version)).fetchone()
    if not row or not row[0] or not row[1]:
        return
    players = decode_snapshot(row[0]).get('players')
    if not players:
        return
    frame = price_frame(players, row[1])
    blob = zlib.compress(json.dumps(frame, sort_keys=True, separators=(',', ':')).encode())
    args = (game_id, version)
    latest = db.execute('''SELECT prices FROM player_prop_history WHERE game_id=? AND version=?
                           ORDER BY fetched DESC LIMIT 1''', args).fetchone()
    if latest and latest[0] == blob:
        return
    db.execute('INSERT OR IGNORE INTO player_prop_history VALUES(?,?,?,?)', (*args, row[1], blob))
    # Preserve the first observation plus the most recent changes.
    db.execute('''DELETE FROM player_prop_history WHERE game_id=? AND version=?
        AND fetched != (SELECT min(fetched) FROM player_prop_history WHERE game_id=? AND version=?)
        AND fetched NOT IN (SELECT fetched FROM player_prop_history WHERE game_id=? AND version=?
                            ORDER BY fetched DESC LIMIT ?)''', (*args, *args, *args, MAX_ARCHIVED - 1))


def history(db, game_id, version):
    return [{'at': fetched, 'prices': json.loads(zlib.decompress(blob))}
            for fetched, blob in db.execute('''SELECT fetched,prices FROM player_prop_history
                WHERE game_id=? AND version=? ORDER BY fetched''', (game_id, version))]
