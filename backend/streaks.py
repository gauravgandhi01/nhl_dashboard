"""Single-season regular-season form and streak leaderboards."""
import asyncio
import json
import logging
import time

from .providers import TEAM_NAMES
from .service import appearance_series, display_name, latest_sources, today_et
from .stats import number, season_label, season_for_date, in_season

logger = logging.getLogger(__name__)
SNAPSHOT_VERSION = 4
LIVE_STATES = {'LIVE', 'CRIT'}
FINAL_STATES = {'FINAL', 'OFF'}
TOI_WINDOWS = {'last5': 5, 'last10': 10, 'season': None}
TOI_BOARDS = {f'toi_{position}_{window}': (position, window, count)
              for window, count in TOI_WINDOWS.items() for position in ['forward', 'defense']}

BOARDS = [
    ('points10', 'Points', 'Last 10 appearances', 'skater', 'points'),
    ('goals10', 'Goals', 'Last 10 appearances', 'skater', 'goals'),
    ('shots10', 'Shots on goal', 'Last 10 appearances', 'skater', 'shots'),
    ('point_streak', 'Active point streak', 'Consecutive appearances with a point', 'skater', 'points'),
    ('goal_streak', 'Active goal streak', 'Consecutive appearances with a goal', 'skater', 'goals'),
    ('win_streak', 'Active win streak', 'Consecutive decisions; no-decisions skipped', 'goalie', 'decision'),
    ('low_ga10', 'Starts with 0-1 GA', 'Last 10 starts; relief appearances excluded', 'goalie', 'goalsAgainst'),
    ('shutouts10', 'Shutouts', 'Last 10 starts; official NHL shutouts', 'goalie', 'shutouts'),
]
BOARDS += [(key, 'Average TOI · ' + ('Forwards' if position == 'forward' else 'Defense'),
            (f'Last {count} appearances' if count else 'Season appearances') + ' · All strengths', 'skater', 'toi')
           for key, (position, _, count) in TOI_BOARDS.items()]


def toi_seconds(value):
    if not isinstance(value, str):
        return None
    parts = value.split(':')
    if len(parts) != 2 or any(not part.isdigit() for part in parts) or int(parts[1]) >= 60:
        return None
    result = int(parts[0]) * 60 + int(parts[1])
    return result if result > 0 else None


def position_group(player):
    position = player.get('position_group')
    if position in ['forward', 'defense']:
        return position
    if player.get('position') == 'D':
        return 'defense'
    if player.get('position') in ['C', 'L', 'R', 'LW', 'RW', 'F']:
        return 'forward'
    return None


def normalize(rows, cutoff, season=None):
    season = season or season_for_date(cutoff)
    grouped = {}
    for r in rows:
        gid = r.get('gameId')
        if not in_season(gid, season) or str(gid)[4:6] != '02' or r.get('gameDate', '9999') >= cutoff or not toi_seconds(r.get('toi')):
            continue
        if gid in grouped and grouped[gid] != r:
            raise ValueError('Conflicting player-game records')
        grouped[gid] = r
    return sorted(grouped.values(), key=lambda r: (r['gameDate'], r['gameId']), reverse=True)


def metric(rows, key, complete):
    field = next(b[4] for b in BOARDS if b[0] == key)
    if key in TOI_BOARDS:
        sample = rows[:TOI_BOARDS[key][2]]
        values = [toi_seconds(row.get('toi')) for row in sample]
        if not sample or any(value is None for value in values):
            return None
        return {'value': sum(values) / len(values), 'sample': sample, 'open': False}
    sample = [r for r in rows if r.get('gamesStarted') == 1] if key in ['low_ga10', 'shutouts10'] else rows
    if key == 'win_streak':
        sample = [r for r in rows if r.get('decision') not in [None, '', 'N', 'ND']]
    if key.endswith('streak'):
        used = []
        for row in sample:
            v = row.get('decision') if key == 'win_streak' else number(row.get(field))
            if v is None or (key == 'win_streak' and v not in ['W', 'L', 'O', 'OT', 'OTL']):
                return None
            success = v == 'W' if key == 'win_streak' else v > 0
            if not success:
                return {'value': len(used), 'sample': used, 'open': False}
            used.append(row)
        return {'value': len(used), 'sample': used, 'open': not complete and bool(used)}
    sample = sample[:10]
    values = [number(r.get(field)) for r in sample]
    if not sample or any(v is None for v in values):
        return None
    return {'value': sum(v < 2 for v in values) if key == 'low_ga10' else sum(values),
            'sample': sample, 'open': False}


def entries_for(player, rows, complete):
    entries = {}
    for key, _, _, kind, field in BOARDS:
        if kind != player['kind']:
            continue
        if key in TOI_BOARDS and position_group(player) != TOI_BOARDS[key][0]:
            continue
        result = metric(rows, key, complete)
        if result is None or result['value'] <= 0:
            continue
        sample = result['sample']
        seasons = sorted({int(str(r['gameId'])[:4]) for r in sample})
        entries[key] = {**player, 'value': result['value'], 'sample_size': len(sample),
                        'lower_bound': result['open'], 'latest_game': rows[0]['gameDate'],
                        'start_date': sample[-1]['gameDate'], 'end_date': sample[0]['gameDate'],
                        'seasons': [season_label(y * 10000 + y + 1) for y in seasons],
                        'recent': [{'date': r['gameDate'], 'value': r.get(field),
                                    'opponent': r.get('opponentAbbrev')} for r in sample[:5][::-1]]}
    if player.get('kind') == 'skater':
        series = appearance_series(rows)
        for entry in entries.values():
            entry['log'] = series
    return entries


def top_ten(entries):
    ordered = sorted(entries, key=lambda p: (-p['value'], -p['sample_size'],
                                            -int(p['latest_game'].replace('-', '')), p['name'], p['id']))
    return [{**p, 'rank': 1 + sum(other['value'] > p['value'] for other in ordered)} for p in ordered[:10]]


def game_result(key, row):
    """Grade the board's statistic, independently of any bookmaker's line."""
    if not row or key in TOI_BOARDS:
        return None
    if key == 'win_streak':
        decision = row.get('decision')
        if decision not in ('W', 'L', 'O', 'OT', 'OTL'):
            return None
        return {'hit': decision == 'W', 'label': decision}
    if key in ('low_ga10', 'shutouts10'):
        if not row.get('starter'):
            return None
        ga = number(row.get('goalsAgainst'))
        if key == 'low_ga10':
            return None if ga is None else {'hit': ga < 2, 'label': f'{ga:g} GA'}
        shutouts = 0 if ga is not None and ga > 0 else number(row.get('shutouts'))
        return None if shutouts is None else {'hit': shutouts > 0, 'label': f'{shutouts:g} SO'}
    field, label = {
        'points10': ('points', 'PTS'), 'point_streak': ('points', 'PTS'),
        'goals10': ('goals', 'G'), 'goal_streak': ('goals', 'G'),
        'shots10': ('sog', 'SOG'),
    }[key]
    value = number(row.get(field))
    return None if value is None else {'hit': value > 0, 'label': f'{value:g} {label}'}


class Streaks:
    def __init__(self, providers):
        self.p = providers
        self.tasks, self.progress = {}, {}
        self.p.store.db.execute('''CREATE TABLE IF NOT EXISTS streak_snapshots (
            cutoff TEXT PRIMARY KEY, body TEXT, fetched REAL, attempted REAL, error TEXT)''')
        self.p.store.db.commit()

    async def close(self):
        for task in self.tasks.values():
            task.cancel()
        await asyncio.gather(*self.tasks.values(), return_exceptions=True)

    def cached(self, cutoff):
        row = self.p.store.db.execute('SELECT body,fetched,attempted,error FROM streak_snapshots WHERE cutoff=?', (cutoff,)).fetchone()
        # Old snapshots may contain earlier seasons, including after a failed rebuild.
        if row and row[0] and json.loads(row[0]).get('version') != SNAPSHOT_VERSION:
            return (None, 0, row[2], row[3]) if row[3] else None
        return row

    def ensure_build(self, cutoff):
        if cutoff in self.tasks and not self.tasks[cutoff].done():
            return
        row = self.cached(cutoff)
        ttl = 600 if row and (row[3] or (row[0] and json.loads(row[0]).get('partial'))) else 21600
        if row and time.time() - max(row[1], row[2]) < ttl:
            return
        self.progress[cutoff] = {'status': 'building', 'done': 0, 'total': 0}
        self.tasks[cutoff] = asyncio.create_task(self.build(cutoff))

    async def history(self, player, season, cutoff):
        feed = await self.p.nhl(f"player/{player['id']}/game-log/{season}/2", 21600)
        data = feed.data
        if data is None or data.get('seasonId') != season or data.get('gameTypeId') != 2:
            return None, [feed]
        logs = data.get('gameLog')
        if logs is None and data.get('playerStatsSeasons') == []:
            logs = []
        if not isinstance(logs, list):
            return None, [feed]
        rows = normalize(logs, cutoff, season)
        # The season boundary ends the sample, even when the streak remains active.
        return entries_for(player, rows, True), [feed]

    async def build(self, cutoff):
        progress = self.progress[cutoff]
        now = time.time()
        try:
            season = season_for_date(cutoff)
            sources = []
            inventory = {}
            # NHL Stats rejects combined season/date filters. normalize() applies
            # the exclusive cutoff to each player's regular-season game log.
            for kind in ['skater', 'goalie']:
                feed = await self.p.stats(f'{kind}/summary', season, is_game=False)
                sources.append(feed)
                if feed.data is None:
                    raise ValueError(f'NHL Stats {kind} inventory unavailable: {feed.error or "missing data"}')
                for r in feed.data:
                    if (number(r.get('gamesPlayed')) or 0) > 0:
                        inventory[(kind, r['playerId'])] = season
            teams = sorted(TEAM_NAMES)
            roster_feeds = await asyncio.gather(*(self.p.nhl(f'roster/{a}/current', 3600) for a in teams))
            sources.extend(roster_feeds)
            identities = {}
            for team, feed in zip(teams, roster_feeds):
                for group in ['forwards', 'defensemen', 'goalies']:
                    for r in (feed.data or {}).get(group, []):
                        kind = 'goalie' if group == 'goalies' else 'skater'
                        if (kind, r['id']) not in inventory:
                            continue
                        identities.setdefault(r['id'], []).append({
                            'id': r['id'], 'name': f"{display_name(r.get('firstName'))} {display_name(r.get('lastName'))}",
                            'kind': kind, 'team': team, 'position': r.get('positionCode'),
                            'position_group': 'forward' if group == 'forwards' else 'defense' if group == 'defensemen' else 'goalie',
                            'logo': f'https://assets.nhle.com/logos/nhl/svg/{team}_light.svg'})
            players = [candidates[0] for candidates in identities.values() if len(candidates) == 1]
            progress['total'] = len(players)
            results, skipped = {b[0]: [] for b in BOARDS}, 0
            limiter = asyncio.Semaphore(8)
            async def collect(player):
                nonlocal skipped
                async with limiter:
                    try:
                        entries, feeds = await self.history(player, inventory[(player['kind'], player['id'])], cutoff)
                        sources.extend(feeds)
                        if entries is None:
                            skipped += 1
                        else:
                            stale = any(f.stale for f in feeds)
                            for key, entry in entries.items():
                                results[key].append({**entry, 'stale': stale})
                    except (ValueError, KeyError, TypeError):
                        skipped += 1
                    progress['done'] += 1
            await asyncio.gather(*(collect(p) for p in players))
            partial = skipped > 0 or any(f.data is None or f.stale for f in sources) or any(len(v) != 1 for v in identities.values())
            body = {'version': SNAPSHOT_VERSION, 'season': season, 'entries': results, 'sources': latest_sources(sources), 'partial': partial,
                    'eligible_players': len(players), 'skipped_players': skipped,
                    'ambiguous_players': sum(len(v) != 1 for v in identities.values()),
                    'roster_coverage': sum(f.data is not None for f in roster_feeds), 'roster_total': len(teams)}
            self.p.store.db.execute('INSERT OR REPLACE INTO streak_snapshots VALUES(?,?,?,?,NULL)',
                                    (cutoff, json.dumps(body), time.time(), now))
            self.p.store.db.commit()
            from .retention import compact
            compact(self.p.store, keep_cutoff=cutoff)
            progress['status'] = 'ready'
        except Exception:
            logger.exception('Streak history build failed for %s', cutoff)
            previous = self.cached(cutoff)
            message = ('Streak refresh failed. Showing the last verified snapshot.'
                       if previous and previous[0] else 'Season history could not be loaded. Retry in 10 minutes.')
            self.p.store.db.execute('''INSERT INTO streak_snapshots VALUES(?,NULL,0,?,?)
                ON CONFLICT(cutoff) DO UPDATE SET attempted=excluded.attempted,error=excluded.error''',
                (cutoff, now, message))
            self.p.store.db.commit()
            progress['status'] = 'unavailable'

    async def final_stats(self, game, season):
        """One final box score per game, shared across all of its boards."""
        gid = game['id']
        feed = await self.p.nhl(f'gamecenter/{gid}/boxscore', 120 if game['gameState'] == 'FINAL' else 21600)
        box = feed.data or {}
        stats = box.get('playerByGameStats')
        if box.get('id') != gid or box.get('gameState') not in FINAL_STATES or not isinstance(stats, dict):
            return {}, [feed]
        players, sources = {}, [feed]
        for side in ('awayTeam', 'homeTeam'):
            team = game[side]['abbrev']
            side_stats = stats.get(side)
            if not isinstance(side_stats, dict) or (box.get(side) or {}).get('abbrev') != team:
                continue
            for group in ('forwards', 'defense', 'goalies'):
                for row in side_stats.get(group) or []:
                    if not isinstance(row, dict) or not row.get('playerId') or not toi_seconds(row.get('toi')):
                        continue
                    pid = row['playerId']
                    # Early final boxes can omit starter flags. Official individual
                    # shutouts cannot be inferred from a team shutout or zero GA.
                    if group == 'goalies' and (row.get('starter') is None or
                            (row.get('starter') and row.get('goalsAgainst') == 0 and 'shutouts' not in row)):
                        log = await self.p.nhl(f'player/{pid}/game-log/{season}/2', 300)
                        sources.append(log)
                        for appearance in (log.data or {}).get('gameLog') or []:
                            if not isinstance(appearance, dict):
                                continue
                            if appearance.get('gameId') == gid and appearance.get('teamAbbrev') == team:
                                row = {**row, 'starter': appearance.get('gamesStarted', row.get('starter')),
                                       'shutouts': appearance.get('shutouts')}
                                break
                    players[team, pid] = row
        return players, sources

    async def view(self, date, scope='league', toi_window='last10'):
        if toi_window not in TOI_WINDOWS:
            raise ValueError('Invalid TOI window')
        today = today_et()
        cutoff = min(date, today)
        self.ensure_build(cutoff)
        slate = scope == 'tonight'
        schedule = await self.p.nhl(f'score/{date}', 60 if slate and date == today else 600)
        opponents = {}
        games = []
        if schedule.data is not None:
            for game in schedule.data.get('games', []):
                if game.get('gameScheduleState') in ['PPD', 'CNCL']:
                    continue
                games.append(game)
                for side, other in [('awayTeam', 'homeTeam'), ('homeTeam', 'awayTeam')]:
                    matchup = {'game_id': game['id'], 'opponent': game[other]['abbrev'], 'home': side == 'homeTeam'}
                    if slate and game.get('gameState') in LIVE_STATES | FINAL_STATES:
                        matchup['status'] = 'live' if game['gameState'] in LIVE_STATES else 'final'
                    opponents.setdefault(game[side]['abbrev'], []).append(matchup)
        row = self.cached(cutoff)
        body = json.loads(row[0]) if row and row[0] else None
        finals = [g for g in games if g.get('gameState') in FINAL_STATES] if slate and body else []
        results, sources = {}, [schedule.meta()]
        boxes = await asyncio.gather(*(self.final_stats(g, season_for_date(cutoff)) for g in finals))
        for game, (players, feeds) in zip(finals, boxes):
            results[game['id']] = players
            sources.extend(feed.meta() for feed in feeds)

        def matchups(entry, key):
            for matchup in opponents.get(entry['team'], []):
                stats = results.get(matchup['game_id'], {}).get((entry['team'], entry['id']))
                result = game_result(key, stats)
                yield {**matchup, 'result': result} if result else matchup

        boards = []
        for key, title, period, kind, _ in BOARDS:
            if key in TOI_BOARDS and TOI_BOARDS[key][1] != toi_window:
                continue
            entries = (body or {}).get('entries', {}).get(key, [])
            eligible = [e for e in entries if scope == 'league' or e['team'] in opponents]
            boards.append({'id': key, 'title': title, 'period': period, 'kind': kind,
                           'unit': 'seconds' if key in TOI_BOARDS else 'count',
                           'entries': [{**e, 'matchups': list(matchups(e, key))} for e in top_ten(eligible)]})
        from datetime import datetime, timezone
        return {'date': date, 'season_label': season_label(season_for_date(cutoff)), 'as_of': cutoff, 'scope': scope,
                'toi_window': toi_window, 'boards': boards,
                'build': self.progress.get(cutoff, {'status': 'ready', 'done': 0, 'total': 0}),
                'retrieved_at': datetime.fromtimestamp(row[1], timezone.utc).isoformat() if row and row[1] else None,
                'stale': bool(row and row[0] and (row[3] or time.time() - row[1] >= 21600)),
                'error': row[3] if row and self.progress.get(cutoff, {}).get('status') != 'building' else None,
                'ready': body is not None,
                'schedule_available': schedule.data is not None, 'schedule_stale': schedule.stale,
                'coverage': {k: (body or {}).get(k) for k in ['partial', 'eligible_players', 'skipped_players', 'ambiguous_players', 'roster_coverage', 'roster_total']},
                'refresh_seconds': 60 if slate and date == today and any(
                    g.get('gameState') in LIVE_STATES | {'FUT', 'PRE', 'FINAL'} for g in games) else None,
                'sources': [*(body or {}).get('sources', []), *sources]}
