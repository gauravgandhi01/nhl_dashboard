"""Optional pregame adjustments shared by the Props board and Suggested.

Deltas are percentage points for the over. Missing evidence contributes nothing.
"""
import json
import os
import time
from collections import defaultdict
from pathlib import Path
from statistics import median

from .odds_config import REMOVED_BOOKMAKERS
from .player_props import timestamp
from .providers import DFO, parse_goalies, starter_for
from .service import clock_seconds
from .stats import normalized_name, number
from .team_projection import home_probability, team_goals

MODEL = json.loads((Path(__file__).resolve().parents[1] / 'config' / 'prop_model.json').read_text())


def bounded(value, cap):
    return max(-cap, min(cap, value))


def attempt_trend(rows, counts):
    """Isolate volume per minute from changes in deployment."""
    def sample(start, end, minimum):
        pairs = [(n, clock_seconds(row.get('toi'))) for n, row in zip(counts[start:end], rows[start:end])
                 if n is not None and clock_seconds(row.get('toi'))]
        if len(pairs) < minimum:
            return None
        return 3600 * sum(n for n, _ in pairs) / sum(seconds for _, seconds in pairs)

    recent, baseline = sample(0, 5, 4), sample(5, 20, 10)
    if recent is None or not baseline:
        return None
    # 25% more attempts/60 earns one point of probability, capped in either direction.
    return dict(recent=recent, baseline=baseline, delta=bounded(4 * (recent / baseline - 1), 1))


def team_market(total, probability, home):
    if total is None or not 3 <= total <= 10:
        return None
    win = None if probability is None else probability if home else 1 - probability
    goals = team_goals(total, win if win is not None else .5, MODEL['teamSlope'])
    return dict(total=total, win=win, goals=goals, delta=bounded(goals - MODEL['meanGoals'], 1))


def markets(db, day, now):
    """Read the most recent saved pregame book pairs, never synthetic best-side moneylines."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='moneyline_movement'").fetchone():
        return {}
    rows = db.execute('''SELECT game_id,book,away,home,total,last_at FROM moneyline_movement
                         WHERE date=? AND last_at>? AND last_at<=? ORDER BY first_at''', (day, now-3600, now))
    by_game = defaultdict(dict)
    for gid, book, away, home, total, at in rows:
        # Movement history has no per-side size. Never infer Novig depth from a different quote.
        if book == 'novig' or book in REMOVED_BOOKMAKERS:
            continue
        by_game[gid][book] = (home_probability(home, away), number(total), at)
    result = {}
    for gid, books in by_game.items():
        latest = max(row[2] for row in books.values())
        prices = [p for p, _, t in books.values() if p is not None and t == latest]
        totals = [n for _, n, t in books.values() if n is not None and t == latest]
        if totals:
            result[gid] = median(totals), median(prices) if prices else None
    return result


def goalie_effect(starter, team, stats, advanced, cutoff, market):
    status = starter.get('status')
    if status not in {'Confirmed', 'Likely', 'Probable'} or not starter.get('name'):
        return None
    name = normalized_name(starter['name'])
    matches = {r['playerId'] for r in stats if r.get('teamAbbrev') == team
               and r.get('gameDate', '9999') < cutoff and normalized_name(r.get('goalieFullName')) == name}
    if len(matches) != 1:
        return None
    pid = matches.pop()
    seconds, saved = 0, 0
    for row in stats:
        if row.get('playerId') != pid or row.get('gameDate', '9999') >= cutoff:
            continue
        sample = advanced.get((str(pid), str(row.get('gameId'))))
        toi = number(row.get('timeOnIce'))
        if not sample or not toi:
            continue
        xg, goals = number(sample.get('xGoals')), number(sample.get('goals'))
        if xg is not None and goals is not None:
            seconds += toi
            saved += xg - goals
    if seconds < 3 * 3600:
        return None
    # Shrink GSAx/60 toward league average with 10 full games. Avoid overweighting
    # a goalie already reflected in the full-game market.
    effect = bounded(-2 * saved / (10 + seconds/3600), .75)
    if status != 'Confirmed':
        effect *= .5
    if market:
        effect *= .5
    return dict(name=starter['name'], status=status, gsax60=saved * 3600 / seconds, delta=effect)


async def scoring_context(provider, games, day, season, cutoff):
    """No requests for prices, lineups or statistics. Never use postgame starter information."""
    now = time.time()
    games = [g for g in games if g['eligible'] and (timestamp(g['start']) or 0) > now]
    if not games:
        return {}
    store = provider.store
    lines = markets(store.db, day, now)
    url = f'{DFO}/starting-goalies/{day}'
    if os.environ.get('NHL_DFO_LINEUP_MODE') == 'uploaded':
        from .lineup_uploads import uploaded_goalies
        feed = uploaded_goalies(store, day, url)
    else:
        feed = await store.last_good(url, 'Daily Faceoff', parse_goalies, 'Not cached')
    starters = {}
    if isinstance(feed.data, list) and feed.data and -60 <= now - (timestamp(feed.retrieved_at) or 0) < 1200:
        for game in games:
            fixture = dict(startTimeUTC=game['start'], awayTeam={'abbrev': game['away']},
                           homeTeam={'abbrev': game['home']})
            for side, starter in starter_for(fixture, feed.data).items():
                if starter['status'] in {'Confirmed', 'Likely', 'Probable'}:
                    starters[game[side]] = starter
    stats, advanced = [], {}
    if starters:
        stats = (await provider.stats('goalie/summary', season, cache_only=True)).data or []
        ids = {r['playerId'] for r in stats if r.get('teamAbbrev') in starters}
        rows, _ = store.load_moneypuck('goalies', season, list(ids))
        advanced = {(str(r['playerId']), str(r['gameId'])): r for r in rows}
    result = {}
    for game in games:
        line = lines.get(game['game_id'])
        for side, opposing in [('home', 'away'), ('away', 'home')]:
            opponent = game[opposing]
            market = team_market(*line, side == 'home') if line else None
            goalie = goalie_effect(starters.get(opponent, {}), opponent, stats, advanced, cutoff, market)
            result[game[side]] = dict(team=market, goalie=goalie)
    return result
