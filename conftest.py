"""
Keep the test suite away from real financial data.

Several tests drive the live FastAPI app through TestClient, which means they
run the real upload path against the real files in this directory. That was
harmless while /categorize only read the cache — then it started writing
remembered guesses back, and a stubbed test transaction called "THING" turned
up in the user's actual cache.json.

Every writable data path is redirected to a temp directory for the duration of
each test. Read-only fixtures (Statements/*.pdf) are untouched, so tests that
parse real statements still work.
"""

import pytest


@pytest.fixture(autouse=True)
def isolate_user_data(monkeypatch, tmp_path):
    import categorize
    import main

    history = tmp_path / "history"
    history.mkdir()

    cache = tmp_path / "cache.json"
    cache.write_text("{}")

    # CACHE_PATH lives in categorize and is imported into main's namespace, so
    # both bindings have to move or one of them still points at the real file.
    monkeypatch.setattr(categorize, "CACHE_PATH", cache, raising=False)
    monkeypatch.setattr(main, "CACHE_PATH", cache, raising=False)

    monkeypatch.setattr(main, "HISTORY_DIR", history, raising=False)
    for name in (
        "USERS_PATH", "ZELLE_NAMES_PATH", "ACCOUNTS_PATH", "SETTLE_OVERRIDES_PATH",
        "ANOMALY_DISMISSALS_PATH", "CORRECTIONS_LOG_PATH", "USER_RULES_PATH",
        "RECURRING_CACHE_PATH",
    ):
        if hasattr(main, name):
            monkeypatch.setattr(main, name, tmp_path / f"{name.lower()}.json", raising=False)

    yield
