"""Small, bounded observations from the existing pregame odds refresh."""
import json
import zlib
from datetime import datetime

from .odds_config import REMOVED_BOOKMAKERS, bookmaker_fees, movement_bookmakers
from .odds_fees import effective_american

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


def meets_minimum(price, effective, minimum):
    # The effective price can carry floating-point noise after the decimal conversion.
    return minimum is None or (price >= minimum and round(effective or price, 6) >= minimum)


def price_frame(players, fetched, allowed=None, *, minimum=None, include_liquidity=False):
    """Keep quote metadata off archived frames so time and size never create price moves."""
    def pack(q):
        fields = [q['bookmaker'], q['side'], q['price'], round(q.get('effective_price') or q['price'], 6),
                  stale_at_capture(q, fetched)]
        if include_liquidity and q['bookmaker'] == 'novig':
            fields.extend([q.get('bet_limit'), q.get('updated_at')])
        return fields

    result = {}
    for pid, player in players.items():
        markets = {}
        for family, lines in player['markets'].items():
            if family == 'first_goal':
                continue
            entries = []
            for line in lines:
                quotes = sorted(pack(q) for q in line['quotes']
                                if q['bookmaker'] not in REMOVED_BOOKMAKERS
                                and (allowed is None or q['bookmaker'] in allowed)
                                and meets_minimum(q['price'], q.get('effective_price'), minimum))
                if quotes:
                    entries.append([line['market'], line['point'], quotes])
            if entries:
                markets[family] = sorted(entries)
        if markets:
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
    frame = price_frame(players, row[1], movement_bookmakers())
    if not frame:
        return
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


def history(db, game_id, version, *, minimum=None):
    tracked = movement_bookmakers()
    fees = bookmaker_fees()

    def visible_prices(blob):
        prices = {}
        for pid, markets in json.loads(zlib.decompress(blob)).items():
            for family, lines in markets.items():
                for market, point, quotes in lines:
                    for q in quotes:
                        if q[0] == 'novig':
                            q[3] = round(effective_american(q[0], q[2], fees), 6)
                    visible = [q for q in quotes if q[0] in tracked and meets_minimum(q[2], q[3], minimum)]
                    if visible:
                        prices.setdefault(pid, {}).setdefault(family, []).append([market, point, visible])
        return prices

    return [{'at': fetched, 'prices': prices}
            for fetched, blob in db.execute('''SELECT fetched,prices FROM player_prop_history
                WHERE game_id=? AND version=? ORDER BY fetched''', (game_id, version))
            if (prices := visible_prices(blob))]
