"""Shared PuckAPI configuration. Credentials never enter requests to other providers."""
import asyncio
import json
import os
from pathlib import Path

import httpx
from fastapi import HTTPException

from .providers import TEAM_NAMES

MAX_LOOKUPS = 12
ROOT = Path(__file__).resolve().parents[1]
BASE = 'https://mcp.puckapi.com/v1/'


def api_key():
    key = os.getenv('PUCKAPI_API_KEY')
    if not key:
        try:
            key = (ROOT / 'config' / 'key.txt').read_text()
        except OSError:
            return ''
    return key.strip()


def market_report(db, season):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='period_market'").fetchone():
        return None
    row = db.execute('SELECT report FROM period_market WHERE season=?', (season,)).fetchone()
    return json.loads(row[0]) if row else None


class PuckMarkets:
    """On-demand, credit-limited shift reports."""

    def __init__(self, store):
        self.db = store.db
        self.client = store.client
        self.lock = asyncio.Lock()
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS puck_deployment(
                team TEXT, cutoff TEXT, body TEXT, PRIMARY KEY(team, cutoff));
            CREATE TABLE IF NOT EXISTS puck_lookups(month TEXT PRIMARY KEY, calls INTEGER);
        """)

    async def deployment(self, team, cutoff, today, enabled, load=False):
        if team not in TEAM_NAMES:
            raise HTTPException(404, 'Unknown team')
        cutoff = min(today, cutoff)
        month = today[:7]
        async with self.lock:
            row = self.db.execute('SELECT body FROM puck_deployment WHERE team=? AND cutoff=?',
                                  (team, cutoff)).fetchone()
            report = json.loads(row[0]) if row else None
            key = api_key()
            if load and report is None:
                if not key or not enabled:
                    raise HTTPException(403, 'PuckAPI lookups are disabled.')
                # Reserve before sending. Even a timed-out request may have consumed credits.
                with self.db:
                    reserved = self.db.execute("""
                        INSERT INTO puck_lookups VALUES (?,1) ON CONFLICT(month)
                        DO UPDATE SET calls=calls+1 WHERE calls < ?""", (month, MAX_LOOKUPS))
                    if not reserved.rowcount:
                        raise HTTPException(429, 'Monthly deployment lookup limit reached.')
                try:
                    response = await self.client.post(BASE + 'get_lines',
                        json={'team': team, 'games': 5, 'before': cutoff},
                        headers={'x-api-key': key}, follow_redirects=False)
                    response.raise_for_status()
                    report = response.json()['data']
                    if report['team'] != team or not report['games'] or any(
                            game['game_date'] >= cutoff for game in report['games']):
                        raise ValueError('Missing or invalid deployment')
                except (httpx.HTTPError, KeyError, ValueError, TypeError):
                    raise HTTPException(502, 'No verified shift report returned for this team and date.') from None
                with self.db:
                    self.db.execute('INSERT OR REPLACE INTO puck_deployment VALUES (?,?,?)',
                                    (team, cutoff, json.dumps(report)))
            usage = self.db.execute('SELECT calls FROM puck_lookups WHERE month=?', (month,)).fetchone()
            return dict(cutoff=cutoff, enabled=bool(key and enabled), report=report,
                        remaining=MAX_LOOKUPS - (usage[0] if usage else 0))
