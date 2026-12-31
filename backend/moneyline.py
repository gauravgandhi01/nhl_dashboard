"""On-demand NHL moneylines and balanced game totals. Navigation is cache-only."""
import asyncio
import json
import math
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from .first_period_odds import event_game, NAMES, SOURCE
from .odds_fees import effective_american, net_decimal
from .odds_client import OddsError, novig_limit, odds_client, odds_configured
from .odds_config import REMOVED_BOOKMAKERS, market_params, odds_scope, movement_bookmakers
from .stats import normalized_name, number
from .game_totals import total_price, paired_totals, fair_over
from . import openers, odds_archive
from .odds_policy import INACTIVE_SCHEDULE_STATES, MONEYLINE_TTL, refresh_due


def paired_moneylines(event, game):
    for book in event.get('bookmakers', []):
        key = book.get('key')
        title = book.get('title') or key
        if not key or key in REMOVED_BOOKMAKERS or not title:
            continue
        markets = [m for m in book.get('markets', []) if m.get('key') == 'h2h']
        if len(markets) != 1 or len(markets[0].get('outcomes', [])) != 2:
            continue
        market = markets[0]
        sides, limits = {}, {}
        for outcome in market['outcomes']:
            team = NAMES.get(normalized_name(outcome.get('name', '')))
            price = number(outcome.get('price'))
            if price is None or not math.isfinite(price) or abs(price) < 100 or not float(price).is_integer():
                continue
            for side in ['away', 'home']:
                if team == game[side + 'Team']['abbrev']:
                    sides[side] = int(price)
                    if (limit := novig_limit(key, outcome)) is not None:
                        limits[side + '_bet_limit'] = limit
        if set(sides) == {'away', 'home'}:
            updated = market.get('last_update') or book.get('last_update')
            yield dict(bookmaker=key, name=title, updated_at=updated, **sides, **limits)


def movement_quotes(event, pairs, tracked):
    quotes = {p['bookmaker']: p.copy() for p in pairs if p['bookmaker'] in tracked}
    # Each book has its own main total. Prefer its most balanced pair.
    for row in paired_totals(event, 'totals', tracked):
        key = row['bookmaker']
        if key not in tracked:
            continue
        quote = quotes.setdefault(key, dict(bookmaker=key, name=row['name']))
        rank = (round(abs(fair_over([row]) - .5), 12), row['total'])
        if 'rank' not in quote or rank < quote['rank']:
            quote.update(rank=rank, total=row['total'], over=row['over'], under=row['under'])
    return quotes.values()


def moneyline_prices(event, game):
    return best_moneylines(paired_moneylines(event, game))


def best_moneylines(pairs):
    best = {}
    for pair in pairs:
        key = pair['bookmaker']
        for side in ('away', 'home'):
            price = pair[side]
            net = net_decimal(key, price)
            current = best.get(side)
            if net is not None and (current is None or net > current['net_decimal']):
                best[side] = {'price': price, 'effective_price': effective_american(key, price),
                              'net_decimal': net, 'bookmaker': key, 'name': pair['name'],
                              'updated_at': pair['updated_at'], 'bet_limit': pair.get(side + '_bet_limit')}
    if set(best) != {'away', 'home'}:
        return []
    return [{'bookmaker': 'best', 'name': 'Best available',
             'away': best['away']['price'], 'home': best['home']['price'],
             **{side + '_bet_limit': q['bet_limit'] for side, q in best.items() if q['bet_limit'] is not None},
             'away_effective': best['away']['effective_price'], 'home_effective': best['home']['effective_price'],
             'away_bookmaker': best['away']['bookmaker'], 'away_name': best['away']['name'],
             'away_updated_at': best['away']['updated_at'],
             'home_bookmaker': best['home']['bookmaker'], 'home_name': best['home']['name'],
             'home_updated_at': best['home']['updated_at'],
             'updated_at': max(t for t in [best['away']['updated_at'], best['home']['updated_at']] if t) if any([best['away']['updated_at'], best['home']['updated_at']]) else None}]


def filter_cached_sides(quote, sides):
    if quote.get('bookmaker') in REMOVED_BOOKMAKERS or normalized_name(quote.get('name')) in REMOVED_BOOKMAKERS:
        return None
    removed = [side for side in sides if quote.get(f'{side}_bookmaker') in REMOVED_BOOKMAKERS
               or normalized_name(quote.get(f'{side}_name')) in REMOVED_BOOKMAKERS]
    if not removed:
        return quote
    if all(side in removed or quote.get(side) is None for side in sides):
        return None
    return {key: value for key, value in quote.items()
            if not any(key == side or key.startswith(side + '_') for side in removed)}


def filter_cached_markets(data):
    return {
        'prices': {gid: [entry for price in prices
                         if (entry := filter_cached_sides(price, ('away', 'home'))) is not None]
                   for gid, prices in data.get('prices', {}).items()},
        'totals': {gid: entry for gid, total in data.get('totals', {}).items()
                   if (entry := filter_cached_sides(total, ('over', 'under'))) is not None},
    }


class Moneylines:
    def __init__(self, providers):
        self.p = providers
        self.client = odds_client(providers.store)
        self.lock = asyncio.Lock()
        self.p.store.db.execute('''CREATE TABLE IF NOT EXISTS moneyline_odds (
            date TEXT PRIMARY KEY, body TEXT, fetched REAL, attempted REAL, error TEXT)''')
        self.p.store.db.execute('''CREATE TABLE IF NOT EXISTS moneyline_movement (
            date TEXT, game_id INTEGER, book TEXT, name TEXT, first_at REAL, last_at REAL,
            away INTEGER, home INTEGER, total REAL, price_over INTEGER, price_under INTEGER,
            PRIMARY KEY(game_id, book, first_at))''')
        openers.initialize(self.p.store.db)
        self.p.store.db.execute('CREATE INDEX IF NOT EXISTS movement_day ON moneyline_movement(date,game_id,book,first_at)')
        self.p.store.db.commit()

    def cached(self, date):
        row = self.p.store.db.execute('SELECT body,fetched,attempted,error FROM moneyline_odds WHERE date=?', (date,)).fetchone()
        configured = odds_configured()
        data = json.loads(row[0]) if row and row[0] else {'prices': {}}
        fresh = bool(row and row[0] and time.time() - row[1] < MONEYLINE_TTL)
        return {**data, **filter_cached_markets(data),
                **({'pregame': filter_cached_markets(data['pregame'])} if 'pregame' in data else {}),
                'pinnacle_openers': self.pinnacle_openers(date),
                'totals_loaded': 'totals' in data,
                'date': date, 'configured': configured, 'source': SOURCE,
                'retrieved_at': datetime.fromtimestamp(row[1], timezone.utc).isoformat() if row and row[1] else None,
                'status': ('stale' if row[3] or not fresh else 'available') if row and row[0]
                          else 'not_configured' if not configured else 'unavailable' if row and row[3] else 'not_loaded',
                'error': row[3] if row else None}

    def pinnacle_openers(self, date):
        """A later refresh can change the best prices, never the card's baseline."""
        if 'pinnacle' not in movement_bookmakers():
            return {}
        db = self.p.store.db
        first = {}
        for gid, away, home, at in db.execute("""
                SELECT game_id,away,home,first_at FROM moneyline_movement
                WHERE date=? AND book='pinnacle' AND away IS NOT NULL AND home IS NOT NULL
                ORDER BY game_id,first_at""", (date,)):
            first.setdefault(gid, (away, home, at))
        result = {str(gid): dict(away=away, home=home, source='first')
                  for gid, (away, home, _) in first.items()}
        for gid, body in db.execute('SELECT game_id,body FROM moneyline_openers WHERE date=?', (date,)):
            opener = json.loads(body).get('pinnacle')
            if opener and (gid not in first or datetime.fromisoformat(opener['at']).timestamp() <= first[gid][2]):
                result[str(gid)] = dict(away=opener['away'], home=opener['home'], source='open')
        return result

    def history(self, game_id):
        tracked = movement_bookmakers()
        books = {}
        for key, name, first, last, away, home, total, over, under in self.p.store.db.execute('''
                SELECT book,name,first_at,last_at,away,home,total,price_over,price_under
                FROM moneyline_movement WHERE game_id=? ORDER BY book,first_at''', (game_id,)):
            if key in tracked:
                book = books.setdefault(key, dict(key=key, name=name, observations=[]))
                book['observations'].append(dict(
                    at=datetime.fromtimestamp(first, timezone.utc).isoformat(),
                    last_at=datetime.fromtimestamp(last, timezone.utc).isoformat(),
                    away=away, home=home, total=total, over=over, under=under))
        saved = self.p.store.db.execute(
            'SELECT body FROM moneyline_openers WHERE game_id=?', (game_id,)).fetchone()
        if saved:
            prices = json.loads(saved[0])
            for key, book in books.items():
                book['opener'] = prices.get(key)
        return [books[k] for k in tracked if k in books]

    def save_snapshot(self, date, body, fetched, attempted, movement=()):
        db = self.p.store.db
        with db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT body,fetched FROM moneyline_odds WHERE date=?', (date,)).fetchone()
            if row and row[1] and row[1] > fetched:
                return
            previous = json.loads(row[0]) if row and row[0] else {}
            saved = previous.get('pregame', {})
            pregame = {
                market: {**previous.get(market, {}), **saved.get(market, {}), **body.get(market, {})}
                for market in ('prices', 'totals')
            }
            db.execute('INSERT OR REPLACE INTO moneyline_odds VALUES(?,?,?,?,NULL)',
                       (date, json.dumps({**body, 'pregame': pregame}), fetched, attempted))

            for gid, quote in movement:
                key = (gid, quote['bookmaker'])
                values = tuple(quote.get(field) for field in ('away', 'home', 'total', 'over', 'under'))
                last = db.execute('''SELECT first_at,away,home,total,price_over,price_under
                    FROM moneyline_movement WHERE game_id=? AND book=?
                    ORDER BY first_at DESC LIMIT 1''', key).fetchone()
                if last and tuple(last[1:]) == values:
                    db.execute('''UPDATE moneyline_movement SET last_at=?
                        WHERE game_id=? AND book=? AND first_at=?''', (fetched, *key, last[0]))
                else:
                    db.execute('INSERT OR IGNORE INTO moneyline_movement VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                               (date, *key, quote['name'], fetched, fetched, *values))

    async def refresh(self, date, force=False, refresh_after=None):
        async with self.lock:
            cached = self.cached(date)
            if not cached['configured']:
                return cached
            row = self.p.store.db.execute('SELECT body,fetched,attempted,error FROM moneyline_odds WHERE date=?', (date,)).fetchone()
            now = time.time()
            if not refresh_due(row, MONEYLINE_TTL, force=force, now=now, refresh_after=refresh_after):
                return cached
            try:
                schedule = await self.p.nhl(f'score/{date}', 600)
                if schedule.data is None or schedule.stale:
                    raise ValueError('Schedule unavailable')
                games = [g for g in schedule.data.get('games', [])
                         if g.get('gameState') in ['FUT', 'PRE'] and g.get('gameScheduleState') not in INACTIVE_SCHEDULE_STATES
                         and datetime.fromisoformat(g['startTimeUTC'].replace('Z', '+00:00')).timestamp() > now]
                prices, totals, usage = {}, {}, None
                scope = odds_scope()
                tracked = movement_bookmakers()
                movement = []
                archive = []
                fetched = now
                if games:
                    start = datetime.fromisoformat(date).replace(tzinfo=ZoneInfo('America/New_York'))
                    iso = lambda d: d.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
                    events = await self.client.request('/odds', market_params({
                        'markets': 'h2h,totals', 'oddsFormat': 'american', 'includeBetLimits': 'true',
                        'commenceTimeFrom': iso(start),
                        'commenceTimeTo': iso(start + timedelta(days=1) - timedelta(seconds=1))}))
                    fetched = time.time()
                    usage = dict(self.client.usage)
                    if not isinstance(events, list):
                        raise ValueError('Invalid odds response')
                    matched = {}
                    for event in events:
                        game = event_game(event, games)
                        if game and all(datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp() > fetched
                                        for value in (game['startTimeUTC'], event['commence_time'])):
                            matched.setdefault(game['id'], []).append((event, game))
                    for gid, candidates in matched.items():
                        if len(candidates) == 1:
                            event, game = candidates[0]
                            pairs = list(paired_moneylines(event, game))
                            totals_rows = list(paired_totals(event, 'totals', scope['bookmakers']))
                            if pairs or totals_rows:
                                archive.append((game, {'h2h': pairs, 'totals': totals_rows}))
                            movement.extend((gid, q) for q in movement_quotes(event, pairs, tracked))
                            values = best_moneylines(pairs)
                            if values:
                                prices[str(gid)] = values
                            total = total_price(event, scope['bookmakers'])
                            if total:
                                totals[str(gid)] = total
                body = {'prices': prices, 'totals': totals, 'usage': usage, 'eligible_games': len(games),
                        'odds_scope': scope}
                self.save_snapshot(date, body, fetched, now, movement)
                with self.p.store.db as db:
                    odds_archive.update(db, date, 'moneylines', 0, now, fetched)
                    for game, quotes in archive:
                        odds_archive.enqueue(db, fetched, 'moneylines', quotes, game)
            except (ValueError, KeyError, TypeError) as exc:
                error = str(exc) if isinstance(exc, OddsError) else 'Odds quota exhausted' if time.time() < self.client.exhausted_until else 'Moneylines and totals unavailable; check configuration or provider availability'
                self.p.store.db.execute('''INSERT INTO moneyline_odds VALUES(?,NULL,0,?,?)
                    ON CONFLICT(date) DO UPDATE SET attempted=excluded.attempted,error=excluded.error''', (date, now, error))
                odds_archive.update(self.p.store.db, date, 'moneylines', 0, now, failed=True)
                self.p.store.db.commit()
            return self.cached(date)
