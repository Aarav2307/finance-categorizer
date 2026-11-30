"""
Tests for merchant_key() — the one identity the cache, the rules and the
grouping all share.

Before it, the cache keyed on the raw-ish descriptor: one Chipotle was six
entries, one Canteen Vending was seventeen. Correcting a merchant fixed one
variant and the rest went back to the model. 37 merchants were split this way
and 15 ended up under conflicting categories.

The opposite failure matters just as much, so roughly half of these are about
what must NOT collapse.
"""

import json

import pytest

from clean import clean_description, merchant_key


# ── Variants of one merchant become one key ───────────────────────────────────

@pytest.mark.parametrize("descriptors", [
    pytest.param([
        "Card Purchase 10/18 Chipotle 0312 Madison WI Card 1234",
        "CHIPOTLE 0312MADISON",
        "CHIPOTLE 0312 MADISON",
        "TST* CHIPOTLE",
    ], id="chipotle"),
    pytest.param([
        "AplPay CPI*CANTEEN VFITCHBURG",
        "CTLP*CANTEEN VENDING",
        "CPI CANTEEN VENDING MADIS800-628-8363",
        "Card Purchase 10/04 Ctlp*Canteen Vending S Charlotte NC Card 1234",
    ], id="canteen-vending"),
    pytest.param([
        "PINKUS MARKET",
        "PINKUS MARKETMADISON",
        "Card Purchase 10/30 Pinkus Market Madison WI Card 1234",
    ], id="pinkus"),
    pytest.param([
        "ACH:UWMSNBURSAROFFC -6082659738",
        "Uwmsnbursaroffc 6082659738 0001234567 Web ID: Msne000000",
    ], id="bursar"),
])
def test_every_variant_of_one_merchant_shares_a_key(descriptors):
    keys = {merchant_key(d) for d in descriptors}
    assert len(keys) == 1, f"split across {keys}"


def test_the_key_matches_what_the_user_is_shown():
    """The whole point: what you see is what gets remembered. If these drift
    apart, correcting the merchant on screen writes a key for something else."""
    for d in ["Card Purchase 10/18 Chipotle 0312 Madison WI Card 1234",
              "AplPay RAISING CANESMADISON",
              "Web Branch:Zelle Avery Cha 800-533-6773"]:
        assert merchant_key(d) == clean_description(d).upper()


# ── What must not collapse ────────────────────────────────────────────────────

def test_a_payment_processor_does_not_swallow_the_merchant():
    """PayPal is how it was paid, not who was paid. All four of these used to
    key as "PayPal" and share one category — a subscription, a pharmacy, a
    person and a bare transfer."""
    keys = {
        merchant_key("PAYPAL *SONYLIV SONY4029357733"),
        merchant_key("PAYPAL *WALGREEN CO 4029357733"),
        merchant_key("PAYPAL *KRIVISAIUAB 64064627"),
    }
    assert len(keys) == 3, f"collapsed to {keys}"


def test_a_bare_processor_transfer_is_still_the_processor():
    """Nothing follows the prefix worth calling a merchant, so PayPal it is —
    the behaviour test_clean.py already pins."""
    assert merchant_key("Ach:Paypal -Inst Xfer") == "PAYPAL"
    assert clean_description("Ach:Paypal -Inst Xfer") == "PayPal"


def test_amazon_prime_is_a_subscription_not_a_shopping_trip():
    """Prime is a recurring charge; ordinary Amazon orders are not, and
    recurring.py blocklists them. Collapsing Prime into Amazon would have
    blocked the one Amazon charge that IS a subscription."""
    from recurring import _is_blocked
    assert merchant_key("Amazon Prime Amazon.com") != merchant_key("AMAZON.COM AMZN.COM/BILL")
    assert not _is_blocked(merchant_key("Amazon Prime Amazon.com"))
    assert _is_blocked(merchant_key("AMAZON.COM AMZN.COM/BILL"))


def test_different_people_paid_over_zelle_stay_different():
    a = merchant_key("Web Branch:Zelle Avery Cha 800-533-6773")
    b = merchant_key("Web Branch:Zelle Nikhil Sharm 800-533-6773")
    assert a != b and a and b


def test_the_four_transfer_directions_stay_distinct():
    keys = {merchant_key(f"Web Branch:Tfr {d} 000000101")
            for d in ["To Sv", "From Sv", "To Ck", "From Ck"]}
    assert len(keys) == 4


# ── Descriptors that name no merchant ─────────────────────────────────────────

@pytest.mark.parametrize("raw", [
    "POS 7884:PURCHASE 03/10/26 16:15",
    "POS 5527:PURCHASE 10/07/25 18:03",
    "POS:PURCHASE 11/06/25 13:14",
    "",
    "   ",
])
def test_a_descriptor_naming_no_merchant_has_no_key(raw):
    """Five different purchases share "POS 7884:PURCHASE". A shared key would
    have one cached answer speak for all of them."""
    assert merchant_key(raw) is None


def test_a_keyless_row_is_never_cached(monkeypatch, tmp_path):
    """The consequence of the above, at the boundary that matters."""
    import main
    txns = [{"description": "POS 7884:PURCHASE 03/10/26 16:15",
             "category": "Other", "source": "llm", "needs_review": True,
             "amount": -12.0, "date": "03/10/2026"}]
    # A cache keyed on the raw text must not be consulted for it either.
    main.apply_saved_categories(txns, {"POS 7884:PURCHASE 03/10/26 16:15": "Dining"}, [])
    assert txns[0]["category"] == "Other"


# ── Deduplication keeps the stricter question ─────────────────────────────────

def test_dedup_still_tells_two_merchants_apart():
    """merchant_key collapses by design; dedup asks "is this literally the same
    transaction" and must not inherit that. Two different merchants at the same
    date and amount are two transactions."""
    import dedup
    a = {"description": "Card Purchase 10/18 Chipotle 0312 Madison WI Card 1234",
         "amount": -12.0, "date": "10/18/2025"}
    b = {"description": "Card Purchase 10/18 Taco Bell 3004063 Madison WI Card 1234",
         "amount": -12.0, "date": "10/18/2025"}
    assert not dedup.same_transaction(a, b)


# ── Migration ─────────────────────────────────────────────────────────────────

def _migrate(cache, counts=None):
    from collections import Counter
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "migrate_merchant_keys", "scripts/migrate_merchant_keys.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.migrate(cache, counts or Counter())


def test_your_correction_beats_a_remembered_guess():
    out, _, _ = _migrate({
        "CHIPOTLE 0312MADISON": {"category": "Dining", "source": "user_correction"},
        "TST* CHIPOTLE": {"category": "Shopping", "source": "llm_provisional"},
    })
    assert out["CHIPOTLE"]["category"] == "Dining"


def test_two_of_your_corrections_that_disagree_are_not_guessed_at():
    """Target as Shopping and as Groceries is a real question. Picking one
    silently would overwrite a decision the user actually made."""
    out, notes, _ = _migrate({
        "TARGET": {"category": "Shopping", "source": "user_correction"},
        "TARGET MADISON": {"category": "Groceries", "source": "user_correction"},
    })
    assert "TARGET" not in out
    assert any("disagree" in n for n in notes)


def test_two_guesses_that_disagree_keep_the_one_covering_more_rows():
    from collections import Counter
    out, _, _ = _migrate(
        {
            "TACO BELL": {"category": "Dining", "source": "llm_provisional"},
            "TACO BELL 300MADISON": {"category": "Shopping", "source": "llm_provisional"},
        },
        Counter({"TACO BELL": 9, "TACO BELL 300MADISON": 1}),
    )
    assert out["TACO BELL"]["category"] == "Dining"


def test_keys_naming_no_merchant_are_dropped():
    out, _, dropped = _migrate({"POS:PURCHASE 10/17/25 18:34": "Dining"})
    assert out == {}
    assert dropped == ["POS:PURCHASE 10/17/25 18:34"]


def test_running_it_twice_changes_nothing():
    cache = {
        "CHIPOTLE 0312MADISON": {"category": "Dining", "source": "user_correction"},
        "TST* CHIPOTLE": {"category": "Dining", "source": "user_correction"},
    }
    once, _, _ = _migrate(cache)
    twice, _, _ = _migrate(once)
    assert once == twice
