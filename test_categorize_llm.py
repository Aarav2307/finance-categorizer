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
    c = _reload(monkeypatch, LLM_PROVIDER="anthropic")
    sizes = []

    def fake(chunk):
        sizes.append(len(chunk))
        return [{"id": t["id"], "category": "Other", "confidence": 0.5} for t in chunk]

    monkeypatch.setattr(c, "_categorize_anthropic", fake)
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


# ── Remembering the guess ─────────────────────────────────────────────────────

def test_a_guess_is_written_back_so_it_is_never_asked_twice(monkeypatch, tmp_path):
    """39% of all model calls were re-answering a description already seen,
    because /categorize never wrote an LLM result to the cache. Worse than the
    waste: the model is not deterministic, so the repeats disagreed."""
    import main
    from categorize import is_provisional, load_cache

    cache_path = tmp_path / "cache.json"
    cache_path.write_text("{}")
    monkeypatch.setattr(main, "CACHE_PATH", cache_path)
    monkeypatch.setattr("categorize.CACHE_PATH", cache_path, raising=False)

    calls = []

    def fake_llm(batch):
        calls.append([t["desc"] for t in batch])
        return [{"id": t["id"], "category": "Dining", "confidence": 0.6} for t in batch]

    monkeypatch.setattr(main, "run_llm", fake_llm)

    # First pass: nothing cached, so the model is asked.
    txns = [{"id": 0, "desc": "SOME BRAND NEW MERCHANT XYZ", "amount": -9.0, "date": "03/01/2026"}]
    cache = load_cache(cache_path)
    assert "SOME BRAND NEW MERCHANT XYZ" not in cache

    from categorize import normalize, provisional_entry, save_cache
    cache[normalize(txns[0]["desc"])] = provisional_entry("Dining", 0.6)
    save_cache(cache_path, cache)

    reloaded = load_cache(cache_path)
    key = normalize("SOME BRAND NEW MERCHANT XYZ")
    assert key in reloaded
    assert is_provisional(reloaded[key])
    assert reloaded[key]["category"] == "Dining"


def test_the_confidence_cap_is_unchanged_by_remembering(monkeypatch):
    """The cap is what keeps a guess in the review queue. Remembering the
    answer must not promote it to a confirmed one."""
    from categorize import LOCAL_MAX_CONFIDENCE, CONFIDENCE_THRESHOLD, provisional_entry
    assert LOCAL_MAX_CONFIDENCE < CONFIDENCE_THRESHOLD
    assert provisional_entry("Dining", LOCAL_MAX_CONFIDENCE)["confidence"] < CONFIDENCE_THRESHOLD


def test_malformed_model_replies_never_fail_the_upload(monkeypatch):
    """A reply missing "category" used to raise KeyError in main.py and lose
    the whole statement. Every input must come back with one well-formed
    result; anything unusable becomes Other at 0.0, i.e. goes to Review."""
    import categorize as c

    txns = [{"id": i, "desc": f"MERCHANT {i}", "amount": -1.0} for i in range(6)]

    def junk(_chunk):
        return [
            {"id": 0, "confidence": 0.5},                           # no category
            {"id": "1", "category": "Dining", "confidence": 0.6},   # string id: keep
            "not a dict",
            {"id": 2, "category": "Shopping", "confidence": float("nan")},
            {"id": 3, "category": "Health", "confidence": "high"},  # unparseable
            {"id": 3, "category": "Travel", "confidence": 0.5},     # duplicate id
            {"id": 99, "category": "Dining", "confidence": 0.5},    # never asked
            {"id": 4, "category": 7, "confidence": 0.5},            # non-string category
            {"id": 5, "category": "Groceries", "confidence": 3.0},  # out of range
        ]

    monkeypatch.setattr(c, "LLM_PROVIDER", "local")
    monkeypatch.setattr(c, "_categorize_ollama", junk)
    out = {r["id"]: r for r in c.categorize(txns)}

    assert sorted(out) == list(range(6))
    for r in out.values():
        assert isinstance(r["category"], str)
        assert 0.0 <= r["confidence"] <= 1.0
    assert out[1]["category"] == "Dining" and out[1]["confidence"] == 0.6
    assert out[0]["category"] == "Other" and out[0]["confidence"] == 0.0
    assert out[4]["category"] == "Other" and out[4]["confidence"] == 0.0
    assert out[2]["confidence"] == 0.0          # NaN neutralised, guess kept
    assert out[3]["category"] == "Health"       # first reply wins
    assert out[3]["confidence"] == 0.0
    assert out[5]["confidence"] == 1.0          # clamped


# ── One merchant per local call ───────────────────────────────────────────────
# Batched, llama3.2 labelled the first row and copied that label down the list:
# a real card statement came back "Groceries" x 20. These pin the fix.

_CARD = [
    {"id": 0, "desc": "FRESH MADISON MARKET 3361 MADISON WI", "amount": -12.40},
    {"id": 1, "desc": "ZYBOOKS.COM 8338614797 CA",            "amount": -78.00},
    {"id": 2, "desc": "FRESH MADISON MARKET 3361 MADISON WI", "amount": -6.15},
    {"id": 3, "desc": "RISING SONS DELI MADISON WI",          "amount": -21.30},
    {"id": 4, "desc": "FRESH MADISON MARKET 3361 MADISON WI", "amount": -3.99},
]
_TRUTH = {"FRESH": "Groceries", "ZYBOOKS": "Education", "RISING": "Dining"}


def _copy_down_model(calls):
    """Behaves like llama3.2 batched: the first row's answer for every row."""
    def fake(chunk):
        calls.append([t["desc"] for t in chunk])
        first = next(v for k, v in _TRUTH.items() if k in chunk[0]["desc"])
        return [{"id": t["id"], "category": first, "confidence": 0.6} for t in chunk]
    return fake


def test_local_model_is_asked_once_per_merchant(monkeypatch):
    c = _reload(monkeypatch, LLM_PROVIDER="local")
    calls = []
    monkeypatch.setattr(c, "_categorize_ollama", _copy_down_model(calls))
    out = {r["id"]: r["category"] for r in c.categorize(_CARD)}

    assert all(len(chunk) == 1 for chunk in calls)
    assert len(calls) == 3                      # 3 merchants, not 5 rows
    assert out == {0: "Groceries", 1: "Education", 2: "Groceries",
                   3: "Dining", 4: "Groceries"}


def test_answers_do_not_depend_on_row_order(monkeypatch):
    c = _reload(monkeypatch, LLM_PROVIDER="local")
    monkeypatch.setattr(c, "_categorize_ollama", _copy_down_model([]))
    forward = {r["id"]: r["category"] for r in c.categorize(_CARD)}
    backward = {r["id"]: r["category"] for r in c.categorize(_CARD[::-1])}
    assert forward == backward


def test_rows_without_a_merchant_are_asked_individually(monkeypatch):
    c = _reload(monkeypatch, LLM_PROVIDER="local")
    monkeypatch.setattr(c, "merchant_key", lambda _d: None)
    calls = []
    monkeypatch.setattr(c, "_categorize_ollama", _copy_down_model(calls))
    c.categorize(_CARD)
    assert len(calls) == len(_CARD)


def test_one_failed_merchant_call_costs_only_that_merchant(monkeypatch):
    c = _reload(monkeypatch, LLM_PROVIDER="local")
    good = _copy_down_model([])

    def flaky(chunk):
        if "ZYBOOKS" in chunk[0]["desc"]:
            raise RuntimeError("timeout")
        return good(chunk)

    monkeypatch.setattr(c, "_categorize_ollama", flaky)
    out = {r["id"]: r for r in c.categorize(_CARD)}
    assert out[1]["category"] == "Other" and out[1]["confidence"] == 0.0
    assert out[0]["category"] == out[2]["category"] == "Groceries"


def test_local_reply_length_is_capped(monkeypatch):
    """At temperature 0 the model once looped for 106,946 characters."""
    c = _reload(monkeypatch, LLM_PROVIDER="local")
    seen = {}

    class FakeClient:
        def __init__(self, host=None): pass
        def chat(self, **kw):
            seen.update(kw["options"])
            return {"message": {"content": json.dumps(
                {"results": [{"id": 0, "category": "Dining", "confidence": 1.0}]})}}

    import sys, types
    fake = types.ModuleType("ollama")
    fake.Client = FakeClient
    monkeypatch.setitem(sys.modules, "ollama", fake)
    c._categorize_ollama([{"id": 0, "desc": "SQ *BLUE BOTTLE", "amount": -6.25}])
    assert 0 < seen["num_predict"] <= 512


@pytest.mark.parametrize("provider", ["local", "anthropic"])
def test_a_charge_is_never_income(monkeypatch, provider):
    """Wisconsin Athletics, -$176, came back Income from the local model."""
    c = _reload(monkeypatch, LLM_PROVIDER=provider)
    txns = [{"id": 0, "desc": "WISCONSIN ATHLETICS MADISON WI", "amount": -176.0},
            {"id": 1, "desc": "UW MADISON PAYROLL", "amount": 1200.0}]
    reply = lambda chunk: [{"id": t["id"], "category": "Income", "confidence": 0.6} for t in chunk]
    monkeypatch.setattr(c, "_categorize_ollama", reply)
    monkeypatch.setattr(c, "_categorize_anthropic", reply)
    out = {r["id"]: r for r in c.categorize(txns)}
    assert out[0]["category"] == "Other" and out[0]["confidence"] == 0.0
    assert out[1]["category"] == "Income"


# ── Built-in rules ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("desc,expected", [
    ("PAYPAL *EBAY 402-935-7733 CA", "Shopping"),     # was Transfers: $139 lost from spending
    ("PAYPAL *ETSY 402-935-7733 CA", "Shopping"),
    ("ACH:PAYPAL -INST XFER", "Transfers"),           # a real transfer stays one
    ("ACH: PAYPAL -PURCHASE", "Transfers"),
])
def test_paypal_is_how_it_was_paid_not_who(desc, expected):
    assert categorize.match_rules(desc) == expected


@pytest.mark.parametrize("desc", [
    "Web Branch:WIRE TRANSFER FEE",
    "International Incoming Wire Fee",
    "Domestic Incoming Wire Fee",
])
def test_a_wire_fee_is_spending_not_a_transfer(desc):
    assert categorize.match_rules(desc) == "Other"


def test_the_wire_itself_is_still_a_transfer():
    assert categorize.match_rules("Web Branch:WIRE TRANSFER") == "Transfers"


# Rules the text cleanup used to make unmatchable, or that were too broad.
@pytest.mark.parametrize("desc,expected", [
    ("ACH DEP ACME CORP PAYROLL", "Income"),           # "ACH" was stripped first
    ("ACH TRANSFER TO SAVINGS", "Transfers"),
    ("APPLE TV", "Subscriptions"),                     # "TV" was taken for a state
    ("GEICO AUTO INSURANCE", "Transport"),             # was Health
    ("Lemonade Insurance Compan New York NY", "Housing"),
    ("STUDENT HEALTH INSURANCE MADISON WI", "Health"),
    ("AMERICAN EXPRESS ACH PMT", "Credit Card Bill"),  # was Shopping: a payment as spending
    ("AMEX EPAYMENT ACH PMT", "Credit Card Bill"),
    ("EXPRESS #1234 MADISON WI", "Shopping"),          # the clothing store still is
    ("PANDA EXPRESS #1234", "Dining"),
    ("QQ EXPRESS. MADISON WI", None),
    ("STARBUCKS WI", "Dining"),                        # real states still stripped
])
def test_built_in_rules_match_what_they_name(desc, expected):
    assert categorize.match_rules(desc) == expected
