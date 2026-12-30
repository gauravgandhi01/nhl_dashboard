"""Provisional leg progress. No writes to the ledger or sheet."""
import asyncio
from math import floor

from .bet_context import FINAL
from .service import nhl_score_feed, first_period_result, game_info

LIVE = {'LIVE', 'CRIT'}
FIELDS = {'Shots': 'sog', 'Points': 'points', 'Assists': 'assists', 'Anytime goal': 'goals'}


def progress(leg, game, players):
    if leg.get('issue'):
        return leg['issue']
    if game is None:
        return 'Score unavailable'
    state = game['gameState']
    if game.get('gameScheduleState') in ('PPD', 'CNCL', 'CANCELED', 'CANCELLED'):
        return 'Postponed / canceled'
    if state not in LIVE | FINAL:
        return 'Upcoming' if state in ('FUT', 'PRE') else 'Delayed'
    market, line = leg['market'], leg['line']
    desc = game.get('periodDescriptor') or {}
    period = desc.get('number') or game.get('period')
    done = state in FINAL
    scores = {game[s]['abbrev']: game[s].get('score') for s in ('awayTeam', 'homeTeam')}
    pid = leg.get('pid')
    if market in FIELDS:
        value = players.get(pid, {}).get(FIELDS[market])
        if value is None:
            return 'Player stats pending'
        if market == 'Anytime goal':
            line = .5
    elif market in ('First goal', 'Nth goal', 'OT winner'):
        goals = [g for g in game.get('goals') or []
                 if (g.get('periodDescriptor') or {}).get('periodType') != 'SO']
        if market == 'OT winner':
            goals = [g for g in goals if (g.get('periodDescriptor') or {}).get('periodType') == 'OT'
                     or ((g.get('periodDescriptor') or {}).get('number') or g.get('period') or 0) > 3]
        n = int(line or 1)
        if len(goals) < n or not goals[n-1].get('playerId'):
            return 'Awaiting grade' if done else 'Waiting for goal'
        return 'Scored' if goals[n-1]['playerId'] == pid else 'Other scorer'
    elif None in scores.values():
        return 'Score pending'
    elif market == '1P total':
        first = first_period_result(game)
        if first:
            done, value = True, sum(first.values())
        elif period == 1 and not done:
            value = sum(scores.values())
        else:
            return 'Period stats pending'
    elif market == 'Game total':
        value = sum(scores.values())
    elif market == 'Team total':
        value = scores.get(leg['team'])
    else:
        if market == 'Regulation ML' and ((period or 0) > 3 or desc.get('periodType') in ('OT','SO')
                or (game.get('gameOutcome') or {}).get('lastPeriodType') in ('OT', 'SO')):
            return 'Tied after regulation'
        if leg['team'] not in scores:
            return 'Check team'
        margin = 2*scores[leg['team']] - sum(scores.values())
        if market == 'Puck line':
            return f'Margin {margin:+d} · ' + ('Covering' if margin + line > 0 else
                                               'Push line' if margin + line == 0 else 'Behind line')
        return f'Leading by {margin}' if margin > 0 else f'Trailing by {-margin}' if margin < 0 else 'Tied'
    if value is None:
        return 'Stats pending'
    if leg['direction'] == 'U':
        return f'{value} · ' + ('Under' if value < line else 'On line' if value == line else 'Over')
    target = floor(line) + 1
    suffix = 'Reached' if value >= target else ('On line' if value == line else 'Short') if done else f'Needs {target-value}'
    return f'{value} / {target} · {suffix}'


async def live_board(providers, tickets):
    legs = [l for t in tickets if not t['result'] for l in t['legs'] if not l.get('resolution')]
    wanted = {l['game']['id']: l['game']['date'] for l in legs if 'game' in l}
    feeds = await asyncio.gather(*(nhl_score_feed(providers, day) for day in set(wanted.values())))
    games, boxes = {}, {}
    stale = any(f.stale or not f.data for f in feeds)
    for feed in feeds:
        for g in (feed.data or {}).get('games', []):
            if g.get('id') in wanted:
                games[g['id']] = g

    async def box(gid):
        g = games[gid]
        feed = await providers.nhl(f'gamecenter/{gid}/boxscore', 15 if g['gameState'] in LIVE else 120)
        data = feed.data or {}
        stats = data.get('playerByGameStats') or {}
        if (data.get('id') != gid or not stats or
                any((data.get(k) or {}).get('abbrev') != g[k]['abbrev'] for k in ('awayTeam', 'homeTeam'))):
            return True
        boxes[gid] = {p['playerId']: p for team in stats.values() for key in ('forwards', 'defense')
                      for p in team.get(key, []) if p.get('playerId')}
        return feed.stale

    needed = {l['game']['id'] for l in legs if l.get('pid') and l['market'] in FIELDS}
    flags = await asyncio.gather(*(box(gid) for gid in needed & games.keys()
                                   if games[gid]['gameState'] in LIVE | FINAL))
    updates = {}
    for l in legs:
        gid = l.get('game', {}).get('id')
        updates[l['id']] = progress(l, games.get(gid), boxes.get(gid, {}))
    cards = {gid: {**game_info(g, None), 'period_type': (g.get('periodDescriptor') or {}).get('periodType')}
             for gid, g in games.items()}
    return dict(games=cards, updates=updates,
                stale=stale or any(flags) or len(games) < len(wanted),
                seconds=20 if any(g['gameState'] in LIVE for g in games.values()) else 60)
