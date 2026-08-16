"""
Tests for formats.py — the UWCU credit-card parser and the reconciliation
guarantee.

Every tolerance and edge case here was derived from a real statement that
failed, not invented. The fixtures reproduce actual OCR output.
"""

import re

import pytest

import formats


# ── Reconciliation primitives ─────────────────────────────────────────────────

def test_check_passes_within_a_cent():
    assert formats.ReconcileCheck("purchases", 84.04, 84.045).ok


def test_check_fails_beyond_tolerance():
    c = formats.ReconcileCheck("purchases", 727.88, 617.97)
    assert not c.ok
    assert c.delta == -109.91          # the exact April shortfall


def test_unverifiable_is_not_the_same_as_failed():
    """A format we can't check must not be reported as broken."""
    r = formats.ReconcileResult.unverifiable("no summary totals")
    assert r.ok is True
    assert r.checked is False
    assert "no summary totals" in r.describe()


def test_result_reports_only_the_failures():
    r = formats.ReconcileResult(checked=True, checks=[
        formats.ReconcileCheck("purchases", 100.00, 100.00),
        formats.ReconcileCheck("payments", 50.00, 20.00),
    ])
    assert not r.ok
    assert len(r.failures) == 1
    assert "payments" in r.describe()


def test_format_cannot_be_registered_without_a_reconciler():
    """The contract: you can't add a format without deciding how a parse of it
    gets proven complete."""
    with pytest.raises(TypeError):
        formats.StatementFormat(               # noqa: missing `reconcile`
            name="x", detect=lambda t: True, parse=lambda t: [],
        )


# ── UWCU credit-card line parsing ─────────────────────────────────────────────

_HEADER = (
    "UW Credit Union\n"
    "Statement Closing Date March 25, 2026\n"
    "Previous Balance $0.00\n"
    "- Payments & Credits $2.50\n"
    "+ Purchases & Other Charges $84.04\n"
    "= New Balance $81.54\n"
    "Tran Post Date Date Reference Number Transaction Description Amount\n"
)


def _parse(body: str):
    return formats.parse_uwcu_cc(_HEADER + body)


def test_parses_a_clean_row():
    t = _parse("03/17 03/18 2469216EW2XBE8YRS CPI*CANTEEN VENDING MADIS800-628-8363 WI 2.50\n")
    assert len(t) == 1
    assert t[0]["date"] == "03/17"
    assert t[0]["amount"] == 2.50            # statement sign: charges positive
    assert t[0]["description"] == "CPI*CANTEEN VENDING MADIS800-628-8363 WI"


def test_reference_number_is_stripped():
    """Left in, it would make every transaction look like a new merchant to
    categorize.normalize()'s cache keys."""
    t = _parse("03/19 03/20 2443106EZBJHKQ0VF CHIPOTLE 0312 MADISON WI 10.60\n")
    assert t[0]["description"] == "CHIPOTLE 0312 MADISON WI"


def test_reference_split_by_ocr_is_rejoined_and_stripped():
    """Real March output: '2443106F 1BKMTA8SG' — OCR split the 17-char ref."""
    t = _parse("03/21 03/22 2443106F 1BKMTA8SG CHIPOTLE 0312 MADISON WI 8.91\n")
    assert t[0]["description"] == "CHIPOTLE 0312 MADISON WI"


def test_a_complete_reference_does_not_eat_the_first_description_word():
    """Guard on the rejoin rule: 'CPI*CANTEEN' must survive a full-length ref."""
    t = _parse("03/17 03/18 2469216EW2XBE8YRS CPI*CANTEEN VENDING WI 2.50\n")
    assert t[0]["description"].startswith("CPI*CANTEEN")


@pytest.mark.parametrize("line,expected_date", [
    # Every one of these is real OCR output from a real statement.
    ("0410 04/12 2400077FL2X4S3MP6 NAFNAFGRILL 121-22600895 DE 12.82", "04/10"),   # dropped slash, tran
    ("04/11 0413 2469216FNBVV3TS4F CPI-CANTEEN VENDING WI 2.75",       "04/11"),   # dropped slash, post
    ("03/29. 03/30 2469216F92YVTGAEM MTA*NYCT PAYGO NEW YORK NY 3.00", "03/29"),   # spurious dot
    ("07/07 =07/08 2479338JQ014V901X Lemonade Insurance New York NY 93.00", "07/07"),  # spurious '='
])
def test_ocr_mangled_dates_are_recovered(line, expected_date):
    t = _parse(line + "\n")
    assert len(t) == 1, f"row lost: {line}"
    assert t[0]["date"] == expected_date


def test_rows_without_a_reference_still_parse():
    """Interest rows carry no reference number at all."""
    t = _parse("03/25 03/25 Interest Charge on Purchases 12.34\n")
    assert len(t) == 1
    assert t[0]["amount"] == 12.34


def test_zero_value_interest_rows_are_dropped_as_noise():
    assert _parse("03/25 03/25 Interest Charge on Purchases 0.00\n") == []


def test_section_total_lines_are_not_transactions():
    assert _parse("TOTAL FEES FOR THIS PERIOD 0.00\n") == []


def test_payment_credit_keeps_its_negative_sign():
    t = _parse("03/19 03/19 7482049EZ00XTN06R PAYMENT - THANK YOU -2.50\n")
    assert t[0]["amount"] == -2.50


# ── Detection ─────────────────────────────────────────────────────────────────

def test_detects_a_uwcu_credit_card_statement():
    assert formats.detect_uwcu_cc(_HEADER)


def test_does_not_claim_a_plain_bank_statement():
    """A UWCU *bank* statement has the issuer name but no card summary."""
    bank = "UW Credit Union\nREWARDS CHECKING\n04/30 Balance Forward 146.64\n"
    assert not formats.detect_uwcu_cc(bank)


def test_does_not_claim_an_unrelated_issuer():
    assert not formats.detect_uwcu_cc("WELLS FARGO\nStatement Date: May 3, 2002\n")


# ── Summary-block reconciliation ──────────────────────────────────────────────

def _cc_txns(charges, credits):
    return ([{"description": "X", "amount": c, "date": "03/17"} for c in charges]
            + [{"description": "PAYMENT", "amount": -c, "date": "03/19"} for c in credits])


def test_reconciles_a_complete_parse():
    r = formats.reconcile_uwcu_cc(_cc_txns([84.04], [2.50]), _HEADER)
    assert r.checked and r.ok
    assert {c.name for c in r.checks} == {"net change", "purchases", "payments & credits"}


def test_catches_a_dropped_transaction():
    """The April failure: $617.97 parsed against $727.88 printed."""
    text = _HEADER.replace("$84.04", "$727.88").replace("$81.54", "$635.39") \
                  .replace("$2.50", "$92.49")
    r = formats.reconcile_uwcu_cc(_cc_txns([617.97], [92.49]), text)
    assert r.checked and not r.ok
    assert any(c.name == "purchases" and c.delta == -109.91 for c in r.checks)


def test_catches_a_parse_that_found_nothing():
    """The March failure: 9 transactions, zero saved, no error raised."""
    r = formats.reconcile_uwcu_cc([], _HEADER)
    assert r.checked and not r.ok


def test_runs_on_whatever_anchors_survive_ocr():
    """May's 'Previous Balance' and 'Payments & Credits' lines were destroyed by
    OCR; the purchases total alone still proves the parse."""
    partial = (
        "UW Credit Union\nStatement Closing Date May 25, 2026\n"
        "Hoes alae cits ple the date listed above\n"          # the mangled line
        "+ Purchases & Other Charges $36.13\n= New Balance $0.00\n"
    )
    r = formats.reconcile_uwcu_cc(_cc_txns([36.13], []), partial)
    assert r.checked and r.ok
    assert [c.name for c in r.checks] == ["purchases"]


def test_reports_unverifiable_when_no_totals_survive():
    r = formats.reconcile_uwcu_cc([], "UW Credit Union\nnothing readable here\n")
    assert not r.checked
    assert r.ok            # unverifiable is not the same as wrong


# ── Generic floor: the net for formats nobody has written a parser for ────────

def test_generic_floor_flags_a_document_full_of_unparsed_rows():
    """This is the check that would have caught March, May and July before a
    credit-card parser existed at all."""
    text = "\n".join(f"0{i}/15 0{i}/16 SOME MERCHANT {i} 12.3{i}" for i in range(1, 6))
    r = formats.reconcile_generic([], text)
    assert r.checked and not r.ok


def test_a_quiet_month_is_proven_empty_not_merely_assumed():
    """Chase's quiet months. The balance opening and closing on the same figure
    is proof no money moved, which is what makes it safe to store a statement
    with zero transactions instead of rejecting it as unreadable."""
    r = formats.reconcile_generic([], "Beginning Balance $3.74\nEnding Balance $3.74\n")
    assert r.checked and r.ok
    assert [c.name for c in r.checks] == ["balance change"]


def test_a_balance_that_moved_with_no_rows_is_a_failure_not_an_empty_month():
    """The counterpart, and the reason this is a proof rather than a shortcut:
    money left the account, so the rows explaining it must exist somewhere we
    failed to read."""
    r = formats.reconcile_generic([], "Beginning Balance $500.00\nEnding Balance $412.35\n")
    assert r.checked and not r.ok


def test_still_unverifiable_when_the_statement_prints_no_balances():
    r = formats.reconcile_generic([], "Some statement with nothing useful on it\n")
    assert not r.checked
    assert r.ok


def test_generic_floor_stays_quiet_when_rows_were_parsed():
    r = formats.reconcile_generic([{"amount": -1.0}], "03/17 03/18 THING 1.00")
    assert not r.checked


# ── The upload gate ───────────────────────────────────────────────────────────
# The reconciliation checks above are only worth anything if /categorize
# actually refuses to save a parse that fails them.

import io as _io
import json as _json

from fastapi.testclient import TestClient as _TestClient


def _client_and_auth():
    import main
    from jose import jwt as _jwt
    from datetime import datetime as _dt, timedelta as _td, timezone as _tz
    token = _jwt.encode(
        {"sub": "gate@test.com", "exp": _dt.now(_tz.utc) + _td(days=1)},
        main.SECRET_KEY, algorithm=main.ALGORITHM,
    )
    return _TestClient(main.app), {"Authorization": f"Bearer {token}"}


def _upload(client, headers, extra=None):
    data = {"label": "Gate Test", "account_name": "", "account_type": ""}
    data.update(extra or {})
    return client.post(
        "/categorize",
        files={"file": ("stmt.pdf", _io.BytesIO(b"%PDF-1.4 fake"), "application/pdf")},
        data=data, headers=headers,
    )


def _stub_parse(monkeypatch, txns, recon):
    import main
    monkeypatch.setattr(main, "parse_pdf_with_report",
                        lambda content: (txns, {
                            "source": "ocr", "format": "uwcu_credit_card",
                            "page_count": 1, "balance_warnings": [],
                            "reconciliation": recon.to_dict(),
                            "text_sample": "", "shaped_lines": 5,
                        }))


def test_upload_is_blocked_when_the_numbers_do_not_add_up(monkeypatch):
    """The April failure, at the API boundary: $617.97 parsed vs $727.88
    printed must not be saved."""
    client, headers = _client_and_auth()
    _stub_parse(
        monkeypatch,
        [{"description": "THING", "amount": -617.97, "date": "04/10/2026"}],
        formats.ReconcileResult(checked=True, checks=[
            formats.ReconcileCheck("purchases", 727.88, 617.97)]),
    )
    r = _upload(client, headers)
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert detail["error"] == "reconciliation_failed"
    assert "109.91" in _json.dumps(detail)     # the gap is stated, not hidden


def test_force_saves_a_non_reconciling_statement_anyway(monkeypatch):
    """The escape hatch: never a dead end for an odd-but-valid statement."""
    client, headers = _client_and_auth()
    _stub_parse(
        monkeypatch,
        [{"description": "THING", "amount": -617.97, "date": "04/10/2026"}],
        formats.ReconcileResult(checked=True, checks=[
            formats.ReconcileCheck("purchases", 727.88, 617.97)]),
    )
    r = _upload(client, headers, {"force": "true"})
    assert r.status_code == 200
    assert r.json()["forced"] is True
    # clean up the history entry this wrote
    import main, os
    p = main.HISTORY_DIR / f"{r.json()['upload_id']}.json"
    if p.exists():
        os.remove(p)


def test_zero_transactions_is_reported_as_a_parse_failure(monkeypatch):
    """The March failure: nine transactions, none parsed, saved silently with
    no error. Now it's a 422 that says the statement looked full of rows."""
    client, headers = _client_and_auth()
    _stub_parse(monkeypatch, [], formats.ReconcileResult.unverifiable("no totals"))
    r = _upload(client, headers)
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert detail["error"] == "no_transactions"
    assert detail["shaped_lines"] == 5


# ── Storing a month with no activity ──────────────────────────────────────────
# The archive's job is an unbroken run of months, so a quiet month has to be
# storable — but only when its emptiness is proven, never when we simply failed
# to read it.

def test_a_provably_empty_statement_is_saved(monkeypatch):
    client, headers = _client_and_auth()
    _stub_parse(monkeypatch, [], formats.ReconcileResult(
        checked=True,
        checks=[formats.ReconcileCheck("balance change", 0.0, 0.0)],
        reason="no transactions, and the balance did not move",
    ))
    import main
    monkeypatch.setattr(main, "parse_pdf_with_report", lambda content: ([], {
        "source": "native", "format": None, "page_count": 1,
        "balance_warnings": [], "text_sample": "",
        "shaped_lines": 0,          # nothing in the text looks like a row
        "reconciliation": formats.ReconcileResult(
            checked=True,
            checks=[formats.ReconcileCheck("balance change", 0.0, 0.0)],
        ).to_dict(),
    }))
    r = _upload(client, headers, {"label": "Chase Apr 2026"})
    assert r.status_code == 200
    body = r.json()
    assert body["empty_statement"] is True
    assert body["transactions"] == []

    import os
    p = main.HISTORY_DIR / f"{body['upload_id']}.json"
    assert p.exists(), "an empty month must still be kept in history"
    import json as _j
    assert _j.loads(p.read_text())["empty_statement"] is True
    os.remove(p)


def test_a_statement_full_of_unread_rows_is_still_refused(monkeypatch):
    """The distinction that makes the above safe: rows are visibly present, so
    zero parsed is a parser failure, not a quiet month."""
    client, headers = _client_and_auth()
    _stub_parse(monkeypatch, [], formats.ReconcileResult.unverifiable("no totals"))
    r = _upload(client, headers)
    assert r.status_code == 422
    assert r.json()["detail"]["error"] == "no_transactions"


def test_uploads_in_the_same_second_do_not_overwrite_each_other(monkeypatch, tmp_path):
    """Upload IDs are second-resolution. Two statements saved back to back
    landed on the same filename and the second destroyed the first — silent
    data loss from the archive this app exists to keep."""
    import main
    monkeypatch.setattr(main, "HISTORY_DIR", tmp_path)
    first  = main.save_to_history("Chase Jan 2026", [], [], "hash-a", True)
    second = main.save_to_history("Chase Mar 2026", [], [], "hash-b", True)

    assert first != second
    labels = sorted(_json.loads(p.read_text())["label"] for p in tmp_path.glob("*.json"))
    assert labels == ["Chase Jan 2026", "Chase Mar 2026"]


def test_an_empty_month_is_filed_under_its_own_account(monkeypatch, tmp_path):
    """An empty statement has no rows, and the account used to be read off the
    rows — so five empty Chase months were filed under the credit card that
    happened to sort next to them."""
    import main
    monkeypatch.setattr(main, "HISTORY_DIR", tmp_path)
    uid = main.save_to_history("Chase Apr 2026", [], [], "h", True, "Chase")
    assert _json.loads((tmp_path / f"{uid}.json").read_text())["account_name"] == "Chase"
