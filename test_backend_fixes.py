"""Regression tests for the smaller backend problems found in the audit."""

import json

import pytest
from fastapi.testclient import TestClient

import main
import merchants
from categorize import provisional_entry
from clean import clean_description


def _client():
    return TestClient(main.app), {"Authorization": f"Bearer {main.create_token('t@t.com')}"}


def _upload_csv(client, auth, monkeypatch, rows, model=None):
    monkeypatch.setattr(main, "run_llm", model or (lambda batch: [
        {"id": t["id"], "category": "Dining", "confidence": 0.6} for t in batch]))
    body = "Date,Description,Amount\n" + "".join(f"{d},{desc},{amt}\n" for d, desc, amt in rows)
    return client.post("/categorize", headers=auth, data={"label": "Test"},
                       files={"file": ("stmt.csv", body.encode(), "text/csv")})


# ── Your rule beats a remembered model guess ──────────────────────────────────

def test_a_user_rule_beats_a_remembered_guess_but_not_a_confirmed_answer():
    rules = [{"pattern": "GEICO", "category": "Transport"}]
    guessed = {"GEICO": provisional_entry("Health", 0.6)}
    confirmed = {"GEICO": {"category": "Utilities", "source": "user_correction", "confidence": 1.0}}

    rows = [{"description": "GEICO", "amount": -90.0, "category": "Health"}]
    main.apply_saved_categories(rows, guessed, rules)
    assert rows[0]["category"] == "Transport" and rows[0]["needs_review"] is False

    rows = [{"description": "GEICO", "amount": -90.0, "category": "Health"}]
    main.apply_saved_categories(rows, confirmed, rules)
    assert rows[0]["category"] == "Utilities"


def test_a_user_rule_beats_a_remembered_guess_on_upload(monkeypatch):
    client, auth = _client()
    main.CACHE_PATH.write_text(json.dumps({"GEICO": provisional_entry("Health", 0.6)}))
    main.USER_RULES_PATH.write_text(json.dumps([{"pattern": "GEICO", "category": "Transport"}]))
    r = _upload_csv(client, auth, monkeypatch, [("03/01/2026", "GEICO", "-90.00")])
    t = r.json()["transactions"][0]
    assert (t["category"], t["source"], t["needs_review"]) == ("Transport", "user_rule", False)


# ── Dates sort by date, not as text ───────────────────────────────────────────

def test_dates_sort_chronologically_across_years():
    dates = ["11/23/2026", "12/04/2025", "01/05/2026"]
    assert sorted(dates, key=merchants.date_sort_key) == ["12/04/2025", "01/05/2026", "11/23/2026"]
    assert merchants.date_sort_key("2026-03-01") == "2026-03-01"


def test_merchant_last_seen_is_the_latest_date():
    rows = [{"description": "CHIPOTLE 0312 MADISON WI", "amount": -10.0, "date": d, "category": "Dining"}
            for d in ("12/04/2025", "11/23/2026", "01/05/2026", "02/05/2026", "03/05/2026")]
    m = merchants.summarize(rows, [])["merchants"][0]
    assert (m["first_seen"], m["last_seen"]) == ("12/04/2025", "11/23/2026")


# ── Merchant names ────────────────────────────────────────────────────────────

def test_a_coach_handbag_is_not_a_coach_bus():
    assert clean_description("COACH OUTLET #123 CHICAGO IL") != "Coach USA"
    assert clean_description("COACH USA           8669126224") == "Coach USA"


def test_a_zelle_with_no_usable_name_is_not_pinned_on_a_contact():
    assert clean_description("Web Branch:Zelle A 800-533-6773") == "Zelle"
    assert clean_description("Web Branch:Zelle Nikhil Sharma 800-533-6773") == "Zelle — Nikhil Sharma"


# ── Bad input is a clear 4xx, not a 500 ───────────────────────────────────────

@pytest.mark.parametrize("month", ["2026-13", "2026-00", "26-03", "march"])
def test_an_impossible_month_is_a_400(month):
    client, auth = _client()
    assert client.get(f"/dashboard?month={month}", headers=auth).status_code == 400
    assert client.get(f"/dashboard/transactions?month={month}", headers=auth).status_code == 400


def test_a_csv_row_with_no_amount_is_skipped_not_fatal(monkeypatch):
    client, auth = _client()
    r = _upload_csv(client, auth, monkeypatch, [
        ("03/01/2026", "CHIPOTLE 0312 MADISON WI", "-10.60"),
        ("03/02/2026", "PENDING AUTHORIZATION HOLD", ""),
    ])
    assert r.status_code == 200
    assert [t["description"] for t in r.json()["transactions"]] == ["CHIPOTLE 0312 MADISON WI"]


def test_an_oversized_upload_is_refused(monkeypatch):
    client, auth = _client()
    monkeypatch.setattr(main, "MAX_UPLOAD_BYTES", 100)
    r = client.post("/categorize", headers=auth, data={"label": "x"},
                    files={"file": ("big.csv", b"x" * 500, "text/csv")})
    assert r.status_code == 413


# ── PATCH /history changes categories, nothing else ───────────────────────────

def test_patching_a_statement_only_changes_categories(monkeypatch):
    client, auth = _client()
    upload_id = _upload_csv(client, auth, monkeypatch, [
        ("03/01/2026", "CHIPOTLE 0312 MADISON WI", "-10.60"),
        ("03/02/2026", "NEWEGG INC. 800-390-1119 CA", "-187.78"),
    ]).json()["upload_id"]
    stored = json.loads((main.HISTORY_DIR / f"{upload_id}.json").read_text())["transactions"]

    sent = [dict(t) for t in stored]
    sent[1].update(category="Shopping", amount=-1.0, display_name="Newegg", date="01/01/1999")
    r = client.patch(f"/history/{upload_id}", headers=auth, json={"transactions": sent[1:]})
    assert r.status_code == 200

    after = json.loads((main.HISTORY_DIR / f"{upload_id}.json").read_text())["transactions"]
    assert len(after) == 2                                   # a row left out isn't deleted
    assert after[1]["category"] == "Shopping"
    assert (after[1]["amount"], after[1]["date"]) == (-187.78, "03/02/2026")
    assert "display_name" not in after[1]


@pytest.mark.parametrize("bad", [
    [{"id": 99, "category": "Dining"}],                      # not a row of this upload
    [{"id": 0, "category": "Snacks"}],                       # not a category
    ["not a row"],
])
def test_patching_with_a_bad_row_is_a_400_and_changes_nothing(monkeypatch, bad):
    client, auth = _client()
    upload_id = _upload_csv(client, auth, monkeypatch,
                            [("03/01/2026", "CHIPOTLE 0312 MADISON WI", "-10.60")]).json()["upload_id"]
    path = main.HISTORY_DIR / f"{upload_id}.json"
    before = path.read_bytes()
    assert client.patch(f"/history/{upload_id}", headers=auth, json={"transactions": bad}).status_code == 400
    assert path.read_bytes() == before


# ── Every model guess waits in Review, however confident ─────────────────────

def test_a_confident_model_guess_still_needs_review(monkeypatch):
    """A 0.95 Claude guess skipped Review on upload, then was back in it on
    reload (every remembered guess is provisional): the flag flipped."""
    client, auth = _client()
    r = _upload_csv(client, auth, monkeypatch, [("03/01/2026", "SOME NEW SHOP XYZ", "-12.00")],
                    model=lambda batch: [{"id": t["id"], "category": "Shopping", "confidence": 0.95}
                                         for t in batch])
    upload_id = r.json()["upload_id"]
    assert r.json()["transactions"][0]["needs_review"] is True
    again = client.get(f"/history/{upload_id}", headers=auth).json()["transactions"][0]
    assert again["needs_review"] is True


# ── Login tokens ──────────────────────────────────────────────────────────────

def test_the_token_key_is_not_in_the_source():
    source = open(main.__file__).read()
    assert main.SECRET_KEY not in source
    assert "change-this-secret-in-production" not in source
