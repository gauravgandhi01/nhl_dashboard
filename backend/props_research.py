"""Build the Props board from shared odds, game logs and team summaries."""
import asyncio
import time
from collections import defaultdict

from .player_props import VERSION, timestamp, encode_game
from .odds_config import movement_bookmakers
from .prop_history import history, meets_minimum, price_frame
from .prop_suggestions import ice_time, track
from .prop_context import MODEL, attempt_trend, scoring_context
from .providers import WEB, object_json
from .service import appearance_series, average, skater_appearances, today_et
from .stats import league_ranks, number, season_for_date

LOG_TTL = 21600
MINIMUM_ODDS = MODEL['minimumOdds']


def opponent_ranks(rows, cutoff):
    games = defaultdict(dict)
    for row in rows or []:
        if row.get('gameDate', '9999') < cutoff and row.get('gamesPlayed') == 1:
            games[row['teamId']][row['gameId']] = row
    stats = {team: {'games': len(log),
                    'shots': average([r.get('shotsAgainstPerGame') for r in log.values()]),
                    'goals': average([r.get('goalsAgainst') for r in log.values()])}
             for team, log in games.items()}
    return league_ranks(stats, ['shots', 'goals'])


async def board(service, date, *, update_logs=False, game_id=None, suggested=False, only_game=None, read_only=False, encode=False):
    if encode:
        data = await service.view(date, only_game, raw_games=True)
    else:
        data = await service.view(date) if only_game is None else await service.view(date, only_game)
    p = service.p
    cutoff = min(date, today_et())
    season = season_for_date(date)
    books, players, targets, teams = {}, {}, set(), set()
    shot_players = set()
    fixtures = []
    rosters, appearances = {}, {}
    for gid, raw in data['games'].items():
        game = service.cached(raw) if encode else raw
        roster = game.pop('players')
        at = timestamp(game['retrieved_at'])
        current = roster if suggested else price_frame(roster, at, minimum=MINIMUM_ODDS, include_liquidity=True)
        game['ids'] = list(current)
        game['matched_players'] = len(current)
        game['frames'] = []
        if not current:
            if encode:
                data["games"][gid] = encode_game(game)
            continue
        for key in ('roster_sources', 'usage', 'unmatched_names', 'event_id'):
            game.pop(key, None)
        fixtures.append({key: game[key] for key in ('game_id', 'eligible', 'start', 'away', 'home')})
        if suggested:
            rosters[game['game_id']] = roster
            if not game['eligible'] or date != today_et():
                continue
        if update_logs and (game_id is None or game['game_id'] == game_id):
            targets.update(current)
        for pid in current:
            player = roster[pid]
            players[pid] = {key: player[key] for key in ('name', 'team', 'id')}
            if player['markets'].get('shots'):
                shot_players.add(pid)
            if suggested:
                continue
            for lines in player['markets'].values():
                for line in lines:
                    for quote in line['quotes']:
                        if meets_minimum(quote['price'], quote.get('effective_price'), MINIMUM_ODDS):
                            books[quote['bookmaker']] = quote['book']
        if not suggested:
            teams.update([game['away'], game['home']])
            game['frames'] = history(p.store.db, game['game_id'], VERSION, minimum=MINIMUM_ODDS)
            game['frames'].append({'at': at, 'prices': current})
        if encode:
            data['games'][gid] = encode_game(game)
            del game, roster, current

    async def cached(path):
        return await p.store.last_good(f'{WEB}/{path}', 'NHL', object_json, 'Not cached')

    recent_games = {}

    async def add_log(pid, player):
        path = f'player/{pid}/game-log/{season}/2'
        feed = await p.nhl(path, LOG_TTL) if pid in targets else await cached(path)
        rows = (feed.data or {}).get('gameLog')
        if isinstance(rows, list):
            games = skater_appearances(rows, cutoff, season)
            if suggested:
                appearances[pid] = games
            else:
                player['log'] = appearance_series(games)
                player['ice_time'] = ice_time(games)
            if pid in shot_players:
                recent_games[pid] = [str(game['gameId']) for game in games[:20]]
                if not suggested:
                    appearances[pid] = games[:20]
        player['log_at'] = feed.retrieved_at
        player['needs_log'] = not isinstance(rows, list) or time.time() - (timestamp(feed.retrieved_at) or 0) >= LOG_TTL

    ranks, summary_at = {}, None
    if players:
        entries = list(players.items())
        for offset in range(0, len(entries), 12):
            await asyncio.gather(*(add_log(pid, player) for pid, player in entries[offset:offset+12]))
        contexts = await scoring_context(p, fixtures, date, season, cutoff)
        for player in players.values():
            player['context'] = dict(contexts.get(player['team'], {}))
        attempts = p.store.load_shot_attempts(season, recent_games) if recent_games else {}
        for pid, game_ids in recent_games.items():
            counts = []
            for gid, row in zip(game_ids, appearances[pid]):
                shots = number(row.get('shots'))
                count = number(attempts.get((pid, gid)))
                # NHL corrections can leave the two sources temporarily out of sync.
                valid = count is not None and count.is_integer() and count >= max(0, shots or 0)
                counts.append(int(count) if valid else None)
            players[pid]['context']['attempts'] = attempt_trend(appearances[pid], counts)
            if not suggested:
                players[pid]['log']['shot_attempts'] = counts[:10]
        for team in teams:
            feed = await cached(f'roster/{team}/current')
            for group in ('forwards', 'defensemen'):
                for member in (feed.data or {}).get(group, []):
                    player = players.get(str(member['id']))
                    if player and player['team'] == team:
                        player['position'] = member.get('positionCode')
        summary = await p.stats('team/summary', season, cache_only=not (suggested and update_logs))
        ranks = opponent_ranks(summary.data, cutoff)
        summary_at = summary.retrieved_at
    if suggested:
        data['suggestions'] = await track(p, data, rosters, players, appearances, ranks, summary_at, read_only=read_only)
    return {**data, 'players': players, 'books': books, 'ranks': ranks, 'cutoff': cutoff,
            'movement_books': movement_bookmakers()}
