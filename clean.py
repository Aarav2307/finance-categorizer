"""
Merchant identity for raw bank transaction descriptions.

Two public entry points, sharing one resolution so they cannot disagree:

    clean_description(raw) -> str          what the user sees
    merchant_key(raw)      -> str | None   what the app remembers

Raw descriptions are never modified.

── Why these are the same function underneath ────────────────────────────────

They used to be different, and the cache used the weaker one. A single Chipotle
was six separate cache keys — "CHIPOTLE 0312MADISON", "CARD PURCHASE 10/18
CHIPOTLE 0312 MADISON WI CARD 1234", and four more — so correcting it fixed one
of six and the rest kept going back to the model. Across the real data, 37
merchants were split this way and 15 ended up filed under conflicting
categories. Deriving the key from the same resolution as the display name means
what you see is what gets remembered.

merchant_key returns None when a descriptor names no merchant, which is not the
same as an empty string: such a row can never be cached, because there is
nothing there to identify.
"""

import functools
import re
from pathlib import Path

import paths
from store import read_json

KNOWN_MERCHANTS: dict[str, str] = {
    "CANTEEN":        "Canteen Vending",
    # The purchase reads "NEWEGG INC. 800-390-1119 CA" and its refund "NEWEGG
    # INC. DIAMOND BAR CA CREDIT"; without this they were two merchants, and
    # the refund was asked about (and guessed Income) on its own.
    "NEWEGG":         "Newegg",
    "UBER EATS":      "Uber Eats",
    "UBEREATS":       "Uber Eats",
    "PENDING.UBER":   "Uber",
    "UBR*":           "Uber",
    "7-ELEVEN":       "7-Eleven",
    "7 ELEVEN":       "7-Eleven",
    "OPENAI":         "ChatGPT",
    "APPLE.COM/BIL":  "Apple",
    "AMAZON PRIME":   "Amazon Prime",
    "AMZN PRIME":     "Amazon Prime",
    "AMAZON":         "Amazon",
    "AMZN":           "Amazon",
    "NORTH FACE":     "The North Face",
    "RAISING CANE":   "Raising Cane's",
    "IAN'S PIZZA":    "Ian's Pizza",
    "IANSPIZZA":      "Ian's Pizza",
    "NAFNAFGRILL":    "Naf Naf Grill",
    "NAF NAF":        "Naf Naf Grill",
    "TACO BELL":      "Taco Bell",
    "PINKUS MARKET":  "Pinkus Market",
    "MOKA":           "Moka",
    "STOP N SHOP":    "Stop N Shop",
    "NETFLIX":        "Netflix",
    "SPOTIFY":        "Spotify",
    "STARBUCKS":      "Starbucks",
    "HULU":           "Hulu",
    "DOORDASH":       "DoorDash",
    "GRUBHUB":        "Grubhub",
    "CONRADS":        "Conrads Grill",
    "CHIPOTLE":       "Chipotle",
    "SUBWAY":         "Subway",
    "FEDEX":          "FedEx",
    "SEPHORA":        "Sephora",
    "COACH USA":      "Coach USA",
    "UNIQLO":         "Uniqlo",
    "MOOYAH":         "Mooyah",
    "MADISTAN":       "Madistan",
    "WISCARD":        "Wiscard Deposit",
    "ARBYS":          "Arby's",
    "NIKE":           "Nike",
    "LYFT":           "Lyft",
    "INSTACART":      "Instacart",
    "TARGET":         "Target",
    "WALMART":        "Walmart",
    "WHOLEFDS":       "Whole Foods",
    "TRADER JOE":     "Trader Joe's",
    "SHEIN":          "Shein",
    "TEMU":           "Temu",
    "EBAY":           "eBay",
    # Card statements print "BWW MADISON 413 678-514-4100 WI": the chain's
    # abbreviation, then the city and store number. Read as is, the AI took it
    # for Transport.
    "BWW ":           "Buffalo Wild Wings",
    "BUFFALO WILD WINGS": "Buffalo Wild Wings",
}

# Sorted longest-first so the most specific key wins when multiple match.
_KNOWN_KEYS = sorted(KNOWN_MERCHANTS, key=len, reverse=True)

# People you Zelle, so a name the bank truncated ("RIYA KAPOO") resolves to
# the full one. Real names, so they live in zelle_contacts.json (gitignored,
# a JSON list of strings) rather than in the code. Missing file: no contacts.
_ZELLE_CONTACTS_PATH = paths.data_path("zelle_contacts.json")
KNOWN_ZELLE_CONTACTS: list[str] = read_json(_ZELLE_CONTACTS_PATH, [])

US_STATES = (
    'AL|AK|AZ|AR|CA|CO|CT|DE|DC|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|'
    'MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|PR'
)

_LONE_STATES = '|'.join(c for c in US_STATES.split('|') if c not in {'IN', 'OR', 'ME', 'OK', 'HI', 'CO'})

# Longest alternatives first so the regex engine finds them before shorter ones.
_CITIES_PAT = (
    r'(?:SAN FRANCISCO|LOS ANGELES|PHILADELPHIA|HUNT VALLEY|NEW YORK|'
    r'FITCHBURG|CHARLOTTE|BROOKLYN|PORTLAND|HOUSTON|PHOENIX|MIRAMAR|NEWARK|'
    r'MADISON|CHICAGO|SEATTLE|AUSTIN|BOSTON|MIAMI|DALLAS|DENVER|ATLANTA)'
)


# Buy-now-pay-later providers. The transaction is the financing arrangement,
# so it is identified by that rather than by the merchant it happens to name.
_FINANCING_RE = re.compile(r'PAY\s*IN\s*4|AFTERPAY|KLARNA|AFFIRM|SEZZLE|ZIP\s*PAY', re.IGNORECASE)

_PAYPAL_PREFIX_RE = re.compile(r'^(?:ACH\s*:?\s*)?PAYPAL\s*\*?\s*', re.IGNORECASE)

# Descriptors that name no merchant at all — the bank recorded only that a card
# was used, with a timestamp: "POS 7884:PURCHASE 03/10/26 16:15". Five different
# purchases share one such string, so it cannot identify a merchant and must
# never become a cache key answering for all of them.
_OPAQUE_RE = re.compile(
    r'^(?:POS|DEBITCARD|CHECKCARD)\s*\d*\s*:?\s*PURCHASE(?:\s+[\d/:.\s-]*)?$',
    re.IGNORECASE,
)

# "-INST XFER", "-PURCHASE", bare digits: whatever is left after stripping a
# processor prefix, when it names no one.
_NO_MERCHANT_RE = re.compile(r'^[\W\d_]*(?:INST\s*XFER|PURCHASE|TRANSFER|PMT|PAYMENT)?[\W\d_]*$',
                             re.IGNORECASE)


def _has_merchant_name(s: str) -> bool:
    return not _NO_MERCHANT_RE.match(s.strip())


def _remove_middle_initials(name: str) -> str:
    """Strip single-letter tokens (middle initials) from a name string."""
    tokens = name.upper().split()
    return " ".join(t for t in tokens if len(t) > 1)


# The UWCU Visa (card ending 4324, from Oct 2026) puts a posting reference in
# front of some descriptions: "F522300M2000IXFRT FRESH MADISON MARKET ...". It
# is different on every row, so left in place it made each one a new merchant:
# a saved answer never matched and the row went back to Review every month.
_CARD_REF_PREFIX_RE = re.compile(r'^F\d{6}[A-Z0-9]{6,12}\s+(?=\S)')


def _zelle_name(name_part: str) -> str:
    """"Zelle — <name>", with a name the bank truncated resolved to the full
    contact it starts (or is the start of)."""
    if not name_part:
        return "Zelle"
    bank_name_clean = _remove_middle_initials(name_part)
    # Every name starts with "", so an empty one used to match the longest
    # contact and pin an unnamed transfer on a real person.
    if not bank_name_clean.strip():
        return "Zelle"

    best_match = None
    best_len = 0
    for contact in KNOWN_ZELLE_CONTACTS:
        contact_clean = _remove_middle_initials(contact)
        if bank_name_clean.startswith(contact_clean) or contact_clean.startswith(bank_name_clean):
            if len(contact_clean) > best_len:
                best_match = contact
                best_len = len(contact_clean)

    return f"Zelle — {best_match if best_match else name_part.title()}"


# Cleaning a description is a pure function of the text and the contacts list
# (read once at import), and the same few hundred descriptions are cleaned
# tens of thousands of times a request: once per rule per row on the Rules
# page. Remembering the answers keeps that from growing with rules × history.
# reset_caches() is for anything that swaps KNOWN_ZELLE_CONTACTS (the tests).
_CACHE_SIZE = 65536


@functools.lru_cache(maxsize=_CACHE_SIZE)
def clean_description(raw: str) -> str:
    if _CARD_REF_PREFIX_RE.match(raw):
        return clean_description(_CARD_REF_PREFIX_RE.sub('', raw, count=1))
    upper = raw.upper()

    # ── Layer 0: pass-through processors ──────────────────────────────────────
    # PayPal is a way of paying, not who was paid. Left in the merchant
    # dictionary it swallowed the real merchant: PAYPAL *SONYLIV (a
    # subscription), PAYPAL *WALGREEN CO (a pharmacy), PAYPAL *SHARMANIK22 (a
    # person) and ACH:PAYPAL -INST XFER (a transfer) all displayed as "PayPal"
    # and shared one category. Strip it and use whoever follows; fall back to
    # "PayPal" only when nothing meaningful does, which is the bare-transfer
    # case.
    stripped = _PAYPAL_PREFIX_RE.sub('', raw).strip(' -–—*')
    if stripped and stripped.upper() != raw.upper() and _has_merchant_name(stripped):
        return clean_description(stripped)
    if _PAYPAL_PREFIX_RE.search(raw):
        return "PayPal"

    # Buy-now-pay-later financing names the merchant it paid, but the
    # transaction is the financing, not a purchase there. "PAY IN 4 DEPOSIT -
    # COACH USA" is money arriving, and letting it resolve to Coach USA put its
    # Transfers category in charge of four real bus fares.
    if _FINANCING_RE.search(upper):
        m = _FINANCING_RE.search(upper)
        return m.group(0).title().replace('Pay In 4', 'Pay in 4')

    # ── Layer 1: known merchant dictionary ────────────────────────────────────
    for key in _KNOWN_KEYS:
        if key in upper:
            return KNOWN_MERCHANTS[key]

    # ── Specific patterns (bank-specific descriptions with no merchant name) ───
    if re.match(r'Web Branch:Zelle', raw, re.IGNORECASE):
        name_part = re.sub(r'^Web Branch:Zelle\s*', '', raw, flags=re.IGNORECASE).strip()
        name_part = re.sub(r'\s*\d{3}-\d{3}-\d{4}\s*$', '', name_part).strip()
        return _zelle_name(name_part)

    # Chase checking: "Zelle Payment To <Name> 31400000000", "Zelle Payment From
    # <First> A <Last> 31500000000", "Zelle Payment To <Name> Jpm99Dxxxxxx". The
    # trailing reference is new on every payment, so left on, each one was a
    # new merchant that went back to Review.
    m = re.match(r'Zelle Payment (?:To|From)\s+(.*?)(?:\s+(?:Jpm\w+|\d{6,}))?\s*$', raw, re.IGNORECASE)
    if m:
        return _zelle_name(m.group(1).strip())

    # Chase checking to Chase savings: "09/24 Online Transfer To Sav ...0000
    # Transaction#: 30900000000". Same money movement as UWCU's "Tfr To Sv",
    # so the same name; the account digits and transaction number stay out.
    m = re.match(r'(?:\d{2}/\d{2}\s+)?Online Transfer (To|From) Sav\b', raw, re.IGNORECASE)
    if m:
        return f"Transfer {m.group(1).lower()} Savings"
    if re.match(r'(?:\d{2}/\d{2}\s+)?Payment To Chase Card\b', raw, re.IGNORECASE):
        return "Chase Card Payment"
    if re.match(r'Real Time Payment Credit\b', raw, re.IGNORECASE):
        return "Real-Time Payment Received"
    # Fidelity's ACH name with an account and per-transfer code on the end
    # ("FID BKG SVC LLC MONEYLINE Z00000000 ABCDE"): one account, so one merchant.
    if re.match(r'(?:ACH\s*:?\s*)?Fid Bkg Svc\b', raw, re.IGNORECASE):
        return "Fidelity"

    if re.match(r'Web Branch:Tfr From Ck', raw, re.IGNORECASE):
        return "Transfer from Checking"
    if re.match(r'Web Branch:Tfr To Ck', raw, re.IGNORECASE):
        return "Transfer to Checking's"
    if re.match(r'Web Branch:Tfr From Sv', raw, re.IGNORECASE):
        return "Transfer from Savings"
    # The fourth direction was missing, so transfers to savings fell through to
    # generic cleaning and keyed differently from the other three.
    if re.match(r'Web Branch:Tfr To Sv', raw, re.IGNORECASE):
        return "Transfer to Savings"
    if re.match(r'Ach:University Of Wi', raw, re.IGNORECASE):
        return "Paycheck"
    # The bursar's ACH code, not a name anyone would recognise. "Tuition" stays
    # in the name on purpose: recurring.py keeps tuition out of recurring
    # charges by matching it.
    if re.search(r'UWMSNBURSAROFFC|UW\s*MSN\s*BURSAR', raw, re.IGNORECASE):
        return "UW-Madison Tuition"
    # Rent arrives as "<landlord's address> -Rent". The address is the
    # landlord's, not a merchant name, and stays out of the display.
    if re.search(r'\s-\s*Rent\s*$', raw, re.IGNORECASE):
        return "Rent"
    # "ACH: VENMO -PAYMENT" (with a space) is the same Venmo, and keyed apart
    # it missed the saved answer for the rest.
    if re.match(r'Ach:\s*Venmo', raw, re.IGNORECASE):
        return "Venmo"
    if re.match(r'^Venmo\s+\d+', raw, re.IGNORECASE):
        return "Venmo"
    if re.match(r'Atm\s*\d+:Deposit', raw, re.IGNORECASE):
        return "ATM Deposit"
    # Same shape as deposits: the descriptor carries the machine, location and
    # a timestamp ("ATM 7884:WITHDRAWAL PAI ATM 09/10/26 22:03"), so without
    # this every withdrawal was its own merchant — a correction never carried
    # to the next one, and the model was asked afresh each month.
    if re.match(r'Atm\s*\d*:\s*Withdrawal', raw, re.IGNORECASE):
        return "ATM Withdrawal"

    card_match = re.match(
        r'Card Purchase\s+\d{2}/\d{2}\s+(.+?)\s+[A-Za-z]+\s+[A-Z]{2}\s+Card\s+\d+',
        raw, re.IGNORECASE,
    )
    if card_match:
        return clean_description(card_match.group(1).strip())

    # Wells Fargo POS Purchase — "POS Purchase - MM/DD Mach ID XXXX MERCHANT CITY ST ZIP"
    # "Purchase" may have watermark letters inserted, e.g. "POS PMMurchase"
    if re.match(r'POS\s+P[A-Z]*urchase', raw, re.IGNORECASE):
        cleaned = re.sub(r'^POS\s+P[A-Z]*urchase\s*-\s*\d{2}/\d{2}\s+Mach\s+ID\s+\S+\s*', '', raw, flags=re.IGNORECASE)
        cleaned = re.sub(r'\s+\S+(?:,\s*)?\s+(?:USA?|[A-Z]{2})\s+\d{5}.*$', '', cleaned).strip()
        return cleaned.title() if cleaned else 'POS Purchase'

    # Wells Fargo Bill Pay — "Bill Pay - Merchant On-Line …"
    if re.match(r'Bill Pay', raw, re.IGNORECASE):
        m = re.match(r'Bill Pay\s*-\s*(.+?)\s+(?:On-Line|Online|\d{4})', raw, re.IGNORECASE)
        if m:
            return m.group(1).strip().title()
        m = re.match(r'Bill Pay\s*-\s*(.+)', raw, re.IGNORECASE)
        if m:
            return m.group(1).strip().title()
        return 'Bill Pay'

    if re.match(r'ATM Withdrawal', raw, re.IGNORECASE):
        return 'ATM Withdrawal'

    # ── Layer 2: generic stripping ────────────────────────────────────────────
    # Strip any remaining "Web Branch:" prefix before generic processing
    s = re.sub(r'^Web Branch:', '', raw, flags=re.IGNORECASE).strip()

    # Step 1 — strip payment-method prefixes at the start
    s = re.sub(r'^ACH\s*:?\s*', '', s, flags=re.I)   # "ACH:UWMSNBURSAROFFC -608…"
    s = re.sub(r'^(?:AplPay|APLPAY)\s+', '', s)
    s = re.sub(r'^SP\s+(?=[A-Za-z])', '', s)          # Shopify, but not "SP123"
    s = re.sub(r'^(?:PP\*|PAYPAL\s*\*\s*)', '', s, flags=re.I)
    s = re.sub(r'^SQ\s*\*\s*', '', s, flags=re.I)
    s = re.sub(r'^TST\*\s*', '', s, flags=re.I)

    # Step 2 — strip terminal/POS prefixes (2–6 uppercase letters + *)
    s = re.sub(r'^[A-Z]{2,6}\*', '', s)

    # Step 3 — strip URLs and phone numbers
    s = re.sub(r'\s+(?:https?://\S+|\S+\.\S+/\S*)', '', s, flags=re.I)
    s = re.sub(r'\s+\S+\.\w{2,6}\b', '', s, flags=re.I)
    s = re.sub(r'\s*\(?\d{3}\)?[\s.\-]\d{3}[\s.\-]\d{4}', '', s)
    s = re.sub(r'\s*\(\d{3}\)\d{3}-\d{4}', '', s)
    # One hyphen, then 7+ digits: a phone number missing its second hyphen
    # ("SHEIN.COM 844-8022500") or an order/merchant number ("Birkenstock
    # 180-08672475"). Either way not the merchant, and an order number made
    # every purchase at the same shop a new merchant.
    s = re.sub(r'\s+\d{3}-\d{7,}\b', '', s)

    # Step 4 — strip trailing address numbers and city names
    s = re.sub(r'\s*\d+[A-Za-z]+\s*$', '', s)         # "3372CHICAGO", "300MADISON"
    # Processor merchant IDs: "Walgreen Co 4029357733". Four or more digits, so
    # a store number like "Subway 39688" is caught but a street number is not.
    s = re.sub(r'\s+\d{4,}\s*$', '', s)
    # ACH trailing metadata and account numbers, signed or not:
    # "Uwmsnbursaroffc 6082659738 0001234567 Web ID: Msne000000".
    s = re.sub(r'\s*WEB\s*ID\s*:.*$', '', s, flags=re.I)
    s = re.sub(r'(?:\s*-?\d{6,})+\s*$', '', s)
    s = re.sub(r'\s*#[A-Za-z]+\s*$', '', s)            # "#MADISON"
    # "… MADISON WI": where the purchase happened, not who was paid. Some
    # exports print it and some don't (the UWCU card does, the Chase PDF's
    # "Card Purchase" form doesn't), and with it left on, one place became two
    # merchants with two saved answers. Known cities only: "any word + state"
    # would cut "NEW YORK NY" to "NEW" and eat "VICTORIAS SECRET ONLINE OH".
    s = re.sub(r'\s+' + _CITIES_PAT + r'\s+(?:' + US_STATES + r')\s*$', '', s, flags=re.I)
    # A state code left on its own at the end ("SHEIN.COM CA", "UBER *TRIP CA"),
    # usually because the city before it was a web address and went in step 3.
    # Uppercase only, and never a code that is also a word or an abbreviation
    # (IN, OR, ME, OK, HI; CO as in "Walgreen Co").
    s = re.sub(r'(?<=\S)\s+(?:' + _LONE_STATES + r')\s*$', '', s)
    s = re.sub(r'\s*' + _CITIES_PAT + r'\s*$', '', s, flags=re.I)

    # Step 5 — final cleanup
    s = s.strip(' \t-–—')                    # leading/trailing hyphens/dashes
    s = re.sub(r'\s*\*\s*', ' ', s).strip()            # remaining asterisks → space
    s = re.sub(r'\s+', ' ', s).strip()
    # Title case; fix apostrophe: "Cane'S" → "Cane's"
    s = s.title()
    s = re.sub(r"'([A-Z])", lambda m: "'" + m.group(1).lower(), s)

    return s


@functools.lru_cache(maxsize=_CACHE_SIZE)
def merchant_key(raw: str) -> str | None:
    """
    Canonical identity for a merchant: the same resolution as the display name,
    in a stable form the cache, the rules and the grouping all agree on.

    Returns None when the descriptor names no merchant — "POS 7884:PURCHASE
    03/10/26 16:15" is five different purchases sharing one string, and giving
    them a shared key would have one cached answer speak for all of them.
    """
    if not raw or not raw.strip():
        return None
    if _OPAQUE_RE.match(raw.strip()):
        return None

    name = clean_description(raw)
    if not name or not _has_merchant_name(name):
        return None
    return name.upper()


def reset_caches() -> None:
    """Forget remembered cleanings, after KNOWN_ZELLE_CONTACTS changes."""
    clean_description.cache_clear()
    merchant_key.cache_clear()
