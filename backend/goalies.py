"""Current-roster goalie windows for the goalies tab."""
from __future__ import annotations

import asyncio
import json
import time
from collections import defaultdict
from datetime import datetime, timezone

from .players import PLAYERS_TTL, team_logo
from .providers import TEAM_NAMES, starter_for
from .service import display_name, game_info, latest_sources, today_et
from .stats import (goalie_profiles, goalie_league_ranks, goalie_windows, normalized_name,
                    season_for_date, season_label)

SNAPSHOT_VERSION = 3


def _ensure(db):
    db.execute('''CREATE TABLE IF NOT EXISTS goalie_dashboards (
        date TEXT PRIMARY KEY, body TEXT, fetched REAL, error TEXT)''')
    db.commit()


async def goalies_dashboard(p, date):
    cutoff = min(date, today_et())
    cache_enabled = True
    now = time.time()
    try:
        _ensure(p.store.db)
        row = p.store.db.execute('SELECT body, fetched FROM goalie_dashboards WHERE date=?', (date,)).fetchone()
        if row and row[0] and now - row[1] < PLAYERS_TTL:
            body = json.loads(row[0])
            if body.get('version') == SNAPSHOT_VERSION and body.get('as_of') == cutoff:
                body['retrieved_at'] = datetime.fromtimestamp(row[1], timezone.utc).isoformat()
                body['cache_status'] = 'cached'
                return body
    except (AttributeError, TypeError):
        cache_enabled = False
    season = season_for_date(date)
    scores, advanced, per_game, starting = await asyncio.gather(
        p.nhl(f'score/{date}', 600),
        p.mp('goalies', season),
        p.stats('goalie/summary', season),
        p.goalies(date))
    sources = [scores, advanced, per_game, starting]
    schedule_available = isinstance(scores.data, dict) and isinstance(scores.data.get('games'), list)
    games = []
    if schedule_available:
        games = sorted(
            [g for g in scores.data['games'] if g.get('gameScheduleState') not in ['PPD', 'CNCL']],
            key=lambda g: g.get('startTimeUTC', ''))
    result = {
        'version': SNAPSHOT_VERSION, 'date': date, 'as_of': cutoff, 'goalies': [],
        'games': [game_info(game, starting.data if isinstance(starting.data, list) else []) for game in games],
        'periods': [{'season_label': season_label(season), 'previous_season': False}],
        'sources': [], 'error': None, 'schedule_available': schedule_available,
        'schedule_stale': bool(scores.stale) and schedule_available, 'partial': False,
    }
    if per_game.data is None:
        result['error'] = 'Goalie statistics are unavailable.'
        result['sources'] = latest_sources(sources)
        return result
    profiles = goalie_profiles(per_game.data, advanced.data, cutoff, season)
    ranks = goalie_league_ranks(profiles)
    teams = sorted(TEAM_NAMES)
    roster_feeds = await asyncio.gather(*(p.nhl(f'roster/{abbrev}/current', 3600) for abbrev in teams))
    sources.extend(roster_feeds)
    identities = {}
    for abbrev, feed in zip(teams, roster_feeds):
        for player in (feed.data or {}).get('goalies', []):
            identities.setdefault(player['id'], []).append((abbrev, player, feed))
    by_team = defaultdict(list)
    starters = {}
    dfo_rows = starting.data if isinstance(starting.data, list) else []
    for game in games:
        starters[game['id']] = starter_for(game, dfo_rows)
        for side, other in [('away', 'home'), ('home', 'away')]:
            team, opp = game[side + 'Team'], game[other + 'Team']
            by_team[team['abbrev']].append({
                'game_id': game['id'], 'opponent': opp['abbrev'], 'home': side == 'home',
                'logo': team_logo(team['abbrev'], team),
                'opponent_logo': opp.get('darkLogo') or opp.get('logo'),
                'starter': starters[game['id']][side],
            })
    ambiguous = 0
    for pid, candidates in identities.items():
        if len(candidates) != 1:
            ambiguous += 1
            continue
        abbrev, player, roster = candidates[0]
        name = f"{display_name(player.get('firstName'))} {display_name(player.get('lastName'))}".strip()
        windows = profiles.get(pid)
        if not windows or not windows['season']['games']:
            continue
        slots = by_team.get(abbrev) or [None]
        for slot in slots:
            status = None
            if slot and slot['starter'].get('name') and slot['starter'].get('status') in ['Confirmed', 'Likely']:
                if normalized_name(slot['starter']['name']) == normalized_name(name):
                    status = slot['starter']['status']
            result['goalies'].append({
                'id': pid, 'name': name, 'team': abbrev,
                'logo': slot['logo'] if slot else team_logo(abbrev),
                'game_id': slot['game_id'] if slot else None,
                'opponent': slot['opponent'] if slot else None,
                'home': slot['home'] if slot else None,
                'opponent_logo': slot['opponent_logo'] if slot else None,
                'starter_status': status, 'season_label': season_label(season), 'windows': windows, 'ranks': ranks[pid],
                'stats_source': per_game.meta(), 'advanced_source': advanced.meta(),
                'roster_source': roster.meta(),
            })
    result['partial'] = ambiguous > 0 or any(feed.data is None for feed in roster_feeds) or advanced.data is None
    result['ambiguous_goalies'] = ambiguous
    result['roster_coverage'] = sum(feed.data is not None for feed in roster_feeds)
    result['roster_total'] = len(teams)
    result['sources'] = latest_sources(sources)
    result['retrieved_at'] = datetime.fromtimestamp(now, timezone.utc).isoformat()
    result['cache_status'] = 'fresh'
    if cache_enabled:
        p.store.db.execute(
            'INSERT OR REPLACE INTO goalie_dashboards (date, body, fetched, error) VALUES (?, ?, ?, NULL)',
            (date, json.dumps(result), now))
        p.store.db.commit()
        from .retention import compact
        compact(p.store)
    return result
