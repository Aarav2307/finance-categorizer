"""
Tests for accuracy.py and user rules.

The suggestion engine's job is as much refusing to suggest as suggesting: a
one-click button that quietly refiles eight peer transfers as a credit-card
bill is worse than no button. Most of these tests are about what it declines.
"""

import accuracy
from categorize import match_user_rules


def _txn(desc, category, source="llm", amount=-10.0):
    return {"description": desc, "category": category, "source": source,
            "amount": amount, "date": "03/15/2026"}


def _correction(key, predicted, corrected, source="llm", origin="logged"):
    return {"key": key, "description": key, "predicted": predicted,
            "corrected": corrected, "source": source, "origin": origin}


# ── match_user_rules ──────────────────────────────────────────────────────────

def test_a_rule_matches_every_variant_of_a_descriptor():
    """The point of a rule over a cache entry: merchant_key() resolves the
    descriptor, so one pattern covers variants the raw text keys separately."""
    rules = [{"pattern": "TRANSFER TO", "category": "Transfers"}]
    for desc in ["Web Branch:TFR TO SV 000000101", "Web Branch:TFR TO CK 000000102"]:
        assert match_user_rules(desc, rules) == "Transfers"


def test_a_pattern_is_a_literal_not_a_regex():
    """Patterns come from normalised keys and are escaped, so punctuation can
    never turn into an expression."""
    rules = [{"pattern": "C++ SHOP", "category": "Shopping"}]
    assert match_user_rules("C++ SHOP DOWNTOWN", rules) == "Shopping"
    assert match_user_rules("CXX SHOP", rules) is None


def test_a_malformed_rule_is_skipped_not_raised():
    """One bad entry must not stop an upload from categorizing."""
    rules = [{"pattern": None}, {"category": "Dining"}, {},
             {"pattern": "CHIPOTLE", "category": "Dining"}]
    assert match_user_rules("CHIPOTLE 0312 MADISON", rules) == "Dining"


def test_no_rules_means_no_match():
    assert match_user_rules("ANYTHING", []) is None


# ── Suggestions it should make ────────────────────────────────────────────────

def test_suggests_a_rule_that_would_fix_repeated_mistakes():
    txns = ([_txn("Web Branch:TFR TO SV 000000101", "Transfers", "cache")] * 6
            + [_txn("Web Branch:TFR TO SV 000000101", "Transport", "llm")] * 2)
    out = accuracy.suggest_rules(
        txns, [_correction("TRANSFER TO SAVINGS", "Transport", "Transfers")], {})
    assert [s["pattern"] for s in out] == ["TRANSFER TO"]
    assert out[0]["category"] == "Transfers"
    assert out[0]["transactions"] == 8


def test_ranks_by_how_many_transactions_a_rule_would_cover():
    txns = ([_txn("TFR TO SV", "Transfers", "cache")] * 10
            + [_txn("610 State Street", "Dining", "cache")] * 2)
    out = accuracy.suggest_rules(
        txns,
        [_correction("TFR TO", "Transport", "Transfers"),
         _correction("610 STATE STREET", "Other", "Dining")],
        {},
    )
    assert [s["pattern"] for s in out] == ["TFR TO", "610 STATE"]


def test_trailing_punctuation_is_trimmed_from_the_pattern():
    """'PAYMENT - THANK YOU' should suggest 'PAYMENT', not the ragged
    'PAYMENT -'."""
    txns = [_txn("PAYMENT - THANK YOU", "Credit Card Bill", "cache")] * 3
    out = accuracy.suggest_rules(
        txns, [_correction("PAYMENT - THANK YOU", "Transfers", "Credit Card Bill")], {})
    assert out and out[0]["pattern"] == "PAYMENT"


# ── Suggestions it must refuse ────────────────────────────────────────────────

def test_never_suggests_something_the_built_in_rules_already_handle():
    txns = [_txn("TACO BELL 300 MADISON", "Dining", "cache")] * 5
    out = accuracy.suggest_rules(
        txns, [_correction("TACO BELL 300MADISON", "Shopping", "Dining")], {})
    assert out == []


def test_never_suggests_a_rule_that_would_overrule_a_settled_row():
    """The real trap: 'PAYMENT - THANK YOU' shortens to 'PAYMENT', which also
    matches 'ACH:VENMO -PAYMENT'. Those are settled as Transfers by the
    built-in Venmo rule, so the suggestion must be withheld entirely."""
    txns = ([_txn("PAYMENT - THANK YOU", "Credit Card Bill", "cache")] * 3
            + [_txn("PAYMENT SOMETHING ELSE", "Transfers", "rule")] * 8)
    out = accuracy.suggest_rules(
        txns, [_correction("PAYMENT - THANK YOU", "Transfers", "Credit Card Bill")], {})
    assert out == []


def test_an_unconfirmed_guess_does_not_veto_a_suggestion():
    """Counterpart to the test above: a row the model merely guessed is the
    thing being fixed. Treating it as a conflict would reject every useful
    rule."""
    txns = ([_txn("TFR TO SV", "Transfers", "cache")] * 5
            + [_txn("TFR TO SV", "Transport", "llm")] * 2)
    out = accuracy.suggest_rules(txns, [_correction("TFR TO", "Transport", "Transfers")], {})
    assert [s["pattern"] for s in out] == ["TFR TO"]


def test_never_suggests_a_rule_already_added_by_the_user():
    txns = [_txn("TFR TO SV", "Transfers", "cache")] * 5
    existing = [{"pattern": "TFR TO", "category": "Transfers"}]
    out = accuracy.suggest_rules(
        txns, [_correction("TFR TO", "Transport", "Transfers")], {}, existing)
    assert out == []


def test_a_one_off_correction_does_not_become_a_rule():
    """One transaction is what the cache is for; a rule has to earn its place."""
    txns = [_txn("SOME ODD MERCHANT", "Dining", "cache")]
    out = accuracy.suggest_rules(
        txns, [_correction("SOME ODD MERCHANT", "Other", "Dining")], {})
    assert out == []


# ── The reported numbers ──────────────────────────────────────────────────────

def test_redundant_calls_are_calls_minus_distinct_descriptions():
    """The model was asked about Taco Bell nine times because /categorize
    never writes an LLM result back to the cache."""
    txns = [_txn("TACO BELL 300 MADISON", "Dining")] * 9 + [_txn("CHIPOTLE", "Dining")]
    r = accuracy.redundant_llm_calls(txns)
    assert (r["calls"], r["distinct_keys"], r["redundant"]) == (10, 2, 8)
    assert r["worst"][0]["calls"] == 9


def test_only_llm_rows_count_as_llm_work():
    txns = [_txn("A", "Dining", "rule"), _txn("B", "Dining", "cache")]
    assert accuracy.redundant_llm_calls(txns)["calls"] == 0


def test_error_rate_is_per_description_not_per_transaction():
    """The categorizer gets one chance to be wrong about a description; the
    cache answers for every later occurrence. Dividing by transactions would
    mix units and understate the rate."""
    txns = [_txn("TACO BELL", "Dining")] * 10        # 10 rows, 1 description
    r = accuracy.summarize(txns, [_correction("TACO BELL", "Shopping", "Dining")], {})
    assert r["corrections"]["llm_descriptions"] == 1
    assert r["corrections"]["floor_error_rate"] == 100.0


def test_a_correction_that_changed_nothing_is_not_an_error():
    r = accuracy.summarize(
        [_txn("A", "Dining")], [_correction("A", "Dining", "Dining")], {})
    assert r["confused_pairs"] == []


def test_reconstructed_and_logged_corrections_are_counted_separately():
    corrections = [
        _correction("A", "Other", "Dining", origin="logged"),
        _correction("B", "Other", "Dining", origin="reconstructed"),
    ]
    r = accuracy.summarize([_txn("A", "Dining")], corrections, {})
    assert r["corrections"]["by_origin"] == {"logged": 1, "reconstructed": 1}
    assert r["corrections"]["total"] == 2


def test_coverage_shows_where_the_work_actually_happens():
    txns = [_txn("A", "Dining", "rule")] * 4 + [_txn("B", "Dining", "llm")]
    r = accuracy.summarize(txns, [], {})
    assert r["coverage"]["by_source"] == {"rule": 4, "llm": 1}
    assert r["coverage"]["total"] == 5


def test_no_llm_history_reports_no_rate_rather_than_dividing_by_zero():
    r = accuracy.summarize([_txn("A", "Dining", "rule")], [], {})
    assert r["corrections"]["floor_error_rate"] is None
