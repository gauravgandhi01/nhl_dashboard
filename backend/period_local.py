"""Local model lifecycle and prospective, pregame-only observation history."""

import asyncio
import json
import logging
from statistics import mean, median
from datetime import datetime

from .first_period_model import WARMUP
from .odds_config import REMOVED_BOOKMAKERS, movement_bookmakers
from .game_totals import fair_over
from .period_features import games_for
from .period_predict import project, prepare_state
from .moneypuck_raw import ET as EASTERN, due as due_after, sync
from .period_research import DEFAULT, connect, encode, save_period, SIDES
from .period_shots import import_shots, import_v1
from .providers import WEB, DFO, parse_goalies, object_json
from .service import today_et, display_name, game_info
from .stats import season_for_date, match_player

log = logging.getLogger(__name__)


def daily_shots(path, season):
    db = connect(path)
    try:
        import_shots(db, season, True)
        # Skaters and lines are supplemental. A late file must not block today's shot data.
        sync([season // 10000], reference=False)
        import_v1(db, [season])
    finally:
        db.close()


class LocalResearch:
    def __init__(self, path=DEFAULT):
        self.path = path
        self.db = connect(path)
        self.cache = None
        self.task = None
        self.db.executescript("""
          CREATE TABLE IF NOT EXISTS forecasts (
            id INTEGER PRIMARY KEY, game_id INTEGER, observed REAL, start TEXT, forecast TEXT,
            UNIQUE(game_id,observed));
          CREATE TABLE IF NOT EXISTS quotes (
            game_id INTEGER, book TEXT, name TEXT, total REAL, price_over INTEGER, price_under INTEGER,
            first_id INTEGER, last_id INTEGER, source_at TEXT, last_source_at TEXT,
            PRIMARY KEY(game_id,book,total,first_id));
          CREATE TABLE IF NOT EXISTS observations (
            forecast_id INTEGER REFERENCES forecasts(id), book TEXT, total REAL,
            first_id INTEGER, source_at TEXT, PRIMARY KEY(forecast_id,book,total));
        """)

    async def maintain(self, service):
        while True:
            try:
                season = season_for_date(today_et())
                last = self.db.execute(
                    'SELECT stamp FROM imports WHERE source=?', (f'shots:{season}',)
                ).fetchone()
                if not last or last[0] < due_after(datetime.now(EASTERN)):
                    feed, games, _ = await service.dataset(season)
                    if feed.data is None or feed.stale:
                        raise RuntimeError('Waiting for fresh NHL summaries')
                    service.ensure_build(season, games)
                    task = service.tasks.get(season)
                    if task:
                        await asyncio.shield(task)
                    missing = {g['gameId'] for g in games} - self.available(season)
                    if missing:
                        log.warning('Waiting for verified periods for %d games', len(missing))
                    await asyncio.to_thread(daily_shots, self.path, season)
                    self.cache = None
            except Exception:
                log.exception('First-period daily update deferred')
            await asyncio.sleep(1800)

    def available(self, season):
        return {
            row[0]
            for row in self.db.execute('SELECT id FROM games WHERE season=? AND period IS NOT NULL', (season,))
        }

    def record_period(self, season, game, pbp, official):
        save_period(self.db, season, game, pbp, official)
        self.cache = None

    def prepare(self, season, cutoff):
        # State is rebuilt only on a new date, import, correction or model publication.
        key = (season, cutoff, self.db.execute('PRAGMA data_version').fetchone()[0])
        if self.cache and self.cache[0] == key:
            return self.cache[1]
        row = self.db.execute(
            'SELECT payload,report FROM models WHERE season=? ORDER BY trained DESC LIMIT 1', (season,)
        ).fetchone()
        if not row:
            return None
        model, report = map(json.loads, row)
        state, model = prepare_state(games_for(self.db, season, cutoff), model)
        if state.games < WARMUP:
            return None
        if 'offsets' in model:
            report['adjustment'] = {'n': model['calibrated_games'], 'over': sum(model['offsets'][2:])}
        result = (state, model, {**report, 'live_games': state.games, 'issues': dict(state.issues)})
        self.cache = key, result
        return result

    def apply(self, data):
        prepared = self.prepare(data['season'], data['as_of'])
        if not prepared:
            return
        state, model, report = prepared
        if data['coverage']['games'] > state.games:
            report = {**report, 'lag': data['coverage']['games'] - state.games}
        forecasts = [project(state, m, model) for m in data['matchups']]
        data['model']['research'] = {**report, 'prospective': self.grade(model['version'], data['as_of'])}
        for m, forecast in zip(data['matchups'], forecasts):
            if forecast:
                m['v1'] = m['projection']
                m['projection'] = forecast

    async def snapshot(self, providers, raw):
        """Resolve a projection entirely from local data, even when the tab is closed."""
        day = raw['gameDate']
        prepared = self.prepare(int(raw['season']), min(today_et(), day))
        if not prepared:
            return None
        state, model, _ = prepared
        store = providers.store
        reports = await store.last_good(f'{DFO}/starting-goalies/{day}', 'DFO', parse_goalies, '')
        game = game_info(raw, reports.data)
        matchup = {'game': game}
        for key in SIDES:
            team = game[key]
            feed = await store.last_good(f'{WEB}/roster/{team["abbrev"]}/current', 'NHL', object_json, '')
            roster = [
                {'id': p['id'], 'name': display_name(p['firstName']) + ' ' + display_name(p['lastName'])}
                for p in (feed.data or {}).get('goalies', [])
            ]
            starter = team['starter']
            pid = match_player(starter['name'], roster)
            matchup[key] = {'team': team, 'starter': {**starter, 'player_id': pid}, 'goalies': roster}
        forecast = project(state, matchup, model)
        if not forecast:
            return None
        return {
            **{k: forecast[k] for k in ('version', 'total', 'over', 'away_goals', 'home_goals')},
            **({'v2': forecast['v2']} if 'v2' in forecast else {}),
            'starters': {k: forecast[k]['confirmed'] for k in SIDES},
        }

    def observe(self, game, at, pairs, forecast):
        if (
            not pairs
            or game.get('gameState') not in ('FUT', 'PRE')
            or game.get('gameScheduleState') in ('PPD', 'CNCL')
        ):
            return
        start = datetime.fromisoformat(game['startTimeUTC'].replace('Z', '+00:00')).timestamp()
        if at >= start:
            return
        gid = game['id']
        # Preserve the model's all-book benchmark without retaining each book's price.
        benchmark = [p for p in pairs if p['total'] == 1.5 and p['bookmaker'] not in REMOVED_BOOKMAKERS]
        if forecast and benchmark:
            forecast = {**forecast, 'market_over': fair_over(benchmark)}
        tracked = movement_bookmakers()
        pairs = [p for p in pairs if p['bookmaker'] in tracked]
        if not pairs and not (forecast and benchmark):
            return
        with self.db:
            inserted = self.db.execute(
                'INSERT OR IGNORE INTO forecasts(game_id,observed,start,forecast) VALUES(?,?,?,?)',
                (gid, at, game['startTimeUTC'], encode(forecast)),
            )
            if not inserted.rowcount:
                return
            fid = inserted.lastrowid
            for p in pairs:
                args = (gid, p['bookmaker'], p['total'])
                latest = self.db.execute(
                    """SELECT price_over,price_under,first_id FROM quotes
                    WHERE game_id=? AND book=? AND total=? ORDER BY first_id DESC LIMIT 1""",
                    args,
                ).fetchone()
                if latest and latest[:2] == (p['over'], p['under']):
                    first_id = latest[2]
                    self.db.execute(
                        """UPDATE quotes SET last_id=?,last_source_at=?
                        WHERE game_id=? AND book=? AND total=? AND first_id=?""",
                        (fid, p['updated_at'], *args, latest[2]),
                    )
                else:
                    first_id = fid
                    self.db.execute(
                        'INSERT INTO quotes VALUES(?,?,?,?,?,?,?,?,?,?)',
                        (
                            gid,
                            p['bookmaker'],
                            p['name'],
                            p['total'],
                            p['over'],
                            p['under'],
                            fid,
                            fid,
                            p['updated_at'],
                            p['updated_at'],
                        ),
                    )
                self.db.execute(
                    'INSERT INTO observations VALUES(?,?,?,?,?)',
                    (fid, p['bookmaker'], p['total'], first_id, p['updated_at']),
                )

    def grade(self, version, cutoff):
        """One paired comparison per game, using books seen together in its last eligible refresh."""
        games = {}
        for gid, fid, forecast, game, o, u, book in self.db.execute(
            """
            SELECT g.id,f.id,f.forecast,g.game,q.price_over,q.price_under,q.book
            FROM forecasts f JOIN games g ON g.id=f.game_id
            LEFT JOIN observations obs ON obs.forecast_id=f.id AND obs.total=1.5
                AND json_extract(f.forecast,'$.market_over') IS NULL
            LEFT JOIN quotes q ON q.game_id=g.id AND q.book=obs.book AND q.total=obs.total
                AND q.first_id=obs.first_id
            WHERE g.day<? AND json_extract(f.forecast,'$.version')=?
            ORDER BY f.observed DESC""",
            (cutoff, version),
        ):
            if book in REMOVED_BOOKMAKERS or (gid in games and games[gid][0] != fid):
                continue
            saved = json.loads(forecast)
            if book is None and 'market_over' not in saved:
                continue
            if gid not in games:
                result = json.loads(game)
                hit = int(sum(result[k]['gf'] for k in SIDES) >= 2)
                games[gid] = (fid, hit, saved, [])
            if book is None:
                games[gid][3].append(saved['market_over'])
            else:
                # Older forecasts stored the component prices instead of a benchmark.
                op, up = [(-x if x < 0 else 100) / (100 + abs(x)) for x in (o, u)]
                games[gid][3].append(op / (op + up))
        if not games:
            return {'n': 0}
        result = dict(
            n=len(games),
            predicted=mean(r[2]['over'] for r in games.values()),
            observed=mean(r[1] for r in games.values()),
            brier=mean((f['over'] - hit) ** 2 for _, hit, f, _ in games.values()),
            market_brier=mean((median(books) - hit) ** 2 for _, hit, _, books in games.values()),
        )
        if all('v2' in f for _, _, f, _ in games.values()):
            result['v2_brier'] = mean((f['v2']['over'] - hit) ** 2 for _, hit, f, _ in games.values())
        return result

    def latest_prices(self, gid):
        return [
            dict(bookmaker=book, name=name, total=total, over=over, under=under, updated_at=source)
            for book, name, total, over, under, source in self.db.execute(
                """
                SELECT q.book,q.name,q.total,q.price_over,q.price_under,o.source_at
                FROM observations o JOIN quotes q
                    ON q.game_id=? AND q.book=o.book AND q.total=o.total AND q.first_id=o.first_id
                WHERE o.forecast_id=(
                    SELECT id FROM forecasts WHERE game_id=? ORDER BY observed DESC LIMIT 1
                ) ORDER BY o.rowid""",
                (gid, gid),
            )
        ]

    def history(self, gid):
        tracked = movement_bookmakers()
        pairs = {}
        for book, name, total, o, u, first, last, source, last_source, f1, f2 in self.db.execute(
            """
            SELECT q.book,q.name,q.total,q.price_over,q.price_under,a.observed,b.observed,
                   q.source_at,q.last_source_at,a.forecast,b.forecast
            FROM quotes q JOIN forecasts a ON q.first_id=a.id JOIN forecasts b ON q.last_id=b.id
            WHERE q.game_id=? ORDER BY q.total,q.book,a.observed""",
            (gid,),
        ):
            if book not in tracked:
                continue
            item = pairs.setdefault(
                (book, total),
                dict(
                    book=book,
                    name=name,
                    total=total,
                    first=dict(over=o, under=u, at=first, source=source, forecast=json.loads(f1)),
                ),
            )
            item['latest'] = dict(over=o, under=u, at=last, source=last_source, forecast=json.loads(f2))
        outcome = self.db.execute('SELECT game FROM games WHERE id=?', (gid,)).fetchone()
        actual = sum(json.loads(outcome[0])[k]['gf'] for k in SIDES) if outcome else None
        return {'game_id': gid, 'pairs': list(pairs.values()), 'actual': actual}

    async def close(self):
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        self.db.close()
