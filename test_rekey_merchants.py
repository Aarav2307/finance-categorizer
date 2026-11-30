"""Moving saved answers, dismissals and log entries when merchant names change."""

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "scripts"))
import rekey_merchants as rk  # noqa: E402
from categorize import provisional_entry  # noqa: E402


def _snap(**descs):
    """description=old_key pairs, one row each."""
    return {d.replace("_", " "): {"key": k, "rows": 1} for d, k in descs.items()}


GUESS = provisional_entry("Dining", 0.6)
YOURS = {"category": "Dining", "source": "user_correction", "confidence": 1.0}


def test_a_saved_answer_follows_its_merchant_to_the_new_name():
    snap = {"ZAZA SNACKS LLC MADISON WI": {"key": "ZAZA SNACKS LLC MADISON WI", "rows": 2}}
    mapping, counts, problems = rk.build_mapping(snap, lambda d: "ZAZA SNACKS LLC")
    out, renames, _, _ = rk.rekey_cache({"ZAZA SNACKS LLC MADISON WI": YOURS}, mapping, counts)
    assert out == {"ZAZA SNACKS LLC": YOURS} and not problems
    assert renames == [("ZAZA SNACKS LLC MADISON WI", "ZAZA SNACKS LLC")]


def _merge(a, b):
    snap = {"THE GLOBE MADISON WI": {"key": "THE GLOBE MADISON WI", "rows": 1},
            "THE GLOBE": {"key": "THE GLOBE", "rows": 3}}
    mapping, counts, _ = rk.build_mapping(snap, lambda d: "THE GLOBE")
    return rk.rekey_cache({"THE GLOBE MADISON WI": a, "THE GLOBE": b}, mapping, counts)[0]


def test_a_merge_keeps_your_answer_over_a_guess():
    yours = {**YOURS, "category": "Entertainment"}
    assert _merge(yours, GUESS) == {"THE GLOBE": yours}


def test_two_of_your_answers_that_disagree_go_back_to_review():
    assert _merge(YOURS, {**YOURS, "category": "Entertainment"}) == {}


def test_an_unchanged_name_is_left_exactly_as_it_was():
    snap = {"CHIPOTLE 0312 MADISON WI": {"key": "CHIPOTLE", "rows": 5}}
    mapping, counts, _ = rk.build_mapping(snap, lambda d: "CHIPOTLE")
    assert rk.rekey_cache({"CHIPOTLE": YOURS}, mapping, counts)[:2] == ({"CHIPOTLE": YOURS}, [])


def test_an_orphan_gets_only_the_city_state_change():
    """A saved name no description produces any more is not re-cleaned."""
    assert rk._new_name("OLD SHOP CHICAGO IL", {}) == "OLD SHOP"
    assert rk._new_name("SQ *ODD-NAME 123", {}) == "SQ *ODD-NAME 123"


def test_dismissals_and_log_entries_are_renamed():
    mapping = {"MARSHALLS #0752 MADISON WI": "MARSHALLS #0752"}
    assert rk.rekey_dismissals(
        ["03/01/2026|89.0|MARSHALLS #0752 MADISON WI", "03/01/2026|89.0|MARSHALLS #0752 MADISON WI#1",
         "03/02/2026|5.0|CHIPOTLE"], mapping) == \
        ["03/01/2026|89.0|MARSHALLS #0752", "03/01/2026|89.0|MARSHALLS #0752#1", "03/02/2026|5.0|CHIPOTLE"]
    assert rk.rekey_log([{"key": "MARSHALLS #0752 MADISON WI", "corrected": "Shopping"}], mapping) == \
        [{"key": "MARSHALLS #0752", "corrected": "Shopping"}]


def test_a_name_whose_descriptions_now_disagree_is_reported():
    snap = {"A ONE": {"key": "OLD", "rows": 1}, "A TWO": {"key": "OLD", "rows": 2}}
    mapping, _, problems = rk.build_mapping(snap, lambda d: d)
    assert mapping == {"OLD": "A TWO"} and "OLD now splits" in problems[0]


def test_the_dry_run_writes_nothing(tmp_path, monkeypatch):
    tmp_path = tmp_path / "data"          # conftest keeps its own files in tmp_path
    tmp_path.mkdir()
    files = {"SNAPSHOT_PATH": {"THE GLOBE MADISON WI": {"key": "THE GLOBE MADISON WI", "rows": 1}},
             "CACHE_PATH": {"THE GLOBE MADISON WI": YOURS},
             "DISMISSALS_PATH": [], "LOG_PATH": []}
    for name, data in files.items():
        path = tmp_path / f"{name}.json"
        path.write_text(json.dumps(data))
        monkeypatch.setattr(rk, name, path)
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    monkeypatch.setattr(sys, "argv", ["rekey_merchants.py", "apply"])
    assert rk.main() == 0
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before

    monkeypatch.setattr(sys, "argv", ["rekey_merchants.py", "apply", "--write"])
    assert rk.main() == 0
    assert json.loads((tmp_path / "CACHE_PATH.json").read_text()) == {"THE GLOBE": YOURS}
