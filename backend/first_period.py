from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import defaultdict
from datetime import date as Date, timedelta

from .first_period_model import advanced_inputs, metrics, replay
from .first_period_stats import (VERSION, team_games, extract_goalies, windows, summarize, WINDOWS,
                                 goalie_ranks, blank_goalie_ranks)
from .service import (card_flags, today_et, game_info, display_name, latest_sources, first_period_result,
                      nhl_score_feed, score_refresh_seconds)
from .stats import season_label, match_player, in_season


class FirstPeriod:
    def __init__(self, providers):
        self.p = providers
        self.research = None
        self.tasks, self.progress, self.memo, self.locks = {}, {}, {}, {}
        self.p.store.db.execute('''CREATE TABLE IF NOT EXISTS first_period_games (
            season INTEGER, game_id INTEGER, version INTEGER, body TEXT, fetched REAL,
            attempted REAL, error TEXT, PRIMARY KEY(season, game_id))''')
        self.p.store.db.commit()

    async def close(self):
        for task in self.tasks.values():
            task.cancel()
        await asyncio.gather(*self.tasks.values(), return_exceptions=True)

    async def dataset(self, season):
        async with self.locks.setdefault(season, asyncio.Lock()):
            memo = self.memo.get(season)
            if memo and time.monotonic() - memo[0] < 600:
                return memo[1]
            feed = await self.p.stats('team/goalsbyperiod', season)
            rows = [r for r in feed.data or [] if in_season(r.get('gameId'), season)]
            games, rejected = team_games(rows, today_et())
            data = (feed, games, rejected)
            self.memo[season] = (time.monotonic(), data)
            return data

    def saved(self, season):
        return {r[0]: {'body': json.loads(r[1]) if r[1] else None, 'fetched': r[2], 'attempted': r[3], 'error': r[4]}
                for r in self.p.store.db.execute(
                    'SELECT game_id,body,fetched,attempted,error FROM first_period_games WHERE season=? AND version=?', (season, VERSION))}

    def ttl(self, game):
        return 21600 if game['date'] >= (Date.fromisoformat(today_et()) - timedelta(days=7)).isoformat() else 604800

    def ensure_build(self, season, games):
        current = self.tasks.get(season)
        if current and not current.done():
            return
        saved = self.saved(season)
        available = self.research.available(season) if self.research else None
        now = time.time()
        missing = [g for g in games if g['gameId'] not in saved or (
            (now - saved[g['gameId']]['fetched'] >= self.ttl(g)
             or (available is not None and g['gameId'] not in available))
            and now - saved[g['gameId']]['attempted'] >= 600)]
        if missing:
            self.progress[season] = {'status': 'building', 'done': 0, 'total': len(missing), 'error': None}
            self.tasks[season] = asyncio.create_task(self.build(season, missing))

    async def build(self, season, games):
        progress = self.progress[season]
        try:
            goalies = await self.p.stats('goalie/summary', season)
            if goalies.data is None:
                raise ValueError('NHL goalie starter records unavailable')
            by_game = defaultdict(list)
            for r in goalies.data:
                by_game[r['gameId']].append(r)
            semaphore = asyncio.Semaphore(4)
            async def process(game):
                async with semaphore:
                    gid, now = game['gameId'], time.time()
                    try:
                        pbp = await self.p.nhl(f'gamecenter/{gid}/play-by-play', self.ttl(game), store_body=False)
                        normalized = extract_goalies(game, pbp.data, by_game[gid])
                        body = {**normalized, 'sources': latest_sources([pbp, goalies])}
                        if pbp.stale or goalies.stale:
                            raise ValueError('Source is stale; retaining last verified period records')
                        self.p.store.db.execute('INSERT OR REPLACE INTO first_period_games VALUES(?,?,?,?,?,?,NULL)',
                                                (season, gid, VERSION, json.dumps(body), now, now))
                        self.p.store.db.commit()
                        self.p.store.delete_response(pbp.url)
                        if self.research:
                            try:
                                self.research.record_period(season, game, pbp.data, by_game[gid])
                            except Exception:
                                logging.exception('Local game summary failed for %s', gid)
                    except (ValueError, TypeError, KeyError):
                        self.p.store.db.execute('''INSERT INTO first_period_games VALUES(?,?,?,NULL,0,?,?)
                            ON CONFLICT(season,game_id) DO UPDATE SET attempted=excluded.attempted,error=excluded.error''',
                            (season, gid, VERSION, now, 'First-period goalie data unavailable or inconsistent'))
                    self.p.store.db.commit()
                    progress['done'] += 1
            await asyncio.gather(*(process(g) for g in games))
            progress['status'] = 'ready'
        except Exception:
            progress.update(status='unavailable', error='Goalie history build unavailable')
            # Back off a failed season-wide source without suppressing team statistics.
            now = time.time()
            for g in games:
                self.p.store.db.execute('''INSERT INTO first_period_games VALUES(?,?,?,NULL,0,?,?)
                    ON CONFLICT(season,game_id) DO UPDATE SET attempted=excluded.attempted,error=excluded.error''',
                    (season, g['gameId'], VERSION, now, progress['error']))
            self.p.store.db.commit()

    async def view(self, date, window='season', game_id=None):
        sources = []
        if game_id is not None:
            landing = await self.p.nhl(f'gamecenter/{game_id}/landing', 600)
            sources.append(landing)
            if not landing.data or not all(k in landing.data for k in ['id', 'season', 'gameDate', 'awayTeam', 'homeTeam']):
                return {'error': 'Matchup unavailable', 'sources': latest_sources(sources)}
            date = landing.data['gameDate']
            raw_games = [landing.data]
            season = int(landing.data['season'])
            scores = landing
            if landing.data.get('gameState') != 'OFF':
                scores = await nhl_score_feed(self.p, date)
                sources.append(scores)
                games = (scores.data or {}).get('games')
                if isinstance(games, list) and not scores.stale:
                    current = next((g for g in games if g.get('id') == game_id), None)
                    if current:
                        raw_games = [current]
        else:
            scores = await nhl_score_feed(self.p, date)
            sources.append(scores)
            if scores.data is None or not isinstance(scores.data.get('games'), list):
                return {'error': 'The NHL schedule is unavailable.', 'sources': latest_sources(sources)}
            raw_games = sorted(scores.data['games'], key=lambda g: g.get('startTimeUTC', ''))
            year = int(date[:4]) - (int(date[5:7]) < 7)
            season = int(raw_games[0]['season']) if raw_games else year * 10000 + year + 1
        cutoff = min(date, today_et())
        feed, season_games, rejected = await self.dataset(season)
        sources.append(feed)
        stats_season = season
        self.ensure_build(stats_season, season_games)
        games = [g for g in season_games if g['date'] < cutoff]
        verified_results = {g['gameId']: g for g in season_games}
        saved = self.saved(stats_season)
        team_rows, goalie_rows = defaultdict(list), defaultdict(list)
        teams, names, roster_map = {}, {}, {}
        covered, incomplete, stale = 0, 0, 0
        period_sources = {}
        for g in games:
            for side in ['away', 'home']:
                t = g[side]
                teams[t['id']] = {k: t[k] for k in ['id', 'abbrev', 'name']}
                team_rows[t['id']].append({'gameId': g['gameId'], 'date': g['date'], 'gf': t['gf'], 'ga': t['ga']})
            row = saved.get(g['gameId'])
            if not row or not row['body']:
                continue
            covered += 1
            incomplete += bool(row['body']['warnings'])
            stale += bool(row['error']) or time.time() - row['fetched'] >= self.ttl(g)
            for meta in row['body']['sources']:
                period_sources[meta['url']] = meta
            for p in row['body']['goalies']:
                goalie_rows[p['playerId']].append(p)
                names[p['playerId']] = p['name']
        goalie_windows = {pid: windows(rows, True) for pid, rows in goalie_rows.items()}
        ranks = goalie_ranks(goalie_windows)
        unranked = blank_goalie_ranks(next(iter(ranks.values()), None))
        league_goalies = {key: summarize([p for rows in goalie_rows.values()
                                          for p in sorted(rows, key=lambda r: (r['date'], r['gameId']), reverse=True)[:count]], True)
                          for key, count in WINDOWS.items()}
        team_windows = {tid: windows(rows) for tid, rows in team_rows.items()}
        starters = await self.p.goalies(date)
        sources.append(starters)
        abbreviations = sorted({g[side]['abbrev'] for g in raw_games for side in ['awayTeam', 'homeTeam']})
        rosters = await asyncio.gather(*(self.p.nhl(f'roster/{a}/current', 3600) for a in abbreviations))
        sources.extend(rosters)
        for abbrev, roster in zip(abbreviations, rosters):
            roster_map[abbrev] = [{'id': r['id'], 'name': f"{display_name(r.get('firstName'))} {display_name(r.get('lastName'))}"}
                                  for r in (roster.data or {}).get('goalies', [])]
        model, predictions = replay(games, saved, advanced_inputs(self.p.store, season))
        flags = await card_flags(self.p, raw_games, season, sources) if game_id is None else {}
        comparisons = []
        for raw in raw_games:
            game = game_info(raw, starters.data)
            sides = {}
            for side in ['away', 'home']:
                t = game[side]
                roster = roster_map.get(t['abbrev'], [])
                starter_id = match_player(t['starter']['name'], roster)
                choices = [{**p, 'windows': goalie_windows.get(p['id'], windows([], True)),
                            'rank': ranks.get(p['id'], unranked)} for p in roster]
                choices.sort(key=lambda p: (-p['windows']['season']['games'], p['name']))
                selected = starter_id or (choices[0]['id'] if choices else None)
                sides[side] = {**flags.get((game['id'], t['id']), {}),
                               'team': t, 'windows': team_windows.get(t['id'], windows([])),
                               'starter': {**t['starter'], 'player_id': starter_id}, 'goalies': choices,
                               'selected_goalie': selected, 'goalie_basis': 'Reported starter' if starter_id else 'Roster leader' if selected else 'Unavailable'}
            pair = {game['away']['id'], game['home']['id']}
            h2h = [g for g in games if {g['away']['id'], g['home']['id']} == pair]
            comparison = {'game': game, **sides, 'result': first_period_result(raw, verified_results.get(game['id'])),
                          'h2h': {'recent': h2h[:5],
                          'summary': summarize([{'gf': g['away']['gf'], 'ga': g['home']['gf']} for g in h2h])}}
            comparison['projection'] = model.project(comparison)
            comparisons.append(comparison)
        ranked = sorted(teams.values(), key=lambda t: (-(team_windows[t['id']]['season']['hits'] or 0), t['abbrev']))
        rankings = [{**t, 'rank': 1 + sum((team_windows[o['id']]['season']['hits'] or 0) > (team_windows[t['id']]['season']['hits'] or 0) for o in ranked),
                     'windows': team_windows[t['id']], 'playing': t['abbrev'] in abbreviations} for t in ranked]
        playing_goalies = {p['id'] for roster in roster_map.values() for p in roster}
        goalie_rankings = []
        for pid, sample in goalie_windows.items():
            if (sample['season'].get('games') or 0) < 1:
                continue
            latest = max(goalie_rows[pid], key=lambda row: (row['date'], row['gameId']))
            team = teams.get(latest['teamId'], {})
            goalie_rankings.append({'id': pid, 'name': names.get(pid, str(pid)),
                                    'abbrev': team.get('abbrev') or '', 'windows': sample,
                                    'rank': ranks[pid], 'playing': pid in playing_goalies})
        goalie_rankings.sort(key=lambda goalie: (goalie['windows']['season']['ga_pg'], goalie['name'], goalie['id']))
        progress = self.progress.get(stats_season, {'status': 'ready', 'done': 0, 'total': 0, 'error': None})
        data = {'date': date, 'window': window, 'season': stats_season, 'season_label': season_label(stats_season),
                'score_refresh_seconds': score_refresh_seconds(date, raw_games), 'scores_stale': scores.stale,
                'model': {**model.coverage(), 'backtest': metrics(predictions)},
                'previous_season': False, 'as_of': cutoff, 'matchups': comparisons,
                'rankings': rankings, 'goalie_rankings': goalie_rankings, 'league_goalies': league_goalies, 'build': dict(progress),
                'coverage': {'games': len(games), 'goalie_games': covered, 'incomplete_games': incomplete,
                             'stale_games': stale, 'rejected_team_games': rejected},
                'sources': [*latest_sources(sources), *period_sources.values()],
                'error': None, 'stats_error': None if feed.data is not None else 'First-period team statistics unavailable'}

        if self.research:
            try:
                self.research.apply(data)
            except Exception:
                logging.exception('Research model unavailable, retaining V1')
                data['model']['warning'] = 'Research forecast unavailable. Showing the original model.'
        return data
