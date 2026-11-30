"""
Duplicate detection for statement uploads.

Nothing prevented the same statement — or the same transaction arriving via two
overlapping statements — from being counted twice. On the author's own data
that inflated Education spend from ~$19,190 to $38,381: one tuition payment
appeared in both the February and March UWCU statements, and another in both a
Chase and a UWCU statement under different descriptors.

Two independent checks, because they catch different mistakes:

  * file-level — the identical file uploaded twice (the common accident)
  * txn-level  — different files whose contents overlap (statement periods that
                 straddle a boundary, or the same ACH seen from both sides)

Matching strategy: transactions are bucketed by (date, amount), which is
already a strong identity — two charges for the exact same amount on the exact
same day are rarely distinct. The description is only used to *separate* items
that collide in that bucket, which is the case that actually matters: three
friends each Zelle-ing you $10 on the same day must not collapse into one.

Descriptions are compared by longest common prefix over the shared normalize()
from categorize.py, rather than a similarity ratio. On real data the separation
is much cleaner:

    same payment, two banks   'UWMSNBURSAROFFC -6082659738'
                              'UWMSNBURSAROFFC WEB ID: MSNE00000'  → 16 chars
    two different people      'ZELLE Riya Kapoor'
                              'ZELLE Avery CHA'                   →  6 chars

Nothing here deletes anything. Duplicates are reported so the user decides —
silently dropping a row the user believes they uploaded is a worse failure than
showing it twice.
"""

import hashlib
import re
from typing import Iterable, Optional

from categorize import normalize

# Two descriptions in the same (date, amount) bucket are the same transaction
# if they agree on at least this many leading characters.
_MIN_COMMON_PREFIX = 10


def file_hash(content: bytes) -> str:
    """SHA-256 of the raw upload — identical bytes mean an identical statement."""
    return hashlib.sha256(content).hexdigest()


def _norm_date(date: Optional[str]) -> str:
    """
    Reduce a date to YYYY-MM-DD so MM/DD/YYYY and YYYY-MM-DD forms of the same
    day bucket together. Undated rows collapse to '?' and can still match on
    amount plus description.
    """
    if not date:
        return '?'
    s = str(date).strip()
    m = re.match(r'^(\d{1,2})/(\d{1,2})/(\d{4})$', s)
    if m:
        return f"{m.group(3)}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"
    m = re.match(r'^(\d{4})-(\d{1,2})-(\d{1,2})', s)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    return s


def _desc_of(t: dict) -> str:
    return t.get('description') or t.get('desc') or ''


def bucket_key(t: dict) -> tuple[str, float]:
    """The (date, amount) identity a transaction is filed under."""
    return (_norm_date(t.get('date')), round(float(t.get('amount', 0) or 0), 2))


def _common_prefix_len(a: str, b: str) -> int:
    n = min(len(a), len(b))
    i = 0
    while i < n and a[i] == b[i]:
        i += 1
    return i


# Chase writes the posting date into every descriptor: "Card Purchase 10/18
# Chipotle …". That is 20 characters of boilerplate shared by every Chase row
# on a given day, which alone clears the common-prefix bar — so a Chipotle and
# a Taco Bell charged the same amount on the same date were being called the
# same transaction. It is bank formatting, not identity, so it goes before the
# comparison.
_BANK_DATE_PREFIX_RE = re.compile(r'^CARD\s+PURCHASE\s+\d{1,2}/\d{1,2}\s+')


def _comparable(t: dict) -> str:
    return _BANK_DATE_PREFIX_RE.sub('', normalize(_desc_of(t)))


def same_transaction(a: dict, b: dict) -> bool:
    """
    True when two transactions in the same (date, amount) bucket describe the
    same real-world payment.

    When both came from a bank download (OFX), the bank's own transaction ID
    decides outright: equal IDs are certainly the same row, and different IDs
    are two real charges however alike they look.
    """
    if a.get('fitid') and b.get('fitid'):
        return a['fitid'] == b['fitid']
    na, nb = _comparable(a), _comparable(b)
    if na == nb:
        return True
    return _common_prefix_len(na, nb) >= _MIN_COMMON_PREFIX


def build_index(transactions: Iterable[dict]) -> dict[tuple[str, float], list[dict]]:
    """Bucket existing transactions by (date, amount) for cheap lookup."""
    index: dict[tuple[str, float], list[dict]] = {}
    for t in transactions:
        index.setdefault(bucket_key(t), []).append(t)
    return index


def find_duplicates(
    incoming: list[dict],
    index: dict[tuple[str, float], list[dict]],
) -> list[dict]:
    """
    Report which incoming rows already exist in history.

    Matching is **one-to-one**: each existing transaction can absorb at most one
    incoming row. This matters because repeated identical charges are real —
    the April UWCU statement genuinely contains two $1,250 transfers to savings
    on 04/10. If history holds two and the upload brings two, that is two
    duplicates; if the upload brings three, only two are duplicates and the
    third is new.

    Returns one entry per duplicate; indices let the caller show the user
    exactly which rows are affected. Nothing is deleted here.

    NOTE: only meaningful against transactions with real dates. Rows carrying
    the legacy YYYY-MM-01 label fallback all collapse into one bucket and will
    look like duplicates of each other — see scripts/backfill_dates.py.
    """
    consumed: set[int] = set()
    found = []
    for i, t in enumerate(incoming):
        for existing in index.get(bucket_key(t), []):
            eid = id(existing)
            if eid in consumed:
                continue
            if same_transaction(t, existing):
                consumed.add(eid)
                found.append({
                    'index':       i,
                    'description': _desc_of(t),
                    'amount':      round(float(t.get('amount', 0) or 0), 2),
                    'date':        t.get('date'),
                })
                break
    return found
