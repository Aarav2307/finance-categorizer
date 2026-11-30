"""The Rules page: each transaction counted at the step that decides it, and
rules and saved answers editable in place."""

import json

from fastapi.testclient import TestClient

import main
from categorize import provisional_entry
from store import write_json


def _client():
    return TestClient(main.app), {"Authorization": f"Bearer {main.create_token('t@t.com')}"}


def _history(rows):
    write_json(main.HISTORY_DIR / "1.json", {"id": "1", "label": "Card Oct 2026", "account_name": "Card",
        "transactions": [{"id": i, "description": d, "amount": a, "date": "10/05/2026", "category": c}
                         for i, (d, a, c) in enumerate(rows)]})


def _setup():
    _history([
        ("TACO BELL 300 MADISON", -5.0, "Dining"),          # saved answer
        ("VENMO PAYMENT 123", -20.0, "Other"),              # your rule
        ("CHIPOTLE 0312 MADISON WI", -10.0, "Dining"),      # built-in rule
        ("ZZZ UNKNOWN SHOP", -7.0, "Shopping"),             # the AI
        ("VENMO SPLIT DINNER", -3.0, "Other"),              # your rule (a second Venmo row)
    ])
    write_json(main.CACHE_PATH, {
        "TACO BELL": {"category": "Dining", "source": "user_correction", "confidence": 1.0},
        "ZZZ UNKNOWN SHOP": provisional_entry("Shopping", 0.6),     # a guess, not a saved answer
    })
    write_json(main.USER_RULES_PATH, [{"pattern": "VENMO", "category": "Other"}])


def test_each_transaction_is_counted_at_the_step_that_decides_it():
    _setup()
    client, auth = _client()
    o = client.get("/rules/overview", headers=auth).json()
    assert o["total"] == 5
    assert o["steps"] == {"saved": 1, "rules": 2, "builtin": 1, "ai": 1}
    assert [s["key"] for s in o["saved"]] == ["TACO BELL"]            # the guess isn't a saved answer
    assert o["saved"][0]["transactions"] == 1
    rule = o["rules"][0]
    assert (rule["pattern"], rule["matches"], rule["overridden"]) == ("VENMO", 2, 0)


def test_a_preview_counts_matches_and_what_would_change_without_saving():
    _setup()
    client, auth = _client()
    before = main.USER_RULES_PATH.read_bytes()
    p = client.post("/rules/preview", headers=auth, json={"pattern": "dinner", "category": "Dining"}).json()
    assert (p["matches"], p["overridden"], p["would_change"]) == (1, 0, 1)    # Other -> Dining
    p = client.post("/rules/preview", headers=auth, json={"pattern": "taco", "category": "Shopping"}).json()
    assert (p["matches"], p["overridden"], p["would_change"]) == (1, 1, 0)    # TACO BELL keeps its saved answer
    assert main.USER_RULES_PATH.read_bytes() == before
    assert client.post("/rules/preview", headers=auth, json={"pattern": "t"}).json()["matches"] == 0


def test_changing_a_rules_category():
    _setup()
    client, auth = _client()
    assert client.patch("/rules", headers=auth, json={"pattern": "venmo", "category": "Transfers"}).status_code == 200
    assert json.loads(main.USER_RULES_PATH.read_text())[0]["category"] == "Transfers"
    assert client.patch("/rules", headers=auth, json={"pattern": "NOPE", "category": "Dining"}).status_code == 404
    assert client.patch("/rules", headers=auth, json={"pattern": "VENMO", "category": "Snacks"}).status_code == 400


def test_changing_and_forgetting_a_saved_answer():
    _setup()
    client, auth = _client()
    assert client.patch("/cache", headers=auth, json={"key": "TACO BELL", "category": "Groceries"}).status_code == 200
    assert json.loads(main.CACHE_PATH.read_text())["TACO BELL"]["category"] == "Groceries"
    # Every transaction from that merchant follows it on the next read.
    rows = client.get("/history/1", headers=auth).json()["transactions"]
    assert rows[0]["category"] == "Groceries"
    # Changing your own answer isn't a model error, so nothing is logged.
    assert not main.CORRECTIONS_LOG_PATH.exists() or json.loads(main.CORRECTIONS_LOG_PATH.read_text()) == []
    assert client.patch("/cache", headers=auth, json={"key": "NOT A MERCHANT", "category": "Dining"}).status_code == 404
    # A merchant in your statements with no saved answer yet gets one.
    assert client.patch("/cache", headers=auth, json={"key": "CHIPOTLE", "category": "Groceries"}).status_code == 200
    assert json.loads(main.CACHE_PATH.read_text())["CHIPOTLE"]["category"] == "Groceries"

    r = client.delete("/cache", headers=auth, params={"key": "TACO BELL"})
    assert r.status_code == 200 and "before-delete-answer" in r.json()["backup"]
    assert "TACO BELL" not in json.loads(main.CACHE_PATH.read_text())


def test_merchants_show_their_saved_answer_and_can_get_one():
    _setup()
    client, auth = _client()
    m = {x["key"]: x for x in client.get("/merchants", headers=auth).json()["merchants"]}
    assert m["TACO BELL"]["saved_category"] == "Dining"
    assert m["CHIPOTLE"]["saved_category"] is None
    client.patch("/cache", headers=auth, json={"key": "CHIPOTLE", "category": "Groceries"})
    m = {x["key"]: x for x in client.get("/merchants", headers=auth).json()["merchants"]}
    assert m["CHIPOTLE"]["saved_category"] == "Groceries" and m["CHIPOTLE"]["categories"] == ["Groceries"]
