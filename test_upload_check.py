"""The Upload page's file check: what a file is, before anything is saved."""

import json

from fastapi.testclient import TestClient

import main
from store import write_json
from test_ofx import BANK_SGML, CARD_XML


def _client(monkeypatch=None):
    if monkeypatch:
        monkeypatch.setattr(main, "run_llm", lambda batch: [
            {"id": t["id"], "category": "Shopping", "confidence": 0.6} for t in batch])
    return TestClient(main.app), {"Authorization": f"Bearer {main.create_token('t@t.com')}"}


def _check(client, auth, body, name):
    return client.post("/upload/check", headers=auth, files={"file": (name, body, "application/octet-stream")})


# Chase's ID is in the fixture as <INTU.BID>10898 (real files also carry <FID>).
CHASE_CARD = CARD_XML


def _accounts(*accts):
    write_json(main.ACCOUNTS_PATH, {"accounts": [{"name": n, "type": t} for n, t in accts]})


def test_a_chase_card_download_is_matched_to_the_chase_card_not_the_checking():
    assert b"10898" in CHASE_CARD, "fixture needs a Chase FID"
    _accounts(("Chase", "bank"), ("Chase Credit Card", "credit_card"))
    client, auth = _client()
    r = _check(client, auth, CHASE_CARD, "activity.qfx").json()
    assert (r["kind"], r["bank"], r["account_type"], r["account"]) == ("ofx", "Chase", "credit_card", "Chase Credit Card")
    assert (r["count"], r["period"], r["label"], r["adds_up"]) == (3, "2026-11", "Chase Credit Card Nov 2026", True)
    assert r["duplicate_of"] is None


def test_a_card_with_no_account_yet_gets_one_suggested():
    _accounts(("Chase", "bank"))
    client, auth = _client()
    r = _check(client, auth, CHASE_CARD, "activity.qfx").json()
    assert r["account"] is None
    assert r["new_account"] == {"name": "Chase Credit Card", "type": "credit_card"}


def test_an_unknown_bank_still_reports_type_dates_and_count():
    _accounts(("Chase", "bank"))
    client, auth = _client()
    r = _check(client, auth, BANK_SGML, "export.ofx").json()
    assert (r["bank"], r["account_type"], r["account"], r["new_account"]) == (None, "bank", None, None)
    assert r["count"] > 0 and r["period"] == "2026-11"


def test_nothing_is_saved_and_a_file_already_uploaded_is_named(monkeypatch):
    _accounts(("Chase Credit Card", "credit_card"))
    client, auth = _client(monkeypatch)
    _check(client, auth, CHASE_CARD, "activity.qfx")
    assert list(main.HISTORY_DIR.glob("*.json")) == []                # the check saves nothing
    client.post("/categorize", headers=auth, data={"label": "Card Nov", "account_name": "Chase Credit Card"},
                files={"file": ("activity.qfx", CHASE_CARD, "application/octet-stream")})
    assert _check(client, auth, CHASE_CARD, "again.qfx").json()["duplicate_of"] == "Card Nov"


def test_other_files_are_refused():
    client, auth = _client()
    assert _check(client, auth, b"hello", "notes.txt").status_code == 400


def test_a_bank_named_in_a_transaction_doesnt_beat_the_statements_own_name():
    text = "UW Credit Union  Statement\n...\n11/03 Payment to Chase card -50.00"
    assert main._bank_in_text(text) == "UWCU"
    assert main._bank_in_text("nothing here") is None
