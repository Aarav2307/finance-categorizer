"""Unit tests for recurring.py — run with: python -m pytest test_recurring.py -v"""

import pytest
from datetime import date
from recurring import normalize_merchant, detect_recurring, _split_amount_tiers


# ── normalize_merchant ────────────────────────────────────────────────────────

def test_aplpay_prefix_stripped():
    result = normalize_merchant("AplPay APPLE.COM/BILL")
    assert "APLPAY" not in result

def test_apple_slash_variants_same_key():
    # Both AMEX forms of the Apple subscription must collapse to the same key
    k1 = normalize_merchant("AplPay APPLE.COM/BILL")
    k2 = normalize_merchant("AplPay APPLE.COM/BILINTERNET CHARGE")
    assert k1 == k2, f"Expected same key, got {k1!r} and {k2!r}"
    assert k1 == "APPLE.COM"

def test_openai_chatgpt_with_trailing_id():
    # Asterisk replaced by space; 6-digit ID stripped
    assert normalize_merchant("OPENAI *CHATGPT 882736") == "OPENAI CHATGPT"

def test_openai_chatgpt_no_id():
    # Asterisk replaced by space; no ID to strip
    assert normalize_merchant("OPENAI *CHATGPT") == "OPENAI CHATGPT"

def test_sq_blue_bottle():
    # SQ * is a Square payment-processor prefix — strip it
    assert normalize_merchant("SQ *BLUE BOTTLE COFF") == "BLUE BOTTLE COFF"

def test_tst_prefix_stripped():
    assert normalize_merchant("TST* CHIPOTLE") == "CHIPOTLE"

def test_paypal_prefix_stripped():
    assert normalize_merchant("PAYPAL *VENMO") == "VENMO"

def test_pp_asterisk_stripped():
    assert normalize_merchant("PP*GAME PURCHASE") == "GAME PURCHASE"

def test_store_number_stripped():
    assert normalize_merchant("STARBUCKS #1234") == "STARBUCKS"

def test_trailing_long_id_stripped():
    assert normalize_merchant("LYFT 8834720") == "LYFT"

def test_corp_suffix_stripped():
    assert normalize_merchant("NETFLIX INC") == "NETFLIX"

def test_plain_merchant_unchanged():
    assert normalize_merchant("SPOTIFY") == "SPOTIFY"

def test_aplpay_normalises_to_same_as_plain():
    # An AplPay prefix on the same merchant shouldn't create a different group
    assert normalize_merchant("AplPay SPOTIFY") == normalize_merchant("SPOTIFY")


# ── detect_recurring — interval detection ────────────────────────────────────

def _t(desc, amount, date_str):
    return {"description": desc, "amount": amount, "date": date_str}

def test_monthly_detection_clean():
    txns = [
        _t("NETFLIX", -15.99, "01/01/2025"),
        _t("NETFLIX", -15.99, "02/01/2025"),
        _t("NETFLIX", -15.99, "03/01/2025"),
    ]
    patterns = detect_recurring(txns, reference_date=date(2025, 3, 1))
    assert any(p["frequency"] == "monthly" and p["merchant_key"] == "NETFLIX" for p in patterns)

def test_monthly_detection_variable_billing_days():
    # Subscription processed on the 1st, 3rd, and 1st across three months
    # Intervals: 33, 29 — average 31, clearly monthly
    txns = [
        _t("SPOTIFY", -9.99, "01/01/2025"),
        _t("SPOTIFY", -9.99, "02/03/2025"),  # 33 days later
        _t("SPOTIFY", -9.99, "03/04/2025"),  # 29 days later
    ]
    patterns = detect_recurring(txns, reference_date=date(2025, 3, 4))
    monthly = [p for p in patterns if p["frequency"] == "monthly" and "SPOTIFY" in p["merchant_key"]]
    assert monthly, "SPOTIFY with 31-day average should be classified as monthly"

def test_monthly_at_lower_boundary():
    # 21-day intervals — should now pass with the widened 20–40 window
    txns = [
        _t("HULU", -7.99, "01/01/2025"),
        _t("HULU", -7.99, "01/22/2025"),  # 21 days
        _t("HULU", -7.99, "02/12/2025"),  # 21 days
    ]
    patterns = detect_recurring(txns, reference_date=date(2025, 2, 12))
    assert any(p["frequency"] == "monthly" for p in patterns)

def test_weekly_detection():
    txns = [
        _t("GYM PARKING", -5.00, "01/01/2025"),
        _t("GYM PARKING", -5.00, "01/08/2025"),  # 7 days
        _t("GYM PARKING", -5.00, "01/15/2025"),  # 7 days
    ]
    patterns = detect_recurring(txns, reference_date=date(2025, 1, 15))
    assert any(p["frequency"] == "weekly" for p in patterns)

def test_annual_detection():
    txns = [
        _t("AMAZON PRIME", -139.00, "03/15/2024"),
        _t("AMAZON PRIME", -139.00, "03/20/2025"),  # 370 days — within 350–380
    ]
    patterns = detect_recurring(txns, reference_date=date(2025, 3, 20))
    assert any(p["frequency"] == "annual" for p in patterns)

def test_amazon_marketplace_blocked():
    # Regular Amazon purchases should never appear as recurring
    txns = [_t("AMZN MKTP US", -23.50, f"0{i}/15/2025") for i in range(1, 4)]
    patterns = detect_recurring(txns, reference_date=date(2025, 3, 15))
    assert not any("AMZN" in p["merchant_key"] or "AMAZON" in p["merchant_key"] for p in patterns)

def test_raising_canes_blocked():
    txns = [_t("RAISING CANES", -12.50, f"0{i}/10/2025") for i in range(1, 4)]
    patterns = detect_recurring(txns, reference_date=date(2025, 3, 10))
    assert not any("RAISING CANE" in p["merchant_key"] for p in patterns)


# ── detect_recurring — frequent tier ─────────────────────────────────────────

def test_frequent_detection():
    # Near-daily occurrences: avg ~2 days — not in any interval window → frequent
    txns = [
        _t("CANTEEN VENDING", -2.50, "01/01/2025"),
        _t("CANTEEN VENDING", -1.75, "01/02/2025"),  # 1 day
        _t("CANTEEN VENDING", -2.50, "01/04/2025"),  # 2 days
        _t("CANTEEN VENDING", -3.00, "01/05/2025"),  # 1 day
        _t("CANTEEN VENDING", -2.75, "01/07/2025"),  # 2 days
    ]
    # avg interval = 1.5 days — outside weekly (5–9), monthly (20–40), annual
    patterns = detect_recurring(txns, reference_date=date(2025, 1, 31))
    freq = [p for p in patterns if p["frequency"] == "frequent"]
    assert len(freq) == 1
    assert "CANTEEN VENDING" in freq[0]["merchant_key"]

def test_frequent_requires_5_occurrences():
    # Only 4 occurrences — should NOT appear as frequent
    txns = [
        _t("VENDING A", -1.50, "01/01/2025"),
        _t("VENDING A", -1.50, "01/02/2025"),
        _t("VENDING A", -1.50, "01/03/2025"),
        _t("VENDING A", -1.50, "01/04/2025"),
    ]
    patterns = detect_recurring(txns, reference_date=date(2025, 1, 31))
    assert not any(p["frequency"] == "frequent" for p in patterns)

def test_frequent_excluded_from_fixed_monthly():
    # A frequent merchant should not have frequency=='monthly'
    txns = [
        _t("COFFEE CART", -3.00, "01/01/2025"),
        _t("COFFEE CART", -3.00, "01/02/2025"),
        _t("COFFEE CART", -3.00, "01/03/2025"),
        _t("COFFEE CART", -3.00, "01/04/2025"),
        _t("COFFEE CART", -3.00, "01/05/2025"),
    ]
    patterns = detect_recurring(txns, reference_date=date(2025, 1, 31))
    # None of the frequent patterns should have frequency=='monthly'
    assert not any(
        p["merchant_key"] == "COFFEE CART" and p["frequency"] == "monthly"
        for p in patterns
    )


# ── _split_amount_tiers ───────────────────────────────────────────────────────

def _e(amount):
    """Minimal entry dict for tier-splitting tests."""
    return {"description": "X", "amount": amount, "date": None}

def test_single_tier_all_same():
    entries = [_e(-9.99)] * 4
    tiers = _split_amount_tiers(entries)
    assert len(tiers) == 1
    assert len(tiers[0]) == 4

def test_single_tier_similar_amounts():
    # 9.99, 10.49, 10.99 — all within 25% of each other → one tier
    entries = [_e(-9.99), _e(-10.49), _e(-10.99)]
    tiers = _split_amount_tiers(entries)
    assert len(tiers) == 1

def test_two_tiers_distinct():
    # 2.99 × 4 and 39.70 × 1 — differ by >25% → two tiers
    entries = [_e(-2.99)] * 4 + [_e(-39.70)]
    tiers = _split_amount_tiers(entries)
    assert len(tiers) == 2
    amounts_by_tier = [sorted(abs(e["amount"]) for e in t) for t in tiers]
    assert amounts_by_tier[0] == [2.99, 2.99, 2.99, 2.99]
    assert amounts_by_tier[1] == [39.70]

def test_three_tiers():
    entries = [_e(-2.99)] * 2 + [_e(-9.99)] * 2 + [_e(-99.99)] * 2
    tiers = _split_amount_tiers(entries)
    assert len(tiers) == 3

def test_empty_entries():
    assert _split_amount_tiers([]) == []

def test_single_entry():
    entries = [_e(-5.00)]
    tiers = _split_amount_tiers(entries)
    assert len(tiers) == 1
    assert len(tiers[0]) == 1


# ── detect_recurring — amount-tier splitting integrated ──────────────────────

def test_tier_split_only_one_qualifies_no_label():
    # $2.99 × 4 (monthly) + $39.70 × 1 (insufficient occurrences)
    # Only the $2.99 tier qualifies → no amount label appended to display_name
    txns = [
        _t("APPLE.COM", -2.99, "10/10/2025"),
        _t("APPLE.COM", -2.99, "11/10/2025"),
        _t("APPLE.COM", -2.99, "12/10/2025"),
        _t("APPLE.COM", -2.99, "01/10/2026"),
        _t("APPLE.COM", -39.70, "09/29/2025"),
    ]
    patterns = detect_recurring(txns, reference_date=date(2026, 1, 10))
    assert len(patterns) == 1
    assert abs(patterns[0]["typical_amount"]) == pytest.approx(2.99)
    assert patterns[0]["frequency"] == "monthly"
    assert "(" not in patterns[0]["display_name"], "no amount label when only one tier qualifies"

def test_tier_split_both_qualify_get_labels():
    # $9.99 × 3 monthly + $29.99 × 3 monthly → 2 patterns, each with amount label
    txns = [
        _t("SERVICE", -9.99, "01/01/2025"),
        _t("SERVICE", -9.99, "02/01/2025"),
        _t("SERVICE", -9.99, "03/01/2025"),
        _t("SERVICE", -29.99, "01/15/2025"),
        _t("SERVICE", -29.99, "02/15/2025"),
        _t("SERVICE", -29.99, "03/15/2025"),
    ]
    patterns = detect_recurring(txns, reference_date=date(2025, 3, 15))
    assert len(patterns) == 2
    names = {p["display_name"] for p in patterns}
    assert any("9.99" in n for n in names)
    assert any("29.99" in n for n in names)
    # Both should still be identified as monthly
    assert all(p["frequency"] == "monthly" for p in patterns)

def test_tier_split_merchant_key_unchanged():
    # merchant_key must remain the same for both tiers (cache lookup uses it)
    txns = [
        _t("SERVICE", -9.99, "01/01/2025"),
        _t("SERVICE", -9.99, "02/01/2025"),
        _t("SERVICE", -9.99, "03/01/2025"),
        _t("SERVICE", -29.99, "01/15/2025"),
        _t("SERVICE", -29.99, "02/15/2025"),
        _t("SERVICE", -29.99, "03/15/2025"),
    ]
    patterns = detect_recurring(txns, reference_date=date(2025, 3, 15))
    assert all(p["merchant_key"] == "SERVICE" for p in patterns)

def test_tier_split_occurrence_counts_independent():
    # Each tier's occurrence count should reflect only its own transactions
    txns = [
        _t("SVC", -9.99, "01/01/2025"),
        _t("SVC", -9.99, "02/01/2025"),
        _t("SVC", -9.99, "03/01/2025"),
        _t("SVC", -29.99, "01/15/2025"),
        _t("SVC", -29.99, "02/15/2025"),
        _t("SVC", -29.99, "03/15/2025"),
    ]
    patterns = detect_recurring(txns, reference_date=date(2025, 3, 15))
    assert len(patterns) == 2
    assert all(p["occurrences"] == 3 for p in patterns)


# ── Lapse detection ───────────────────────────────────────────────────────────
# Before this existed, next_expected was rolled forward in a while-loop until it
# landed in the future, so a cancelled subscription was advertised on the
# dashboard as an upcoming charge indefinitely. Shipped data had OpenAI last
# charged 2026-01-08 showing as "due 2026-09-13".

def _monthly(desc, amount, months, day=15, year=2025):
    return [_t(desc, amount, f"{m:02d}/{day:02d}/{year}") for m in months]


def test_lapsed_subscription_is_flagged_and_predicts_nothing():
    txns = _monthly("NETFLIX.COM", -15.49, [9, 10, 11, 12])
    txns.append(_t("NETFLIX.COM", -15.49, "01/15/2026"))
    # Seven months after the last charge
    patterns = detect_recurring(txns, reference_date=date(2026, 8, 16))
    assert len(patterns) == 1
    p = patterns[0]
    assert p["status"] == "lapsed"
    assert p["next_expected"] is None, "a lapsed sub must never predict a charge"
    assert p["days_since_last"] == 213


def test_active_subscription_still_predicts_next_charge():
    txns = _monthly("NETFLIX.COM", -15.49, [4, 5, 6], year=2026)
    patterns = detect_recurring(txns, reference_date=date(2026, 6, 20))
    assert len(patterns) == 1
    p = patterns[0]
    assert p["status"] == "active"
    assert p["next_expected"] == "2026-07-15"


def test_next_expected_is_never_rolled_into_the_future():
    """The regression this whole feature exists for."""
    txns = _monthly("OPENAI CHATGPT", -22.06, [10, 11, 12])
    txns.append(_t("OPENAI CHATGPT", -22.06, "01/08/2026"))
    patterns = detect_recurring(txns, reference_date=date(2026, 8, 16))
    assert patterns[0]["next_expected"] is None


# ── Price-change detection ────────────────────────────────────────────────────
# _split_amount_tiers sorts by amount, discarding chronology, so a price rise
# used to surface as two concurrent live subscriptions.

def test_price_increase_is_one_subscription_not_two():
    txns  = _monthly("SPOTIFY USA", -9.99,  [9, 10, 11, 12])
    txns += _monthly("SPOTIFY USA", -12.99, [1, 2, 3, 4], year=2026)
    patterns = detect_recurring(txns, reference_date=date(2026, 4, 20))

    assert len(patterns) == 1, "a price rise is one subscription, not two"
    p = patterns[0]
    assert p["occurrences"] == 8
    # typical_amount must be the CURRENT price, not a blend that was never charged
    assert p["typical_amount"] == -12.99

    change = p["price_change"]
    assert change["from"] == -9.99
    assert change["to"] == -12.99
    assert change["changed_on"] == "2026-01-15"
    assert change["pct"] == pytest.approx(30.0)
    assert change["annual_delta"] == pytest.approx(36.0)


def test_stable_price_reports_no_change():
    txns = _monthly("NETFLIX", -15.99, [1, 2, 3], year=2026)
    p = detect_recurring(txns, reference_date=date(2026, 3, 20))[0]
    assert p["price_change"] is None
    assert len(p["price_history"]) == 1


def test_concurrent_price_points_stay_separate_products():
    """Apple charges $2.99 and $39.70 in the same months — two real products,
    not a price change. Temporal overlap is the discriminator."""
    txns = []
    for m in range(3, 9):
        txns.append(_t("APPLE.COM/BILL", -2.99,  f"{m:02d}/10/2026"))
        txns.append(_t("APPLE.COM/BILL", -39.70, f"{m:02d}/12/2026"))
    patterns = detect_recurring(txns, reference_date=date(2026, 8, 16))
    assert len(patterns) == 2
    assert all(p["price_change"] is None for p in patterns)


def test_one_off_charge_before_a_series_is_not_a_price_change():
    """A single stray charge preceding a series is a one-off, not a price the
    user was ever on — a price epoch needs at least two charges."""
    txns = [_t("APPLE.COM", -39.70, "09/29/2025")]
    txns += _monthly("APPLE.COM", -2.99, [10, 11, 12], day=10)
    txns.append(_t("APPLE.COM", -2.99, "01/10/2026"))
    patterns = detect_recurring(txns, reference_date=date(2026, 1, 10))
    assert len(patterns) == 1
    assert patterns[0]["typical_amount"] == pytest.approx(-2.99)
    assert patterns[0]["price_change"] is None


# ── False-positive floor ──────────────────────────────────────────────────────

def test_two_occurrences_is_not_a_monthly_bill():
    """Two clinic visits 28 days apart used to become a 'monthly fixed bill'."""
    txns = [
        _t("MADISON CLINIC", -43.10, "06/01/2026"),
        _t("MADISON CLINIC", -41.00, "06/29/2026"),
    ]
    assert detect_recurring(txns, reference_date=date(2026, 8, 16)) == []


def test_three_occurrences_does_qualify():
    txns = _monthly("COMCAST", -79.99, [4, 5, 6], year=2026)
    patterns = detect_recurring(txns, reference_date=date(2026, 6, 20))
    assert len(patterns) == 1
    assert patterns[0]["frequency"] == "monthly"


def test_annual_still_qualifies_on_two_occurrences():
    """Two charges a year apart is already strong evidence; demanding three
    would require three years of statements."""
    txns = [
        _t("AMAZON PRIME", -139.00, "05/12/2025"),
        _t("AMAZON PRIME", -139.00, "05/12/2026"),
    ]
    patterns = detect_recurring(txns, reference_date=date(2026, 6, 1))
    assert len(patterns) == 1
    assert patterns[0]["frequency"] == "annual"


def test_subscription_survives_a_skipped_period():
    """Hulu ran monthly, paused three months, resumed — gaps [30,31,95,28].
    Requiring every gap to conform would discard a real subscription."""
    txns = [
        _t("HULU", -2.19, "09/17/2025"), _t("HULU", -2.19, "10/17/2025"),
        _t("HULU", -2.19, "11/17/2025"), _t("HULU", -2.19, "02/20/2026"),
        _t("HULU", -2.19, "03/20/2026"),
    ]
    patterns = detect_recurring(txns, reference_date=date(2026, 4, 1))
    assert len(patterns) == 1
    assert patterns[0]["frequency"] == "monthly"


# ── Descriptor formats that were splitting one merchant into several ──────────

def test_chase_card_purchase_prefix_does_not_eat_the_merchant():
    """Chase writes the posting date inline: 'Card Purchase 11/14 Pinkus
    Market'. The slash rule used to cut there, collapsing unrelated rows into
    date buckets like 'CARD PURCHASE 11' — a restaurant, a vending machine and
    a grocery filed as one merchant."""
    k = normalize_merchant("Card Purchase 11/14 Pinkus Market Madison WI Card 1234")
    assert "PINKUS MARKET" in k
    assert not k.startswith("CARD PURCHASE")


def test_the_same_chase_merchant_on_different_days_is_one_merchant():
    a = normalize_merchant("Card Purchase 11/14 Pinkus Market Madison WI Card 1234")
    b = normalize_merchant("Card Purchase 10/30 Pinkus Market Madison WI Card 1234")
    assert a == b


def test_ach_descriptors_do_not_keep_a_leading_colon():
    assert not normalize_merchant("ACH:UWMSNBURSAROFFC -6082659738").startswith(":")


def test_tuition_paid_under_two_descriptors_is_one_merchant():
    """$48,297 of tuition was split across two identities: one statement writes
    '-6082659738', another '6082659738 0001234567 Web ID: Msne000000'."""
    a = normalize_merchant("ACH:UWMSNBURSAROFFC -6082659738")
    b = normalize_merchant("Uwmsnbursaroffc 6082659738 0001234567 Web ID: Msne000000")
    assert a == b == "UWMSNBURSAROFFC"


def test_apple_slash_variants_still_collapse():
    """Guard on the fix: the slash rule must still run after the new prefix
    rules, or APPLE.COM/BILL and APPLE.COM/BILINTERNET CHARGE split apart."""
    assert (normalize_merchant("AplPay APPLE.COM/BILL")
            == normalize_merchant("AplPay APPLE.COM/BILINTERNET CHARGE")
            == "APPLE.COM")


# ── Tuition is not a subscription ─────────────────────────────────────────────

def test_tuition_does_not_become_a_monthly_subscription():
    """Six real bursar payments fell 39, 21, 112 and 17 days apart — a median
    of 30, which the engine read as "monthly $9,631.82" and then reported as
    having stopped. It is not monthly, that is not a recurring monthly cost,
    and it did not stop; it is between terms."""
    from datetime import date
    txns = [
        {"description": "ACH:UWMSNBURSAROFFC -6082659738", "amount": -9558.49,
         "date": "09/05/2025", "category": "Education"},
        {"description": "ACH:UWMSNBURSAROFFC -6082659738", "amount": -9558.49,
         "date": "10/14/2025", "category": "Education"},
        {"description": "ACH:UWMSNBURSAROFFC -6082659738", "amount": -9779.40,
         "date": "11/04/2025", "category": "Education"},
        {"description": "ACH:UWMSNBURSAROFFC -6082659738", "amount": -9631.82,
         "date": "02/24/2026", "category": "Education"},
        {"description": "ACH:UWMSNBURSAROFFC -6082659738", "amount": -9631.82,
         "date": "03/13/2026", "category": "Education"},
    ]
    assert detect_recurring(txns, reference_date=date(2026, 8, 17)) == []


def test_the_term_is_matched_mid_descriptor():
    """Banks bury it: the normalised key is 'UWMSNBURSAROFFC', so a
    start-of-string match would never reach it."""
    from recurring import _is_blocked
    assert _is_blocked("UWMSNBURSAROFFC")
    assert _is_blocked(normalize_merchant("ACH:UWMSNBURSAROFFC -6082659738"))


def test_a_paused_subscription_is_still_kept():
    """The guard on the fix. Hulu ran monthly, paused, and resumed — its worst
    gap is 3.1x its median where tuition's is 3.7x, so no statistical rule
    could separate them. Blocking by name must not cost us Hulu."""
    from datetime import date
    txns = [
        {"description": "HLU*HULUPLUS HULU.COM/BILL", "amount": -2.19,
         "date": d, "category": "Subscriptions"}
        for d in ["09/12/2025", "10/12/2025", "11/12/2025", "01/15/2026", "02/15/2026"]
    ]
    patterns = detect_recurring(txns, reference_date=date(2026, 3, 1))
    assert [p["frequency"] for p in patterns] == ["monthly"]


# ── enrich_with_recurring (the badge on each row) ─────────────────────────────

def test_enrich_tags_every_row_of_a_detected_pattern():
    """Patterns are keyed by clean.merchant_key; the tagging pass once looked
    rows up with a different normaliser, so no row ever carried a badge even
    though the pattern was detected. Descriptor variants must all be tagged."""
    import main
    txns = [
        {"description": desc, "amount": -15.49, "date": d, "category": "Subscriptions"}
        for desc, d in [
            ("NETFLIX.COM",                "01/05/2026"),
            ("NETFLIX.COM 866-579-7172 CA", "02/05/2026"),
            ("NETFLIX.COM",                "03/05/2026"),
            ("NETFLIX.COM 866-579-7172 CA", "04/05/2026"),
        ]
    ]
    tagged, patterns = main.enrich_with_recurring(txns, date(2026, 4, 20))
    assert patterns, "the pattern itself should be detected"
    assert all(t.get("recurring_frequency") == "monthly" for t in tagged), \
        [t.get("recurring_frequency") for t in tagged]
