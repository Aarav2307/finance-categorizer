"""
Per-merchant spending: what you spend where, and which charges are unusual for
the merchant that made them.

summarize(transactions, dismissals) is the only public entry point.
Each transaction dict needs: description (str), amount (float), date (str),
and optionally category and account_name.

── On the anomaly rule ───────────────────────────────────────────────────────

"Unusual" only means something against a stable baseline, and most of this rule
is about refusing to answer when there isn't one. Measured against 890 real
transactions, a plain median+MAD z-score produced 21 flags, nearly all noise.
Each guard below removed a specific class of it:

  MIN_OCCURRENCES   Fewer than 5 visits is not a spending habit, so there is nothing for a
                    charge to be unusual against.
  MAX_REL_MAD       Amazon ranges $4.98–$101.28. Its variance IS its norm, so a
                    $101 charge there is unremarkable while the same rule would
                    call it a 7x outlier. Merchants that are inherently
                    scattered are excluded rather than flagged constantly.
  ANOMALY_FLOOR     A $4.35 vending charge against a $1.75 usual is 2.5x and
                    statistically extreme — and completely uninteresting. An
                    alert nobody acts on trains you to ignore the ones that
                    matter.
  the blocklist     recurring.py already decided AMAZON/UBER/LYFT are variable
                    merchants; reusing that keeps one answer in the app.

Note there is deliberately no z-score. 20 of 29 qualifying merchants have
MAD = 0.00 (a vending machine is always exactly $2.50), so |x-med|/MAD divides
by zero and yields nonsense like z=2476. Ratio-to-median plus an absolute
dollar delta is stable no matter how tight the baseline.
"""

import re
import statistics
from collections import defaultdict
from typing import Iterable, Optional

from datetime import date

from clean import clean_description, merchant_key
from recurring import _is_blocked


def date_sort_key(d) -> str:
    """
    A date string in an order that sorts chronologically: "2026-11-23".

    Statements store MM/DD/YYYY, which sorts as text by month first, so
    "12/04/2025" came after "11/23/2026" and last_seen was a year off.
    ISO dates pass through; anything unrecognised sorts first.
    """
    s = str(d or "")
    m = re.match(r'^(\d{1,2})/(\d{1,2})/(\d{4})', s)
    if m:
        return f"{m.group(3)}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"
    return s if re.match(r'^\d{4}-\d{2}-\d{2}', s) else ""

# A charge must clear BOTH of these to be unusual: twice the usual amount and
# at least $20 more than it. Either alone flags noise — see the module docstring.
ANOMALY_MULTIPLIER = 2.0
ANOMALY_FLOOR = 20.00

# Baseline requirements for the merchant itself.
MIN_OCCURRENCES = 5
MAX_REL_MAD = 0.35

# Money moved between your own accounts, or received. Not spending at a
# merchant, so it has no place in a merchant view. Mirrors the exclusions
# settle.py and the dashboard already apply.
EXCLUDED_CATEGORIES = frozenset({'Transfers', 'Zelle', 'Credit Card Bill', 'Income'})

# Moving money between your own checking and savings is never a merchant, and
# the category alone can't be trusted to say so: two real "TFR TO SV" rows are
# filed under Transport. Matching the descriptor as well means one bad label
# can't invent a $227 merchant out of a savings transfer.
_INTERNAL_TRANSFER_RE = re.compile(r'\bTFR\s+(?:TO|FROM)\s+(?:SV|CK)\b', re.I)


def anomaly_key(txn: dict, key: str, occurrence: int = 0) -> str:
    """
    Stable identity for one flagged charge, so a dismissal survives re-uploads
    and re-categorization. Same shape as settle.txn_key, including the
    occurrence suffix — the same merchant really can charge the same amount
    twice in a day, and without it one of them silently inherits the other's
    dismissal.
    """
    base = f"{txn.get('date')}|{round(abs(float(txn.get('amount', 0))), 2)}|{key}"
    return base if occurrence == 0 else f"{base}#{occurrence}"


def _spend_rows(transactions: Iterable[dict]) -> list[dict]:
    return [
        t for t in transactions
        if float(t.get('amount', 0)) < 0
        and t.get('category') not in EXCLUDED_CATEGORIES
        and not _INTERNAL_TRANSFER_RE.search(t.get('description', ''))
    ]


def _relative_dispersion(amounts: list[float]) -> float:
    """
    Median absolute deviation as a fraction of the median — how scattered this
    merchant's charges normally are. 0.0 means every charge is identical.
    """
    med = statistics.median(amounts)
    if med <= 0:
        return float('inf')
    mad = statistics.median([abs(a - med) for a in amounts])
    return mad / med


def _find_anomalies(
    key: str,
    rows: list[dict],
    amounts: list[float],
    median: float,
    dismissals: set[str],
) -> list[dict]:
    seen: dict[str, int] = {}
    found = []
    for t, amount in zip(rows, amounts):
        if amount < median * ANOMALY_MULTIPLIER or (amount - median) < ANOMALY_FLOOR:
            continue
        base = anomaly_key(t, key)
        n = seen.get(base, 0)
        seen[base] = n + 1
        found.append({
            'key':         anomaly_key(t, key, n),
            'date':        t.get('date'),
            'amount':      round(amount, 2),
            'usual':       round(median, 2),
            'times_usual': round(amount / median, 1) if median else None,
            'excess':      round(amount - median, 2),
            'description': t.get('description', ''),
            'dismissed':   anomaly_key(t, key, n) in dismissals,
        })
    return found


# Not where you shop but what you owe: kept apart so tuition and rent don't
# dwarf every everyday merchant.
BILL_CATEGORIES = frozenset({'Education', 'Housing'})

# A change of habit, from the last 3 months against the 9 before.
RISING_FACTOR = 1.6        # 60% more per month…
RISING_MIN = 15.00         # …and at least $15 a month more
# Below this many months with statements there's no habit to compare against:
# with 5 months, "the 9 before" was mostly months counted as $0, so a flat
# $79.99 bill came out "rising".
TREND_MIN_MONTHS = 6


# Every month from your first transaction to this one, so the strip matches
# the totals beside it; a rolling 12 hid the oldest months while Visits and
# Total still counted them. Capped so the strip stays readable.
MAX_MONTHS = 24


def _months_between(first: Optional[str], today: date) -> list[str]:
    """'YYYY-MM' from `first` (an ISO date) to today's month, at most MAX_MONTHS."""
    out, y, m = [], today.year, today.month
    start = first[:7] if first else f"{y}-{m:02d}"
    while len(out) < MAX_MONTHS:
        out.append(f"{y}-{m:02d}")
        if f"{y}-{m:02d}" <= start:
            break
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    return out[::-1]


def _trend(series: list[float], count: int, covered: list[bool]) -> tuple[str, Optional[dict]]:
    """('rising' | 'stopped' | 'new' | '', {'recent', 'before'} monthly averages
    or None) from monthly totals, oldest first: the last 3 months against up
    to 9 before them.

    Only months in `covered` count: ones with any transaction at all, so
    statements were uploaded for them. A month before your first statement, a
    gap you haven't filled, or the month still running is unknown, not $0."""
    known = [v for v, c in zip(series, covered) if c][-12:]
    if len(known) < TREND_MIN_MONTHS:
        return '', None
    before, recent = known[:-3], known[-3:]
    before_avg, recent_avg = sum(before) / len(before), sum(recent) / 3
    detail = {'recent': round(recent_avg, 2), 'before': round(before_avg, 2)}
    if count >= 3 and sum(before) > 0 and sum(recent) == 0:
        return 'stopped', detail
    if sum(before) == 0 and sum(recent) > 0 and count >= 2:
        return 'new', detail
    if before_avg > 0 and recent_avg > before_avg * RISING_FACTOR and recent_avg - before_avg >= RISING_MIN:
        return 'rising', detail
    return '', detail


def summarize(
    transactions: list[dict],
    dismissals: Optional[Iterable[str]] = None,
    today: Optional[date] = None,
) -> dict:
    """
    Aggregate spending by merchant, newest activity first within each sort.

    Returns {'merchants': [...], 'anomaly_count': N, 'tracked_total': X}
    where anomaly_count counts only anomalies the user has not dismissed.
    """
    dismissed = set(dismissals or ())
    transactions = list(transactions)
    spend = _spend_rows(transactions)
    first = min((date_sort_key(t.get('date')) for t in spend if date_sort_key(t.get('date'))), default=None)
    months = _months_between(first, today or date.today())
    seen = {date_sort_key(t.get('date'))[:7] for t in transactions if date_sort_key(t.get('date'))}
    covered = [mo in seen for mo in months]

    groups: dict[str, list[dict]] = defaultdict(list)
    for t in spend:
        key = merchant_key(t.get('description', ''))
        if key:
            groups[key].append(t)

    merchants = []
    for key, rows in groups.items():
        amounts = [abs(float(t['amount'])) for t in rows]
        median = statistics.median(amounts)

        # The cleaned name the rest of the app shows ("Raising Cane's"), taken
        # from the most frequent descriptor. The raw text ("AplPay RAISING
        # CANESMADISON") is what this page used to show.
        counts: dict[str, int] = defaultdict(int)
        for t in rows:
            counts[t.get('description', '')] += 1
        display_name = clean_description(max(counts, key=counts.__getitem__))

        monthly: dict[str, float] = defaultdict(float)
        for t in rows:
            iso = date_sort_key(t.get('date'))
            if iso:
                monthly[iso[:7]] += abs(float(t['amount']))
        series = [round(monthly.get(mo, 0.0), 2) for mo in months]
        categories = sorted({t.get('category') for t in rows if t.get('category')})

        eligible = (
            len(rows) >= MIN_OCCURRENCES
            and not _is_blocked(key)
            and _relative_dispersion(amounts) <= MAX_REL_MAD
        )
        anomalies = (
            _find_anomalies(key, rows, amounts, median, dismissed) if eligible else []
        )

        dates = sorted((str(t['date']) for t in rows if t.get('date')), key=date_sort_key)
        trend, trend_detail = _trend(series, len(rows), covered)
        merchants.append({
            'key':           key,
            'display_name':  display_name,
            'total':         round(sum(amounts), 2),
            'count':         len(rows),
            'median':        round(median, 2),
            'average':       round(sum(amounts) / len(amounts), 2),
            'min':           round(min(amounts), 2),
            'max':           round(max(amounts), 2),
            'first_seen':    dates[0] if dates else None,
            'last_seen':     dates[-1] if dates else None,
            'categories':    categories,
            'series':        series,
            'trend':         trend,
            'trend_detail':  trend_detail,
            'bill':          bool(set(categories) & BILL_CATEGORIES) or 'INSURANCE' in key,
            'transactions':  [
                {'date': t.get('date'), 'amount': round(abs(float(t['amount'])), 2),
                 'account': t.get('account_name'), 'category': t.get('category')}
                for t in sorted(rows, key=lambda t: date_sort_key(t.get('date')), reverse=True)
            ],
            'accounts':      sorted({t.get('account_name') for t in rows if t.get('account_name')}),
            'anomalies':     anomalies,
        })

    merchants.sort(key=lambda m: -m['total'])
    return {
        'merchants':     merchants,
        'anomaly_count': sum(
            1 for m in merchants for a in m['anomalies'] if not a['dismissed']
        ),
        'tracked_total': round(sum(m['total'] for m in merchants), 2),
        'months':        months,
        'trend_months':  sum(covered),
    }
