"""The Review page: AI guesses grouped by merchant, with likely alternatives,
confirm-all, undo, and the decisions you made recently."""

import json

from fastapi.testclient import TestClient

import main
from categorize import provisional_entry
from store import write_json


def _client():
    return TestClient(main.app), {"Authorization": f"Bearer {main.create_token('t@t.com')}"}


def _setup(log=None):
    write_json(main.HISTORY_DIR / "1.json", {"id": "1", "label": "Card Oct 2026", "account_name": "Card",
        "transactions": [
            {"id": 0, "description": "ZZZ UNKNOWN SHOP 1234567", "amount": -7.0, "date": "10/05/2026", "category": "Shopping"},
            {"id": 1, "description": "ZZZ UNKNOWN SHOP 7654321", "amount": -3.0, "date": "10/09/2026", "category": "Shopping"},
            {"id": 2, "description": "QQQ PAYROLL CO", "amount": 500.0, "date": "10/15/2026", "category": "Income"},
            {"id": 3, "description": "TACO BELL 300", "amount": -5.0, "date": "10/02/2026", "category": "Dining"},
        ]})
    write_json(main.CACHE_PATH, {
        "ZZZ UNKNOWN SHOP": provisional_entry("Shopping", 0.6),
        "QQQ PAYROLL CO": provisional_entry("Income", 0.6),
        "TACO BELL": {"category": "Dining", "source": "user_correction", "confidence": 1.0},
    })
    write_json(main.CORRECTIONS_LOG_PATH, log or [])


def _queue(client, auth):
    return {g["key"]: g for g in client.get("/review-queue", headers=auth).json()["pending"]}


def test_the_queue_groups_by_merchant_with_names_and_transactions():
    _setup()
    client, auth = _client()
    q = _queue(client, auth)
    assert set(q) == {"ZZZ UNKNOWN SHOP", "QQQ PAYROLL CO"}
    shop = q["ZZZ UNKNOWN SHOP"]
    assert shop["name"] == "Zzz Unknown Shop" and shop["count"] == 2 and shop["total"] == -10.0
    assert [t["date"] for t in shop["transactions"]] == ["10/09/2026", "10/05/2026"]     # newest first


def test_alternatives_come_from_your_past_corrections_first():
    _setup(log=[
        {"key": "A", "predicted": "Shopping", "corrected": "Groceries", "at": "2026-10-01T00:00:00"},
        {"key": "B", "predicted": "Shopping", "corrected": "Groceries", "at": "2026-10-02T00:00:00"},
        {"key": "C", "predicted": "Shopping", "corrected": "Health", "at": "2026-10-03T00:00:00"},
    ])
    client, auth = _client()
    q = _queue(client, auth)
    assert q["ZZZ UNKNOWN SHOP"]["alternatives"] == ["Groceries", "Health", "Dining"]
    # Money in gets money-in fallbacks, never the guess itself.
    assert q["QQQ PAYROLL CO"]["alternatives"] == ["Transfers", "Zelle", "Other"]


def test_a_change_can_be_undone_including_its_log_line():
    _setup()
    client, auth = _client()
    r = client.post("/correct", headers=auth, json={
        "description": "ZZZ UNKNOWN SHOP 1234567", "category": "Groceries", "predicted_category": "Shopping"}).json()
    assert r["previous"]["source"] == "llm_provisional" and r["logged_at"]
    assert "ZZZ UNKNOWN SHOP" not in _queue(client, auth)
    assert len(json.loads(main.CORRECTIONS_LOG_PATH.read_text())) == 1

    assert client.post("/review/undo", headers=auth,
                       json={"previous": {r["key"]: r["previous"]}, "logged_at": r["logged_at"]}).status_code == 200
    assert _queue(client, auth)["ZZZ UNKNOWN SHOP"]["category"] == "Shopping"     # back in the queue
    assert json.loads(main.CORRECTIONS_LOG_PATH.read_text()) == []


def test_a_confirm_can_be_undone():
    _setup()
    client, auth = _client()
    r = client.post("/review", headers=auth, json={"description": "QQQ PAYROLL CO", "category": "Income"}).json()
    assert "QQQ PAYROLL CO" not in _queue(client, auth)
    client.post("/review/undo", headers=auth, json={"previous": {r["key"]: r["previous"]}})
    assert "QQQ PAYROLL CO" in _queue(client, auth)


def test_undo_refuses_an_unknown_category():
    _setup()
    client, auth = _client()
    r = client.post("/review/undo", headers=auth, json={"previous": {"TACO BELL": "Snacks"}})
    assert r.status_code == 400
    assert json.loads(main.CACHE_PATH.read_text())["TACO BELL"]["category"] == "Dining"


def test_confirm_all_only_confirms_what_the_page_showed_and_undoes_together():
    _setup()
    client, auth = _client()
    r = client.post("/review/confirm-all", headers=auth, json={"keys": ["ZZZ UNKNOWN SHOP", "TACO BELL", "NOPE"]}).json()
    assert r["confirmed"] == ["ZZZ UNKNOWN SHOP"]       # TACO BELL wasn't waiting; NOPE isn't a merchant
    q = _queue(client, auth)
    assert set(q) == {"QQQ PAYROLL CO"}
    assert json.loads(main.CACHE_PATH.read_text())["ZZZ UNKNOWN SHOP"] == "Shopping"
    # Confirming says the AI was right, so nothing is logged as a correction.
    assert json.loads(main.CORRECTIONS_LOG_PATH.read_text()) == []

    client.post("/review/undo", headers=auth, json={"previous": r["previous"], "logged_at": r["logged_at"]})
    assert set(_queue(client, auth)) == {"ZZZ UNKNOWN SHOP", "QQQ PAYROLL CO"}
    assert json.loads(main.REVIEW_LOG_PATH.read_text()) == []


def test_confirm_all_saves_a_category_picked_but_not_yet_saved():
    # Picking Dining for a merchant and then confirming all used to save the
    # AI's guess: the pick was never sent.
    _setup()
    client, auth = _client()
    r = client.post("/review/confirm-all", headers=auth, json={
        "keys": ["ZZZ UNKNOWN SHOP", "QQQ PAYROLL CO"], "changes": {"ZZZ UNKNOWN SHOP": "Dining"}}).json()
    assert r["confirmed"] == ["QQQ PAYROLL CO"] and r["changed"] == ["ZZZ UNKNOWN SHOP"]
    cache = json.loads(main.CACHE_PATH.read_text())
    assert cache["ZZZ UNKNOWN SHOP"]["category"] == "Dining"
    assert cache["QQQ PAYROLL CO"] == "Income"
    assert _queue(client, auth) == {}
    # It was a correction, so it's logged and shows under Recently decided.
    log = json.loads(main.CORRECTIONS_LOG_PATH.read_text())
    assert [(e["key"], e["predicted"], e["corrected"]) for e in log] == [("ZZZ UNKNOWN SHOP", "Shopping", "Dining")]
    recent = client.get("/review-queue", headers=auth).json()["recent"]
    assert {(d["key"], d["to"], d["kind"]) for d in recent} == {
        ("ZZZ UNKNOWN SHOP", "Dining", "changed"), ("QQQ PAYROLL CO", "Income", "confirmed")}

    # One Undo puts back both, and removes the logged correction.
    client.post("/review/undo", headers=auth, json={"previous": r["previous"], "logged_at": r["logged_at"]})
    assert set(_queue(client, auth)) == {"ZZZ UNKNOWN SHOP", "QQQ PAYROLL CO"}
    assert json.loads(main.CORRECTIONS_LOG_PATH.read_text()) == []


def test_a_pick_equal_to_the_guess_is_a_plain_confirmation():
    _setup()
    client, auth = _client()
    r = client.post("/review/confirm-all", headers=auth, json={
        "keys": ["ZZZ UNKNOWN SHOP"], "changes": {"ZZZ UNKNOWN SHOP": "Shopping"}}).json()
    assert r["confirmed"] == ["ZZZ UNKNOWN SHOP"] and r["changed"] == []
    assert json.loads(main.CORRECTIONS_LOG_PATH.read_text()) == []


def test_an_unknown_picked_category_saves_nothing():
    _setup()
    client, auth = _client()
    before = main.CACHE_PATH.read_text()
    r = client.post("/review/confirm-all", headers=auth, json={
        "keys": ["ZZZ UNKNOWN SHOP", "QQQ PAYROLL CO"], "changes": {"ZZZ UNKNOWN SHOP": "Snacks"}})
    assert r.status_code == 400
    assert main.CACHE_PATH.read_text() == before


def test_merchants_confirmed_all_at_once_show_under_recently_decided():
    # Confirm all left no trace on the page: nothing to check or change after.
    _setup()
    client, auth = _client()
    client.post("/review/confirm-all", headers=auth, json={"keys": ["ZZZ UNKNOWN SHOP", "QQQ PAYROLL CO"]})
    recent = client.get("/review-queue", headers=auth).json()["recent"]
    assert {(d["key"], d["from"], d["to"], d["kind"]) for d in recent} == {
        ("ZZZ UNKNOWN SHOP", "Shopping", "Shopping", "confirmed"), ("QQQ PAYROLL CO", "Income", "Income", "confirmed")}
    # Confirming isn't a mistake, so the accuracy record is untouched.
    assert json.loads(main.CORRECTIONS_LOG_PATH.read_text()) == []


def test_a_single_confirm_shows_and_its_undo_takes_it_back():
    _setup()
    client, auth = _client()
    r = client.post("/review", headers=auth, json={"description": "QQQ PAYROLL CO", "category": "Income"}).json()
    recent = client.get("/review-queue", headers=auth).json()["recent"]
    assert [(d["key"], d["kind"]) for d in recent] == [("QQQ PAYROLL CO", "confirmed")]
    client.post("/review/undo", headers=auth, json={"previous": {r["key"]: r["previous"]}, "logged_at": r["logged_at"]})
    assert client.get("/review-queue", headers=auth).json()["recent"] == []


def test_a_later_change_replaces_the_confirmation():
    _setup()
    write_json(main.REVIEW_LOG_PATH, [{"key": "TACO BELL", "category": "Dining", "at": "2026-10-01T00:00:00"}])
    write_json(main.CORRECTIONS_LOG_PATH, [
        {"key": "TACO BELL", "predicted": "Dining", "corrected": "Groceries", "at": "2026-10-05T00:00:00"}])
    client, auth = _client()
    recent = client.get("/review-queue", headers=auth).json()["recent"]
    assert [(d["key"], d["from"], d["kind"]) for d in recent] == [("TACO BELL", "Dining", "changed")]


def test_recently_decided_shows_one_line_per_merchant_with_its_category_now():
    _setup(log=[
        {"key": "TACO BELL", "predicted": "Shopping", "corrected": "Groceries", "at": "2026-10-01T00:00:00"},
        {"key": "TACO BELL", "predicted": "Groceries", "corrected": "Dining", "at": "2026-10-02T00:00:00"},
        {"key": "GONE MERCHANT", "predicted": "Shopping", "corrected": "Dining", "at": "2026-10-03T00:00:00"},
    ])
    client, auth = _client()
    recent = client.get("/review-queue", headers=auth).json()["recent"]
    # The merchant no statement mentions any more is left out.
    assert recent == [{"key": "TACO BELL", "name": "Taco Bell", "from": "Groceries", "to": "Dining",
                       "at": "2026-10-02T00:00:00", "kind": "changed"}]
