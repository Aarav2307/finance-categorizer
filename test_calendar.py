"""The Calendar dashboard's data: days add up to the month, and gaps are named."""

import json

from fastapi.testclient import TestClient

import main
from store import write_json


def _client():
    return TestClient(main.app), {"Authorization": f"Bearer {main.create_token('t@t.com')}"}


def _statement(uid, account, rows, label="Test", empty=False):
    write_json(main.HISTORY_DIR / f"{uid}.json", {
        "id": uid, "label": label, "account_name": account, "empty_statement": empty,
        "transactions": [{"id": i, "description": d, "amount": a, "date": dt, "category": c,
                          "account_name": account} for i, (dt, d, a, c) in enumerate(rows)]})


def test_days_add_up_to_the_months_spending():
    _statement("1", "Card", [
        ("11/02/2026", "AMAZON", -100.0, "Shopping"),
        ("11/02/2026", "CHIPOTLE", -12.5, "Dining"),
        ("11/15/2026", "AMAZON REFUND", 20.0, "Shopping"),      # a refund reduces spending
        ("11/16/2026", "PAYROLL", 900.0, "Income"),             # income is not spending
        ("11/17/2026", "CARD PAYMENT", -300.0, "Transfers"),    # neither
    ])
    client, auth = _client()
    cal = client.get("/dashboard/calendar?month=2026-11", headers=auth).json()
    dash = client.get("/dashboard?month=2026-11", headers=auth).json()

    nov = cal["months"][-1]
    assert nov["month"] == "2026-11" and len(cal["months"]) == 12
    assert nov["days"] == {"2": 112.5, "15": -20.0}
    assert nov["total"] == round(-dash["current_month"]["spending"], 2) == 92.5
    assert cal["days_by_category"]["2"] == {"Shopping": 100.0, "Dining": 12.5}


def test_twelve_months_end_at_the_chosen_month_across_a_year_boundary():
    client, auth = _client()
    months = [m["month"] for m in client.get("/dashboard/calendar?month=2026-02", headers=auth).json()["months"]]
    assert months[0] == "2025-03" and months[-1] == "2026-02" and len(months) == 12


def test_an_account_missing_this_months_statement_is_named():
    _statement("1", "UWCU", [("10/05/2026", "RENT", -900.0, "Housing")])
    _statement("2", "Card", [("10/05/2026", "AMAZON", -10.0, "Shopping"),
                             ("11/05/2026", "AMAZON", -10.0, "Shopping")])
    client, auth = _client()
    assert client.get("/dashboard/calendar?month=2026-11", headers=auth).json()["missing_accounts"] == ["UWCU"]


def test_an_uploaded_empty_month_is_not_missing():
    _statement("1", "Chase", [("02/05/2026", "COFFEE", -3.68, "Dining")])
    _statement("2", "Chase", [], label="Chase Mar 2026", empty=True)
    client, auth = _client()
    assert client.get("/dashboard/calendar?month=2026-03", headers=auth).json()["missing_accounts"] == []


def test_a_bad_month_is_a_400():
    client, auth = _client()
    assert client.get("/dashboard/calendar?month=2026-13", headers=auth).status_code == 400
