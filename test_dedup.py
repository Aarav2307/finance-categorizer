"""Unit tests for dedup.py — run with: python -m pytest test_dedup.py -v"""

from dedup import (
    file_hash, bucket_key, same_transaction, build_index, find_duplicates,
)


def _t(date, amount, description):
    return {"date": date, "amount": amount, "description": description}


# ── file_hash ─────────────────────────────────────────────────────────────────

def test_identical_bytes_hash_equal():
    assert file_hash(b"statement") == file_hash(b"statement")


def test_different_bytes_hash_differ():
    assert file_hash(b"statement a") != file_hash(b"statement b")


# ── bucket_key: date normalisation ────────────────────────────────────────────

def test_date_formats_bucket_together():
    """MM/DD/YYYY and YYYY-MM-DD forms of one day must collide."""
    assert bucket_key(_t("09/05/2025", -10.0, "X")) == bucket_key(_t("2025-09-05", -10.0, "X"))


def test_missing_date_buckets_as_unknown():
    assert bucket_key(_t(None, -10.0, "X"))[0] == "?"


def test_different_days_bucket_apart():
    assert bucket_key(_t("09/05/2025", -10.0, "X")) != bucket_key(_t("09/06/2025", -10.0, "X"))


# ── same_transaction ──────────────────────────────────────────────────────────

def test_same_payment_across_two_bank_formats():
    """The real case: one tuition ACH printed differently by two banks."""
    a = _t("09/05/2025", -9558.49, "ACH:UWMSNBURSAROFFC -6082659738")
    b = _t("2025-09-05", -9558.49, "Uwmsnbursaroffc 6082659738 0000000000 Web ID: MSNE00000")
    assert same_transaction(a, b)


def test_two_people_same_amount_same_day_are_distinct():
    """Bill-splitting means identical amounts on one day are normal. Merging
    these would delete real transactions."""
    a = _t("03/01/2026", -10.0, "Web Branch:Zelle Riya Kapoor 800-533-6773")
    b = _t("03/01/2026", -10.0, "Web Branch:Zelle Avery Cha 800-533-6773")
    assert not same_transaction(a, b)


def test_identical_descriptions_match():
    a = _t("03/01/2026", -50.0, "Web Branch:TFR TO SV 000000101")
    b = _t("03/01/2026", -50.0, "Web Branch:TFR TO SV 000000101")
    assert same_transaction(a, b)


# ── find_duplicates ───────────────────────────────────────────────────────────

def test_reupload_of_same_rows_is_all_duplicates():
    history = [_t("03/01/2026", -2.45, "COFFEE"), _t("03/02/2026", -8.00, "LUNCH")]
    dupes = find_duplicates(list(history), build_index(history))
    assert len(dupes) == 2


def test_new_rows_are_not_duplicates():
    history = [_t("03/01/2026", -2.45, "COFFEE")]
    incoming = [_t("03/09/2026", -19.99, "HARDWARE STORE")]
    assert find_duplicates(incoming, build_index(history)) == []


def test_matching_is_one_to_one_so_real_repeats_survive():
    """April genuinely holds two $1,250 transfers on 04/10. If history has one
    and the upload brings two, exactly one is a duplicate — not both."""
    history = [_t("04/10/2026", -1250.0, "Web Branch:TFR TO SV 000000101")]
    incoming = [
        _t("04/10/2026", -1250.0, "Web Branch:TFR TO SV 000000101"),
        _t("04/10/2026", -1250.0, "Web Branch:TFR TO SV 000000101"),
    ]
    dupes = find_duplicates(incoming, build_index(history))
    assert len(dupes) == 1


def test_duplicate_report_locates_the_row():
    history = [_t("03/02/2026", -8.00, "LUNCH")]
    incoming = [_t("03/01/2026", -2.45, "COFFEE"), _t("03/02/2026", -8.00, "LUNCH")]
    dupes = find_duplicates(incoming, build_index(history))
    assert len(dupes) == 1
    assert dupes[0]["index"] == 1
    assert dupes[0]["amount"] == -8.00


def test_distinct_tuition_instalments_are_not_duplicates():
    """Equal-instalment payment plans produce identical amounts on different
    dates. These are real, separate payments."""
    history = [_t("09/05/2025", -9558.49, "ACH:UWMSNBURSAROFFC -6082659738")]
    incoming = [_t("10/14/2025", -9558.49, "ACH:UWMSNBURSAROFFC -6082659738")]
    assert find_duplicates(incoming, build_index(history)) == []
