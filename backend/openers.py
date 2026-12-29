"""First posted sharp moneylines, fetched once on explicit request."""
import json
from datetime import datetime

import httpx
from fastapi import HTTPException

from .odds_config import movement_bookmakers
from .puckapi import BASE, api_key


def initialize(db):
    db.execute('''CREATE TABLE IF NOT EXISTS moneyline_openers (
        game_id INTEGER PRIMARY KEY, date TEXT, body TEXT)''')


def first_posted(data, game_id, day):
    if str(data['game_id']) != str(game_id) or data['game_date'] != day:
        raise ValueError('Game mismatch')
    start = datetime.fromisoformat(data['starts_at'].replace('Z', '+00:00'))
    tracked = movement_bookmakers()
    result = {}
    for row in data['odds']:
        key = row.get('bookmaker')
        # PuckAPI's "opening" is a morning snapshot, not the first posted line.
        if key not in tracked or row.get('snapshotType') != 'first' or not row.get('is_pregame'):
            continue
        away, home = row.get('mlAway'), row.get('mlHome')
        if not all(isinstance(v, int) and abs(v) >= 100 for v in (away, home)):
            continue
        at = datetime.fromisoformat(row['capturedAt'].replace('Z', '+00:00'))
        if at < start:
            result[key] = dict(away=away, home=home, at=at.isoformat())
    return result


def store_openers(db, data, game_id, day):
    prices = first_posted(data, game_id, day)
    with db:
        db.execute('INSERT OR IGNORE INTO moneyline_openers VALUES (?,?,?)',
                   (game_id, day, json.dumps(prices)))


async def load_openers(puck, game_id):
    async with puck.lock:
        db = puck.db
        if db.execute('SELECT 1 FROM moneyline_openers WHERE game_id=?', (game_id,)).fetchone():
            return
        game = db.execute('''SELECT date FROM moneyline_movement WHERE game_id=?
            AND away IS NOT NULL AND home IS NOT NULL ORDER BY last_at DESC LIMIT 1''',
            (game_id,)).fetchone()
        if not game:
            raise HTTPException(404, 'No saved moneylines for this game.')
        key = api_key()
        if not key:
            raise HTTPException(403, 'PuckAPI lookups are disabled.')
        try:
            response = await puck.client.post(BASE + 'get_odds', json={'game_id': str(game_id)},
                                              headers={'x-api-key': key}, follow_redirects=False)
            response.raise_for_status()
            store_openers(db, response.json()['data'], game_id, game[0])
        except (httpx.HTTPError, ValueError, TypeError, AttributeError, KeyError):
            raise HTTPException(502, 'The opening prices could not be verified.') from None
