"""
Move an older install's data out of the project folder.

Data used to live beside the code, so wherever the project was cloned (often
a Desktop or Documents folder iCloud syncs) the statements, saved answers and
logins went with it. paths.py now keeps them in DATA_DIR and STATEMENTS_DIR;
this moves what an older install left behind.

    python move_data.py            show what would move, change nothing
    python move_data.py --apply    move it

With --apply, in this order, stopping at the first problem:
  1. a backup of the data as it is now ("before-move-data"); no backup, no move
  2. every file copied to its new place (a different file already there stops
     the move before anything is copied)
  3. every copy checked byte for byte against its original (sha256)
  4. each old history_backup_* folder packed into ~/finance-backups as an
     archive-history-copy backup, which is never pruned, and read back
  5. only then, the originals removed
"""

from __future__ import annotations

import hashlib
import re
import shutil
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import backup
import paths

# Names inside a backup archive, as main.backup_sources() uses them.
_BACKED_UP = ("history", "learned_formats", "cache.json", "accounts.json", "users.json",
              "settle_overrides.json", "user_rules.json", "corrections_log.json",
              "anomaly_dismissals.json", "zelle_names.json", "zelle_contacts.json")
_COPY_RE = re.compile(r'^history_backup_(\d{14})$')


class MoveError(Exception):
    pass


@dataclass
class Plan:
    copies: list[tuple[Path, Path]] = field(default_factory=list)   # (from, to), files only
    archives: list[tuple[Path, datetime]] = field(default_factory=list)
    remove: list[Path] = field(default_factory=list)                 # what goes once all is safe
    conflicts: list[Path] = field(default_factory=list)


def _files_under(folder: Path) -> list[Path]:
    return sorted(p for p in folder.rglob("*") if p.is_file())


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_plan(code_dir: Path, data_dir: Path, statements_dir: Path) -> Plan:
    plan = Plan()
    if code_dir.resolve() == data_dir.resolve():
        return plan
    for name in paths.DATA_FILES:
        src = code_dir / name
        if src.is_file():
            plan.copies.append((src, data_dir / name))
            plan.remove.append(src)
    for name in paths.DATA_DIRS:
        src = code_dir / name
        if src.is_dir():
            plan.copies += [(f, data_dir / name / f.relative_to(src)) for f in _files_under(src)]
            plan.remove.append(src)
    stmts = code_dir / "Statements"
    if stmts.is_dir() and stmts.resolve() != statements_dir.resolve():
        plan.copies += [(f, statements_dir / f.relative_to(stmts)) for f in _files_under(stmts)]
        plan.remove.append(stmts)
    for d in sorted(code_dir.glob("history_backup_*")):
        m = _COPY_RE.match(d.name)
        if d.is_dir() and m:
            plan.archives.append((d, datetime.strptime(m.group(1), "%Y%m%d%H%M%S")))
            plan.remove.append(d)
    plan.conflicts = [dst for src, dst in plan.copies
                      if dst.exists() and _sha(dst) != _sha(src)]
    return plan


def apply(plan: Plan, code_dir: Path, data_dir: Path, log=print) -> None:
    if plan.conflicts:
        raise MoveError("These already exist in the new place with different contents, so "
                        "nothing was moved:\n  " + "\n  ".join(map(str, plan.conflicts)))
    if not plan.copies and not plan.archives:
        log("Nothing to move.")
        return

    # 1. A backup of the data where it is now.
    sources = {n: code_dir / n for n in _BACKED_UP if (code_dir / n).exists()}
    try:
        b = backup.snapshot("before-move-data", sources=sources)
    except backup.BackupError as e:
        raise MoveError(f"Couldn't back up first, so nothing was moved: {e}") from e
    log(f"Backed up to {b}")

    # 2–3. Copy, then check every copy.
    data_dir.mkdir(parents=True, exist_ok=True)
    data_dir.chmod(0o700)
    for src, dst in plan.copies:
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not dst.exists():
            shutil.copy2(src, dst)
    bad = [src for src, dst in plan.copies if _sha(src) != _sha(dst)]
    if bad:
        raise MoveError("These didn't copy exactly, so the originals were kept:\n  "
                        + "\n  ".join(map(str, bad)))
    log(f"Copied and checked {len(plan.copies)} files")

    # 4. Old manual copies become archives that are never pruned.
    for folder, when in plan.archives:
        made = backup.snapshot("archive-history-copy", sources={"history": folder}, now=when)
        members = backup.read_archive(made)[1]
        want = {f"history/{f.name}": f.read_bytes() for f in sorted(folder.glob("*.json"))}
        if members != want:
            raise MoveError(f"The archive of {folder.name} didn't match it, so the originals were kept")
        extra = [f for f in _files_under(folder) if f.suffix != ".json"]
        if extra:
            raise MoveError(f"{folder.name} holds files that aren't JSON; move them by hand first")
        log(f"Archived {folder.name} as {made.name}")

    # 5. Everything is safe elsewhere: remove the originals.
    for p in plan.remove:
        shutil.rmtree(p) if p.is_dir() else p.unlink()
    log(f"Removed {len(plan.remove)} originals from {code_dir}")


def main(argv: list[str]) -> int:
    code_dir, data_dir, stmts = paths.CODE_DIR, paths.DATA_DIR, paths.STATEMENTS_DIR
    plan = make_plan(code_dir, data_dir, stmts)
    n_data = sum(1 for _, d in plan.copies if data_dir in d.parents)
    n_stmt = len(plan.copies) - n_data
    print(f"Data:       {n_data} files  → {data_dir}")
    print(f"Statements: {n_stmt} files  → {stmts}")
    for folder, when in plan.archives:
        print(f"Archive:    {folder.name} → {backup.BACKUP_DIR} (kept for good)")
    for c in plan.conflicts:
        print(f"Conflict:   {c} already exists with different contents")
    if "--apply" not in argv:
        print("\nNothing changed. Run with --apply to move.")
        return 1 if plan.conflicts else 0
    try:
        apply(plan, code_dir, data_dir)
    except MoveError as e:
        print(f"\n{e}", file=sys.stderr)
        return 1
    for where in (data_dir, stmts):
        synced = paths.synced_service(where)
        if synced:
            print(f"Warning: {where} is inside {synced}, so it is copied off this Mac.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
