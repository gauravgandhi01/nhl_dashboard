from contextlib import asynccontextmanager
from datetime import date as Date
import asyncio
import hmac
import logging
import os
import sqlite3
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import bet_api, odds_archive
from .cache import Store
from .closing_lines import snapshot as closing_lines_snapshot
from .stats import season_for_date
from .puckapi import PuckMarkets, market_report, api_key as puck_key
from .openers import load_openers
from .providers import Providers
from .service import Dashboard, today_et
from .players import LeaguePlayers, players_dashboard
from .goalies import goalies_dashboard
from .first_period import FirstPeriod
from .first_period_odds import FirstPeriodOdds
from .streaks import Streaks
from .moneyline import Moneylines
from .odds_client import odds_client, odds_configured, spending
from .odds_scheduler import Scheduler
from .odds_policy import expensive_refresh_after
from .player_props import PlayerProps, encode_response
from .props_research import board as props_board
from .stanley_cup import StanleyCup
from .runtime_db import database_path
from .retention import compact
from .lineup_uploads import router as lineup_upload_router

ROOT = Path(__file__).resolve().parents[1]
FALSE_VALUES = {'0', 'false', 'no', 'off', 'disabled'}
TRUE_VALUES = {'1', 'true', 'yes', 'on', 'enabled'}
logger = logging.getLogger(__name__)


def manual_odds_refresh_enabled():
    return os.environ.get('NHL_MANUAL_ODDS_REFRESH_ENABLED', 'true').strip().lower() not in FALSE_VALUES


def automatic_odds_refresh_enabled():
    return os.environ.get('NHL_AUTOMATIC_ODDS_REFRESH_ENABLED', 'false').strip().lower() in TRUE_VALUES


def require_manual_odds_refresh():
    if not manual_odds_refresh_enabled():
        raise HTTPException(403, 'Manual odds refresh is disabled')


def odds_refresh_payload(payload):
    return {**payload, 'manual_refresh_enabled': manual_odds_refresh_enabled()}


async def refresh_first_period_odds(app, day, refresh_after=None):
    token = spending.set('routine')
    try:
        await app.state.first_period_odds.refresh(day, refresh_after=refresh_after)
    except Exception:
        logger.warning('Automatic first-period odds refresh failed')
    finally:
        spending.reset(token)


async def automatic_odds_refresh(app, interval=60):
    adaptive = os.environ.get('NHL_ODDS_REFRESH_MODE', 'legacy') == 'adaptive'
    scheduler = Scheduler(app) if adaptive else None
    spending.set('routine')
    try:
        while True:
            if odds_configured():
                if scheduler:
                    try:
                        handled = await scheduler.tick()
                    except Exception:
                        logger.warning('Odds scheduler tick failed, retrying')
                        handled = True
                    if handled is not False:
                        await asyncio.sleep(min(interval, 15))
                        continue
                current = today_et()
                try:
                    await odds_client(app.state.dashboard.p.store).sync_budgets()
                except Exception:
                    logger.warning('Odds balance sync failed; using last known balances')
                try:
                    await app.state.moneylines.refresh(current)
                except Exception:
                    logger.warning('Automatic moneyline refresh failed')
                slot = expensive_refresh_after()
                if slot is not None:
                    await refresh_first_period_odds(app, current, slot)
                    try:
                        await app.state.player_props.view(current, refresh=True, refresh_after=slot, background=True)
                    except Exception:
                        logger.warning('Automatic player props refresh failed')
            await asyncio.sleep(interval)
    except asyncio.CancelledError:
        raise


@asynccontextmanager
async def lifespan(app):
    if os.environ.get('NHL_DFO_LINEUP_MODE', 'direct') not in {'direct', 'uploaded'}:
        raise RuntimeError('NHL_DFO_LINEUP_MODE must be direct or uploaded')
    store = Store(database_path(ROOT))
    providers = Providers(store)
    app.state.dashboard = Dashboard(providers)
    app.state.bets = None
    app.state.first_period = FirstPeriod(providers)
    app.state.first_period_odds = FirstPeriodOdds(providers)
    app.state.streaks = Streaks(providers)
    app.state.league_players = LeaguePlayers(providers)
    app.state.moneylines = Moneylines(providers)
    app.state.player_props = PlayerProps(providers)
    app.state.stanley_cup = StanleyCup(providers)
    compact(store, vacuum=True)
    app.state.research = None
    if not os.environ.get('RENDER') and store.path == ROOT / 'data' / 'dashboard.sqlite3':
        from .period_local import LocalResearch, DEFAULT
        if DEFAULT.exists():
            try:
                research = LocalResearch()
            except (sqlite3.Error, OSError):
                logger.exception('Could not open local first-period research database. Using V1.')
            else:
                from .moneypuck_raw import file_for
                providers.raw_moneypuck = file_for
                app.state.research = app.state.first_period.research = app.state.first_period_odds.research = research
                research.task = asyncio.create_task(research.maintain(app.state.first_period))
    app.state.puck = PuckMarkets(store)
    app.state.startup_day = today_et()
    app.state.startup_first_period_odds = None
    startup_enabled = os.environ.get('NHL_FIRST_PERIOD_ODDS_ON_STARTUP', 'true').strip().lower() not in FALSE_VALUES
    if startup_enabled and odds_configured() and odds_client(store).memory.allow(essential=True):
        app.state.startup_first_period_odds = asyncio.create_task(
            refresh_first_period_odds(app, app.state.startup_day))
    app.state.automatic_odds_refresh = None
    if automatic_odds_refresh_enabled():
        app.state.automatic_odds_refresh = asyncio.create_task(automatic_odds_refresh(app))
    try:
        yield
    finally:
        for task in (app.state.automatic_odds_refresh, app.state.startup_first_period_odds):
            if task:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        if app.state.research:
            await app.state.research.close()
        await app.state.first_period.close()
        await app.state.streaks.close()
        await app.state.league_players.close()
        if app.state.bets:
            await app.state.bets.close()
        await store.close()


app = FastAPI(title='NHL Matchup Dashboard', lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=4096, compresslevel=3)
app.include_router(lineup_upload_router)
app.include_router(bet_api.router)


@app.get('/api/health')
async def health():
    return {'status': 'ok', 'today': today_et()}


@app.get('/api/slate')
async def slate(date: Date | None = None):
    return await app.state.dashboard.slate(date.isoformat() if date else today_et())


@app.get('/api/scores')
async def scores(date: Date | None = None):
    return await app.state.dashboard.scores(date.isoformat() if date else today_et())


@app.get('/api/players')
async def players(date: Date | None = None, scope: Literal['league', 'tonight'] = 'tonight'):
    day = date.isoformat() if date else today_et()
    if scope == 'league':
        return await app.state.league_players.view(day)
    return await players_dashboard(app.state.dashboard.p, day)


@app.get('/api/goalies')
async def goalies(date: Date | None = None):
    return await goalies_dashboard(app.state.dashboard.p, date.isoformat() if date else today_et())


@app.post('/api/starting-goalies/refresh')
async def refresh_starting_goalies(date: Date):
    feed = await app.state.dashboard.p.goalies(date.isoformat(), force=True)
    return {**feed.meta(), 'date': date, 'mode': os.environ.get('NHL_DFO_LINEUP_MODE', 'direct')}


@app.get('/api/closing-lines')
async def closing_lines(season: int | None = None):
    return closing_lines_snapshot(app.state.dashboard.p.store.db, season or season_for_date(today_et()))


@app.get('/api/odds/moneyline/history/{game_id}')
async def moneyline_history(game_id: int):
    books = app.state.moneylines.history(game_id)
    if books and 'opener' not in books[0] and manual_odds_refresh_enabled() and puck_key():
        for book in books:
            book['can_load_opener'] = any(o['away'] is not None for o in book['observations'])
    return books


@app.post('/api/odds/moneyline/openers/{game_id}')
async def moneyline_openers(game_id: int):
    require_manual_odds_refresh()
    await load_openers(app.state.puck, game_id)
    return app.state.moneylines.history(game_id)


@app.get('/api/first-period/market-study')
async def market_study():
    return market_report(app.state.puck.db, season_for_date(today_et()))


@app.get('/api/deployment/{team}')
async def deployment(team: str, date: Date):
    return await app.state.puck.deployment(team, date.isoformat(), today_et(), manual_odds_refresh_enabled())


@app.post('/api/deployment/{team}')
async def load_deployment(team: str, date: Date):
    require_manual_odds_refresh()
    return await app.state.puck.deployment(team, date.isoformat(), today_et(), True, load=True)


@app.get('/api/odds/versions')
async def odds_versions(date: Date | None = None):
    return odds_archive.versions(app.state.dashboard.p.store.db, date.isoformat() if date else today_et())


@app.get('/api/odds/moneyline')
async def moneyline(date: Date | None = None):
    return odds_refresh_payload(app.state.moneylines.cached(date.isoformat() if date else today_et()))


@app.post('/api/odds/moneyline/refresh')
async def moneyline_refresh(date: Date | None = None):
    require_manual_odds_refresh()
    return odds_refresh_payload(await app.state.moneylines.refresh(date.isoformat() if date else today_et(), force=True))


@app.get('/api/streaks')
async def streaks(date: Date | None = None, scope: Literal['league', 'tonight'] = 'league',
                  toi_window: Literal['last5', 'last10', 'season'] = 'last10'):
    return await app.state.streaks.view(date.isoformat() if date else today_et(), scope, toi_window)


@app.get('/api/props')
async def props(date: Date | None = None, game_id: int | None = None):
    async with app.state.player_props.client.read_lock:
        result = await props_board(app.state.player_props, date.isoformat() if date else today_et(), only_game=game_id, encode=True)
        return Response(encode_response(odds_refresh_payload(result)), media_type="application/json")


@app.post('/api/props/stats')
async def props_stats(date: Date | None = None, game_id: int | None = None):
    async with app.state.player_props.client.read_lock:
        result = await props_board(app.state.player_props, date.isoformat() if date else today_et(),
                                   update_logs=True, game_id=game_id, encode=True)
        return Response(encode_response(odds_refresh_payload(result)), media_type="application/json")


@app.get('/api/props/suggested')
async def cached_suggested_props(date: Date | None = None):
    async with app.state.player_props.client.read_lock:
        result = await props_board(app.state.player_props, date.isoformat() if date else today_et(),
                                   suggested=True, read_only=True)
        return JSONResponse(odds_refresh_payload(result))


@app.post('/api/props/suggested')
async def suggested_props(date: Date | None = None, update_logs: bool = False):
    async with app.state.player_props.client.read_lock:
        result = await props_board(app.state.player_props, date.isoformat() if date else today_et(),
                                   suggested=True, update_logs=update_logs)
        return JSONResponse(odds_refresh_payload(result))


@app.get('/api/player-props')
async def player_props(date: Date | None = None, game_id: int | None = None):
    async with app.state.player_props.client.read_lock:
        result = await app.state.player_props.view(date.isoformat() if date else today_et(), game_id, encode=True)
        return Response(encode_response(odds_refresh_payload(result)), media_type="application/json")


@app.post('/api/player-props/refresh')
async def player_props_refresh(date: Date | None = None, game_id: int | None = None):
    require_manual_odds_refresh()
    async with app.state.player_props.client.read_lock:
        result = await app.state.player_props.view(date.isoformat() if date else today_et(), game_id,
                                                   refresh=True, force=True, encode=True)
        return Response(encode_response(odds_refresh_payload(result)), media_type="application/json")


@app.get('/api/first-period')
async def first_period(date: Date | None = None, window: Literal['season', 'last5', 'last10'] = 'season'):
    return await app.state.first_period.view(date.isoformat() if date else today_et(), window)


@app.get('/api/first-period/matchups/{game_id}')
async def first_period_matchup(game_id: int, window: Literal['season', 'last5', 'last10'] = 'season'):
    if not 2000000000 <= game_id <= 2100999999:
        raise HTTPException(404, 'Game not found')
    return await app.state.first_period.view(today_et(), window, game_id)


@app.get('/api/first-period/odds/history/{game_id}')
async def first_period_history(game_id: int):
    research = app.state.research
    return research.history(game_id) if research else {'game_id': game_id, 'pairs': [], 'actual': None}


@app.get('/api/first-period/odds')
async def first_period_odds(date: Date | None = None):
    day = date.isoformat() if date else today_et()
    startup = app.state.startup_first_period_odds
    # The tab reads once on mount. Let an early read share the in-flight refresh.
    if day == app.state.startup_day and startup and not startup.done():
        await asyncio.shield(startup)
    return odds_refresh_payload(app.state.first_period_odds.cached(day))


@app.post('/api/first-period/odds/refresh')
async def first_period_odds_refresh(date: Date | None = None):
    require_manual_odds_refresh()
    return odds_refresh_payload(await app.state.first_period_odds.refresh(date.isoformat() if date else today_et(), force=True))


@app.get('/api/stanley-cup')
async def stanley_cup():
    return await app.state.stanley_cup.view()


@app.post('/api/stanley-cup/refresh')
async def stanley_cup_refresh():
    require_manual_odds_refresh()
    return await app.state.stanley_cup.view(refresh=True)


def require_odds_admin(authorization):
    token = os.environ.get('NHL_ODDS_ADMIN_TOKEN', '')
    if not token:
        raise HTTPException(503, 'Odds admin token is not configured')
    if not hmac.compare_digest((authorization or '').encode(), ('Bearer ' + token).encode()):
        raise HTTPException(403, 'Invalid odds admin token')


@app.get('/api/admin/odds/budget', include_in_schema=False)
async def odds_budget(authorization: str | None = Header(default=None)):
    require_odds_admin(authorization)
    return await odds_client(app.state.dashboard.p.store).sync_budgets()


@app.post('/api/admin/odds/refresh', include_in_schema=False)
async def admin_odds_refresh(feed: Literal['moneylines', 'props', 'first-period', 'all'] = 'moneylines',
                             date: Date | None = None, game_id: int | None = None,
                             authorization: str | None = Header(default=None)):
    require_odds_admin(authorization)
    day = date.isoformat() if date else today_et()
    result = {}
    if feed in ['moneylines', 'all']:
        result['moneylines'] = await app.state.moneylines.refresh(day, force=True)
    if feed in ['first-period', 'all']:
        result['first-period'] = await app.state.first_period_odds.refresh(day, force=True)
    if feed in ['props', 'all']:
        async with app.state.player_props.client.read_lock:
            result['props'] = await app.state.player_props.view(day, game_id, refresh=True, force=True, encode=True)
    result['budget'] = odds_client(app.state.dashboard.p.store).status()
    if 'props' in result:
        # Preserve the admin API while avoiding a second expanded copy of all player prices.
        other = JSONResponse({k: v for k, v in result.items() if k != 'props'}).body
        return Response(other[:-1] + b',"props":' + encode_response(result['props']) + b'}',
                        media_type='application/json')
    return result


@app.get('/api/matchups/{game_id}')
async def matchup(game_id: int, window: Literal['season', 'last10'] = 'season'):
    if not 2000000000 <= game_id <= 2100999999:
        raise HTTPException(404, 'Game not found')
    result = await app.state.dashboard.matchup(game_id, window)
    if result is None:
        raise HTTPException(503, 'Game details are unavailable. Try again shortly.')
    return result


if (ROOT / 'dist' / 'assets').exists():
    app.mount('/assets', StaticFiles(directory=ROOT / 'dist' / 'assets'), name='assets')


@app.get('/{path:path}')
async def frontend(path: str, request: Request):
    if path.startswith('api/'):
        raise HTTPException(404, 'Unknown API route')
    index = ROOT / 'dist' / 'index.html'
    if not index.exists():
        raise HTTPException(503, 'Build the frontend first with npm run build.')
    if bet_api.local_instance(request):
        html = index.read_text().replace('<head>', '<head><meta name="local-bets" content="enabled">', 1)
        return Response(html, media_type='text/html', headers={'Cache-Control': 'no-store'})
    return FileResponse(index, headers={'Cache-Control': 'no-store'})


@app.head('/{path:path}')
async def frontend_head(path: str):
    if path.startswith('api/'):
        raise HTTPException(404, 'Unknown API route')
    index = ROOT / 'dist' / 'index.html'
    return Response(status_code=200 if index.exists() else 503,
                    headers={'Cache-Control': 'no-store'})
