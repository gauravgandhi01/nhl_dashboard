"""First-period prices. Credential-bearing requests never enter the HTTP cache."""
import asyncio
import json
import logging
import sqlite3
import time
from datetime import datetime, timezone

import httpx

from . import odds_archive
from .providers import TEAM_NAMES
from .stats import normalized_name
from .game_totals import best_at_line, paired_totals
from .odds_client import OddsError, odds_client, odds_configured
from .odds_config import REMOVED_BOOKMAKERS, configured_bookmakers, market_params, odds_scope
from .odds_policy import INACTIVE_SCHEDULE_STATES, refresh_due

BASE = 'https://api.the-odds-api.com/v4/sports/icehockey_nhl'
SOURCE = 'https://the-odds-api.com/liveapi/guides/v4/'
# Explicit historical bookmaker naming; no fuzzy joins across identities.
NAMES = {normalized_name(name): abbrev for abbrev, name in TEAM_NAMES.items()}
NAMES.update({normalized_name('Utah Hockey Club'): 'UTA', normalized_name('St. Louis Blues'): 'STL'})
HIDDEN_BOOKS = REMOVED_BOOKMAKERS | {'draftkings'}
FIRST_PERIOD_TTL = 3600


def event_game(event, games):
    try:
        start = datetime.fromisoformat(event['commence_time'].replace('Z', '+00:00'))
        candidates = [g for g in games
                      if NAMES.get(normalized_name(event['away_team'])) == g['awayTeam']['abbrev']
                      and NAMES.get(normalized_name(event['home_team'])) == g['homeTeam']['abbrev']
                      and abs((datetime.fromisoformat(g['startTimeUTC'].replace('Z', '+00:00')) - start).total_seconds()) <= 3600]
        return candidates[0] if len(candidates) == 1 else None
    except (KeyError, ValueError, TypeError):
        return None


def market_pairs(payload, allowed_books=None):
    return list(paired_totals(payload, 'totals_p1', allowed_books))


def market_price(payload, allowed_books=None):
    return closest_market(market_pairs(payload, allowed_books))


def closest_market(pairs):
    if not pairs:
        return None
    point = min((p['total'] for p in pairs), key=lambda t: (abs(t - 1.5), t))
    price = best_at_line([p for p in pairs if p['total'] == point])
    if price['over_bookmaker'] == price['under_bookmaker']:
        for field in ('bookmaker', 'name', 'updated_at'):
            price[field] = price['over_' + field]
    return price


def visible_pairs(pairs, books):
    return [p for p in pairs if p['bookmaker'] not in HIDDEN_BOOKS and (not books or p['bookmaker'] in books)]


class FirstPeriodOdds:
    def __init__(self, providers):
        self.p = providers
        self.research = None
        self.client = odds_client(providers.store)
        self.lock = asyncio.Lock()
        self.exhausted_until = 0
        self.p.store.db.execute('''CREATE TABLE IF NOT EXISTS first_period_odds (
            date TEXT PRIMARY KEY, body TEXT, fetched REAL, attempted REAL, error TEXT)''')
        self.p.store.db.commit()

    def _quotes(self, data, books):
        # Legacy caches kept just one book. Recover the last complete snapshot locally.
        quotes = data.get('quotes', {})
        for gid, price in data.get('prices', {}).items():
            saved = []
            if self.research:
                try:
                    saved = self.research.latest_prices(gid)
                except sqlite3.Error:
                    logging.exception('Could not read saved first-period quotes for %s', gid)
            quotes[gid] = visible_pairs(saved, books) or [price]
        return {gid: rows for gid, pairs in quotes.items() if (rows := visible_pairs(pairs, books))}

    def cached(self, date):
        row = self.p.store.db.execute('SELECT body,fetched,attempted,error FROM first_period_odds WHERE date=?', (date,)).fetchone()
        configured = odds_configured()
        data = json.loads(row[0]) if row and row[0] else {}
        quotes = self._quotes(data, configured_bookmakers())
        prices = {gid: closest_market(rows) for gid, rows in quotes.items()}
        data.pop('quotes', None)
        data['game_updates'] = odds_archive.versions(self.p.store.db, date)['first-period']
        fresh = bool(row and row[0] and time.time() - row[1] < FIRST_PERIOD_TTL)
        return {**data, 'prices': prices, 'date': date, 'configured': configured, 'source': SOURCE,
                'retrieved_at': datetime.fromtimestamp(row[1], timezone.utc).isoformat() if row and row[1] else None,
                'status': ('stale' if row[3] or not fresh else 'available') if row and row[0]
                          else 'not_configured' if not configured else 'unavailable' if row and row[3] else 'not_loaded',
                'error': row[3] if row else None}

    async def refresh(self, date, force=False, refresh_after=None, *, game_id=None, events=None):
        async with self.lock:
            cached = self.cached(date)
            if not cached['configured']:
                return cached
            row = self.p.store.db.execute('SELECT body,fetched,attempted,error FROM first_period_odds WHERE date=?', (date,)).fetchone()
            due_row = row
            if game_id is not None:
                due_row = self.p.store.db.execute('''SELECT fetched,fetched,attempted,failed FROM odds_updates
                    WHERE day=? AND feed='first-period' AND game_id=?''', (date, game_id)).fetchone()
            if not refresh_due(due_row, FIRST_PERIOD_TTL, force=force, refresh_after=refresh_after):
                return cached
            now = time.time()
            try:
                if now < self.exhausted_until:
                    raise ValueError('Odds quota exhausted; retry after the cooldown')
                schedule = await self.p.nhl(f'score/{date}', 600)
                if schedule.data is None or schedule.stale:
                    raise ValueError('Current NHL schedule unavailable; no odds requested')
                games = [g for g in schedule.data.get('games', [])
                         if g.get('gameState') in ['FUT', 'PRE'] and g.get('gameScheduleState') not in INACTIVE_SCHEDULE_STATES
                         and datetime.fromisoformat(g['startTimeUTC'].replace('Z', '+00:00')).timestamp() > now]
                if game_id is not None:
                    games = [g for g in games if g['id'] == game_id]
                valid = {str(g['id']) for g in schedule.data['games']
                         if g.get('gameScheduleState') not in INACTIVE_SCHEDULE_STATES}
                books = configured_bookmakers()
                previous = self._quotes(json.loads(row[0]), books) if row and row[0] else {}
                quotes = {gid: rows for gid, rows in previous.items() if gid in valid}
                by_id = {g['id']: g for g in games}
                updated = set()
                if games:
                    async def request(path, params=None):
                        try:
                            return await self.client.request(path, params)
                        finally:
                            self.exhausted_until = self.client.exhausted_until
                    if events is None:
                        events = await request('/events')
                    if not isinstance(events, list):
                        raise ValueError('Odds event response unavailable')
                    matched = {}
                    for e in events:
                        game = event_game(e, games)
                        if game:
                            matched.setdefault(game['id'], []).append(e)
                    for gid, events_for_game in matched.items():
                        if len(events_for_game) != 1:
                            continue
                        if time.time() < self.exhausted_until:
                            raise ValueError('Odds quota exhausted; retaining cached prices')
                        e = events_for_game[0]
                        if any(datetime.fromisoformat(stamp.replace('Z', '+00:00')).timestamp() <= time.time()
                               for stamp in (e['commence_time'], by_id[gid]['startTimeUTC'])):
                            continue
                        # IDs must be a plain provider identifier, never a path or query.
                        eid = e.get('id', '')
                        if not isinstance(eid, str) or not eid.isalnum():
                            continue
                        body = await request(f'/events/{eid}/odds', market_params(
                            {'markets': 'totals_p1', 'oddsFormat': 'american', 'includeBetLimits': 'true'}))
                        if not isinstance(body, dict) or body.get('id') != eid or event_game(body, games) is None or event_game(body, games)['id'] != gid:
                            continue
                        received = time.time()
                        game = by_id[gid]
                        cutoff = min(datetime.fromisoformat(x.replace('Z', '+00:00')).timestamp()
                                     for x in [game['startTimeUTC'], e['commence_time'], body['commence_time']])
                        if received >= cutoff:
                            continue
                        pairs = market_pairs(body, books)
                        if pairs:
                            odds_archive.enqueue(self.p.store.db, received, 'first-period', pairs, game)
                            # Replace the whole snapshot so a book that disappeared cannot win a side.
                            if eligible := visible_pairs(pairs, books):
                                quotes[str(gid)] = eligible
                                updated.add(gid)
                                odds_archive.update(self.p.store.db, date, 'first-period', gid, now, received)
                            if self.research:
                                try:
                                    forecast = await self.research.snapshot(self.p, game)
                                except Exception:
                                    logging.exception('First-period forecast unavailable for %s', gid)
                                    forecast = None
                                if time.time() >= cutoff:
                                    forecast = None
                                try:
                                    self.research.observe(game, received, pairs, forecast)
                                except Exception:
                                    logging.exception('Could not archive first-period prices for %s', gid)
                for gid in by_id.keys() - updated:
                    odds_archive.update(self.p.store.db, date, 'first-period', gid, now)
                self.p.store.db.execute('INSERT OR REPLACE INTO first_period_odds VALUES(?,?,?,?,NULL)',
                                        (date, json.dumps({'quotes': quotes, 'odds_scope': odds_scope()}), now, now))
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                if game_id is not None:
                    odds_archive.update(self.p.store.db, date, 'first-period', game_id, now, failed=True)
                # Never stringify HTTP exceptions: their URLs contain the API key.
                error = str(exc) if isinstance(exc, OddsError) else 'Odds quota exhausted' if time.time() < self.exhausted_until else 'Odds unavailable; check configuration or provider availability'
                self.p.store.db.execute('''INSERT INTO first_period_odds VALUES(?,NULL,0,?,?)
                    ON CONFLICT(date) DO UPDATE SET attempted=excluded.attempted,error=excluded.error''', (date, now, error))
            self.p.store.db.commit()
            return self.cached(date)
