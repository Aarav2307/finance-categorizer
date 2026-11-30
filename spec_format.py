"""
Statement layouts described as data instead of code.

Every format in formats.py / main.py is hand-written Python, so each new bank
has meant new code. A *spec* describes a layout as JSON — how to recognise it,
what a transaction line looks like, where the printed totals are — and this
module turns it into the same StatementFormat the hand-written ones are, with
the same non-negotiable: a spec must say how its parse is proven complete
against the statement's own totals, and a parse that doesn't add up is refused
exactly like any other.

That is what makes it safe for a spec to be written by someone (or, later,
something) other than the person who wrote the parser engine: a wrong spec
can fail to read a statement, but it can't get numbers saved that the
statement contradicts.

    {
      "name": "chase_credit_card",
      "kind": "credit_card",                       # or "bank"
      "detect": {"all": ["chase\\\\.com", "ACCOUNT\\\\s+ACTIVITY"], "none": []},
      "strip":  ["…text removed before parsing…"],
      "interleaved": [{"span": "\\*end\\*(.*?)detail", "word": "transaction"}],
      "row":    "^(?P<month>\\\\d{2})/(?P<day>\\\\d{2})\\\\s+(?P<description>.+?)\\\\s+(?P<amount>-?[\\\\d,]*\\\\.\\\\d{2})$",
      "skip":   ["…lines that match row but aren't transactions…"],
      "charges_are": "positive",                   # how money OUT is printed
      "totals": {"previous_balance": "…(amount)…", "new_balance": "…",
                 "purchases": "…", "payments": "…"}
    }

  row      named groups month, day, description, amount; optional year, balance
  interleaved  a page footer drawn over a transaction line, so the PDF text
           mixes them letter by letter: within `span`'s group, the letters of
           `word` are removed in order and everything else is kept
  totals   each pattern's first group (or group "amount") is the figure
           credit_card: previous_balance, new_balance, purchases, payments
           bank:        opening_balance, closing_balance
  All patterns are matched case-insensitively; row is matched per line.

Check a spec against a real statement while writing it:

    python spec_format.py check learned_formats/x.json "Statements/X/X Nov 2026.pdf"
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Optional

import formats
from store import DataFileError, read_json

MAX_PATTERN_LEN = 500
MAX_LINE_LEN = 400        # longer lines are not matched: bounds a bad pattern's cost

_KINDS = {
    "credit_card": {"previous_balance", "new_balance", "purchases", "payments"},
    "bank": {"opening_balance", "closing_balance"},
}
_REQUIRED_GROUPS = {"month", "day", "description", "amount"}
_OPTIONAL_GROUPS = {"year", "balance"}


class SpecError(ValueError):
    """A spec that can't be used, with the reason."""


# ── Amounts ───────────────────────────────────────────────────────────────────

_AMOUNT_RE = re.compile(
    r'^(?P<lead>[-+])?\s*(?P<open>\()?\s*(?P<lead2>-)?\$?\s*'
    r'(?P<num>\d[\d,]*(?:\.\d+)?|\.\d+)\s*(?P<close>\))?\s*(?P<trail>-|CR)?$',
    re.I,
)


def parse_amount(raw: Optional[str]) -> Optional[float]:
    """
    A printed amount in any of the usual styles, negative when marked so:
    '1,234.56'  '-1,234.56'  '1,234.56-'  '(1,234.56)'  '$1,234.56'  '1,234.56 CR'  '.85-'
    """
    if raw is None:
        return None
    m = _AMOUNT_RE.match(raw.strip())
    if not m:
        return None
    value = float(m.group('num').replace(',', ''))
    negative = bool(m.group('lead') == '-' or m.group('lead2') or m.group('open') or m.group('trail'))
    if bool(m.group('open')) != bool(m.group('close')):
        return None
    return round(-value if negative else value, 2)


# ── Overlapping text ──────────────────────────────────────────────────────────

def strip_interleaved(line: str, span: re.Pattern, word: str) -> str:
    """
    Remove a footer whose letters are interleaved with a real line's.

    When a page footer and the next page's first row are drawn at the same
    spot, the extracted text mixes them character by character:

        *end*transac1tion detail0/20 Card Purchase 10/20 ...      (the "1" of 10/20)

    Inside `span`'s first group the letters of `word` are consumed in order;
    every other character is kept. If they don't spell `word`, the line is
    returned untouched rather than guessed at.
    """
    m = span.search(line)
    if not m:
        return line
    kept: list[str] = []
    i = 0
    for ch in m.group(1):
        if i < len(word) and ch.lower() == word[i].lower():
            i += 1
        elif not ch.isspace():
            kept.append(ch)
    if i != len(word):
        return line
    return (line[:m.start()] + "".join(kept) + line[m.end():]).strip()


# ── Validation ────────────────────────────────────────────────────────────────

def _compile(pattern, where: str, flags=re.I) -> re.Pattern:
    if not isinstance(pattern, str) or not pattern:
        raise SpecError(f"{where}: must be a non-empty pattern")
    if len(pattern) > MAX_PATTERN_LEN:
        raise SpecError(f"{where}: pattern is over {MAX_PATTERN_LEN} characters")
    try:
        return re.compile(pattern, flags)
    except re.error as e:
        raise SpecError(f"{where}: {e}") from e


def _patterns(spec: dict, key: str) -> list[re.Pattern]:
    value = spec.get(key, [])
    if not isinstance(value, list):
        raise SpecError(f"{key}: must be a list of patterns")
    return [_compile(p, f"{key}[{i}]") for i, p in enumerate(value)]


class _Spec:
    """A validated spec, compiled."""

    def __init__(self, spec: dict):
        if not isinstance(spec, dict):
            raise SpecError("a spec must be a JSON object")
        self.name = spec.get("name")
        if not isinstance(self.name, str) or not re.fullmatch(r'[a-z0-9_]{2,60}', self.name):
            raise SpecError("name: 2–60 characters of a–z, 0–9 and _")

        self.kind = spec.get("kind")
        if self.kind not in _KINDS:
            raise SpecError(f"kind: must be one of {sorted(_KINDS)}")

        self.charges_are = spec.get("charges_are")
        if self.charges_are not in ("positive", "negative"):
            raise SpecError('charges_are: must be "positive" or "negative" (how money out is printed)')

        detect = spec.get("detect")
        if not isinstance(detect, dict) or not detect.get("all"):
            raise SpecError("detect.all: at least one pattern that identifies this statement")
        self.detect_all = _patterns(detect, "all")
        self.detect_none = _patterns(detect, "none")
        self.strip = _patterns(spec, "strip")
        self.skip = _patterns(spec, "skip")
        inter = spec.get("interleaved", [])
        if not isinstance(inter, list):
            raise SpecError("interleaved: must be a list")
        self.interleaved = []
        for i, item in enumerate(inter):
            if not isinstance(item, dict) or not isinstance(item.get("word"), str) or not item["word"]:
                raise SpecError(f"interleaved[{i}]: needs a span pattern and a word")
            span = _compile(item.get("span"), f"interleaved[{i}].span")
            if span.groups < 1:
                raise SpecError(f"interleaved[{i}].span: needs a group around the tangled text")
            self.interleaved.append((span, item["word"]))

        self.row = _compile(spec.get("row"), "row")
        groups = set(self.row.groupindex)
        missing = _REQUIRED_GROUPS - groups
        if missing:
            raise SpecError(f"row: missing named group(s) {', '.join(sorted(missing))}")
        unknown = groups - _REQUIRED_GROUPS - _OPTIONAL_GROUPS
        if unknown:
            raise SpecError(f"row: unknown named group(s) {', '.join(sorted(unknown))}")
        self.has_balance = "balance" in groups

        totals = spec.get("totals", {})
        if not isinstance(totals, dict):
            raise SpecError("totals: must be an object")
        allowed = _KINDS[self.kind]
        extra = set(totals) - allowed
        if extra:
            raise SpecError(f"totals: {', '.join(sorted(extra))} not used for kind {self.kind!r} "
                            f"(expected {', '.join(sorted(allowed))})")
        self.totals = {k: _compile(v, f"totals.{k}") for k, v in totals.items()}

        # The rule every format lives by: say how a parse is proven complete.
        t = self.totals
        if self.kind == "credit_card":
            provable = ({"previous_balance", "new_balance"} <= t.keys()
                        or "purchases" in t or "payments" in t)
        else:
            provable = {"opening_balance", "closing_balance"} <= t.keys() or self.has_balance
        if not provable:
            raise SpecError(
                "totals: nothing to check the parse against — a credit card needs previous and "
                "new balance (or purchases/payments); a bank needs opening and closing balance "
                "(or a balance group in row)")

    # ── The three functions a StatementFormat needs ──

    def detect(self, text: str) -> bool:
        return (all(p.search(text) for p in self.detect_all)
                and not any(p.search(text) for p in self.detect_none))

    def _clean(self, text: str) -> str:
        for p in self.strip:
            text = p.sub('', text)
        return text

    def _rows(self, text: str):
        """(row, printed balance or None) for each transaction line."""
        for line in self._clean(text).splitlines():
            for span, word in self.interleaved:
                line = strip_interleaved(line, span, word)
            line = line.strip()
            if not line or len(line) > MAX_LINE_LEN:
                continue
            m = self.row.search(line)
            if not m or any(p.search(line) for p in self.skip):
                continue
            amount = parse_amount(m.group("amount"))
            month, day = int(m.group("month")), int(m.group("day"))
            desc = re.sub(r'\s+', ' ', m.group("description")).strip()
            if amount is None or not desc or not (1 <= month <= 12 and 1 <= day <= 31):
                continue   # reconciliation reports the money this leaves out
            date = f"{month:02d}/{day:02d}"
            year = m.groupdict().get("year")
            if year:
                date += f"/{int(year) + 2000 if len(year) == 2 else int(year)}"
            balance = parse_amount(m.group("balance")) if self.has_balance else None
            yield {"description": desc, "amount": amount, "date": date}, balance

    def parse(self, text: str) -> list[dict]:
        return [row for row, _ in self._rows(text)]

    def _total(self, text: str, key: str) -> Optional[float]:
        p = self.totals.get(key)
        m = p.search(self._clean(text)) if p else None
        if not m:
            return None
        raw = m.groupdict().get("amount") or (m.group(1) if m.re.groups else m.group(0))
        return parse_amount(raw)

    def reconcile(self, txns: list[dict], text: str) -> formats.ReconcileResult:
        # txns arrive in statement sign. Normalise so money OUT is positive.
        out_sign = 1 if self.charges_are == "positive" else -1
        spend = [{**t, "amount": t["amount"] * out_sign} for t in txns]

        if self.kind == "credit_card":
            amt = lambda k: (abs(v) if (v := self._total(text, k)) is not None and k in
                             ("purchases", "payments") else v)
            return formats.reconcile_card_totals(
                spend, previous_balance=amt("previous_balance"), new_balance=amt("new_balance"),
                purchases=amt("purchases"), payments=amt("payments"))

        checks: list[formats.ReconcileCheck] = []
        opening, closing = self._total(text, "opening_balance"), self._total(text, "closing_balance")
        money_in = round(-sum(t["amount"] for t in spend), 2)
        if opening is not None and closing is not None:
            checks.append(formats.ReconcileCheck("net change", round(closing - opening, 2), money_in))
        if self.has_balance:
            prev = opening
            for row, printed in self._rows(text):
                if printed is None:
                    continue
                if prev is not None:
                    expected = round(prev - row["amount"] * out_sign, 2)
                    checks.append(formats.ReconcileCheck(
                        f"running balance at {row['date']} {row['description'][:30]}", printed, expected))
                prev = printed
        if not checks:
            return formats.ReconcileResult.unverifiable("none of this statement's totals could be found")
        return formats.ReconcileResult(checked=True, checks=checks)


def build_format(spec: dict) -> formats.StatementFormat:
    """A StatementFormat from a spec. Raises SpecError if the spec can't be used."""
    s = _Spec(spec)
    return formats.StatementFormat(
        name=f"learned:{s.name}",
        detect=s.detect,
        parse=s.parse,
        reconcile=s.reconcile,
        flip_sign=(s.charges_are == "positive"),
    )


def load_learned_formats(folder: Path) -> tuple[list[formats.StatementFormat], list[str]]:
    """
    Every usable spec in `folder`, sorted by file name, plus a reason for each
    one skipped. Skipping is the safe failure: a statement no format claims is
    refused as unreadable, never saved with wrong numbers.
    """
    found, problems = [], []
    for path in sorted(Path(folder).glob("*.json")) if Path(folder).is_dir() else []:
        try:
            found.append(build_format(read_json(path)))
        except (DataFileError, SpecError) as e:
            problems.append(f"{path.name}: {e}")
    return found, problems


# ── Command line: try a spec against a real statement ─────────────────────────

def _check(spec_path: str, statement_path: str) -> int:
    import main   # heavy (FastAPI, pdfplumber); only needed here

    try:
        fmt = build_format(json.loads(Path(spec_path).read_text()))
    except (SpecError, json.JSONDecodeError) as e:
        print(f"Spec can't be used: {e}")
        return 2
    text, source = main.extract_statement_text(Path(statement_path).read_bytes())
    print(f"Text: {source}, {len(text.splitlines())} lines")
    if not fmt.detect(text):
        print("Detect: NO — this spec doesn't claim the statement")
        return 1
    print("Detect: yes")
    txns = fmt.parse(text)
    print(f"Rows: {len(txns)}")
    for t in txns:
        print(f"  {t['date']:<10} {t['amount']:>10,.2f}  {t['description']}")
    recon = fmt.reconcile(txns, text)
    print(f"Reconciliation: {'OK' if recon.ok and recon.checked else 'FAILED' if recon.checked else 'not checked'}")
    for c in recon.checks:
        print(f"  {'ok  ' if c.ok else 'FAIL'} {c.describe()}")
    if not recon.checked:
        print(f"  {recon.reason}")
    return 0 if recon.ok and recon.checked else 1


if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[1] != "check":
        print("usage: python spec_format.py check SPEC.json STATEMENT.pdf")
        sys.exit(2)
    sys.exit(_check(sys.argv[2], sys.argv[3]))
