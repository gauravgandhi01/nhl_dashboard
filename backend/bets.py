"""Sheet normalization and accounting. Money stays in integer cents."""
from __future__ import annotations

import csv
import hashlib
import io
import math
import re
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation

from .providers import ALIASES, TEAM_NAMES

SEASON = 20262027
START, END = '2026-09-29', '2027-06-30'
TEAMS = {**{t: t for t in TEAM_NAMES}, **ALIASES, 'SJ': 'SJS', 'TB': 'TBL', 'NJ': 'NJD', 'LA': 'LAK'}
PROP = {'pts': 'Points', 'sog': 'Shots', 'ast': 'Assists', 'atg': 'Anytime goal',
        '1st goal': 'First goal', 'otgwg': 'OT winner'}
MULTI = ('Parlay', 'Round Robin')
COLUMNS = {'D', 'Pick', 'Risk', 'Wins', 'R', 'Net', 'Book', 'League', 'Type', 'Odds'}


def cents(s):
    if not s:
        return None
    try:
        return int(round(Decimal(s.replace('$', '').replace(',', '')) * 100))
    except (InvalidOperation, OverflowError) as exc:
        raise ValueError('Invalid money') from exc


def parse_legs(pick, kind):
    """Read shared trailing markets and lines right-to-left, e.g. A o1.5 & B o2.5 SOG."""
    parts = re.split(r'\s*(?:,|&)\s*', pick) if kind in MULTI else [pick]
    legs = []
    suffix = line = direction = None
    for part in reversed(parts):
        text = part.strip()
        name = text
        nth = re.fullmatch(r'(\d+)(?:st|nd|rd|th) Goal\s*-\s*(.+)', text, re.I)
        side = re.fullmatch(r'([A-Za-z.]+)\s+([+-]\d+(?:\.\d+)?)', text)
        market = 'Other'
        player = None
        teams = []
        if nth:
            market, player, line, suffix = 'Nth goal', nth[2], int(nth[1]), None
        elif side and side[1].upper() in TEAMS:
            market, teams, line, suffix = 'Puck line', [TEAMS[side[1].upper()]], float(side[2]), None
        else:
            tail = re.search(r'\s+(ML(?:\s*\(REG\))?|SOG|Pts|Ast|ATG|1st Goal|OTGWG)$', name, re.I)
            if tail:
                suffix = tail[1].lower()
                name = name[:tail.start()].strip()
                line = direction = None
            bet = re.search(r'\s+(?:(1P)\s+)?([ou])\s*(\d+(?:\.\d+)?)$', name, re.I)
            if bet:
                direction, line = bet[2].upper(), float(bet[3])
                name = name[:bet.start()].strip()
                if bet[1] or '/' in name or kind in ('Team Total', 'Total'):
                    suffix = '1P total' if bet[1] else 'Team total' if kind == 'Team Total' else 'Game total'
            if suffix in PROP and (line is not None or suffix in ('atg', '1st goal', 'otgwg')):
                market, player = PROP[suffix], name
            elif suffix:
                codes = re.split(r'\s*/\s*|\s+', name.upper())
                if all(t in TEAMS for t in codes):
                    teams = [TEAMS[t] for t in codes]
                    if suffix.startswith('ml') and len(teams) == 1:
                        market = 'Regulation ML' if 'reg' in suffix else 'Moneyline'
                    elif (suffix in ('1P total', 'Game total') and len(set(teams)) == 2
                          or suffix == 'Team total' and len(teams) == 1):
                        market = suffix
        if market == 'Other':
            line = direction = suffix = None
        label = market
        if line is not None:
            label += f' {direction or ""}{line:g}'
        legs.append(dict(raw=text, market=market, label=label, line=line, direction=direction,
                         name=player, teams=teams))
    return list(reversed(legs))


def parse_csv(raw):
    reader = csv.DictReader(io.StringIO(raw.decode('utf-8-sig')), strict=True)
    if not COLUMNS.issubset(reader.fieldnames or []):
        raise ValueError('Unexpected columns')
    year, last, duplicates, tickets = 2025, 0, Counter(), []
    for row in reader:
        if not (row.get('D') or '').strip():
            continue
        month, day = map(int, row['D'].split('/'))
        if last == 12 and month == 1:
            year += 1
        last = month
        when = date(year, month, day).isoformat()
        if not START <= when <= END or (row.get('League') or '').strip().upper() != 'NHL':
            continue
        if any(row.get(k) is None for k in COLUMNS):
            raise ValueError('Incomplete ticket')
        r = {k: (v or '').strip() for k, v in row.items() if k}
        risk, result, odds = cents(r['Risk']), r['R'].upper(), float(r['Odds']) if r['Odds'] else None
        if (not r['Pick'] or risk is None or risk < 0 or
                odds is not None and (not math.isfinite(odds) or not odds)):
            raise ValueError('Invalid ticket')
        pick, kind = r['Pick'], r['Type']
        signature = repr((when, pick.casefold(), kind, r['Book'], odds, risk))
        duplicates[signature] += 1
        uid = hashlib.sha256(f'{signature}:{duplicates[signature]}'.encode()).hexdigest()[:24]
        legs = parse_legs(pick, kind)
        for i, leg in enumerate(legs):
            leg['id'] = f'{uid}-{i}'
        tickets.append(dict(id=uid, date=when, pick=pick, kind=kind, book=r['Book'], risk=risk,
                            odds=odds, win=cents(r['Wins']), result=result, net=cents(r['Net']) if result else None,
                            timing='Live' if r.get('Live', '').lower() in ('1', 'yes', 'true', 'live') else 'Unknown',
                            legs=legs))
    if not tickets:
        raise ValueError('No season data')
    return tickets


def summary(rows):
    settled = [t for t in rows if t['result'] and t['net'] is not None]
    paid = [t for t in settled if t['risk']]
    risk = sum(t['risk'] for t in paid)
    profit = sum(t['net'] for t in paid)
    record = Counter(t['result'] for t in paid)
    decisions = record['W'] + record['L']
    opened = [t for t in rows if not t['result']]
    return dict(tickets=len(rows), selections=len({t['selection'] for t in rows}),
                paid=len(paid), samples=len({t['selection'] for t in paid}),
                wins=record['W'], losses=record['L'], pushes=record['P'], cashouts=record['CO'],
                hit=record['W']/decisions if decisions else None, risk=risk, profit=profit,
                roi=profit/risk if risk else None,
                flat=sum(t['net']/t['risk'] for t in paid)/len(paid) if paid else None,
                net=sum(t['net'] for t in settled), free=len(settled)-len(paid),
                opened=len(opened), exposure=sum(t['risk'] for t in opened),
                possible=sum(t['win'] for t in opened) if all(t['win'] is not None for t in opened) else None)


def dimensions(t):
    multi = t['kind'] in MULTI
    leg = t['legs'][0]
    price = t['odds']
    odds = ('Unknown' if price is None else '−150 or shorter' if price <= -150 else
            '−149 to −101' if price < -100 else 'Even to +149' if price < 150 else
            '+150 to +299' if price < 300 else '+300 or longer')
    stake = next((name for limit, name in [(0, '$0'), (4999, 'Under $50'), (9999, '$50–99'),
                                          (19999, '$100–199')] if t['risk'] <= limit), '$200+')
    dims = {'Market': [t['kind'] if multi else leg['market']],
            'Line': [t['kind'] if multi else leg['label']], 'Book': [t['book']],
            'Odds': [odds], 'Stake': [stake], 'Month': [t['date'][:7]], 'Day': [t['date']],
            'Status': [t['result'] or 'Open'], 'Timing': [t['timing']]}
    if multi:
        return dims
    if leg.get('player'):
        dims['Player'] = [leg['player']]
    if leg.get('game'):
        g = leg['game']
        dims['Team'] = [leg['team']] if leg.get('team') else [g['away'], g['home']]
        for key, field in [('Opponent', 'opponent'), ('Venue', 'venue'), ('Rest', 'rest'),
                           ('Road trip', 'road'), ('Model', 'model'), ('Recent form', 'form')]:
            if leg.get(field):
                dims[key] = [leg[field]]
    return dims


def breakdown(rows, key):
    groups = defaultdict(list)
    for t in rows:
        for label in t['dims'].get(key, []):
            groups[label].append(t)
    return [dict(label=k, **summary(group)) for k, group in sorted(groups.items())]
