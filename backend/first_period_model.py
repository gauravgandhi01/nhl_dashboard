"""Current-season, pregame first-period count model and walk-forward evaluation.

All weights are fixed. Sufficient statistics are updated *after* scoring an
entire date. No final score, shot or starting assignment from the game being
predicted enters the rotation forecast.
"""
from collections import defaultdict, deque
from dataclasses import dataclass, field
from itertools import groupby
from math import exp, log, sqrt

from .stats import number

WARMUP = 160


def over(mean):
    return 1 - exp(-mean) * (1 + mean)


@dataclass
class Rate:
    total: float = 0
    n: float = 0

    def add(self, value, exposure=1):
        if value is not None and exposure > 0:
            self.total += value
            self.n += exposure

    @property
    def mean(self):
        return self.total / self.n if self.n else 0

    def relative(self, baseline, prior):
        """Fractional change from league rate with prior league-average exposures."""
        if not baseline or not self.n:
            return 0
        return (self.total / baseline - self.n) / (self.n + prior)


@dataclass
class Profile:
    goals: Rate = field(default_factory=Rate)
    shots: Rate = field(default_factory=Rate)
    xg: Rate = field(default_factory=Rate)
    venue: dict = field(default_factory=lambda: defaultdict(Rate))
    recent: deque = field(default_factory=lambda: deque(maxlen=10))

    def add(self, venue, goals, shots, xg):
        self.goals.add(goals)
        self.shots.add(shots)
        self.xg.add(xg)
        self.venue[venue].add(goals)
        self.recent.append(goals)

    def adjustment(self, league, venue):
        # Overlapping goal windows share one weight. Volume and shot quality
        # stabilize more quickly than first-period goal counts.
        recent = Rate(sum(self.recent), len(self.recent))
        scoring = (.65 * self.goals.relative(league.goals.mean, 45)
                   + .20 * self.venue[venue].relative(league.venue[venue].mean, 35)
                   + .15 * recent.relative(league.goals.mean, 35))
        return (.35 * scoring + .30 * self.shots.relative(league.shots.mean, 16)
                + .35 * self.xg.relative(league.xg.mean, 20))


@dataclass
class Netminder:
    conversion: Rate = field(default_factory=Rate)
    goals_per_xg: Rate = field(default_factory=Rate)

    def adjustment(self, league):
        return (.35 * self.conversion.relative(league.conversion.mean, 600)
                + .65 * self.goals_per_xg.relative(league.goals_per_xg.mean, 90))


class Season:
    def __init__(self):
        self.league = Profile()
        self.attack = defaultdict(Profile)
        self.defense = defaultdict(Profile)
        self.in_net = defaultdict(Netminder)
        self.all_goalies = Netminder()
        self.starts = defaultdict(lambda: deque(maxlen=10))
        self.hits = 0

    @property
    def games(self):
        return int(self.league.goals.n / 2)

    def record(self, game, goalies, team_xg, goalie_xg):
        gid = game['gameId']
        self.hits += game['away']['gf'] + game['home']['gf'] >= 2
        for p in goalies:
            pid = p['playerId']
            if p['starter']:
                self.starts[p['teamId']].append(pid)
            for net in (self.in_net[pid], self.all_goalies):
                net.conversion.add(p['ga'], p['sa'])
                if (gid, pid) in goalie_xg:
                    goals, xg = goalie_xg[gid, pid]
                    net.goals_per_xg.add(goals, xg)
        for side, other in (('away', 'home'), ('home', 'away')):
            offense, defense = game[side], game[other]
            facing = [p for p in goalies if p['teamId'] == defense['id']]
            shots = sum(p['sa'] for p in facing) if facing else None
            xg = team_xg.get((gid, offense['abbrev']))
            for profile in (self.league, self.attack[offense['id']], self.defense[defense['id']]):
                # Venue always refers to the scoring side.
                profile.add(side, offense['gf'], shots, xg)

    def base(self, side, offense, defense):
        venue = self.league.venue[side]
        rate = (venue.total + 40 * self.league.goals.mean) / (venue.n + 40)
        change = (self.attack[offense].adjustment(self.league, side)
                  + self.defense[defense].adjustment(self.league, side))
        return rate * max(.5, 1 + change)

    def goalie_factor(self, team, pid=None):
        ids = [pid] if pid else self.starts[team]
        if not ids:
            return 1.
        changes = [self.in_net[i].adjustment(self.all_goalies) for i in ids]
        return 1 + sum(changes) / len(changes)

    def coverage(self):
        return {'games': self.games, 'warmup': WARMUP, 'shots': self.league.shots.n,
                'team_xg': self.league.xg.n, 'goalie_xg': self.all_goalies.goals_per_xg.n > 0,
                'league_mean': 2 * self.league.goals.mean}

    def project(self, matchup):
        """Return scoring means and local goalie scenarios, keyed by defending side."""
        game = matchup['game']
        if (self.games < WARMUP or not self.league.goals.mean or game.get('game_type') != 2
                or game.get('schedule_state') in ('PPD', 'CNCL')):
            return None
        result = {}
        for side, other in (('away', 'home'), ('home', 'away')):
            defense = matchup[side]
            team = defense['team']['id']
            offense = matchup[other]['team']['id']
            base = self.base(other, offense, team)
            starter = defense['starter']
            pid = starter.get('player_id') if starter.get('status') == 'Confirmed' else None
            rotation = base * self.goalie_factor(team)
            choices = {str(g['id']): base * self.goalie_factor(team, g['id']) for g in defense['goalies']}
            result[side] = {'allowed': choices.get(str(pid), rotation), 'rotation': rotation,
                            'confirmed': pid, 'choices': choices}
        total = sum(r['allowed'] for r in result.values())
        return {**result, 'total': total, 'over': over(total)}


def advanced_inputs(store, season):
    """Only read small existing tables. Join by game ID before adding to any profile."""
    teams = {}
    goalies = {}
    for row in store.load_moneypuck('teams', season)[0]:
        xg = number(row.get('xGoalsFor'))
        if xg is not None and xg >= 0 and row.get('team') and str(row.get('gameId')).isdigit():
            teams[int(row['gameId']), row['team']] = xg
    for row in store.load_moneypuck('goalies', season)[0]:
        xg, goals = number(row.get('xGoals')), number(row.get('goals'))
        if (xg is not None and xg >= 0 and goals is not None and goals >= 0
                and str(row.get('gameId')).isdigit() and str(row.get('playerId')).isdigit()):
            goalies[int(row['gameId']), int(row['playerId'])] = (goals, xg)
    return teams, goalies


def _forecast(state, game, starters):
    means = dict(league=2 * state.league.goals.mean, teams=0., rotation=0., starters=0.)
    for side, other in (('away', 'home'), ('home', 'away')):
        offense, defense = game[side]['id'], game[other]['id']
        base = state.base(side, offense, defense)
        means['teams'] += base
        means['rotation'] += base * state.goalie_factor(defense)
        means['starters'] += base * state.goalie_factor(defense, starters.get(defense))
    return {'date': game['date'], 'id': game['gameId'], 'actual': game['away']['gf'] + game['home']['gf'],
            'known': len(starters) == 2, 'empirical': state.hits / state.games, **means}


def replay(games, saved, advanced):
    state, predictions = Season(), []
    ordered = sorted(games, key=lambda g: (g['date'], g['gameId']))
    for _, day in groupby(ordered, key=lambda g: g['date']):
        batch = []
        for game in day:
            body = (saved.get(game['gameId']) or {}).get('body') or {}
            goalies = body.get('goalies', [])
            if state.games >= WARMUP and state.league.goals.mean:
                starters = {g['teamId']: g['playerId'] for g in goalies if g['starter']}
                predictions.append(_forecast(state, game, starters))
            batch.append((game, goalies))
        for game, goalies in batch:
            state.record(game, goalies, *advanced)
    return state, predictions


def metrics(rows):
    if not rows:
        return None
    n = len(rows)
    result = {'games': n, 'start': rows[0]['date'], 'end': rows[-1]['date'],
              'actual': sum(r['actual'] for r in rows) / n,
              'hit_rate': sum(r['actual'] >= 2 for r in rows) / n,
              'known': sum(r['known'] for r in rows), 'models': {}}
    for key in ('league', 'teams', 'rotation', 'starters'):
        means = [r[key] for r in rows]
        errors = [r[key] - r['actual'] for r in rows]
        probabilities = [over(m) for m in means]
        result['models'][key] = {
            'mean': sum(means) / n,
            'mae': sum(map(abs, errors)) / n,
            'rmse': sqrt(sum(e * e for e in errors) / n),
            'p_over': sum(probabilities) / n,
            'brier': sum((p - (r['actual'] >= 2)) ** 2 for p, r in zip(probabilities, rows)) / n,
            'poisson_loss': sum(r[key] - r['actual'] * log(r[key]) for r in rows) / n,
        }
    result['empirical_brier'] = sum((r['empirical'] - (r['actual'] >= 2)) ** 2 for r in rows) / n
    return result
