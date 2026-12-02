"""
Settle Up — peer-transfer accounting.

The problem
-----------
A third of this user's transactions are Zelle (238 of 749), and the app booked
every inflow as income. That overstates earnings 2.17x: $22,427 reported
against $10,313 actually earned. Money a friend sends you for their half of
dinner is not income, and the $5 you send them is not really spending either —
it is the same dinner, settling.

No mainstream tool gets this right. Mint, Monarch and Copilot all book the
inflow as income and the dinner at full price. Splitwise knows the splits but
nothing about your bank. Joining the two is the point of this module.

What this does NOT do, and why
------------------------------
The obvious design is to link each repayment to the expense it repays. Measured
against real data, that does not survive contact: 87% of small inflows have a
plausible parent expense within two days, but 73% of those have more than one
candidate. Auto-linking would be guessing, dressed up as precision — the exact
failure this codebase has been punished for elsewhere. So matching is offered
as a ranked *suggestion* for a human to confirm, never applied automatically.

What it does instead is classify the flow, which the data does support:

  settlement — small, reciprocal amounts, in the range this pair habitually
               exchanges. Bill splitting. Inflows reduce spending rather than
               adding to income.
  transfer   — an amount far outside the pair's normal range. Dev sent 18
               small splits totalling $150 AND 11 transfers totalling $7,600;
               the same counterparty does both, so this is decided per
               transaction, never per person.

A `transfer` is never silently booked as income or spending. It is surfaced for
the user to label, because only they know whether $1,000 from a parent is a
gift, a loan, or wages.
"""

import re
import statistics
from typing import Iterable, Optional

from clean import clean_description

# An amount this far above the pair's usual exchange is not a bill split.
_TRANSFER_MULTIPLE = 4.0
# ...but never flag something trivially small, however lopsided the ratio.
_TRANSFER_FLOOR = 150.0
# Below this many exchanges there is no "usual" to compare against. Without
# this guard a lone $701 payment sets its own median and declares itself
# normal — which is precisely how $2,500 of one-off transfers were being
# waved through as bill splitting.
_MIN_SAMPLE = 5

_ZELLE_PREFIX_RE = re.compile(r'^zelle\s*[—-]\s*', re.I)


def counterparty(description: str) -> str:
    """
    Who the transfer was with.

    Reuses clean_description, which already resolves truncated Zelle names
    against zelle_names.json and a known-contacts list — "Avery Cha" and
    "Avery Chat" are the same person. Falls back to the raw description so an
    unrecognised counterparty still groups with itself.
    """
    name = clean_description(description or '')
    name = _ZELLE_PREFIX_RE.sub('', name).strip()
    return name or (description or '').strip()


def _peer_rows(transactions: Iterable[dict]) -> list[dict]:
    return [t for t in transactions if t.get('category') == 'Zelle']


def settlement_ceiling(amounts: list[float]) -> float:
    """
    The largest amount that still reads as bill splitting for this pair.

    Derived from the pair's own habit rather than a fixed dollar figure, so it
    adapts: someone splitting $5 lunches and someone splitting $800 rent are
    both handled without tuning. The floor stops a pair whose median is $4 from
    treating a $30 dinner as a mysterious transfer.
    """
    if len(amounts) < _MIN_SAMPLE:
        return _TRANSFER_FLOOR
    med = statistics.median(sorted(abs(a) for a in amounts))
    return max(_TRANSFER_FLOOR, med * _TRANSFER_MULTIPLE)


def classify(transactions: list[dict], overrides: Optional[dict] = None) -> dict[str, dict]:
    """
    Classify every peer transaction as 'settlement' or 'transfer'.

    Returns {txn_key: {'kind', 'counterparty', 'amount', 'date', 'description'}}.
    `overrides` maps a txn_key to a kind the user has set by hand and always
    wins — the machine's guess is a starting point, not a verdict.
    """
    overrides = overrides or {}
    pairs = keyed(transactions)

    # Each pair's ceiling is derived from everything they have exchanged.
    by_person: dict[str, list[float]] = {}
    for _, t in pairs:
        by_person.setdefault(counterparty(t.get('description', '')), []).append(t.get('amount', 0))
    ceilings = {p: settlement_ceiling(a) for p, a in by_person.items()}

    out: dict[str, dict] = {}
    for key, t in pairs:
        person = counterparty(t.get('description', ''))
        kind = 'settlement' if abs(t.get('amount', 0)) <= ceilings[person] else 'transfer'
        out[key] = {
            'kind':         overrides.get(key, kind),
            'counterparty': person,
            'amount':       round(float(t.get('amount', 0)), 2),
            'date':         t.get('date'),
            'description':  t.get('description', ''),
            'auto_kind':    kind,
        }
    return out


def txn_key(t: dict, occurrence: int = 0) -> str:
    """
    Stable identity for a peer transaction.

    `occurrence` disambiguates genuine repeats: the same person really can send
    the same amount twice on one day, and April's statement contains two $1,250
    transfers on 04/10. Without it those collapse into a single entry and one
    of them silently disappears from the totals.
    """
    base = f"{t.get('date')}|{round(float(t.get('amount', 0)), 2)}|{counterparty(t.get('description',''))}"
    return base if occurrence == 0 else f"{base}#{occurrence}"


def keyed(transactions: Iterable[dict]) -> list[tuple[str, dict]]:
    """Pair every peer transaction with its unique key, numbering repeats."""
    seen: dict[str, int] = {}
    out: list[tuple[str, dict]] = []
    for t in _peer_rows(transactions):
        base = txn_key(t)
        n = seen.get(base, 0)
        seen[base] = n + 1
        out.append((txn_key(t, n), t))
    return out


def summarize(transactions: list[dict], overrides: Optional[dict] = None) -> dict:
    """
    Restate spending and income with peer flow accounted for.

    true_spending  gross spending, less settlement money that came back
    true_income    income with peer transfers removed entirely
    unclassified   large transfers awaiting a decision from the user; counted
                   in neither total, because guessing is what got us here
    balances       net position per person — the "who owes whom" view
    """
    classified = classify(transactions, overrides)

    EXCLUDED = {'Transfers', 'Credit Card Bill'}
    gross_spend = sum(
        abs(t['amount']) for t in transactions
        if t.get('amount', 0) < 0 and t.get('category') not in EXCLUDED and t.get('category') != 'Zelle'
    )
    reported_income = sum(
        t['amount'] for t in transactions
        if t.get('amount', 0) > 0 and t.get('category') not in EXCLUDED
    )
    earned_income = sum(
        t['amount'] for t in transactions
        if t.get('amount', 0) > 0 and t.get('category') == 'Income'
    )
    # Money back in a spending category is a refund: it undoes a purchase, so
    # it reduces spending rather than posing as earnings (see is_refund).
    refunded = sum(t['amount'] for t in transactions if is_refund(t))
    gross_spend -= refunded

    settle_in = settle_out = unclassified_in = unclassified_out = 0.0
    confirmed_income = 0.0
    balances: dict[str, dict] = {}

    for info in classified.values():
        amt, person, kind = info['amount'], info['counterparty'], info['kind']
        b = balances.setdefault(person, {
            'counterparty': person, 'they_sent': 0.0, 'you_sent': 0.0,
            'net': 0.0, 'settlement_net': 0.0, 'transfer_net': 0.0, 'count': 0,
        })
        b['count'] += 1
        if amt > 0:
            b['they_sent'] += amt
        else:
            b['you_sent'] += abs(amt)
        b['net'] += amt

        if kind == 'settlement':
            b['settlement_net'] += amt
            if amt > 0: settle_in += amt
            else:       settle_out += abs(amt)
        elif kind == 'income':
            # The user has told us this really is earnings — a parent's
            # support, a client paying by Zelle. Counted, and no longer
            # sitting in the "needs a decision" pile.
            confirmed_income += amt
        else:
            b['transfer_net'] += amt
            if amt > 0: unclassified_in += amt
            else:       unclassified_out += abs(amt)

    for b in balances.values():
        for k in ('they_sent', 'you_sent', 'net', 'settlement_net', 'transfer_net'):
            b[k] = round(b[k], 2)

    # Your share of shared costs is money you sent that never came back.
    true_spending = gross_spend + settle_out - settle_in

    return {
        'true_spending':        round(true_spending, 2),
        'gross_spending':       round(gross_spend + settle_out, 2),
        'reimbursed':           round(settle_in, 2),
        'refunded':             round(refunded, 2),
        'true_income':          round(earned_income + confirmed_income, 2),
        'confirmed_peer_income': round(confirmed_income, 2),
        'reported_income':      round(reported_income, 2),
        'income_overstated_by': round(reported_income - earned_income, 2),
        'unclassified_in':      round(unclassified_in, 2),
        'unclassified_out':     round(unclassified_out, 2),
        'unclassified_count':   sum(1 for i in classified.values() if i['kind'] == 'transfer'),
        'balances':             sorted(balances.values(), key=lambda b: -abs(b['net'])),
    }


# Money moving between your own accounts: neither spending nor income.
NON_CASHFLOW = frozenset({'Transfers', 'Credit Card Bill'})


def annotate(
    transactions: list[dict],
    overrides: Optional[dict] = None,
    universe: Optional[list[dict]] = None,
    known: Optional[dict] = None,
) -> list[dict]:
    """
    Stamp each Zelle row with its settle kind as `settle_kind`, in place.

    A pair's settlement ceiling comes from everything they have exchanged, so
    a single statement must be classified against `universe` (the whole
    history), or a lone big transfer in a quiet month would set its own
    median and pass as bill splitting. Rows the universe doesn't know — an
    edit not yet saved — fall back to classifying the subset itself.
    """
    overrides = overrides or {}
    # `known` is classify(universe) worked out once by a caller annotating many
    # statements; each one re-classifying the whole history made a page of
    # statements cost statements × history.
    if known is None:
        known = classify(universe, overrides) if universe is not None else {}
    local = None
    for key, t in keyed(transactions):
        info = known.get(key)
        if info is None:
            if local is None:
                local = classify(transactions, overrides)
            info = local[key]
        t['settle_kind'] = info['kind']
    for t in transactions:
        if t.get('category') != 'Zelle':
            t.pop('settle_kind', None)
    return transactions


def contribution(t: dict) -> tuple[float, float]:
    """
    (spend, income) this row adds to the headline totals, after `annotate`.

    The single rule every view uses, so the dashboard, a statement and a year
    can never disagree. Summed over a set of rows it reproduces summarize()'s
    true_spending / true_income exactly — a test holds it to that.
    `frontend/src/totals.js` is a straight port; change both together.

    spend is a magnitude; a reimbursement or a refund makes it negative.
    """
    cat = t.get('category')
    amt = float(t.get('amount', 0) or 0)
    if cat in NON_CASHFLOW:
        return 0.0, 0.0
    if cat == 'Zelle':
        kind = t.get('settle_kind')
        if kind == 'settlement':
            return -amt, 0.0          # out adds to spending, back-in reduces it
        if kind == 'income':
            return 0.0, amt
        return 0.0, 0.0               # a transfer awaiting the user's decision
    if amt > 0 and cat != 'Income':
        return -amt, 0.0              # a refund undoes spending (is_refund)
    return (-amt, 0.0) if amt < 0 else (0.0, amt)


def is_refund(t: dict) -> bool:
    """
    Money coming back in a spending category: a return, a merchant credit, a
    fee reversed. It reduces spending in that category instead of counting as
    income. Only rows the user files under Income count as earnings — a
    $187.78 Newegg return is not $187.78 earned, and booking it that way
    inflated both totals by the same amount.
    """
    cat = t.get('category')
    return (float(t.get('amount', 0) or 0) > 0
            and cat not in NON_CASHFLOW and cat not in ('Zelle', 'Income'))


def needs_review(transactions: list[dict], overrides: Optional[dict] = None) -> list[dict]:
    """
    Transfers the user hasn't labelled yet, biggest first — the queue behind
    "$10,750 of peer transfers need a decision".
    """
    classified = classify(transactions, overrides)
    overrides = overrides or {}
    pending = [
        {'key': k, **v} for k, v in classified.items()
        if v['kind'] == 'transfer' and k not in overrides
    ]
    return sorted(pending, key=lambda p: -abs(p['amount']))


def suggest_matches(
    transactions: list[dict],
    inflow: dict,
    window_days: int = 3,
) -> list[dict]:
    """
    Candidate expenses a repayment might belong to, best first.

    Offered for a human to confirm. Deliberately not applied automatically:
    on real data 73% of inflows have more than one plausible parent, so an
    auto-link would be a coin flip wearing a confidence score.
    """
    from datetime import datetime

    def parse(s):
        for fmt in ('%m/%d/%Y', '%Y-%m-%d', '%m/%d/%y'):
            try:
                return datetime.strptime(str(s), fmt).date()
            except (ValueError, TypeError):
                continue
        return None

    target = parse(inflow.get('date'))
    if target is None:
        return []
    amt = abs(float(inflow.get('amount', 0)))

    out = []
    for t in transactions:
        if t.get('amount', 0) >= 0 or t.get('category') in ('Zelle', 'Transfers', 'Credit Card Bill'):
            continue
        d = parse(t.get('date'))
        if d is None:
            continue
        gap = (target - d).days
        if not (0 <= gap <= window_days):
            continue
        if abs(t['amount']) < amt:
            continue
        out.append({
            'date':        t.get('date'),
            'description': t.get('description', ''),
            'amount':      round(float(t['amount']), 2),
            'category':    t.get('category'),
            'days_before': gap,
            'share':       round(amt / abs(t['amount']), 3),
        })
    # Nearest in time first, then the expense closest to a clean split.
    out.sort(key=lambda c: (c['days_before'], abs(c['share'] - 0.5)))
    return out[:5]
