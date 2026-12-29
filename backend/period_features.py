"""Season-local first period features, shared between online scoring and chronological replay."""

from collections import Counter, defaultdict, deque
from datetime import date
from itertools import groupby
import json

from .first_period_model import WARMUP, replay as v1_replay
from .period_research import SIDES

SHOT_CONTEXT = (
    'close',
    'off_draw_xg',
    'rush_xg',
    'rebound_xg',
    'before_goal_xg',
    'after_goal_xg',
    'early_goal',
    'even_finishing',
)


def games_for(db, season, cutoff):
    for game, period, shots in db.execute(
        """SELECT game,period,shots FROM games
        WHERE season=? AND day<? ORDER BY day,id""",
        (season, cutoff),
    ):
        yield json.loads(game), json.loads(period or '{}'), json.loads(shots or '{}')


def reconcile(game, period, shots):
    """NHL owns official results. A disagreement never turns missing xG into a zero."""
    if not shots:
        return {}, {}, ['missing shots']
    if any(shots[k].get('team', game[k]['abbrev']) != game[k]['abbrev'] for k in SIDES):
        return {}, {}, ['team mismatch']
    if 'invalid xG' in shots['warnings'] or any(shots[k]['goals'] != game[k]['gf'] for k in SIDES):
        return {}, {}, ['goal mismatch']
    warnings = list(shots['warnings'])
    nets = {}
    official = {str(p['playerId']): p for p in period.get('goalies', [])}
    for pid, net in shots['nets'].items():
        p = official.get(pid)
        if not p or p['ga'] != net['ga'] or p['sa'] != net['sa']:
            warnings.append('goalie discrepancy')
        else:
            nets[int(pid)] = net
    return shots, nets, warnings


def day_number(day):
    return date.fromisoformat(day).toordinal()


class Profile:
    def __init__(self):
        self.sums = Counter()
        self.counts = Counter()
        self.recent = deque(maxlen=10)

    def add(self, values):
        self.sums.update(values)
        self.counts.update(values.keys())
        self.recent.append(values)

    def average(self, key, default=None):
        n = self.counts[key]
        return self.sums[key] / n if n else default

    def relative(self, league, key, prior=15):
        mu = league.average(key, 0.0)
        return (self.sums[key] - mu * self.counts[key]) / (self.counts[key] + prior)

    def recent_change(self, key, n):
        avg = self.average(key, 0.0)
        sample = [r[key] for r in list(self.recent)[-n:] if key in r]
        return (sum(sample) - avg * len(sample)) / (len(sample) + 10)


class Form:
    def __init__(self, enriched=False):
        self.enriched = enriched
        self.full_games = defaultdict(list)
        self.games = self.hits = 0
        self.buckets = [0] * 4
        self.league = Profile()
        self.for_team = defaultdict(Profile)
        self.against = defaultdict(Profile)
        self.nets = defaultdict(Profile)
        self.starts = defaultdict(lambda: deque(maxlen=10))
        self.dates = defaultdict(lambda: deque(maxlen=3))
        self.work = defaultdict(list)
        self.issues = Counter()

    def add(self, game, period, raw):
        shots, nets, warnings = reconcile(game, period, raw)
        self.issues.update(warnings)
        if not period:
            self.issues['missing play-by-play'] += 1
        self.games += 1
        total = game['away']['gf'] + game['home']['gf']
        self.hits += total >= 2
        self.buckets[min(total, 3)] += 1
        day = day_number(game['date'])
        if self.enriched:
            for pid, workload in shots.get('workload', {}).items():
                self.full_games[int(pid)].append((day, *workload))
        for p in period.get('goalies', []):
            pid = p['playerId']
            if p['starter']:
                self.starts[p['teamId']].append(pid)
            self.work[pid].append((day, p['starter'], p['sa']))
            v = dict(ga=p['ga'], sa=p['sa'], stop=int(p['ga'] == 0))
            net = nets.get(pid)
            if net:
                v.update(net)
                v['net_sa'] = net['sa']
                v['net_ga'] = net['ga']
                v['gsax'] = net['xga'] - net['ga']
            self.nets[pid].add(v)
        for side, other in (('away', 'home'), ('home', 'away')):
            offense, defense = game[side]['id'], game[other]['id']
            self.dates[offense].append((day, side))
            values = {'gf': game[side]['gf'], 'gf_' + side: game[side]['gf']}
            if period:
                values.update(period['teams'][side])
                values['drawn'] = period['teams'][other]['penalties']
            if shots:
                s = shots[side]
                for key in (
                    'xg',
                    'danger',
                    'rush',
                    'rebound',
                    'sog',
                    'xg5',
                    'xg10',
                    'pp_xg',
                    'even_xg',
                    'even',
                    'even_goals',
                ):
                    values[key] = s[key]
                values['unblocked'] = s['attempts']
                if self.enriched:
                    values.update({k: s[k] for k in SHOT_CONTEXT if k in s})
                    values['even_finishing'] = s['even_goals'] - s['even_xg']
                if s['attempts']:
                    values['quality'] = s['xg'] / s['attempts']
                values['xg_' + side] = s['xg']
                # Opponent strength is measured before this game is added.
                values['adjusted_for'] = s['xg'] - self.against[defense].relative(self.league, 'xg')
                values['adjusted_against'] = s['xg'] - self.for_team[offense].relative(self.league, 'xg')
            self.for_team[offense].add(values)
            self.against[defense].add(values)
            self.league.add(values)

    def goalie(self, pid, day):
        p = self.nets[pid]
        hits = p.sums
        prior = 120
        recent = [w for w in self.work[pid] if day - w[0] <= 7]
        starts = [d for d, started, _ in self.work[pid] if started]
        consecutive = 0
        for d in reversed(starts):
            if day - d != consecutive + 1:
                break
            consecutive += 1
        result = {
            'gsax': hits['gsax'] / (p.counts['gsax'] + 15),
            'xga': (hits['xga'] - self.league.average('xg', 0) * p.counts['xga']) / (p.counts['xga'] + 15),
            'ga': (hits['ga'] - self.league.average('gf', 0) * p.counts['ga']) / (p.counts['ga'] + 15),
            'sv': 1 - (hits['ga'] + 0.1 * prior) / (hits['sa'] + prior),
            'matched_sv': 1 - (hits['net_ga'] + 0.1 * prior) / (hits['net_sa'] + prior)
            if p.counts['net_ga']
            else None,
            'xsv': 1 - (hits['xga'] + 0.1 * prior) / (hits['expected_sog'] + prior),
            'danger_sv': 1 - (hits['danger_ga'] + 6) / (hits['danger'] + 20),
            'rebounds': (hits['rebounds'] + 10) / (hits['net_sa'] + prior),
            'shutout': (hits['stop'] + 6) / (p.counts['stop'] + 15),
            'rest': min(day - starts[-1] - 1, 7) if starts else 3,
            'consecutive': consecutive,
            'last_week': sum(w[2] for w in recent),
            'recent': p.recent_change('gsax', 5),
            'sample': p.counts['ga'],
        }
        if self.enriched:
            games = self.full_games[pid]
            result['full_gsax'] = sum(g[3] for g in games) / (len(games) + 15)
            result['full_minutes_7'] = sum(g[1] for g in games if day - g[0] <= 7) / 60
            result['full_shots_3'] = sum(g[2] for g in games if day - g[0] <= 3)
        return result

    def net(self, team, pid, day):
        ids = [pid] if pid else list(self.starts[team]) or [None]
        rates = [self.goalie(i, day) for i in ids]
        return {
            key: sum(r[key] for r in rates) / len(rates) if all(r[key] is not None for r in rates) else None
            for key in rates[0]
        }

    def features(self, game, starters):
        day = day_number(game['date'])
        out = {}
        for side, other in (('away', 'home'), ('home', 'away')):
            team, opp = game[side]['id'], game[other]['id']
            a, d = self.for_team[team], self.against[opp]
            row = {'home': float(side == 'home')}
            for tag, profile in [('attack', a), ('defense', d)]:
                for key in (
                    'gf',
                    'xg',
                    'quality',
                    'danger',
                    'sog',
                    'unblocked',
                    'attempts',
                    'even_xg',
                    'even',
                    'even_goals',
                    'early5',
                    'early10',
                    'xg5',
                    'xg10',
                    'rush',
                    'rebound',
                    'pp',
                    'penalties',
                    'drawn',
                    'pp_attempts',
                    'pp_xg',
                ):
                    row[tag + '_' + key] = profile.relative(self.league, key)
                if self.enriched:
                    for key in SHOT_CONTEXT:
                        row[tag + '_context_' + key] = profile.relative(self.league, key)
                row[tag + '_adjusted'] = profile.relative(
                    self.league, 'adjusted_for' if tag == 'attack' else 'adjusted_against'
                )
                for key in ('gf', 'xg'):
                    row[tag + '_venue_' + key] = profile.relative(self.league, key + '_' + side)
                    for n in (5, 10):
                        row[f'{tag}_{key}_{n}'] = profile.recent_change(key, n)
            dates = self.dates[team]
            rest = day - dates[-1][0] - 1 if dates else 3
            row.update(
                rest=min(7, rest),
                back_to_back=int(rest == 0),
                three_in_four=int(len(dates) >= 2 and day - dates[-2][0] <= 3),
                trip=sum(where == 'away' for _, where in dates),
            )
            row.update(
                {
                    'goalie_' + k: v
                    for k, v in self.net(opp, starters.get(other), day).items()
                    if k not in ('sample', 'matched_sv')
                }
            )
            out[side] = row
        return out

    def team_summary(self, team):
        a, d = self.for_team[team], self.against[team]
        return {
            'games': a.counts['xg'],
            'xgf': a.average('xg'),
            'xga': d.average('xg'),
            'danger': a.average('danger'),
            'early': a.average('early10'),
            'pp': a.average('pp_xg'),
            'even': a.average('even_xg'),
        }


def combine(features):
    a, h = features['away'], features['home']
    return {k: a[k] + h[k] for k in a if k != 'home'}


def starting_ids(game, period):
    by_team = {p['teamId']: p['playerId'] for p in period.get('goalies', []) if p['starter']}
    return {side: by_team.get(game[side]['id']) for side in SIDES}


def baseline(db, season, games):
    team_xg, goalie_xg = {}, {}
    for gid, body in db.execute('SELECT id,data FROM v1inputs JOIN games USING(id) WHERE season=?', (season,)):
        data = json.loads(body)
        team_xg.update({(gid, team): value for team, value in data['teams'].items()})
        goalie_xg.update({(gid, int(pid)): value for pid, value in data['goalies'].items()})
    _, rows = v1_replay(
        [g for g, _, _ in games], {g['gameId']: {'body': p} for g, p, _ in games}, (team_xg, goalie_xg)
    )
    return {r['id']: r for r in rows}


def samples(db, season, cutoff, enriched=False):
    games = list(games_for(db, season, cutoff))
    v1 = baseline(db, season, games)
    state, rows = Form(enriched), []
    for _, batch in groupby(games, lambda g: g[0]['date']):
        batch = list(batch)
        if state.games >= WARMUP:
            for g, p, _ in batch:
                starters = starting_ids(g, p)
                support = min(state.nets[pid].counts['ga'] for pid in starters.values())
                rows.append(
                    dict(
                        game=g,
                        buckets=tuple(state.buckets),
                        base=v1[g['gameId']],
                        rotation=state.features(g, {}),
                        starters=state.features(g, starters),
                        sample=support,
                    )
                )
        for g, p, s in batch:
            state.add(g, p, s)
    return state, rows
