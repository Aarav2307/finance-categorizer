"""
Move everything saved under a merchant's name when merchant_key() changes.

Saved answers (cache.json), anomaly dismissals, the corrections log and the
review log of confirmed guesses are all keyed by merchant_key(). Change how that name is worked out and every one of
them silently stops matching: saved categories vanish into Review, dismissed
anomalies come back.

A new name can't be computed reliably from the old one — the old name is
already cleaned, and cleaning it again can mangle it (see
migrate_merchant_keys.py). So the mapping is taken from the real
descriptions, on both sides of the code change:

    python3 scripts/rekey_merchants.py snapshot        # BEFORE changing clean.py
    # ... change clean.py ...
    python3 scripts/rekey_merchants.py apply           # dry run: prints every change
    python3 scripts/rekey_merchants.py apply --write   # saves

A saved name no transaction uses any more (an orphan) is rewritten only by
`orphan_rule`, the specific text change being made, never by re-cleaning it.
Merges where two old names become one follow migrate_merchant_keys.migrate():
your answer beats a guess; two of your answers that disagree both go back to
Review; disagreeing guesses keep the one covering more rows.
"""

from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path
from typing import Callable, Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import paths  # noqa: E402
sys.path.insert(0, str(ROOT / "scripts"))

from clean import merchant_key  # noqa: E402
from migrate_merchant_keys import migrate  # noqa: E402
from store import read_json, write_json  # noqa: E402

SNAPSHOT_PATH = paths.data_path("rekey_snapshot.json")
HISTORY_DIR = paths.data_path("history")
CACHE_PATH = paths.data_path("cache.json")
DISMISSALS_PATH = paths.data_path("anomaly_dismissals.json")
LOG_PATH = paths.data_path("corrections_log.json")
REVIEW_LOG_PATH = paths.data_path("review_log.json")


def orphan_rule(key: str) -> str:
    """The change this migration is for, applied to a bare saved name: a known
    city followed by a state, at the end."""
    import clean
    return re.sub(r'\s+' + clean._CITIES_PAT + r'\s+(?:' + clean.US_STATES + r')\s*$', '',
                  key, flags=re.I).strip() or key


# ── Snapshot (before the code change) ─────────────────────────────────────────

def take_snapshot(history_dir: Path, log: list) -> dict:
    """{description: {"key": current merchant_key, "rows": count}}."""
    snap: dict[str, dict] = {}
    descriptions = []
    for path in sorted(Path(history_dir).glob("*.json")):
        descriptions += [t.get("description", "") for t in read_json(path, {}).get("transactions", [])]
    descriptions += [e.get("description", "") for e in log]
    for d in descriptions:
        if not d:
            continue
        entry = snap.setdefault(d, {"key": merchant_key(d), "rows": 0})
        entry["rows"] += 1
    return snap


# ── Apply (after the code change) ─────────────────────────────────────────────

def build_mapping(snapshot: dict, key_fn: Callable[[str], Optional[str]] = merchant_key):
    """
    old name → new name, for every old name a description still produces.
    Returns (mapping, counts by old name, problems). An old name whose
    descriptions now disagree about its new name is a problem, not a guess.
    """
    seen: dict[str, Counter] = {}
    counts: Counter = Counter()
    for desc, entry in snapshot.items():
        old, new = entry["key"], key_fn(desc)
        if not old:
            continue
        counts[old] += entry["rows"]
        if new:
            seen.setdefault(old, Counter())[new] += entry["rows"]
    mapping, problems = {}, []
    for old, news in seen.items():
        if len(news) > 1:
            problems.append(f"{old} now splits into {dict(news)} — kept under {news.most_common(1)[0][0]}")
        mapping[old] = news.most_common(1)[0][0]
    return mapping, counts, problems


def _new_name(old: str, mapping: dict) -> str:
    return mapping.get(old) or orphan_rule(old)


def rekey_cache(cache: dict, mapping: dict, counts: Counter):
    full = {k: _new_name(k, mapping) for k in cache}
    out, notes, dropped = migrate(cache, counts, full)
    renames = sorted((k, v) for k, v in full.items() if k != v)
    return out, renames, notes, dropped


def rekey_dismissal(key: str, mapping: dict) -> str:
    """'date|amount|NAME' or 'date|amount|NAME#n' with NAME renamed."""
    m = re.match(r'^([^|]*\|[^|]*\|)(.*?)(#\d+)?$', key)
    return f"{m.group(1)}{_new_name(m.group(2), mapping)}{m.group(3) or ''}" if m else key


def rekey_dismissals(keys: list, mapping: dict) -> list:
    out = []
    for k in keys:
        new = rekey_dismissal(k, mapping)
        if new not in out:
            out.append(new)
    return out


def rekey_log(log: list, mapping: dict) -> list:
    return [{**e, "key": _new_name(e["key"], mapping)} if e.get("key") else e for e in log]


def _category(entry):
    return entry["category"] if isinstance(entry, dict) else entry


def main() -> int:
    args = sys.argv[1:]
    if args[:1] == ["snapshot"]:
        snap = take_snapshot(HISTORY_DIR, read_json(LOG_PATH, []) + read_json(REVIEW_LOG_PATH, []))
        write_json(SNAPSHOT_PATH, snap)
        print(f"snapshot: {len(snap)} descriptions → {SNAPSHOT_PATH.name}")
        return 0
    if args[:1] != ["apply"]:
        print(__doc__)
        return 2

    write = "--write" in args
    snapshot = read_json(SNAPSHOT_PATH)
    if snapshot is None:
        print("no snapshot — run `snapshot` before changing clean.py")
        return 2
    mapping, counts, problems = build_mapping(snapshot)

    cache = read_json(CACHE_PATH, {})
    new_cache, renames, notes, dropped = rekey_cache(cache, mapping, counts)
    dismissals = read_json(DISMISSALS_PATH, [])
    new_dismissals = rekey_dismissals(dismissals, mapping)
    log = read_json(LOG_PATH, [])
    new_log = rekey_log(log, mapping)
    confirms = read_json(REVIEW_LOG_PATH, [])
    new_confirms = rekey_log(confirms, mapping)

    print(f"saved answers: {len(cache)} → {len(new_cache)}  ({len(renames)} renamed)")
    for old, new in renames:
        before, after = _category(cache[old]), _category(new_cache.get(new, {"category": "(left out — back to Review)"}))
        flag = "" if before == after else f"   category {before} → {after}"
        print(f"  {old}  →  {new}{flag}")
    for n in notes:
        print(n)
    for d in dropped:
        print(f"  dropped (names no merchant): {d}")
    for p in problems:
        print(f"  PROBLEM: {p}")

    changed_d = [(a, rekey_dismissal(a, mapping)) for a in dismissals if rekey_dismissal(a, mapping) != a]
    print(f"\nanomaly dismissals: {len(changed_d)} renamed, {len(dismissals) - len(new_dismissals)} merged")
    for a, b in changed_d:
        print(f"  {a}  →  {b}")
    changed_l = sum(1 for a, b in zip(log, new_log) if a.get("key") != b.get("key"))
    print(f"corrections log: {changed_l} of {len(log)} entries renamed")
    changed_r = sum(1 for a, b in zip(confirms, new_confirms) if a.get("key") != b.get("key"))
    print(f"review log: {changed_r} of {len(confirms)} entries renamed")

    if not write:
        print("\ndry run — nothing written. Pass --write to save.")
        return 0
    import backup
    print(f"\nbacked up first: {backup.snapshot('before-rekey-merchants').name}")
    write_json(CACHE_PATH, new_cache)
    write_json(DISMISSALS_PATH, new_dismissals)
    write_json(LOG_PATH, new_log)
    if confirms:
        write_json(REVIEW_LOG_PATH, new_confirms)
    print("\nwritten.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
