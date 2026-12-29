"""One-off PuckAPI import for the read-only Closing Lines tab."""
from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime, timezone

import httpx

from .providers import TEAM_NAMES
from .puckapi import api_key, BASE, ROOT
from .runtime_db import database_path
from .service import today_et
from .stats import season_for_date, season_label

GAMES_URL = BASE + 'get_games'


def ensure_table(db):
    db.execute('''CREATE TABLE IF NOT EXISTS closing_lines (
        season INTEGER PRIMARY KEY, imported_at TEXT NOT NULL, games TEXT NOT NULL
    )''')


def snapshot(db, season):
    ensure_table(db)
    row = db.execute('SELECT imported_at, games FROM closing_lines WHERE season = ?', (season,)).fetchone()
    games = json.loads(row[1]) if row else []
    teams = dict(TEAM_NAMES)
    if any('ARI' in (g.get('away'), g.get('home')) for g in games):
        teams['ARI'] = 'Arizona Coyotes'
        teams.pop('UTA', None)
    return {'season_label': season_label(season), 'teams': teams, 'season': season,
            'seasons': [s for s, in db.execute('SELECT season FROM closing_lines ORDER BY season DESC')],
            'imported_at': row[0] if row else None, 'games': games}


def import_season(db, client, season):
    """Follow PuckAPI's pagination and replace the snapshot only after the last page."""
    games = {}
    offset = 0
    while True:
        response = client.post(GAMES_URL, json={
            'season': str(season), 'game_state': 'FINAL', 'limit': 500, 'offset': offset,
        })
        response.raise_for_status()
        page = response.json()['data']
        for game in page['games']:
            if (game['gameState'] not in ('FINAL', 'OFF') or str(game['season']) != str(season)
                    or game['gameType'] not in ('regular', 'playoff')):
                continue
            line = game.get('closing_line') or {}
            games[game['id']] = {
                'id': game['id'], 'date': game['gameDate'],
                'away': game['awayTeam'], 'home': game['homeTeam'],
                'away_ml': line.get('away_ml'), 'home_ml': line.get('home_ml'),
                'away_score': game['awayScore'], 'home_score': game['homeScore'],
                'ended_in': game.get('endedIn'), 'closing_total': line.get('total'),
            }
        next_offset = page.get('next_offset')
        if next_offset is None:
            break
        if next_offset <= offset or not page['games']:
            raise ValueError('Invalid PuckAPI pagination')
        offset = next_offset

    if not games:
        raise ValueError('PuckAPI returned no completed games. No changes made.')
    rows = sorted(games.values(), key=lambda game: (game['date'], game['id']), reverse=True)
    with db:
        ensure_table(db)
        db.execute('INSERT OR REPLACE INTO closing_lines VALUES (?, ?, ?)',
                   (season, datetime.now(timezone.utc).isoformat(), json.dumps(rows)))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--replace', action='store_true', help='Fetch a new season snapshot even if one exists.')
    parser.add_argument('--history', action='store_true', help='Import the previous three seasons for research.')
    args = parser.parse_args()
    season = season_for_date(today_et())
    path = database_path(ROOT)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    try:
        seasons = [season - i * 10001 for i in (3, 2, 1)] if args.history else [season]
        for year in seasons:
            if not args.replace and snapshot(db, year)['games']:
                print(f'{season_label(year)} already imported. No requests made.')
                continue
            if not (key := api_key()):
                raise SystemExit('Set PUCKAPI_API_KEY or put your key in config/key.txt.')
            with httpx.Client(headers={'x-api-key': key}, timeout=30) as client:
                games = import_season(db, client, year)
            paired = sum(g['home_ml'] is not None and g['away_ml'] is not None for g in games)
            print(f'{season_label(year)} through {games[0]["date"]}: {paired}/{len(games)} with both prices.', flush=True)
    finally:
        db.close()


if __name__ == '__main__':
    main()
