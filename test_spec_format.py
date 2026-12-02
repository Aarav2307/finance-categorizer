"""
Statement layouts described as data (spec_format.py).

The proof that the description language is good enough: specs for two layouts
already read by hand-written parsers must produce the same rows on every real
statement, and reconcile. The guardrail that makes data-driven formats safe: a
spec that misses rows fails reconciliation and the upload is refused.
"""

import paths
import glob
import io
import json
import shutil

import pytest
from fastapi.testclient import TestClient

import formats
import main
import spec_format
from spec_format import SpecError, build_format, parse_amount

HAS_OCR = shutil.which("tesseract") is not None and shutil.which("pdftoppm") is not None

# ── Two layouts the app already reads, written as specs ───────────────────────

CHASE_CHECKING = {
    "name": "chase_checking", "kind": "bank", "charges_are": "negative",
    "detect": {"all": ["JPMorgan Chase Bank", "CHECKING SUMMARY"]},
    # The page footer drawn over the next page's first row (see main.py).
    "interleaved": [{"span": "\\*end\\*(.*?)detail", "word": "transaction"}],
    "row": ("^(?P<month>\\d{2})/(?P<day>\\d{2})\\s+(?P<description>.+?)\\s+"
            "(?P<amount>-?[\\d,]*\\.\\d{2})\\s+(?P<balance>-?[\\d,]*\\.\\d{2})$"),
    "skip": ["^\\d{2}/\\d{2}\\s+.*balance"],
    "totals": {"opening_balance": "Beginning Balance\\s+(-?\\$?[\\d,]*\\.\\d{2})",
               "closing_balance": "Ending Balance\\s+(-?\\$?[\\d,]*\\.\\d{2})"},
}

UWCU_CREDIT_CARD = {
    "name": "uwcu_credit_card", "kind": "credit_card", "charges_are": "positive",
    "detect": {"all": ["UW\\s+CREDIT\\s+UNION|uwcu\\.org",
                       "Purchases?\\s*&\\s*Other\\s*Charges|Statement\\s+Closing\\s+Date"]},
    # OCR-tolerant dates, then an optional 17-character reference (OCR
    # sometimes splits it in two), then the description and amount.
    "row": ("^[=.\\s]*(?P<month>\\d{2})[/.]?(?P<day>\\d{2})\\.?\\s+[=.\\s]*\\d{2}[/.]?\\d{2}\\.?\\s+"
            "(?:\\d{7}[A-Z0-9]{10,}\\s+|\\d{7}[A-Z0-9]{0,9}\\s[A-Z0-9]{1,10}\\s+)?"
            "(?P<description>.+?)\\s+(?P<amount>-?\\$?[\\d,]+\\.\\d{2})\\s*$"),
    "skip": ["^\\S+\\s+\\S+\\s+(?:\\S+\\s+)?(?:TOTAL|Transactions continued)",
             "Interest Charge.*\\s\\$?0\\.00\\s*$"],
    "totals": {"previous_balance": "Previous\\s+Balance\\s*[—\\-]?\\s*\\$?([\\d,]+\\.\\d{2})",
               "new_balance": "New\\s+Balance\\s*\\$?([\\d,]+\\.\\d{2})",
               "purchases": "Purchases?\\s*&\\s*Other\\s*Charges\\s*\\$?([\\d,]+\\.\\d{2})",
               "payments": "Payments?\\s*&\\s*Credits\\s*\\$?([\\d,]+\\.\\d{2})"},
}

# A small made-up card statement, for the tests that don't need real data.
CARD_TEXT = """ACME BANK CARD SERVICES
Previous Balance $100.00
Payments, Credits -$100.00
Purchases +$62.49
New Balance $62.49
ACCOUNT ACTIVITY
11/02 PAYMENT THANK YOU -100.00
11/03 CHIPOTLE 0312 MADISON WI 12.50
11/05 NEWEGG INC. 49.99
"""

CARD_SPEC = {
    "name": "acme_card", "kind": "credit_card", "charges_are": "positive",
    "detect": {"all": ["ACME BANK CARD"]},
    "row": "^(?P<month>\\d{2})/(?P<day>\\d{2})\\s+(?P<description>.+?)\\s+(?P<amount>-?[\\d,]*\\.\\d{2})$",
    "totals": {"previous_balance": "Previous Balance\\s+(\\S+)",
               "new_balance": "New Balance\\s+(\\S+)",
               "purchases": "Purchases\\s+\\+?(\\S+)",
               "payments": "Payments, Credits\\s+(\\S+)"},
}


# ── Amounts ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw,expected", [
    ("1,234.56", 1234.56), ("-1,234.56", -1234.56), ("1,234.56-", -1234.56),
    ("(1,234.56)", -1234.56), ("$1,234.56", 1234.56), ("-$100.00", -100.0),
    ("1,234.56 CR", -1234.56), (".85-", -0.85), ("+$62.49", 62.49),
    ("12.5O", None), ("(12.50", None), ("", None), (None, None),
])
def test_amount_styles(raw, expected):
    assert parse_amount(raw) == expected


# ── A spec has to be usable, and has to be checkable ──────────────────────────

def _spec(**changes):
    return {**CARD_SPEC, **changes}


@pytest.mark.parametrize("spec,reason", [
    (_spec(row="^(?P<month>\\d{2})/(?P<day>\\d{2}) (?P<description>.+)$"), "missing named group(s) amount"),
    (_spec(row="^(?P<month>\\d{2}"), "row:"),
    (_spec(kind="savings"), "kind:"),
    (_spec(charges_are="up"), "charges_are:"),
    (_spec(detect={"all": []}), "detect.all"),
    (_spec(totals={}), "nothing to check the parse against"),
    (_spec(totals={"opening_balance": "x(1)"}), "not used for kind 'credit_card'"),
    (_spec(name="Has Spaces"), "name:"),
    (_spec(skip=["a" * 600]), "over 500 characters"),
    (_spec(interleaved=[{"span": "\\*end\\*.*detail", "word": "transaction"}]), "needs a group"),
])
def test_an_unusable_spec_is_refused_with_its_reason(spec, reason):
    with pytest.raises(SpecError, match=reason.replace("(", "\\(").replace(")", "\\)")):
        build_format(spec)


def test_a_bank_spec_with_a_running_balance_needs_no_totals():
    bank = {**CHASE_CHECKING, "totals": {}}
    assert build_format(bank).name == "learned:chase_checking"


def test_a_bank_spec_with_nothing_to_check_is_refused():
    row = CHASE_CHECKING["row"].replace("\\s+(?P<balance>-?[\\d,]*\\.\\d{2})", "")
    with pytest.raises(SpecError, match="nothing to check"):
        build_format({**CHASE_CHECKING, "row": row, "totals": {}})


# ── Reading and checking ──────────────────────────────────────────────────────

def test_a_spec_reads_and_reconciles_a_statement():
    fmt = build_format(CARD_SPEC)
    assert fmt.detect(CARD_TEXT) and not fmt.detect("SOME OTHER BANK")
    rows = fmt.parse(CARD_TEXT)
    assert [(r["date"], r["amount"]) for r in rows] == [("11/02", -100.0), ("11/03", 12.5), ("11/05", 49.99)]
    assert fmt.flip_sign       # charges printed positive: stored as negative later
    r = fmt.reconcile(rows, CARD_TEXT)
    assert r.checked and r.ok, r.describe()


def test_a_spec_that_misses_rows_fails_reconciliation():
    """The guardrail: a too-narrow row pattern loses Newegg — and is caught."""
    fmt = build_format(_spec(row="^(?P<month>\\d{2})/(?P<day>\\d{2})\\s+(?P<description>[A-Z ]+?)\\s+"
                                 "(?P<amount>-?[\\d,]*\\.\\d{2})$"))
    rows = fmt.parse(CARD_TEXT)
    assert len(rows) == 1      # only the payment: digits/dots in the names don't match
    r = fmt.reconcile(rows, CARD_TEXT)
    assert r.checked and not r.ok
    assert "purchases: found $0.00, statement says $62.49" in r.describe()


def test_an_interleaved_footer_keeps_the_rows_own_characters():
    line = "*end*transac1tion detail0/20 Card Purchase 10/20 Ianspizza.Com -6.50 128.04"
    span = spec_format.re.compile(r"\*end\*(.*?)detail", spec_format.re.I)
    assert spec_format.strip_interleaved(line, span, "transaction") == \
        "10/20 Card Purchase 10/20 Ianspizza.Com -6.50 128.04"
    assert spec_format.strip_interleaved("*end*other detail", span, "transaction") == "*end*other detail"


def test_a_running_balance_check_catches_a_misread_amount():
    text = ("JPMorgan Chase Bank\nCHECKING SUMMARY\nBeginning Balance $100.00\nEnding Balance $80.00\n"
            "10/01 Coffee -8.00 92.00\n10/02 Lunch -12.00 80.00\n")
    fmt = build_format(CHASE_CHECKING)
    assert fmt.reconcile(fmt.parse(text), text).ok
    misread = text.replace("-8.00 92.00", "-3.00 92.00")
    r = fmt.reconcile(fmt.parse(misread), misread)
    assert not r.ok and "running balance at 10/01 Coffee" in r.describe()


# ── learned_formats/ ──────────────────────────────────────────────────────────

def test_bad_files_in_learned_formats_are_skipped_and_named(tmp_path):
    tmp_path = tmp_path / "specs"          # conftest keeps its own files in tmp_path
    tmp_path.mkdir()
    (tmp_path / "a_good.json").write_text(json.dumps(CARD_SPEC))
    (tmp_path / "b_broken.json").write_text('{"name": "x", ')
    (tmp_path / "c_unchecked.json").write_text(json.dumps(_spec(name="cc", totals={})))
    found, problems = spec_format.load_learned_formats(tmp_path)
    assert [f.name for f in found] == ["learned:acme_card"]
    assert [p.split(":")[0] for p in problems] == ["b_broken.json", "c_unchecked.json"]


def test_learned_formats_come_after_the_built_in_ones():
    main.LEARNED_FORMATS_DIR.mkdir()
    (main.LEARNED_FORMATS_DIR / "acme.json").write_text(json.dumps(CARD_SPEC))
    names = [f.name for f in main._build_format_registry()]
    assert names[-1] == "learned:acme_card" and names[0] == "uwcu_credit_card"


# ── Through the upload ────────────────────────────────────────────────────────

def _upload_text(monkeypatch, text, **form):
    monkeypatch.setattr(main, "_read_pdf", lambda content: (text, "native", 1, []))
    monkeypatch.setattr(main, "run_llm", lambda batch: [
        {"id": t["id"], "category": "Shopping", "confidence": 0.6} for t in batch])
    client = TestClient(main.app)
    auth = {"Authorization": f"Bearer {main.create_token('t@t.com')}"}
    return client.post("/categorize", headers=auth, data={"label": "Acme Nov", **form},
                       files={"file": ("acme.pdf", io.BytesIO(b"%PDF-1.4 fake"), "application/pdf")})


def test_a_statement_read_by_a_learned_format_is_saved(monkeypatch):
    main.LEARNED_FORMATS_DIR.mkdir()
    (main.LEARNED_FORMATS_DIR / "acme.json").write_text(json.dumps(CARD_SPEC))
    r = _upload_text(monkeypatch, CARD_TEXT + "Statement Closing Date November 23, 2026\n",
                     account_name="Acme Card", account_type="credit_card")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["statement_format"] == "learned:acme_card" and body["reconciliation"]["ok"]
    # Flipped to the app's convention, and stamped with the statement's year.
    assert [(t["date"], t["amount"]) for t in body["transactions"]] == [
        ("11/02/2026", 100.0), ("11/03/2026", -12.5), ("11/05/2026", -49.99)]


def test_a_learned_format_that_misses_rows_is_refused(monkeypatch):
    main.LEARNED_FORMATS_DIR.mkdir()
    narrow = _spec(row="^(?P<month>\\d{2})/(?P<day>\\d{2})\\s+(?P<description>[A-Z ]+?)\\s+"
                       "(?P<amount>-?[\\d,]*\\.\\d{2})$")
    (main.LEARNED_FORMATS_DIR / "acme.json").write_text(json.dumps(narrow))
    r = _upload_text(monkeypatch, CARD_TEXT)
    assert r.status_code == 422
    assert r.json()["detail"]["error"] == "reconciliation_failed"
    assert not list(main.HISTORY_DIR.glob("*.json"))


def test_an_unreadable_statement_names_the_spec_that_was_skipped(monkeypatch):
    main.LEARNED_FORMATS_DIR.mkdir()
    (main.LEARNED_FORMATS_DIR / "acme.json").write_text(json.dumps(_spec(totals={})))
    r = _upload_text(monkeypatch, CARD_TEXT)
    assert r.status_code == 422
    assert r.json()["detail"]["learned_format_errors"][0].startswith("acme.json: totals:")


# ── The real statements: same rows as the hand-written parsers ────────────────

def _pdfs(folder):
    return sorted(glob.glob(str(paths.STATEMENTS_DIR / folder / "*.pdf")))


@pytest.mark.real_data
@pytest.mark.skipif(not _pdfs("Chase"), reason="Statements/ not present (gitignored real data)")
@pytest.mark.parametrize("path", _pdfs("Chase"))
def test_chase_checking_spec_matches_the_hand_written_parser(path):
    text, _ = main.extract_statement_text(open(path, "rb").read())
    fmt = build_format(CHASE_CHECKING)
    assert fmt.detect(text)
    rows = fmt.parse(text)
    end = main._extract_statement_end(text)
    mine = [(main._stamp_year(r["date"], end), r["description"], r["amount"]) for r in rows]
    ref = [(r["date"], r["description"], r["amount"]) for r in main._parse_text_statement(text)[0]]
    assert mine == ref
    recon = fmt.reconcile(rows, text)
    assert recon.checked and recon.ok, recon.describe()


@pytest.mark.real_data
@pytest.mark.skipif(not _pdfs("UWCU CC"), reason="Statements/ not present (gitignored real data)")
@pytest.mark.parametrize("path", _pdfs("UWCU CC"))
def test_uwcu_card_spec_matches_the_hand_written_parser(path):
    text, source = main.extract_statement_text(open(path, "rb").read())
    if source == "ocr" and not HAS_OCR:
        pytest.skip("scanned statement and no OCR installed")
    fmt = build_format(UWCU_CREDIT_CARD)
    assert fmt.detect(text)
    rows = fmt.parse(text)
    mine = [(r["date"], r["description"], r["amount"]) for r in rows]
    ref = [(r["date"], " ".join(r["description"].split()), r["amount"])
           for r in formats.parse_uwcu_cc(text)]
    assert mine == ref
    recon = fmt.reconcile(rows, text)
    assert recon.checked and recon.ok, recon.describe()
