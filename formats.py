"""
Statement format registry, and the completeness guarantee.

Why this exists
---------------
A UWCU credit-card statement with 9 real transactions uploaded successfully and
saved zero of them. Nothing errored. Investigating showed it was worse than one
missing parser — of the four parsers that existed, only one validated anything,
and its check could not detect *dropped rows*. Measured against real statements,
one format was silently losing $109.91 of an April statement and most of July.

A parser that silently loses transactions looks exactly like one that works. The
fix is not a smarter parser, because there will always be a format nobody has
seen yet. The fix is that **no parse is trusted unless it reconciles**.

Every statement carries the arithmetic to check itself:

    credit card:  Previous Balance − Payments + Purchases + Fees + Interest = New Balance
                  ⇒ sum(transactions) == New Balance − Previous Balance
    bank:         previous running balance + amount == printed running balance

So `reconcile` is a *required* field on StatementFormat. A format that genuinely
cannot self-verify has to say so out loud by returning
`ReconcileResult.unverifiable(reason)` — making "we can't check this one" a
visible decision rather than an oversight nobody notices until the numbers are
wrong.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Optional

# Money either side of a check has to agree to the cent. Statements are
# internally consistent to the penny; anything larger is a real discrepancy.
TOLERANCE = 0.01


# ── Reconciliation results ────────────────────────────────────────────────────

@dataclass
class ReconcileCheck:
    """One arithmetic assertion against a figure the statement printed itself."""
    name: str
    expected: float
    actual: float
    # "$" for money; "count" for a number of rows, which reads wrong as dollars.
    unit: str = "$"

    @property
    def delta(self) -> float:
        return round(self.actual - self.expected, 2)

    @property
    def ok(self) -> bool:
        return abs(self.delta) <= TOLERANCE

    def describe(self) -> str:
        if self.unit == "count":
            return (f"{self.name}: found {self.actual:.0f}, "
                    f"the file has {self.expected:.0f}")
        return (f"{self.name}: found ${self.actual:,.2f}, "
                f"statement says ${self.expected:,.2f} "
                f"({'+' if self.delta > 0 else ''}{self.delta:,.2f})")


@dataclass
class ReconcileResult:
    checked: bool
    checks: list[ReconcileCheck] = field(default_factory=list)
    reason: str = ""

    @property
    def ok(self) -> bool:
        """Unverifiable is not the same as wrong — it just isn't proof."""
        return all(c.ok for c in self.checks) if self.checked else True

    @property
    def failures(self) -> list[ReconcileCheck]:
        return [c for c in self.checks if not c.ok]

    def describe(self) -> str:
        if not self.checked:
            return f"not verified ({self.reason})"
        if self.ok:
            return "reconciled: " + "; ".join(c.describe() for c in self.checks)
        return "; ".join(c.describe() for c in self.failures)

    def to_dict(self) -> dict:
        return {
            "checked": self.checked,
            "ok": self.ok,
            "reason": self.reason,
            "summary": self.describe(),
            "checks": [
                {"name": c.name, "expected": c.expected, "actual": c.actual,
                 "delta": c.delta, "ok": c.ok}
                for c in self.checks
            ],
        }

    @classmethod
    def unverifiable(cls, reason: str) -> "ReconcileResult":
        return cls(checked=False, reason=reason)


# ── The format contract ───────────────────────────────────────────────────────

@dataclass
class StatementFormat:
    """
    A statement layout the app can read.

    `reconcile` has no default on purpose: you cannot register a format without
    deciding how a parse of it gets proven complete.
    """
    name: str
    detect: Callable[[str], bool]
    parse: Callable[[str], list[dict]]
    reconcile: Callable[[list[dict], str], ReconcileResult]
    # Statements print charges as positive; this app stores expenses as
    # negative. Declared per-format rather than buried in a branch, because
    # getting it wrong silently inverts every number on the statement.
    flip_sign: bool = False


# ── Money helpers ─────────────────────────────────────────────────────────────

def money(s: str) -> Optional[float]:
    try:
        return float(str(s).replace(',', '').replace('$', '').strip())
    except (ValueError, AttributeError):
        return None


def _find_amount(text: str, pattern: str) -> Optional[float]:
    m = re.search(pattern, text, re.IGNORECASE)
    return money(m.group(1)) if m else None


# ── UWCU credit card ──────────────────────────────────────────────────────────
#
# Layout:  TranDate  PostDate  [ReferenceNumber]  Description  Amount
# There is no running-balance column, which is why the bank-statement line
# parser (which requires one) matches zero lines here.
#
# These statements arrive scanned, so the parser has to survive OCR. Every
# tolerance below was derived from an actual observed failure, not guessed:
#
#     '0410 04/12'        dropped slash in the tran date   (April x8, July)
#     '04/11 0413'        dropped slash in the post date   (April)
#     '03/29. 03/30'      spurious trailing dot            (April)
#     '07/07 =07/08'      spurious leading '='             (July)
#     '2443106F 1BKMTA8SG'  reference split by a space     (March)
#
# The 12 April rows a strict regex rejected summed to exactly $109.91 — the
# precise gap reconciliation reported. Tolerating these closes it provably.

_DATE = r'[=.\s]*(\d{2})[/.]?(\d{2})\.?'
_CC_TXN_RE = re.compile(rf'^{_DATE}\s+{_DATE}\s+(.+?)\s+(-?\$?[\d,]+\.\d{{2}})\s*$')

# A UWCU reference is 7 digits + 10 alphanumerics = 17 chars. OCR sometimes
# splits it; a *shorter* leading token means the rest is on the next token.
_REF_FULL_LEN = 17
_REF_HEAD_RE = re.compile(r'^(\d{7}[A-Z0-9]*)\s*(.*)$')

# Interest/fee rows carry no reference at all:
#   '03/25 03/25 Interest Charge on Purchases 0.00'
_NOISE_DESC_RE = re.compile(r'^(TOTAL|Transactions continued|Interest Charge)', re.I)


def detect_uwcu_cc(text: str) -> bool:
    """
    Identify a UW Credit Union Visa statement.

    Deliberately requires more than the issuer name: the existing Wells Fargo
    detector matches any PDF that merely *mentions* Wells Fargo, which would
    route a UWCU statement containing a WF transfer to the wrong parser. This
    needs the credit-card summary structure to be present too.
    """
    has_issuer = re.search(r'UW\s+CREDIT\s+UNION|uwcu\.org', text, re.I)
    has_cc_summary = re.search(r'Purchases?\s*&\s*Other\s*Charges', text, re.I)
    has_closing = re.search(r'Statement\s+Closing\s+Date', text, re.I)
    return bool(has_issuer and (has_cc_summary or has_closing))


def _strip_reference(mid: str) -> str:
    """
    Remove the leading reference number from the description.

    Left in place it would pollute the cache keys that `categorize.normalize()`
    builds, so every transaction would look like a brand-new merchant.
    """
    m = _REF_HEAD_RE.match(mid)
    if not m:
        return mid.strip()
    head, rest = m.group(1), m.group(2)
    # OCR split the reference: rejoin only when the head is too short to be a
    # whole one AND the next token completes it. Guards against eating a real
    # description word (e.g. 'CPI*CANTEEN' after a complete 17-char reference).
    if len(head) < _REF_FULL_LEN:
        nxt = rest.split(' ', 1)
        if nxt and re.fullmatch(r'[A-Z0-9]+', nxt[0]) and len(head) + len(nxt[0]) <= _REF_FULL_LEN:
            rest = nxt[1] if len(nxt) > 1 else ''
    return rest.strip() or mid.strip()


def parse_uwcu_cc(text: str) -> list[dict]:
    """
    Parse UWCU credit-card transaction rows.

    Amounts are returned exactly as the statement prints them (charges
    positive). The sign flip to this app's convention is applied by the caller
    via StatementFormat.flip_sign, so reconciliation can compare like with like
    against the statement's own totals.
    """
    txns: list[dict] = []
    for line in text.splitlines():
        m = _CC_TXN_RE.match(line.strip())
        if not m:
            continue
        amount = money(m.group(6))
        if amount is None:
            continue

        desc = _strip_reference(m.group(5).strip())
        if not desc:
            continue
        # Drop zero-value interest/fee rows — noise. A *non-zero* interest
        # charge is real spending and is kept.
        if amount == 0 and _NOISE_DESC_RE.match(desc):
            continue
        if _NOISE_DESC_RE.match(desc) and desc.upper().startswith(('TOTAL', 'TRANSACTIONS CONTINUED')):
            continue

        txns.append({
            'description': desc,
            'amount': amount,
            'date': f"{m.group(1)}/{m.group(2)}",   # MM/DD; year stamped by caller
        })
    return txns


def reconcile_uwcu_cc(txns: list[dict], text: str) -> ReconcileResult:
    """
    Prove the parse is complete against the statement's own printed totals.

    Opportunistic by necessity: OCR destroys individual summary lines (May's
    'Previous Balance' and 'Payments & Credits' were both unreadable), so this
    runs whichever checks the surviving anchors allow and requires at least one.
    Amounts here are in *statement* sign — charges positive.
    """
    return reconcile_card_totals(
        txns,
        previous_balance=_find_amount(text, r'Previous\s+Balance\s*[—\-]?\s*\$?([\d,]+\.\d{2})'),
        new_balance=_find_amount(text, r'New\s+Balance\s*\$?([\d,]+\.\d{2})'),
        purchases=_find_amount(text, r'Purchases?\s*&\s*Other\s*Charges\s*\$?([\d,]+\.\d{2})'),
        payments=_find_amount(text, r'Payments?\s*&\s*Credits\s*\$?([\d,]+\.\d{2})'),
    )


# ── Chase credit card ─────────────────────────────────────────────────────────
#
# "ACCOUNT ACTIVITY", then sections (PAYMENTS AND OTHER CREDITS, PURCHASE,
# FEES CHARGED, INTEREST CHARGED) of rows:  MM/DD  Description  Amount.
# Charges print positive and credits negative; the year comes from
# "Opening/Closing Date 10/19/26 - 11/18/26". The section ends at the
# year-to-date totals or the interest-rate table.

_CHASE_CC_ROW = re.compile(r'^(\d{2}/\d{2})\s+(.+?)\s+(-?[\d,]*\.\d{2})$')
_CHASE_CC_END = re.compile(r'Totals\s+Year-to-Date|INTEREST\s+CHARGES\b', re.I)


def detect_chase_cc(text: str) -> bool:
    return bool(re.search(r'ACCOUNT\s+ACTIVITY', text)
                and re.search(r'Opening/Closing\s+Date', text, re.I)
                and re.search(r'Payment,\s*Credits', text, re.I)
                and re.search(r'chase', text, re.I))


def parse_chase_cc(text: str) -> list[dict]:
    txns, inside = [], False
    for line in text.splitlines():
        s = line.strip()
        if re.match(r'ACCOUNT\s+ACTIVITY', s):
            inside = True
            continue
        if _CHASE_CC_END.search(s):
            inside = False
        if not inside:
            continue
        m = _CHASE_CC_ROW.match(s)
        if m:
            txns.append({"date": m.group(1), "description": m.group(2).strip(), "amount": money(m.group(3))})
    return txns


def _chase_summary(text: str, label: str) -> Optional[float]:
    """A signed figure from the ACCOUNT SUMMARY box ("Payment, Credits -$344.77").
    Same line only, so a heading never borrows the next line's number."""
    m = re.search(label + r'[ \t]*([+-]?)\$?([\d,]+\.\d{2})', text, re.I)
    if not m:
        return None
    v = money(m.group(2))
    return -v if m.group(1) == '-' else v


def reconcile_chase_cc(txns: list[dict], text: str) -> ReconcileResult:
    """Statement sign: charges positive. Everything the summary adds to the
    balance (purchases, cash advances, balance transfers, fees, interest) must
    equal the charge rows, the payments and credits the credit rows, and the
    two balances their difference."""
    adds = [_chase_summary(text, rx) for rx in (r'Purchases', r'Cash\s+Advances', r'Balance\s+Transfers',
                                                r'Fees\s+Charged', r'Interest\s+Charged')]
    credits = _chase_summary(text, r'Payment,\s*Credits')
    return reconcile_card_totals(
        txns,
        previous_balance=_chase_summary(text, r'Previous\s+Balance'),
        new_balance=_chase_summary(text, r'New\s+Balance'),
        purchases=round(sum(a for a in adds if a), 2) if adds[0] is not None else None,
        payments=abs(credits) if credits is not None else None,
    )


def reconcile_card_totals(txns: list[dict], *, previous_balance: Optional[float],
                          new_balance: Optional[float], purchases: Optional[float],
                          payments: Optional[float]) -> ReconcileResult:
    """
    The credit-card arithmetic, on whichever printed totals were found.
    `txns` are in statement sign (charges positive). `purchases` is everything
    the statement adds to the balance (purchases plus any fees and interest it
    lists as rows); `payments` everything it takes off.
    """
    charges = round(sum(t['amount'] for t in txns if t['amount'] > 0), 2)
    credits = round(-sum(t['amount'] for t in txns if t['amount'] < 0), 2)
    net = round(charges - credits, 2)
    prev_bal, new_bal = previous_balance, new_balance

    checks: list[ReconcileCheck] = []
    if prev_bal is not None and new_bal is not None:
        checks.append(ReconcileCheck("net change", round(new_bal - prev_bal, 2), net))
    if purchases is not None:
        checks.append(ReconcileCheck("purchases", purchases, charges))
    if payments is not None:
        checks.append(ReconcileCheck("payments & credits", payments, credits))

    if not checks:
        return ReconcileResult.unverifiable(
            "no readable summary totals (Previous/New Balance, Purchases, Payments)"
        )
    return ReconcileResult(checked=True, checks=checks)


# ── Generic floor: the net for formats nobody has written a parser for ────────

# A date and a trailing amount on the same line is the universal shape of a
# transaction row, whatever the layout.
_TXN_SHAPED_RE = re.compile(r'\d{1,2}\s*[/.]\s*\d{1,2}.*?[\d,]+\.\d{2}\s*$')
_MIN_SHAPED_LINES = 3


def looks_like_it_has_transactions(text: str) -> int:
    """How many lines look like transaction rows, regardless of format."""
    return sum(1 for l in text.splitlines() if _TXN_SHAPED_RE.search(l.strip()))


def reconcile_generic(txns: list[dict], text: str) -> ReconcileResult:
    """
    Last line of defence for a format with no known summary block.

    Cannot prove a parse is *complete*, but it can prove one is *broken*: a
    document full of transaction-shaped lines that yielded nothing is a parser
    failure, not an empty statement. This is the check that would have caught
    the March, May and July statements before anyone wrote a CC parser at all.
    """
    shaped = looks_like_it_has_transactions(text)
    if txns:
        return ReconcileResult.unverifiable("format has no summary totals to check against")
    if shaped >= _MIN_SHAPED_LINES:
        return ReconcileResult(
            checked=True,
            checks=[ReconcileCheck("transaction rows", float(shaped), 0.0)],
            reason=f"{shaped} lines look like transactions but none were parsed",
        )

    # A quiet month can be proven rather than assumed: if the statement opened
    # and closed on the same balance, no money moved, so zero transactions is
    # the correct reading. That distinguishes a real empty month from a
    # statement we simply failed to read, which is what makes it safe to store.
    opening = _find_amount(text, r'Beginning\s+Balance\s*:?\s*\$?(-?[\d,]+\.\d{2})')
    closing = _find_amount(text, r'Ending\s+Balance\s*:?\s*\$?(-?[\d,]+\.\d{2})')
    if opening is not None and closing is not None:
        return ReconcileResult(
            checked=True,
            checks=[ReconcileCheck("balance change", 0.0, round(closing - opening, 2))],
            reason="no transactions, and the balance did not move",
        )

    return ReconcileResult.unverifiable("no transactions found and none apparent in the text")
