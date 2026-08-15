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
    assert not is_cc_payment("Web Branch:Zelle Riya Kapoor 800-533-6773", "bank", -10.0)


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
