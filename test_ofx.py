"""OFX / QFX bank downloads: read every row, with the right signs and dates."""

import json

import pytest
from fastapi.testclient import TestClient

import main
import ofx

# OFX 1.x: SGML header, leaf tags left unclosed. A checking account.
BANK_SGML = b"""OFXHEADER:100
DATA:OFXSGML
VERSION:102
SECURITY:NONE
ENCODING:USASCII
CHARSET:1252
COMPRESSION:NONE
OLDFILEUID:NONE
NEWFILEUID:NONE

<OFX>
<BANKMSGSRSV1><STMTTRNRS><STMTRS>
<CURDEF>USD
<BANKACCTFROM><BANKID>075911988<ACCTID>000123456789<ACCTTYPE>CHECKING</BANKACCTFROM>
<BANKTRANLIST>
<DTSTART>20261101120000[0:GMT]
<DTEND>20261130120000[0:GMT]
<STMTTRN>
<TRNTYPE>DEBIT
<DTPOSTED>20261103120000.000[-6:CST]
<TRNAMT>-12.50
<FITID>2026110301
<NAME>CHIPOTLE 0312
<MEMO>MADISON WI
</STMTTRN>
<STMTTRN>
<TRNTYPE>CREDIT
<DTPOSTED>20261115
<TRNAMT>1500.00
<FITID>2026111501
<NAME>EMPLOYER PAYROLL
</STMTTRN>
<STMTTRN>
<TRNTYPE>DEBIT
<DTPOSTED>20261120
<TRNAMT>-4.75
<FITID>2026112001
<NAME>CAF\xc9 ZOMA &amp; CO
</STMTTRN>
</BANKTRANLIST>
<LEDGERBAL><BALAMT>2345.67<DTASOF>20261130</LEDGERBAL>
</STMTRS></STMTTRNRS></BANKMSGSRSV1>
</OFX>
"""

# OFX 2.x: XML, every tag closed. A credit card, with a QFX (Intuit) header.
CARD_XML = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<?OFX OFXHEADER="200" VERSION="220" SECURITY="NONE" OLDFILEUID="NONE" NEWFILEUID="NONE"?>
<OFX>
<SIGNONMSGSRSV1><SONRS><INTU.BID>10898</INTU.BID></SONRS></SIGNONMSGSRSV1>
<CREDITCARDMSGSRSV1><CCSTMTTRNRS><CCSTMTRS>
<CURDEF>USD</CURDEF>
<CCACCTFROM><ACCTID>4147202212344321</ACCTID></CCACCTFROM>
<BANKTRANLIST>
<DTSTART>20261024</DTSTART><DTEND>20261123</DTEND>
<STMTTRN><TRNTYPE>DEBIT</TRNTYPE><DTPOSTED>20261102</DTPOSTED><TRNAMT>-187.78</TRNAMT>
<FITID>CC001</FITID><NAME>NEWEGG INC.</NAME></STMTTRN>
<STMTTRN><TRNTYPE>CREDIT</TRNTYPE><DTPOSTED>20261110</DTPOSTED><TRNAMT>500.00</TRNAMT>
<FITID>CC002</FITID><NAME>Payment Thank You-Mobile</NAME></STMTTRN>
<STMTTRN><TRNTYPE>DEBIT</TRNTYPE><DTPOSTED>20261112</DTPOSTED><TRNAMT>-9.99</TRNAMT>
<FITID>CC003</FITID><MEMO>SPOTIFY USA</MEMO></STMTTRN>
</BANKTRANLIST>
<LEDGERBAL><BALAMT>-1234.56</BALAMT><DTASOF>20261123</DTASOF></LEDGERBAL>
</CCSTMTRS></CCSTMTTRNRS></CREDITCARDMSGSRSV1>
</OFX>
""".encode()


# ── Reading ───────────────────────────────────────────────────────────────────

def test_an_sgml_bank_download_is_read_completely():
    s = ofx.parse_ofx(BANK_SGML)
    assert s.account_type == "bank" and s.account_last4 == "6789"
    assert (s.start, s.end, s.ledger_balance) == ("11/01/2026", "11/30/2026", 2345.67)
    assert [(t["date"], t["amount"], t["fitid"]) for t in s.transactions] == [
        ("11/03/2026", -12.50, "2026110301"),
        ("11/15/2026", 1500.00, "2026111501"),
        ("11/20/2026", -4.75, "2026112001"),
    ]


def test_name_and_memo_together_describe_the_payee():
    s = ofx.parse_ofx(BANK_SGML)
    assert s.transactions[0]["description"] == "CHIPOTLE 0312 MADISON WI"


def test_cp1252_text_and_entities_are_decoded():
    assert ofx.parse_ofx(BANK_SGML).transactions[2]["description"] == "CAFÉ ZOMA & CO"


def test_an_xml_card_download_keeps_ofx_signs():
    """OFX signs from the holder's side: a card purchase is money out, negative —
    already the app's convention. Flipping it would invert every number."""
    s = ofx.parse_ofx(CARD_XML)
    assert s.account_type == "credit_card" and s.account_last4 == "4321"
    amounts = {t["description"]: t["amount"] for t in s.transactions}
    assert amounts == {"NEWEGG INC.": -187.78, "Payment Thank You-Mobile": 500.00, "SPOTIFY USA": -9.99}


@pytest.mark.parametrize("raw,expected", [
    ("20261103", "11/03/2026"),
    ("20261103120000", "11/03/2026"),
    ("20261103120000.000[-6:CST]", "11/03/2026"),
    ("2026", None), ("20261340", None), (None, None),
])
def test_ofx_dates(raw, expected):
    assert ofx.ofx_date(raw) == expected


def test_it_recognises_both_versions():
    assert ofx.is_ofx(BANK_SGML) and ofx.is_ofx(CARD_XML)
    assert not ofx.is_ofx(b"Date,Description,Amount\n")


# ── Nothing dropped ───────────────────────────────────────────────────────────

def test_a_complete_file_reconciles():
    r = ofx.reconcile_ofx(ofx.parse_ofx(BANK_SGML))
    assert r.checked and r.ok
    assert "found 3, the file has 3" in r.describe()


def test_a_transaction_with_no_readable_amount_is_a_failure_not_a_skip():
    broken = BANK_SGML.replace(b"<TRNAMT>-4.75", b"<TRNAMT>n/a")
    s = ofx.parse_ofx(broken)
    r = ofx.reconcile_ofx(s)
    assert len(s.transactions) == 2 and not r.ok
    assert "transaction 3: no readable amount" in r.reason


# ── Through the upload ────────────────────────────────────────────────────────

def _client(monkeypatch):
    monkeypatch.setattr(main, "run_llm", lambda batch: [
        {"id": t["id"], "category": "Shopping", "confidence": 0.6} for t in batch])
    return TestClient(main.app), {"Authorization": f"Bearer {main.create_token('t@t.com')}"}


def _upload(client, auth, body, name="activity.qfx", **form):
    return client.post("/categorize", headers=auth, data={"label": "Card Nov", **form},
                       files={"file": (name, body, "application/octet-stream")})


def test_an_ofx_upload_is_saved_with_dates_signs_and_ids(monkeypatch):
    client, auth = _client(monkeypatch)
    r = _upload(client, auth, CARD_XML, account_name="Chase Credit Card")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["statement_format"] == "ofx" and body["reconciliation"]["ok"]

    saved = json.loads((main.HISTORY_DIR / f"{body['upload_id']}.json").read_text())["transactions"]
    assert [(t["date"], t["amount"], t["fitid"]) for t in saved] == [
        ("11/02/2026", -187.78, "CC001"), ("11/10/2026", 500.00, "CC002"), ("11/12/2026", -9.99, "CC003")]
    # No account type was sent; the file says it's a card, so the payment is
    # recognised as paying the card, not counted as income.
    assert {t["account_type"] for t in saved} == {"credit_card"}
    assert saved[1]["category"] == "Credit Card Bill"


def test_an_unreadable_transaction_blocks_the_upload(monkeypatch):
    client, auth = _client(monkeypatch)
    r = _upload(client, auth, BANK_SGML.replace(b"<TRNAMT>-4.75", b"<TRNAMT>"), name="x.ofx")
    assert r.status_code == 422
    assert r.json()["detail"]["error"] == "reconciliation_failed"
    assert not list(main.HISTORY_DIR.glob("*.json"))


def test_an_overlapping_download_is_flagged_by_the_banks_ids(monkeypatch):
    client, auth = _client(monkeypatch)
    assert _upload(client, auth, CARD_XML, name="oct.qfx").status_code == 200

    # A later download covering some of the same days: CC003 again, plus a
    # second $9.99 Spotify charge that is a different (new) transaction.
    later = CARD_XML.replace(b"<FITID>CC001", b"<FITID>CC101").replace(
        b"<FITID>CC002", b"<FITID>CC102").replace(
        b"</BANKTRANLIST>",
        b"<STMTTRN><TRNTYPE>DEBIT</TRNTYPE><DTPOSTED>20261112</DTPOSTED><TRNAMT>-9.99</TRNAMT>"
        b"<FITID>CC104</FITID><MEMO>SPOTIFY USA</MEMO></STMTTRN></BANKTRANLIST>")
    r = _upload(client, auth, later, name="nov.qfx")
    assert r.status_code == 200, r.text
    dupes = r.json()["duplicates"]
    # Only CC003 is the same row; CC101/CC102 have new IDs, and CC104 is a
    # second real charge despite matching CC003's date, amount and name.
    assert [d["index"] for d in dupes] == [2]


# ── Chase's 32-character NAME ─────────────────────────────────────────────────

def _one(name, memo):
    return ofx.parse_ofx(
        f"<OFX><BANKACCTFROM><ACCTID>1</BANKACCTFROM><BANKTRANLIST><STMTTRN><DTPOSTED>20251014"
        f"<TRNAMT>-1.00<NAME>{name}<MEMO>{memo}</STMTTRN></BANKTRANLIST></OFX>".encode()
    ).transactions[0]["description"]


def test_a_name_cut_at_32_characters_is_rejoined_without_a_space():
    """Seen in a real Chase download: the cut falls mid-number and mid-word."""
    assert _one("UWMSNBURSAROFFC  6082659738 0001", "234567      WEB ID: MSNE000000") == \
        "UWMSNBURSAROFFC 6082659738 0001234567 WEB ID: MSNE000000"
    assert _one("BOOK TRANSFER CREDIT B/O: INDUSI", "ND BANK LIMITED") == \
        "BOOK TRANSFER CREDIT B/O: INDUSIND BANK LIMITED"


def test_the_purchase_date_chase_appends_is_dropped():
    assert _one("UW GORDON DINING MADISON WI", "09/30") == "UW GORDON DINING MADISON WI"
    assert _one("CPI*CANTEEN VENDING M 800-628-83", "63 WI        10/20") == \
        "CPI*CANTEEN VENDING M 800-628-8363 WI"
