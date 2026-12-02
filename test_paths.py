"""
Data lives outside the code, out of folders that sync off the Mac, and an
older install's data moves there safely.

Before paths.py every data file sat beside the code, so a project cloned onto
an iCloud-synced Desktop sent every statement to Apple's servers.
"""

import asyncio
import json

import pytest

import backup
import main
import move_data
import paths


# ── Which folders sync ────────────────────────────────────────────────────────

@pytest.fixture
def home(tmp_path):
    h = tmp_path / "home"
    (h / "Desktop").mkdir(parents=True)
    (h / "Documents").mkdir()
    return h


def test_icloud_drive_itself_syncs(home):
    p = home / "Library" / "Mobile Documents" / "com~apple~CloudDocs" / "finance"
    assert paths.synced_service(p, home) == "iCloud Drive"


def test_the_desktop_syncs_only_when_icloud_keeps_it(home):
    project = home / "Desktop" / "finance-categorizer"
    assert paths.synced_service(project, home) is None
    (home / "Library" / "Mobile Documents" / "com~apple~CloudDocs" / "Desktop").mkdir(parents=True)
    assert paths.synced_service(project, home) == "iCloud Drive"
    assert paths.synced_service(home / "Documents" / "x", home) is None      # Documents not synced here


def test_sync_apps_are_named(home):
    cloud = home / "Library" / "CloudStorage"
    assert paths.synced_service(cloud / "Dropbox" / "x", home) == "Dropbox"
    assert paths.synced_service(cloud / "OneDrive-Personal" / "x", home) == "OneDrive"
    assert paths.synced_service(cloud / "GoogleDrive-me" / "x", home) == "Google Drive"
    assert paths.synced_service(home / "Dropbox" / "x", home) == "Dropbox"


def test_the_default_folders_do_not_sync(home):
    assert paths.synced_service(home / "Library" / "Application Support" / paths.APP_NAME, home) is None
    assert paths.synced_service(home / "Finance Statements", home) is None


# ── The server won't start half-moved ─────────────────────────────────────────

def _start():
    async def run():
        async with main._lifespan(main.app):
            pass
    asyncio.run(run())


def test_the_server_refuses_to_start_with_data_left_beside_the_code(tmp_path, monkeypatch):
    old = tmp_path / "project"
    (old / "history").mkdir(parents=True)
    monkeypatch.setattr(paths, "CODE_DIR", old)
    main.USERS_PATH.unlink()                       # the new data folder has no accounts yet
    with pytest.raises(RuntimeError, match="move_data.py"):
        _start()


def test_the_server_starts_once_the_data_has_moved(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "CODE_DIR", tmp_path / "empty-project")
    _start()


# ── Moving an older install ───────────────────────────────────────────────────

def _old_install(root):
    code = root / "project"
    (code / "history").mkdir(parents=True)
    (code / "history" / "20261101120000.json").write_text(json.dumps({"id": "1", "transactions": []}))
    (code / "cache.json").write_text('{"TACO BELL": "Dining"}')
    (code / "users.json").write_text('{"users": []}')
    (code / ".secret_key").write_text("k")
    (code / "Statements" / "Bank").mkdir(parents=True)
    (code / "Statements" / "Bank" / "Bank Oct 2026.pdf").write_bytes(b"%PDF-1.4 made up")
    (code / "history_backup_20260816013125").mkdir()
    (code / "history_backup_20260816013125" / "a.json").write_text('{"id": "a"}')
    return code, root / "data", root / "Finance Statements"


def test_everything_moves_and_the_originals_go_only_after(tmp_path):
    code, data, stmts = _old_install(tmp_path)
    plan = move_data.make_plan(code, data, stmts)
    assert not plan.conflicts
    move_data.apply(plan, code, data, log=lambda *_: None)

    assert (data / "cache.json").read_text() == '{"TACO BELL": "Dining"}'
    assert (data / "history" / "20261101120000.json").is_file()
    assert (data / ".secret_key").read_text() == "k"
    assert (stmts / "Bank" / "Bank Oct 2026.pdf").read_bytes() == b"%PDF-1.4 made up"
    assert sorted(p.name for p in code.iterdir()) == []          # nothing left behind

    reasons = {b["reason"] for b in backup.list_backups()}
    assert {"before-move-data", "archive-history-copy"} <= reasons
    archive = next(b for b in backup.list_backups() if b["reason"] == "archive-history-copy")
    assert archive["date"].strftime("%Y%m%d") == "20260816"
    assert backup.read_archive(archive["path"])[1] == {"history/a.json": b'{"id": "a"}'}


def test_a_different_file_already_in_the_new_place_stops_the_move(tmp_path):
    code, data, stmts = _old_install(tmp_path)
    data.mkdir()
    (data / "cache.json").write_text('{"SOMETHING": "Else"}')
    plan = move_data.make_plan(code, data, stmts)
    assert plan.conflicts == [data / "cache.json"]
    with pytest.raises(move_data.MoveError, match="nothing was moved"):
        move_data.apply(plan, code, data, log=lambda *_: None)
    assert (code / "cache.json").exists() and (code / "history").exists()
    assert backup.list_backups() == []


def test_a_copy_that_does_not_match_keeps_the_originals(tmp_path, monkeypatch):
    code, data, stmts = _old_install(tmp_path)
    plan = move_data.make_plan(code, data, stmts)
    real_copy = move_data.shutil.copy2
    def bad_copy(src, dst):
        real_copy(src, dst)
        if dst.name == "cache.json":
            dst.write_text("{}")
    monkeypatch.setattr(move_data.shutil, "copy2", bad_copy)
    with pytest.raises(move_data.MoveError, match="originals were kept"):
        move_data.apply(plan, code, data, log=lambda *_: None)
    assert (code / "cache.json").exists()


def test_running_it_again_finds_nothing_to_move(tmp_path):
    code, data, stmts = _old_install(tmp_path)
    move_data.apply(move_data.make_plan(code, data, stmts), code, data, log=lambda *_: None)
    again = move_data.make_plan(code, data, stmts)
    assert not again.copies and not again.archives


def test_the_archive_is_never_pruned(tmp_path, monkeypatch):
    code, data, stmts = _old_install(tmp_path)
    move_data.apply(move_data.make_plan(code, data, stmts), code, data, log=lambda *_: None)
    monkeypatch.setattr(backup, "KEEP_NEWEST", 0)
    backup.prune()
    assert "archive-history-copy" in {b["reason"] for b in backup.list_backups()}
