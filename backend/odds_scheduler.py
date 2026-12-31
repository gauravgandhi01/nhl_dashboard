"""One sequential scheduler per dashboard, sharing the normal request and cache guards."""
from datetime import datetime, timezone
import logging
import os
import time

from . import odds_archive
from .lineup_uploads import ensure_table, uploaded_goalies, uploaded_lineup
from .odds_client import OddsError, key_id, odds_api_keys, odds_client, spending
from .odds_forecast import ET, Slot, allocate, calendar_for, costs, month_bounds, starts, target
from .odds_policy import FAILURE_COOLDOWN, MANUAL_COOLDOWN
from .player_props import eligible
from .providers import starter_for
from .stats import normalized_name

log = logging.getLogger(__name__)


def lineup_signature(data):
    groups = {}
    for name, players in data['sections'].items():
        group = name.lower().replace('1st powerplay unit', 'power play 1').replace('2nd powerplay unit', 'power play 2')
        if group == 'forwards':
            players = players[:6]
        elif group not in ('forward line 1', 'forward line 2', 'defensive pairings') and not group.startswith(
                ('defense pair ', 'power play ')):
            continue
        if players:
            groups[group] = tuple(sorted(normalized_name(p) for p in players))
    return groups


class News:
    def __init__(self):
        self.previous = {}
        self.pending = {}

    def observe(self, store, day, games, now):
        self.pending = {k: at for k, at in self.pending.items() if now-at < 1200}
        current = {}
        goalies = uploaded_goalies(store, day, '').data
        for g in games:
            gid = g['id']
            starters = starter_for(g, goalies)
            for side in ('away', 'home'):
                team = g[side+'Team']['abbrev']
                goalie = starters[side]
                key = (gid, team, 'starter')
                old = self.previous.get(key)
                if goalie['name']:
                    name, status = normalized_name(goalie['name']), goalie['status']
                    current[key] = name, status
                    if old and (old[0] != name or (old[1] != 'Confirmed' and status == 'Confirmed')):
                        self.pending['moneylines', 0] = now
                        self.pending['first-period', gid] = now
                feed = uploaded_lineup(store, team, '')
                if feed.data and not feed.stale:
                    key = (gid, team, 'lines')
                    current[key] = sig = lineup_signature(feed.data)
                    old = self.previous.get(key, {})
                    if any(sig[k] != old[k] for k in sig.keys() & old.keys()):
                        self.pending['props', gid] = now
        self.previous = current


def due_slots(slots, pending, states, now):
    """Collapse overdue work by game. A news trigger can be satisfied by an ordinary refresh."""
    latest, upcoming = {}, {}
    for slot in slots:
        key = slot.feed, slot.gid
        if slot.at <= now:
            latest[key] = slot
        else:
            upcoming.setdefault(key, slot.at)
    result = []
    prices = costs()
    for key in set(latest) | set(pending):
        state = states.get(key)
        fetched, attempted, failed = state or (0, 0, False)
        last = max(fetched or 0, 0 if failed else attempted or 0)
        if last >= pending.get(key, float('inf')):
            pending.pop(key)
        if now-(attempted or 0) < (FAILURE_COOLDOWN if failed else MANUAL_COOLDOWN):
            continue
        if key in latest and latest[key].at > last:
            result.append((latest[key], 'routine'))
        elif key in pending and now-pending[key] >= 60 and upcoming.get(key, float('inf')) > now+300:
            feed, gid = key
            result.append((Slot(int(pending[key]), feed, gid, prices[feed], 2), 'news'))
    return sorted(result, key=lambda row: (row[0].priority, row[0].at, row[0].feed, row[0].gid))


class Scheduler:
    def __init__(self, app):
        self.state = app.state
        self.p = self.state.dashboard.p
        self.client = odds_client(self.p.store)
        self.slots = []
        self.signature = None
        self.news = News()
        self.retry = 0
        self.event_retry = 0
        ensure_table(self.p.store)

    async def replan(self, now, day, games):
        client = self.client
        status = await client.sync_budgets(reconcile=True)
        valid = [k for k in status['keys'] if not k['invalid']]
        if not valid or any(k['used'] is None or k['remaining'] is None for k in valid):
            raise ValueError('Incomplete balances')

        async def fetch(path):
            feed = await self.p.nhl(path, 3600)
            if feed.stale or not feed.data:
                raise ValueError('Incomplete schedule')
            return feed.data

        calendar = await calendar_for(fetch, now)
        calendar[day] = starts(games)
        capacity = status['remaining'] + status['provider_used']
        routine = int(capacity*target())
        news = int(capacity*.075)
        charges = status['buckets']
        # Unattributed provider charges include local use and lost ephemeral ledgers.
        unknown = max(0, status['provider_used'] - sum(charges.values()))
        reserve = max(0, capacity-routine-charges['manual']-charges['news'])
        room = max(0, min(routine-charges['routine'], status['remaining']-reserve))
        override = os.environ.get('NHL_ODDS_DAILY_BUDGET')
        completed = {(feed, gid): max(fetched or 0, 0 if failed else attempted)
                     for feed, gid, fetched, attempted, failed in self.p.store.db.execute(
                         'SELECT feed,game_id,fetched,attempted,failed FROM odds_updates WHERE day=?', (day,))}
        selected = allocate(calendar, now, room, daily_cap=int(override) if override is not None else None,
                            spent_today=status['spent_today'], completed=completed)
        _, end = month_bounds(now)
        tomorrow = (int(now.timestamp())//86400 + 1)*86400
        today = sum(s.cost for s in selected if s.at < tomorrow)
        self.slots = [s for s in selected if datetime.fromtimestamp(s.at, ET).date().isoformat() == day]
        days = (end.date() - now.date()).days
        client.plan = dict(utc_day=now.date().isoformat(), capacity=capacity,
                           ceilings={'routine': routine, 'news': news, 'manual': capacity-routine-news},
                           reserve=capacity-routine, unattributed=unknown, scheduled_today=today,
                           limit=status['spent_today'] + today + reserve//days,
                           projected=status['provider_used'] + sum(s.cost for s in selected),
                           next={}, mode='adaptive')
        if not room:
            client.plan['warning'] = 'Routine allocation exhausted. Remaining credits reserved.'
        elif override is not None and int(override) <= status['spent_today']:
            client.plan['warning'] = 'Daily budget reached.'
        with self.p.store.db as db:
            odds_archive.prune(db)

    async def tick(self):
        now = datetime.now(timezone.utc)
        day = now.astimezone(ET).date().isoformat()
        client = self.client
        if not client.memory.allow(essential=True):
            return
        score = await self.p.nhl('score/'+day, 120)
        if score.stale or not score.data:
            client.plan['warning'] = 'Schedule stale or missing. Paid refreshes deferred.'
            return
        if client.plan.get('warning', '').startswith('Schedule stale'):
            client.plan.pop('warning')
        games = score.data['games']
        signature = (day, int(now.timestamp())//3600, tuple(starts(games).items()), tuple(map(key_id, odds_api_keys())))
        if signature != self.signature and time.time() >= self.retry:
            try:
                await self.replan(now, day, games)
                self.signature = signature
            except Exception:
                log.warning('Odds forecast unavailable. Using conservative pacing for ten minutes.')
                client.plan = {'mode': 'fallback'}
                self.slots = []
                self.signature = None
                self.retry = time.time()+600
        if client.plan.get('mode') == 'fallback':
            return False
        active = [g for g in games if eligible(g)]
        ids = {g['id'] for g in active}
        if not ids:
            self.news = News()
            client.plan['next'] = {}
            return
        self.news.observe(self.p.store, day, active, time.time())
        states = {(feed, gid): (fetched, attempted, failed)
                  for feed, gid, fetched, attempted, failed in self.p.store.db.execute(
                      'SELECT feed,game_id,fetched,attempted,failed FROM odds_updates WHERE day=?', (day,))}
        slots = [s for s in self.slots if not s.gid or s.gid in ids]
        upcoming = {}
        for s in slots:
            if s.at > time.time():
                upcoming.setdefault(s.feed, s.at)
        client.plan['next'] = upcoming
        events = None
        for slot, bucket in due_slots(slots, self.news.pending, states, time.time()):
            if datetime.now(timezone.utc).date() != now.date():
                break
            if slot.gid and slot.gid not in ids:
                continue
            if not client.memory.allow(essential=slot.priority <= 2):
                continue
            token = spending.set(bucket)
            try:
                if slot.feed == 'moneylines':
                    await self.state.moneylines.refresh(day, refresh_after=slot.at)
                    continue
                if events is None:
                    if time.time() < self.event_retry:
                        continue
                    try:
                        events = await client.request('/events')
                        if not isinstance(events, list):
                            raise OddsError('Invalid events')
                    except OddsError:
                        self.event_retry = time.time() + FAILURE_COOLDOWN
                        break
                if slot.feed == 'first-period':
                    await self.state.first_period_odds.refresh(day, game_id=slot.gid,
                                                               refresh_after=slot.at, events=events)
                else:
                    await self.state.player_props.view(day, slot.gid, refresh=True, refresh_after=slot.at,
                                                       events=events, background=True)
            except Exception:
                log.warning('Scheduled %s refresh failed for %s', slot.feed, slot.gid)
            finally:
                spending.reset(token)
