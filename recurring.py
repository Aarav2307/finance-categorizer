"""
Recurring transaction detection.

detect_recurring(transactions, reference_date) is the only public entry point.
Each transaction dict needs: description (str), amount (float), date (str MM/DD or MM/DD/YYYY).
"""

import re
import statistics
from collections import defaultdict
from datetime import date, timedelta
from typing import Optional

from clean import merchant_key


# ── Merchant normalisation ────────────────────────────────────────────────────

# Named payment-processor prefixes to strip entirely (with optional trailing *)
_PROCESSOR_PREFIX_RE = re.compile(
    r'^(?:APLPAY|APPLEPAYPAY|PAYPAL|SQ|PP|TST|ACH|POS|ONLINE|DEBIT|CHECKCARD)\s*\*?\s*',
)

# Chase writes the posting date into the descriptor: "Card Purchase 11/14 Pinkus
# Market Madison WI". The slash rule below would then cut at that date and delete
# the merchant entirely, collapsing unrelated Chase rows into date buckets like
# "CARD PURCHASE 11" — a restaurant, a vending machine and a grocery under one
# name. Stripped first so the real merchant survives.
_CARD_PURCHASE_PREFIX_RE = re.compile(r'^CARD\s+PURCHASE\s+\d{1,2}/\d{1,2}\s+')

# Punctuation left behind once a processor prefix is removed ("ACH:FOO" → ":FOO").
# Without this, ACH descriptors keep a leading colon and split one merchant into
# two identities.
_LEADING_PUNCT_RE = re.compile(r'^[:\-\s]+')

# Any remaining asterisk in the description is a separator — replace with space.
# "OPENAI *CHATGPT" → "OPENAI CHATGPT"  (processor prefix NOT stripped for OPENAI)
_ASTERISK_RE = re.compile(r'\s*\*\s*')

# Slash + everything after (to end of string): normalises APPLE.COM/BILL and APPLE.COM/BILINTERNET CHARGE → APPLE.COM
_SLASH_SUFFIX_RE = re.compile(r'/.*$')

_STORE_NUM_RE    = re.compile(r'\s*#\d+')
# ACH trailing metadata: "... 0001234567 Web ID: Msne000000". Stripped before the
# trailing-number rule, which is anchored to end-of-string and would otherwise
# never fire on descriptors carrying it.
_ACH_META_RE = re.compile(r'\s*WEB\s*ID:.*$', re.I)

# One or more trailing account/transaction numbers, each optionally signed.
# Repeating: the bursar writes "UWMSNBURSAROFFC 6082659738 000123456" on one
# statement and "-6082659738" on another; stripping a single unsigned group left
# those as two merchants splitting the same $48k of tuition.
_TRAILING_NUM_RE = re.compile(r'(?:\s+-?\d{6,})+\s*$')
_CORP_SUFFIX_RE  = re.compile(r'\s+(INC|LLC|LTD|CORP|CO)\.?\s*$', re.I)
_WHITESPACE_RE   = re.compile(r'\s+')


def normalize_merchant(desc: str) -> str:
    s = desc.strip().upper()
    # 1. Strip Chase's "Card Purchase MM/DD " prefix before anything cuts on the slash
    s = _CARD_PURCHASE_PREFIX_RE.sub('', s)
    # 2. Strip payment-processor prefixes (SQ *, PP*, AplPay, etc.)
    s = _PROCESSOR_PREFIX_RE.sub('', s)
    s = _LEADING_PUNCT_RE.sub('', s)
    # 3. Replace remaining asterisks with a space (OPENAI *CHATGPT → OPENAI CHATGPT)
    s = _ASTERISK_RE.sub(' ', s)
    # 3. Strip slash and everything after (collapses APPLE.COM/BILL variants)
    s = _SLASH_SUFFIX_RE.sub('', s)
    # 4. Strip store numbers, trailing transaction IDs, corporate suffixes
    s = _ACH_META_RE.sub('', s)
    s = _STORE_NUM_RE.sub('', s)
    s = _TRAILING_NUM_RE.sub('', s)
    s = _CORP_SUFFIX_RE.sub('', s)
    # 5. Collapse whitespace
    s = _WHITESPACE_RE.sub(' ', s).strip()
    return s


# ── Date parsing ──────────────────────────────────────────────────────────────

def _parse_date(date_str: Optional[str], ref: date) -> Optional[date]:
    if not date_str:
        return None
    s = date_str.strip()

    # MM/DD/YYYY
    m = re.match(r'^(\d{1,2})/(\d{1,2})/(\d{4})$', s)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(1)), int(m.group(2)))
        except ValueError:
            return None

    # MM/DD/YY
    m = re.match(r'^(\d{1,2})/(\d{1,2})/(\d{2})$', s)
    if m:
        try:
            return date(2000 + int(m.group(3)), int(m.group(1)), int(m.group(2)))
        except ValueError:
            return None

    # MM/DD — infer year from ref date
    m = re.match(r'^(\d{1,2})/(\d{1,2})$', s)
    if m:
        month, day = int(m.group(1)), int(m.group(2))
        year = ref.year
        # Statement month is December but ref is January → previous year
        if ref.month <= 2 and month >= 11:
            year -= 1
        try:
            return date(year, month, day)
        except ValueError:
            return None

    return None


# ── Amount-tier splitting ─────────────────────────────────────────────────────

def _split_amount_tiers(entries: list[dict], threshold: float = 0.25) -> list[list[dict]]:
    """
    Split entries into amount clusters. Entries are sorted by absolute amount;
    a new cluster starts when the next entry differs from the current cluster's
    median by more than `threshold` (25%). Returns a list of entry-groups.

    NOTE: this sorts by amount, so it deliberately discards chronology. It
    answers "how many distinct price points does this merchant have?", not
    "did the price change?" — see _merge_sequential_tiers, which puts the
    time axis back.
    """
    if not entries:
        return []
    sorted_entries = sorted(entries, key=lambda e: abs(e['amount']))
    tiers: list[list[dict]] = []
    current: list[dict] = [sorted_entries[0]]

    for entry in sorted_entries[1:]:
        cluster_median = statistics.median(abs(e['amount']) for e in current)
        if cluster_median == 0:
            current.append(entry)
            continue
        ratio = abs(abs(entry['amount']) - cluster_median) / cluster_median
        if ratio <= threshold:
            current.append(entry)
        else:
            tiers.append(current)
            current = [entry]
    tiers.append(current)
    return tiers


def _merge_sequential_tiers(tiers: list[list[dict]]) -> list[dict]:
    """
    Decide, for each pair of price tiers, whether they are two concurrent
    products or one product whose price changed.

    The discriminator is temporal overlap:

      * Apple charges $2.99 and $39.70 in the *same* months  → two SKUs,
        keep them as separate patterns (this is why tiering exists at all).
      * Spotify charges $9.99 through March and $12.99 from April → the
        tiers are strictly sequential → one subscription, one price rise.

    Returns one dict per resulting pattern:
        {'entries': [...all entries...], 'segments': [[...], [...]]}
    where `segments` is in chronological order, one per price point.
    """
    if not tiers:
        return []

    ordered = sorted(tiers, key=lambda t: min(e['date'] for e in t))
    groups: list[list[list[dict]]] = []
    current: list[list[dict]] = [ordered[0]]

    for tier in ordered[1:]:
        prev       = current[-1]
        prev_last  = max(e['date'] for e in prev)
        this_first = min(e['date'] for e in tier)
        # A price epoch needs at least two charges to be credible. A lone
        # charge at a different amount (an annual add-on, a one-off fee) that
        # happens to precede the series is not a price the user was ever on.
        if this_first > prev_last and len(prev) >= 2:
            # Strictly after an established price ended — same product, new price.
            current.append(tier)
        else:
            # Overlapping in time, or the earlier tier was a one-off — a
            # genuinely different charge from this merchant.
            groups.append(current)
            current = [tier]
    groups.append(current)

    return [
        {'entries': [e for seg in group for e in seg], 'segments': group}
        for group in groups
    ]


# ── Category exclusions ───────────────────────────────────────────────────────

# Transactions in these categories are discretionary or flow-through — never
# recurring committed costs regardless of how frequently they appear.
_EXCLUDED_CATEGORIES: frozenset[str] = frozenset({
    'Dining', 'Groceries', 'Shopping',
    'Zelle', 'Transfers', 'Income', 'Credit Card Bill',
})


# ── Non-recurring blocklist ───────────────────────────────────────────────────

# Merchants that purchase frequently but are NOT subscriptions or predictable
# fixed costs. Excluded from every detection tier (regular and frequent).
# Each entry is matched against the start of the normalised merchant_key.
_NON_RECURRING_PREFIXES: frozenset[str] = frozenset({
    'AMZN',
    'AMAZON',
    'RAISING CANE',
    'UBER',
    'LYFT',
})

# Tuition and similar per-term billing. Matched anywhere in the key, not just
# at the start, because banks bury the word mid-descriptor
# ("UWMSNBURSAROFFC").
#
# Blocked because any cadence inferred from tuition is an artifact of when the
# installments happened to fall. Six real payments produced gaps of 39, 21, 112
# and 17 days — a median of 30, which the engine read as "monthly $9,631.82"
# and then reported as having stopped. Every part of that is misleading: it is
# not monthly, $9,631.82 is not a recurring monthly cost, and it did not stop,
# it is between terms.
#
# This has to be a name match rather than a statistical one. The obvious test —
# rejecting a pattern whose worst gap dwarfs its median — cannot separate them:
# tuition's worst gap is 3.7x its median and Hulu's is 3.1x, and Hulu is a
# genuine monthly subscription the engine deliberately keeps across a pause.
_NON_RECURRING_TERMS: frozenset[str] = frozenset({
    'BURSAR',
    'TUITION',
})

# Keys that match a blocked prefix but are legitimate subscriptions
_RECURRING_EXCEPTIONS: frozenset[str] = frozenset({
    'AMAZON PRIME',
    'AMZN PRIME',
})

def _is_blocked(key: str) -> bool:
    k = (key or '').upper()
    if k in _RECURRING_EXCEPTIONS:
        return False
    if any(term in k for term in _NON_RECURRING_TERMS):
        return True
    return any(k.startswith(p) for p in _NON_RECURRING_PREFIXES)


# ── Frequency & tier classification ──────────────────────────────────────────

# Widened windows to handle real-world payment-day variation:
#   monthly: 20–40 (was 25–35) — covers months with billing-day shifts
#   weekly:   5–9  (was 6–8)   — covers Mon→Sat variation
#   annual: 350–380 (was 355–375) — covers leap years and day-of-year drift
_FREQ_RANGES = {
    'weekly':  (5,   9),
    'monthly': (20, 40),
    'annual':  (350, 380),
}

# Used to annualise a price change: a $3/mo rise is $36/yr, which is the
# number that actually persuades someone to cancel.
_PERIODS_PER_YEAR = {'weekly': 52, 'monthly': 12, 'annual': 1}

# Minimum occurrences to qualify for the "frequent" (irregular) tier
_FREQUENT_MIN = 5

# Minimum occurrences for a regular (weekly/monthly) pattern. Two charges in
# the 20–40 day window is not evidence of a subscription — two dentist visits
# a month apart would qualify. Annual is exempt: two charges ~365 days apart
# is already a strong signal, and demanding 3 would need 3 years of history.
_MIN_OCCURRENCES = 3
_ANNUAL_MIN_OCCURRENCES = 2

# A gap "conforms" when it sits within this fraction of the median gap, and a
# pattern needs this share of conforming gaps to count as a rhythm. Guards
# against a mean that lands in-range only because wild intervals average out,
# without discarding a subscription that skipped a period.
_INTERVAL_TOLERANCE = 0.45
_INTERVAL_MAJORITY  = 0.6

# A pattern is "lapsed" once this many median gaps have passed with no charge.
# Fixed-cadence patterns get a tight bar; irregular ("frequent") merchants get
# a looser one, since they never promised a rhythm in the first place.
_LAPSE_FACTOR          = 1.5
_FREQUENT_LAPSE_FACTOR = 4.0


def _classify_frequency(intervals: list[int]) -> Optional[str]:
    """
    Classify on the *median* gap rather than each pair individually, which
    absorbs month-to-month billing-day drift: [33, 29] → 31 → monthly.

    Median, not mean: one skipped period drags a mean out of range and
    discards the pattern entirely. A subscription billed monthly that paused
    once has gaps [30, 31, 95, 28] — mean 46 (nothing), median 30.5 (monthly).
    This also matches the statistic used to project next_expected.
    """
    if not intervals:
        return None
    typical = statistics.median(intervals)
    for freq, (lo, hi) in _FREQ_RANGES.items():
        if lo <= typical <= hi:
            return freq
    return None


def _intervals_consistent(intervals: list[int]) -> bool:
    """
    True when a clear majority of gaps sit within _INTERVAL_TOLERANCE of the
    median gap.

    Deliberately majority-based rather than all-or-nothing: real subscriptions
    skip periods. Hulu here ran monthly, paused three months, then resumed —
    gaps [30, 31, 95, 28]. Requiring *every* gap to conform would discard a
    genuine monthly subscription over one break, and this engine's failure
    mode is finding too few patterns, not too many. One outlier in four is
    tolerated; genuine chaos still fails.
    """
    if len(intervals) < 2:
        return True
    med = statistics.median(intervals)
    if med <= 0:
        return False
    conforming = sum(1 for i in intervals if abs(i - med) / med <= _INTERVAL_TOLERANCE)
    return conforming / len(intervals) >= _INTERVAL_MAJORITY


def _meets_occurrence_floor(count: int, freq: str) -> bool:
    minimum = _ANNUAL_MIN_OCCURRENCES if freq == 'annual' else _MIN_OCCURRENCES
    return count >= minimum


def _classify_tier(amounts: list[float]) -> str:
    abs_amounts = [abs(a) for a in amounts]
    med = statistics.median(abs_amounts)
    if med == 0:
        return 'variable_bill'
    max_diff = max(abs(a - med) for a in abs_amounts)
    if max_diff <= 0.01:
        return 'subscription'
    if max_diff / med <= 0.10:
        return 'fixed_bill'
    return 'variable_bill'


# ── Public API ────────────────────────────────────────────────────────────────

def detect_recurring(
    transactions: list[dict],
    reference_date: Optional[date] = None,
) -> list[dict]:
    """
    Return a list of recurring-pattern dicts detected across the given transactions.
    Transactions that lack a parseable date are skipped.

    Two detection tiers:
      1. Regular: weekly / monthly / annual — requires a consistent interval
         plus ≥3 occurrences (≥2 for annual).
      2. Frequent: ≥5 occurrences with no consistent interval. These are
         irregular high-frequency purchases (vending, coffee, parking) and are
         NOT included in fixed monthly spend totals.

    Each pattern additionally reports:
      status          'active' | 'lapsed' — lapsed means no charge for more
                      than 1.5 billing gaps, i.e. probably cancelled or a
                      failed payment. Lapsed patterns carry next_expected=None
                      so they can never surface as an upcoming charge.
      days_since_last days since the most recent charge.
      price_history   one entry per price point, chronological.
      price_change    the most recent price move (from/to/changed_on/pct/
                      annual_delta), or None if the price has never changed.
    """
    if reference_date is None:
        reference_date = date.today()

    groups: dict[str, list[dict]] = defaultdict(list)
    for t in transactions:
        if t.get('category') in _EXCLUDED_CATEGORIES:
            continue
        # One identity shared with the cache and the merchants view, so all
        # three agree on what counts as the same merchant.
        key = merchant_key(t.get('description', ''))
        if not key:
            continue
        d = _parse_date(t.get('date'), reference_date)
        if d is None:
            continue
        groups[key].append({
            'description': t.get('description', ''),
            'amount':      float(t.get('amount', 0)),
            'date':        d,
        })

    patterns = []
    classified: set[str] = set()

    # ── Pass 1: regular interval detection (weekly / monthly / annual) ────────
    for mkey, entries in groups.items():
        if _is_blocked(mkey):
            continue
        # Split entries into amount tiers before interval analysis so that a
        # merchant with two distinct price points (e.g. APPLE.COM $2.99 and
        # $39.70) produces separate recurring patterns instead of one with a
        # meaningless blended median.
        tiers = _merge_sequential_tiers(_split_amount_tiers(entries))
        qualified: list[dict] = []

        for tier in tiers:
            tier_entries_sorted = sorted(tier['entries'], key=lambda e: e['date'])
            dates   = [e['date']   for e in tier_entries_sorted]
            amounts = [e['amount'] for e in tier_entries_sorted]

            intervals = [(dates[i + 1] - dates[i]).days for i in range(len(dates) - 1)]
            freq = _classify_frequency(intervals)
            if freq is None:
                continue
            if not _meets_occurrence_floor(len(tier_entries_sorted), freq):
                continue
            if not _intervals_consistent(intervals):
                continue

            # Price history: one entry per price point, chronological. A single
            # segment means the price never moved.
            segments = sorted(tier['segments'], key=lambda s: min(e['date'] for e in s))
            price_history = [
                {
                    'amount':      round(statistics.median(e['amount'] for e in seg), 2),
                    'first_seen':  min(e['date'] for e in seg).isoformat(),
                    'last_seen':   max(e['date'] for e in seg).isoformat(),
                    'occurrences': len(seg),
                }
                for seg in segments
            ]

            # The *current* price is what matters for forecasting — a blended
            # median across a price rise is a number that was never charged.
            current_amounts = [e['amount'] for e in segments[-1]]
            typical_amount  = round(statistics.median(current_amounts), 2)
            tier_type       = _classify_tier(current_amounts)

            price_change = None
            if len(price_history) > 1:
                prev, curr = price_history[-2], price_history[-1]
                if prev['amount'] != 0:
                    price_change = {
                        'from':         prev['amount'],
                        'to':           curr['amount'],
                        'changed_on':   curr['first_seen'],
                        'pct':          round(
                            (abs(curr['amount']) - abs(prev['amount'])) / abs(prev['amount']) * 100, 1
                        ),
                        'annual_delta': round(
                            (abs(curr['amount']) - abs(prev['amount'])) * _PERIODS_PER_YEAR.get(freq, 1), 2
                        ),
                    }

            last_seen  = max(dates)
            median_gap = int(statistics.median(intervals))

            # Honest single-step projection. Never rolled forward to
            # manufacture a future date — that is what made cancelled
            # subscriptions masquerade as upcoming charges.
            next_expected   = last_seen + timedelta(days=median_gap)
            days_since_last = (reference_date - last_seen).days
            is_lapsed       = days_since_last > median_gap * _LAPSE_FACTOR

            desc_counts: dict[str, int] = defaultdict(int)
            for e in tier_entries_sorted:
                desc_counts[e['description']] += 1
            display_name = max(desc_counts, key=desc_counts.__getitem__)

            qualified.append({
                'merchant_key':    mkey,
                'display_name':    display_name,
                'type':            tier_type,
                'frequency':       freq,
                'typical_amount':  typical_amount,
                'occurrences':     len(tier_entries_sorted),
                'last_seen':       last_seen.isoformat(),
                # None for a lapsed pattern: we are not expecting another charge.
                'next_expected':   None if is_lapsed else next_expected.isoformat(),
                'status':          'lapsed' if is_lapsed else 'active',
                'days_since_last': days_since_last,
                'price_history':   price_history,
                'price_change':    price_change,
            })

        if not qualified:
            continue

        classified.add(mkey)

        # When multiple tiers both qualify, disambiguate display names with amounts
        if len(qualified) > 1:
            for p in qualified:
                p['display_name'] = f"{p['display_name']} (${abs(p['typical_amount']):.2f})"

        patterns.extend(qualified)

    # ── Pass 2: frequent tier (5+ occurrences, no consistent interval) ────────
    for mkey, entries in groups.items():
        if _is_blocked(mkey):
            continue
        if mkey in classified:
            continue
        if len(entries) < _FREQUENT_MIN:
            continue

        entries.sort(key=lambda e: e['date'])
        amounts = [e['amount'] for e in entries]
        typical_amount = round(statistics.median(amounts), 2)

        desc_counts: dict[str, int] = defaultdict(int)
        for e in entries:
            desc_counts[e['description']] += 1
        display_name = max(desc_counts, key=desc_counts.__getitem__)

        last_seen       = max(e['date'] for e in entries)
        days_since_last = (reference_date - last_seen).days

        # Irregular merchants lapse too — "you stopped going here" is worth
        # knowing. The bar is deliberately looser than for a fixed-cadence
        # subscription, since these have no promised rhythm to miss.
        dates_sorted = [e['date'] for e in entries]
        gaps = [(dates_sorted[i + 1] - dates_sorted[i]).days for i in range(len(dates_sorted) - 1)]
        typical_gap = statistics.median(gaps) if gaps else 0
        is_lapsed = bool(typical_gap) and days_since_last > typical_gap * _FREQUENT_LAPSE_FACTOR

        patterns.append({
            'merchant_key':    mkey,
            'display_name':    display_name,
            'type':            'frequent',
            'frequency':       'frequent',
            'typical_amount':  typical_amount,
            'occurrences':     len(entries),
            'last_seen':       last_seen.isoformat(),
            # Irregular by definition — there is no next date to predict.
            'next_expected':   None,
            'status':          'lapsed' if is_lapsed else 'active',
            'days_since_last': days_since_last,
            'price_history':   [],
            'price_change':    None,
        })

    # Regular patterns first (most expensive first), then frequent (most common first)
    regular  = sorted([p for p in patterns if p['frequency'] != 'frequent'], key=lambda p: p['typical_amount'])
    frequent = sorted([p for p in patterns if p['frequency'] == 'frequent'], key=lambda p: -p['occurrences'])
    return regular + frequent
