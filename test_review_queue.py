"""
Tests for remembering the model's guesses and resolving them.

The model is not deterministic. Asking it the same question twice gets
different answers often enough to matter: of 22 descriptions asked about more
than once, 7 came back inconsistent, including two near-identical wires from
the same sender that landed as Income one month and Transfers the next — a
$9,570 swing in reported income depending on which month you looked at.

So a guess is remembered (consistent) but still flagged (not trusted), and
there is somewhere to go and settle it.
"""

import json

import pytest

import main
from categorize import is_provisional, provisional_entry


def _txn(desc, category, source="llm", needs_review=True, amount=-10.0, account="UWCU"):
    return {"description": desc, "category": category, "source": source,
            "needs_review": needs_review, "amount": amount, "date": "03/15/2026",
            "account_name": account}


# ── Provisional cache entries ─────────────────────────────────────────────────

def test_a_provisional_entry_is_readable_but_marked():
    e = provisional_entry("Dining", 0.6)
    assert is_provisional(e)
    from categorize import get_category_from_cache
    assert get_category_from_cache(e) == "Dining"


def test_a_settled_entry_is_not_provisional():
    assert not is_provisional({"category": "Dining", "source": "user_correction"})
    assert not is_provisional("Dining")          # legacy bare-string entries


# ── Re-applying what the user has decided, on read ────────────────────────────

def test_a_remembered_guess_still_needs_review():
    """Remembered is not the same as confirmed. Without this the guess would
    come back looking like a settled answer the user had approved."""
    txns = [_txn("TACO BELL", "Other", needs_review=False)]
    main.apply_saved_categories(txns, {"TACO BELL": provisional_entry("Dining", 0.6)}, [])
    assert txns[0]["category"] == "Dining"
    assert txns[0]["needs_review"] is True


def test_a_confirmed_correction_clears_the_flag():
    txns = [_txn("TACO BELL", "Other")]
    main.apply_saved_categories(
        txns, {"TACO BELL": {"category": "Dining", "source": "user_correction"}}, [])
    assert txns[0]["category"] == "Dining"
    assert txns[0]["needs_review"] is False


def test_user_rules_now_fix_existing_history():
    """They used to run only at upload, so adding a rule quietly fixed future
    statements and left everything already imported wrong — the opposite of
    what the Categorizer page promises when it says a rule would cover N
    transactions."""
    txns = [_txn("Web Branch:TFR TO SV 000000101", "Transport")]
    main.apply_saved_categories(txns, {}, [{"pattern": "TRANSFER TO", "category": "Transfers"}])
    assert txns[0]["category"] == "Transfers"
    assert txns[0]["needs_review"] is False


def test_an_exact_correction_outranks_a_rule():
    """Specific beats general: a correction the user saved for this exact
    description must not be overridden by their broader rule."""
    txns = [_txn("Web Branch:TFR TO SV 000000101", "Transport")]
    main.apply_saved_categories(
        txns,
        {"TRANSFER TO SAVINGS": {"category": "Housing", "source": "user_correction"}},
        [{"pattern": "TRANSFER TO", "category": "Transfers"}],
    )
    assert txns[0]["category"] == "Housing"


def test_an_auto_detected_card_payment_is_left_alone():
    txns = [_txn("PAYMENT - THANK YOU", "Transfers", needs_review=False)]
    txns[0]["auto_transfer"] = True
    main.apply_saved_categories(txns, {"PAYMENT - THANK YOU": provisional_entry("Dining", 0.6)}, [])
    assert txns[0]["category"] == "Transfers"


def test_a_card_payment_never_sits_in_the_review_queue():
    """Detected by rule, not guessed — there is nothing to confirm."""
    txns = [{"description": "Web Branch:UWCU VISA PAYMENT XX-0000", "amount": -2.50,
             "account_type": "bank", "category": "Subscriptions", "needs_review": True}]
    main.apply_cc_payment_rule(txns)
    assert txns[0]["needs_review"] is False


# ── The queue itself ──────────────────────────────────────────────────────────

@pytest.fixture
def queue(monkeypatch):
    def _run(txns):
        monkeypatch.setattr(main, "_load_all_transactions", lambda: txns)
        return main.get_review_queue(_="test")
    return _run


def test_occurrences_are_grouped_so_one_decision_settles_them_all(queue):
    q = queue([_txn("TACO BELL 300 MADISON", "Dining") for _ in range(3)])
    assert q["count"] == 3
    assert q["descriptions"] == 1
    assert q["pending"][0]["count"] == 3
    assert q["pending"][0]["total"] == -30.0


def test_confirmed_rows_are_not_in_the_queue(queue):
    q = queue([_txn("A", "Dining"), _txn("B", "Dining", needs_review=False)])
    assert q["descriptions"] == 1
    assert q["pending"][0]["description"] == "A"


def test_the_most_repeated_merchant_comes_first(queue):
    q = queue([_txn("ONCE", "Dining")] + [_txn("OFTEN", "Dining") for _ in range(4)])
    assert [g["description"] for g in q["pending"]] == ["OFTEN", "ONCE"]


def test_accounts_are_reported_so_a_row_can_be_found(queue):
    q = queue([_txn("X", "Dining", account="UWCU"), _txn("X", "Dining", account="Chase")])
    assert q["pending"][0]["accounts"] == ["Chase", "UWCU"]


def test_an_empty_queue_is_not_an_error(queue):
    q = queue([_txn("A", "Dining", needs_review=False)])
    assert q == {"pending": [], "count": 0, "descriptions": 0, "recent": []}


# ── The tuition symmetry ──────────────────────────────────────────────────────

def test_tuition_and_the_money_that_funds_it_are_treated_consistently():
    """The user's rule: his father's wires pay the bursar, so if tuition counts
    as an expense the wires count as income, and if tuition is ever excluded
    the wires must be excluded too.

    Encoded as a test rather than a comment so the pair cannot silently drift:
    excluding Education without revisiting this fails here.
    """
    import settle
    excluded = settle.summarize([], None) is not None  # module imports cleanly
    assert excluded

    # Education is counted as spending today...
    tuition = {"description": "ACH:UWMSNBURSAROFFC -6082659738", "amount": -9631.82,
               "category": "Education", "source": "cache"}
    wire = {"description": "Book Transfer Credit B/O: Indusind Bank Limited",
            "amount": 9770.00, "category": "Income", "source": "cache"}
    s = settle.summarize([tuition, wire], {})
    assert s["true_spending"] == 9631.82, "tuition must count as an expense"
    assert s["true_income"] == 9770.00, "...so the wire funding it must count as income"
