"""The Accounts page: each account's statements, spending and card-payment
links, and card payments to a card that isn't an account."""

from fastapi.testclient import TestClient

import main
from store import write_json


def _client():
    return TestClient(main.app), {"Authorization": f"Bearer {main.create_token('t@t.com')}"}


def _statement(id_, account, kind, rows):
    write_json(main.HISTORY_DIR / f"{id_}.json", {"id": id_, "label": f"{account} Oct 2026", "account_name": account,
        "transactions": [{"id": i, "description": d, "amount": a, "date": "10/05/2026", "category": c,
                          "account_name": account, "account_type": kind}
                         for i, (d, a, c) in enumerate(rows)]})


def _setup():
    write_json(main.ACCOUNTS_PATH, {"accounts": [
        {"name": "Bank", "type": "bank"},
        {"name": "UWCU Credit Card", "type": "credit_card", "cycle_start_day": 24},
    ]})
    _statement("1", "Bank", "bank", [
        ("Web Branch:UWCU VISA PAYMENT XX-0000", -100.0, "Credit Card Bill"),
        ("Payment To Chase Card Ending IN 0000", -40.0, "Transfers"),
        ("CHIPOTLE 0312", -12.0, "Dining"),
    ])
    _statement("2", "UWCU Credit Card", "credit_card", [
        ("PAYMENT - THANK YOU", 100.0, "Credit Card Bill"),
        ("TARGET 123", -30.0, "Shopping"),
        ("CHIPOTLE 0312", -8.0, "Dining"),
    ])


def test_each_account_shows_its_spending_and_statements():
    _setup()
    client, auth = _client()
    o = client.get("/accounts/overview", headers=auth).json()
    a = {x["name"]: x for x in o["accounts"]}
    assert a["Bank"]["spent"] == 12.0 and a["Bank"]["transactions"] == 3      # card payments aren't spending
    assert a["UWCU Credit Card"]["spent"] == 38.0
    assert [c["category"] for c in a["UWCU Credit Card"]["top_categories"]] == ["Shopping", "Dining"]
    assert a["UWCU Credit Card"]["cycle_start_day"] == 24
    assert a["Bank"]["statements"] == 1


def test_card_payments_link_the_bank_to_the_card_it_pays():
    _setup()
    client, auth = _client()
    a = {x["name"]: x for x in client.get("/accounts/overview", headers=auth).json()["accounts"]}
    assert a["Bank"]["pays"] == [{"account": "UWCU Credit Card", "count": 1, "total": 100.0}]
    assert a["UWCU Credit Card"]["paid_from"] == [{"account": "Bank", "count": 1, "total": 100.0}]


def test_payments_to_a_card_that_isnt_an_account_are_called_out():
    _setup()
    client, auth = _client()
    u = client.get("/accounts/overview", headers=auth).json()["unknown_cards"]
    assert u == [{"bank": "Bank", "issuer": "Chase", "suggested_name": "Chase Credit Card", "count": 1,
                  "total": 40.0, "payments": [{"date": "10/05/2026", "amount": 40.0}]}]
    # Adding the card links the payments to it.
    client.post("/accounts", headers=auth, json={"name": "Chase Credit Card", "type": "credit_card"})
    o = client.get("/accounts/overview", headers=auth).json()
    assert o["unknown_cards"] == []
    assert {x["name"]: x for x in o["accounts"]}["Chase Credit Card"]["paid_from"][0]["account"] == "Bank"
