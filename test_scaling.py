"""
Pages must not slow down with the square of your history.

The Statements and Accounts pages total each statement against the whole
history (a Zelle payment's settle kind depends on everything you've exchanged
with that person). They used to re-classify the whole history once per
statement: at 46 statements and 1,417 rows that was 0.75 s a page, growing
with statements × rows. The Rules page cleaned every description once per
rule, growing with rules × rows.
"""

from fastapi.testclient import TestClient

import clean
import main
import settle
from store import write_json


def _client():
    return TestClient(main.app), {"Authorization": f"Bearer {main.create_token('t@t.com')}"}


def _statements(n):
    for s in range(n):
        write_json(main.HISTORY_DIR / f"2026110{s}120000.json", {
            "id": f"2026110{s}120000", "label": f"Bank Oct 2026 {s}", "account_name": "Bank",
            "uploaded_at": "2026-11-01T12:00:00", "summary": [],
            "transactions": [
                {"id": 0, "description": "Zelle payment to Jordan Lee", "amount": -20.0,
                 "date": f"10/0{s + 1}/2026", "category": "Zelle", "account_name": "Bank"},
                {"id": 1, "description": "CHIPOTLE 0312", "amount": -12.0,
                 "date": f"10/0{s + 1}/2026", "category": "Dining", "account_name": "Bank"},
            ]})


def _count_classify(monkeypatch):
    calls = []
    real = settle.classify
    monkeypatch.setattr(settle, "classify", lambda *a, **k: calls.append(1) or real(*a, **k))
    return calls


def test_the_statements_list_classifies_the_history_once(monkeypatch):
    _statements(3)
    calls = _count_classify(monkeypatch)
    client, auth = _client()
    r = client.get("/history", headers=auth)
    assert r.status_code == 200 and len(r.json()["uploads"]) == 3
    assert len(calls) == 1


def test_statement_coverage_classifies_the_history_once(monkeypatch):
    _statements(3)
    calls = _count_classify(monkeypatch)
    client, auth = _client()
    assert client.get("/statements/coverage", headers=auth).status_code == 200
    assert len(calls) == 1


def test_classifying_once_gives_the_same_totals_as_classifying_per_statement():
    _statements(3)
    client, auth = _client()
    fast = {u["id"]: u["totals"] for u in client.get("/history", headers=auth).json()["uploads"]}
    universe = main._load_all_transactions()
    for path in main.HISTORY_DIR.glob("*.json"):
        data = main.read_json(path)
        main._annotate_settle(data["transactions"], universe)
        assert main._cashflow_totals(data["transactions"]) == fast[data["id"]]


def test_a_remembered_cleaning_matches_a_fresh_one():
    raw = "SQ *SUNRISE BAKERY 0412"
    first = (clean.clean_description(raw), clean.merchant_key(raw))
    clean.reset_caches()
    assert (clean.clean_description(raw), clean.merchant_key(raw)) == first


def test_cleanings_follow_a_changed_contacts_list(monkeypatch):
    raw = "Zelle payment to Jordan L"
    before = clean.clean_description(raw)
    monkeypatch.setattr(clean, "KNOWN_ZELLE_CONTACTS", ["Jordan Lopez"])
    clean.reset_caches()
    assert clean.clean_description(raw) != before
