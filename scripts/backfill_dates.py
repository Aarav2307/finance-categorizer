#!/usr/bin/env python3
"""
Restore real transaction dates in history/ by re-parsing the source statements.

Why this exists
---------------
Eight uploads in history/ were ingested before the parser extracted dates, so
every row in them has `date: null` — 390 of 749 transactions, 52% of the data,
$77,788 of activity invisible to any month view. At read time the app papered
over this by stamping every row in such a file with YYYY-MM-01 from its label,
which is worse than missing: it makes seven genuinely distinct transfers look
like one transaction repeated seven times, and it defeats duplicate detection.

The source PDFs are still on disk and the parser now extracts full dates
(MM/DD/YYYY, with the year read off the statement itself), so the real dates
are recoverable.

Safety
------
history/ is not tracked by git, so this takes its own timestamped backup before
writing. It is a dry run unless you pass --apply.

A file is only rewritten when the re-parse matches the stored upload exactly:
same transaction count, and the same (amount, description) at every position.
Anything less and that file is skipped and reported — a partial or reordered
match means the assumption behind positional backfill does not hold, and
guessing would corrupt real financial data.

Usage
-----
    python scripts/backfill_dates.py            # dry run, shows what it would do
    python scripts/backfill_dates.py --apply    # take a backup, then write
"""

import argparse
import json
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import paths  # noqa: E402

from main import parse_pdf, parse_csv  # noqa: E402

HISTORY_DIR = paths.data_path("history")
STATEMENTS_DIR = paths.STATEMENTS_DIR


def find_source(label: str) -> Path | None:
    """
    Locate the statement a stored upload came from, by its label.

    Labels look like "UWCU Mar 2026" / "Chase Oct 2025"; filenames are the same
    stem, sometimes with a doubled extension ("UWCU Mar 2026.pdf.pdf"). Match on
    a normalised stem so both survive.
    """
    if not label:
        return None
    want = re.sub(r'[^a-z0-9]', '', label.lower())
    if not want:
        return None
    for path in STATEMENTS_DIR.rglob('*'):
        if path.suffix.lower() not in ('.pdf', '.csv'):
            continue
        stem = re.sub(r'\.pdf$', '', path.name, flags=re.I)
        stem = re.sub(r'[^a-z0-9]', '', Path(stem).stem.lower())
        if stem == want:
            return path
    return None


def reparse(path: Path) -> list[dict]:
    content = path.read_bytes()
    if path.suffix.lower() == '.csv':
        return [
            {'description': t.get('desc', ''), 'amount': t.get('amount'), 'date': t.get('date')}
            for t in parse_csv(content)
        ]
    return parse_pdf(content)


_FALLBACK_DATE_RE = re.compile(r'^\d{4}-\d{2}-01$')


def needs_backfill(txns: list[dict]) -> list[dict]:
    """
    Rows whose dates are missing *or fabricated*.

    Two failure modes, and the second is the nastier one. Uploads ingested
    before date extraction have date: null. But the read-time fallback that
    stamped YYYY-MM-01 from the upload label was persisted whenever a PATCH
    wrote the file back — so those rows now carry a date that looks real and
    is not. UWCU Apr 2026 has 93 rows all dated 2026-04-01, which is why seven
    distinct transfers appeared to be one transaction repeated seven times.

    Signature: every row in the file shares one identical YYYY-MM-01 date.
    A real statement never has all its activity on the 1st.
    """
    if not txns:
        return []
    missing = [t for t in txns if not t.get('date')]
    if missing:
        return missing
    dates = {str(t.get('date')) for t in txns}
    if len(dates) == 1 and _FALLBACK_DATE_RE.match(next(iter(dates))):
        return list(txns)
    return []


def rows_align(stored: list[dict], fresh: list[dict]) -> tuple[bool, str]:
    """Positional backfill is only safe if both sides describe the same rows."""
    if len(stored) != len(fresh):
        return False, f"count mismatch: stored {len(stored)} vs reparsed {len(fresh)}"
    for i, (s, f) in enumerate(zip(stored, fresh)):
        if round(float(s.get('amount', 0)), 2) != round(float(f.get('amount', 0)), 2):
            return False, f"amount differs at row {i}: {s.get('amount')} vs {f.get('amount')}"
        if (s.get('description') or '').strip() != (f.get('description') or '').strip():
            return False, f"description differs at row {i}"
    return True, ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--apply', action='store_true', help='write changes (default: dry run)')
    args = ap.parse_args()

    files = sorted(HISTORY_DIR.glob('*.json'))
    planned: list[tuple[Path, dict, int]] = []
    skipped: list[tuple[str, str]] = []

    for path in files:
        data = json.load(open(path))
        txns = data.get('transactions', [])
        dateless = needs_backfill(txns)
        if not dateless:
            continue

        label = data.get('label', '')
        src = find_source(label)
        if src is None:
            skipped.append((label or path.name, 'no matching source statement found'))
            continue

        try:
            fresh = reparse(src)
        except Exception as e:  # noqa: BLE001 — report, never abort the whole run
            skipped.append((label, f'reparse failed: {e}'))
            continue

        ok, why = rows_align(txns, fresh)
        if not ok:
            skipped.append((label, why))
            continue

        # Overwrite unconditionally: a fabricated YYYY-MM-01 must be replaced,
        # not preserved. rows_align has already proven these are the same rows.
        for stored_txn, fresh_txn in zip(txns, fresh):
            if fresh_txn.get('date'):
                stored_txn['date'] = fresh_txn['date']

        planned.append((path, data, len(dateless)))
        print(f"  {label:<22} {len(dateless):>3} dates recovered from {src.name}")

    for label, why in skipped:
        print(f"  SKIP {label:<18} {why}")

    total = sum(n for _, _, n in planned)
    print(f"\n{len(planned)} file(s), {total} transactions would gain real dates.")

    if not args.apply:
        print("Dry run — re-run with --apply to write.")
        return 0

    if planned:
        stamp = datetime.now().strftime('%Y%m%d%H%M%S')
        backup = paths.DATA_DIR / f'history_backup_{stamp}'
        shutil.copytree(HISTORY_DIR, backup)
        print(f"Backup written to {backup.name}/")
        import backup as backups
        print(f"Also backed up to {backups.snapshot('before-backfill-dates')}")

        for path, data, _ in planned:
            with open(path, 'w') as fh:
                json.dump(data, fh, indent=2)
        print(f"Updated {len(planned)} file(s).")

    return 0


if __name__ == '__main__':
    raise SystemExit(main())
