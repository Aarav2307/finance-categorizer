"""
Tests for is_cc_payment() — the regex that keeps a credit-card payment made
from a bank account out of spending totals (it's a transfer, not a purchase;
the card's own statement already lists the real line items).

UWCU VISA PAYMENT is a real descriptor from this user's own cache
(cache.json once held it as a manual user_correction to 'Credit Card Bill'),
seen when paying a UW Credit Union credit card from a UWCU bank account —
exactly the account pairing being added. It previously required a manual
correction every time; it's matched automatically now.
"""

from main import is_cc_payment


def test_uwcu_visa_payment_is_recognized():
    assert is_cc_payment("Web Branch:UWCU VISA PAYMENT XX-0000", "bank", -500.0)


def test_uw_credit_union_visa_payment_is_recognized():
    assert is_cc_payment("UW CREDIT UNION VISA PAYMENT THANK YOU", "bank", -250.0)


def test_ordinary_debit_purchase_is_not_a_payment():
    """Must not false-positive on a normal UWCU debit-card purchase."""
    assert not is_cc_payment("DEBITCARD 7884:PURCHASE 178-15833699 WI", "bank", -7.50)


def test_zelle_is_not_a_payment():
    assert not is_cc_payment("Web Branch:Zelle Riya Kapoo 800-533-6773", "bank", -10.0)


def test_existing_issuers_still_match():
    assert is_cc_payment("AMEX EPAYMENT ACH PMT", "bank", -300.0)
    assert is_cc_payment("CARD PAYMENT THANK YOU", "bank", -200.0)


def test_only_applies_to_bank_accounts():
    """A charge on the card's own statement is real spending, not a transfer —
    the same description on the credit_card side must not be suppressed."""
    assert not is_cc_payment("Web Branch:UWCU VISA PAYMENT XX-0000", "credit_card", -500.0)


def test_only_applies_to_outflows():
    """A positive amount is a refund or credit, not a payment being made."""
    assert not is_cc_payment("Web Branch:UWCU VISA PAYMENT XX-0000", "bank", 500.0)


# ── Read-time re-classification ───────────────────────────────────────────────
# is_cc_payment used to run only at upload time, so widening its pattern never
# fixed statements already imported. A real "Web Branch:UWCU VISA PAYMENT
# XX-0000" sat under Subscriptions and inflated spending by $2.50, while the
# card side of the same payment was correctly excluded — a genuine double count.

from main import apply_cc_payment_rule


def test_reclassifies_a_payment_the_llm_got_wrong():
    txns = [{
        "description": "Web Branch:UWCU VISA PAYMENT XX-0000",
        "amount": -2.50, "account_type": "bank", "category": "Subscriptions",
    }]
    assert apply_cc_payment_rule(txns) == 1
    assert txns[0]["category"] == "Credit Card Bill"
    assert txns[0]["auto_transfer"] is True


def test_reclassifies_the_card_side_too():
    txns = [{
        "description": "PAYMENT - THANK YOU",
        "amount": 81.54, "account_type": "credit_card", "category": "Income",
    }]
    assert apply_cc_payment_rule(txns) == 1
    assert txns[0]["category"] == "Credit Card Bill"


def test_leaves_real_spending_alone():
    txns = [
        {"description": "CHIPOTLE 0312 MADISON WI", "amount": -10.60,
         "account_type": "credit_card", "category": "Dining"},
        {"description": "DEBITCARD 7884:PURCHASE MADISON", "amount": -7.50,
         "account_type": "bank", "category": "Dining"},
    ]
    assert apply_cc_payment_rule(txns) == 0
    assert [t["category"] for t in txns] == ["Dining", "Dining"]


def test_already_excluded_rows_are_left_as_they_are():
    """'Credit Card Bill' is excluded from totals just like 'Transfers', so
    there's nothing to fix and no reason to churn the user's own labelling."""
    txns = [{"description": "Web Branch:UWCU VISA PAYMENT XX-0000", "amount": -81.54,
             "account_type": "bank", "category": "Credit Card Bill"}]
    assert apply_cc_payment_rule(txns) == 0
    assert txns[0]["category"] == "Credit Card Bill"


def test_both_sides_of_one_payment_end_up_excluded():
    """The whole point: the purchases were already counted on the card
    statement, so neither leg of the settlement may be counted again."""
    txns = [
        {"description": "Web Branch:UWCU VISA PAYMENT XX-0000", "amount": -34.07,
         "account_type": "bank", "category": "Subscriptions"},
        {"description": "PAYMENT - THANK YOU", "amount": 34.07,
         "account_type": "credit_card", "category": "Income"},
    ]
    apply_cc_payment_rule(txns)
    excluded = {"Transfers", "Credit Card Bill"}
    assert all(t["category"] in excluded for t in txns)
    # And they cancel, so the pair contributes nothing to any total.
    assert round(sum(t["amount"] for t in txns), 2) == 0.0


def test_payments_the_older_rule_filed_as_transfers_move_to_credit_card_bill():
    """One card's payments used to sit in two categories: the saved answer
    said Credit Card Bill, this rule said Transfers."""
    txns = [{"description": "Web Branch:UWCU VISA PAYMENT XX-0000", "amount": -290.0,
             "account_type": "bank", "category": "Transfers", "source": "auto"}]
    assert apply_cc_payment_rule(txns) == 1
    assert txns[0]["category"] == "Credit Card Bill"


def test_a_payment_you_corrected_by_hand_keeps_your_answer():
    txns = [{"description": "Web Branch:UWCU VISA PAYMENT XX-0000", "amount": -290.0,
             "account_type": "bank", "category": "Transfers", "source": "user_correction"}]
    assert apply_cc_payment_rule(txns) == 0
    assert txns[0]["category"] == "Transfers"
