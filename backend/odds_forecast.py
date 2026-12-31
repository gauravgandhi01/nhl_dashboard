"""Plan paid refreshes against an Eastern schedule and a UTC monthly allowance."""
import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
import json
import os
from typing import NamedTuple
from zoneinfo import ZoneInfo

import httpx

from .odds_client import request_cost
from .odds_config import market_params
from .odds_policy import INACTIVE_SCHEDULE_STATES
from .player_props import MARKETS, BOOKS
from .providers import WEB

ET = ZoneInfo('America/New_York')
UTC = timezone.utc
BASE = (660, 900, 1080)
PERIOD = (120, 90, 60, 45, 30, 25, 20, 15, 10, 5)
PROPS = (120, 90, 60, 30, 15, 5)


class Slot(NamedTuple):
    at: int
    feed: str
    gid: int
    cost: int
    priority: int


def costs():
    return {'moneylines': request_cost('/odds', market_params({'markets': 'h2h,totals'})),
            'first-period': request_cost('/events/id/odds', market_params({'markets': 'totals_p1'})),
            'props': request_cost('/events/id/odds', {'markets': ','.join(MARKETS), 'bookmakers': ','.join(BOOKS)})}


def month_bounds(now):
    start = now.astimezone(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return start, (start + timedelta(days=32)).replace(day=1)


def starts(games):
    return {int(g['id']): int(datetime.fromisoformat(g['startTimeUTC'].replace('Z', '+00:00')).timestamp())
            for g in games if g.get('gameScheduleState') not in INACTIVE_SCHEDULE_STATES}


def day_slots(day, games, prices):
    if not games:
        return
    midnight = datetime.fromisoformat(day).replace(tzinfo=ET)
    # Iterate absolute instants to handle both DST transitions.
    for at in range(int(midnight.timestamp()), max(games.values()), 300):
        local = datetime.fromtimestamp(at, ET)
        minute = local.hour * 60 + local.minute
        near = min((start-at)//60 for start in games.values() if start > at)
        if near <= 120:
            rank = 0 if near <= 5 else 2 if near <= 30 else 4
        elif minute % (60 if minute < 540 else 15) == 0:
            rank = 8 if minute < 540 else 6
        elif minute >= 540:
            rank = 12
        else:
            continue
        yield Slot(at, 'moneylines', 0, prices['moneylines'], rank)
    for gid, start in games.items():
        anchors = {int((midnight + timedelta(minutes=m)).timestamp()) for m in BASE}
        for feed, offsets, extras in [('first-period', PERIOD, range(35, 121, 5)),
                                      ('props', PROPS, (45, 10, 75, 105, 180))]:
            standard = anchors | {start - n*60 for n in offsets}
            optional = {start - n*60 for n in extras}
            for at in sorted(standard | optional):
                if not midnight.timestamp() <= at < start:
                    continue
                left = (start-at)//60
                if at in standard:
                    rank = 0 if left <= 5 else 1 if left <= 15 else 3 if left <= 45 else 5 if left <= 120 else 7
                else:
                    rank = 10 if feed == 'props' and left in (45, 10) else 11 if feed == 'props' else 13
                yield Slot(at, feed, gid, prices[feed], rank)


def target():
    value = float(os.environ.get('NHL_ODDS_TARGET_UTILIZATION', '.825'))
    if not 0 < value <= .925:
        raise ValueError('NHL_ODDS_TARGET_UTILIZATION must leave at least 7.5% for news')
    return value


def allocate(calendar, now, allowance, *, daily_cap=None, spent_today=0, completed=None):
    """Keep the latest missed slot only. Rank closing observations ahead of earlier work."""
    start, end = month_bounds(now)
    prices = costs()
    completed = completed or {}
    today = now.astimezone(ET).date().isoformat()
    past = {}
    candidates = []
    for day, games in sorted(calendar.items()):
        if day < today:
            continue
        for slot in day_slots(day, games, prices):
            if slot.at >= end.timestamp() or slot.at < start.timestamp():
                continue
            if slot.at < now.timestamp():
                if (day == today and (games.get(slot.gid) or max(games.values())) > now.timestamp()
                        and slot.at > completed.get((slot.feed, slot.gid), 0)
                        and slot.priority < 10):
                    past[slot.feed, slot.gid] = slot
            else:
                candidates.append(slot)
    candidates.extend(past.values())
    # Stable tie break spreads partial tiers across the month.
    candidates.sort(key=lambda s: (s.priority, ((s.at // 300 + s.gid)*2654435761) % 65537))
    selected, daily = [], Counter()
    current_day = int(now.timestamp()) // 86400
    daily[current_day] = spent_today
    for s in candidates:
        stamp = max(current_day, s.at // 86400)
        if s.cost > allowance or (daily_cap is not None and daily[stamp]+s.cost > daily_cap):
            continue
        allowance -= s.cost
        daily[stamp] += s.cost
        selected.append(s)
    return sorted(selected)


async def calendar_for(fetch, now):
    _, end = month_bounds(now)
    cursor = now.astimezone(ET).date()
    last = end.astimezone(ET).date()
    result = {}
    while cursor <= last:
        data = await fetch('schedule/' + cursor.isoformat())
        for day in data['gameWeek']:
            result[day['date']] = starts(day['games'])
        for _ in range(7):
            if cursor > last:
                break
            if cursor.isoformat() not in result:
                raise ValueError('Incomplete NHL schedule')
            cursor += timedelta(days=1)
    return result


def summary(slots):
    daily, feeds = Counter(), Counter()
    for s in slots:
        daily[datetime.fromtimestamp(s.at, UTC).date().isoformat()] += s.cost
        feeds[s.feed] += s.cost
    return dict(total=sum(feeds.values()), by_feed=feeds, by_day=daily, peak=max(daily.values(), default=0))


async def main():
    parser = argparse.ArgumentParser(description='Forecast a UTC month. No API keys or paid requests.')
    parser.add_argument('month', help='YYYY-MM')
    parser.add_argument('--capacity', type=int, default=27000)
    args = parser.parse_args()
    now = datetime.fromisoformat(args.month + '-01').replace(tzinfo=UTC)
    async with httpx.AsyncClient(timeout=20) as http:
        async def fetch(path):
            result = await http.get(f'{WEB}/{path}')
            result.raise_for_status()
            return result.json()
        calendar = await calendar_for(fetch, now)
    override = os.getenv('NHL_ODDS_DAILY_BUDGET')
    baseline = [s for s in allocate(calendar, now, 10**9) if s.priority < 10]
    selected = allocate(calendar, now, int(args.capacity * target()),
                        daily_cap=int(override) if override is not None else None)
    print(json.dumps(dict(capacity=args.capacity, target=target(), baseline=summary(baseline),
                          planned=summary(selected)), indent=2))


if __name__ == '__main__':
    import asyncio
    asyncio.run(main())
