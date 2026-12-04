"""
Keep the test suite away from real financial data — except where reading it is
the whole point.

Several tests drive the live FastAPI app through TestClient, which means they
run the real upload path against the real files in this directory. That was
harmless while /categorize only read the cache — then it started writing
remembered guesses back, and a stubbed test transaction called "THING" turned
up in the user's actual cache.json.

So every writable data path is redirected to a temp directory per test. The
exception is `@pytest.mark.real_data`, used by test_real_data_invariants.py,
which exists to check the actual statements and history. Those tests are
read-only; marking them opts out of the redirect, because pointing them at an
empty temp directory made them pass vacuously — green while checking nothing,
which is worse than failing.
"""

import pytest


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "real_data: reads the real history/ and cache.json instead of a temp copy",
    )


@pytest.fixture(autouse=True)
def isolate_user_data(request, monkeypatch, tmp_path):
    # Every test, real_data included: never write to the user's ~/finance-backups.
    import backup
    monkeypatch.setattr(backup, "BACKUP_DIR", tmp_path / "backups")
    monkeypatch.setattr(backup, "_daily_done", None)
    # Nor read this Mac's Time Machine settings: tests that care write their own.
    monkeypatch.setattr(backup, "TM_PLIST", tmp_path / "no-time-machine.plist")

    # Cleaned descriptions are remembered per contacts list; a test must not
    # see names cleaned against another test's list.
    import clean
    clean.reset_caches()

    if request.node.get_closest_marker("real_data"):
        yield          # deliberately reading the real thing
        return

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
        "ANOMALY_DISMISSALS_PATH", "CORRECTIONS_LOG_PATH", "REVIEW_LOG_PATH", "USER_RULES_PATH",
        "RECURRING_CACHE_PATH",
    ):
        if hasattr(main, name):
            monkeypatch.setattr(main, name, tmp_path / f"{name.lower()}.json", raising=False)

    # A token only works for an account that exists, so the made-up emails
    # tests sign tokens for get accounts in the temp users file. TestClient
    # calls itself "testserver", which the Host check must accept.
    from store import write_json
    write_json(main.USERS_PATH, {"users": [
        {"email": e, "first_name": "Test", "last_name": "User", "phone": "",
         "hashed_password": "unused"} for e in ("t@t.com", "gate@test.com")]})
    monkeypatch.setattr(main, "ALLOWED_HOSTS", main.ALLOWED_HOSTS | {"testserver"})
    monkeypatch.setattr(main, "_failed_logins", {})

    # Made-up Zelle contacts: the real list is in gitignored zelle_contacts.json,
    # and tests must pass the same on a fresh clone that has no such file.
    import clean
    monkeypatch.setattr(clean, "_ZELLE_CONTACTS_PATH", tmp_path / "zelle_contacts.json")
    monkeypatch.setattr(clean, "KNOWN_ZELLE_CONTACTS", [
        "Avery", "Dev", "Jordan Lee", "Maya Ortiz", "Nikhil Sharma", "Riya Kapoor", "Sam Okafor",
    ])
    clean.reset_caches()

    # No learned statement formats unless a test writes one here.
    monkeypatch.setattr(main, "LEARNED_FORMATS_DIR", tmp_path / "learned_formats", raising=False)

    yield
