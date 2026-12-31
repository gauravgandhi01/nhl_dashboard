"""Offline evaluation using the dashboard's imported NHL closing lines. No API calls."""
import csv
import io
import json
import sqlite3
import zipfile
from collections import defaultdict
from math import sqrt
from statistics import mean

from .puckapi import ROOT
from .moneypuck_raw import ROOT as MP_ROOT
from .prop_context import MODEL, attempt_trend, team_market
from .runtime_db import database_path
from .team_projection import home_probability, team_goals

TRAIN = (20232024, 20242025)
TEST = 20252026


def examples(games):
    for game in games:
        if str(game['id'])[4:6] != '02' or not game.get('closing_total'):
            continue
        p = home_probability(game.get('home_ml'), game.get('away_ml'))
        if p is None or game.get('ended_in') not in ('REG', 'OT', 'SO'):
            continue
        home, away = game['home_score'], game['away_score']
        if game['ended_in'] == 'SO':
            home = away = min(home, away)
        yield game['closing_total'], p, home
        yield game['closing_total'], 1-p, away


def fit(rows):
    # A symmetric split preserves the posted total and treats even-money games equally.
    return sum((p-.5)*(actual-total/2) for total,p,actual in rows) / sum((p-.5)**2 for _,p,_ in rows)


def evaluate(rows, slope):
    errors = [team_goals(total, p, slope) - actual for total, p, actual in rows]
    return dict(mae=mean(map(abs, errors)), rmse=sqrt(mean(e*e for e in errors)), bias=mean(errors))


def skaters(path):
    with zipfile.ZipFile(path) as archive:
        filename, = [name for name in archive.namelist() if name.endswith('.csv')]
        with archive.open(filename) as raw:
            for row in csv.DictReader(io.TextIOWrapper(raw, encoding='utf-8-sig')):
                if row['situation'] != 'all' or row['gameId'][4:6] != '02':
                    continue
                seconds = int(float(row['icetime']))
                if seconds <= 0:
                    continue
                goals, points, shots, attempts = (int(float(row['I_F_' + field]))
                    for field in ('goals', 'points', 'shotsOnGoal', 'shotAttempts'))
                yield dict(day=row['gameDate'], gid=row['gameId'], team=row['playerTeam'], pid=row['playerId'],
                           toi=f'{seconds//60}:{seconds%60:02}', attempts=attempts,
                           outcomes={'point': points > 0, 'goal': goals > 0, 'assist': points > goals,
                                     'shots_over_2.5': shots > 2})


def player_check(rows, lines):
    """Walk forward from 20 prior appearances. No historical prop prices or assumed starters."""
    logs, errors = defaultdict(list), defaultdict(list)
    for row in sorted(rows, key=lambda r: r['day']):
        history = logs[row['pid']]
        game = lines.get(row['gid'])
        if len(history) >= 20 and game and row['team'] in (game['home'], game['away']):
            prob = home_probability(game['home_ml'], game['away_ml'])
            market = team_market(game.get('closing_total'), prob, row['team'] == game['home'])
            attempts = attempt_trend(history[:20], [g['attempts'] for g in history[:20]])
            for stat, outcome in row['outcomes'].items():
                factor = attempts if stat == 'shots_over_2.5' else market
                if not factor:
                    continue
                base = sum(g['outcomes'][stat] for g in history) / len(history)
                adjusted = max(0, min(1, base + factor['delta'] / 100))
                errors[stat].append(((base-outcome)**2, (adjusted-outcome)**2))
        history.insert(0, row)
    return {stat: dict(n=len(pairs), base_brier=mean(x for x, _ in pairs),
                       adjusted_brier=mean(y for _, y in pairs)) for stat, pairs in errors.items()}


def backtest(db):
    seasons = {year: list(examples(json.loads(raw))) for year, raw in
               db.execute('SELECT season,games FROM closing_lines') if year in (*TRAIN, TEST)}
    if not all(seasons.get(year) for year in (*TRAIN, TEST)):
        raise ValueError('Missing closing lines for one or more training or holdout seasons')
    training = [row for year in TRAIN for row in seasons[year]]
    test = seasons[TEST]
    slope = fit(training)
    report = dict(train_games=len(training)//2, holdout_games=len(test)//2, slope=slope,
                  equal_split=evaluate(test, 0), market_split=evaluate(test, slope),
                  training_mean=mean(y for _,_,y in training))
    path = MP_ROOT / 'skaters' / f'{TEST//10000}.zip'
    if path.exists():
        raw, = db.execute('SELECT games FROM closing_lines WHERE season=?', (TEST,)).fetchone()
        report['player_checks'] = player_check(skaters(path), {str(g['id']): g for g in json.loads(raw)})
        report['player_slope'] = MODEL['teamSlope']
    return report


if __name__ == '__main__':
    with sqlite3.connect(database_path(ROOT).resolve().as_uri() + '?mode=ro', uri=True) as db:
        print(json.dumps(backtest(db), indent=2))
