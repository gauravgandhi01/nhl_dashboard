"""Local first-period research store. No odds client or dashboard retention jobs."""

import argparse
import asyncio
import json
import sqlite3
import time
from collections import defaultdict
from pathlib import Path

import httpx

from .cache import Feed
from .first_period_stats import team_games, extract_goalies
from .providers import Providers, WEB
from .service import today_et
from .stats import season_for_date

DEFAULT = Path(__file__).resolve().parents[1] / 'data' / 'first_period_research.sqlite3'
SIDES = ('away', 'home')


def connect(path=DEFAULT):
    path.parent.mkdir(exist_ok=True, parents=True)
    db = sqlite3.connect(path, timeout=20)
    db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS games (
            id INTEGER PRIMARY KEY, season INTEGER, day TEXT, game TEXT, official TEXT,
            period TEXT, shots TEXT, error TEXT, updated REAL);
        CREATE INDEX IF NOT EXISTS season_day ON games(season,day);
        CREATE TABLE IF NOT EXISTS imports (source TEXT PRIMARY KEY, stamp REAL, info TEXT);
        CREATE TABLE IF NOT EXISTS v1inputs (id INTEGER PRIMARY KEY, data TEXT);
        CREATE TABLE IF NOT EXISTS models (version TEXT PRIMARY KEY, season INTEGER, trained REAL,
            payload TEXT, report TEXT);
    """)
    return db


def encode(value):
    return json.dumps(value, separators=(',', ':'), allow_nan=False)


def checkpoint(db, key, info):
    db.execute('INSERT OR REPLACE INTO imports VALUES(?,?,?)', (key, time.time(), encode(info)))
    db.commit()


class Remote:
    def __init__(self, client):
        self.client = client

    async def get(self, url, params=None):
        for retry in range(5):
            try:
                r = await self.client.get(url, params=params)
                r.raise_for_status()
                return r.content
            except httpx.HTTPError as exc:
                if retry == 4:
                    raise
                response = getattr(exc, 'response', None)
                delay = (
                    int(response.headers.get('retry-after', '0'))
                    if response is not None and response.headers.get('retry-after', '').isdigit()
                    else 0
                )
                await asyncio.sleep(max(delay, 2**retry))

    async def fetch(self, url, source, ttl, parser, params):
        return Feed(parser(await self.get(url, params)), source, url)


def period_data(game, pbp, official):
    data = extract_goalies(game, pbp, official)
    ids = {game[k]['id']: k for k in SIDES}
    stats = {k: dict(attempts=0, early5=0, early10=0, penalties=0, pp=0, pp_attempts=0, even=0) for k in SIDES}
    roster = {p['playerId']: p['teamId'] for p in pbp.get('rosterSpots', [])}
    advantage = None
    for play in pbp['plays']:
        if play.get('periodDescriptor', {}).get('number') != 1:
            continue
        situation = play.get('situationCode') or ''
        if len(situation) == 4 and situation.isdigit() and situation[0] == situation[3] == '1':
            current = 'home' if situation[2] > situation[1] else 'away' if situation[2] < situation[1] else None
            if current and current != advantage:
                stats[current]['pp'] += 1
            advantage = current
        kind = play.get('typeDescKey')
        owner = ids.get(play.get('details', {}).get('eventOwnerTeamId'))
        if not owner:
            continue
        if kind == 'penalty':
            stats[owner]['penalties'] += 1
        if kind not in ('goal', 'shot-on-goal', 'missed-shot', 'blocked-shot'):
            continue
        # Use the shooter from the roster when available on a blocked attempt.
        if kind == 'blocked-shot':
            shooter = play['details'].get('shootingPlayerId')
            owner = ids.get(roster.get(shooter), owner)
        s = stats[owner]
        s['attempts'] += 1
        minute = int(play['timeInPeriod'].split(':')[0])
        s['early5'] += minute < 5
        s['early10'] += minute < 10
        s['pp_attempts'] += advantage == owner
        s['even'] += situation == '1551'
    data['teams'] = stats
    return data


def save_period(db, season, game, pbp, official):
    result = period_data(game, pbp, official)
    with db:
        db.execute(
            """INSERT INTO games(id,season,day,game,official,period,updated) VALUES(?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET game=excluded.game,official=excluded.official,day=excluded.day,
            period=excluded.period,error=NULL,updated=excluded.updated""",
            (game['gameId'], season, game['date'], encode(game), encode(official), encode(result), time.time()),
        )


async def summaries(db, remote, season, force=False):
    key = f'nhl:{season}'
    if not force and db.execute('SELECT 1 FROM imports WHERE source=?', (key,)).fetchone():
        return
    providers = Providers(remote)
    teams = await providers.stats('team/goalsbyperiod', season)
    games, rejected = team_games(teams.data, today_et())
    goalies = await providers.stats('goalie/summary', season)
    records = defaultdict(list)
    for p in goalies.data:
        records[p['gameId']].append(
            {k: p.get(k) for k in ('playerId', 'gamesStarted', 'teamAbbrev', 'goalieFullName', 'timeOnIce')}
        )
    if not games or (season < season_for_date(today_et()) and len(games) != 1312):
        raise ValueError(f'Incomplete season {season}: {len(games)} games, {rejected} rejected')
    with db:
        for g in games:
            db.execute(
                """INSERT INTO games(id,season,day,game,official) VALUES(?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET game=excluded.game,official=excluded.official,day=excluded.day""",
                (g['gameId'], season, g['date'], encode(g), encode(records[g['gameId']])),
            )
    checkpoint(db, key, dict(games=len(games), rejected=rejected))
    print(season, len(games), 'NHL games', rejected, 'excluded', flush=True)


async def backfill(db, seasons, force=False):
    async with httpx.AsyncClient(timeout=35, follow_redirects=True) as client:
        remote = Remote(client)
        for season in seasons:
            await summaries(
                db,
                remote,
                season,
                force
                or (
                    season == season_for_date(today_et())
                    and not db.execute(
                        'SELECT 1 FROM imports WHERE source=? AND stamp>?',
                        (f'nhl:{season}', time.time() - 3600),
                    ).fetchone()
                ),
            )
        pending = iter(
            [
                r
                for s in seasons
                for r in db.execute(
                    'SELECT season,id,game,official FROM games WHERE season=? AND (period IS NULL OR ?) ORDER BY id',
                    (s, force),
                )
            ]
        )
        count = 0

        async def worker():
            nonlocal count
            for season, gid, game, official in pending:
                start = time.monotonic()
                try:
                    pbp = json.loads(await remote.get(f'{WEB}/gamecenter/{gid}/play-by-play'))
                    save_period(db, season, json.loads(game), pbp, json.loads(official))
                except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
                    with db:
                        db.execute('UPDATE games SET error=? WHERE id=?', (str(exc)[:160], gid))
                    print(gid, 'failed', str(exc)[:120], flush=True)
                count += 1
                if count % 100 == 0:
                    print(count, 'processed', gid, flush=True)
                await asyncio.sleep(max(0.001, 0.10 - (time.monotonic() - start)))

        await asyncio.gather(worker(), worker())
        print(count, 'processed in this run', flush=True)


def years(completed=3):
    year = season_for_date(today_et()) // 10000
    return [y * 10000 + y + 1 for y in range(year - completed, year + 1)]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--force', action='store_true')
    parser.add_argument('--season', type=int, action='append')
    args = parser.parse_args()
    db = connect()
    try:
        asyncio.run(backfill(db, args.season or years(5), args.force))
    finally:
        db.close()
