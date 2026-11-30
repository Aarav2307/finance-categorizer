"""
OFX / QFX statement downloads ("Download for Quicken", "Web Connect").

Almost every US bank offers this export, so one reader covers banks nobody has
written a PDF parser for. It is the bank's own machine-readable data, not text
scraped off a printed page, which makes it the most reliable way in.

Two versions exist in the wild and both are handled by one tolerant reader:

  * OFX 1.x — SGML. Leaf tags are usually left unclosed:  <TRNAMT>-12.50
  * OFX 2.x — XML. Every tag is closed:                   <TRNAMT>-12.50</TRNAMT>

QFX is OFX with an Intuit header block added; nothing here needs to care.

Signs: OFX states amounts from the account holder's side — money out is
negative — for bank accounts and credit cards alike. That is already this
app's convention, so nothing is flipped. (A PDF card statement is the
opposite, which is why those formats declare flip_sign.)

Proof of completeness: OFX carries a closing balance but no opening one, so the
balance arithmetic the PDF formats use isn't possible. What *can* be proved is
that every <STMTTRN> block in the file became a row: a block whose amount or
date can't be read is a failure, never a silent skip.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from typing import Optional

import formats

_STMTTRN_RE = re.compile(r'<STMTTRN>(.*?)(?=</STMTTRN>|<STMTTRN>|</BANKTRANLIST>|\Z)', re.S | re.I)
_CHARSET_RE = re.compile(r'CHARSET\s*:\s*([\w-]+)', re.I)
_XML_ENCODING_RE = re.compile(r'<\?xml[^>]*encoding\s*=\s*["\']([\w-]+)', re.I)


@dataclass
class OfxStatement:
    transactions: list[dict] = field(default_factory=list)
    block_count: int = 0                     # <STMTTRN> blocks in the file
    unreadable: list[str] = field(default_factory=list)   # why each bad block failed
    account_type: Optional[str] = None       # "credit_card" | "bank"
    account_last4: Optional[str] = None
    start: Optional[str] = None              # MM/DD/YYYY
    end: Optional[str] = None
    ledger_balance: Optional[float] = None


def _decode(content: bytes) -> str:
    head = content[:2000].decode('ascii', errors='ignore')
    declared = None
    m = _XML_ENCODING_RE.search(head) or _CHARSET_RE.search(head)
    if m:
        declared = m.group(1).lower()
        # OFX 1.x writes "CHARSET:1252", meaning Windows-1252.
        if declared.isdigit():
            declared = f"cp{declared}"
        if declared in ('none', 'iso-8859-1', 'latin-1', 'latin1'):
            declared = 'cp1252'   # a superset; banks label cp1252 text this way
    for enc in filter(None, (declared, 'utf-8-sig', 'cp1252')):
        try:
            return content.decode(enc)
        except (LookupError, UnicodeDecodeError):
            continue
    return content.decode('utf-8', errors='replace')


def _tag(block: str, name: str) -> Optional[str]:
    """A leaf tag's value, closed (XML) or not (SGML). Entities decoded."""
    m = re.search(rf'<{name}>([^<\r\n]*)', block, re.I)
    if not m:
        return None
    value = html.unescape(m.group(1)).strip()
    return value or None


def ofx_date(raw: Optional[str]) -> Optional[str]:
    """'20261103120000.000[-6:CST]' → '11/03/2026'. None if unreadable."""
    if not raw:
        return None
    m = re.match(r'\s*(\d{4})(\d{2})(\d{2})', raw)
    if not m:
        return None
    y, mo, d = (int(g) for g in m.groups())
    if not (1 <= mo <= 12 and 1 <= d <= 31):
        return None
    return f"{mo:02d}/{d:02d}/{y:04d}"


def _amount(raw: Optional[str]) -> Optional[float]:
    if raw is None:
        return None
    # Some European-locale exports write a decimal comma: "-12,50".
    s = raw.replace(' ', '')
    if re.fullmatch(r'[+-]?\d+,\d{1,2}', s):
        s = s.replace(',', '.')
    try:
        return round(float(s), 2)
    except ValueError:
        return None


# OFX 1.x caps NAME at 32 characters. Chase fills it to the limit and carries
# the rest into MEMO, cutting wherever character 32 falls — mid-word too:
#     NAME 'BOOK TRANSFER CREDIT B/O: INDUSI'   MEMO 'ND BANK LIMITED MUMBAI MH INDIA'
#     NAME 'UWMSNBURSAROFFC  6082659738 0001'   MEMO '234567      WEB ID: MSNE000000'
_NAME_LIMIT = 32
# Chase card purchases end MEMO with the purchase date ('10/21'). The PDF
# prints it *before* the merchant, where clean.py already removes it; at the
# end it blocks the city/state strip and splits the merchant's cache key.
_TRAILING_DATE_RE = re.compile(r'\s*\b\d{2}/\d{2}\s*$')


def _description(block: str) -> Optional[str]:
    name, memo = _tag(block, 'NAME'), _tag(block, 'MEMO')
    if memo:
        memo = _TRAILING_DATE_RE.sub('', memo)
    if name and memo and memo.upper() not in name.upper():
        # A full-length NAME was cut off, so MEMO continues it directly —
        # joining with a space would split '0001234567' into '0006 234567'.
        # (Occasionally the cut fell between words — 'CHARLOTTE' + 'NC' — and
        # this glues them; that costs a display space, never a cache key.)
        joined = name + memo if len(name) == _NAME_LIMIT else f"{name} {memo}"
        return re.sub(r'\s{2,}', ' ', joined)
    desc = name or memo or _tag(block, 'PAYEE')
    return re.sub(r'\s{2,}', ' ', desc) if desc else None


def is_ofx(content: bytes) -> bool:
    head = content[:4000].decode('ascii', errors='ignore').upper()
    return 'OFXHEADER' in head or '<OFX>' in head


def parse_ofx(content: bytes) -> OfxStatement:
    text = _decode(content)
    stmt = OfxStatement()

    if re.search(r'<CCACCTFROM>', text, re.I):
        stmt.account_type = 'credit_card'
    elif re.search(r'<BANKACCTFROM>', text, re.I):
        stmt.account_type = 'bank'
    acct = _tag(text, 'ACCTID')
    if acct:
        stmt.account_last4 = re.sub(r'\D', '', acct)[-4:] or None

    tranlist = re.search(r'<BANKTRANLIST>(.*?)(?:</BANKTRANLIST>|\Z)', text, re.S | re.I)
    if tranlist:
        stmt.start = ofx_date(_tag(tranlist.group(1), 'DTSTART'))
        stmt.end = ofx_date(_tag(tranlist.group(1), 'DTEND'))
    ledger = re.search(r'<LEDGERBAL>(.*?)(?:</LEDGERBAL>|<AVAILBAL>|\Z)', text, re.S | re.I)
    if ledger:
        stmt.ledger_balance = _amount(_tag(ledger.group(1), 'BALAMT'))

    for n, m in enumerate(_STMTTRN_RE.finditer(text), start=1):
        stmt.block_count += 1
        block = m.group(1)
        amount = _amount(_tag(block, 'TRNAMT'))
        date = ofx_date(_tag(block, 'DTPOSTED')) or ofx_date(_tag(block, 'DTUSER'))
        desc = _description(block)
        problems = [what for what, ok in (("amount", amount is not None),
                                          ("date", date is not None),
                                          ("description", bool(desc))) if not ok]
        if problems:
            stmt.unreadable.append(f"transaction {n}: no readable {', '.join(problems)}")
            continue
        row = {"description": desc, "amount": amount, "date": date}
        fitid = _tag(block, 'FITID')
        if fitid:
            row["fitid"] = fitid
        stmt.transactions.append(row)
    return stmt


def reconcile_ofx(stmt: OfxStatement) -> formats.ReconcileResult:
    """Every transaction block in the file became a row — nothing dropped."""
    if stmt.block_count == 0:
        return formats.ReconcileResult.unverifiable("the file lists no transactions")
    result = formats.ReconcileResult(
        checked=True,
        checks=[formats.ReconcileCheck(
            "transactions read", float(stmt.block_count), float(len(stmt.transactions)),
            unit="count")],
        reason=("; ".join(stmt.unreadable) if stmt.unreadable
                else "OFX has no opening balance, so totals can't be cross-checked; "
                     "every transaction in the file was read"),
    )
    return result
