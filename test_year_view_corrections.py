"""
A correction made in the combined "All YYYY" view must stick.

That view has no single upload to PATCH, so it saves only the merchant's
answer (POST /correct) and leaves the stored statement rows untouched. It
still sticks because every read of history — one statement, the year view,
the dashboard — re-applies saved answers (main.apply_saved_categories). This
pins that, so moving the re-application out of a read path can't quietly
start losing year-view edits.
"""

import json

from fastapi.testclient import TestClient

import main


def _upload(client, auth, monkeypatch):
    monkeypatch.setattr(main, "run_llm", lambda batch: [
        {"id": t["id"], "category": "Groceries", "confidence": 0.6} for t in batch])
    csv_bytes = (b"Date,Description,Amount\n"
                 b"03/01/2026,NEWEGG INC. 800-390-1119 CA,-187.78\n"
                 b"03/02/2026,CHIPOTLE 0312 MADISON WI,-10.60\n")
    r = client.post("/categorize", headers=auth, data={"label": "Mar 2026"},
                    files={"file": ("stmt.csv", csv_bytes, "text/csv")})
    assert r.status_code == 200, r.text
    return r.json()["upload_id"]


def test_a_year_view_correction_sticks_everywhere(monkeypatch):
    client = TestClient(main.app)
    auth = {"Authorization": f"Bearer {main.create_token('t@t.com')}"}
    upload_id = _upload(client, auth, monkeypatch)
    stored_before = (main.HISTORY_DIR / f"{upload_id}.json").read_bytes()

    # Exactly what the year view sends: the answer, and no PATCH.
    r = client.post("/correct", headers=auth, json={
        "description": "NEWEGG INC. 800-390-1119 CA", "category": "Shopping",
        "predicted_category": "Groceries"})
    assert r.status_code == 200

    # The stored statement itself is untouched...
    assert (main.HISTORY_DIR / f"{upload_id}.json").read_bytes() == stored_before

    # ...yet every view reads the corrected category.
    one = client.get(f"/history/{upload_id}", headers=auth).json()
    assert {t["description"]: t["category"] for t in one["transactions"]}[
        "NEWEGG INC. 800-390-1119 CA"] == "Shopping"

    every = main._load_all_transactions()
    assert [t["category"] for t in every if t["description"].startswith("NEWEGG")] == ["Shopping"]

    # And it no longer waits in Review.
    queue = client.get("/review-queue", headers=auth).json()
    assert not any("NEWEGG" in json.dumps(g) for g in queue["pending"])


def test_a_year_view_correction_refreshes_the_recurring_list(monkeypatch):
    """Recurring detection skips some categories (Dining, Transfers, ...), so a
    correction can change the patterns. The year view writes only the saved
    answer, and the cached list used to survive it for up to an hour."""
    client = TestClient(main.app)
    auth = {"Authorization": f"Bearer {main.create_token('t@t.com')}"}
    _upload(client, auth, monkeypatch)
    before = main._history_fingerprint()

    client.post("/correct", headers=auth, json={
        "description": "CHIPOTLE 0312 MADISON WI", "category": "Dining"})

    assert main._history_fingerprint() != before
