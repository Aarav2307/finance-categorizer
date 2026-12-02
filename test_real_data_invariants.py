"""
Standing checks against the real statements and the real history.

Every parsing bug this project has had was found the same way: a number looked
wrong, someone went digging, and a one-off script over Statements/ turned up
the cause. The 313 unit tests never caught one of them, because each bug lived
in the gap between "the code does what the test says" and "the statement adds
up".

  * a Chase page-break footer drawn over the next row, eating the first digit
    of its date and losing a $6.50 charge
  * sub-dollar debits printed ".85-" rather than "0.85-", dropping eight rows
    across six statements
  * an OCR-mangled "Balance Forward" that stopped a section boundary resetting,
    reporting a $15.68 mismatch against the wrong account
  * a credit-card payment counted on both legs, inflating spending
  * tuition read as a $9,631.82 monthly subscription
  * one merchant split across 17 cache keys, so corrections never stuck

This file is that digging, written down. It is deliberately about invariants
rather than implementation: whatever the parser does internally, a statement
must still add up, and money must not appear or vanish between runs.

Statements/ and history/ are gitignored real financial data, so everything here
skips cleanly when they are absent — on a fresh clone this file is inert.
"""

import paths
import glob
import json
import os
import shutil
from collections import Counter, defaultdict
from pathlib import Path

import pytest

import main
from clean import merchant_key
from main import parse_pdf_with_report

STATEMENTS = paths.STATEMENTS_DIR
HAS_OCR = shutil.which("tesseract") is not None and shutil.which("pdftoppm") is not None


def _statement_files() -> list[str]:
    return sorted(glob.glob(str(STATEMENTS / "*" / "*.pdf")))


requires_statements = pytest.mark.skipif(
    not _statement_files(), reason="Statements/ not present (gitignored real data)"
)
requires_history = pytest.mark.skipif(
    not glob.glob(str(paths.data_path("history") / "*.json")),
    reason="no history in the data folder (real data, not in the repo)"
)


def _real_history() -> list[dict]:
    """
    The real transactions, with a guard against checking nothing.

    conftest.py redirects history/ to an empty temp directory for every test
    that isn't marked real_data. When these tests were unmarked they ran
    against that empty directory and passed vacuously — green while asserting
    over an empty list. An invariant that cannot fail is worse than no
    invariant, so an empty result is treated as a broken test rather than a
    clean bill of health.
    """
    txns = main._load_all_transactions()
    assert txns, (
        "no transactions loaded — this test is checking nothing. It needs "
        "@pytest.mark.real_data so conftest doesn't point it at a temp directory."
    )
    return txns


# ── Every statement must still add up ─────────────────────────────────────────

@requires_statements
@pytest.mark.skipif(not HAS_OCR, reason="tesseract/poppler not installed")
@pytest.mark.parametrize("path", _statement_files(), ids=lambda p: os.path.basename(p))
def test_statement_reconciles(path):
    """
    The one check that would have caught three of the six bugs above on the day
    they were introduced, without anyone knowing to look.

    A statement carries the arithmetic to check itself — a running balance, or a
    printed summary block. If the parse disagrees with it, rows were lost or
    misread, whatever the unit tests say.
    """
    txns, report = parse_pdf_with_report(Path(path).read_bytes())
    recon = report.get("reconciliation") or {}
    name = os.path.basename(path)
    if name in KNOWN_GAPS:
        gap, why = KNOWN_GAPS[name]
        summary = recon.get("summary", "")
        # Exactly the one known loss, so any other failure here still shows.
        # Same formatting as formats.ReconcileCheck.describe().
        expected = f"({'+' if gap > 0 else ''}{gap:,.2f})"
        assert recon.get("ok") is False and summary.count("found $") == 1 \
            and expected in summary, \
            f"{name}: expected only the known {expected} gap ({why}); got: {summary}"
        return
    assert recon.get("ok") is not False, (
        f"{name} no longer adds up: {recon.get('summary', '')}"
    )


# Losses the closing-balance check found in statements already imported.
# Stated, not hidden: each is a real gap in history/ until the statement is
# re-read. (gap as parsed − printed, reason)
#
# Empty since 2026-11-29: June 2026 was a scan whose OCR read the 06/30
# dividend '.02' as '-02'; it was replaced with the native PDF from UWCU.
KNOWN_GAPS: dict = {}


# ── Parses must not drift ─────────────────────────────────────────────────────
#
# Reconciliation proves a statement is self-consistent; it cannot notice a
# change that is consistently wrong, nor one in a statement with nothing to
# check against. These are the numbers as of the last time each was verified by
# hand against the PDF. A diff here is not automatically a bug — but it is
# always something to look at before it reaches a total.
#
# Statements absent from this map are still swept above; only their counts go
# unpinned, so adding a statement never breaks the suite.

BASELINE: dict[str, tuple[int, float, float]] = {
    # file (relative to Statements/):        (rows, money out, money in)
    "Chase/Chase Sept 2025.pdf":             (6,   26.31,   100.55),
    "Chase/Chase Oct 2025.pdf":              (19,  9675.85, 9710.00),
    "Chase/Chase Nov 2025.pdf":              (8,   9832.68, 9770.00),
    "Chase/Chase Dec 2025.pdf":              (7,   41.97,   0),
    "Chase/Chase Jan 2026.pdf":              (0,   0,       0),
    "Chase/Chase Feb 2026.pdf":              (1,   3.68,    0),
    "Chase/Chase Mar 2026.pdf":              (0,   0,       0),
    "Chase/Chase Apr 2026.pdf":              (0,   0,       0),
    "Chase/Chase May 2026.pdf":              (0,   0,       0),
    "Chase/Chase Jun 2026.pdf":              (0,   0,       0),
    "Chase/Chase Jul 2026.pdf":              (1,   0,       200.00),

    "UWCU/UWCU Sept 2025.pdf":               (35,  20439.05, 20927.03),
    "UWCU/UWCU Oct 2025.pdf.pdf":            (55,  887.40,   735.07),
    "UWCU/UWCU Nov 2025.pdf.pdf":            (70,  1626.94,  1329.49),
    "UWCU/UWCU Dec 2025.pdf.pdf":            (26,  344.18,   255.49),
    "UWCU/UWCU Jan 2026.pdf.pdf":            (43,  3571.58,  4802.48),
    "UWCU/UWCU Feb 2026.pdf.pdf":            (72,  20836.21, 20476.21),
    "UWCU/UWCU Mar 2026.pdf.pdf":            (79,  20415.54, 20894.34),
    "UWCU/UWCU Apr 2026.pdf.pdf":            (93,  12354.29, 22474.35),
    "UWCU/UWCU May 2026.pdf":                (24,  377.05,   916.30),
    "UWCU/UWCU June 2026.pdf":               (24,  11832.00, 22307.43),  # native, was OCR
    "UWCU/UWCU July 2026.pdf":               (16,  3864.04,  25101.12),
    # Pinned 2026-11-29. Each reconciles against the statement itself: every
    # account's closing balance matches its printed summary to the cent.
    "UWCU/UWCU Aug 2026.pdf":                (28,  18377.53, 3199.32),
    "UWCU/UWCU Sept 2026.pdf":               (61,  57703.82, 54213.57),
    "UWCU/UWCU Oct 2026.pdf":                (65,  6518.11,  5623.90),

    "UWCU CC/UWCU CC March 2026.pdf":        (9,   84.04,   2.50),
    "UWCU CC/UWCU CC April 2026.pdf":        (42,  727.88,  92.49),
    "UWCU CC/UWCU CC May 2026.pdf":          (6,   36.13,   753.06),
    "UWCU CC/UWCU CC July 2026.pdf":         (4,   98.19,   98.19),
    # Pinned 2026-11-29; reconciles on net change, purchases and payments.
    "UWCU CC/UWCU CC Aug 2026.pdf":          (9,   1909.10, 0),
    "UWCU CC/UWCU CC Sept 2026.pdf":         (79,  1135.20, 2629.46),
    "UWCU CC/UWCU CC Oct 2026.pdf":          (71,  1443.68, 671.02),
    "UWCU CC/UWCU CC Nov 2026.pdf":          (32,  1686.09, 797.79),

    "Wells Fargo/Sample Statement.pdf":      (22,  1181.88, 1291.34),
}


@requires_statements
@pytest.mark.skipif(not HAS_OCR, reason="tesseract/poppler not installed")
@pytest.mark.parametrize("rel", sorted(BASELINE), ids=lambda r: r.split("/")[-1])
def test_parse_has_not_drifted(rel):
    path = STATEMENTS / rel
    if not path.exists():
        pytest.skip(f"{rel} not present")

    rows, out, income = BASELINE[rel]
    txns, _ = parse_pdf_with_report(path.read_bytes())

    got_out = round(-sum(t["amount"] for t in txns if t["amount"] < 0), 2)
    got_in = round(sum(t["amount"] for t in txns if t["amount"] > 0), 2)

    assert (len(txns), got_out, got_in) == (rows, round(out, 2), round(income, 2)), (
        f"{rel} now parses to {len(txns)} rows / -{got_out} / +{got_in}, "
        f"was {rows} / -{out} / +{income}"
    )


@requires_statements
@pytest.mark.skipif(not HAS_OCR, reason="tesseract/poppler not installed")
def test_the_baseline_still_describes_every_statement():
    """A statement added and never pinned is a blind spot the sweep above can't
    fully cover — it will be checked for self-consistency but not for drift."""
    unpinned = [
        os.path.relpath(p, STATEMENTS) for p in _statement_files()
        if os.path.relpath(p, STATEMENTS) not in BASELINE
    ]
    assert not unpinned, (
        "these statements have no pinned baseline — verify them against the PDF "
        f"and add them to BASELINE: {unpinned}"
    )


# ── Invariants reconciliation cannot see ──────────────────────────────────────
#
# A statement can parse perfectly and the totals still be wrong, because the
# error is in what happens to the rows afterwards. Each of these is a bug that
# actually shipped.

@pytest.mark.real_data
@requires_history
def test_no_card_payment_is_counted_as_money_earned_or_spent():
    """Paying your card from your own account produces two rows for one event.
    The purchases were already counted from the card statement, so counting
    either leg again double-counts them. One real payment sat under
    Subscriptions and inflated spending by $2.50."""
    from main import is_cc_payment

    excluded = {"Transfers", "Credit Card Bill"}
    leaked = [
        t for t in _real_history()
        if is_cc_payment(t.get("description", ""), t.get("account_type", ""), t.get("amount", 0))
        and t.get("category") not in excluded
    ]
    assert not leaked, (
        "card payments counted as real money: "
        + ", ".join(f"{t['date']} {t['amount']} as {t['category']}" for t in leaked)
    )


@pytest.mark.real_data
@requires_history
def test_one_merchant_resolves_to_one_identity():
    """A merchant split across several cache keys means a correction fixes one
    variant and the rest keep being guessed at. One vending company was 17
    keys; 37 merchants were split this way."""
    by_display = defaultdict(set)
    for t in _real_history():
        name = t.get("display_name")
        if name:
            by_display[name].add(merchant_key(t.get("description", "")))

    split = {n: keys for n, keys in by_display.items() if len(keys) > 1}
    assert not split, f"merchants split across keys: { {k: sorted(v) for k, v in split.items()} }"


@pytest.mark.real_data
@requires_history
def test_a_settled_merchant_is_consistent_about_money():
    """
    Once a correction is saved for a merchant, its rows should agree on whether
    they count as money.

    Deliberately about the effect, not the label: "Transfers" and "Credit Card
    Bill" are both excluded from every total, so a merchant split between them
    changes nothing a user would see. What matters is a merchant with some rows
    counted and some excluded — that is money appearing or vanishing depending
    on which row you look at.

    auto_transfer rows are skipped: the card-payment rule overrides the cache
    on purpose, and the two categories it chooses between are both excluded.
    """
    excluded = {"Transfers", "Credit Card Bill", "Zelle"}
    cache = json.load(open(main.CACHE_PATH)) if Path(main.CACHE_PATH).exists() else {}

    by_key = defaultdict(set)
    for t in _real_history():
        if t.get("auto_transfer"):
            continue
        key = merchant_key(t.get("description", ""))
        if key in cache:
            by_key[key].add(t.get("category") in excluded)

    straddling = sorted(k for k, sides in by_key.items() if len(sides) > 1)
    assert not straddling, (
        "merchants with a saved correction that are counted on some rows and "
        f"excluded on others: {straddling}"
    )


@pytest.mark.real_data
@requires_history
def test_every_transaction_carries_a_usable_date():
    """A row with no date lands in no month, so it silently disappears from
    every monthly total while still sitting in history."""
    undated = [
        t for t in _real_history()
        if not t.get("date") or str(t["date"]).count("/") != 2
    ]
    assert not undated, f"{len(undated)} transaction(s) without a full date"


@pytest.mark.real_data
@requires_history
def test_history_totals_are_stable():
    """The last line of defence: whatever changes internally, the money must
    not move unless a change to it was intended. Update these when a change is
    deliberate — never to make a red test go green."""
    import settle

    txns = _real_history()
    # The figures the dashboard actually shows, via the same function that
    # produces them — a total computed a different way here could drift from
    # the product while this test stayed green.
    summary = settle.summarize(txns, main.load_settle_overrides())

    # Re-pinned 2026-11-29 after adding Aug–Oct 2026 (bank) and Aug–Nov 2026
    # (card), each reconciled against its statement, and after refunds stopped
    # counting as income: returns and credits now reduce spending instead
    # (income fell by the $115.68 of them already in history). Nov includes
    # $139.37 of eBay orders that the PAYPAL → Transfers rule used to drop,
    # $42.78 of Venmo payments the VENMO → Transfers rule used to drop, and
    # $90 of wire fees the WIRE TRANSFER rule used to file as Transfers.
    # June is now the native PDF, adding the $0.02 dividend OCR had lost.
    #
    # Re-pinned 2026-11-30 after adding Chase Aug–Nov 2026 (35 rows): Aug is a
    # proven empty month, and Sep, Oct and Nov each add up to their own
    # beginning-to-ending balance change. The 1,245 earlier rows still total
    # exactly 89,348.23 / 44,501.02; the new rows move spending by −22.03
    # (Zelle paybacks exceeding what was sent) and income by +36.50 (two
    # Income rows), and are otherwise transfers between own accounts.
    #
    # Re-pinned 2026-11-30 after adding the first Chase credit card statement
    # (Nov 2026, 57 rows), proven against its account summary: purchases
    # $710.58, payments and credits $344.77, balance $0.00 → $365.81. The
    # 1,280 earlier rows still total exactly 89,326.20 / 44,537.52; the card
    # adds $599.21 of spending (purchases less $111.37 of refunds) and no
    # income. Its $233.40 payment is Credit Card Bill on both sides, so it
    # isn't counted twice.
    #
    # Re-pinned 2026-12-01 after adding the UWCU bank statement for Nov 2026
    # (80 rows), proven against its closing balances: Rewards Checking
    # $362.83, Investor's Advantage $0.00, Savings $5.18, each to the cent.
    # The 1,337 earlier rows still total exactly 89,925.41 / 44,537.52. The
    # month adds $665.76 of income (two payroll deposits and a dividend) and
    # lowers spending by $209.87: Zelle paybacks received for earlier shared
    # costs exceed what was spent; the rest is transfers between own accounts.
    assert len(txns) == 1417, f"transaction count moved to {len(txns)}"
    assert summary["true_spending"] == 89715.54, \
        f"spending moved to {summary['true_spending']}"
    assert summary["true_income"] == 45203.28, \
        f"income moved to {summary['true_income']}"


@pytest.mark.real_data
@requires_history
def test_every_view_totals_the_settle_up_way():
    """Dashboard months, statements, years and the filtered table all sum
    settle.contribution over annotated rows. Over the whole history that must
    land exactly on summarize() — the figures pinned above — or two screens
    can show the same money as different totals."""
    import settle

    txns = _real_history()
    overrides = main.load_settle_overrides()
    settle.annotate(txns, overrides)
    spend = income = 0.0
    for t in txns:
        s, i = settle.contribution(t)
        spend += s
        income += i
    summary = settle.summarize(txns, overrides)
    assert round(spend, 2) == summary["true_spending"]
    assert round(income, 2) == summary["true_income"]
