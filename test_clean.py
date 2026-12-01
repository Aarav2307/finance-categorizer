"""Unit tests for clean.py — run with: python -m pytest test_clean.py -v"""

import pytest
from clean import clean_description, merchant_key


# ── Spec examples (all 15 required cases) ────────────────────────────────────

@pytest.mark.parametrize("raw,expected", [
    # Dictionary hits
    ("AplPay CTLP*CANTEEN CHARLOTTE",             "Canteen Vending"),
    ("AplPay CPI*CANTEEN VFITCHBURG",             "Canteen Vending"),
    ("UBER EATS help.uber.com",                   "Uber Eats"),
    ("AplPay 7-ELEVEN 3372CHICAGO",               "7-Eleven"),
    ("OPENAI *CHATGPT SUBSSAN FRANCISCO",         "ChatGPT"),
    ("AplPay APPLE.COM/BILINTERNET CHARGE",       "Apple"),
    ("AMAZON.COM AMZN.COM/BILL",                  "Amazon"),
    ("THE NORTH FACE.COM (888)863-1968",          "The North Face"),
    ("AplPay RAISING CANESMADISON",               "Raising Cane's"),
    ("AplPay PINKUS MARKETMADISON",               "Pinkus Market"),
    ("PAR*MOKA - BOOKSTOREMADISON",               "Moka"),
    ("AplPay STOP N SHOP #MADISON",               "Stop N Shop"),
    ("AplPay TACO BELL 300MADISON",               "Taco Bell"),
    ("AplPay TARGET",                             "Target"),
    # Generic stripping
    ("SP ALDO",                                   "Aldo"),
])
def test_spec_examples(raw, expected):
    assert clean_description(raw) == expected, f"Input: {raw!r}"


# ── Dictionary — key selection ────────────────────────────────────────────────

def test_longest_key_wins_amazon_vs_amzn():
    # Both AMAZON and AMZN match; AMAZON is longer and should win (same result)
    assert clean_description("AMAZON.COM AMZN.COM/BILL") == "Amazon"

def test_dictionary_case_insensitive():
    assert clean_description("Netflix") == "Netflix"
    assert clean_description("NETFLIX") == "Netflix"

def test_apple_bill_variant():
    assert clean_description("APPLE.COM/BILL") == "Apple"

def test_apple_bilinternet_variant():
    assert clean_description("APPLE.COM/BILINTERNET CHARGE") == "Apple"

def test_wholefds_expands():
    assert clean_description("WHOLEFDS MKT") == "Whole Foods"

def test_trader_joes():
    assert clean_description("TRADER JOE'S #123") == "Trader Joe's"


# ── Generic — payment-method prefix stripping ────────────────────────────────

def test_aplpay_prefix():
    assert clean_description("AplPay CORNER BAKERY") == "Corner Bakery"

def test_aplpay_all_caps():
    assert clean_description("APLPAY CORNER BAKERY") == "Corner Bakery"

def test_sq_prefix():
    assert clean_description("SQ *BLUE BOTTLE COFF") == "Blue Bottle Coff"

def test_tst_prefix():
    assert clean_description("TST* CHIPOTLE") == "Chipotle"

def test_paypal_prefix():
    assert clean_description("PP*GAME PURCHASE") == "Game Purchase"

def test_sp_prefix_before_letter():
    # "SP " followed by a letter → Shopify prefix, strip it
    assert clean_description("SP ALDO") == "Aldo"

def test_sp_prefix_before_number_untouched():
    # "SP 123" — not a Shopify prefix (followed by digit), leave it
    result = clean_description("SP 123 STORE")
    assert result != "Aldo"          # must not strip "SP 123"


# ── Generic — POS terminal prefix stripping ──────────────────────────────────

def test_par_prefix_stripped():
    assert clean_description("PAR*LOCAL DINER") == "Local Diner"

def test_cpi_prefix_stripped():
    result = clean_description("CPI*SUNRISE CAFE")
    assert result == "Sunrise Cafe"

def test_ctlp_prefix_stripped():
    result = clean_description("CTLP*SUNRISE CAFE")
    assert result == "Sunrise Cafe"


# ── Generic — trailing city / address noise ──────────────────────────────────

def test_trailing_digit_city_stripped():
    assert clean_description("SQ *SHELL GAS 3372CHICAGO") == "Shell Gas"

def test_trailing_hash_city_stripped():
    result = clean_description("SQ *CORNER SHOP #MADISON")
    assert "MADISON" not in result.upper()

def test_trailing_city_with_space():
    result = clean_description("SQ *CORNER SHOP CHICAGO")
    assert "CHICAGO" not in result.upper()


# ── Generic — title case and apostrophe fix ───────────────────────────────────

def test_title_case_applied():
    assert clean_description("SQ *CORNER CAFE") == "Corner Cafe"

def test_apostrophe_not_uppercased():
    # Apostrophes in generic-path results must not produce "Foo'S"
    result = clean_description("SQ *CASEY'S GENERAL STORE")
    assert result == "Casey's General Store"


# ── New merchant dictionary entries ──────────────────────────────────────────

def test_ianspizza_dot_com():
    assert clean_description("ianspizza.com") == "Ian's Pizza"

def test_nafnafgrill_no_spaces():
    assert clean_description("Nafnafgrill") == "Naf Naf Grill"

def test_fedex_with_trailing_id():
    assert clean_description("Fedex Offic416000041") == "FedEx"

def test_conrads_with_city():
    assert clean_description("Conrads - Madiso") == "Conrads Grill"

def test_paypal_ach():
    assert clean_description("Ach:Paypal -Inst Xfer") == "PayPal"

def test_subway_with_store_number():
    assert clean_description("Subway 39688") == "Subway"

def test_starbucks_with_store():
    assert clean_description("Starbucks Store 0230") == "Starbucks"

def test_uber_pending():
    assert clean_description("UBR* PENDING.UBER.CO") == "Uber"


# ── Specific bank patterns ────────────────────────────────────────────────────

def test_transfer_from_checking():
    assert clean_description("Web Branch:Tfr From Ck") == "Transfer from Checking"

def test_transfer_to_checking():
    assert clean_description("Web Branch:Tfr To Ck") == "Transfer to Checking's"

def test_transfer_from_savings():
    assert clean_description("Web Branch:Tfr From Sv") == "Transfer from Savings"

def test_university_payroll():
    assert clean_description("Ach:University Of Wi -Payroll") == "Paycheck"

def test_university_direct_deposit():
    assert clean_description("Ach:University Of Wi -Dir Dep") == "Paycheck"

def test_atm_deposit():
    assert clean_description("Atm 7884:Deposit Uw Credit 03/17/26 22:16") == "ATM Deposit"


def test_atm_withdrawals_are_one_merchant():
    """Each withdrawal's descriptor carries its own machine, place and
    timestamp; keyed raw, a correction never reached the next one and the
    model was re-asked (and answered "Income") every month."""
    from clean import merchant_key
    variants = [
        "ATM 7884:WITHDRAWAL PAI ATM 09/10/26 22:03",
        "ATM 7884:Withdrawal UW CREDIT 02/11/26 16:54",
        "ATM 5527:WITHDRAWAL UW CREDIT 09/24/25 13:23",
        "ATM:WITHDRAWAL UW CREDIT 03/08/26 23:06",
    ]
    assert {clean_description(v) for v in variants} == {"ATM Withdrawal"}
    assert {merchant_key(v) for v in variants} == {"ATM WITHDRAWAL"}
    # Deposits stay a separate identity.
    assert merchant_key("ATM 7884:DEPOSIT UW CREDIT 09/10/26 21:55") == "ATM DEPOSIT"


# ── Zelle and Venmo patterns ──────────────────────────────────────────────────

def test_zelle_middle_initial_stripped():
    assert clean_description("Web Branch:Zelle NIKHIL A SHA 800-533-6773") == "Zelle — Nikhil Sharma"

def test_zelle_phone_stripped_resolves_to_contact():
    assert clean_description("Web Branch:Zelle NIKHIL SHARM 800-533-6773") == "Zelle — Nikhil Sharma"

def test_zelle_full_name_with_phone():
    assert clean_description("Web Branch:Zelle NIKHIL SHARMA 800-533-6773") == "Zelle — Nikhil Sharma"

def test_zelle_middle_initial_single_name():
    assert clean_description("Web Branch:Zelle Dev A S 800-533-6773") == "Zelle — Dev"

def test_zelle_full_name_match():
    assert clean_description("Web Branch:Zelle Riya Kapoor 800-533-6773") == "Zelle — Riya Kapoor"

def test_zelle_truncated_first_name_only():
    assert clean_description("Web Branch:Zelle Avery Cha 800-533-6773") == "Zelle — Avery"

def test_zelle_truncated_single_name():
    assert clean_description("Web Branch:Zelle Dev Se 800-533-6773") == "Zelle — Dev"

def test_zelle_full_two_word_name():
    assert clean_description("Web Branch:Zelle Maya Ortiz 800-533-6773") == "Zelle — Maya Ortiz"

def test_zelle_unknown_person_fallback():
    assert clean_description("Web Branch:Zelle Unknown Person 800-533-6773") == "Zelle — Unknown Person"

def test_zelle_no_name():
    assert clean_description("Web Branch:Zelle") == "Zelle"

def test_venmo_payment():
    assert clean_description("Ach:Venmo -Payment") == "Venmo"


# ── New merchant dictionary entries ──────────────────────────────────────────

def test_sephora():
    assert clean_description("Sephora.Com 877-Sephora") == "Sephora"

def test_nike():
    assert clean_description("Nike Inc E-Commerce") == "Nike"

def test_coach_usa():
    assert clean_description("Coach Usa 8669126224") == "Coach USA"

def test_uniqlo():
    assert clean_description("Uniqlo Usa Llc") == "Uniqlo"

def test_wiscard():
    assert clean_description("Wiscard Web") == "Wiscard Deposit"

def test_arbys():
    assert clean_description("Arbys 6804") == "Arby's"


# ── Venmo phone number pattern ────────────────────────────────────────────────

def test_venmo_phone_number():
    assert clean_description("Venmo 8558124430") == "Venmo"


# ── Card Purchase extraction ──────────────────────────────────────────────────

def test_card_purchase_madistan():
    assert clean_description("Card Purchase 09/27 Tst Madistan Madison Wi Card 1234") == "Madistan"

def test_card_purchase_mooyah():
    assert clean_description("Card Purchase 10/11 Mooyah 238 Madison Wi Card 1234") == "Mooyah"

def test_card_purchase_chipotle():
    assert clean_description("Card Purchase 10/18 Chipotle 0312 Madison Wi Card 1234") == "Chipotle"


def test_card_posting_reference_is_not_part_of_the_merchant():
    """Each prefix is unique, so a saved answer never matched these rows."""
    plain = merchant_key("FRESH MADISON MARKET 3361 MADISON WI")
    assert merchant_key("F522300M2000IXFRT FRESH MADISON MARKET 3361 MADISON WI") == plain
    assert merchant_key("F522300M5000IXFRT FRESH MADISON MARKET 3361 MADISON WI") == plain
    assert merchant_key("F522300M3000IXFRT QQ EXPRESS. MADISON WI") == merchant_key("QQ EXPRESS. MADISON WI")
    assert merchant_key("F522300LY00CHGDDA AUTOMATIC PAYMENT - THANK YOU") == \
        merchant_key("AUTOMATIC PAYMENT - THANK YOU")


def test_a_refund_shares_its_purchase_merchant():
    assert merchant_key("NEWEGG INC. DIAMOND BAR CA CREDIT") == merchant_key("NEWEGG INC. 800-390-1119 CA")


@pytest.mark.parametrize("raw,key", [
    ("Birkenstock 180-08672475 CA", "BIRKENSTOCK"),
    ("SHEIN.COM 844-8022500 CA", merchant_key("SHEIN.COM CA")),
    ("ADIDAS US ONLINE STORE 800-9829337 OR", merchant_key("ADIDAS US ONLINE STORE OR")),
    ("IANS PIZZA FRANCES 178-15833699 WI", merchant_key("IANS PIZZA FRANCES WI")),
])
def test_order_and_unhyphenated_phone_numbers_are_not_the_merchant(raw, key):
    assert merchant_key(raw) == key


def test_every_bank_venmo_row_is_one_merchant():
    assert merchant_key("ACH: VENMO -PAYMENT") == merchant_key("ACH:VENMO -PAYMENT") \
        == merchant_key("ACH:VENMO -CASHOUT") == "VENMO"


# ── Where the purchase happened is not who was paid ──────────────────────────

@pytest.mark.parametrize("raw,key", [
    ("MARSHALLS #0752 MADISON WI", "MARSHALLS #0752"),
    ("BURGER KING #27832 CHICAGO IL", "BURGER KING #27832"),
    ("MTA*NYCT PAYGO NEW YORK NY", "NYCT PAYGO"),          # nothing of NEW YORK left
    ("VENMO * New York NY", "VENMO"),
    ("THE GLOBE MADISON WI", "THE GLOBE"),
    ("NAYAX VENDING 66 HUNT VALLEY MD", "NAYAX VENDING 66"),
    # Not a known city: the city is left alone, but a lone state code goes.
    ("VICTORIAS SECRET ONLINE OH", "VICTORIAS SECRET ONLINE"),
    ("WISCONSIN ATHLETICS WI", "WISCONSIN ATHLETICS"),
    ("UBER *TRIP HELP.UBER.COM CA", "UBER TRIP"),
    # ...unless the code is also a word or an abbreviation.
    ("ADIDAS US ONLINE STORE OR", "ADIDAS US ONLINE STORE OR"),
    ("WALGREEN CO", "WALGREEN CO"),
])
def test_a_trailing_city_and_state_is_stripped(raw, key):
    assert merchant_key(raw) == key


@pytest.mark.parametrize("pdf,qfx", [
    ("Card Purchase 09/30 Uw Gordon Dining Madison WI Card 1234", "UW GORDON DINING MADISON WI"),
    ("Card Purchase 10/03 Uw Rhetas Dining Madison WI Card 1234", "UW RHETAS DINING MADISON WI"),
    ("Card Purchase 10/03 Uw Madison Wisc Union Madison WI Card 1234", "UW MADISON WISC UNION MADISON WI"),
])
def test_one_place_is_one_merchant_whichever_export_it_came_from(pdf, qfx):
    assert merchant_key(pdf) == merchant_key(qfx)


def test_tuition_and_rent_get_readable_names():
    """Tuition keeps "Tuition" in its name: recurring.py blocks it from being
    read as a monthly bill by matching that word."""
    from recurring import _is_blocked
    assert merchant_key("ACH:UWMSNBURSAROFFC -6082659738") == "UW-MADISON TUITION"
    assert merchant_key("Uwmsnbursaroffc 6082659738 0001234567 Web ID: Msne000000") == "UW-MADISON TUITION"
    assert _is_blocked("UW-MADISON TUITION")
    assert merchant_key("ACH:123 Example St -Rent") == "RENT"


@pytest.mark.parametrize("raw,name", [
    ("SHEIN.COM 844-8022500 CA", "Shein"), ("TEMU.COM MA", "Temu"), ("EBAY O*12-34567-89012", "eBay"),
])
def test_common_shops_have_their_own_names(raw, name):
    assert clean_description(raw) == name


# ── Chase checking descriptors (the account added Nov 2026) ──────────────────
# Each carries a reference that changes every time; left on, every row was a
# new merchant and went back to Review.

@pytest.mark.parametrize("raw,name", [
    ("Zelle Payment To Nikhil A Sharma 30000000001", "Zelle — Nikhil Sharma"),
    ("Zelle Payment From Dev Se 30000000002", "Zelle — Dev"),
    ("Zelle Payment To Maya Jpm99D1D9Q4Y", "Zelle — Maya Ortiz"),
    ("Zelle Payment From Unknown Person 30000000003", "Zelle — Unknown Person"),
    ("09/24 Online Transfer To Sav ...1234 Transaction#: 30000000004", "Transfer to Savings"),
    ("Online Transfer From Sav ...1234 Transaction#: 30000000005", "Transfer from Savings"),
    ("10/28 Payment To Chase Card Ending IN 1234", "Chase Card Payment"),
    ("Real Time Payment Credit Recd From Aba/Contr Bnk-000000000 From:", "Real-Time Payment Received"),
    ("Fid Bkg Svc LLC Moneyline Z00000000 Rdxkl Web ID: 0000000000", "Fidelity"),
    ("ACH:FID BKG SVC LLC -MONEYLINE", "Fidelity"),
])
def test_chase_checking_descriptors(raw, name):
    assert clean_description(raw) == name


def test_chase_savings_transfers_share_uwcus_names():
    assert merchant_key("11/10 Online Transfer To Sav ...1234 Transaction#: 1") == merchant_key("Web Branch:Tfr To Sv 0001")
    assert merchant_key("Online Transfer From Sav ...1234 Transaction#: 2") == merchant_key("Web Branch:Tfr From Sv 0001")


def test_buffalo_wild_wings_abbreviation():
    assert clean_description("BWW MADISON 413 678-514-4100 WI") == "Buffalo Wild Wings"
    assert merchant_key("BWW MADISON 413 678-514-4100 WI") == merchant_key("BUFFALO WILD WINGS 0099 CHICAGO IL")
