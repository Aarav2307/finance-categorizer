"""
Saved data can't be half-written, silently reset, or lost to two saves at once.
See store.py for the three ways each of these used to happen.
"""

import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

import main
import store
from store import DataFileError, read_json, write_json


def _client():
    return TestClient(main.app), {"Authorization": f"Bearer {main.create_token('t@t.com')}"}


# ── Atomic saves ──────────────────────────────────────────────────────────────

def test_a_save_that_dies_halfway_leaves_the_old_file_intact(tmp_path, monkeypatch):
    folder = tmp_path / "data"
    folder.mkdir()
    path = folder / "cache.json"
    write_json(path, {"CHIPOTLE": "Dining"})
    before = path.read_bytes()

    def dies_halfway(data, f, **kw):
        f.write('{"CHIPOTLE": "Din')         # a partial write, then the crash
        raise KeyboardInterrupt

    monkeypatch.setattr(store.json, "dump", dies_halfway)
    with pytest.raises(KeyboardInterrupt):
        write_json(path, {"CHIPOTLE": "Dining", "NEW": "Other"})

    assert path.read_bytes() == before
    assert [p.name for p in folder.iterdir()] == ["cache.json"]     # no temp left


def test_a_save_keeps_the_files_permissions(tmp_path):
    path = tmp_path / "x.json"
    path.write_text("{}")
    path.chmod(0o640)
    write_json(path, {"a": 1})
    assert path.stat().st_mode & 0o777 == 0o640
    assert read_json(path) == {"a": 1}


# ── Reading ───────────────────────────────────────────────────────────────────

def test_a_missing_file_is_the_default(tmp_path):
    assert read_json(tmp_path / "nope.json", {"d": 1}) == {"d": 1}


@pytest.mark.parametrize("content", ['{"CHIPOTLE": "Din', "", "\xff\xfe garbage"])
def test_a_damaged_file_is_an_error_never_empty(tmp_path, content):
    path = tmp_path / "settle_overrides.json"
    path.write_bytes(content.encode("latin-1"))
    with pytest.raises(DataFileError) as e:
        read_json(path, {})
    assert e.value.path.name == "settle_overrides.json"


# ── Through the app ───────────────────────────────────────────────────────────

def test_a_damaged_cache_is_reported_and_left_untouched():
    client, auth = _client()
    main.CACHE_PATH.write_text('{"CHIPOTLE": {"category": "Din')
    before = main.CACHE_PATH.read_bytes()

    r = client.post("/correct", headers=auth,
                    json={"description": "TACO BELL 300 MADISON", "category": "Dining"})

    assert r.status_code == 500
    assert "cache.json can't be read" in r.json()["detail"]
    assert main.CACHE_PATH.read_bytes() == before


def test_a_damaged_settle_up_file_is_not_silently_reset():
    """It used to load as {}, and the next decision overwrote every other one."""
    client, auth = _client()
    main.SETTLE_OVERRIDES_PATH.write_text('{"03/20/2026|1000.0|Dev": "inc')
    before = main.SETTLE_OVERRIDES_PATH.read_bytes()

    r = client.post("/settle/classify", headers=auth,
                    json={"key": "04/01/2026|50.0|Nikhil Sharma", "kind": "settlement"})

    assert r.status_code == 500
    assert main.SETTLE_OVERRIDES_PATH.read_bytes() == before


def test_concurrent_saves_lose_nothing(monkeypatch):
    """Two Review corrections at once used to keep only one of them."""
    client, auth = _client()

    real_load = main.load_cache
    def slow_load(path):            # widen the load-change-save window
        data = real_load(path)
        time.sleep(0.02)
        return data
    monkeypatch.setattr(main, "load_cache", slow_load)

    names = [f"SHOP NUMBER {chr(65 + i)} MADISON" for i in range(20)]
    errors = []

    def correct(name):
        r = client.post("/correct", headers=auth, json={"description": name, "category": "Shopping"})
        if r.status_code != 200:
            errors.append(r.text)

    threads = [threading.Thread(target=correct, args=(n,)) for n in names]
    for t in threads: t.start()
    for t in threads: t.join()

    assert not errors
    saved = json.loads(main.CACHE_PATH.read_text())
    assert len(saved) == 20


# ── An upload doesn't freeze the server ───────────────────────────────────────

def test_pages_still_load_while_an_upload_is_working(monkeypatch):
    """/categorize ran PDF parsing, OCR and the model on the event loop, so no
    page could load until an upload finished — a minute, with the model."""
    def slow_model(batch):
        time.sleep(1.5)
        return [{"id": t["id"], "category": "Dining", "confidence": 0.6} for t in batch]
    monkeypatch.setattr(main, "run_llm", slow_model)

    csv_bytes = b"Date,Description,Amount\n03/01/2026,SOME BRAND NEW MERCHANT XYZ,-9.00\n"
    auth = {"Authorization": f"Bearer {main.create_token('t@t.com')}"}

    with TestClient(main.app) as client:     # one shared event loop, as in the real server
        upload = {}
        t = threading.Thread(target=lambda: upload.update(r=client.post(
            "/categorize", headers=auth,
            files={"file": ("stmt.csv", csv_bytes, "text/csv")}, data={"label": "Test"})))
        t.start()
        time.sleep(0.3)                      # the upload is now inside the model call

        started = time.monotonic()
        page = client.get("/history", headers=auth)
        waited = time.monotonic() - started
        t.join()

    assert page.status_code == 200
    assert waited < 0.8, f"a page waited {waited:.2f}s for the upload"
    assert upload["r"].status_code == 200
