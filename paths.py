"""
Where the user's data lives: never beside the code.

Every data file used to be `Path(__file__).parent / …`, so the data lived
wherever the project was cloned. Cloned onto a Mac's Desktop or into
Documents, both of which iCloud syncs by default, every statement, saved
answer and login was copied to Apple's servers: the opposite of the README's
promise that transaction data never leaves the machine.

  DATA_DIR        the app's own files (history, saved answers, rules, users…)
                  $FC_DATA_DIR, or ~/Library/Application Support/Finance
                  Categorizer on macOS ($XDG_DATA_HOME/finance-categorizer,
                  or ~/.local/share/finance-categorizer, elsewhere)
  STATEMENTS_DIR  the bank statement files you keep (the app doesn't read
                  them; the tests that check parsing against real
                  statements do). $FC_STATEMENTS_DIR, or ~/Finance Statements

Neither default is inside a folder macOS or a sync app copies off the Mac.
synced_service() says when a chosen folder is.

Installs from before this keep their data beside the code until
`python move_data.py --apply` moves it; the server refuses to start half-moved.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Optional

APP_NAME = "Finance Categorizer"
CODE_DIR = Path(__file__).resolve().parent


def _default_data_dir() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    base = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
    return Path(base) / "finance-categorizer"


DATA_DIR = Path(os.environ.get("FC_DATA_DIR") or _default_data_dir()).expanduser()
STATEMENTS_DIR = Path(os.environ.get("FC_STATEMENTS_DIR")
                      or Path.home() / "Finance Statements").expanduser()

# Everything the app keeps, by name inside DATA_DIR. Also what move_data.py
# looks for beside the code in an older install.
DATA_FILES = (
    "users.json", "cache.json", "accounts.json", "settle_overrides.json",
    "user_rules.json", "corrections_log.json", "anomaly_dismissals.json",
    "zelle_names.json", "zelle_contacts.json", "recurring_cache.json",
    "rekey_snapshot.json", ".secret_key",
)
DATA_DIRS = ("history", "learned_formats")


def data_path(name: str) -> Path:
    return DATA_DIR / name


def ensure_data_dir() -> Path:
    """DATA_DIR, created private (0700) if it isn't there."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(DATA_DIR, 0o700)
    return DATA_DIR


def legacy_data_files(code_dir: Optional[Path] = None) -> list[Path]:
    """Data an older install left beside the code: files and folders that
    belong in DATA_DIR, plus the old Statements/ folder."""
    code_dir = code_dir or CODE_DIR          # read now, not when this was defined
    if code_dir.resolve() == DATA_DIR.resolve():
        return []
    found = [code_dir / n for n in DATA_FILES if (code_dir / n).is_file()]
    found += [code_dir / n for n in DATA_DIRS if (code_dir / n).is_dir()]
    if (code_dir / "Statements").is_dir():
        found.append(code_dir / "Statements")
    return found


# Folders that sync apps keep in step with a server.
_CLOUD_STORAGE = {          # ~/Library/CloudStorage/<prefix>…
    "Dropbox": "Dropbox", "OneDrive": "OneDrive", "GoogleDrive": "Google Drive", "Box": "Box",
}


def synced_service(path: Path, home: Optional[Path] = None) -> Optional[str]:
    """The service `path` is synced to ("iCloud Drive", "Dropbox", …), or None.

    iCloud syncs the Desktop and Documents when "Desktop & Documents Folders"
    is on; it then keeps them under ~/Library/Mobile Documents/com~apple~
    CloudDocs/, which is how that setting is detected here.
    """
    home = (home or Path.home()).resolve()
    p = Path(path).expanduser().resolve()

    def under(base: Path) -> bool:
        return p == base or base in p.parents

    if under(home / "Library" / "Mobile Documents"):
        return "iCloud Drive"
    cloud_docs = home / "Library" / "Mobile Documents" / "com~apple~CloudDocs"
    for folder in ("Desktop", "Documents"):
        if under(home / folder) and (cloud_docs / folder).is_dir():
            return "iCloud Drive"
    cloud = home / "Library" / "CloudStorage"
    if under(cloud):
        top = p.relative_to(cloud).parts[0] if p != cloud else ""
        for prefix, name in _CLOUD_STORAGE.items():
            if top.startswith(prefix):
                return name
        return "a cloud storage folder"
    for folder, name in (("Dropbox", "Dropbox"), ("OneDrive", "OneDrive"), ("Google Drive", "Google Drive")):
        if under(home / folder):
            return name
    return None
