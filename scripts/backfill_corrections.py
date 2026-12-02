"""
One-off: recover the corrections made before /correct started logging them.

/correct overwrites the cache entry with the corrected category, discarding
what the categorizer had guessed. The guess survives only because history/*.json
still stores the category as it was originally assigned — so diffing history
against the current cache reconstructs the before-and-after pairs.

These are written with origin="reconstructed" because they are lower fidelity
than a logged correction: there is no timestamp, and a disagreement cannot
distinguish "the model was wrong" from "I changed my mind three months later."

Idempotent — reconstructed entries are rebuilt from scratch on each run, and
entries logged live are left untouched.

    python3 scripts/backfill_corrections.py [--write]
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import paths  # noqa: E402

from categorize import normalize  # noqa: E402

HISTORY_DIR = paths.data_path("history")
CACHE_PATH = paths.data_path("cache.json")
LOG_PATH = paths.data_path("corrections_log.json")


def _cache_category(entry):
    return entry["category"] if isinstance(entry, dict) else entry


def reconstruct(history_dir: Path, cache: dict) -> list[dict]:
    seen: set[tuple] = set()
    found = []
    for path in sorted(history_dir.glob("*.json")):
        try:
            data = json.loads(path.read_text())
        except (json.JSONDecodeError, OSError):
            continue
        for t in data.get("transactions", []):
            desc = t.get("description", "")
            key = normalize(desc)
            if key not in cache:
                continue
            corrected = _cache_category(cache[key])
            predicted = t.get("category")
            if not predicted or predicted == corrected:
                continue
            # One entry per (description, before, after) — the same correction
            # shows up once per transaction it touched.
            ident = (key, predicted, corrected)
            if ident in seen:
                continue
            seen.add(ident)
            found.append({
                "key":         key,
                "description": desc,
                "predicted":   predicted,
                "corrected":   corrected,
                "source":      t.get("source"),
                "confidence":  t.get("confidence"),
                "at":          None,
                "origin":      "reconstructed",
            })
    return found


def main() -> None:
    write = "--write" in sys.argv
    cache = json.loads(CACHE_PATH.read_text()) if CACHE_PATH.exists() else {}
    rebuilt = reconstruct(HISTORY_DIR, cache)

    existing = json.loads(LOG_PATH.read_text()) if LOG_PATH.exists() else []
    logged = [c for c in existing if c.get("origin") != "reconstructed"]
    merged = logged + rebuilt

    from collections import Counter
    by_source = Counter(c.get("source") for c in rebuilt)
    print(f"reconstructed {len(rebuilt)} corrections from {HISTORY_DIR.name}/")
    for src, n in by_source.most_common():
        print(f"    {src or 'unknown':12s} {n}")
    print(f"kept {len(logged)} already-logged; total would be {len(merged)}")

    if not write:
        print("\ndry run — pass --write to save")
        return
    LOG_PATH.write_text(json.dumps(merged, indent=2))
    print(f"\nwrote {LOG_PATH.name}")


if __name__ == "__main__":
    main()
