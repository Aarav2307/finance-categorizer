"""
Who can get in. Every account sees all of the data, so each way in is guarded:
sign-up only makes the first account, sign-up input is checked, only this
computer's own host names are answered, a removed account's token stops
working, and repeated wrong passwords are slowed down.
"""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import backup
import main
import manage_users
from store import write_json

GOOD = {"first_name": "Ada", "last_name": "Lovelace", "email": "Ada@Example.com",
        "phone": "", "password": "correct horse"}


def _client():
    return TestClient(main.app)


def _no_accounts():
    write_json(main.USERS_PATH, {"users": []})


# ── Sign-up ───────────────────────────────────────────────────────────────────

def test_sign_up_makes_the_first_account_only():
    _no_accounts()
    c = _client()
    assert c.get("/auth/status").json() == {"registration_open": True}
    r = c.post("/register", json=GOOD)
    assert r.status_code == 200 and r.json()["user"]["email"] == "ada@example.com"
    assert c.get("/history", headers={"Authorization": f"Bearer {r.json()['token']}"}).status_code == 200

    assert c.get("/auth/status").json() == {"registration_open": False}
    r = c.post("/register", json={**GOOD, "email": "eve@example.com"})
    assert r.status_code == 403 and "manage_users.py add" in r.json()["detail"]
    assert manage_users.list_accounts() == ["ada@example.com"]


@pytest.mark.parametrize("change,reason", [
    ({"email": ""}, "valid email"),
    ({"email": "not-an-email"}, "valid email"),
    ({"password": ""}, "at least 8"),
    ({"password": "short"}, "at least 8"),
    ({"first_name": "  "}, "first and last name"),
])
def test_sign_up_input_is_checked(change, reason):
    """A blank email and password used to make a working account."""
    _no_accounts()
    r = _client().post("/register", json={**GOOD, **change})
    assert r.status_code == 400 and reason in r.json()["detail"]
    assert manage_users.list_accounts() == []


# ── Only this computer ────────────────────────────────────────────────────────

@pytest.mark.parametrize("host,allowed", [
    ("localhost:8000", True), ("127.0.0.1:8000", True), ("[::1]:8000", True),
    ("attacker.example", False), ("localhost.attacker.example:8000", False),
    ("127.0.0.1.nip.io", False),
])
def test_only_this_computers_names_are_answered(host, allowed):
    """A page that re-points its own domain at 127.0.0.1 still sends its own
    name in Host — that's what turns it away."""
    _no_accounts()
    r = _client().post("/register", json=GOOD, headers={"Host": host})
    assert (r.status_code != 400) == allowed
    if not allowed:
        assert r.json() == {"detail": "Unknown host."}
        assert manage_users.list_accounts() == []


# ── A removed account is locked out at once ───────────────────────────────────

def test_a_removed_accounts_token_stops_working():
    token = main.create_token("gate@test.com")
    c = _client()
    auth = {"Authorization": f"Bearer {token}"}
    assert c.get("/history", headers=auth).status_code == 200
    manage_users.remove(["gate@test.com"])
    r = c.get("/history", headers=auth)
    assert r.status_code == 401 and "no longer exists" in r.json()["detail"]


# ── Guessing passwords ────────────────────────────────────────────────────────

def _login(c, email, password):
    return c.post("/login", json={"email": email, "password": password})


@pytest.fixture
def ada():
    _no_accounts()
    manage_users.add("ada@example.com", "Ada", "Lovelace", "correct horse")


def test_repeated_wrong_passwords_are_refused_for_a_while(ada, monkeypatch):
    c = _client()
    for _ in range(main.MAX_FAILED_LOGINS):
        assert _login(c, "ada@example.com", "wrong").status_code == 401
    r = _login(c, "ada@example.com", "correct horse")    # even the right one, for now
    assert r.status_code == 429 and "Try again in 15 minutes" in r.json()["detail"]

    # 15 minutes later
    later = {k: [t - main.LOGIN_WINDOW for t in v] for k, v in main._failed_logins.items()}
    monkeypatch.setattr(main, "_failed_logins", later)
    assert _login(c, "ada@example.com", "correct horse").status_code == 200


def test_a_correct_login_resets_the_count(ada):
    c = _client()
    for _ in range(main.MAX_FAILED_LOGINS - 1):
        _login(c, "ada@example.com", "wrong")
    assert _login(c, "ADA@example.com ", "correct horse").status_code == 200
    for _ in range(main.MAX_FAILED_LOGINS - 1):
        assert _login(c, "ada@example.com", "wrong").status_code == 401


def test_an_unknown_email_is_treated_the_same(ada):
    """Same answers, same lock-out: the response never says who has an account."""
    c = _client()
    known = [_login(c, "ada@example.com", "wrong").json() for _ in range(main.MAX_FAILED_LOGINS + 1)]
    unknown = [_login(c, "nobody@example.com", "wrong").json() for _ in range(main.MAX_FAILED_LOGINS + 1)]
    assert known == unknown


# ── manage_users.py ───────────────────────────────────────────────────────────

def test_add_hashes_the_password_and_checks_input():
    manage_users.add("New@Example.com", "New", "Person", "long enough")
    user = next(u for u in main.load_users() if u["email"] == "new@example.com")
    assert user["hashed_password"] != "long enough"
    assert main.verify_password("long enough", user["hashed_password"])
    for bad in [("x", "A", "B", "long enough"), ("new2@example.com", "A", "B", "short"),
                ("new@example.com", "A", "B", "long enough")]:
        with pytest.raises(ValueError):
            manage_users.add(*bad)


def test_remove_backs_up_first_and_wont_remove_everyone():
    safety = manage_users.remove(["t@t.com"])
    held = backup.read_archive(backup.resolve(safety))[1]["users.json"]
    assert b"t@t.com" in held
    assert manage_users.list_accounts() == ["gate@test.com"]
    with pytest.raises(ValueError, match="every account"):
        manage_users.remove(["gate@test.com"])
    with pytest.raises(ValueError, match="no account"):
        manage_users.remove(["ghost@test.com"])


def test_the_command_line(capsys):
    assert manage_users._main(["list"]) == 0
    out = capsys.readouterr().out
    assert out.split() == ["t@t.com", "gate@test.com"] and "hashed" not in out
    assert manage_users._main(["remove", "t@t.com"]) == 0
    assert manage_users._main(["remove"]) == 2
