"""Shared, verified MoneyPuck downloads. Run with python -m backend.moneypuck_raw."""

import argparse
import csv
import hashlib
import io
import json
import logging
import os
import tempfile
import time
import zipfile
from contextlib import ExitStack
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from .providers import MP_TEAMS
from .stats import season_for_date

ROOT = Path(__file__).resolve().parents[2] / 'data' / 'moneypuck'
BASE = 'https://peter-tanner.com/moneypuck/downloads'
KINDS = ('shots', 'goalies', 'skaters', 'lines')
DICTS = ('MoneyPuckDataDictionaryForPlayers.csv', 'MoneyPuck_Shot_Data_Dictionary.csv')
ET = ZoneInfo('America/New_York')
REQUIRED = {
    'shots': {
        'game_id',
        'goal',
        'teamCode',
        'period',
        'shotRush',
        'shotRebound',
        'xGoal',
        'time',
        'season',
        'isPlayoffGame',
        'homeSkatersOnIce',
        'awaySkatersOnIce',
        'team',
        'shotOnEmptyNet',
        'goalieIdForShot',
        'shotGeneratedRebound',
        'xShotWasOnGoal',
        'event',
        'arenaAdjustedShotDistance',
        'timeSinceFaceoff',
        'awayTeamGoals',
        'homeTeamGoals',
    },
    'goalies': {'gameId', 'playerId', 'season', 'situation', 'goals', 'xGoals', 'ongoal', 'icetime'},
    'skaters': {
        'gameId',
        'playerId',
        'season',
        'situation',
        'I_F_xGoals',
        'I_F_points',
        'I_F_shotsOnGoal',
        'I_F_shotAttempts',
        'I_F_highDangerShots',
        'icetime',
    },
    'lines': {'gameId', 'lineId', 'season', 'situation', 'xGoalsFor', 'xGoalsAgainst', 'icetime'},
    'teams': {
        'gameId',
        'season',
        'team',
        'gameDate',
        'situation',
        'playoffGame',
        'iceTime',
        'xGoalsFor',
        'xGoalsAgainst',
        'shotAttemptsFor',
        'shotAttemptsAgainst',
    },
}


def location(kind, year):
    if kind == 'teams':
        return 'teams/all_teams.csv', MP_TEAMS
    if kind in DICTS:
        return f'reference/{kind}', f'{BASE}/{kind}'
    if kind not in KINDS or type(year) is not int or not 2007 <= year <= 2100:
        raise ValueError('Invalid MoneyPuck file')
    if kind == 'shots':
        return f'shots/shots_{year}.zip', f'{BASE}/shots_{year}.zip'
    return f'{kind}/{year}.zip', f'{BASE}/seasonPlayersSummary/{kind}/{year}.zip'


def validate(path, kind, year):
    """Read through EOF for ZIP CRC, season identity, schema and completeness."""
    with ExitStack() as stack:
        if kind in KINDS:
            archive = stack.enter_context(zipfile.ZipFile(path))
            names = [n for n in archive.namelist() if n.endswith('.csv')]
            if len(names) != 1 or (kind == 'shots' and names[0] != f'shots_{year}.csv'):
                raise ValueError('Unexpected CSV archive')
            raw = stack.enter_context(archive.open(names[0]))
        else:
            raw = stack.enter_context(path.open('rb'))
        stream = stack.enter_context(io.TextIOWrapper(raw, encoding='utf-8-sig', newline=''))
        rows = csv.reader(stream, strict=True)
        header = next(rows, [])
        if kind in DICTS:
            if not header or not ('MoneyPuck' in header[0] or header[0] == 'Variable'):
                raise ValueError('Unexpected dictionary format')
            count = sum(1 for _ in rows)
            if count < 10:
                raise ValueError('Incomplete dictionary')
            return {'rows': count}
        if not REQUIRED[kind].issubset(header):
            raise ValueError(f'{kind} columns missing: {REQUIRED[kind] - set(header)}')
        season = header.index('season')
        gid = header.index('game_id' if kind == 'shots' else 'gameId')
        games = set()
        count = 0
        for row in rows:
            if not row:
                continue
            if len(row) != len(header) or not row[gid]:
                raise ValueError(f'Incomplete {kind} row {count + 2}')
            if kind != 'teams' and row[season] != str(year):
                raise ValueError(f'Unexpected season {row[season]} in {kind} {year}')
            games.add(row[gid])
            count += 1
        if not count:
            raise ValueError('Empty dataset')
        return {'games': len(games), 'rows': count}


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def due(now):
    slot = now.replace(hour=8, minute=0, second=0, microsecond=0)
    return (slot if now >= slot else slot - timedelta(days=1)).timestamp()


def file_for(kind, year=None, *, root=ROOT, force=False, verify=False, client=None):
    """One writer per cache. A failed download never replaces the last verified file."""
    import fcntl

    relative, url = location(kind, year)
    path = root / relative
    manifest = root / 'manifest.json'
    path.parent.mkdir(exist_ok=True, parents=True)
    with (root / '.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        records = json.loads(manifest.read_text()) if manifest.exists() else {}
        old = records.get(relative, {})
        now = datetime.now(ET)
        active = season_for_date(now.date().isoformat()) // 10000
        current = kind == 'teams' or year == active
        valid = (
            path.is_file()
            and path.stat().st_size == old.get('bytes')
            and (not verify or digest(path) == old['sha256'])
        )
        if valid and not force and (not current or old['downloaded'] >= due(now)):
            return path
        for attempt in range(3):
            try:
                with tempfile.TemporaryDirectory(dir=root) as folder:
                    temp = Path(folder) / 'download'
                    with (client or httpx).stream('GET', url, follow_redirects=True, timeout=90) as r:
                        r.raise_for_status()
                        if r.status_code != 200:
                            raise ValueError('Incomplete HTTP response')
                        with temp.open('wb') as out:
                            for chunk in r.iter_bytes(256 * 1024):
                                out.write(chunk)
                        modified = r.headers.get('last-modified')
                    info = validate(temp, kind, year)
                    if info.get('games', 0) < old.get('games', 0):
                        raise ValueError(f'Game count fell for {relative}')
                    records[relative] = {
                        **info,
                        'url': url,
                        'downloaded': time.time(),
                        'modified': modified,
                        'bytes': temp.stat().st_size,
                        'sha256': digest(temp),
                    }
                    staged = Path(folder) / 'manifest.json'
                    staged.write_text(json.dumps(records, indent=2, sort_keys=True) + '\n')
                    os.replace(temp, path)
                    os.replace(staged, manifest)
                    print('Verified', relative, info, flush=True)
                    return path
            except (httpx.HTTPError, zipfile.BadZipFile):
                if attempt == 2:
                    raise
                time.sleep(2**attempt)


def sync(years, *, root=ROOT, force=False, verify=False, reference=True):
    failures = []
    tasks = [(k, y) for y in years for k in KINDS] + [('teams', None)]
    if reference:
        tasks.extend((k, None) for k in DICTS)
    with httpx.Client() as client:
        for kind, year in tasks:
            try:
                file_for(kind, year, root=root, force=force, verify=verify, client=client)
            except (ValueError, OSError, httpx.HTTPError, zipfile.BadZipFile, csv.Error) as exc:
                logging.error('%s %s: %s', kind, year, exc)
                failures.append((kind, year))
    if failures:
        raise RuntimeError(f'Incomplete MoneyPuck sync: {failures}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--year', type=int, action='append', help='Season start year, repeatable')
    parser.add_argument('--force', action='store_true')
    parser.add_argument(
        '--verify', action='store_true', help='Check stored SHA-256 digests and repair damaged files'
    )
    args = parser.parse_args()
    active = season_for_date(datetime.now(ET).date().isoformat()) // 10000
    sync(args.year or range(active, active - 6, -1), force=args.force, verify=args.verify)
