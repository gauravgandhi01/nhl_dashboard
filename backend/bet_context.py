"""Join a ticket to a dated slate, using only prior games for form and rest."""
from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta
from difflib import get_close_matches
from statistics import mean

from .bets import MULTI, SEASON, TEAMS, dimensions
from .first_period_stats import team_games
from .odds_fees import american_to_decimal
from .service import display_name
from .stats import normalized_name

FINAL = {'OFF', 'FINAL', 'OVER'}
FIELDS = {'Points': 'points', 'Shots': 'shots', 'Assists': 'assists', 'Anytime goal': 'goals'}
BOOK_NAMES = {'bol': 'betonlineag', 'ballys': 'ballybet'}
FIRST = '1P total O1.5'


def read_archives(path):
    forecasts, prices = {}, {}
    if not path or not path.exists():
        return forecasts, prices
    with closing(sqlite3.connect(f'{path.as_uri()}?mode=ro', uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='forecasts'").fetchone():
            return forecasts, prices
        for gid, at, start, payload in db.execute(
                'SELECT game_id,observed,start,forecast FROM forecasts WHERE forecast IS NOT NULL ORDER BY observed'):
            f = json.loads(payload)
            if f and 'over' in f and at < datetime.fromisoformat(start.replace('Z', '+00:00')).timestamp():
                forecasts[gid] = f['over']
        for gid, at, start, book, price in db.execute(
                """SELECT q.game_id,f.observed,f.start,q.name,q.price_over FROM quotes q
                   JOIN forecasts f ON f.id=q.last_id WHERE q.total=1.5 ORDER BY f.observed"""):
            if at < datetime.fromisoformat(start.replace('Z', '+00:00')).timestamp():
                prices[gid, normalized_name(book)] = price
    return forecasts, prices


def load_context(path, archive, today):
    ctx = Context()
    with closing(sqlite3.connect(f'{path.resolve().as_uri()}?mode=ro', uri=True)) as db:
        def feeds(pattern):
            for url, body in db.execute('''SELECT url, body FROM responses WHERE url LIKE ?
                                           AND body IS NOT NULL ORDER BY fetched''', (pattern,)):
                yield url, json.loads(body)

        for _, data in feeds(f'%club-schedule-season/%/{SEASON}'):
            for g in data.get('games', []):
                if g.get('gameType') in (2, 3) and g.get('season') == SEASON:
                    ctx.add_game(g)
        for _, data in feeds('%/score/202%'):
            for g in data.get('games', []):
                if (g.get('gameType') in (2, 3) and g.get('season') == SEASON
                        and (g['id'] not in ctx.games or g.get('gameState') in FINAL | {'LIVE', 'CRIT'})):
                    ctx.add_game(g)
        periods = [r for _, data in feeds('%team/goalsbyperiod?isAggregate=false%20262027%')
                   for r in data.get('data', [])]
        for g in team_games(periods, (date.fromisoformat(today)+timedelta(days=1)).isoformat())[0]:
            if g['gameId'] in ctx.games:
                ctx.games[g['gameId']]['first'] = g['away']['gf'] + g['home']['gf']
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='closing_lines'").fetchone():
            for raw, in db.execute('SELECT games FROM closing_lines WHERE season=?', (SEASON,)):
                ctx.closes.update({int(row['id']): row for row in json.loads(raw)})
        for _, data in feeds('%skater/summary?%isGame=false%20262027%'):
            for r in data.get('data', []):
                ctx.names[r['playerId']] = (r['skaterFullName'], r['lastName'])
        for url, data in feeds('%roster/%/current'):
            team = url.split('/')[-2]
            for p in data.get('forwards', []) + data.get('defensemen', []):
                last = display_name(p.get('lastName'))
                ctx.names[p['id']] = (display_name(p.get('firstName')) + ' ' + last, last)
                ctx.rosters[team].add(p['id'])
        for url, data in feeds(f'%player/%/game-log/{SEASON}/%'):
            pid = int(url.split('/')[-4])
            if pid not in ctx.names:
                continue
            for r in data.get('gameLog') or []:
                if r.get('toi') in (None, '00:00', '0:00'):
                    continue
                ctx.logs[pid][r['gameId']] = r
                ctx.appearances[r['gameId']][pid] = TEAMS.get(r['teamAbbrev'], r['teamAbbrev'])
        # A game can go final hours before individual game logs refresh. Even a
        # live box score proves participation, but never use it as a final stat.
        for url, box in feeds('%/gamecenter/%/boxscore'):
            gid = box.get('id')
            g = ctx.games.get(gid)
            if (not g or url.split('/')[-2] != str(gid) or box.get('gameDate') != g['date']
                    or any((box.get(side+'Team') or {}).get('abbrev') != g[side] for side in ('home', 'away'))):
                continue
            stats = box.get('playerByGameStats') or {}
            for side in ('home', 'away'):
                team = stats.get(side+'Team') or {}
                for pos in ('forwards', 'defense'):
                    for p in team.get(pos) or []:
                        pid = p.get('playerId')
                        if pid in ctx.names and p.get('toi') not in (None, '', '00:00', '0:00'):
                            ctx.appearances[gid].setdefault(pid, g[side])
    ctx.forecasts, ctx.prices = read_archives(archive)
    ctx.index(today)
    return ctx


class Context:
    def __init__(self):
        self.games, self.names, self.closes, self.forecasts, self.prices = {}, {}, {}, {}, {}
        self.slates, self.players, self.schedule = defaultdict(list), defaultdict(list), defaultdict(list)
        self.logs, self.appearances, self.rosters = defaultdict(dict), defaultdict(dict), defaultdict(set)

    def add_game(self, g):
        if g.get('gameScheduleState') in ('PPD', 'CNCL', 'CANCELLED', 'CANCELED'):
            self.games.pop(g['id'], None)
            return
        self.games[g['id']] = dict(id=g['id'], date=g['gameDate'], state=g['gameState'],
            away=g['awayTeam']['abbrev'], home=g['homeTeam']['abbrev'],
            away_score=g['awayTeam'].get('score'), home_score=g['homeTeam'].get('score'))

    def index(self, today):
        yesterday = (date.fromisoformat(today) - timedelta(days=1)).isoformat()
        for g in sorted(self.games.values(), key=lambda x: x['date']):
            day, gid = g['date'], g['id']
            self.slates[day].append(g)
            lineup = dict(self.appearances[gid])
            for team in (g['away'], g['home']):
                self.schedule[team].append(g)
                overnight = day == yesterday and g['state'] in ('LIVE', 'CRIT')
                if (day >= today or overnight) and g['state'] not in FINAL:
                    for pid in self.rosters[team]:
                        lineup.setdefault(pid, team)
            for pid, team in lineup.items():
                if team in (g['away'], g['home']):
                    full, last = self.names[pid]
                    self.players[day].append(dict(id=pid, name=full, last=last, team=team, game=gid))

    def candidates(self, day, name):
        key = normalized_name(name)
        players = self.players[day]
        exact = [p for p in players if key == normalized_name(p['name'])]
        matches = exact or [p for p in players if key == normalized_name(p['last'])]
        if matches:
            return matches, True
        close = get_close_matches(key, {normalized_name(p['last']) for p in players}, cutoff=.68)
        return [p for p in players if normalized_name(p['last']) in close], False

    def missing_boxes(self, tickets, today):
        """Cover recent props even if Live never polled their game before the final."""
        yesterday = (date.fromisoformat(today) - timedelta(days=1)).isoformat()
        names = defaultdict(set)
        for t in tickets:
            if yesterday <= t['date'] <= today:
                names[t['date']].update(normalized_name(l['name']) for l in t['legs'] if l['name'])
        for day, wanted in names.items():
            for g in self.slates[day]:
                if g['state'] not in FINAL | {'LIVE', 'CRIT'}:
                    continue
                roster = self.rosters[g['away']] | self.rosters[g['home']]
                if any(normalized_name(n) in wanted for pid in roster.difference(self.appearances[g['id']])
                       for n in self.names[pid]):
                    yield g['id']

    def resolve(self, t, leg, override):
        day, name = t['date'], leg['name']
        if override:
            leg['manual'] = True
            if override.get('resolution'):
                leg['resolution'] = override['resolution']
                if leg['resolution'] == 'standalone' and leg['market'] == 'Other':
                    leg['market'] = leg['label'] = t['kind'] or 'Other'
                return
        if leg['market'] == 'Other':
            leg['issue'] = 'Unsupported market'
            return
        slate = self.slates[day]
        if name:
            choices, exact = self.candidates(day, name)
            if override:
                choices = [p for p in self.players[day] if p['id'] == override['player']
                           and p['game'] == override['game']]
                exact = True
            leg['suggestions'] = [p['id'] for p in choices]
            if not exact or len(choices) != 1:
                leg['issue'] = 'Multiple players' if exact and choices else 'Check player'
                return
            p = choices[0]
            leg.update(player=p['name'], pid=p['id'], team=p['team'])
            g = self.games[p['game']]
        else:
            choices = [g for g in slate if (g['id'] == override['game'] if override else
                       set(leg['teams']).issubset({g['away'], g['home']}))]
            if len(choices) != 1:
                leg['issue'] = 'Check matchup'
                return
            g = choices[0]
            if len(leg['teams']) == 1:
                team = (override or {}).get('team') or leg['teams'][0]
                if team not in (g['away'], g['home']):
                    leg['issue'] = 'Team missing from game'
                    return
                leg['team'] = team
        leg['game'] = g
        self.enrich(t, leg, g)

    def enrich(self, t, leg, g):
        day, gid, team = g['date'], g['id'], leg.get('team')
        teams = [team] if team else [g['home'], g['away']]
        histories = [[r for r in self.schedule[x] if r['date'] < day] for x in teams]
        if all(histories):
            b2b = any((date.fromisoformat(day)-date.fromisoformat(h[-1]['date'])).days == 1 for h in histories)
            leg['rest'] = 'Back-to-back' if b2b else 'Rested'
        if team:
            home = team == g['home']
            leg.update(venue='Home' if home else 'Away', opponent=g['away' if home else 'home'])
            if not home:
                trip = 1
                for past in reversed(histories[0]):
                    if past['home'] == team:
                        break
                    trip += 1
                leg['road'] = f'Game {trip}' if trip < 4 else 'Game 4+'
            if leg['market'] == 'Moneyline' and t['kind'] not in MULTI:
                leg['close'] = self.closes.get(gid, {}).get('home_ml' if home else 'away_ml')
        if 'pid' in leg:
            logs = self.logs[leg['pid']]
            field = FIELDS.get(leg['market'], 'goals')
            if leg['market'] in FIELDS:
                leg['actual'] = logs.get(gid, {}).get(field)
            prior = sorted((r for r in logs.values() if r['gameDate'] < day),
                           key=lambda r: r['gameDate'], reverse=True)
            for n in (5, 10):
                if len(prior) >= n and all(r.get(field) is not None for r in prior[:n]):
                    leg[f'last{n}'] = round(mean(r[field] for r in prior[:n]), 2)
            if 'last10' in leg:
                diff = leg['last5'] - leg['last10']
                leg['form'] = 'L5 above L10' if diff > 0 else 'L5 below L10' if diff < 0 else 'Flat'
        if leg['label'] == FIRST and t['kind'] not in MULTI:
            leg['forecast'] = self.forecasts.get(gid)
            book = normalized_name(t['book'])
            leg['last_price'] = self.prices.get((gid, BOOK_NAMES.get(book, book)))
            decimal = american_to_decimal(t['odds'])
            if decimal and leg['forecast'] is not None:
                leg['model'] = 'Above break-even' if leg['forecast'] > 1/decimal else 'At or below break-even'

    def join(self, tickets, mappings):
        for t in tickets:
            for leg in t['legs']:
                self.resolve(t, leg, mappings.get(leg['id']))
            t['dims'] = dimensions(t)
            keys = [(l['game']['id'], l.get('pid'), l.get('team'), l['label']) for l in t['legs'] if 'game' in l]
            t['selection'] = (str((t['kind'], sorted(map(str, keys)))) if len(keys) == len(t['legs'])
                              else t['date'] + ' ' + t['pick'].casefold())
        return tickets

    def comparison(self, rows, through, team=None, rest=None, start=None):
        candidates = [t['legs'][0] for t in rows if t['kind'] not in MULTI
                      and t['legs'][0]['label'] == FIRST and not t['legs'][0].get('resolution')]
        played = {l['game']['id'] for l in candidates if 'game' in l}
        counts = {'selected': [0, 0], 'passed': [0, 0]}
        missing = 0
        # Use one fixed book and one unit risked per game for the two simulated returns.
        simulated = {'selected': [], 'passed': []}
        teams = defaultdict(lambda: [0, 0])
        for gid, g in self.games.items():
            if (g['date'] > through or start and g['date'] < start or
                    team and team not in (g['away'], g['home'])):
                continue
            if rest:
                prev = (date.fromisoformat(g['date'])-timedelta(days=1)).isoformat()
                b2b = any({p['away'], p['home']} & {g['away'], g['home']} for p in self.slates[prev])
                if (rest == 'Back-to-back') != b2b:
                    continue
            if 'first' not in g:
                missing += 1
                continue
            key = 'selected' if gid in played else 'passed'
            hit = g['first'] >= 2
            counts[key][0] += int(hit)
            counts[key][1] += 1
            decimal = american_to_decimal(self.prices.get((gid, 'betonlineag')))
            if decimal:
                simulated[key].append(decimal - 1 if hit else -1)
            for club in (g['away'], g['home']):
                teams[club][0] += int(gid in played)
                teams[club][1] += 1
        return dict(**counts, missing=missing, unresolved=sum('game' not in l for l in candidates),
                    through=through, simulated={k: dict(n=len(v), roi=mean(v) if v else None)
                                               for k,v in simulated.items()}, teams=teams)
