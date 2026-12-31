import pytest


@pytest.fixture(autouse=True)
def disable_background_odds(monkeypatch):
    """Keep test servers from using the workspace's live odds credentials."""
    monkeypatch.setenv('NHL_FIRST_PERIOD_ODDS_ON_STARTUP', 'false')
    monkeypatch.setenv('NHL_AUTOMATIC_ODDS_REFRESH_ENABLED', 'false')
