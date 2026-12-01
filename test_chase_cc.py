"""Chase credit card statements: read every row and prove it against the
ACCOUNT SUMMARY box. The text below is made up but laid out like the real one."""

import formats
import main

STATEMENT = """Manage your account online: chase.com
ACCOUNT SUMMARY
Previous Balance $100.00
Payment, Credits -$130.00
Purchases +$75.50
Cash Advances $0.00
Balance Transfers $0.00
Fees Charged $0.00
Interest Charged $0.00
New Balance $45.50
Opening/Closing Date 10/19/26 - 11/18/26
Payment Due Date: 12/15/26
New Balance
Minimum Payment Due: $40.00
ACCOUNT ACTIVITY
Date of
Transaction Merchant Name or Transaction Description $ Amount
PAYMENTS AND OTHER CREDITS
10/28 Payment Thank You-Mobile -100.00
10/30 STORE REFUND MADISON WI -30.00
PURCHASE
10/20 COFFEE SHOP MADISON WI 5.50
11/02 GROCERY 123 MADISON WI 1,050.00
11/03 GROCERY 123 MADISON WI -1,000.00
Page 2 of 3 Statement Date: 11/18/26
ACCOUNT ACTIVITY (CONTINUED)
11/17 BOOKSTORE MADISON WI 20.00
2026 Totals Year-to-Date
Total fees charged in 2026 $0.00
INTEREST CHARGES
Purchases 27.99% (d) - - 0 - - 0 -
"""


def test_it_is_recognised_and_nothing_else_is():
    assert formats.detect_chase_cc(STATEMENT)
    # A Chase checking statement has no card summary box.
    assert not formats.detect_chase_cc("CHASE TOTAL CHECKING\nBeginning Balance $10.00\nEnding Balance $5.00")


def test_every_row_is_read_including_the_continued_page():
    rows = formats.parse_chase_cc(STATEMENT)
    assert [(r["date"], r["amount"]) for r in rows] == [
        ("10/28", -100.0), ("10/30", -30.0), ("10/20", 5.5), ("11/02", 1050.0), ("11/03", -1000.0), ("11/17", 20.0)]
    assert not any("27.99" in r["description"] for r in rows)       # the rate table isn't a transaction


def test_it_is_proven_against_the_summary_box():
    rows = formats.parse_chase_cc(STATEMENT)
    # A refund among the purchases counts as a credit, as on the statement.
    rows = [r for r in rows if r["date"] != "11/03"] + [{"date": "11/03", "description": "x", "amount": -1000.0}]
    r = formats.reconcile_chase_cc(rows, STATEMENT.replace("Payment, Credits -$130.00", "Payment, Credits -$1,130.00")
                                   .replace("Purchases +$75.50", "Purchases +$1,075.50"))
    assert r.ok, r.describe()
    # A missing row fails the check rather than saving short.
    assert not formats.reconcile_chase_cc(rows[:-1], STATEMENT).ok


def test_the_upload_pipeline_reads_it_with_the_year_and_our_signs():
    fmt = next(f for f in main._builtin_formats() if f.name == "chase_credit_card")
    assert fmt.flip_sign
    assert main._extract_statement_end(STATEMENT) == (2026, 11)
