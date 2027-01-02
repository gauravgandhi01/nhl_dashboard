"""Forward-only paper picks. Never replay today's rules against yesterday's results."""
import asyncio
import json
import time
from collections import defaultdict
from datetime import date, datetime, timezone
from statistics import mean, median

from .odds_fees import american_to_decimal, effective_american
from .player_props import timestamp
from .prop_context import MODEL
from .prop_history import meets_minimum
from .service import clock_seconds, today_et
from .stats import number

FIELDS = {'shots': 'sog', 'assists': 'assists', 'points': 'points', 'goals': 'goals'}
FINAL = {'OFF', 'FINAL', 'OVER'}


def ice_time(rows):
    """Average seconds per appearance, newest five vs the preceding fifteen."""
    toi = [clock_seconds(r.get('toi')) for r in rows[:20]]
    if len(toi) != 20 or not all(toi):
        return None
    return {'recent': mean(toi[:5]), 'baseline': mean(toi[5:])}


def fresh(stamp, now, seconds=3600):
    age = now - (timestamp(stamp) or 0)
    return -60 <= age < seconds


def payout(quote):
    return american_to_decimal(quote.get('effective_price') or quote['price'])


def prices(player, now):
    """Group equivalent half lines. Only pair sides from the same book and source."""
    groups = defaultdict(lambda: {'pairs': {}, 'over': [], 'under': []})
    # Standard pairs replace alternates. Process anytime last so it wins a
    # tie with goals 0.5, matching the Board regardless of provider order.
    for family in sorted(player['markets'], key=lambda key: key == 'anytime'):
        lines = player['markets'][family]
        stat = 'goals' if family == 'anytime' else family
        if stat not in FIELDS:
            continue
        for line in lines:
            point = 0.5 if family == 'anytime' else line['point']
            if point is None or point % 1 != 0.5:
                continue
            group = groups[stat, point]
            by_book = defaultdict(dict)
            for q in line['quotes']:
                if not fresh(q.get('updated_at'), now) or q.get('bet_limit') == 0:
                    continue
                if not meets_minimum(q['price'], q.get('effective_price'), MODEL['minimumOdds']):
                    continue
                if q['bookmaker'] == 'novig' and (
                    (number(q.get('bet_limit')) or 0) * (payout(q) - 1) + 1e-9 < MODEL['novigMinimumWin']
                ):
                    continue
                side = {'yes': 'over', 'no': 'under'}.get(q['side'], q['side'])
                if side not in ('over', 'under'):
                    continue
                by_book[q['bookmaker']][side] = 1 / american_to_decimal(q['price'])
                group[side].append(q)
            for book, pair in by_book.items():
                # Screen the same-source pair, independently of shopping either side.
                # A rejected standard line must not displace a usable alternate.
                total = sum(pair.values())
                if len(pair) != 2 or (total - 1) * 100 > MODEL['maxPairMarginPct'] + 1e-9:
                    continue
                if book not in group['pairs'] or not line.get('alternate'):
                    group['pairs'][book] = pair['over'] / total
    return groups


def evaluate(rows, stat, point, side, group, defense, context=None):
    """An intentionally market-heavy, uncalibrated estimate with bounded adjustments."""
    if len(group['pairs']) < 3 or len(rows) < 20 or not group[side]:
        return
    rank, size = defense.get('rank'), defense.get('eligible', 0)
    if not rank or size < 30:
        return
    direction = 1 if side == 'over' else -1
    matchup = direction * (1 - 2 * (rank - .5) / size)
    if matchup < .25:  # most allowed first, so high ranks support unders
        return
    ice = ice_time(rows)
    if not ice:
        return
    recent, baseline = ice['recent'], ice['baseline']
    usage = direction * (recent / baseline - 1)
    if recent < 12 * 60 or usage < -.05:
        return
    q = max(group[side], key=payout)
    decimal = payout(q)
    if not 1.5 <= decimal <= 3.5:
        return
    threshold = 1 / decimal
    fair_over = median(group['pairs'].values())
    fair = fair_over if side == 'over' else 1 - fair_over
    # Skip deeply off-market prices and spots that would require overcoming substantial vig.
    if not -.01 <= fair - threshold <= .07:
        return
    values = [number(r.get(stat)) for r in rows]
    if any(v is None or v < 0 for v in values):
        return
    hits = [direction * (v - point) > 0 for v in values]
    last10, season = sum(hits[:10]), sum(hits)
    if last10 / 10 < threshold + .08 or season / len(hits) < threshold + .03:
        return
    # Disjoint windows prevent recent games from being counted twice. Shrink short samples.
    prior = MODEL['priorGames']
    previous = (season - last10 + prior * fair) / (len(hits) - 10 + prior)
    form = (last10 + prior * fair) / (10 + prior)
    estimate = (fair + MODEL['earlierWeight'] * (previous - fair) + MODEL['recentWeight'] * (form - fair)
                + MODEL['matchupWeight'] * matchup + MODEL['usageWeight'] * min(MODEL['usageCap'], usage))
    keys = ('attempts',) if stat == 'shots' else ('team', 'goalie')
    factors = {key: context[key] for key in keys if context and context.get(key)}
    estimate += direction * sum(factor['delta'] for factor in factors.values()) / 100
    edge = estimate - threshold
    if edge < .03:
        return
    return dict(market=stat, point=point, side=side, quote=q, fair=fair, books=len(group['pairs']),
                threshold=threshold, estimate=estimate, edge=edge, rank=rank, teams=size,
                hits=season, games=len(rows), last10=last10, toi=round(recent), prior=round(baseline),
                recent=[int(v) for v in values[:10]], version=4, context=factors,
                max_pair_margin_pct=MODEL['maxPairMarginPct'])


def screen(data, rosters, players, appearances, ranks, summary_at, now):
    day = data['date']
    ready = fresh(summary_at, now, 36 * 3600) and len(ranks) >= 30
    report = dict(scanned=0, priced=0, ranks_ready=ready, reason=None)
    if day != today_et():
        report['reason'] = 'history' if day < today_et() else 'future'
        return [], report
    if data.get('schedule_stale') or data.get('error'):
        report['reason'] = 'schedule'
        return [], report
    candidates = []
    for game in data['games'].values():
        if not game['eligible'] or (timestamp(game['start']) or 0) <= now or str(game['game_id'])[4:6] != '02':
            continue
        if game['status'] != 'available' or not fresh(game['retrieved_at'], now):
            continue
        report['priced'] += 1
        if not ready:
            continue
        for pid, player in rosters[game['game_id']].items():
            rows = appearances.get(pid, [])
            if len(rows) < 20 or players[pid]['needs_log'] or player['team'] not in (game['home'], game['away']):
                continue
            if (date.fromisoformat(day) - date.fromisoformat(rows[0]['gameDate'])).days > 10:
                continue
            opp = 'away' if player['team'] == game['home'] else 'home'
            defense = ranks.get(game[opp + '_id'], {})
            report['scanned'] += 1
            for (stat, point), group in prices(player, now).items():
                for side in ('over', 'under'):
                    pick = evaluate(rows, stat, point, side, group, defense.get('shots' if stat == 'shots' else 'goals', {}),
                                    players[pid].get('context'))
                    if pick:
                        candidates.append(dict(pick, day=day, game_id=game['game_id'], start=game['start'],
                                               away=game['away'], home=game['home'], team=player['team'],
                                               player_id=player['id'], name=player['name'], opponent=game[opp]))
    return sorted(candidates, key=lambda p: -p['edge']), report


def record(db, candidates, now):
    # Candidates arrive strongest first. Unique keys keep the first pick per game and player.
    saved_at = datetime.fromtimestamp(now, timezone.utc).isoformat()
    with db:
        for pick in candidates:
            if (timestamp(pick['start']) or 0) <= now or not fresh(pick['quote']['updated_at'], now):
                continue
            db.execute('''INSERT OR IGNORE INTO prop_suggestions(day, game_id, player_id, snapshot)
                          VALUES (?,?,?,?)''',
                       (pick['day'], pick['game_id'], pick['player_id'],
                        json.dumps(dict(pick, saved_at=saved_at))))


def saved_pick(body):
    """Keep the original decision and quote. V1 omitted the pregame Novig fee."""
    pick = json.loads(body)
    quote = pick['quote']
    if pick['version'] == 1 and quote['bookmaker'] == 'novig':
        fees = {'novig': {'type': 'contract_taker', 'coefficient': .03}}
        quote['effective_price'] = effective_american('novig', quote['price'], fees)
        pick['threshold'] = 1 / payout(quote)
        pick['edge'] = pick['estimate'] - pick['threshold']
    return pick


def grade(pick, box):
    """Unknown or incomplete final data stays open. A DNP is never an under win."""
    if box.get('id') != pick['game_id']:
        return
    if (box.get('gameScheduleState') in ('PPD', 'CNCL')
            or (box.get('gameDate') and pick.get('day') and box['gameDate'] != pick['day'])):
        return 'void', None, 0
    if box.get('gameState') not in FINAL:
        return
    if any((box.get(side + 'Team') or {}).get('abbrev') != pick[side] for side in ('home', 'away')):
        return
    team = 'homeTeam' if pick['team'] == pick['home'] else 'awayTeam'
    stats = (box.get('playerByGameStats') or {}).get(team) or {}
    skaters = {r['playerId']: r for group in ('forwards', 'defense') for r in (stats.get(group) or [])
               if r.get('playerId')}
    row = skaters.get(pick['player_id'])
    if row is None:
        if len(skaters) >= 18 and stats.get('forwards') and stats.get('defense'):
            return 'void', None, 0
        return
    seconds = clock_seconds(row.get('toi'))
    if seconds is None:
        return
    if not seconds:
        return 'void', None, 0
    actual = number(row.get(FIELDS[pick['market']]))
    if actual is None or not actual.is_integer() or actual < 0:
        return
    win = (actual > pick['point']) == (pick['side'] == 'over')
    return ('win' if win else 'loss'), int(actual), (payout(pick['quote']) - 1 if win else -1)


async def settle(provider, now):
    db = provider.store.db
    pending = [saved_pick(body) for body, in db.execute(
        'SELECT snapshot FROM prop_suggestions WHERE result IS NULL ORDER BY day')]

    async def check(pick):
        if (timestamp(pick['start']) or 0) > now:
            return
        feed = await provider.nhl(f"gamecenter/{pick['game_id']}/boxscore", 300)
        result = grade(pick, feed.data or {})
        if result:
            with db:
                db.execute('''UPDATE prop_suggestions SET result=?, actual=?, units=?
                              WHERE game_id=? AND result IS NULL''', (*result, pick['game_id']))

    await asyncio.gather(*(check(pick) for pick in pending))


async def track(provider, data, rosters, players, appearances, ranks, summary_at, *, read_only=False):
    db = provider.store.db
    db.execute('''CREATE TABLE IF NOT EXISTS prop_suggestions (
        day TEXT NOT NULL, game_id INTEGER PRIMARY KEY, player_id INTEGER NOT NULL,
        snapshot TEXT NOT NULL, result TEXT, actual INTEGER, units REAL, UNIQUE(day, player_id))''')
    candidates, report = screen(data, rosters, players, appearances, ranks, summary_at, time.time())
    if not read_only:
        if candidates:
            record(db, candidates, time.time())
        await settle(provider, time.time())
    picks = []
    for body, result, actual, units in db.execute(
            'SELECT snapshot,result,actual,units FROM prop_suggestions ORDER BY day DESC, game_id'):
        pick = dict(saved_pick(body), result=result, actual=actual, units=units)
        if pick['day'] == data['date'] and not result:
            gid = pick['game_id']
            game = data['games'].get(str(gid))
            player = rosters.get(gid, {}).get(str(pick['player_id']))
            if (game and game['eligible'] and game['status'] == 'available' and player
                    and fresh(game['retrieved_at'], time.time()) and not data.get('schedule_stale')):
                group = prices(player, time.time()).get((pick['market'], pick['point']))
                if group:
                    pick['current'] = max(group[pick['side']], key=payout, default=None)
                    pick['qualifies'] = any(all(c[k] == pick[k] for k in
                                                ('game_id', 'player_id', 'market', 'point', 'side'))
                                            for c in candidates)
        picks.append(pick)
    return dict(report, picks=picks)
