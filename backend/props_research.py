"""Build the Props board from shared odds, game logs and team summaries."""
import asyncio
import time
from collections import defaultdict

from .player_props import VERSION, timestamp
from .prop_history import history, price_frame
from .providers import WEB, object_json
from .service import appearance_series, average, skater_appearances, today_et
from .stats import league_ranks, season_for_date

LOG_TTL = 21600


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


async def board(service, date, *, update_logs=False, game_id=None):
    data = await service.view(date)
    p = service.p
    cutoff = min(date, today_et())
    season = season_for_date(date)
    books, players, targets, teams = {}, {}, set(), set()
    for game in data['games'].values():
        roster = game.pop('players')
        game['ids'] = list(roster)
        game['frames'] = []
        if not roster:
            continue
        teams.update([game['away'], game['home']])
        if update_logs and (game_id is None or game['game_id'] == game_id):
            targets.update(roster)
        for pid, player in roster.items():
            players[pid] = {key: player[key] for key in ('name', 'team', 'id')}
            for lines in player['markets'].values():
                for line in lines:
                    for quote in line['quotes']:
                        books[quote['bookmaker']] = quote['book']
        at = timestamp(game['retrieved_at'])
        game['frames'] = history(p.store.db, game['game_id'], VERSION)
        game['frames'].append({'at': at, 'prices': price_frame(roster, at)})
        for key in ('roster_sources', 'usage', 'unmatched_names', 'event_id'):
            game.pop(key, None)

    async def cached(path):
        return await p.store.last_good(f'{WEB}/{path}', 'NHL', object_json, 'Not cached')

    async def add_log(pid, player):
        path = f'player/{pid}/game-log/{season}/2'
        feed = await p.nhl(path, LOG_TTL) if pid in targets else await cached(path)
        rows = (feed.data or {}).get('gameLog')
        if isinstance(rows, list):
            player['log'] = appearance_series(skater_appearances(rows, cutoff, season))
        player['log_at'] = feed.retrieved_at
        player['needs_log'] = not isinstance(rows, list) or time.time() - (timestamp(feed.retrieved_at) or 0) >= LOG_TTL

    ranks = {}
    if players:
        await asyncio.gather(*(add_log(pid, player) for pid, player in players.items()))
        for team in teams:
            feed = await cached(f'roster/{team}/current')
            for group in ('forwards', 'defensemen'):
                for member in (feed.data or {}).get(group, []):
                    player = players.get(str(member['id']))
                    if player and player['team'] == team:
                        player['position'] = member.get('positionCode')
        summary = await p.stats('team/summary', season, cache_only=True)
        ranks = opponent_ranks(summary.data, cutoff)
    return {**data, 'players': players, 'books': books, 'ranks': ranks, 'cutoff': cutoff}
