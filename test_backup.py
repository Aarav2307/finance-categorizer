"""
Backups: made automatically, verified, taken before every delete, and
restorable. conftest points backup.BACKUP_DIR and every data path at a temp
directory, so nothing here touches real data or ~/finance-backups.
"""

import json
import os
import tarfile
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import backup
import main
from store import write_json


def _client():
    return TestClient(main.app), {"Authorization": f"Bearer {main.create_token('t@t.com')}"}


def _statement(upload_id="20261101120000", rows=None):
    path = main.HISTORY_DIR / f"{upload_id}.json"
    write_json(path, {"id": upload_id, "label": "Chase Nov 2026", "account_name": "Chase",
                      "transactions": rows or [{"id": 0, "description": "CHIPOTLE", "amount": -10.6,
                                                "date": "11/02/2026", "category": "Dining"}]})
    return path


def _backups(reason=None):
    return [b for b in backup.list_backups() if reason is None or b["reason"] == reason]


# ── What a backup holds ───────────────────────────────────────────────────────

def test_a_backup_holds_every_data_file_and_nothing_else():
    _statement()
    write_json(main.CACHE_PATH, {"CHIPOTLE": {"category": "Dining", "source": "user_correction"}})
    write_json(main.SETTLE_OVERRIDES_PATH, {"k": "settlement"})
    write_json(main.RECURRING_CACHE_PATH, {"derived": True})
    path = backup.snapshot("manual")

    manifest, members = backup.read_archive(path)
    assert "history/20261101120000.json" in members
    assert members["cache.json"] == main.CACHE_PATH.read_bytes()
    assert "settle_overrides.json" in members
    assert not any("recurring" in m or "secret" in m for m in members)
    assert manifest["reason"] == "manual" and manifest["damaged"] == []


def test_backups_are_private():
    path = backup.snapshot("manual")
    assert path.stat().st_mode & 0o777 == 0o600
    assert backup.BACKUP_DIR.stat().st_mode & 0o777 == 0o700


def test_a_damaged_data_file_is_still_backed_up_and_named():
    main.SETTLE_OVERRIDES_PATH.write_text('{"half a fi')
    manifest, members = backup.read_archive(backup.snapshot("manual"))
    assert members["settle_overrides.json"] == b'{"half a fi'
    assert manifest["damaged"] == ["settle_overrides.json"]


def test_a_backup_that_fails_partway_leaves_nothing_behind(monkeypatch):
    backup.snapshot("manual")
    before = sorted(p.name for p in backup.BACKUP_DIR.iterdir())

    def broken(*a, **k):
        raise OSError("No space left on device")
    monkeypatch.setattr(backup.tarfile, "open", broken)
    with pytest.raises(backup.BackupError, match="No space left"):
        backup.snapshot("manual")
    assert sorted(p.name for p in backup.BACKUP_DIR.iterdir()) == before


def test_a_damaged_or_foreign_archive_is_refused(tmp_path):
    path = backup.snapshot("manual")
    path.write_bytes(path.read_bytes()[:40])
    with pytest.raises(backup.BackupError, match="can't be read"):
        backup.read_archive(path)
    foreign = tmp_path / "x.tgz"
    with tarfile.open(foreign, "w:gz") as tar:
        tar.add(main.CACHE_PATH, arcname="cache.json")
    with pytest.raises(backup.BackupError, match="no manifest"):
        backup.read_archive(foreign)


# ── Daily ─────────────────────────────────────────────────────────────────────

def test_one_daily_backup_per_day_not_one_per_write():
    day = datetime(2026, 11, 30, 9, 0)
    assert backup.ensure_daily(now=day)
    assert backup.ensure_daily(now=day + timedelta(hours=5)) is None
    backup._daily_done = None                     # e.g. the server restarted
    assert backup.ensure_daily(now=day + timedelta(hours=6)) is None
    assert backup.ensure_daily(now=day + timedelta(days=1))
    assert len(_backups("daily")) == 2


def test_the_first_change_of_the_day_is_preceded_by_a_backup():
    client, auth = _client()
    write_json(main.CACHE_PATH, {"OLD": {"category": "Dining", "source": "user_correction"}})
    client.post("/correct", headers=auth, json={"description": "TACO BELL 300", "category": "Dining"})
    client.post("/correct", headers=auth, json={"description": "SUBWAY 39688", "category": "Dining"})
    daily = _backups("daily")
    assert len(daily) == 1
    # It holds the state from before the change.
    assert json.loads(backup.read_archive(daily[0]["path"])[1]["cache.json"]) == \
        {"OLD": {"category": "Dining", "source": "user_correction"}}


def test_a_failed_daily_backup_does_not_block_a_correction(monkeypatch):
    def full(*a, **k):
        raise backup.BackupError("disk full")
    monkeypatch.setattr(backup, "ensure_daily", full)
    client, auth = _client()
    r = client.post("/correct", headers=auth, json={"description": "TACO BELL 300", "category": "Dining"})
    assert r.status_code == 200


# ── Before every delete ───────────────────────────────────────────────────────

def test_deleting_a_statement_backs_it_up_first():
    path = _statement()
    original = path.read_bytes()
    client, auth = _client()
    r = client.delete("/history/20261101120000", headers=auth)
    assert r.status_code == 200 and not path.exists()
    name = r.json()["backup"]
    assert "before-delete-statement" in name
    assert backup.read_archive(backup.resolve(name))[1]["history/20261101120000.json"] == original


def test_deleting_an_answer_or_an_account_backs_up_first():
    client, auth = _client()
    write_json(main.CACHE_PATH, {"CHIPOTLE": {"category": "Dining", "source": "user_correction"}})
    write_json(main.ACCOUNTS_PATH, {"accounts": [{"name": "Chase", "type": "bank"}]})
    r1 = client.delete("/cache", headers=auth, params={"key": "CHIPOTLE"})
    r2 = client.delete("/accounts", headers=auth, params={"name": "Chase"})
    assert "before-delete-answer" in r1.json()["backup"]
    assert "before-delete-account" in r2.json()["backup"]
    held = backup.read_archive(backup.resolve(r2.json()["backup"]))[1]
    assert b"Chase" in held["accounts.json"]


def test_no_safety_copy_no_delete(monkeypatch):
    path = _statement()
    def full(*a, **k):
        raise backup.BackupError("disk full")
    monkeypatch.setattr(backup, "snapshot", full)
    client, auth = _client()
    r = client.delete("/history/20261101120000", headers=auth)
    assert r.status_code == 500 and "nothing was deleted" in r.json()["detail"]
    assert path.exists()


# ── Restore ───────────────────────────────────────────────────────────────────

def test_a_deleted_statement_comes_back_exactly():
    path = _statement()
    original = path.read_bytes()
    client, auth = _client()
    name = client.delete("/history/20261101120000", headers=auth).json()["backup"]

    later = _statement("20261201120000")              # uploaded after that backup
    result = backup.restore(name)

    assert path.read_bytes() == original
    assert not later.exists() and result["removed"] == ["history/20261201120000.json"]
    assert "history/20261101120000.json" in result["restored"]
    # ...but nothing is lost: the state before the restore was backed up.
    safety = backup.read_archive(backup.resolve(result["safety_backup"]))[1]
    assert "history/20261201120000.json" in safety
    assert client.get("/history/20261101120000", headers=auth).status_code == 200


def test_a_damaged_backup_is_refused_before_anything_changes():
    path = _statement()
    bad = backup.snapshot("manual")
    bad.write_bytes(bad.read_bytes()[:40])
    path.write_text('{"changed": true}')
    count = len(backup.list_backups())
    with pytest.raises(backup.BackupError):
        backup.restore(bad.name)
    assert path.read_text() == '{"changed": true}'
    assert len(backup.list_backups()) == count       # not even a safety backup


def test_an_unknown_name_is_a_clear_error():
    with pytest.raises(backup.BackupError, match="backup.py list"):
        backup.restore("finance-20990101-000000-manual.tgz")
    with pytest.raises(backup.BackupError):
        backup.restore("../../etc/passwd")


# ── Keeping a bounded number ──────────────────────────────────────────────────

def test_old_backups_are_pruned_but_recent_safety_copies_are_kept(monkeypatch):
    monkeypatch.setattr(backup, "KEEP_NEWEST", 3)
    now = datetime(2026, 11, 30, 12, 0)
    backup.snapshot("before-delete-statement", now=now - timedelta(days=10))
    backup.snapshot("before-delete-statement", now=now - timedelta(days=200))
    backup.snapshot("daily", now=now - timedelta(days=199))     # same month, newer
    for d in range(5):
        backup.snapshot("daily", now=now - timedelta(days=5 - d) + timedelta(hours=1))
    reasons = [(b["reason"], (now - b["date"]).days) for b in backup.list_backups()]
    assert len([r for r in reasons if r[0] == "daily" and r[1] < 30]) == 3
    assert ("before-delete-statement", 10) in reasons          # recent safety copy kept
    assert ("before-delete-statement", 200) not in reasons     # too old, and not its month's newest


def test_the_newest_backup_of_each_month_is_kept_for_good(monkeypatch):
    """The newest 60 reached back only weeks; a mistake found months later
    needs something from before it."""
    monkeypatch.setattr(backup, "KEEP_NEWEST", 3)
    now = datetime(2026, 11, 30, 12, 0)
    backup.snapshot("daily", now=datetime(2026, 3, 10, 9, 0))
    backup.snapshot("daily", now=datetime(2026, 3, 28, 9, 0))      # March's newest
    backup.snapshot("daily", now=datetime(2026, 6, 2, 9, 0))       # June's only
    for d in range(5):
        backup.snapshot("daily", now=now - timedelta(days=5 - d))
    kept = {b["date"].strftime("%Y-%m-%d") for b in backup.list_backups()}
    assert "2026-03-28" in kept and "2026-06-02" in kept
    assert "2026-03-10" not in kept
    assert len([k for k in kept if k.startswith("2026-11")]) == 3


def test_an_archive_is_never_pruned(monkeypatch):
    monkeypatch.setattr(backup, "KEEP_NEWEST", 1)
    now = datetime(2026, 11, 30, 12, 0)
    backup.snapshot("archive-history-copy", now=datetime(2026, 8, 1, 9, 0))
    backup.snapshot("daily", now=datetime(2026, 8, 20, 9, 0))      # August's newest
    for d in range(3):
        backup.snapshot("daily", now=now - timedelta(days=3 - d))
    assert "archive-history-copy" in {b["reason"] for b in backup.list_backups()}


# ── The damaged-file message tells the truth ─────────────────────────────────

def test_a_damaged_file_error_points_to_the_backups():
    main.CACHE_PATH.write_text('{"broken')
    client, auth = _client()
    r = client.post("/correct", headers=auth, json={"description": "TACO BELL 300", "category": "Dining"})
    assert r.status_code == 500
    detail = r.json()["detail"]
    assert str(backup.BACKUP_DIR) in detail and "backup.py restore" in detail


def test_the_command_line(capsys):
    _statement()
    assert backup._main(["now"]) == 0
    assert backup._main(["list"]) == 0
    assert "1 statements" in capsys.readouterr().out
    assert backup._main(["restore", "nope.tgz"]) == 1
    assert backup._main([]) == 2


# ── A copy off this Mac ───────────────────────────────────────────────────────
# ~/finance-backups shares a disk with the data. The app says when Time
# Machine isn't keeping a copy on another drive.

import plistlib
from datetime import timezone


def _time_machine(tmp_path, monkeypatch, *utc_dates, excluded=False):
    plist = tmp_path / "com.apple.TimeMachine.plist"
    dests = [{"DestinationID": "X", "SnapshotDates": list(utc_dates)}] if utc_dates else []
    plist.write_bytes(plistlib.dumps({"Destinations": dests}, fmt=plistlib.FMT_BINARY))
    monkeypatch.setattr(backup, "TM_PLIST", plist)
    monkeypatch.setattr(backup, "time_machine_skips", lambda _p: excluded)
    monkeypatch.setattr(backup.sys, "platform", "darwin")
    monkeypatch.delenv("FC_OFF_MAC_CHECK", raising=False)


def _local(utc):
    return utc.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)


def test_time_machine_last_is_its_newest_backup_in_local_time(tmp_path, monkeypatch):
    older, newer = datetime(2026, 10, 1, 9, 0), datetime(2026, 11, 20, 23, 30)
    _time_machine(tmp_path, monkeypatch, older, newer)
    assert backup.time_machine_last() == _local(newer)


def test_no_time_machine_backup_says_so(tmp_path, monkeypatch):
    _time_machine(tmp_path, monkeypatch)
    assert backup.off_mac_status(tmp_path) == {"state": "none"}
    monkeypatch.setattr(backup, "TM_PLIST", tmp_path / "missing.plist")      # never set up
    assert backup.off_mac_status(tmp_path) == {"state": "none"}


def test_a_recent_backup_needs_no_note(tmp_path, monkeypatch):
    last = datetime(2026, 11, 20, 12, 0)
    _time_machine(tmp_path, monkeypatch, last)
    assert backup.off_mac_status(tmp_path, now=_local(last) + timedelta(days=30)) is None


def test_an_old_backup_names_its_date(tmp_path, monkeypatch):
    last = datetime(2026, 10, 1, 12, 0)
    _time_machine(tmp_path, monkeypatch, last)
    assert backup.off_mac_status(tmp_path, now=_local(last) + timedelta(days=31)) == \
        {"state": "old", "last": _local(last)}


def test_a_backup_that_skips_the_data_folder_does_not_count(tmp_path, monkeypatch):
    _time_machine(tmp_path, monkeypatch, datetime.now(timezone.utc).replace(tzinfo=None), excluded=True)
    assert backup.off_mac_status(tmp_path) == {"state": "excluded"}


def test_no_note_off_a_mac_or_when_turned_off(tmp_path, monkeypatch):
    _time_machine(tmp_path, monkeypatch)
    monkeypatch.setenv("FC_OFF_MAC_CHECK", "off")
    assert backup.off_mac_status(tmp_path) is None
    monkeypatch.delenv("FC_OFF_MAC_CHECK")
    monkeypatch.setattr(backup.sys, "platform", "linux")
    assert backup.off_mac_status(tmp_path) is None


def test_storage_reports_it_to_the_upload_page(tmp_path, monkeypatch):
    _time_machine(tmp_path, monkeypatch, datetime(2026, 1, 5, 12, 0))
    client, auth = _client()
    off = client.get("/storage", headers=auth).json()["off_mac"]
    assert off == {"state": "old", "last": "2026-01-05"}
