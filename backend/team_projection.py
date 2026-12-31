"""Use a full-game total and a paired, margin-free win price to split expected scoring."""
from .odds_fees import american_to_decimal
from .stats import number


def home_probability(home, away):
    home, away = (american_to_decimal(number(price)) for price in (home, away))
    if home is None or away is None:
        return None
    return away / (home + away)


def team_goals(total, win_probability, slope):
    return total / 2 + slope * (win_probability - .5)
