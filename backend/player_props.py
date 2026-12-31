"""Shared event/player-ID prop cache with scheduled, deduplicated refreshes."""
import asyncio
import json
import logging
import math
import time
from datetime import datetime, timezone

from . import prop_history, odds_archive
from .first_period_odds import event_game, SOURCE
from .odds_client import OddsError, novig_limit, odds_client, odds_configured
from .odds_config import REMOVED_BOOKMAKERS, bookmaker_fees
from .odds_fees import effective_american
from .player_identity import resolve_player
from .service import display_name
from .stats import number
from .odds_policy import INACTIVE_SCHEDULE_STATES, refresh_due

BOOKS = ('betonlineag', 'draftkings', 'fanatics', 'fanduel',
         'kalshi', 'novig', 'prophetx', 'williamhill_us')
MARKETS = {
    'player_assists': ('assists', False),
    'player_points': ('points', False), 'player_points_alternate': ('points', True),
    'player_shots_on_goal': ('shots', False), 'player_shots_on_goal_alternate': ('shots', True),
    'player_goals': ('goals', False),
    'player_goal_scorer_anytime': ('anytime', False),
}
# Keep the existing cache and history namespace. Book removals are applied when reading.
VERSION = '1:ballybet,betonlineag,draftkings,fanatics,fanduel,kalshi,novig,prophetx,williamhill_us'
logger = logging.getLogger(__name__)


class PropUnavailable(ValueError):
    pass


def timestamp(value):
    try:
        return datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp()
    except (ValueError, TypeError, AttributeError):
        return None


def eligible(game):
    return (game.get('gameState') in ['FUT', 'PRE']
            and game.get('gameScheduleState') not in INACTIVE_SCHEDULE_STATES
            and (timestamp(game.get('startTimeUTC')) or 0) > time.time())


def normalize_props(event, roster, aliases=None):
    players, unresolved, seen = {}, set(), set()
    fees = bookmaker_fees()
    for book in event.get('bookmakers', []):
        if book.get('key') not in BOOKS:
            continue
        for market in book.get('markets', []):
            key = market.get('key')
            if key not in MARKETS:
                continue
            family, alternate = MARKETS[key]
            for outcome in market.get('outcomes', []):
                name = outcome.get('description', '')
                player = resolve_player(name, roster, aliases)
                if not player:
                    if name:
                        unresolved.add(name)
                    continue
                price = number(outcome.get('price'))
                side = str(outcome.get('name', '')).lower()
                point = number(outcome.get('point'))
                binary = family == 'anytime'
                if (price is None or not math.isfinite(price) or abs(price) < 100
                    or not float(price).is_integer() or side not in (['yes', 'no'] if binary else ['over', 'under'])
                    or (not binary and (point is None or not math.isfinite(point) or point < 0))):
                    continue
                if binary:
                    point = None
                identity = (player['id'], book['key'], key, point, side)
                if identity in seen:
                    continue
                seen.add(identity)
                pid = str(player['id'])
                item = players.setdefault(pid, {**player, 'markets': {}})
                lines = item['markets'].setdefault(family, [])
                line_id = f'{key}:{point}'
                line = next((line for line in lines if line['id'] == line_id), None)
                if line is None:
                    line = {'id': line_id, 'market': key, 'point': point, 'alternate': alternate, 'quotes': []}
                    lines.append(line)
                limit = novig_limit(book['key'], outcome)
                line['quotes'].append({'side': side, 'price': int(price), 'effective_price': effective_american(book['key'], price, fees),
                    **({'bet_limit': limit} if limit is not None else {}),
                    'bookmaker': book['key'], 'market': key,
                    'book': book.get('title') or book['key'], 'updated_at': market.get('last_update') or book.get('last_update')})
    return {'players': players, 'unmatched_names': sorted(unresolved), 'matched_players': len(players)}


def encode_game(game):
    return json.dumps(game, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()


def encode_response(data):
    """Join pre-encoded games without reconstructing thousands of quote objects."""
    games = data.pop('games')
    fields = encode_game(data)
    entries = [encode_game(gid) + b':' + body for gid, body in games.items()]
    return fields[:-1] + b',"games":{' + b','.join(entries) + b'}}'


class PlayerProps:
    def __init__(self, providers):
        self.p = providers
        self.client = odds_client(providers.store)
        self.lock = asyncio.Lock()
        self.p.store.db.execute('''CREATE TABLE IF NOT EXISTS player_prop_odds (
            game_id INTEGER PRIMARY KEY, version TEXT, body TEXT, fetched REAL, attempted REAL, error TEXT)''')
        prop_history.initialize(self.p.store.db)
        self.p.store.db.commit()

    def cached(self, game):
        row = self.p.store.db.execute('SELECT body,fetched,attempted,error FROM player_prop_odds WHERE game_id=? AND version=?',
                                      (game['id'], VERSION)).fetchone()
        body = prop_history.decode_snapshot(row[0]) if row and row[0] else {'players': {}, 'unmatched_names': []}
        fees = bookmaker_fees()
        players = {}
        for pid, player in body.get('players', {}).items():
            markets = {}
            for family, lines in player.get('markets', {}).items():
                if family == 'first_goal':
                    continue
                if not lines:
                    markets[family] = []
                for line in lines:
                    quotes = [q for q in line['quotes'] if q['bookmaker'] not in REMOVED_BOOKMAKERS]
                    # Old Novig snapshots have no fee. Always start from the feed, never the net price.
                    for q in quotes:
                        if q['bookmaker'] == 'novig':
                            q['effective_price'] = effective_american('novig', q['price'], fees)
                    if quotes:
                        markets.setdefault(family, []).append({**line, 'quotes': quotes})
            if markets:
                players[pid] = {**player, 'markets': markets}
        stale = bool(row and row[0] and (row[3] or time.time() - row[1] >= 3600))
        return {**body, 'players': players, 'matched_players': len(players),
                'game_id': game['id'], 'eligible': eligible(game),
                'state': game.get('gameState'), 'start': game.get('startTimeUTC'),
                'away': game.get('awayTeam', {}).get('abbrev'), 'home': game.get('homeTeam', {}).get('abbrev'),
                'away_id': game.get('awayTeam', {}).get('id'), 'home_id': game.get('homeTeam', {}).get('id'),
                **({'players': {}} if game.get('gameScheduleState') in INACTIVE_SCHEDULE_STATES else {}),
                'status': ('stale' if stale else 'available') if row and row[0] else 'unavailable' if row and row[3] else 'not_loaded',
                'retrieved_at': datetime.fromtimestamp(row[1], timezone.utc).isoformat() if row and row[1] else None,
                'error': row[3] if row else None}

    def failure(self, game, error, day=None):
        logger.warning('Player props unavailable game_id=%s reason=%s', game['id'], error)
        self.p.store.db.execute('''INSERT INTO player_prop_odds VALUES(?,?,NULL,0,?,?)
            ON CONFLICT(game_id) DO UPDATE SET attempted=excluded.attempted,error=excluded.error''',
            (game['id'], VERSION, time.time(), error))
        if day:
            odds_archive.update(self.p.store.db, day, 'props', game['id'], time.time(), failed=True)
        self.p.store.db.commit()

    async def refresh_game(self, game, events, day=None):
        now = time.time()
        try:
            matches = [e for e in events if (event_game(e, [game]) or {}).get('id') == game['id']]
            if len(matches) != 1:
                raise PropUnavailable('No unique odds event matches this NHL matchup')
            event = matches[0]
            eid = event.get('id', '')
            if not isinstance(eid, str) or not eid.isalnum() or (timestamp(event.get('commence_time')) or 0) <= now:
                raise PropUnavailable('Odds event has started or has an invalid identifier')
            roster, sources = [], []
            for side in ['awayTeam', 'homeTeam']:
                team = game[side]['abbrev']
                feed = await self.p.nhl(f'roster/{team}/current', 3600)
                if feed.data is None or feed.stale:
                    raise PropUnavailable(f'Current NHL roster unavailable or stale for {team}; prices not requested')
                sources.append(feed.meta())
                for group in ['forwards', 'defensemen']:
                    for p in feed.data.get(group, []):
                        roster.append({'id': p['id'], 'name': f"{display_name(p.get('firstName'))} {display_name(p.get('lastName'))}", 'team': team})
                if not any(p['team'] == team for p in roster):
                    raise PropUnavailable(f'Current NHL roster is empty for {team}; prices not requested')
            if not eligible(game) or timestamp(event['commence_time']) <= time.time():
                raise PropUnavailable('Game already started; pregame prices not requested')
            body = await self.client.request(f'/events/{eid}/odds', {
                'bookmakers': ','.join(BOOKS), 'markets': ','.join(MARKETS), 'oddsFormat': 'american',
                'includeBetLimits': 'true'})
            if body.get('id') != eid or (event_game(body, [game]) or {}).get('id') != game['id']:
                raise PropUnavailable('Odds response does not match the requested NHL matchup')
            received = time.time()
            if not eligible(game) or received >= min(timestamp(e['commence_time']) for e in (event, body)):
                raise PropUnavailable('Response arrived after puck drop')
            result = {**normalize_props(body, roster), 'event_id': eid, 'roster_sources': sources,
                      'usage': dict(self.client.usage)}
            if not result['players'] and self.cached(game)['players']:
                raise PropUnavailable('No player prices returned. Keeping the last pregame snapshot.')
            with self.p.store.db as db:
                prop_history.archive_previous(db, game['id'], VERSION)
                db.execute('INSERT OR REPLACE INTO player_prop_odds VALUES(?,?,?,?,?,NULL)',
                           (game['id'], VERSION, prop_history.encode_snapshot(result), received, now))
                if result['players']:
                    odds_archive.enqueue(db, received, 'props', result['players'], game)
                if day:
                    odds_archive.update(db, day, 'props', game['id'], now, received)
        except (PropUnavailable, OddsError) as exc:
            self.failure(game, str(exc), day)
        except (ValueError, KeyError, TypeError, AttributeError):
            self.failure(game, 'Props response schema invalid; cached prices retained when available', day)

    async def view(self, date, game_id=None, refresh=False, force=False, refresh_after=None, *,
                   events=None, background=False, encode=False, raw_games=False):
        schedule = await self.p.nhl(f'score/{date}', 600)
        configured = odds_configured()
        result = {'date': date, 'configured': configured, 'games': {}, 'books': list(BOOKS),
                  'source': SOURCE, 'max_credits_per_game': len(MARKETS), 'error': None}
        if schedule.data is None or not isinstance(schedule.data.get('games'), list):
            result['error'] = 'Schedule unavailable; props not requested'
            return result
        games = [g for g in schedule.data['games'] if game_id is None or g['id'] == game_id]
        if schedule.stale:
            result['schedule_stale'] = True
        if refresh and schedule.stale:
            result['error'] = 'Schedule is stale; props not requested'
        elif refresh and configured:
            async with self.lock:
                pending = []
                for game in games:
                    row = self.p.store.db.execute('SELECT body,fetched,attempted,error FROM player_prop_odds WHERE game_id=? AND version=?', (game['id'], VERSION)).fetchone()
                    if eligible(game) and refresh_due(row, 6 * 3600, force=force, refresh_after=refresh_after):
                        pending.append(game)
                if pending:
                    try:
                        if events is None:
                            events = await self.client.request('/events')
                        if not isinstance(events, list):
                            raise ValueError('Invalid events')
                        events = [e for e in events if event_game(e, schedule.data['games']) is not None]
                        for game in pending:
                            if background and not self.client.memory.allow(essential=True):
                                break
                            await self.refresh_game(game, events, date)
                    except OddsError as exc:
                        for game in pending:
                            self.failure(game, str(exc), date)
                    except (ValueError, KeyError, TypeError):
                        for game in pending:
                            self.failure(game, 'Odds event discovery returned an invalid response', date)
        if background:
            return
        for g in games:
            game = g if raw_games else self.cached(g)
            result['games'][str(g['id'])] = encode_game(game) if encode else game
        return result
