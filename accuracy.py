"""
How the categorizer is doing, and which rules would fix its mistakes.

summarize(transactions, corrections, cache, user_rules) is the entry point.

── On the numbers this reports ───────────────────────────────────────────────

The error rate here is a FLOOR, not a rate, and the UI has to say so. A
mistake is only counted if it was noticed and corrected; an expense filed
under the wrong category that never caught the eye is indistinguishable from
a correct one. The true rate can only be higher than what this shows.

It is also per-description, not per-transaction. The cache answers for a
description once it has been corrected, so the categorizer gets exactly one
chance to be wrong about each one and later occurrences never re-test it.

Corrections carry an `origin`: "logged" ones were recorded live and know what
the model actually guessed; "reconstructed" ones were recovered afterwards by
diffing history against the cache, and cannot tell a model error from the user
changing their mind months later. Both are counted, separately.
"""

from collections import Counter, defaultdict

from categorize import (
    match_rules_key, match_user_rules, match_user_rules_key,
)
from clean import merchant_key

# A rule earns its place by covering more than the one transaction that
# prompted it — otherwise a cache entry already does the job.
MIN_TRANSACTIONS_FOR_RULE = 2

# Categorizations settled enough to veto a suggested rule: an explicit user
# correction (cache), the curated built-in table (rule), a rule the user
# already added (user_rule), or the credit-card-payment detector (auto).
# Notably absent is "llm" — an unconfirmed guess is the thing being fixed.
# "cache_provisional" is deliberately absent alongside "llm": a remembered
# guess is still a guess, and must not be able to veto a suggested rule.
AUTHORITATIVE_SOURCES = frozenset({"cache", "rule", "user_rule", "auto"})


def _llm_rows(transactions):
    return [t for t in transactions if t.get("source") == "llm"]


def redundant_llm_calls(transactions) -> dict:
    """
    LLM calls spent re-answering a description it had already been asked about.

    Historical: /categorize used to keep no record of a model guess, so an
    unconfirmed one was asked again on every upload. It now remembers each
    guess provisionally (categorize.provisional_entry) and a later upload
    reuses it with source "cache_provisional", not "llm" — so these counts
    come from rows uploaded before that, and new uploads don't add to them.
    """
    rows = _llm_rows(transactions)
    keys = Counter(merchant_key(t.get("description", "")) for t in rows)
    repeated = {k: n for k, n in keys.items() if n > 1}
    return {
        "calls":          len(rows),
        "distinct_keys":  len(keys),
        "redundant":      len(rows) - len(keys),
        "worst": [
            {"key": k, "calls": n}
            for k, n in sorted(repeated.items(), key=lambda kv: -kv[1])[:10]
        ],
    }


def _cache_category(entry):
    return entry["category"] if isinstance(entry, dict) else entry


def _stem(key: str) -> str:
    """
    The leading words of a description, which is what a rule matches on.

    Trailing punctuation is dropped so "PAYMENT - THANK YOU" suggests
    "PAYMENT" rather than the ragged "PAYMENT -".
    """
    words = key.split()[:2]
    while words and not words[-1][-1:].isalnum():
        words[-1] = words[-1].rstrip("-–—:;,.*/&")
        if not words[-1]:
            words.pop()
        else:
            break
    return " ".join(words).strip()


def suggest_rules(transactions, corrections, cache, user_rules=None) -> list[dict]:
    """
    Patterns worth promoting from one-off corrections into a rule.

    The cache is keyed on the exact normalised description, so it cannot
    generalise: TACO BELL, TACO BELL MADISON and TACO BELL 300MADISON are three
    separate entries for one merchant, and every new variant costs another LLM
    call. A rule covers all of them.

    A suggestion is only made when nothing already matches — never propose a
    rule the categorizer would have applied anyway.
    """
    user_rules = user_rules or []

    # Group corrections by the leading words of their key, which is what a rule
    # would actually match on.
    by_stem: dict[tuple, set] = defaultdict(set)
    for c in corrections:
        key = (c.get("key") or "").strip().upper()
        corrected = c.get("corrected")
        if not key or not corrected:
            continue
        stem = _stem(key)
        if stem:
            by_stem[(stem, corrected)].add(key)

    suggestions = []
    for (stem, category), corrected_keys in by_stem.items():
        # stem is already a normalized key, so match on it directly —
        # normalize() is not idempotent and would mangle it.
        if match_rules_key(stem) or match_user_rules_key(stem, user_rules):
            continue                     # already covered; nothing to suggest

        # Simulate the rule against real data using the SAME matcher that would
        # run in production. Checking prefixes instead would model different
        # behaviour than the rule actually has: "PAYMENT" looks harmless by
        # prefix, but as a word-boundary match it also catches
        # "ACH:VENMO -PAYMENT" and would refile eight peer transfers as a
        # credit-card bill. A suggestion that would overrule an existing
        # categorization is not offered at all.
        probe = [{"pattern": stem, "category": category}]
        matched, conflicts = [], []
        for t in transactions:
            if not match_user_rules(t.get("description", ""), probe):
                continue
            matched.append(t)
            current = t.get("category")
            # Only a settled categorization can veto a suggestion. A row the
            # model guessed and nobody confirmed is exactly what the rule is
            # meant to correct — counting it as a conflict would reject every
            # useful rule, including "TFR TO", which exists precisely because
            # four of its rows were guessed as Transport.
            if t.get("source") in AUTHORITATIVE_SOURCES and current and current != category:
                conflicts.append(current)

        if conflicts or len(matched) < MIN_TRANSACTIONS_FOR_RULE:
            continue

        keys = {merchant_key(t.get("description", "")) for t in matched}
        suggestions.append({
            "pattern":       stem,
            "category":      category,
            "transactions":  len(matched),
            "distinct_keys": len(keys),
            "corrections":   len(corrected_keys),
            "examples":      sorted(keys)[:4],
        })

    suggestions.sort(key=lambda s: (-s["transactions"], -s["distinct_keys"], s["pattern"]))
    return suggestions


def summarize(transactions, corrections, cache, user_rules=None) -> dict:
    user_rules = user_rules or []
    corrections = corrections or []

    coverage = Counter(t.get("source") for t in transactions)

    # Denominator is DISTINCT descriptions, not transactions. A correction is
    # recorded once per description, so dividing it by a transaction count
    # would mix units and understate the rate — the categorizer gets exactly
    # one chance to be wrong about each description, not one per row.
    llm_keys = {
        merchant_key(t.get("description", ""))
        for t in transactions if t.get("source") == "llm"
    }
    llm_total = len(llm_keys)

    by_origin = Counter(c.get("origin", "logged") for c in corrections)
    llm_errors = [c for c in corrections if c.get("source") == "llm"]

    confused = Counter(
        (c["predicted"], c["corrected"])
        for c in corrections
        if c.get("predicted") and c.get("corrected") and c["predicted"] != c["corrected"]
    )

    return {
        "coverage": {
            "by_source": dict(coverage),
            "total":     len(transactions),
        },
        "corrections": {
            "total":         len(corrections),
            "by_origin":     dict(by_origin),
            "llm_errors":    len(llm_errors),
            "llm_descriptions": llm_total,
            # Floor, not a rate — see the module docstring.
            "floor_error_rate": (
                round(len(llm_errors) / llm_total * 100, 1) if llm_total else None
            ),
        },
        "confused_pairs": [
            {"predicted": a, "corrected": b, "count": n}
            for (a, b), n in confused.most_common(10)
        ],
        "redundant_llm": redundant_llm_calls(transactions),
        "suggested_rules": suggest_rules(transactions, corrections, cache, user_rules),
        "user_rules": user_rules,
    }
