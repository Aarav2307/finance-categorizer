"""
Tests for merchants.py.

Every guard in the anomaly rule exists because a specific real charge forced
it, so each test is named for the charge that would otherwise be mishandled.
The amounts here are the real ones from the 890-transaction dataset.
"""

import merchants


def _txns(desc, amounts, category="Dining", start_day=1):
    return [
        {
            "description": desc,
            "amount": -abs(a),
            "date": f"{(start_day + i) % 28 + 1:02d}/15/2026",
            "category": category,
        }
        for i, a in enumerate(amounts)
    ]


def _merchant(result, fragment):
    return next(m for m in result["merchants"] if fragment in m["key"])


# ── The anomaly rule ──────────────────────────────────────────────────────────

def test_flags_a_one_off_purchase_on_a_subscription_account():
    """The real find: Apple bills $2.99 every month, then charged $39.70 once."""
    result = merchants.summarize(
        _txns("APPLE.COM", [2.99] * 10 + [39.70], category="Subscriptions")
    )
    anomalies = _merchant(result, "APPLE.COM")["anomalies"]
    assert len(anomalies) == 1
    assert anomalies[0]["amount"] == 39.70
    assert anomalies[0]["usual"] == 2.99
    assert result["anomaly_count"] == 1


def test_does_not_flag_a_merchant_that_is_inherently_variable():
    """Amazon really does range $4.98-$101.28. Its variance is its norm, so a
    big order is not a finding — flagging it would fire constantly."""
    result = merchants.summarize(
        _txns("SOMESHOP", [4.98, 8.20, 14.22, 31.64, 48.95, 101.28], category="Shopping")
    )
    assert _merchant(result, "SOMESHOP")["anomalies"] == []


def test_does_not_flag_a_small_charge_however_extreme():
    """A $4.35 vending charge against a $1.75 usual is 2.5x and statistically
    off the chart. It is also completely uninteresting, and an alert nobody
    acts on trains you to ignore the ones that matter."""
    result = merchants.summarize(_txns("CTLP CANTEEN VENDING", [1.75] * 8 + [4.35]))
    assert _merchant(result, "CANTEEN")["anomalies"] == []


def test_needs_both_the_multiplier_and_the_dollar_floor():
    """$25 over a $50 usual clears the $20 floor but is only 1.5x — a normal
    bigger-than-usual visit, not an anomaly."""
    result = merchants.summarize(_txns("BISTRO", [50.0] * 8 + [75.0]))
    assert _merchant(result, "BISTRO")["anomalies"] == []


def test_ignores_a_merchant_without_enough_history():
    """Four visits is not a habit, so there is no baseline to be unusual
    against — no matter how extreme the fourth charge looks."""
    result = merchants.summarize(_txns("NEWPLACE", [3.00, 3.00, 3.00, 500.00]))
    assert _merchant(result, "NEWPLACE")["anomalies"] == []


def test_honors_the_existing_variable_merchant_blocklist():
    """recurring.py already decided UBER is variable; merchants.py must agree
    rather than give the app two answers."""
    result = merchants.summarize(
        _txns("UBER", [8.0] * 8 + [60.0], category="Transport")
    )
    assert _merchant(result, "UBER")["anomalies"] == []


def test_identical_amounts_do_not_divide_by_zero():
    """20 of 29 real qualifying merchants have MAD = 0.00 — a vending machine
    is always exactly $2.50. A z-score would divide by zero here; this rule
    must simply return cleanly."""
    result = merchants.summarize(_txns("EXACT", [2.50] * 9))
    m = _merchant(result, "EXACT")
    assert m["anomalies"] == []
    assert m["median"] == 2.50


def test_a_refund_is_never_an_anomaly():
    txns = _txns("STORE", [10.0] * 8)
    txns.append({"description": "STORE", "amount": 250.00,
                 "date": "03/15/2026", "category": "Shopping"})
    result = merchants.summarize(txns)
    assert _merchant(result, "STORE")["anomalies"] == []


# ── Dismissals ────────────────────────────────────────────────────────────────

def test_dismissing_clears_the_count_but_keeps_the_merchant():
    txns = _txns("APPLE.COM", [2.99] * 10 + [39.70], category="Subscriptions")
    first = merchants.summarize(txns)
    key = _merchant(first, "APPLE.COM")["anomalies"][0]["key"]

    after = merchants.summarize(txns, [key])
    m = _merchant(after, "APPLE.COM")
    assert after["anomaly_count"] == 0
    assert m["anomalies"][0]["dismissed"] is True   # still shown, just not counted
    assert m["count"] == 11                          # the merchant row survives


def test_two_identical_charges_on_one_day_get_separate_keys():
    """Without an occurrence suffix, dismissing one would silently dismiss the
    other — the same bug settle.txn_key already had to solve."""
    txns = _txns("SHOP", [10.0] * 8)
    for _ in range(2):
        txns.append({"description": "SHOP", "amount": -95.00,
                     "date": "06/06/2026", "category": "Shopping"})
    result = merchants.summarize(txns)
    keys = [a["key"] for a in _merchant(result, "SHOP")["anomalies"]]
    assert len(keys) == 2 and len(set(keys)) == 2


# ── What counts as a merchant ─────────────────────────────────────────────────

def test_transfers_and_income_are_not_merchants():
    txns = (
        _txns("STORE", [10.0] * 3)
        + [{"description": "Web Branch:Zelle Someone", "amount": -50.0,
            "date": "01/15/2026", "category": "Zelle"},
           {"description": "PAYMENT - THANK YOU", "amount": -80.0,
            "date": "01/16/2026", "category": "Credit Card Bill"}]
    )
    keys = [m["key"] for m in merchants.summarize(txns)["merchants"]]
    assert len(keys) == 1 and "STORE" in keys[0]


def test_a_savings_transfer_is_excluded_even_when_miscategorized():
    """Two real 'TFR TO SV' rows are filed under Transport. Trusting the
    category alone would invent a $227 merchant out of a savings transfer."""
    txns = [{"description": "Web Branch:TFR TO SV 000000101", "amount": -125.00,
             "date": "05/15/2026", "category": "Transport"}]
    assert merchants.summarize(txns)["merchants"] == []


# ── Aggregation ───────────────────────────────────────────────────────────────

def test_reports_the_totals_a_merchant_row_shows():
    result = merchants.summarize(_txns("CAFE", [10.0, 20.0, 30.0]))
    m = _merchant(result, "CAFE")
    assert (m["total"], m["count"], m["median"], m["average"]) == (60.0, 3, 20.0, 20.0)
    assert (m["min"], m["max"]) == (10.0, 30.0)
    assert result["tracked_total"] == 60.0


def test_display_name_is_the_cleaned_name_the_rest_of_the_app_shows():
    """It used to be the raw statement line ("AplPay APPLE.COM/BILINTERNET
    CHARGE"); every other screen shows the cleaned name, so this one does too."""
    txns = (_txns("AplPay APPLE.COM/BILINTERNET CHARGE", [2.99] * 3, category="Subscriptions")
            + _txns("APPLE.COM/BILL", [2.99], category="Subscriptions"))
    m = _merchant(merchants.summarize(txns), "APPLE")
    assert m["display_name"] == "Apple"
    assert m["count"] == 4          # both descriptors grouped as one merchant


# ── Months, habits, bills ─────────────────────────────────────────────────────

def _dated(desc, dated_amounts, category="Dining"):
    return [{"description": desc, "amount": -a, "date": d, "category": category} for d, a in dated_amounts]


def test_the_months_run_from_the_first_transaction_to_this_month():
    """Every month you have, so the bars match Visits and Total beside them."""
    from datetime import date
    txns = _dated("CAFE", [("11/02/2026", 10.0), ("11/20/2026", 5.0), ("12/05/2025", 7.0), ("09/30/2025", 99.0)])
    r = merchants.summarize(txns, today=date(2026, 11, 30))
    assert r["months"][0] == "2025-09" and r["months"][-1] == "2026-11" and len(r["months"]) == 15
    m = _merchant(r, "CAFE")
    assert m["series"][0] == 99.0 and m["series"][-1] == 15.0 and sum(m["series"]) == m["total"]


def test_the_months_are_capped_at_two_years():
    from datetime import date
    r = merchants.summarize(_dated("CAFE", [("01/05/2023", 5.0), ("11/05/2026", 5.0)]), today=date(2026, 11, 30))
    assert len(r["months"]) == merchants.MAX_MONTHS and r["months"][-1] == "2026-11"


def test_rising_stopped_and_new():
    from datetime import date
    today = date(2026, 11, 30)
    rising = _dated("RISING CAFE", [(f"{mo:02d}/05/2026", 10.0) for mo in range(1, 9)] + [("11/05/2026", 90.0)])
    stopped = _dated("STOPPED CAFE", [("02/05/2026", 10.0), ("03/05/2026", 10.0), ("04/05/2026", 10.0)])
    new = _dated("NEW CAFE", [("10/05/2026", 10.0), ("11/05/2026", 10.0)])
    steady = _dated("STEADY CAFE", [(f"{mo:02d}/05/2026", 10.0) for mo in range(1, 12)])
    r = merchants.summarize(rising + stopped + new + steady, today=today)
    assert {k: _merchant(r, k)["trend"] for k in ("RISING CAFE", "STOPPED CAFE", "NEW CAFE", "STEADY CAFE")} == \
        {"RISING CAFE": "rising", "STOPPED CAFE": "stopped", "NEW CAFE": "new", "STEADY CAFE": ""}


def test_a_flat_bill_is_not_rising_with_a_short_history():
    # 5 months of a $79.99 bill used to be "rising": the 9 months before were
    # padded with $0, and so was December, which has no statement yet.
    from datetime import date
    bill = _dated("COMCAST", [(f"{mo:02d}/12/2026", 79.99) for mo in range(7, 12)], category="Utilities")
    r = merchants.summarize(bill, today=date(2026, 12, 3))
    m = _merchant(r, "COMCAST")
    assert (m["trend"], m["trend_detail"]) == ("", None) and r["trend_months"] == 5


def test_months_without_statements_dont_count_as_nothing_spent():
    from datetime import date
    # Jan-Sep, then no statement for October, Nov has one, December isn't out.
    bill = _dated("COMCAST", [(f"{mo:02d}/12/2026", 79.99) for mo in (*range(1, 10), 11)], category="Utilities")
    m = _merchant(merchants.summarize(bill, today=date(2026, 12, 3)), "COMCAST")
    assert m["trend"] == "" and m["trend_detail"] == {"recent": 79.99, "before": 79.99}


def test_a_trend_says_how_much_it_moved():
    from datetime import date
    other = _dated("GROCER", [(f"{mo:02d}/02/2026", 50.0) for mo in range(1, 12)])
    cafe = _dated("CAFE", [(f"{mo:02d}/05/2026", 20.0) for mo in range(1, 9)]
                  + [(f"{mo:02d}/05/2026", 60.0) for mo in (9, 10, 11)])
    m = _merchant(merchants.summarize(other + cafe, today=date(2026, 12, 3)), "CAFE")
    assert m["trend"] == "rising" and m["trend_detail"] == {"recent": 60.0, "before": 20.0}


def test_tuition_rent_and_insurance_are_bills_not_shops():
    txns = (_dated("UW BURSAR", [("09/05/2026", 9000.0)], category="Education")
            + _dated("LANDLORD", [("09/01/2026", 1400.0)], category="Housing")
            + _dated("STUDENT HEALTH INSURANCE", [("08/14/2026", 1572.0)], category="Health")
            + _dated("CAFE", [("09/02/2026", 5.0)]))
    r = merchants.summarize(txns)
    assert {m["key"]: m["bill"] for m in r["merchants"]} == {
        "UW BURSAR": True, "LANDLORD": True, "STUDENT HEALTH INSURANCE": True, "CAFE": False}


def test_each_merchant_lists_its_transactions_newest_first():
    m = _merchant(merchants.summarize(_dated("CAFE", [("01/05/2026", 3.0), ("03/05/2026", 4.0)])), "CAFE")
    assert [t["date"] for t in m["transactions"]] == ["03/05/2026", "01/05/2026"]
