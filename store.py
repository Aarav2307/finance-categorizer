"""
The one place the app reads and writes its data files.

Everything the user has — saved answers, statements, Settle Up decisions, the
corrections log — lives in JSON files next to this module. Three things used to
be able to lose it:

  1. A save was open(path, "w") then json.dump. A crash or kill mid-write left
     a truncated file.  write_json() writes a temporary file and swaps it in
     with os.replace, so a file is always the old version or the new one.

  2. Several loaders treated an unreadable file as empty, and the next save
     overwrote it with nearly nothing — every Settle Up decision gone without a
     word.  read_json() raises DataFileError instead, so a request fails
     before it can write, and the damaged file is left for the user to restore.

  3. Two saves at once (two Review corrections) each loaded, changed and wrote
     the same file, and the later one dropped the other's change.  write_lock
     serializes every request that writes (see the middleware in main.py).
"""

import json
import os
import tempfile
import threading
from pathlib import Path

write_lock = threading.Lock()


class DataFileError(Exception):
    """A data file exists but can't be read. Never treated as empty."""

    def __init__(self, path, reason: str):
        self.path = Path(path)
        self.reason = reason
        super().__init__(f"{self.path.name} can't be read ({reason})")


def read_json(path, default=None):
    """The file's contents; `default` only when the file does not exist."""
    path = Path(path)
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except json.JSONDecodeError as e:
        raise DataFileError(path, f"invalid JSON at line {e.lineno}, column {e.colno}") from e
    except (OSError, UnicodeDecodeError) as e:
        raise DataFileError(path, str(e)) from e


def write_json(path, data, indent=2) -> None:
    """Replace the file with `data` atomically: all of it or none of it."""
    path = Path(path)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=indent)
            f.flush()
            os.fsync(f.fileno())
        # mkstemp creates the file private (0600); keep the original's mode.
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
