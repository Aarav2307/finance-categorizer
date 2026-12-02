"""
Tests the UWCU and Chase text parsing logic against real statement text.
Run with: python test_pdf_parser.py
"""
import paths
import re

# ── copied from main.py ───────────────────────────────────────────────────────

def _parse_amount(s: str):
    if not s:
        return None
    s = s.strip().replace(',', '').replace('$', '').replace('\xa0', '').replace(' ', '')
    if not s or s == '-':
        return None
    if s.startswith('(') and s.endswith(')'):
        s = '-' + s[1:-1]
    if s.endswith('-'):
        s = '-' + s[:-1]
    try:
        return float(s)
    except ValueError:
        return None

# ── regexes under test ────────────────────────────────────────────────────────

LINE_RE = re.compile(
    r'^(\d{2}/\d{2})\s+(.+?)\s+(-?[\d,]+\.\d{2}-?)\s+[\d,]+\.\d{2}\s*$'
)
CONT_RE = re.compile(r'^(\d{2}/\d{2}/\d{2})\s+(.+?)\s*$')

# ── UWCU sample (exact spacing from the PDF) ──────────────────────────────────
# Key patterns present:
#   - leading whitespace before every line
#   - single space between MM/DD and description
#   - 2+ spaces before amount column
#   - trailing '-' for debits
#   - continuation lines: "  MM/DD/YY   MERCHANT NAME"
#   - "ID: ..." lines that must be ignored
#   - "Balance Forward" line to skip

# Exact pdfplumber output (no leading whitespace, single-space separated)
UWCU_TEXT = """\
Date_Activity______________________________________________Amount______Balance
08/31 Balance Forward --------------------------------------------> 261.04
09/02 ACH:JORDAN SMITH -ZELLE 2.00- 259.04
09/03 Web Branch:Zelle CXC 800-533-6773 2.00 261.04
09/03 Web Branch:Zelle Avery Cha 800-533-6773 5.50- 255.54
09/04 DEBITCARD 5527:PURCHASE CHARLOTTE NC 1.75- 253.79
09/03/25 CTLP*CANTEEN VENDING
09/04 Web Branch:WIRE TRANSFER 9,570.00 9,823.79
09/04 Web Branch:WIRE TRANSFER FEE 15.00- 9,808.79
09/04 Web Branch:TFR TO SV 000000101 9,600.00- 208.79
09/04 ACH:FID BKG SVC LLC -ACH 800.00 1,008.79
ID: Z19823841 4AO09
09/04 Web Branch:TFR TO SV 000000101 800.00- 208.79
09/05 PROMO: CHECKING BONUS 50.00 258.79
09/05 Web Branch:Zelle Avery Chat 800-533-6773 14.50 273.29
09/06 DEBITCARD 5527:PURCHASE DOORDASH.COM CA 28.55- 244.74
09/06/25 DD *DOORDASH DOMINOS
09/08 Web Branch:Zelle Avery Cha 800-533-6773 5.00- 239.74
09/08 DEBITCARD 5527:PURCHASE Madison WI 3.19- 236.55
09/06/25 610 State Street
09/09 DEBITCARD 5527:PURCHASE MADISON WI 3.96- 225.09
09/09/25 STARBUCKS STORE 0230
09/14 Web Branch:Zelle Avery Cha 800-533-6773 19.00- 207.09
09/15 DEBITCARD 5527:PURCHASE MADISON WI 11.65- 195.44
09/14/25 RAISING CANES 0601
09/24 ATM 5527:WITHDRAWAL UW CREDIT 09/24/25 13:23 20.00- 86.49
662 STATE STREET MADISON WI
09/24 Web Branch:TFR FROM SV 000000101 89.51 176.00
"""

def parse_uwcu(text):
    txns = []
    pending = None
    for raw_line in text.splitlines():
        line = raw_line.rstrip()

        cont = CONT_RE.match(line)
        if cont and pending is not None:
            merchant = cont.group(2).strip()
            if merchant and not merchant.lower().startswith('id:'):
                pending['description'] = merchant
            txns.append(pending)
            pending = None
            continue

        if pending is not None:
            txns.append(pending)
            pending = None

        m = LINE_RE.match(line)
        if not m:
            continue

        desc   = m.group(2).strip()
        amount = _parse_amount(m.group(3))

        if not desc or 'balance' in desc.lower() or amount is None:
            continue

        pending = {"description": desc, "amount": amount}

    if pending is not None:
        txns.append(pending)
    return txns

# ── run tests ─────────────────────────────────────────────────────────────────

print("=== UWCU Parser Test ===\n")
results = parse_uwcu(UWCU_TEXT)
for t in results:
    print(f"  {t['amount']:>10.2f}  {t['description']}")

print(f"\nTotal transactions found: {len(results)}")

# Expected:
EXPECTED = [
    ("ACH:JORDAN SMITH -ZELLE", -2.00),
    ("Web Branch:Zelle CXC 800-533-6773", 2.00),
    ("Web Branch:Zelle Avery Cha 800-533-6773", -5.50),
    ("CTLP*CANTEEN VENDING", -1.75),   # description replaced by continuation line
    ("Web Branch:WIRE TRANSFER", 9570.00),
    ("Web Branch:WIRE TRANSFER FEE", -15.00),
    ("Web Branch:TFR TO SV 000000101", -9600.00),
    ("ACH:FID BKG SVC LLC -ACH", 800.00),  # ID line should be ignored
    ("Web Branch:TFR TO SV 000000101", -800.00),
    ("PROMO: CHECKING BONUS", 50.00),
    ("Web Branch:Zelle Avery Chat 800-533-6773", 14.50),
    ("DD *DOORDASH DOMINOS", -28.55),
    ("Web Branch:Zelle Avery Cha 800-533-6773", -5.00),
    ("610 State Street", -3.19),     # description replaced by continuation
    ("STARBUCKS STORE 0230", -3.96),
    ("Web Branch:Zelle Avery Cha 800-533-6773", -19.00),
    ("RAISING CANES 0601", -11.65),
    ("ATM 5527:WITHDRAWAL UW CREDIT 09/24/25 13:23", -20.00),
    ("Web Branch:TFR FROM SV 000000101", 89.51),
]

print("\n=== Validation ===")
ok = True
for i, (exp_desc, exp_amt) in enumerate(EXPECTED):
    if i >= len(results):
        print(f"  MISSING [{i}]: {exp_desc} {exp_amt}")
        ok = False
        continue
    r = results[i]
    amt_ok  = abs(r['amount'] - exp_amt) < 0.001
    if not amt_ok:
        print(f"  AMOUNT MISMATCH [{i}]: got {r['amount']}, expected {exp_amt}  | desc: {r['description']!r}")
        ok = False

if len(results) != len(EXPECTED):
    print(f"  COUNT MISMATCH: got {len(results)}, expected {len(EXPECTED)}")
    ok = False

if ok:
    print("  All checks passed!")

# ── Chase text-line format test ───────────────────────────────────────────────
# Chase amounts use leading '-' for debits, no trailing '-'.
# No continuation lines. Multi-line descriptions wrap but the line with
# the amount+balance is the important one.

CHASE_TEXT = """\
DATE DESCRIPTION AMOUNT BALANCE
Beginning Balance  $74.24
09/26 Card Purchase 09/26 Raising Canes 0601 Madison WI Card 1234  -12.97  61.27
09/29 Card Purchase 09/27 Tst*Madistan Madison WI Card 1234  -14.49  46.78
10/01 Card Purchase 09/30 Uw Gordon Dining Madison WI Card 1234  -1.89  44.89
10/01 Card Purchase 10/01 Ianspizza.Com 178-15833699 WI Card 1234  -14.00  30.89
10/06 Book Transfer Credit B/O: Indusind Bank  9,570.00  9,600.89
10/06 Card Purchase 10/03 Uw Madison Wisc Union Madison WI Card 1234  -4.85  9,596.04
10/06 International Incoming Wire Fee  -15.00  9,575.61
10/07 $125 For New Checking  125.00  9,700.61
10/14 Card Purchase 10/11 Mooyah 238 Madison WI Card 1234  -4.46  9,711.15
10/14 Uwmsnbursaroffc 6082659738 0001234567 Web ID: Msne000000  -9,558.49  152.66
10/20 Card Purchase 10/18 Chipotle 0312 Madison WI Card 1234  -13.87  138.79
10/20 Card Purchase 10/20 Ianspizza.Com 178-15833699 WI Card 1234  -6.50  128.04
10/20 Card Purchase 10/20 Ianspizza.Com 178-15833699 WI Card 1234  -5.50  122.54
10/21 Card Purchase 10/20 Cpi*Canteen Vending M 800-628-8363 WI Card 1234  -2.50  120.04
10/22 Card Purchase 10/21 Raising Canes 0601 Madison WI Card 1234  -11.65  108.39
Ending Balance  $108.39
"""

print("\n=== Chase Text Parser Test ===\n")
chase_results = parse_uwcu(CHASE_TEXT)  # same parser handles both formats
for t in chase_results:
    print(f"  {t['amount']:>10.2f}  {t['description']}")
print(f"\nTotal: {len(chase_results)} transactions")
assert len(chase_results) == 15, f"Expected 15, got {len(chase_results)}"
assert chase_results[0]['amount'] == -12.97
assert chase_results[4]['amount'] == 9570.00
assert chase_results[10]['amount'] == -13.87
print("  All checks passed!")


# ── Statement-year inference ──────────────────────────────────────────────────
# Statements print bare MM/DD. Without the statement's own year every date is
# ambiguous, which is why dateless rows used to be stamped YYYY-MM-01 from the
# upload label — making seven distinct transfers look like one repeated seven
# times, and defeating duplicate detection.

from main import _extract_statement_end, _stamp_year


def test_uwcu_numeric_statement_date():
    text = "AARAV P AGARWAL Page: 1 Statement Date: 03/31/26"
    assert _extract_statement_end(text) == (2026, 3)


def test_chase_period_uses_end_of_range():
    text = "September 26, 2025throughOctober 27, 2025"
    assert _extract_statement_end(text) == (2025, 10)


def test_wells_fargo_worded_statement_date():
    text = "Statement Date: May 3, 2002"
    assert _extract_statement_end(text) == (2002, 5)


def test_no_statement_date_returns_none():
    assert _extract_statement_end("no date anywhere here") is None


def test_stamp_year_same_month():
    assert _stamp_year("03/15", (2026, 3)) == "03/15/2026"


def test_stamp_year_rolls_back_across_new_year():
    """A 12/28 line on a January statement is last December."""
    assert _stamp_year("12/28", (2026, 1)) == "12/28/2025"


def test_stamp_year_earlier_month_same_year():
    """Chase statements span a boundary: 09/26 on an October statement."""
    assert _stamp_year("09/26", (2025, 10)) == "09/26/2025"


def test_stamp_year_noop_without_statement_date():
    assert _stamp_year("03/15", None) == "03/15"


# ── Balance-chain reconciliation ──────────────────────────────────────────────
# Both UWCU and Chase text lines print a running balance, so every parsed
# amount can be checked against previous_balance + amount == printed_balance —
# a free integrity check using data already being extracted. This matters most
# for OCR input, where a misread digit changes a number without changing the
# line's shape (still matches the regex, just wrong).

from main import _parse_text_statement

_CLEAN_STATEMENT = """REWARDS CHECKING
Date_Activity Amount Balance
04/30 Balance Forward -------------------------------------------- > 146.64
05/01 DEBITCARD 7884:PURCHASE MADISON WI 5.26- 141.38
05/02 Web Branch:Zelle Riya Kapoo 800-533-6773 10.22- 131.16
05/03 Web Branch:Zelle TAYLOR REED 800-533-6773 8.00 139.16
"""


def test_reconciled_chain_produces_no_warnings():
    txns, warnings = _parse_text_statement(_CLEAN_STATEMENT)
    assert len(txns) == 3
    assert warnings == []


def test_reconciliation_catches_a_corrupted_balance():
    """A single misread balance breaks the check both for the line it's on AND
    the next line (whose expected value now starts from the wrong anchor,
    since the chain trusts what's printed) — one real error, two adjacent
    flags. That's expected: the important property is what happens next."""
    corrupted = _CLEAN_STATEMENT.replace("5.26- 141.38", "5.26- 999.00")
    txns, warnings = _parse_text_statement(corrupted)
    assert len(txns) == 3
    assert len(warnings) == 2
    assert warnings[0]["description"] == "DEBITCARD 7884:PURCHASE MADISON WI"
    assert warnings[0]["expected_balance"] == 141.38
    assert warnings[0]["printed_balance"] == 999.00


def test_one_bad_line_does_not_cascade_past_its_immediate_neighbor():
    """The chain re-anchors on each line's own printed balance, so a single
    corruption doesn't propagate indefinitely — line 3 (two hops from the
    corruption) reconciles clean."""
    corrupted = _CLEAN_STATEMENT.replace("5.26- 141.38", "5.26- 999.00")
    _, warnings = _parse_text_statement(corrupted)
    flagged = {w["description"] for w in warnings}
    assert "Web Branch:Zelle TAYLOR REED 800-533-6773" not in flagged


def test_balance_forward_resets_the_chain_for_a_second_account_section():
    """A PDF with two account sections (e.g. checking + savings) must
    reconcile each independently — a savings section starting at $11,538.67
    is not a break in the checking section's chain."""
    two_sections = _CLEAN_STATEMENT + """
SAVINGS ACCOUNT
Date_Activity Amount Balance
04/30 Balance Forward -------------------------------------------- > 11,538.67
05/06 Deposit 439.00 11,977.67
"""
    txns, warnings = _parse_text_statement(two_sections)
    assert len(txns) == 4
    assert warnings == []


# ── Sub-dollar balances, and proving a section complete ───────────────────────
# Lines exactly as UWCU printed them in the Oct 2026 money-market section. A
# balance with no leading digit (".00", ".69") used to fail the line regex, so
# both rows vanished — and being the last rows of their section, nothing after
# them could contradict the chain. Only the closing balance in the statement's
# own account summary can see that.

_MONEY_MARKET = """INVESTOR'S ADVANTAGE
1000000102
All Transactions by Date
Date_Activity______________________________________________Amount______Balance
09/30 Balance Forward --------------------------------------------> 2,511.49
10/11 Web Branch:TFR TO SV 000000101 1,000.00- 1,511.49
10/14 Web Branch:TFR FROM CK 000000101 312.49 1,823.98
10/20 Web Branch:TFR TO SV 000000101 1,823.98- .00
10/31 DIVIDEND PAID .69 .69
Money Market Account Summary
DEPOSIT ACCOUNT SUMMARY
Account Balance Dividend-Rate YTD-Divid. YTD-Penalty Maturity
INVESTOR'S ADVANTAGE 1000000102 .69 .500 40.73
"""

_SAVINGS = """SAVINGS ACCOUNT
1000000101
All Transactions by Date
Date_Activity______________________________________________Amount______Balance
09/30 Balance Forward --------------------------------------------> 7.67
10/20 Web Branch:TFR FROM CK 000000102 1,823.98 1,831.65
Savings Account Summary
DEPOSIT ACCOUNT SUMMARY
Account Balance Dividend-Rate YTD-Divid. YTD-Penalty Maturity
SAVINGS ACCOUNT 1000000101 1,831.65 .500 13.88
"""


def test_rows_with_a_sub_dollar_balance_are_not_dropped():
    txns, warnings = _parse_text_statement(_MONEY_MARKET)
    assert [t["amount"] for t in txns] == [-1000.00, 312.49, -1823.98, 0.69]
    assert warnings == []


def test_closing_balances_prove_each_section_complete():
    from main import _reconcile_balance_chain
    text = _MONEY_MARKET + _SAVINGS
    txns, _ = _parse_text_statement(text)
    recon = _reconcile_balance_chain(txns, text)
    assert recon.checked and recon.ok
    assert len(recon.checks) == 2       # one per account section


def test_a_row_dropped_from_the_end_of_a_section_is_caught():
    """The running balance can't see this: the chain up to the gap is
    perfectly consistent. The printed closing balance can."""
    from main import _reconcile_balance_chain
    text = (_MONEY_MARKET.replace("10/31 DIVIDEND PAID .69 .69\n", "")
            + _SAVINGS)
    txns, _ = _parse_text_statement(text)
    recon = _reconcile_balance_chain(txns, text)
    assert recon.checked and not recon.ok
    [gap] = recon.failures
    assert (gap.actual, gap.expected) == (0.00, 0.69)


def test_a_statement_without_an_account_summary_stays_unverifiable():
    """Chase prints no deposit-account summary; nothing to prove against, and
    saying so is better than claiming a check that didn't happen."""
    from main import _reconcile_balance_chain
    txns, _ = _parse_text_statement(_CLEAN_STATEMENT)
    recon = _reconcile_balance_chain(txns, _CLEAN_STATEMENT)
    assert not recon.checked


# ── End-to-end against the real scanned statement ─────────────────────────────
# Skipped when tesseract/poppler aren't installed or the (gitignored, personal)
# fixture isn't present, same as test_ocr.py.

import shutil
from pathlib import Path
import pytest as _pytest

from main import parse_pdf_with_report

_SCANNED_PDF = paths.STATEMENTS_DIR / "UWCU" / "UWCU May 2026.pdf"
_HAS_OCR = shutil.which("tesseract") is not None and shutil.which("pdftoppm") is not None


@_pytest.mark.skipif(not _HAS_OCR, reason="tesseract/poppler not installed")
@_pytest.mark.skipif(not _SCANNED_PDF.exists(), reason="fixture not present (gitignored)")
def test_scanned_statement_parses_correctly_via_ocr():
    """
    Every figure below was hand-verified against the statement's own running
    balance before this test was written — this locks in that correctness,
    it doesn't establish it.
    """
    txns, report = parse_pdf_with_report(_SCANNED_PDF.read_bytes())

    assert report["source"] == "ocr"
    assert report["balance_warnings"] == []
    assert len(txns) == 24

    by_date_desc = {(t["date"], t["description"]): t["amount"] for t in txns}
    # "PINKUS MARKET" appears twice (05/01 and 05/07) — keyed by date to
    # disambiguate rather than picking an artificially unique description.
    assert by_date_desc[("05/01/2026", "PINKUS MARKET")] == -5.26
    assert by_date_desc[("05/31/2026", "DIVIDEND PAID")] == 3.55

    assert round(sum(t["amount"] for t in txns), 2) == round(-5.26 - 10.22 - 22.5 + 8.0 - 16.0 + 5.0
        - 3.0 - 3.47 - 3.47 - 2.5 - 21.9 - 2.2 - 1.99 - 3.47 - 20.0 + 131.75 - 125.0 + 102.0 - 102.0
        + 439.0 - 34.07 + 125.0 + 102.0 + 3.55, 2)


# ── Statement Closing Date (credit-card variant) ──────────────────────────────

def test_credit_card_closing_date_without_colon():
    """UWCU credit cards label it 'Statement Closing Date March 25, 2026' with
    no colon; the existing regexes all required one, so every CC date came out
    year-less."""
    assert _extract_statement_end("Statement Closing Date March 25, 2026") == (2026, 3)


def test_closing_date_does_not_break_existing_variants():
    assert _extract_statement_end("Statement Date: 03/31/26") == (2026, 3)
    assert _extract_statement_end("Statement Date: May 3, 2002") == (2002, 5)
    assert _extract_statement_end("September 26, 2025throughOctober 27, 2025") == (2025, 10)


# ── End-to-end: the four real credit-card statements ──────────────────────────
# Acceptance is arithmetic. Each statement prints its own totals, so a correct
# parse is provable rather than a judgement call. These numbers come from the
# statements themselves.

import shutil as _shutil
from pathlib import Path as _Path

from main import parse_pdf_with_report as _parse_report

_CC_DIR = paths.STATEMENTS_DIR / "UWCU CC"
_HAS_OCR = _shutil.which("tesseract") is not None and _shutil.which("pdftoppm") is not None

# (filename, transaction count, charges, payments+credits)
_CC_EXPECTED = [
    ("UWCU CC March 2026.pdf",  9,   84.04,   2.50),
    ("UWCU CC April 2026.pdf", 42,  727.88,  92.49),
    ("UWCU CC May 2026.pdf",    6,   36.13, 753.06),
    ("UWCU CC July 2026.pdf",   4,   98.19,  98.19),
]


@_pytest.mark.skipif(not _HAS_OCR, reason="tesseract/poppler not installed")
@_pytest.mark.parametrize("fname,count,charges,credits", _CC_EXPECTED)
def test_real_credit_card_statements_reconcile(fname, count, charges, credits):
    path = _CC_DIR / fname
    if not path.exists():
        _pytest.skip("fixture not present (Statements/ is gitignored)")

    txns, report = _parse_report(path.read_bytes())

    assert report["format"] == "uwcu_credit_card"
    assert report["reconciliation"]["checked"] is True
    assert report["reconciliation"]["ok"] is True, report["reconciliation"]["summary"]
    assert len(txns) == count

    # Amounts are stored in app convention: expenses negative. The statement
    # prints charges positive, so the sign must have been flipped exactly once.
    got_charges = round(-sum(t["amount"] for t in txns if t["amount"] < 0), 2)
    got_credits = round(sum(t["amount"] for t in txns if t["amount"] > 0), 2)
    assert got_charges == charges
    assert got_credits == credits

    # Every row must carry a full year, resolved from the closing date.
    assert all(str(t["date"]).count("/") == 2 for t in txns)


@_pytest.mark.skipif(not _HAS_OCR, reason="tesseract/poppler not installed")
def test_april_recovers_the_rows_a_strict_parser_dropped():
    """A strict regex found $617.97 of April's $727.88 — the 12 rows it
    rejected to OCR-mangled dates summed to exactly $109.91."""
    path = _CC_DIR / "UWCU CC April 2026.pdf"
    if not path.exists():
        _pytest.skip("fixture not present")
    txns, _ = _parse_report(path.read_bytes())
    charges = round(-sum(t["amount"] for t in txns if t["amount"] < 0), 2)
    assert charges == 727.88
    assert round(charges - 617.97, 2) == 109.91


# ── Rows that were being dropped silently ─────────────────────────────────────
# Each of these came from a real statement that parsed "cleanly" while quietly
# losing money. The balance chain is what caught every one.

def test_sub_dollar_debit_without_a_leading_zero_is_parsed():
    """UWCU prints amounts under a dollar as '.85-', not '0.85-'. Requiring a
    digit before the point dropped those rows — eight real charges across six
    statements, each vanishing from a file that otherwise looked fine."""
    txns, warnings = _parse_text_statement(
        "11/11 Balance Forward ----> 145.33\n"
        "11/11 DEBITCARD 7884:PURCHASE CHARLOTTE NC .85- 144.48\n"
    )
    assert len(txns) == 1
    assert txns[0]["amount"] == -0.85
    assert warnings == []          # and the running balance now checks out


def test_a_chase_page_break_marker_does_not_eat_the_next_row():
    """Chase draws '*end*transaction detail' over the first row of the next
    page, so pdfplumber interleaves them: the '1' of '10/20' ends up inside the
    word 'transaction'. Stripping the footer as a literal took the date's first
    digit with it and the row stopped parsing — a real $6.50 charge went
    missing from a statement whose other 18 rows were fine."""
    txns, warnings = _parse_text_statement(
        "10/20 Balance Forward ----> 134.54\n"
        "*end*transac1tion detail0/20 Card Purchase 10/20 Ianspizza.Com WI Card 1234 -6.50 128.04\n"
    )
    assert len(txns) == 1
    assert txns[0]["amount"] == -6.50
    assert "Ianspizza" in txns[0]["description"]
    assert warnings == []


def test_a_clean_page_break_marker_is_removed_entirely():
    txns, _ = _parse_text_statement("*end*transaction detail\n")
    assert txns == []


def test_a_line_that_only_resembles_the_marker_is_left_alone():
    from main import _strip_page_break_marker
    assert _strip_page_break_marker("*end*something else detail") == "*end*something else detail"


def test_an_unreadable_section_boundary_stops_checking_instead_of_misreporting():
    """OCR turned a second account section's opening balance into '> -00'. The
    chain used to carry the previous section's balance across the boundary and
    report a $15.68 mismatch against the wrong account. The rows are fine; that
    section simply can't be verified."""
    txns, warnings = _parse_text_statement(
        "06/30 Balance Forward ----> 15.68\n"
        "07/11 Balance Forward -------------------------------------------- > -00\n"
        "07/12 Web Branch:Deposit 100.00 100.00\n"
    )
    assert len(txns) == 1
    assert txns[0]["amount"] == 100.00
    assert warnings == []
