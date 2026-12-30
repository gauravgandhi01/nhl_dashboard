"""Parse paired totals and compare fee-adjusted payouts at a single line."""
from collections import defaultdict
from statistics import median

from .odds_config import REMOVED_BOOKMAKERS, bookmaker_fees
from .odds_client import novig_limit
from .odds_fees import american_to_decimal, effective_american, net_decimal
from .stats import number


def paired_totals(event, market_key, allowed_books=None):
    allowed = set(allowed_books or [])
    seen_books = set()
    for book in event.get('bookmakers', []):
        key = book.get('key')
        if not isinstance(key, str) or not key or key in REMOVED_BOOKMAKERS or key in seen_books or (allowed and key not in allowed):
            continue
        seen_books.add(key)
        markets = [market for market in book.get('markets', []) if market.get('key') == market_key]
        if len(markets) != 1:
            continue
        market = markets[0]
        pairs, limits, invalid = defaultdict(dict), defaultdict(dict), set()
        for outcome in market.get('outcomes', []):
            point, price = number(outcome.get('point')), number(outcome.get('price'))
            side = str(outcome.get('name', '')).lower()
            if point is None or point <= 0 or not (point * 2).is_integer():
                continue
            if side not in {'over', 'under'} or price is None or abs(price) < 100 or not price.is_integer():
                invalid.add(point)
                continue
            if side in pairs[point]:
                invalid.add(point)
            pairs[point][side] = int(price)
            if (limit := novig_limit(key, outcome)) is not None:
                limits[point][side + '_bet_limit'] = limit
        for point, pair in pairs.items():
            if point in invalid or set(pair) != {'over', 'under'}:
                continue
            yield {'bookmaker': key, 'name': book.get('title') or key, 'total': point, **pair, **limits[point],
                   'updated_at': market.get('last_update') or book.get('last_update')}


def fair_over(rows):
    # Remove margin within each book before combining their probabilities.
    probabilities = []
    for row in rows:
        over, under = (1 / american_to_decimal(row[side]) for side in ('over', 'under'))
        probabilities.append(over / (over + under))
    return median(probabilities)


def best_at_line(rows):
    point = rows[0]['total']
    if any(row['total'] != point for row in rows):
        raise ValueError('Cannot compare prices at different totals')
    fees = bookmaker_fees()
    result = {'total': point, 'fair_over': fair_over(rows), 'paired_books': len(rows)}
    for side in ('over', 'under'):
        best = min(rows, key=lambda row: (-net_decimal(row['bookmaker'], row[side], fees), row['bookmaker']))
        if side + '_bet_limit' in best:
            result[side + '_bet_limit'] = best[side + '_bet_limit']
        result.update({side: best[side], side + '_effective': effective_american(best['bookmaker'], best[side], fees),
                       side + '_bookmaker': best['bookmaker'], side + '_name': best['name'],
                       side + '_updated_at': best['updated_at']})
    return result


def total_price(event, allowed_books=None):
    lines = defaultdict(list)
    for row in paired_totals(event, 'totals', allowed_books):
        lines[row['total']].append(row)
    if not lines:
        return None
    # Stable ties prefer broader book coverage, then the smaller threshold.
    point = min(lines, key=lambda value: (round(abs(fair_over(lines[value]) - .5), 12), -len(lines[value]), value))
    return best_at_line(lines[point])
