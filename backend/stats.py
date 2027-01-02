from __future__ import annotations

import math
import unicodedata
from collections import defaultdict
from datetime import date, timedelta


def number(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (ValueError, TypeError):
        return None


def total(rows, key):
    values = [number(r.get(key)) for r in rows]
    return sum(values) if values and all(v is not None for v in values) else None


def ratio(a, b, scale=1):
    return a / b * scale if a is not None and b is not None and b > 0 else None


def recent(rows, window):
    ordered = sorted(rows, key=lambda r: (str(r.get('gameDate', '')), str(r.get('gameId', ''))), reverse=True)
    return ordered[:10] if window == 'last10' else ordered


def normalized_name(value):
    return ''.join(c for c in unicodedata.normalize('NFKD', value or '').lower() if c.isalnum())


def match_player(name, players):
    matches = [p for p in players if normalized_name(p['name']) == normalized_name(name)]
    return matches[0]['id'] if len(matches) == 1 else None


def team_summary(rows):
    n = len(rows)
    return {
        'games': n,
        'wins': total(rows, 'wins'), 'losses': total(rows, 'losses'), 'ot_losses': total(rows, 'otLosses'),
        'gf': ratio(total(rows, 'goalsFor'), n), 'ga': ratio(total(rows, 'goalsAgainst'), n),
        'sf': ratio(total(rows, 'shotsForPerGame'), n), 'sa': ratio(total(rows, 'shotsAgainstPerGame'), n),
        'pp': ratio(total(rows, 'powerPlayGoalsFor'), total(rows, 'ppOpportunities'), 100),
        'pk': None if ratio(total(rows, 'ppGoalsAgainst'), total(rows, 'timesShorthanded')) is None
              else (1 - ratio(total(rows, 'ppGoalsAgainst'), total(rows, 'timesShorthanded'))) * 100,
    }


def advanced_summary(rows):
    return {'games': len(rows),
            'xgf60': ratio(total(rows, 'xGoalsFor'), total(rows, 'iceTime'), 3600),
            'xga60': ratio(total(rows, 'xGoalsAgainst'), total(rows, 'iceTime'), 3600),
            'xgf_pct': share(rows, 'xGoalsFor', 'xGoalsAgainst'),
            'cf_pct': share(rows, 'shotAttemptsFor', 'shotAttemptsAgainst')}


def share(rows, a, b):
    x, y = total(rows, a), total(rows, b)
    return ratio(x, x + y, 100) if x is not None and y is not None else None


def goalie_summary(rows, advanced):
    xg, goals = total(advanced, 'xGoals'), total(advanced, 'goals')
    return {'games': len(rows), 'sv': ratio(total(rows, 'saves'), total(rows, 'shotsAgainst')),
            'gaa': ratio(total(rows, 'goalsAgainst'), total(rows, 'timeOnIce'), 3600),
            'gsax': xg - goals if xg is not None and goals is not None else None,
            'advanced_games': len(advanced)}


def season_label(season):
    return f'{str(season)[:4]}-{str(season)[6:]}'


def card_team_stats(row):
    row = row or {}
    return {'games': number(row.get('gamesPlayed')), 'gf': number(row.get('goalsForPerGame')),
            'ga': number(row.get('goalsAgainstPerGame')), 'sf': number(row.get('shotsForPerGame')),
            'pp': number(row['powerPlayPct']) * 100 if number(row.get('powerPlayPct')) is not None else None}


def league_ranks(teams, metrics, lower=()):
    """Competition ranks from the full league; missing/zero-game teams stay unranked."""
    result = {team: {} for team in teams}
    for metric in metrics:
        values = {team: number(stats.get(metric)) for team, stats in teams.items()
                  if (number(stats.get('games')) or 0) > 0}
        values = {team: value for team, value in values.items() if value is not None}
        for team in teams:
            value = values.get(team)
            rank = None if value is None else 1 + sum(
                other < value if metric in lower else other > value for other in values.values())
            result[team][metric] = {'rank': rank, 'eligible': len(values)}
    return result


def _player_id(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def goalie_windows(rows, advanced, cutoff, season=None):
    """Pregame appearances, with NHL minutes aligned to each usable MoneyPuck game."""
    season = season or season_for_date(cutoff)
    grouped = {}
    for row in rows or []:
        gid = str(row.get('gameId'))
        if (not in_season(gid, season) or gid[4:6] != '02' or not row.get('gameDate')
                or row['gameDate'] >= cutoff or (number(row.get('timeOnIce')) or 0) <= 0):
            continue
        if grouped.setdefault(gid, row) != row:
            grouped[gid] = None
    games = recent([r for r in grouped.values() if r], 'season')
    mp = defaultdict(list)
    for row in advanced or []:
        if row.get('situation', 'all') == 'all':
            mp[str(row.get('gameId'))].append(row)
    windows = {}
    for window, sample in [('last5', games[:5]), ('last10', games[:10]), ('season', games)]:
        matched, seconds = [], 0
        for game in sample:
            options = mp[str(game['gameId'])]
            if len(options) != 1 or any(number(options[0].get(k)) is None for k in ('xGoals', 'goals')):
                continue
            matched.append(options[0])
            seconds += number(game['timeOnIce'])
        summary = goalie_summary(sample, matched)
        if advanced is None:
            summary['advanced_games'] = None
        windows[window] = {
            **summary,
            'advanced_minutes': seconds / 60 if seconds else None,
            'gsax60': ratio(summary['gsax'], seconds, 3600),
            # Ten neutral 60-minute games, matching the prop model's shrinkage.
            'adjusted_gsax60': ratio(summary['gsax'], seconds + 36000, 3600),
            'starts': total(sample, 'gamesStarted'),
            'wins': total(sample, 'wins'),
            'losses': total(sample, 'losses'),
            'ot_losses': total(sample, 'otLosses'),
            'shutouts': total(sample, 'shutouts'),
            'saves': total(sample, 'saves'),
            'shots_against': total(sample, 'shotsAgainst'),
            'goals_against': total(sample, 'goalsAgainst'),
        }
    base, last = windows['season'], windows['last5']
    day = date.fromisoformat(cutoff)
    since = (day - timedelta(days=7)).isoformat()
    week = [r for r in games if r['gameDate'] >= since]
    base.update(
        rest_days=(day - date.fromisoformat(games[0]['gameDate'])).days - 1 if games else None,
        starts_7d=total(week, 'gamesStarted') if week else (0 if games else None),
        shots_7d=total(week, 'shotsAgainst') if week else (0 if games else None),
        trend_5=last['gsax60'] - base['gsax60']
        if last['advanced_games'] == 5 and base['advanced_games'] > 5 else None,
    )
    return windows


def goalie_profiles(rows, advanced, cutoff, season):
    def group(records):
        result = defaultdict(list)
        for row in records or []:
            pid = _player_id(row.get('playerId'))
            if pid is not None:
                result[pid].append(row)
        return result

    mp = group(advanced)
    return {pid: goalie_windows(games, mp[pid] if advanced is not None else None, cutoff, season)
            for pid, games in group(rows).items()}


def goalie_league_ranks(profiles):
    """Use all NHL goalies, including those off the slate or no longer on a roster."""
    stats = {}
    for pid, windows in profiles.items():
        base = windows['season']
        qualified = base['games'] >= 5
        covered = (base['advanced_games'] or 0) >= 5
        stats[pid] = {'games': base['games'] if qualified else 0, 'sv': base['sv'], 'gaa': base['gaa'],
                      **{k: base[k] if covered else None for k in ('gsax', 'gsax60', 'adjusted_gsax60')}}
    return league_ranks(stats, ['sv', 'gaa', 'gsax', 'gsax60', 'adjusted_gsax60'], lower={'gaa'})


def last_five(games, team_id):
    completed = [g for g in games if g.get('gameType') == 2 and g.get('gameState') in ['OFF', 'FINAL']]
    completed.sort(key=lambda g: (g.get('gameDate', ''), g['id']), reverse=True)
    form = []
    for game in completed[:5]:
        ours = 'homeTeam' if game['homeTeam']['id'] == team_id else 'awayTeam'
        theirs = 'awayTeam' if ours == 'homeTeam' else 'homeTeam'
        gf, ga = game[ours].get('score'), game[theirs].get('score')
        if gf is None or ga is None:
            continue
        result = 'W' if gf > ga else 'OTL' if game.get('gameOutcome', {}).get('lastPeriodType') in ['OT', 'SO'] else 'L'
        form.append({'game_id': game['id'], 'result': result, 'date': game['gameDate'],
                     'goals_for': gf, 'goals_against': ga,
                     'opponent': game[theirs]['abbrev'], 'home': ours == 'homeTeam', 'starting_goalie': None})
    return list(reversed(form))


def card_goalie(starter, roster, profiles, ranks):
    players = [{'id': p['id'], 'name': f"{p.get('firstName', {}).get('default', '')} {p.get('lastName', {}).get('default', '')}"}
               for p in roster]
    matched = match_player(starter.get('name'), players) if starter.get('name') else None
    def appearances(player):
        return profiles.get(player['id'], {}).get('season', {}).get('games', 0)

    candidates = [p for p in players if appearances(p)]
    chosen = next((p for p in players if p['id'] == matched), None)
    if starter.get('name') and chosen is None:
        return {'name': starter['name'], 'basis': starter['status'], 'stats': {}, 'advanced_games': 0, 'ranks': {}}
    if chosen is None:
        chosen = max(candidates, key=appearances, default=None)
    if chosen is None:
        return {'name': None, 'basis': 'Not announced', 'stats': {}, 'advanced_games': 0, 'ranks': {}}
    stats = profiles.get(chosen['id'], {}).get('season', {})
    return {'name': chosen['name'], 'basis': starter['status'] if matched else 'Roster leader',
            'stats': stats, 'advanced_games': stats.get('advanced_games'),
            'ranks': ranks.get(chosen['id'], {})}


def season_for_date(value):
    year = int(value[:4]) - (int(value[5:7]) < 7)
    return year * 10000 + year + 1


def in_season(game_id, season):
    return str(game_id)[:4] == str(season)[:4]


def rest_context(games, selected):
    # Scheduled intervening games count for future rest, even if not played yet.
    prior = [g for g in games if g.get('gameDate', '') < selected and g.get('gameScheduleState') != 'PPD']
    if not prior:
        return {'days': None, 'back_to_back': False}
    previous = max(g['gameDate'] for g in prior)
    days = max(0, (date.fromisoformat(selected) - date.fromisoformat(previous)).days - 1)
    return {'days': days, 'back_to_back': days == 0}
