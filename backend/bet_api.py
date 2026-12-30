"""Local-only read-through sheet mirror. Nothing is sent back to the report."""
import asyncio
import copy
import csv
import json
import logging
import os
import re
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from .bet_context import load_context
from .bet_live import live_board
from .bets import MULTI, SEASON, breakdown, parse_csv, summary
from .providers import TEAM_NAMES
from .service import today_et
from .stats import normalized_name

ROOT = Path(__file__).resolve().parents[1]
REPORT = Path.home() / 'betting_report' / 'betting_analysis'
DB = ROOT / 'data' / 'my-bets.sqlite3'
logger = logging.getLogger(__name__)
INVALID = (csv.Error, ValueError, OSError, OverflowError, httpx.HTTPError)


def sheet_url():
    configured = os.getenv('NHL_BETS_SHEET_URL')
    if configured is not None:
        return configured
    try:
        config = (REPORT / 'run_betting_cron.sh').read_text()
    except OSError:
        return ''
    match = re.search(r'^SYNC_URL="(https://docs\.google\.com/spreadsheets/[^"]+)"', config, re.M)
    return match[1] if match else ''


class Ledger:
    def __init__(self, providers, archive=None, path=DB):
        self.p, self.archive = providers, archive
        self.db = sqlite3.connect(path)
        path.chmod(0o600)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS snapshot (
              id INTEGER PRIMARY KEY CHECK(id=1), source TEXT, updated REAL, tickets TEXT);
            CREATE TABLE IF NOT EXISTS supplemental (
              id INTEGER PRIMARY KEY CHECK(id=1), updated REAL, tickets TEXT);
            CREATE TABLE IF NOT EXISTS mappings (
              leg TEXT PRIMARY KEY, game INTEGER, player INTEGER, team TEXT, resolution TEXT);
        """)
        columns = {r[1] for r in self.db.execute('PRAGMA table_info(mappings)')}
        if 'team' not in columns:
            self.db.execute('ALTER TABLE mappings ADD COLUMN team TEXT')
        if 'resolution' not in columns:
            self.db.execute('ALTER TABLE mappings ADD COLUMN resolution TEXT')
        self.lock = asyncio.Lock()
        self.checked = self.warmed = 0
        self.task = self.ctx = None
        self.raw, self.rows, self.source, self.updated = [], [], '', 0
        self.pending_length = None
        self.warning = None
        self.supplemented_at = None
        row = self.db.execute('SELECT source, updated, tickets FROM snapshot').fetchone()
        if row:
            self.source, self.updated, data = row
            self.raw = json.loads(data)

    async def close(self):
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        self.db.close()

    def replace(self, raw, source, stamp):
        tickets = parse_csv(raw)
        # Published CSV replicas can briefly serve an older, valid prefix.
        # Confirm a missing tail on the next import, but accept grades immediately.
        n = len(tickets)
        if (n < len(self.raw) and tickets == self.raw[:n] and self.pending_length != n
                and any(not t['result'] for t in self.raw[n:])):
            self.pending_length = n
            self.warning = 'The feed omitted recent wagers. Keeping the last import until the next refresh.'
            return
        self.pending_length = None
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO snapshot VALUES(1,?,?,?)',
                            (source, stamp, json.dumps(tickets)))
        self.raw, self.source, self.updated = tickets, source, stamp

    async def sync(self):
        url = sheet_url()
        self.warning = None
        if url:
            try:
                # Independent client so the shared response table never stores the URL or other sports.
                async with httpx.AsyncClient(timeout=8, follow_redirects=True) as client:
                    if urlsplit(url).hostname == 'docs.google.com':
                        url = httpx.URL(url).copy_add_param('_', str(time.time_ns()))
                    res = await client.get(url, headers={'Cache-Control': 'no-cache'})
                    res.raise_for_status()
                    self.replace(res.content, 'Google Sheet', time.time())
                    return
            except INVALID:
                self.warning = 'Sheet unavailable. Showing the latest saved data.'
        try:
            path = Path(os.getenv('NHL_BETS_CSV', REPORT / 'bets.csv')).expanduser()
            stamp = path.stat().st_mtime
            if stamp > self.updated or not self.raw:
                self.replace(path.read_bytes(), 'Local CSV', stamp)
        except INVALID:
            self.warning = 'Could not read a valid sheet or CSV. Retaining the last good import.'

    async def warm(self):
        """Fill the existing NHL cache in the background, with no odds calls."""
        try:
            await asyncio.gather(self.p.stats('skater/summary', SEASON, is_game=False),
                                 self.p.stats('team/goalsbyperiod', SEASON),
                                 *(self.p.nhl(f'club-schedule-season/{team}/{SEASON}', 21600)
                                   for team in TEAM_NAMES))
            today = today_et()
            ctx = await asyncio.to_thread(load_context, self.p.store.path, self.archive, today)
            await asyncio.gather(*(self.p.nhl(f'gamecenter/{gid}/boxscore', 120)
                                   for gid in ctx.missing_boxes(self.raw, today)))
            names = {normalized_name(l['name']) for t in self.raw for l in t['legs'] if l['name']}
            pids = [pid for pid, pair in ctx.names.items() if any(normalized_name(n) in names for n in pair)]
            types = [2, 3] if any(str(g)[4:6] == '03' for g in ctx.games) else [2]
            await asyncio.gather(*(self.p.nhl(f'player/{pid}/game-log/{SEASON}/{kind}', 21600)
                                   for pid in pids for kind in types),
                                 *(self.p.nhl(f'roster/{team}/current', 21600) for team in TEAM_NAMES))
        except Exception:
            logger.warning('Bets context refresh failed. Retaining available NHL history.')

    def join(self):
        overrides = {key: dict(game=g, player=p, team=t, resolution=resolution)
                     for key, g, p, t, resolution in self.db.execute(
                         'SELECT leg,game,player,team,resolution FROM mappings')}
        tickets = copy.deepcopy(self.raw)
        # A direct read of the source tab can cover dates beyond a truncated published feed.
        # The published sheet owns each date once it catches up, including edits and deletions.
        self.supplemented_at = None
        extra = self.db.execute('SELECT updated,tickets FROM supplemental WHERE id=1').fetchone()
        if extra and tickets:
            last = max(t['date'] for t in tickets)
            tail = [t for t in json.loads(extra[1]) if t['date'] > last]
            if tail:
                tickets.extend(tail)
                self.supplemented_at = datetime.fromtimestamp(extra[0], timezone.utc).isoformat()
            else:
                with self.db:
                    self.db.execute('DELETE FROM supplemental WHERE id=1')
        self.rows = self.ctx.join(tickets, overrides)

    async def refresh(self, force=False):
        async with self.lock:
            now = time.monotonic()
            if self.ctx and not force and now-self.checked < 55:
                return
            await self.sync()
            self.ctx = await asyncio.to_thread(load_context, self.p.store.path, self.archive, today_et())
            self.join()
            self.checked = time.monotonic()
            if not self.task or self.task.done() and now-self.warmed > 1800:
                self.warmed = now
                self.task = asyncio.create_task(self.warm())

    def view(self):
        days = {t['date'] for t in self.rows if any(l.get('issue') or l.get('manual') for l in t['legs'])}
        return dict(tickets=self.rows, totals=summary(self.rows), source=self.source, warning=self.warning,
                    supplemented_at=self.supplemented_at,
                    groups={k: breakdown(self.rows, k) for k in ('Market', 'Player', 'Line', 'Day', 'Month', 'Model')},
                    updated=datetime.fromtimestamp(self.updated, timezone.utc).isoformat() if self.updated else None,
                    players={d: self.ctx.players[d] for d in days},
                    games={d: self.ctx.slates[d] for d in days})

    def save(self, ids, player, game, team=None, resolution=None):
        items = {l['id']: (t, l) for t in self.rows for l in t['legs']}
        with self.db:
            for uid in ids:
                if uid not in items:
                    raise HTTPException(409, 'Ticket changed. Refresh and try again.')
                ticket, leg = items[uid]
                day = ticket['date']
                if resolution:
                    allowed = 'void' if ticket['kind'] in MULTI else 'standalone'
                    if resolution != allowed or any(v is not None for v in (game, player, team)):
                        raise HTTPException(422, 'Choose a valid review action for this ticket.')
                    if not leg.get('issue') or leg.get('manual'):
                        raise HTTPException(409, 'This leg has already been reviewed. Refresh and try again.')
                    self.db.execute('INSERT INTO mappings (leg, resolution) VALUES (?, ?)', (uid, resolution))
                    continue
                gid = game
                if leg['name']:
                    choices = [p for p in self.ctx.players[day] if p['id'] == player]
                    if len(choices) != 1:
                        raise HTTPException(422, 'Player must appear once on every selected slate.')
                    gid = choices[0]['game']
                elif (player is not None or not leg['teams'] or
                      not any(g['id'] == gid and (len(leg['teams']) == 2 or (team or leg['teams'][0]) in
                              (g['home'], g['away'])) for g in self.ctx.slates[day])):
                    raise HTTPException(422, 'Choose a compatible game on the ticket date.')
                self.db.execute('INSERT OR REPLACE INTO mappings (leg,game,player,team) VALUES(?,?,?,?)',
                                (uid, gid, player, team))
        self.join()


def local_instance(request):
    local = {'127.0.0.1', 'localhost', '::1'}
    return (not os.environ.get('RENDER') and os.getenv('NHL_BETS_LOCAL') == '1'
            and request.client and request.client.host in local and request.url.hostname in local)


def enabled(request):
    return (local_instance(request)
            and request.headers.get('sec-fetch-site', 'same-origin') in ('same-origin', 'none')
            and (not request.headers.get('origin') or
                 urlsplit(request.headers['origin']).netloc == request.headers.get('host')))


async def ledger(request: Request, response: Response):
    if not enabled(request):
        raise HTTPException(404, 'Unknown API route')
    response.headers['Cache-Control'] = 'no-store'
    state = request.app.state
    if state.bets is None:
        state.bets = Ledger(state.dashboard.p, state.research.path if state.research else None)
    return state.bets


router = APIRouter(prefix='/api/bets', include_in_schema=False)


@router.get('')
async def tickets(service=Depends(ledger)):
    await service.refresh()
    return service.view()


@router.post('/refresh')
async def refresh(service=Depends(ledger)):
    await service.refresh(force=True)
    return service.view()


@router.get('/insights')
async def insights(group: str = 'Market', team: str | None = None, rest: str | None = None,
                   start: str | None = None, end: str | None = None, filters: str = '{}', service=Depends(ledger)):
    await service.refresh()
    through = min(end or today_et(), today_et(), max((t['date'] for t in service.rows), default=today_et()))
    rows = [t for t in service.rows if (not start or t['date'] >= start) and (not end or t['date'] <= end)
            and (not team or team in t['dims'].get('Team', []))
            and (not rest or rest in t['dims'].get('Rest', []))]
    try:
        criteria = json.loads(filters)
        if not isinstance(criteria, dict):
            raise ValueError
    except ValueError:
        raise HTTPException(422, 'Invalid filters')
    rows = [t for t in rows if all(v in t['dims'].get(k, []) for k, v in criteria.items())]
    return dict(summary=summary(rows), groups=breakdown(rows, group),
                comparison=service.ctx.comparison(service.rows, through, team, rest, start))


@router.get('/live')
async def live(service=Depends(ledger)):
    if service.ctx is None:
        await service.refresh()
    return await live_board(service.p, service.rows)


class Mapping(BaseModel):
    ids: list[str]
    player: int | None = None
    game: int | None = None
    team: str | None = None
    resolution: Literal['void', 'standalone'] | None = None


@router.put('/mappings')
async def save(mapping: Mapping, service=Depends(ledger)):
    await service.refresh()
    service.save(mapping.ids, mapping.player, mapping.game, mapping.team, mapping.resolution)
    return service.view()


@router.delete('/mappings/{leg}')
async def remove(leg: str, service=Depends(ledger)):
    await service.refresh()
    with service.db:
        service.db.execute('DELETE FROM mappings WHERE leg=?', (leg,))
    service.join()
    return service.view()
