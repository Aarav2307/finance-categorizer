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


def test_the_month_still_running_is_not_missing_anything():
    # Its statements come out after it ends; on the 2nd of the month, warning
    # that they're missing was a false alarm on the first screen.
    from datetime import date
    today = date.today()
    this = f"{today.year}-{today.month:02d}"
    py, pm = (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)
    _statement("1", "Bank", [(f"{pm:02d}/05/{py}", "RENT", -900.0, "Housing")])
    client, auth = _client()
    assert client.get(f"/dashboard/calendar?month={this}", headers=auth).json()["missing_accounts"] == []
    assert client.get(f"/dashboard/calendar?month={py}-{pm:02d}", headers=auth).json()["missing_accounts"] == []


def test_an_uploaded_empty_month_is_not_missing():
    _statement("1", "Chase", [("02/05/2026", "COFFEE", -3.68, "Dining")])
    _statement("2", "Chase", [], label="Chase Mar 2026", empty=True)
    client, auth = _client()
    assert client.get("/dashboard/calendar?month=2026-03", headers=auth).json()["missing_accounts"] == []


def _today(monkeypatch, y, m, d):
    import datetime as dt
    class Today(dt.date):
        @classmethod
        def today(cls): return dt.date(y, m, d)
    monkeypatch.setattr(main, "date_type", Today)


def test_early_in_a_month_the_page_opens_on_the_last_one(monkeypatch):
    # December 4th: a couple of December card charges are in, but November is
    # the month there is to review.
    _today(monkeypatch, 2026, 12, 4)
    _statement("1", "Card", [("10/05/2026", "AMAZON", -10.0, "Shopping"),
                             ("11/05/2026", "AMAZON", -10.0, "Shopping"),
                             ("12/02/2026", "AMAZON", -10.0, "Shopping")])
    client, auth = _client()
    assert client.get("/dashboard/opening-month", headers=auth).json() == {"month": "2026-11"}


def test_it_opens_on_the_newest_month_with_anything_in_it(monkeypatch):
    # No November statements yet: October, not an empty November.
    _today(monkeypatch, 2026, 12, 4)
    _statement("1", "Card", [("09/05/2026", "AMAZON", -10.0, "Shopping"),
                             ("10/05/2026", "AMAZON", -10.0, "Shopping")])
    client, auth = _client()
    assert client.get("/dashboard/opening-month", headers=auth).json() == {"month": "2026-10"}


def test_with_nothing_earlier_it_opens_on_this_month(monkeypatch):
    _today(monkeypatch, 2026, 12, 4)
    client, auth = _client()
    assert client.get("/dashboard/opening-month", headers=auth).json() == {"month": "2026-12"}
    _statement("1", "Card", [("12/02/2026", "AMAZON", -10.0, "Shopping")])
    assert client.get("/dashboard/opening-month", headers=auth).json() == {"month": "2026-12"}


def test_a_bad_month_is_a_400():
    client, auth = _client()
    assert client.get("/dashboard/calendar?month=2026-13", headers=auth).status_code == 400


# ── Statements coverage ───────────────────────────────────────────────────────

def _kinds(cov, account):
    row = next(a for a in cov["accounts"] if a["name"] == account)
    return {c["month"]: c["kind"] for c in row["cells"]}


def _accounts(*accts):
    write_json(main.ACCOUNTS_PATH, {"accounts": [{"name": n, "type": t} for n, t in accts]})


def test_coverage_marks_statements_gaps_and_quiet_months(monkeypatch):
    import datetime as dt
    class Today(dt.date):
        @classmethod
        def today(cls): return dt.date(2026, 11, 30)
    monkeypatch.setattr(main, "date_type", Today)
    _accounts(("Card", "credit_card"), ("Chase", "bank"))
    _statement("1", "Card", [("08/05/2026", "AMAZON", -10.0, "Shopping")], label="Card Aug 2026")
    _statement("2", "Card", [("10/05/2026", "AMAZON", -20.0, "Shopping"),
                             ("10/06/2026", "UW BURSAR", -9000.0, "Education")], label="Card Oct 2026")
    _statement("3", "Chase", [], label="Chase Sep 2026", empty=True)
    client, auth = _client()
    cov = client.get("/statements/coverage", headers=auth).json()

    assert cov["months"] == ["2026-08", "2026-09", "2026-10", "2026-11"]
    assert _kinds(cov, "Card") == {"2026-08": "statement", "2026-09": "missing", "2026-10": "statement", "2026-11": "due"}
    assert _kinds(cov, "Chase") == {"2026-08": "before", "2026-09": "empty", "2026-10": "missing", "2026-11": "due"}
    assert cov["statement_count"] == 3 and cov["missing"] == 2
    oct_cell = next(c for c in next(a for a in cov["accounts"] if a["name"] == "Card")["cells"] if c["month"] == "2026-10")
    s = oct_cell["statements"][0]
    assert (s["spending"], s["shade"]) == (9020.0, 20.0)      # tuition left out of the shading only


def test_an_account_not_in_use_has_no_missing_months_after_its_last():
    _accounts(("AMEX", "credit_card"))
    _statement("1", "AMEX", [("01/05/2026", "SHOP", -10.0, "Shopping")], label="Amex Jan 2026")
    client, auth = _client()
    assert "missing" in _kinds(client.get("/statements/coverage", headers=auth).json(), "AMEX").values()
    assert client.patch("/accounts/in-use", headers=auth, json={"name": "amex", "in_use": False}).status_code == 200
    kinds = _kinds(client.get("/statements/coverage", headers=auth).json(), "AMEX")
    assert "missing" not in kinds.values() and kinds["2026-02"] == "closed"
    client.patch("/accounts/in-use", headers=auth, json={"name": "AMEX", "in_use": True})
    assert "in_use" not in json.loads(main.ACCOUNTS_PATH.read_text())["accounts"][0]


def test_a_month_with_no_statement_issued_is_not_missing():
    _accounts(("Card", "credit_card"))
    _statement("1", "Card", [("05/05/2026", "SHOP", -10.0, "Shopping")], label="Card May 2026")
    _statement("2", "Card", [("07/05/2026", "SHOP", -10.0, "Shopping")], label="Card Jul 2026")
    client, auth = _client()
    assert _kinds(client.get("/statements/coverage", headers=auth).json(), "Card")["2026-06"] == "missing"
    client.patch("/accounts/no-statement", headers=auth, json={"name": "Card", "month": "2026-06", "none_issued": True})
    assert _kinds(client.get("/statements/coverage", headers=auth).json(), "Card")["2026-06"] == "none_issued"
    assert client.patch("/accounts/no-statement", headers=auth,
                        json={"name": "Card", "month": "2026-13", "none_issued": True}).status_code == 400


def test_the_dashboard_doesnt_ask_for_a_statement_you_said_wont_come():
    _accounts(("UWCU", "bank"), ("AMEX", "credit_card"))
    _statement("1", "UWCU", [("10/05/2026", "RENT", -900.0, "Housing")])
    _statement("2", "AMEX", [("10/05/2026", "SHOP", -10.0, "Shopping")])
    client, auth = _client()
    assert client.get("/dashboard/calendar?month=2026-11", headers=auth).json()["missing_accounts"] == ["AMEX", "UWCU"]
    client.patch("/accounts/in-use", headers=auth, json={"name": "AMEX", "in_use": False})
    client.patch("/accounts/no-statement", headers=auth, json={"name": "UWCU", "month": "2026-11", "none_issued": True})
    assert client.get("/dashboard/calendar?month=2026-11", headers=auth).json()["missing_accounts"] == []
