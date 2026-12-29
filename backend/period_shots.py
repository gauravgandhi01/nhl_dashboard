"""Stream MoneyPuck season downloads into compact game-level summaries."""

import argparse
import csv
import io
import zipfile
from collections import defaultdict

from .first_period_stats import integer
from .period_research import connect, years, SIDES, checkpoint, encode
from .providers import ALIASES, parse_mp_teams, parse_mp_goalies
from .moneypuck_raw import file_for
from .stats import number

CODES = {**ALIASES, 'LA': 'LAK', 'NJ': 'NJD', 'SJ': 'SJS', 'TB': 'TBL', 'MON': 'MTL', 'PHX': 'ARI'}


def empty():
    return dict(
        xg=0.0,
        attempts=0,
        goals=0,
        danger=0,
        rush=0,
        rebound=0,
        sog=0,
        xg5=0.0,
        xg10=0.0,
        pp_xg=0.0,
        even_xg=0.0,
        even=0,
        even_goals=0,
        close=0,
        off_draw_xg=0.0,
        rush_xg=0.0,
        rebound_xg=0.0,
        before_goal_xg=0.0,
        after_goal_xg=0.0,
        early_goal=0,
    )


def shot_summaries(rows, year):
    result = {}
    for row in rows:
        if integer(row['isPlayoffGame']) != 0 or integer(row['period']) != 1:
            continue
        gid = integer(row['game_id'])
        if not gid or integer(row['season']) != year:
            raise ValueError('Invalid shot season or game ID')
        if gid < 1000000:
            gid += year * 1000000
        if not str(gid).startswith(f'{year}02'):
            continue
        game = result.setdefault(gid, {'away': empty(), 'home': empty(), 'nets': {}, 'warnings': []})
        side = row['team'].lower()
        s = game[side]
        code = CODES.get(row['teamCode'], row['teamCode'])
        if s.setdefault('team', code) != code:
            raise ValueError(f'Inconsistent team codes for {gid}')
        goal = integer(row['goal'])
        xg = number(row['xGoal'])
        if xg is None or not 0 <= xg <= 1 or goal not in (0, 1):
            game['warnings'].append('invalid xG')
            continue
        on_goal = row['event'] in ('SHOT', 'GOAL')
        secs = int(float(row['time']))
        distance = number(row.get('arenaAdjustedShotDistance'))
        since_draw = number(row.get('timeSinceFaceoff'))
        if distance is not None and 0 < distance <= 20:
            s['close'] += 1
        if since_draw is not None and 0 <= since_draw <= 10:
            s['off_draw_xg'] += xg
        s['rush_xg'] += xg if integer(row['shotRush']) == 1 else 0
        s['rebound_xg'] += xg if integer(row['shotRebound']) == 1 else 0
        # Score before the attempt, including on the first goal.
        if row.get('homeTeamGoals') == row.get('awayTeamGoals') == '0':
            s['before_goal_xg'] += xg
        elif row.get('homeTeamGoals') is not None:
            s['after_goal_xg'] += xg
        s['early_goal'] += goal if secs < 300 else 0
        s['goals'] += goal
        s['attempts'] += 1
        s['sog'] += on_goal
        s['xg'] += xg
        s['danger'] += xg >= 0.2
        s['rush'] += integer(row['shotRush']) == 1
        s['rebound'] += integer(row['shotRebound']) == 1
        s['xg5'] += xg if secs < 300 else 0
        s['xg10'] += xg if secs < 600 else 0
        skaters = [integer(row[k + 'SkatersOnIce']) for k in SIDES]
        if integer(row['shotOnEmptyNet']) == 1:
            continue
        if skaters == [5, 5]:
            s['even_xg'] += xg
            s['even'] += 1
            s['even_goals'] += goal
        if None not in skaters and skaters[0] != skaters[1] and (skaters[0] > skaters[1]) == (side == 'away'):
            s['pp_xg'] += xg
        pid = integer(row['goalieIdForShot'])
        if not pid:
            game['warnings'].append('missing goalie')
            continue
        net = game['nets'].setdefault(
            str(pid), dict(xga=0.0, ga=0, sa=0, danger=0, danger_ga=0, rebounds=0, expected_sog=0.0)
        )
        net['xga'] += xg
        net['ga'] += goal
        net['sa'] += on_goal
        net['danger'] += on_goal and xg >= 0.2
        net['danger_ga'] += goal and xg >= 0.2
        net['rebounds'] += integer(row['shotGeneratedRebound']) == 1
        net['expected_sog'] += number(row.get('xShotWasOnGoal')) or 0.0
    return result


def parse_shots(path, year):
    with zipfile.ZipFile(path) as archive:
        with (
            archive.open(f'shots_{year}.csv') as raw,
            io.TextIOWrapper(raw, encoding='utf-8-sig', newline='') as stream,
        ):
            return shot_summaries(csv.DictReader(stream), year)


def add_workloads(rows, path):
    # Include relief appearances even when a player faced no first-period shots.
    with zipfile.ZipFile(path) as archive:
        name = next(n for n in archive.namelist() if n.endswith('.csv'))
        with archive.open(name) as raw, io.TextIOWrapper(raw, encoding='utf-8-sig', newline='') as stream:
            for r in csv.DictReader(stream):
                gid = integer(r['gameId'])
                if r['situation'] != 'all' or gid not in rows:
                    continue
                secs, shots, xga, ga = (number(r.get(k)) for k in ('icetime', 'ongoal', 'xGoals', 'goals'))
                if None not in (secs, shots, xga, ga) and secs > 0:
                    rows[gid].setdefault('workload', {})[r['playerId']] = [secs, shots, xga - ga]


def import_shots(db, season, force=False):
    key = f'shots:{season}'
    if (
        not force
        and db.execute(
            "SELECT 1 FROM imports WHERE source=? AND json_extract(info,'$.schema')=3", (key,)
        ).fetchone()
        and not db.execute('SELECT 1 FROM games WHERE season=? AND shots IS NULL LIMIT 1', (season,)).fetchone()
    ):
        return
    year = season // 10000
    rows = parse_shots(file_for('shots', year), year)
    add_workloads(rows, file_for('goalies', year))
    if not rows:
        raise ValueError('No MoneyPuck first-period shots')
    old_count = db.execute(
        'SELECT count(*) FROM games WHERE season=? AND shots IS NOT NULL', (season,)
    ).fetchone()[0]
    if len(rows) < old_count:
        raise ValueError('Truncated MoneyPuck archive')
    with db:
        db.executemany(
            'UPDATE games SET shots=? WHERE id=? AND season=?',
            [(encode(s), gid, season) for gid, s in rows.items()],
        )
    checkpoint(db, key, {'games': len(rows), 'schema': 3})
    print(season, len(rows), 'shot summaries', flush=True)


def import_v1(db, seasons, force=False):
    """Backfill the original model's full-game features for an apples-to-apples replay."""
    missing = [
        s
        for s in seasons
        if force
        or not db.execute('SELECT 1 FROM imports WHERE source=?', (f'v1:{s}',)).fetchone()
        or db.execute(
            'SELECT 1 FROM games LEFT JOIN v1inputs USING(id) WHERE season=? AND data IS NULL LIMIT 1', (s,)
        ).fetchone()
    ]
    if not missing:
        return
    path = file_for('teams')
    teams = {s: parse_mp_teams(path, s // 10000) for s in missing}
    for season in missing:
        year = season // 10000
        goalies = parse_mp_goalies(file_for('goalies', year))
        summaries = defaultdict(lambda: {'teams': {}, 'goalies': {}})
        for t in teams[season]:
            summaries[int(t['gameId'])]['teams'][CODES.get(t['team'], t['team'])] = float(t['xGoalsFor'])
        for g in goalies:
            summaries[int(g['gameId'])]['goalies'][g['playerId']] = [float(g['goals']), float(g['xGoals'])]
        with db:
            db.executemany(
                'INSERT OR REPLACE INTO v1inputs VALUES(?,?)',
                [(gid, encode(s)) for gid, s in summaries.items()],
            )
        checkpoint(db, f'v1:{season}', {'games': len(summaries)})
        print(season, len(summaries), 'V1 inputs', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--force', action='store_true')
    parser.add_argument('--season', type=int, action='append')
    args = parser.parse_args()
    db = connect()
    try:
        seasons = args.season or years(5)
        for season in seasons:
            import_shots(db, season, args.force)
        import_v1(db, seasons, args.force)
    finally:
        db.close()
