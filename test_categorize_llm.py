"""
Tests for the tier-3 provider layer in categorize.py.

These cover the contract that matters for the product's central promise: where
transaction data goes, and that an unreachable model never costs the user their
upload. They do not call a real model.
"""

import importlib
import json

import pytest

import categorize


def _txns(n=3):
    return [{"id": i, "desc": f"MERCHANT {i}", "amount": -10.0 * (i + 1)} for i in range(n)]


def _reload(monkeypatch, **env):
    for k, v in env.items():
        if v is None:
            monkeypatch.delenv(k, raising=False)
        else:
            monkeypatch.setenv(k, v)
    return importlib.reload(categorize)


# ── Provider selection ────────────────────────────────────────────────────────

def test_local_is_the_default(monkeypatch):
    """The advertised path must be the one that runs when nobody configures
    anything — the previous default sent data off-device."""
    c = _reload(monkeypatch, LLM_PROVIDER=None)
    assert c.LLM_PROVIDER == "local"


def test_provider_none_skips_tier_three(monkeypatch):
    c = _reload(monkeypatch, LLM_PROVIDER="none")
    res = c.categorize(_txns(3))
    assert len(res) == 3
    assert all(r["category"] == "Other" and r["confidence"] == 0.0 for r in res)


def test_anthropic_without_key_degrades_instead_of_raising(monkeypatch):
    """This used to 500 the whole upload."""
    c = _reload(monkeypatch, LLM_PROVIDER="anthropic", ANTHROPIC_API_KEY=None)
    res = c.categorize(_txns(2))
    assert len(res) == 2
    assert all(r["confidence"] == 0.0 for r in res)


def test_empty_batch_is_a_noop(monkeypatch):
    c = _reload(monkeypatch, LLM_PROVIDER="local")
    assert c.categorize([]) == []


# ── Resilience ────────────────────────────────────────────────────────────────

def test_model_failure_does_not_lose_the_statement(monkeypatch):
    c = _reload(monkeypatch, LLM_PROVIDER="local")
    monkeypatch.setattr(c, "_categorize_ollama", lambda chunk: (_ for _ in ()).throw(RuntimeError("boom")))
    res = c.categorize(_txns(4))
    assert len(res) == 4
    assert all(r["category"] == "Other" for r in res)


def test_partial_model_response_is_backfilled(monkeypatch):
    """A model that answers for 1 of 3 must not leave 2 transactions missing."""
    c = _reload(monkeypatch, LLM_PROVIDER="local")
    monkeypatch.setattr(c, "_categorize_ollama",
                        lambda chunk: [{"id": chunk[0]["id"], "category": "Dining", "confidence": 0.5}])
    res = c.categorize(_txns(3))
    assert len(res) == 3
    assert {r["id"] for r in res} == {0, 1, 2}


def test_batches_are_chunked(monkeypatch):
    """One oversized request used to blow the token budget mid-upload."""
    c = _reload(monkeypatch, LLM_PROVIDER="local")
    sizes = []

    def fake(chunk):
        sizes.append(len(chunk))
        return [{"id": t["id"], "category": "Other", "confidence": 0.5} for t in chunk]

    monkeypatch.setattr(c, "_categorize_ollama", fake)
    c.categorize(_txns(c.LLM_BATCH_SIZE * 2 + 3))
    assert max(sizes) <= c.LLM_BATCH_SIZE
    assert len(sizes) == 3


# ── Response parsing ──────────────────────────────────────────────────────────

def test_parses_results_envelope():
    raw = json.dumps({"results": [{"id": 0, "category": "Dining", "confidence": 0.9}]})
    assert categorize._parse_results(raw)[0]["category"] == "Dining"


def test_parses_bare_array_from_small_model():
    raw = json.dumps([{"id": 0, "category": "Dining", "confidence": 0.9}])
    assert len(categorize._parse_results(raw)) == 1


def test_strips_markdown_fences():
    raw = '```json\n{"results": [{"id": 0, "category": "Dining", "confidence": 0.9}]}\n```'
    assert len(categorize._parse_results(raw)) == 1


def test_recovers_json_embedded_in_prose():
    raw = 'Sure! Here you go:\n{"results": [{"id": 0, "category": "Dining", "confidence": 0.9}]}\nHope that helps.'
    assert len(categorize._parse_results(raw)) == 1


def test_unparseable_response_raises_for_the_caller_to_absorb():
    with pytest.raises(json.JSONDecodeError):
        categorize._parse_results("no json at all here")


# ── Confidence handling ───────────────────────────────────────────────────────

def test_local_confidence_is_capped_below_the_review_threshold(monkeypatch):
    """llama3.2 reports 1.0 on everything, including what it gets wrong, so its
    self-report is replaced with a value that always asks for confirmation."""
    c = _reload(monkeypatch, LLM_PROVIDER="local")

    class FakeClient:
        def __init__(self, host=None): pass
        def chat(self, **kw):
            return {"message": {"content": json.dumps(
                {"results": [{"id": 0, "category": "Groceries", "confidence": 1.0}]})}}

    import sys, types
    fake = types.ModuleType("ollama")
    fake.Client = FakeClient
    monkeypatch.setitem(sys.modules, "ollama", fake)

    res = c._categorize_ollama([{"id": 0, "desc": "SQ *BLUE BOTTLE", "amount": -6.25}])
    assert res[0]["confidence"] == c.LOCAL_MAX_CONFIDENCE
    assert res[0]["confidence"] < c.CONFIDENCE_THRESHOLD


def teardown_module():
    """Leave the module in its default state for other test files."""
    importlib.reload(categorize)
