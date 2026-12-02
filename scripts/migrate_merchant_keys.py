"""
One-off: re-key cache.json from the old per-descriptor key to merchant_key.

The cache used to be keyed on categorize.normalize(), which left one merchant
spread across many entries — 17 for Canteen Vending, 6 for Chipotle. Correcting
a merchant fixed one variant and left the rest to be guessed at again. Keying on
merchant_key() collapses them, so a correction sticks everywhere.

Collapsing means collisions, and a collision is only sometimes a question:

  1. A correction you made beats a guess the model made.
  2. Two of your own corrections that disagree are a real question. Neither is
     kept — the merchant goes back to the review queue for one decision, rather
     than this script picking for you.
  3. Two guesses that disagree collapse to whichever covers more transactions,
     since neither was ever confirmed.

    python3 scripts/migrate_merchant_keys.py [--write]
"""

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import paths  # noqa: E402

from categorize import is_provisional, normalize  # noqa: E402
from clean import merchant_key  # noqa: E402

CACHE_PATH = paths.data_path("cache.json")
HISTORY_DIR = paths.data_path("history")


def _category(entry):
    return entry["category"] if isinstance(entry, dict) else entry


def _settled(entry) -> bool:
    """A bare string is a legacy confirmed entry; a dict is settled unless it
    is explicitly a remembered guess."""
    return not is_provisional(entry)


def _observed() -> tuple[Counter, dict[str, str]]:
    """
    Walk every real description in history to learn two things: how many
    transactions each old key covers (for breaking ties), and which new key
    each old key should become.

    The mapping has to come from the descriptions themselves. Re-processing an
    old key directly gives the wrong answer, because normalize() has already
    mangled the text it would need — the bank wire whose old key ends
    "INDIA-3" is "INDIA 40001-3" under the new resolver, and translating the
    key instead of the description silently loses that correction.
    """
    counts: Counter = Counter()
    mapping: dict[str, str] = {}
    for path in HISTORY_DIR.glob("*.json"):
        try:
            data = json.loads(path.read_text())
        except (json.JSONDecodeError, OSError):
            continue
        for t in data.get("transactions", []):
            desc = t.get("description", "")
            old = normalize(desc)
            counts[old] += 1
            new = merchant_key(desc)
            if new:
                mapping[old] = new
    return counts, mapping


def migrate(cache: dict, counts: Counter,
            mapping: dict[str, str] | None = None) -> tuple[dict, list[str], list[str]]:
    mapping = mapping or {}
    grouped: dict[str, list[tuple[str, object]]] = defaultdict(list)
    dropped_no_key: list[str] = []

    for old_key, entry in cache.items():
        # Prefer what the real descriptions say this key became; fall back to
        # resolving the key itself for entries no transaction references.
        new_key = mapping.get(old_key) or merchant_key(old_key)
        if not new_key:
            # The key named no merchant — an opaque "POS 7884:PURCHASE" row.
            # One answer cannot speak for five different purchases.
            dropped_no_key.append(old_key)
            continue
        grouped[new_key].append((old_key, entry))

    out: dict = {}
    notes: list[str] = []

    for new_key, members in sorted(grouped.items()):
        if len(members) == 1:
            out[new_key] = members[0][1]
            continue

        settled = [(k, e) for k, e in members if _settled(e)]
        cats = {_category(e) for _, e in members}

        if len(cats) == 1:
            # Everyone agrees; keep a settled entry if there is one.
            out[new_key] = (settled or members)[0][1]
            notes.append(f"  merged {len(members)} → {new_key} ({cats.pop()})")
            continue

        settled_cats = {_category(e) for _, e in settled}
        if len(settled_cats) == 1:
            out[new_key] = settled[0][1]
            notes.append(f"  {new_key}: kept your correction {settled_cats.pop()!r} "
                         f"over {len(members) - len(settled)} guess(es)")
        elif len(settled_cats) > 1:
            notes.append(f"  {new_key}: YOUR corrections disagree {sorted(settled_cats)} "
                         f"— left out, goes to Review")
        else:
            winner = max(members, key=lambda m: counts.get(m[0], 0))
            out[new_key] = winner[1]
            notes.append(f"  {new_key}: guesses disagree {sorted(cats)} — kept "
                         f"{_category(winner[1])!r} (covers most rows)")

    return out, notes, dropped_no_key


def main() -> None:
    write = "--write" in sys.argv
    cache = json.loads(CACHE_PATH.read_text()) if CACHE_PATH.exists() else {}
    counts, mapping = _observed()
    migrated, notes, dropped = migrate(cache, counts, mapping)

    print(f"cache entries: {len(cache)} → {len(migrated)}")
    if dropped:
        print(f"\ndropped {len(dropped)} key(s) that name no merchant:")
        for k in dropped:
            print(f"  {k}")
    if notes:
        print(f"\n{len(notes)} collision(s):")
        for n in notes:
            print(n)

    if not write:
        print("\ndry run — pass --write to save")
        return
    import backup
    print(f"backed up first: {backup.snapshot('before-migrate-merchant-keys').name}")
    CACHE_PATH.write_text(json.dumps(migrated, indent=2))
    print(f"\nwrote {CACHE_PATH.name}")


if __name__ == "__main__":
    main()
