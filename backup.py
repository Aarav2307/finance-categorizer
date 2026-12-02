"""
Backups of everything the user has, and a way back.

All of the user's financial data — statements, saved answers, Settle Up
decisions, rules, accounts — is a set of JSON files in paths.DATA_DIR. Before
this module nothing ever copied them: a damaged file's error message told the
user to restore "your latest backup", which existed only if someone had made
one by hand, and deleting a statement removed its file outright.

Now:
  * the first change of each day is preceded by a `daily` backup;
  * every delete is preceded by a `before-delete-*` backup, and refused if that
    backup can't be made;
  * every backup is verified by reading it back before it counts;
  * `restore` puts a backup back — after backing up the current state, so a
    restore can itself be undone.

    python backup.py list               every backup, newest first
    python backup.py now                take one now
    python backup.py restore NAME       bring one back

Kept: the newest 60, every before-* backup for 90 days, the newest backup of
every month for good, and every archive-* backup for good.

Backups go to ~/finance-backups (or $FC_BACKUP_DIR): outside the project, so a
`git clean` or a sync tool acting on the project folder can't take them along.
They hold financial data, so the folder is 0700 and each file 0600.

What is backed up is given by main.backup_sources(): {name in the archive:
live path}. A path that is a folder means every *.json file in it.
"""

from __future__ import annotations

import io
import json
import os
import plistlib
import re
import subprocess
import sys
import tarfile
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Optional

BACKUP_DIR = Path(os.environ.get("FC_BACKUP_DIR") or Path.home() / "finance-backups")
KEEP_NEWEST = 60
KEEP_BEFORE_DAYS = 90          # a backup taken before a delete/restore/migration
MANIFEST = "MANIFEST.json"

_NAME_RE = re.compile(r'^finance-(\d{8})-(\d{6})(?:-\d+)?-([a-z0-9-]+)\.tgz$')
_lock = threading.Lock()       # one snapshot at a time; names stay unique
_daily_done: Optional[str] = None


class BackupError(Exception):
    """A backup couldn't be made, or a backup couldn't be read."""


# ── What gets backed up ───────────────────────────────────────────────────────

def _default_sources() -> dict[str, Path]:
    import main   # the live paths, wherever they currently point
    return main.backup_sources()


def _live_files(sources: dict[str, Path]) -> dict[str, Path]:
    """{archive member name: live file} for everything that exists now."""
    files: dict[str, Path] = {}
    for name, path in sources.items():
        path = Path(path)
        if path.is_dir():
            for f in sorted(path.glob("*.json")):
                files[f"{name}/{f.name}"] = f
        elif path.is_file():
            files[name] = path
    return files


# ── Making one ────────────────────────────────────────────────────────────────

def _private_dir() -> Path:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(BACKUP_DIR, 0o700)
    return BACKUP_DIR


def _new_name(reason: str, now: datetime) -> Path:
    reason = re.sub(r'[^a-z0-9-]+', '-', reason.lower()).strip('-') or 'manual'
    stamp = now.strftime("%Y%m%d-%H%M%S")
    path = BACKUP_DIR / f"finance-{stamp}-{reason}.tgz"
    n = 2
    while path.exists():
        path = BACKUP_DIR / f"finance-{stamp}-{n}-{reason}.tgz"
        n += 1
    return path


def snapshot(reason: str, sources: Optional[dict[str, Path]] = None,
             now: Optional[datetime] = None) -> Path:
    """
    Archive every data file, verify the archive reads back, and return its
    path. Raises BackupError if a verified backup couldn't be made; nothing is
    left behind in that case.
    """
    sources = sources if sources is not None else _default_sources()
    now = now or datetime.now()
    with _lock:
        _private_dir()
        files = _live_files(sources)
        contents: dict[str, bytes] = {}
        damaged: list[str] = []
        for name, path in files.items():
            data = path.read_bytes()
            contents[name] = data
            try:
                json.loads(data)
            except (ValueError, UnicodeDecodeError):
                # Kept byte for byte — part of it may be recoverable — and
                # named, so a restore doesn't present it as healthy.
                damaged.append(name)
        manifest = {"created": now.isoformat(timespec="seconds"), "reason": reason,
                    "files": sorted(contents), "damaged": damaged}

        target = _new_name(reason, now)
        fd, tmp = tempfile.mkstemp(dir=BACKUP_DIR, prefix=".partial-")
        try:
            with os.fdopen(fd, "wb") as raw:
                with tarfile.open(fileobj=raw, mode="w:gz") as tar:
                    for name, data in [(MANIFEST, json.dumps(manifest, indent=1).encode())] + \
                                      sorted(contents.items()):
                        info = tarfile.TarInfo(name)
                        info.size, info.mtime, info.mode = len(data), int(now.timestamp()), 0o600
                        tar.addfile(info, io.BytesIO(data))
                raw.flush()
                os.fsync(raw.fileno())
            os.chmod(tmp, 0o600)
            read_back = read_archive(Path(tmp))
            if read_back[1] != contents:
                raise BackupError("the backup didn't read back the same as what was written")
            os.replace(tmp, target)
        except BaseException as e:
            try:
                os.unlink(tmp)
            except FileNotFoundError:
                pass
            if isinstance(e, (OSError, tarfile.TarError)):
                raise BackupError(f"couldn't write a backup to {BACKUP_DIR}: {e}") from e
            raise
        prune(now)
        return target


def ensure_daily(sources: Optional[dict[str, Path]] = None,
                 now: Optional[datetime] = None) -> Optional[Path]:
    """A `daily` backup, unless one was already taken today."""
    global _daily_done
    now = now or datetime.now()
    today = now.strftime("%Y%m%d")
    if _daily_done == today:
        return None
    if any(b["date"].strftime("%Y%m%d") == today and b["reason"] == "daily" for b in list_backups()):
        _daily_done = today
        return None
    path = snapshot("daily", sources, now)
    _daily_done = today
    return path


# ── A copy off this Mac ───────────────────────────────────────────────────────
#
# BACKUP_DIR is on the same disk as the data: it undoes mistakes, but losing
# the Mac loses both. Time Machine to an external drive is what covers that
# (pointing BACKUP_DIR at a drive instead would refuse every delete while the
# drive is unplugged). This says when that copy isn't happening.

TM_PLIST = Path("/Library/Preferences/com.apple.TimeMachine.plist")
OFF_MAC_MAX_DAYS = 30


def time_machine_last(plist: Optional[Path] = None) -> Optional[datetime]:
    """When Time Machine last finished a backup to any of its drives, in local
    time, or None if it never has (or isn't set up)."""
    try:
        data = plistlib.loads(Path(plist or TM_PLIST).read_bytes())
    except (OSError, ValueError, plistlib.InvalidFileException):
        return None
    dates = []
    for dest in data.get("Destinations") or []:
        if not isinstance(dest, dict):
            continue
        dates += [d for d in dest.get("SnapshotDates") or [] if isinstance(d, datetime)]
        ref = dest.get("ReferenceLocalSnapshotDate")
        if isinstance(ref, datetime):
            dates.append(ref)
    if not dates:
        return None
    # plistlib reads dates as naive UTC.
    return max(dates).replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)


def time_machine_skips(path: Path) -> bool:
    """Whether Time Machine's exclusions leave `path` out."""
    try:
        out = subprocess.run(["tmutil", "isexcluded", str(path)],
                             capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return "[Excluded]" in out


def off_mac_status(data_dir: Path, now: Optional[datetime] = None) -> Optional[dict]:
    """
    None when a recent Time Machine backup covers `data_dir`, or when there's
    nothing to check (not a Mac, or FC_OFF_MAC_CHECK=off for someone who
    copies it another way). Otherwise what's wrong:
      {"state": "none"}                      Time Machine has never backed up
      {"state": "old", "last": datetime}     not in OFF_MAC_MAX_DAYS days
      {"state": "excluded"}                  it runs, but skips the data
    """
    if sys.platform != "darwin" or os.environ.get("FC_OFF_MAC_CHECK", "").lower() == "off":
        return None
    now = now or datetime.now()
    last = time_machine_last()
    if last is None:
        return {"state": "none"}
    if time_machine_skips(data_dir):
        return {"state": "excluded"}
    if now - last > timedelta(days=OFF_MAC_MAX_DAYS):
        return {"state": "old", "last": last}
    return None


# ── Reading them ──────────────────────────────────────────────────────────────

def read_archive(path: Path) -> tuple[dict, dict[str, bytes]]:
    """(manifest, {member: bytes}). Raises BackupError if it's unreadable,
    incomplete, or a file the manifest calls healthy isn't valid JSON."""
    try:
        with tarfile.open(path, "r:gz") as tar:
            members = {}
            for m in tar.getmembers():
                if not m.isfile() or m.name.startswith("/") or ".." in Path(m.name).parts:
                    raise BackupError(f"{path.name}: unexpected entry {m.name!r}")
                members[m.name] = tar.extractfile(m).read()
    except (OSError, tarfile.TarError, EOFError) as e:
        raise BackupError(f"{path.name} can't be read ({e})") from e
    if MANIFEST not in members:
        raise BackupError(f"{path.name} has no manifest — not a backup made by this app")
    try:
        manifest = json.loads(members.pop(MANIFEST))
        manifest["files"], manifest.setdefault("damaged", [])
    except (ValueError, KeyError, TypeError) as e:
        raise BackupError(f"{path.name} has an unreadable manifest") from e
    if sorted(members) != sorted(manifest["files"]):
        raise BackupError(f"{path.name} is incomplete: its contents don't match its manifest")
    for name, data in members.items():
        if name in manifest.get("damaged", []):
            continue
        try:
            json.loads(data)
        except (ValueError, UnicodeDecodeError) as e:
            raise BackupError(f"{path.name}: {name} is damaged inside the backup") from e
    return manifest, members


def list_backups() -> list[dict]:
    """Newest first: {"path", "name", "date", "reason"}."""
    if not BACKUP_DIR.is_dir():
        return []
    out = []
    for p in BACKUP_DIR.glob("finance-*.tgz"):
        m = _NAME_RE.match(p.name)
        if m:
            out.append({"path": p, "name": p.name, "reason": m.group(3),
                        "date": datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")})
    return sorted(out, key=lambda b: (b["date"], b["name"]), reverse=True)


def prune(now: Optional[datetime] = None) -> list[str]:
    """
    Keep the newest KEEP_NEWEST, every recent before-* backup, the newest
    backup of each calendar month, and every archive-* backup.

    The newest 60 alone reached back only weeks (a daily backup plus one
    before most changes), so a mistake noticed months later had nothing from
    before it. One per month is a few dozen KB each; archives are copies
    brought in from elsewhere and are never taken away.
    """
    now = now or datetime.now()
    removed = []
    months_kept: set[str] = set()
    for i, b in enumerate(list_backups()):          # newest first
        month = b["date"].strftime("%Y%m")
        newest_of_month = month not in months_kept
        months_kept.add(month)
        if i < KEEP_NEWEST or newest_of_month or b["reason"].startswith("archive-"):
            continue
        if b["reason"].startswith("before-") and now - b["date"] < timedelta(days=KEEP_BEFORE_DAYS):
            continue
        b["path"].unlink()
        removed.append(b["name"])
    return removed


# ── Restoring one ─────────────────────────────────────────────────────────────

def _write_bytes(path: Path, data: bytes) -> None:
    """Atomic, like store.write_json, keeping the existing file's mode."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.restore-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.chmod(tmp, os.stat(path).st_mode & 0o777)
        except FileNotFoundError:
            os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


def resolve(name: str) -> Path:
    path = BACKUP_DIR / name
    if not _NAME_RE.match(name) or not path.is_file():
        raise BackupError(f"no backup named {name!r} in {BACKUP_DIR} — `python backup.py list` shows them")
    return path


def restore(name: str, sources: Optional[dict[str, Path]] = None) -> dict:
    """
    Make the data exactly what it was in backup `name`. The current state is
    backed up first. Returns {"safety_backup", "restored", "removed", "damaged"}.
    """
    sources = sources if sources is not None else _default_sources()
    manifest, members = read_archive(resolve(name))        # refuse before touching anything
    safety = snapshot("before-restore", sources)

    live = _live_files(sources)
    restored, removed = [], []
    for member, data in sorted(members.items()):
        top = member.split("/", 1)[0]
        if top not in sources:
            continue                                         # a source this version no longer has
        path = Path(sources[top]) / member.split("/", 1)[1] if "/" in member else Path(sources[member])
        if live.get(member) and live[member].read_bytes() == data:
            continue
        _write_bytes(path, data)
        restored.append(member)
    for member, path in live.items():
        if member not in members:
            path.unlink()                                    # it's in the safety backup
            removed.append(member)
    return {"safety_backup": safety.name, "restored": restored, "removed": removed,
            "damaged": manifest.get("damaged", [])}


# ── Command line ──────────────────────────────────────────────────────────────

def _main(argv: list[str]) -> int:
    cmd = argv[0] if argv else ""
    try:
        if cmd == "list":
            backups = list_backups()
            if not backups:
                print(f"No backups yet in {BACKUP_DIR}")
            for b in backups:
                manifest, members = read_archive(b["path"])
                statements = sum(1 for m in members if m.startswith("history/"))
                size = b["path"].stat().st_size // 1024
                note = f"  ({len(manifest['damaged'])} damaged file(s) kept as-is)" if manifest["damaged"] else ""
                print(f"{b['name']:<52} {b['date']:%Y-%m-%d %H:%M}  {statements:>3} statements  {size:>4} KB{note}")
            return 0
        if cmd == "now":
            print(f"Backed up to {snapshot('manual')}")
            return 0
        if cmd == "restore" and len(argv) == 2:
            r = restore(argv[1])
            print(f"Restored {argv[1]}.")
            print(f"  The state before this restore is in {r['safety_backup']}.")
            print(f"  {len(r['restored'])} file(s) put back, {len(r['removed'])} removed.")
            for m in r["restored"]:
                print(f"    restored {m}")
            for m in r["removed"]:
                print(f"    removed  {m}")
            if r["damaged"]:
                print(f"  Note: {', '.join(r['damaged'])} was already damaged when this backup was taken.")
            return 0
    except BackupError as e:
        print(f"Error: {e}")
        return 1
    print("usage: python backup.py list | now | restore NAME")
    return 2


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
