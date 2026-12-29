from __future__ import annotations

import asyncio
from collections import defaultdict
from datetime import date as Date, datetime, timedelta
from zoneinfo import ZoneInfo

from .cache import Feed
from .player_identity import resolve_player
from .signals import flag_context, matchup_signals
from .providers import ALIASES, TEAM_NAMES, Providers, starter_for
from .stats import (advanced_summary, in_season, season_for_date, goalie_summary, match_player, normalized_name,
                    number, recent, rest_context, season_label, team_summary, card_team_stats, last_five, card_goalie,
                    goalie_league_ranks, league_ranks)


def today_et():
    return datetime.now(ZoneInfo('America/New_York')).date().isoformat()


def display_name(value):
    return value.get('default', '') if isinstance(value, dict) else value or ''


def team_info(team):
    abbrev = team['abbrev']
    return {'id': team['id'], 'abbrev': abbrev, 'name': TEAM_NAMES.get(abbrev, display_name(team.get('name')) or abbrev),
            'logo': team.get('darkLogo') or team.get('logo'), 'record': team.get('record'), 'score': team.get('score')}


def game_info(game, goalies):
    starters = starter_for(game, goalies)
    return {'id': game['id'], 'date': game.get('gameDate'), 'season': game.get('season'),
            'start': game.get('startTimeUTC'), 'state': game.get('gameState'),
            'schedule_state': game.get('gameScheduleState'), 'game_type': game.get('gameType'),
            'venue': display_name(game.get('venue')), 'period': (game.get('periodDescriptor') or {}).get('number') or game.get('period'),
            'clock': game.get('clock'), 'away': {**team_info(game['awayTeam']), 'starter': starters['away']},
            'home': {**team_info(game['homeTeam']), 'starter': starters['home']}}


def scoring_summary(game):
    """Keep NHL scoring order and player identities. Exclude shootout attempts."""
    goals = game.get('goals')
    if not isinstance(goals, list):
        return None
    teams = {game['awayTeam']['abbrev'], game['homeTeam']['abbrev']}
    summary = []
    for goal in goals:
        if not isinstance(goal, dict) or (goal.get('periodDescriptor') or {}).get('periodType') == 'SO':
            continue
        team = display_name(goal.get('teamAbbrev'))
        scorer = display_name(goal.get('name')) or display_name(goal.get('lastName'))
        if team not in teams or not scorer:
            continue
        assists = goal.get('assists')
        names = None
        assist_ids = None
        if isinstance(assists, list):
            names, assist_ids = [], []
            for assist in assists:
                name = display_name(assist.get('name')) if isinstance(assist, dict) else ''
                if not name:
                    continue
                names.append(name)
                assist_ids.append(assist.get('playerId'))
            if assists and not names:
                names = assist_ids = None
        summary.append({'team': team, 'scorer': scorer, 'scorer_id': goal.get('playerId'),
                        'assists': names, 'assist_ids': assist_ids})
    return summary


def first_period_result(raw, verified=None):
    state = raw.get('gameState')
    if state not in ('LIVE', 'CRIT', 'OFF', 'FINAL', 'OVER') or not playable_game(raw):
        return None
    sides = ('away', 'home')
    score = {s: raw[s + 'Team'].get('score') for s in sides}
    if state in ('LIVE', 'CRIT'):
        period = (raw.get('periodDescriptor') or {}).get('number') or raw.get('period')
        if period == 1 and (raw.get('clock') or {}).get('inIntermission'):
            return score if None not in score.values() else None
        if not period or period < 2:
            return None
        if score == {'away': 0, 'home': 0}:
            return score
        verified = None

    if verified and all(verified[s]['id'] == raw[s + 'Team']['id'] for s in sides):
        return {s: verified[s]['gf'] for s in sides}

    goals = raw.get('goals')
    scoring = (raw.get('summary') or {}).get('scoring')
    try:
        if isinstance(goals, list):
            events = [(g.get('periodDescriptor') or {'number': g.get('period')}, g) for g in goals]
        elif isinstance(scoring, list):
            events = [(p['periodDescriptor'], g) for p in scoring for g in p.get('goals', [])]
        else:
            return None
    except (AttributeError, KeyError, TypeError):
        return None

    side_by_team = {raw[s + 'Team']['abbrev']: s for s in sides}
    result = dict.fromkeys(sides, 0)
    counted = dict.fromkeys(sides, 0)
    for period, goal in events:
        if not isinstance(period, dict) or not isinstance(goal, dict):
            return None
        if period.get('periodType') == 'SO':
            continue
        side = side_by_team.get(display_name(goal.get('teamAbbrev')))
        if side is None or period.get('number') is None:
            return None
        counted[side] += 1
        if period['number'] == 1:
            result[side] += 1

    # The score feed includes the shootout winner's extra tally in the game score.
    if None not in score.values():
        last_period = (raw.get('gameOutcome') or {}).get('lastPeriodType') or (raw.get('periodDescriptor') or {}).get('periodType')
        if last_period == 'SO':
            winner = max(score, key=score.get)
            score[winner] -= 1
        if score != counted:
            return None
    return result


def score_refresh_seconds(date, games):
    states = {g.get('gameState') for g in games if playable_game(g)}
    if states & {'LIVE', 'CRIT'}:
        return 20
    if states & {'FINAL', 'OVER'} or (date == today_et() and states & {'FUT', 'PRE'}):
        return 60
    return None


def score_payload(date, games, feed, goalies=None):
    return {'date': date, 'scores_stale': feed.stale, 'score_refresh_seconds': score_refresh_seconds(date, games),
            'games': [{**game_info(g, goalies),
                       'period_type': (g.get('periodDescriptor') or {}).get('periodType')
                                      or (g.get('gameOutcome') or {}).get('lastPeriodType'),
                       'first_period_result': first_period_result(g),
                       'goals': scoring_summary(g)} for g in games]}


def clock_seconds(value):
    try:
        minutes, seconds = str(value).split(':')
        return int(minutes) * 60 + int(seconds)
    except (TypeError, ValueError):
        return None


def average(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def skater_appearances(logs, cutoff, season=None):
    """Newest-first regular-season appearances with ice time. None if the feed is missing."""
    if logs is None:
        return None
    season = season or season_for_date(cutoff)
    return sorted({r['gameId']: r for r in logs
                   if in_season(r.get('gameId'), season) and r.get('gameDate', '9999') < cutoff
                   and clock_seconds(r.get('toi')) and str(r.get('gameId', ''))[4:6] == '02'}.values(),
                  key=lambda r: (r['gameDate'], r['gameId']), reverse=True)


def appearance_series(rows):
    series = {key: [number(row.get(key)) for row in rows] for key in ('goals', 'assists', 'points', 'shots')}
    series['opponents'] = [row.get('opponentAbbrev') or None for row in rows]
    venue = {'H': True, 'R': False}
    series['home'] = [venue.get(row.get('homeRoadFlag') or row.get('homeRoad')) for row in rows]
    return series


def lineup_usage_windows(logs, advanced, cutoff, season=None):
    games = skater_appearances(logs, cutoff, season)
    known = games is not None
    games = games or []
    mp_5v5 = {}
    for row in advanced or []:
        if row.get('situation') == '5on5' and (number(row.get('icetime')) or 0) > 0:
            mp_5v5.setdefault(str(row['gameId']), []).append(row)
    result = {}
    for key, count in [('l5', 5), ('l10', 10), ('season', len(games))]:
        sample = games[:count]
        matched = [mp_5v5[str(g['gameId'])][0] for g in sample if len(mp_5v5.get(str(g['gameId']), [])) == 1]
        result[key] = average([clock_seconds(g.get('toi')) for g in sample])
        result[key + '_games'] = len(sample) if known else None
        result[key + '_5v5'] = average([number(r.get('icetime')) for r in matched]) if advanced is not None else None
        result[key + '_5v5_games'] = len(matched) if advanced is not None and known else None
    return result


def latest_sources(feeds):
    unique = {f.url: f.meta() for f in feeds}
    return list(unique.values())


UNPLAYABLE = {'PPD', 'CNCL', 'CANCELLED', 'CANCELED'}


def playable_game(game):
    return isinstance(game, dict) and game.get('gameScheduleState') not in UNPLAYABLE


async def nhl_score_feed(providers, date):
    # West Coast games often continue into the next Eastern calendar day.
    today = Date.fromisoformat(today_et())
    current = today - timedelta(days=1) <= Date.fromisoformat(date) <= today
    return await providers.nhl(f'score/{date}', 15 if current else 600)


async def card_flags(providers, games, season, sources, schedules=None, mp_teams=None):
    """Share the same pregame inputs between both card grids, independent of displayed windows."""
    teams = {g[side]['abbrev']: g[side]['id'] for g in games for side in ('awayTeam', 'homeTeam')}
    if not teams:
        return {}
    if schedules is None:
        feeds = await asyncio.gather(*(providers.nhl(f'club-schedule-season/{a}/{season}', 600) for a in teams))
        sources.extend(feeds)
        schedules = dict(zip(teams.values(), feeds))
    history = {tid: (feed.data or {}).get('games', []) if not feed.stale else []
               for tid, feed in schedules.items()}
    expected, shots = {}, {}
    # Smallest selectable windows are five recent games and five earlier games.
    cutoff = games[0]['gameDate']
    completed = max(sum(g.get('gameType') == 2 and g.get('gameState') in ('FINAL', 'OFF')
                        and g.get('gameDate', '') < cutoff for g in rows) for rows in history.values())
    if completed >= 5:
        if mp_teams is None:
            mp_teams = await providers.mp('teams', season)
            sources.append(mp_teams)
        for row in mp_teams.data or []:
            key = ALIASES.get(row.get('team'), row.get('team'))
            if key in teams and str(row.get('gameId')).isdigit():
                expected[teams[key], int(row['gameId'])] = row
        if completed >= 10:
            summary = await providers.stats('team/summary', season)
            sources.append(summary)
            for row in summary.data or []:
                if row.get('gamesPlayed') == 1:
                    shots[row.get('teamId'), row.get('gameId')] = number(row.get('shotsForPerGame'))
    result = {}
    for game in games:
        for side in ('awayTeam', 'homeTeam'):
            tid = game[side]['id']
            rows = history[tid]
            result[game['id'], tid] = dict(
                signals=matchup_signals(game, tid, rows),
                flag_context=flag_context(game, tid, rows, expected, shots))
    return result


class Dashboard:
    def __init__(self, providers: Providers):
        self.p = providers

    async def scores(self, date):
        feed = await nhl_score_feed(self.p, date)
        games = (feed.data or {}).get('games')
        if not isinstance(games, list):
            return {'date': date, 'error': 'NHL scores unavailable', 'scores_stale': True}
        return score_payload(date, games, feed)

    async def next_game_date(self, date):
        """Next Eastern date after `date` with a game that is not postponed or canceled."""
        cursor = date
        seen = set()
        for _ in range(4):
            if not isinstance(cursor, str) or cursor in seen:
                return None
            seen.add(cursor)
            feed = await self.p.nhl(f'schedule/{cursor}', 600)
            data = feed.data if isinstance(feed.data, dict) else None
            if not data:
                return None
            for day in data.get('gameWeek') or []:
                if not isinstance(day, dict):
                    continue
                day_date = day.get('date') or ''
                games = day.get('games')
                if not isinstance(day_date, str) or day_date <= date or not isinstance(games, list):
                    continue
                if any(playable_game(game) for game in games):
                    return day_date
            nxt = data.get('nextStartDate')
            if not isinstance(nxt, str) or nxt <= date:
                return None
            cursor = nxt
        return None

    async def slate(self, date):
        scores, goalies = await asyncio.gather(nhl_score_feed(self.p, date), self.p.goalies(date))
        if scores.data is None or not isinstance(scores.data.get('games'), list):
            return {'date': date, 'games': [], 'error': 'The NHL schedule is unavailable.', 'sources': latest_sources([scores, goalies])}
        games = sorted(scores.data['games'], key=lambda g: g.get('startTimeUTC', ''))
        sources = [scores, goalies]
        comparisons = {}
        for season in sorted({int(g['season']) for g in games}):
            league = await self.p.stats('team/summary', season, is_game=False)
            sources.append(league)
            stats_season = season
            goalie_stats, mp_teams, mp_goalies = await asyncio.gather(
                self.p.stats('goalie/summary', stats_season, is_game=False),
                self.p.mp('teams', stats_season),
                self.p.mp('goalies', stats_season))
            sources.extend([goalie_stats, mp_teams, mp_goalies])
            teams = {g[side]['id']: g[side] for g in games if int(g['season']) == season for side in ['awayTeam', 'homeTeam']}
            async def team_context(team):
                return await asyncio.gather(self.p.nhl(f"roster/{team['abbrev']}/current", 3600),
                                            self.p.nhl(f"club-schedule-season/{team['abbrev']}/{season}", 600))
            contexts = dict(zip(teams, await asyncio.gather(*(team_context(t) for t in teams.values()))))
            for roster, schedule in contexts.values():
                sources.extend([roster, schedule])
            forms = {tid: last_five((schedule.data or {}).get('games', []), tid)
                     for tid, (_, schedule) in contexts.items()}
            form_game_ids = {entry['game_id'] for form in forms.values() for entry in form}
            if form_game_ids:
                historical_goalies = await self.p.stats('goalie/summary', season)
                sources.append(historical_goalies)
                starters_by_game = defaultdict(list)
                for row in historical_goalies.data or []:
                    if row.get('gameId') in form_game_ids and number(row.get('gamesStarted')) == 1:
                        abbrev = ALIASES.get(row.get('teamAbbrev'), row.get('teamAbbrev'))
                        starters_by_game[(str(row.get('gameId')), abbrev)].append(row)
                for tid, form in forms.items():
                    abbrev = ALIASES.get(teams[tid]['abbrev'], teams[tid]['abbrev'])
                    for entry in form:
                        matches = starters_by_game[(str(entry['game_id']), abbrev)]
                        if len(matches) == 1:
                            entry['starting_goalie'] = matches[0].get('goalieFullName') or None
            by_team = {r['teamId']: r for r in league.data or []}
            summary_ranks = league_ranks({tid: card_team_stats(row) for tid, row in by_team.items()},
                                        ['gf', 'ga', 'sf', 'pp'], lower={'ga'})
            advanced_rows = defaultdict(list)
            for row in mp_teams.data or []:
                abbrev = ALIASES.get(row['team'], row['team'])
                if abbrev in TEAM_NAMES:
                    advanced_rows[abbrev].append(row)
            advanced_stats = {abbrev: advanced_summary(rows) for abbrev, rows in advanced_rows.items()}
            advanced_ranks = league_ranks(advanced_stats, ['xgf_pct'])
            goalie_ranks = goalie_league_ranks(goalie_stats.data or [], mp_goalies.data or [])
            flags = await card_flags(self.p, [g for g in games if int(g['season']) == season],
                                     season, sources, {tid: ctx[1] for tid, ctx in contexts.items()}, mp_teams)
            for game in games:
                if int(game['season']) != season:
                    continue
                starters = starter_for(game, goalies.data)
                comparison = {'season_label': season_label(stats_season), 'previous_season': False}
                for side in ['away', 'home']:
                    tid = game[side + 'Team']['id']
                    roster, schedule = contexts[tid]
                    advanced = [r for r in mp_teams.data or [] if ALIASES.get(r['team'], r['team']) == game[side + 'Team']['abbrev']]
                    comparison[side] = {'summary': card_team_stats(by_team.get(tid)),
                                        'advanced': advanced_summary(advanced),
                                        'ranks': {**summary_ranks.get(tid, {}),
                                                  **advanced_ranks.get(game[side + 'Team']['abbrev'], {})},
                                        'form': forms[tid],
                                        'goalie': card_goalie(starters[side], (roster.data or {}).get('goalies', []),
                                                              goalie_stats.data or [], mp_goalies.data or [], goalie_ranks),
                                        **flags[game['id'], tid]}
                comparisons[str(game['id'])] = comparison
        next_date = None if any(playable_game(g) for g in games) else await self.next_game_date(date)
        return {**score_payload(date, games, scores, goalies.data),
                'comparisons': comparisons, 'sources': latest_sources(sources), 'error': None,
                'next_date': next_date}

    async def matchup(self, game_id, window):
        landing = await self.p.nhl(f'gamecenter/{game_id}/landing', 600)
        if not landing.data or not all(k in landing.data for k in ['awayTeam', 'homeTeam', 'season', 'gameDate']):
            return None
        game = landing.data
        season = int(game['season'])
        goalies, injuries = await asyncio.gather(self.p.goalies(game['gameDate']), self.p.injuries())
        stats_season = season
        away_abbrev = game['awayTeam']['abbrev']
        home_abbrev = game['homeTeam']['abbrev']
        mp_teams, mp_goalies, skater_totals, away_roster, home_roster = await asyncio.gather(
            self.p.mp('teams', stats_season), self.p.mp('goalies', stats_season),
            self.p.stats('skater/summary', stats_season, is_game=False),
            self.p.nhl(f'roster/{away_abbrev}/current', 3600),
            self.p.nhl(f'roster/{home_abbrev}/current', 3600))
        skater_ids = [player['id'] for roster in (away_roster, home_roster)
                      for group in ('forwards', 'defensemen')
                      for player in (roster.data or {}).get(group, []) if player.get('id') is not None]
        mp_skaters = await self.p.mp('skaters', stats_season, entities=skater_ids)
        # Roster totals are always season totals; the comparison window applies to teams and goalies.
        info = game_info(game, goalies.data)
        sides = await asyncio.gather(*[self.team(game, side, stats_season, window, mp_teams, mp_goalies, mp_skaters,
                                                skater_totals, injuries, info[side]['starter']) for side in ['away', 'home']])
        return {'game': info, 'season': stats_season, 'season_label': season_label(stats_season),
                'previous_season': False, 'window': window, 'as_of': today_et(),
                'away': sides[0][0], 'home': sides[1][0],
                'sources': latest_sources([landing, goalies, mp_teams, mp_goalies, mp_skaters, skater_totals, injuries,
                                            *sides[0][1], *sides[1][1]])}

    async def team(self, game, side, season, window, mp_teams, mp_goalies, mp_skaters, skaters, injuries, starter):
        raw_team = game[side + 'Team']
        abbrev, tid = raw_team['abbrev'], raw_team['id']
        summary, pp, pk, roster, schedule, lineup = await asyncio.gather(
            self.p.stats('team/summary', season),
            self.p.stats('team/powerplay', season),
            self.p.stats('team/penaltykill', season),
            self.p.nhl(f'roster/{abbrev}/current', 3600),
            self.p.nhl(f'club-schedule-season/{abbrev}/{season}', 600), self.p.lineup(abbrev))
        stat_schedule = schedule
        sources = [summary, pp, pk, roster, schedule, lineup]
        game_map = {r['id']: r for r in (stat_schedule.data or {}).get('games', [])}
        # Both teams share the cached season reports, including two rows per game.
        pp_map = {r['gameId']: r for r in pp.data or [] if r.get('teamId') == tid}
        pk_map = {r['gameId']: r for r in pk.data or [] if r.get('teamId') == tid}
        rows = [{**r, **{k: pp_map.get(r['gameId'], {}).get(k) for k in ['powerPlayGoalsFor', 'ppOpportunities']},
                 **{k: pk_map.get(r['gameId'], {}).get(k) for k in ['ppGoalsAgainst', 'timesShorthanded']}}
                for r in summary.data or [] if r.get('teamId') == tid and r.get('gameDate', '') <= today_et()
                and (stat_schedule.data is None or game_map.get(r['gameId'], {}).get('gameState') in ['OFF', 'FINAL'])]
        selected = recent(rows, window)
        ids = {str(r['gameId']) for r in selected}
        advanced = [r for r in mp_teams.data or [] if ALIASES.get(r['team'], r['team']) == abbrev and r['gameId'] in ids]
        players = []
        for group in ['forwards', 'defensemen', 'goalies']:
            for r in (roster.data or {}).get(group, []):
                players.append({'id': r['id'], 'name': f"{display_name(r.get('firstName'))} {display_name(r.get('lastName'))}",
                                'position': r.get('positionCode'), 'number': r.get('sweaterNumber'), 'headshot': r.get('headshot')})
        by_player = {}
        for row in skaters.data or []:
            by_player.setdefault(row['playerId'], []).append(row)
        for player in players:
            candidates = by_player.get(player['id'], [])
            # Summary normally aggregates traded players; use only unambiguous rows.
            s = candidates[0] if len(candidates) == 1 else {}
            player['stats'] = {k: s.get(k) for k in ['gamesPlayed', 'goals', 'assists', 'points', 'shots', 'timeOnIcePerGame']}
        skater_players = [p for p in players if p['position'] != 'G']
        usage, lineup_logs = {}, {}
        log_ids = [p['id'] for p in skater_players]
        log_results = await asyncio.gather(*(
            self.p.nhl(f'player/{pid}/game-log/{season}/2', 21600) for pid in log_ids))
        log_feeds = dict(zip(log_ids, log_results))
        sources.extend(log_feeds.values())
        mp_by_player = {}
        for row in mp_skaters.data or []:
            mp_by_player.setdefault(int(row['playerId']), []).append(row)
        cutoff = min(game['gameDate'], today_et())
        for player in skater_players:
            feed = log_feeds[player['id']]
            log_rows = feed.data.get('gameLog') if isinstance(feed.data, dict) and isinstance(feed.data.get('gameLog'), list) else None
            usage[str(player['id'])] = lineup_usage_windows(
                log_rows, mp_by_player.get(player['id']) if mp_skaters.data is not None else None, cutoff, season)
            games = skater_appearances(log_rows, cutoff, season)
            lineup_logs[str(player['id'])] = None if games is None else appearance_series(games)
        goalie_players = [p for p in players if p['position'] == 'G']
        goalie_feed = Feed(None, 'NHL Stats', 'https://api.nhle.com/stats/rest/en/goalie/summary', error='Goalie roster unavailable')
        if goalie_players:
            goalie_feed = await self.p.stats('goalie/summary', season)
        sources.append(goalie_feed)
        for goalie in goalie_players:
            samples = recent([r for r in goalie_feed.data or [] if r['playerId'] == goalie['id']
                              and r.get('gameDate', '') <= today_et() and (number(r.get('timeOnIce')) or 0) > 0
                              and (r['gameId'] != game['id'] or game.get('gameState') in ['OFF', 'FINAL'])], window)
            gids = {str(r['gameId']) for r in samples}
            advanced_samples = [r for r in mp_goalies.data or [] if r['playerId'] == str(goalie['id']) and r['gameId'] in gids]
            goalie['summary'] = goalie_summary(samples, advanced_samples)
        starter = {**starter, 'player_id': match_player(starter['name'], goalie_players)}
        team_injuries = []
        for group in (injuries.data or {}).get('injuries', []):
            if normalized_name(group.get('displayName')) != normalized_name(TEAM_NAMES.get(abbrev)):
                continue
            for injury in group.get('injuries', []):
                athlete = injury.get('athlete', {})
                name = athlete.get('displayName', '')
                team_injuries.append({'name': name, 'player_id': match_player(name, players), 'status': injury.get('status'),
                                      'note': injury.get('shortComment'), 'updated_at': injury.get('date')})
        logs = []
        for row in recent(rows, 'last10'):
            actual = game_map.get(row['gameId'], {})
            our_side = 'homeTeam' if row.get('homeRoad') == 'H' else 'awayTeam'
            other_side = 'awayTeam' if our_side == 'homeTeam' else 'homeTeam'
            logs.append({**row, 'result': 'W' if row.get('wins') else 'OTL' if row.get('otLosses') else 'L',
                         'scoreFor': actual.get(our_side, {}).get('score'), 'scoreAgainst': actual.get(other_side, {}).get('score')})
        return ({'team': team_info(raw_team), 'summary': team_summary(selected), 'advanced': advanced_summary(advanced),
                 'recent': logs, 'rest': rest_context((schedule.data or {}).get('games', []), game['gameDate']),
                 'starter': starter, 'goalies': goalie_players, 'roster': players, 'roster_source': roster.meta(),
                 'lineup': lineup.data, 'lineup_usage': usage, 'lineup_logs': lineup_logs,
                 'lineup_player_ids': {name: (resolve_player(name, skater_players) or {}).get('id')
                    for names in (lineup.data or {}).get('sections', {}).values() for name in names},
                 'lineup_source': lineup.meta(), 'injuries': team_injuries,
                 'injury_source': injuries.meta(), 'stats_source': summary.meta()}, sources)
