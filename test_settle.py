"""Unit tests for settle.py — run with: python -m pytest test_settle.py -v"""

import settle


def _z(date, amount, who):
    """A Zelle transaction with the bank's real descriptor shape."""
    return {
        "date": date, "amount": amount, "category": "Zelle",
        "description": f"Web Branch:Zelle {who} 800-533-6773",
    }


def _spend(date, amount, desc, category="Dining"):
    return {"date": date, "amount": amount, "category": category, "description": desc}


def _many(who, n, amount=-5.0, start_day=1):
    """Enough exchanges with someone to establish a habit."""
    return [_z(f"03/{start_day + i:02d}/2026", amount, who) for i in range(n)]


# ── counterparty resolution ───────────────────────────────────────────────────

def test_truncated_names_resolve_to_one_person():
    """The bank truncates differently between statements; these are one person."""
    a = settle.counterparty("Web Branch:Zelle Avery Cha 800-533-6773")
    b = settle.counterparty("Web Branch:Zelle Avery Chat 800-533-6773")
    assert a == b


def test_counterparty_strips_zelle_prefix():
    assert "Zelle" not in settle.counterparty("Web Branch:Zelle Riya Kapoor 800-533-6773")


# ── settlement vs transfer ────────────────────────────────────────────────────

def test_small_reciprocal_amounts_are_settlement():
    txns = _many("Nikhil Sharma", 8, -5.0) + [_z("03/20/2026", 12.0, "Nikhil Sharma")]
    kinds = {v["kind"] for v in settle.classify(txns).values()}
    assert kinds == {"settlement"}


def test_large_outlier_is_a_transfer_not_a_split():
    """Dev sent 18 small splits AND 11 large transfers — the same person
    does both, so this is decided per transaction."""
    txns = _many("Dev", 8, -4.0) + [_z("03/20/2026", 1250.0, "Dev")]
    c = settle.classify(txns)
    big = [v for v in c.values() if abs(v["amount"]) == 1250.0]
    assert big and big[0]["kind"] == "transfer"


def test_single_large_payment_is_not_its_own_normal():
    """With one data point the median IS that amount, so it would declare
    itself normal. A lone $701 payment must not pass as bill splitting."""
    txns = [_z("01/27/2026", -701.11, "Jordan Lee")]
    c = settle.classify(txns)
    assert list(c.values())[0]["kind"] == "transfer"


def test_high_value_splitter_keeps_its_own_scale():
    """Someone splitting $800 rent every month is settling, not transferring —
    the ceiling comes from the pair's own habit, not a fixed dollar figure."""
    txns = [_z(f"0{m}/01/2026", -800.0, "Roommate") for m in range(1, 7)]
    kinds = {v["kind"] for v in settle.classify(txns).values()}
    assert kinds == {"settlement"}


def test_user_override_beats_the_guess():
    txns = _many("Dev", 8, -4.0) + [_z("03/20/2026", 1250.0, "Dev")]
    key = settle.txn_key(txns[-1])
    c = settle.classify(txns, {key: "income"})
    assert c[key]["kind"] == "income"
    assert c[key]["auto_kind"] == "transfer"   # the guess is still visible


# ── summarize ─────────────────────────────────────────────────────────────────

def test_repayments_are_not_income():
    """The headline bug: $22,427 reported against $10,313 earned."""
    txns = [
        _spend("03/01/2026", -60.0, "CHIPOTLE"),
        {"date": "03/05/2026", "amount": 2000.0, "category": "Income", "description": "PAYCHECK"},
    ] + _many("Nikhil Sharma", 6, 15.0)
    s = settle.summarize(txns)
    assert s["true_income"] == 2000.0
    assert s["reported_income"] == 2090.0
    assert s["income_overstated_by"] == 90.0


def test_true_spending_nets_out_reimbursements():
    """A $60 dinner with three friends paying $15 back cost $15."""
    txns = [_spend("03/01/2026", -60.0, "CHIPOTLE")] + [
        _z("03/02/2026", 15.0, "Nikhil Sharma") for _ in range(3)
    ] + _many("Nikhil Sharma", 5, -4.0, start_day=10)
    s = settle.summarize(txns)
    assert s["reimbursed"] == 45.0
    # 60 gross + 20 sent out - 45 back
    assert s["true_spending"] == 35.0


def test_unclassified_transfers_count_as_neither():
    """$1,000 from a parent is not silently booked as earnings."""
    txns = _many("Dev", 6, -4.0) + [_z("03/20/2026", 1000.0, "Dev")]
    s = settle.summarize(txns)
    assert s["unclassified_in"] == 1000.0
    assert s["true_income"] == 0.0


def test_confirming_a_transfer_as_income_moves_it():
    txns = _many("Dev", 6, -4.0) + [_z("03/20/2026", 1000.0, "Dev")]
    key = settle.txn_key(txns[-1])
    s = settle.summarize(txns, {key: "income"})
    assert s["unclassified_in"] == 0.0
    assert s["true_income"] == 1000.0
    assert s["confirmed_peer_income"] == 1000.0


def test_balances_report_net_position_per_person():
    txns = _many("Nikhil Sharma", 5, -10.0) + [_z("03/20/2026", 30.0, "Nikhil Sharma")]
    s = settle.summarize(txns)
    b = next(x for x in s["balances"] if x["counterparty"] == "Nikhil Sharma")
    assert b["you_sent"] == 50.0
    assert b["they_sent"] == 30.0
    assert b["net"] == -20.0


def test_review_queue_excludes_already_decided():
    txns = _many("Dev", 6, -4.0) + [_z("03/20/2026", 1000.0, "Dev")]
    key = settle.txn_key(txns[-1])
    assert len(settle.needs_review(txns)) == 1
    assert settle.needs_review(txns, {key: "income"}) == []


# ── suggestions ───────────────────────────────────────────────────────────────

def test_suggestions_are_ranked_not_applied():
    """Offered for a human to confirm — 73% of repayments have more than one
    plausible parent, so nothing is auto-linked."""
    txns = [
        _spend("03/01/2026", -60.0, "CHIPOTLE"),
        _spend("03/01/2026", -12.0, "COFFEE"),
    ]
    inflow = _z("03/02/2026", 15.0, "Nikhil Sharma")
    cands = settle.suggest_matches(txns + [inflow], inflow)
    # only the $60 expense can cover a $15 share
    assert [c["description"] for c in cands] == ["CHIPOTLE"]
    assert cands[0]["days_before"] == 1


def test_suggestions_ignore_expenses_after_the_repayment():
    txns = [_spend("03/05/2026", -60.0, "LATER DINNER")]
    inflow = _z("03/02/2026", 15.0, "Nikhil Sharma")
    assert settle.suggest_matches(txns + [inflow], inflow) == []


# ── contribution: the one rule every view sums ────────────────────────────────

def _sum_contributions(txns):
    spend = income = 0.0
    for t in txns:
        s, i = settle.contribution(t)
        spend += s
        income += i
    return round(spend, 2), round(income, 2)


def test_contributions_reproduce_summarize_exactly():
    """Every view (dashboard, statement, year, filtered table) sums
    contribution(); summarize() is the reference. They must never disagree."""
    big = _z("03/20/2026", 1000.0, "Dev")
    overridden = _z("03/25/2026", 800.0, "Dev")
    txns = (
        [_spend("03/01/2026", -60.0, "CHIPOTLE"),
         _spend("03/03/2026", 25.0, "AMAZON REFUND", category="Shopping"),
         {"date": "03/05/2026", "amount": 2000.0, "category": "Income", "description": "PAYCHECK"},
         {"date": "03/06/2026", "amount": -500.0, "category": "Credit Card Bill", "description": "AMEX EPAYMENT"},
         {"date": "03/06/2026", "amount": 500.0, "category": "Transfers", "description": "PAYMENT THANK YOU"},
         _z("03/02/2026", 15.0, "Nikhil Sharma"),
         big, overridden]
        + _many("Nikhil Sharma", 5, -4.0, start_day=10)
        + _many("Dev", 6, -4.0)
    )
    overrides = {settle.txn_key(overridden): "income"}
    settle.annotate(txns, overrides)
    s = settle.summarize(txns, overrides)
    assert _sum_contributions(txns) == (s["true_spending"], s["true_income"])


def test_annotate_classifies_a_subset_against_the_whole_history():
    """A statement holding one big transfer and nothing else from that person
    must still see it as a transfer: the pair's habit lives in other months."""
    history = _many("Dev", 6, -4.0) + [_z("04/20/2026", 1000.0, "Dev")]
    one_month = [dict(history[-1])]
    settle.annotate(one_month, universe=history)
    assert one_month[0]["settle_kind"] == "transfer"
    assert settle.contribution(one_month[0]) == (0.0, 0.0)


def test_annotate_leaves_no_kind_on_non_peer_rows():
    row = _spend("03/01/2026", -60.0, "CHIPOTLE")
    row["settle_kind"] = "settlement"          # e.g. re-categorized away from Zelle
    settle.annotate([row])
    assert "settle_kind" not in row


# ── Refunds ───────────────────────────────────────────────────────────────────

def test_a_refund_reduces_spending_instead_of_counting_as_income():
    """A $187.78 Newegg order returned in full cost nothing and earned nothing.
    Filed as Income, the refund inflated both totals by $187.78."""
    txns = [
        _spend("10/08/2026", -187.78, "NEWEGG INC. 800-390-1119 CA", category="Shopping"),
        _spend("10/22/2026", 187.78, "NEWEGG INC. DIAMOND BAR CA CREDIT", category="Shopping"),
        _spend("10/10/2026", -10.60, "CHIPOTLE 0312 MADISON WI"),
        {"date": "10/15/2026", "amount": 500.0, "category": "Income", "description": "PAYROLL"},
    ]
    s = settle.summarize(txns)
    assert s["true_spending"] == 10.60
    assert s["true_income"] == 500.0
    assert s["refunded"] == 187.78
    assert settle.contribution(txns[1]) == (-187.78, 0.0)
    assert _sum_contributions(txns) == (s["true_spending"], s["true_income"])


def test_only_income_rows_count_as_earnings():
    assert settle.is_refund({"amount": 15.0, "category": "Other"})
    assert not settle.is_refund({"amount": 15.0, "category": "Income"})
    assert not settle.is_refund({"amount": 15.0, "category": "Transfers"})
    assert not settle.is_refund({"amount": 15.0, "category": "Zelle"})
    assert not settle.is_refund({"amount": -15.0, "category": "Shopping"})


def test_venmo_is_spending_and_a_cashout_nets_against_it():
    """Venmo pays a person; filed as Transfers it vanished from spending."""
    from categorize import match_rules
    out = {"date": "04/20/2026", "amount": -13.0, "description": "ACH:VENMO -PAYMENT",
           "category": match_rules("ACH:VENMO -PAYMENT")}
    card = {"date": "09/28/2026", "amount": -6.18, "description": "VENMO *Jordan Lee Visa Direct NY",
            "category": match_rules("VENMO *Jordan Lee Visa Direct NY")}
    back = {"date": "02/20/2026", "amount": 8.05, "description": "ACH:VENMO -CASHOUT",
            "category": match_rules("ACH:VENMO -CASHOUT")}
    s = settle.summarize([out, card, back])
    assert s["true_spending"] == 11.13
    assert s["true_income"] == 0.0
