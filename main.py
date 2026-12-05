import hashlib, io, csv, json, logging, re, string
from datetime import datetime, timedelta, timezone, date as date_type
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional
import pdfplumber
from recurring import detect_recurring
from store import DataFileError, read_json, write_json, write_lock

from fastapi import FastAPI, UploadFile, File, HTTPException, Form, Depends, Security, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
import anyio
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel
import bcrypt
# PyJWT, not python-jose: jose pulled in ecdsa, which has an unfixable flaw,
# and has had repeated key-confusion bugs. Same tokens, so no one is logged out.
import jwt
from jwt import InvalidTokenError as JWTError

from categorize import (
    normalize, match_rules, match_user_rules, categorize as run_llm,
    load_cache, save_cache, get_category_from_cache,
    provisional_entry, is_provisional,
    ALLOWED, CACHE_PATH, LOCAL_MAX_CONFIDENCE, RULES,
)
from clean import clean_description, merchant_key
import dedup
import settle
import ocr
import backup
import formats
import paths
import ofx
import spec_format
import merchants
import accuracy

# ── Auth config ───────────────────────────────────────────────────────────────
def _secret_key() -> str:
    """
    The key login tokens are signed with. It was a constant in this file, so
    anyone who read the code could sign a valid token for any account.

    SECRET_KEY from the environment (.env) if set; otherwise a random key made
    once and kept in .secret_key in the data folder, so logins survive a
    restart.
    """
    import os, secrets
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    path = paths.data_path(".secret_key")
    # An install whose data hasn't been moved yet keeps using its key, rather
    # than minting a new one in the empty data folder and logging everyone out.
    for existing in (path, paths.CODE_DIR / ".secret_key"):
        if existing.is_file():
            return existing.read_text().strip()
    key = secrets.token_urlsafe(48)
    paths.ensure_data_dir()
    path.write_text(key)
    path.chmod(0o600)
    return key

SECRET_KEY = _secret_key()
ALGORITHM = "HS256"
TOKEN_EXPIRE_DAYS = 7

def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()

def verify_password(password: str, hashed: str) -> bool:
    return bcrypt.checkpw(password.encode(), hashed.encode())
bearer_scheme = HTTPBearer()

# All in paths.DATA_DIR, never beside the code (see paths.py).
USERS_PATH = paths.data_path("users.json")
HISTORY_DIR = paths.data_path("history")
ZELLE_NAMES_PATH = paths.data_path("zelle_names.json")
ACCOUNTS_PATH        = paths.data_path("accounts.json")
SETTLE_OVERRIDES_PATH = paths.data_path("settle_overrides.json")
ANOMALY_DISMISSALS_PATH = paths.data_path("anomaly_dismissals.json")
CORRECTIONS_LOG_PATH = paths.data_path("corrections_log.json")
# Guesses you confirmed as right. Kept apart from the corrections log, which
# is the record of what the categorizer got wrong (accuracy, alternatives).
REVIEW_LOG_PATH      = paths.data_path("review_log.json")
USER_RULES_PATH      = paths.data_path("user_rules.json")
RECURRING_CACHE_PATH = paths.data_path("recurring_cache.json")
# Statement layouts described as data (spec_format.py). Gitignored: a spec
# can carry text from the user's own statements.
LEARNED_FORMATS_DIR = paths.data_path("learned_formats")

log = logging.getLogger("uvicorn.error")   # shows in the server's own output


def backup_sources() -> dict:
    """
    Everything backup.py copies: {name in the archive: live path}; a folder
    means every *.json in it. Read at call time, so it follows the paths
    wherever they currently point. Left out on purpose: recurring_cache.json
    (derived, rebuilt on its own) and .secret_key (losing it only means
    logging in again; a copy in every backup is a risk).
    """
    import clean
    return {
        "history":                 HISTORY_DIR,
        "learned_formats":         LEARNED_FORMATS_DIR,
        "cache.json":              CACHE_PATH,
        "accounts.json":           ACCOUNTS_PATH,
        "users.json":              USERS_PATH,
        "settle_overrides.json":   SETTLE_OVERRIDES_PATH,
        "user_rules.json":         USER_RULES_PATH,
        "corrections_log.json":    CORRECTIONS_LOG_PATH,
        "review_log.json":         REVIEW_LOG_PATH,
        "anomaly_dismissals.json": ANOMALY_DISMISSALS_PATH,
        "zelle_names.json":        ZELLE_NAMES_PATH,
        "zelle_contacts.json":     clean._ZELLE_CONTACTS_PATH,
    }


def _safety_backup(what: str) -> str:
    """A backup before a delete. No backup, no delete."""
    try:
        return backup.snapshot(f"before-delete-{what}").name
    except backup.BackupError as e:
        raise HTTPException(500, f"Couldn't make a safety copy first, so nothing was deleted: {e}")
RECURRING_CACHE_TTL  = 3600  # seconds
# Bump when detect_recurring's logic or output shape changes, so cached
# patterns computed by an older algorithm are discarded rather than served.
# 2: lapse detection, chronological price-change detection, occurrence floor.
# 3: merchant normalisation fixes (Chase "Card Purchase MM/DD" prefix, leftover
#    ACH punctuation, repeated trailing account numbers) — these change which
#    transactions group together, so older cached patterns are wrong.
# 4: tuition blocked from recurring detection, so cached patterns still holding
#    a "monthly $9,631.82" bursar entry must be discarded.
RECURRING_ALGO_VERSION = 4

@asynccontextmanager
async def _lifespan(_app):
    # Started on new code over an install whose data is still beside it: an
    # empty data folder would look like everything was lost, and would reopen
    # first-run sign-up to anyone.
    legacy = paths.legacy_data_files()
    if legacy and not USERS_PATH.exists():
        raise RuntimeError(
            f"Your data is still in {paths.CODE_DIR}, not in {paths.DATA_DIR}. "
            "Run `python move_data.py` to see what will move, then "
            "`python move_data.py --apply` to move it.")
    log.info("Data: %s", paths.DATA_DIR)
    synced = paths.synced_service(paths.DATA_DIR)
    if synced:
        log.warning("Your data folder %s is inside %s, so it is copied off this Mac. "
                    "Set FC_DATA_DIR to a folder that isn't synced.", paths.DATA_DIR, synced)
    newest = backup.list_backups()
    log.info("Backups: %s (%s)", backup.BACKUP_DIR,
             f"newest {newest[0]['date']:%Y-%m-%d %H:%M}" if newest else "none yet")
    off_mac = backup.off_mac_status(paths.DATA_DIR)
    if off_mac:
        log.warning("Nothing has copied your data off this Mac %s. Time Machine to an "
                    "external drive covers it (FC_OFF_MAC_CHECK=off if you copy it another way).",
                    {"none": "yet", "excluded": "(Time Machine excludes the data folder)",
                     "old": f"since {off_mac.get('last'):%Y-%m-%d}" if off_mac.get("last") else ""}
                    [off_mac["state"]])
    yield


app = FastAPI(lifespan=_lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# Only answer to this computer's own names. The server listens on localhost,
# but a web page you visit can re-point its own domain at 127.0.0.1 ("DNS
# rebinding") and then talk to this API as if it were that site — CORS can't
# stop it, because to the browser it IS that site. The Host header still says
# the page's domain, so that's what is checked. Read per request, so tests
# can add TestClient's "testserver".
ALLOWED_HOSTS = {"localhost", "127.0.0.1", "[::1]", "::1"}


def _host_allowed(host: str) -> bool:
    host = host.strip().lower()
    if host.startswith("["):                      # [::1]:8000
        name = host[: host.find("]") + 1] if "]" in host else host
    else:
        name = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    return name in ALLOWED_HOSTS


# One request that writes at a time. Every write is a load-change-save of a
# whole file, so two at once (two Review corrections) each saved their own copy
# and the later one dropped the other's change. Reads aren't held: every save
# is atomic (store.write_json), so a read never sees a half-written file.
_WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

@app.middleware("http")
async def one_write_at_a_time(request, call_next):
    if request.method not in _WRITE_METHODS:
        return await call_next(request)
    await anyio.to_thread.run_sync(write_lock.acquire)
    try:
        # The first change of the day is preceded by a backup of the day
        # before. A failed backup is logged, not fatal: it must not stop the
        # user saving a correction (deletes, which can't be undone, do refuse).
        try:
            await anyio.to_thread.run_sync(backup.ensure_daily)
        except Exception as e:
            log.error("daily backup failed: %s", e)
        return await call_next(request)
    finally:
        write_lock.release()


@app.middleware("http")
async def only_this_computer(request, call_next):
    # Registered after the write lock, so it runs first: a foreign request is
    # turned away before it can take the lock or trigger a backup.
    if not _host_allowed(request.headers.get("host", "")):
        return JSONResponse(status_code=400, content={"detail": "Unknown host."})
    return await call_next(request)


@app.exception_handler(DataFileError)
def data_file_unreadable(_request, exc: DataFileError):
    # Raised by a read before any write, so the damaged file is left exactly as
    # it was — never treated as empty and overwritten.
    return JSONResponse(status_code=500, content={"detail": (
        f"{exc.path.name} can't be read ({exc.reason}). Nothing was changed. "
        f"Your backups are in {backup.BACKUP_DIR}: `python backup.py list` shows them "
        "and `python backup.py restore <name>` brings one back."
    )})

# ── User storage ──────────────────────────────────────────────────────────────

def load_users() -> list:
    return read_json(USERS_PATH, {}).get("users", [])

def save_users(users: list):
    write_json(USERS_PATH, {"users": users})

def load_zelle_names() -> dict:
    return read_json(ZELLE_NAMES_PATH, {})

def save_zelle_names(names: dict):
    write_json(ZELLE_NAMES_PATH, names)

def load_accounts() -> list:
    return read_json(ACCOUNTS_PATH, {}).get("accounts", [])

def save_accounts(accounts: list):
    write_json(ACCOUNTS_PATH, {"accounts": accounts})

# Accounts start empty. Two particular banks used to be added on first run,
# which gave every new user someone else's accounts, and wrote to the data
# folder merely by loading this module.

# ── JWT helpers ───────────────────────────────────────────────────────────────

def create_token(email: str) -> str:
    expire = datetime.now(timezone.utc) + timedelta(days=TOKEN_EXPIRE_DAYS)
    return jwt.encode({"sub": email, "exp": expire}, SECRET_KEY, algorithm=ALGORITHM)

def require_auth(credentials: HTTPAuthorizationCredentials = Security(bearer_scheme)) -> str:
    """Dependency: verifies the Bearer token and returns the user's email."""
    try:
        payload = jwt.decode(credentials.credentials, SECRET_KEY, algorithms=[ALGORITHM])
        email: str = payload.get("sub")
        if not email:
            raise HTTPException(401, "Invalid token")
    except JWTError:
        raise HTTPException(401, "Invalid or expired token")
    # Every account sees all the data, so a token is only as good as the
    # account behind it: removing an account has to end its logins now, not
    # when its token expires up to TOKEN_EXPIRE_DAYS later.
    if not any(u["email"] == email.lower() for u in load_users()):
        raise HTTPException(401, "This account no longer exists")
    return email

# ── Auth endpoints (no auth required) ─────────────────────────────────────────

class RegisterPayload(BaseModel):
    first_name: str
    last_name: str
    email: str
    phone: str = ""
    password: str

_EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')
MIN_PASSWORD_LEN = 8


def _registration_open() -> bool:
    """Sign-up only creates the first account. Every account sees all of the
    data, so anyone able to sign up later could read everything."""
    return not load_users()


@app.get("/auth/status")
def auth_status():
    return {"registration_open": _registration_open()}


@app.get("/storage")
def storage(_: str = Depends(require_auth)):
    """Whether the data folder is inside a sync service (iCloud Drive,
    Dropbox…), which would copy it off this Mac; and whether anything copies
    it to another drive (backup.off_mac_status)."""
    off_mac = backup.off_mac_status(paths.DATA_DIR)
    if off_mac and off_mac.get("last"):
        off_mac = {**off_mac, "last": off_mac["last"].date().isoformat()}
    return {"synced": paths.synced_service(paths.DATA_DIR), "off_mac": off_mac}


@app.post("/register")
def register(payload: RegisterPayload):
    if not _registration_open():
        raise HTTPException(403, "Sign-ups are closed. Add an account on this computer "
                                 "with `python manage_users.py add`.")
    email = payload.email.strip().lower()
    if not _EMAIL_RE.match(email):
        raise HTTPException(400, "Enter a valid email address.")
    if len(payload.password) < MIN_PASSWORD_LEN:
        raise HTTPException(400, f"Use a password of at least {MIN_PASSWORD_LEN} characters.")
    if not payload.first_name.strip() or not payload.last_name.strip():
        raise HTTPException(400, "Enter your first and last name.")
    users = load_users()
    users.append({
        "email": email,
        "first_name": payload.first_name.strip(),
        "last_name": payload.last_name.strip(),
        "phone": payload.phone.strip(),
        "hashed_password": hash_password(payload.password),
    })
    save_users(users)
    # Auto-login: return token immediately after registration
    return {
        "token": create_token(email),
        "user": {"email": email, "first_name": payload.first_name.strip(),
                 "last_name": payload.last_name.strip()},
    }


# Wrong passwords per email: after MAX_FAILED_LOGINS within the window, /login
# refuses until the window passes. In memory, so a restart clears it — enough
# to make guessing slow, which is the point. Unknown emails are counted the
# same way, so the response never says whether an account exists.
MAX_FAILED_LOGINS = 5
LOGIN_WINDOW = timedelta(minutes=15)
_failed_logins: dict[str, list[datetime]] = {}


def _check_login_throttle(email: str, now: datetime) -> None:
    recent = [t for t in _failed_logins.get(email, []) if now - t < LOGIN_WINDOW]
    _failed_logins[email] = recent
    if len(recent) >= MAX_FAILED_LOGINS:
        wait = LOGIN_WINDOW - (now - recent[0])
        minutes = max(1, int(wait.total_seconds() // 60) + 1)
        raise HTTPException(429, f"Too many attempts. Try again in {minutes} minute"
                                 f"{'' if minutes == 1 else 's'}.")


class LoginPayload(BaseModel):
    email: str
    password: str

@app.post("/login")
def login(payload: LoginPayload):
    email = payload.email.strip().lower()
    now = datetime.now(timezone.utc)
    _check_login_throttle(email, now)
    users = load_users()
    user = next((u for u in users if u["email"] == email), None)
    if not user or not verify_password(payload.password, user["hashed_password"]):
        _failed_logins.setdefault(email, []).append(now)
        raise HTTPException(401, "Incorrect email or password")
    _failed_logins.pop(email, None)
    token = create_token(email)
    return {
        "token": token,
        "user": {"email": user["email"], "first_name": user["first_name"], "last_name": user["last_name"]},
    }

# ── PDF parsing ───────────────────────────────────────────────────────────────

def _parse_amount(s: str) -> float | None:
    """Convert a bank amount string to float. Handles $, commas, (neg) notation, and trailing - (UWCU)."""
    if not s:
        return None
    s = s.strip().replace(',', '').replace('$', '').replace('\xa0', '').replace(' ', '')
    if not s or s == '-':
        return None
    # Parentheses mean negative: (14.50) → -14.50
    if s.startswith('(') and s.endswith(')'):
        s = '-' + s[1:-1]
    # Trailing minus means negative (UWCU debit style): 14.50- → -14.50
    if s.endswith('-'):
        s = '-' + s[:-1]
    try:
        return float(s)
    except ValueError:
        return None

def _is_amount_col(values: list) -> bool:
    """True if >70% of non-empty cells in this column look like numbers."""
    non_empty = [v for v in values if v and str(v).strip()]
    if len(non_empty) < 2:
        return False
    parseable = sum(1 for v in non_empty if _parse_amount(str(v)) is not None)
    return parseable / len(non_empty) > 0.7

def _parse_table(table: list) -> list[dict]:
    """Extract transactions from a single pdfplumber table (Chase-style)."""
    if not table or len(table) < 2:
        return []

    headers = [str(h).strip().lower() if h else '' for h in table[0]]
    rows = table[1:]
    txns = []

    # Identify columns by header keyword
    desc_idx = amt_idx = debit_idx = credit_idx = date_idx = None
    for i, h in enumerate(headers):
        if any(k in h for k in ('description', 'transaction', 'merchant', 'details', 'memo', 'narration', 'particulars')):
            desc_idx = i
        if any(k in h for k in ('amount', 'total')):
            amt_idx = i
        if any(k in h for k in ('debit', 'withdrawal', 'dr')):
            debit_idx = i
        if any(k in h for k in ('credit', 'deposit', 'cr')):
            credit_idx = i
        if any(k in h for k in ('date', 'posted', 'posting')):
            date_idx = i

    # Fall back to column-content detection
    if desc_idx is None or (amt_idx is None and debit_idx is None):
        col_vals = [[] for _ in headers]
        for row in rows:
            for i, cell in enumerate(row):
                col_vals[i].append(str(cell) if cell else '')

        amount_cols = [i for i, v in enumerate(col_vals) if _is_amount_col(v)]
        text_cols   = [i for i in range(len(headers)) if i not in amount_cols]

        if not amount_cols or not text_cols:
            return []

        desc_idx = max(text_cols, key=lambda i: sum(len(v) for v in col_vals[i]))

        if len(amount_cols) >= 2:
            debit_idx, credit_idx = amount_cols[-2], amount_cols[-1]
            amt_idx = None
        else:
            amt_idx = amount_cols[-1]

    for row in rows:
        if desc_idx >= len(row):
            continue
        desc = str(row[desc_idx] or '').strip()
        # Skip balance summary rows
        if not desc or desc.lower() in ('', 'none', 'nan') or 'balance' in desc.lower():
            continue

        amount = None
        if amt_idx is not None and amt_idx < len(row):
            amount = _parse_amount(str(row[amt_idx] or ''))
        elif debit_idx is not None and credit_idx is not None:
            debit  = _parse_amount(str(row[debit_idx]  or '')) if debit_idx  < len(row) else None
            credit = _parse_amount(str(row[credit_idx] or '')) if credit_idx < len(row) else None
            if debit:
                amount = -abs(debit)
            elif credit:
                amount = abs(credit)

        date_str = str(row[date_idx]).strip() if date_idx is not None and date_idx < len(row) and row[date_idx] else None
        if amount is not None:
            txns.append({"description": desc, "amount": amount, "date": date_str})

    return txns

# Matches transaction lines for both UWCU and Chase text-based extraction.
# pdfplumber strips leading whitespace, so lines start directly with MM/DD.
#   UWCU:  "MM/DD description... 2.00- 259.04"   (trailing - = debit)
#   Chase: "MM/DD Description... -12.97 61.27"   (leading - = debit)
# Single spaces between all fields; lazy .+? with backtracking finds the split.
# Group 4 (the trailing balance) is what makes reconciliation below possible —
# both formats print a running balance on every line, so a misread digit
# (OCR's most common failure mode) breaks the chain and is catchable.
# The amount's whole-dollar part is optional: UWCU prints sub-dollar debits
# without a leading zero (".85-", ".90-"), and requiring a digit there dropped
# those rows silently — two real charges vanished from one statement while the
# rest of it parsed cleanly. The balance column has the same shape: an account
# emptied to ".00", or a dividend leaving ".69", dropped the row just the same
# (two rows of the Oct 2026 money-market section). The closing-balance check
# in _reconcile_balance_chain is what now catches this class of loss.
_TXN_LINE_RE = re.compile(
    r'^(\d{2}/\d{2})\s+(.+?)\s+(-?[\d,]*\.\d{2}-?)\s+([\d,]*\.\d{2})\s*$'
)
# Matches UWCU continuation lines: "MM/DD/YY MERCHANT NAME"
# Distinguished from main lines because date is MM/DD/YY (8 chars) not MM/DD (5 chars).
_UWCU_CONT_RE = re.compile(r'^(\d{2}/\d{2}/\d{2})\s+(.+?)\s*$')

# "04/30 Balance Forward ------------------------------------->  146.64"
# Seeds (and, on a second account section within one PDF, resets) the running
# balance the reconciliation chain checks against.
_BALANCE_FORWARD_RE = re.compile(r'Balance\s+Forward.*?([\d,]+\.\d{2})\s*$', re.IGNORECASE)
# Same line when its amount is unreadable — still marks a section boundary.
_BALANCE_FORWARD_ANY_RE = re.compile(r'Balance\s+Forward', re.IGNORECASE)

_WF_MONTH_MAP: dict[str, int] = {
    'january': 1, 'february': 2, 'march': 3, 'april': 4, 'may': 5, 'june': 6,
    'july': 7, 'august': 8, 'september': 9, 'october': 10, 'november': 11, 'december': 12,
}

_MONTH_NAMES = '|'.join(_WF_MONTH_MAP)

# UWCU:  "... Page: 1 Statement Date: 03/31/26"
_STMT_DATE_NUMERIC_RE = re.compile(
    r'Statement\s+Date:\s*(\d{1,2})/(\d{1,2})/(\d{2,4})', re.IGNORECASE
)
# Chase:  "September 26, 2025throughOctober 27, 2025"  (no spaces around "through")
_STMT_PERIOD_RE = re.compile(
    rf'({_MONTH_NAMES})\s+\d{{1,2}},?\s*(\d{{4}})\s*through\s*({_MONTH_NAMES})\s+\d{{1,2}},?\s*(\d{{4}})',
    re.IGNORECASE,
)
# Wells Fargo / generic:  "Statement Date: May 3, 2002"
_STMT_DATE_WORDS_RE = re.compile(
    rf'Statement\s+Date:\s*({_MONTH_NAMES})\s+\d{{1,2}},?\s*(\d{{4}})', re.IGNORECASE
)
# UWCU credit card:  "Statement Closing Date March 25, 2026"  (no colon)
_STMT_CLOSING_RE = re.compile(
    rf'Statement\s+Closing\s+Date\s*:?\s*({_MONTH_NAMES})\s+\d{{1,2}},?\s*(\d{{4}})', re.IGNORECASE
)


def _extract_statement_end(text: str) -> Optional[tuple[int, int]]:
    """
    Return (year, month) of the statement's closing date, or None.

    Statements print transactions as bare MM/DD. Without the statement's own
    year, every date is ambiguous, which is why dateless rows previously fell
    back to stamping YYYY-MM-01 from the upload label. Reading the year off
    the statement itself makes the parsed dates real.
    """
    m = _STMT_DATE_NUMERIC_RE.search(text)
    if m:
        yr = int(m.group(3))
        if yr < 100:
            yr += 2000
        return yr, int(m.group(1))

    m = _STMT_PERIOD_RE.search(text)
    if m:  # use the END of the period
        return int(m.group(4)), _WF_MONTH_MAP[m.group(3).lower()]

    m = _STMT_DATE_WORDS_RE.search(text)
    if m:
        return int(m.group(2)), _WF_MONTH_MAP[m.group(1).lower()]

    # Credit-card statements label it "Statement Closing Date" with no colon.
    m = _STMT_CLOSING_RE.search(text)
    if m:
        return int(m.group(2)), _WF_MONTH_MAP[m.group(1).lower()]

    return None


def _stamp_year(md: str, stmt_end: Optional[tuple[int, int]]) -> str:
    """
    Turn a bare 'MM/DD' into 'MM/DD/YYYY' using the statement's closing month.
    A transaction month later than the closing month belongs to the previous
    year — a 12/28 line on a January statement is last December.
    Returns the input unchanged when the statement year is unknown.
    """
    if not stmt_end:
        return md
    stmt_year, stmt_month = stmt_end
    try:
        mo = int(md.split('/')[0])
    except (ValueError, IndexError):
        return md
    year = stmt_year - 1 if mo > stmt_month else stmt_year
    return f"{md}/{year}"


_PAGE_MARKER_SPAN_RE = re.compile(r'\*end\*(.*?)detail', re.IGNORECASE)
_PAGE_MARKER_WORD = "transaction"


def _strip_page_break_marker(line: str) -> str:
    """
    Remove Chase's "*end*transaction detail" page footer, keeping any real
    transaction text tangled up in it.

    The footer and the first row of the next page are drawn at the same
    position, so pdfplumber interleaves them character by character:

        *end*transac1tion detail0/20 Card Purchase 10/20 Ianspizza.Com ... -6.50 128.04

    The "1" of "10/20" is sitting inside the word "transaction". Deleting the
    footer as a literal substring would take the date's first digit with it,
    and the line would no longer parse — which is how a real $6.50 charge went
    missing from a statement that otherwise looked fine.

    So the footer's own letters are consumed in order and everything else is
    kept. If the span doesn't spell out the footer, the line is returned
    untouched rather than guessed at.
    """
    return spec_format.strip_interleaved(line, _PAGE_MARKER_SPAN_RE, _PAGE_MARKER_WORD)


def _parse_text_statement(text: str) -> tuple[list[dict], list[dict]]:
    """
    Parse text-based bank statements (UWCU and Chase text-extracted lines).
    Both formats share: [whitespace] MM/DD  DESCRIPTION  AMOUNT  BALANCE
    UWCU uses trailing '-' for debits; Chase uses leading '-'.
    UWCU also has continuation lines (MM/DD/YY MERCHANT) that replace the description.
    Dates are emitted as MM/DD/YYYY whenever the statement declares its own date.

    Returns (transactions, balance_warnings). Every UWCU/Chase text line prints
    a running balance, so each parsed amount is checked against
    previous_balance + amount == printed_balance — free reconciliation using
    data the statement already provides, no separate summary-block parser
    needed. This matters most for OCR input: a misread "3" as "8" changes the
    amount but the chain breaks immediately rather than silently landing in
    the wrong total. "Balance Forward" lines seed/reset the chain, so a PDF
    with more than one account section (e.g. checking + savings) reconciles
    each independently.
    """
    stmt_end = _extract_statement_end(text)
    txns: list[dict] = []
    warnings: list[dict] = []
    lines = text.splitlines()
    pending = None
    prev_balance: Optional[float] = None

    for line in lines:
        line = _strip_page_break_marker(line.rstrip())

        bf = _BALANCE_FORWARD_RE.search(line)
        if bf:
            prev_balance = _parse_amount(bf.group(1))
            continue

        # A section boundary whose opening balance OCR mangled ("Balance
        # Forward ---- > -00"). We know a new account section starts here, so
        # carrying the previous section's balance forward would compare against
        # the wrong account and report a mismatch that isn't real — one
        # statement was flagged $15.68 out on exactly this. Reset to unknown
        # instead: the rows still parse, that section just goes unchecked.
        if _BALANCE_FORWARD_ANY_RE.search(line):
            prev_balance = None
            continue

        cont = _UWCU_CONT_RE.match(line)
        if cont and pending is not None:
            merchant = cont.group(2).strip()
            if merchant and not merchant.lower().startswith('id:'):
                pending['description'] = merchant
            txns.append(pending)
            pending = None
            continue

        if pending is not None:
            txns.append(pending)
            pending = None

        m = _TXN_LINE_RE.match(line)
        if not m:
            continue

        desc    = m.group(2).strip()
        amount  = _parse_amount(m.group(3))
        balance = _parse_amount(m.group(4))

        if not desc or 'balance' in desc.lower() or amount is None:
            continue

        if prev_balance is not None and balance is not None:
            expected = round(prev_balance + amount, 2)
            if abs(expected - balance) > 0.01:
                warnings.append({
                    "description": desc, "amount": amount,
                    "expected_balance": expected, "printed_balance": balance,
                })
        # Trust the statement's own printed balance for the next link in the
        # chain, not our computed one — one bad read shouldn't cascade into
        # flagging every transaction after it.
        if balance is not None:
            prev_balance = balance

        pending = {"description": desc, "amount": amount, "date": _stamp_year(m.group(1), stmt_end)}

    if pending is not None:
        txns.append(pending)

    return txns, warnings

# ── Wells Fargo statement parser ──────────────────────────────────────────────

def _is_wells_fargo(text: str) -> bool:
    return bool(re.search(r'WELLS\s+FARGO', text, re.IGNORECASE))


def _parse_wells_fargo_statement(text: str) -> list[dict]:
    lines = text.splitlines()

    # Extract statement date (e.g. "Statement Date: May 3, 2002")
    stmt_year  = date_type.today().year
    stmt_month = date_type.today().month
    for line in lines:
        m = re.search(r'Statement Date:\s*(\w+)\s+(\d{1,2}),?\s+(\d{4})', line, re.IGNORECASE)
        if m:
            mname = m.group(1).lower()
            if mname in _WF_MONTH_MAP:
                stmt_month = _WF_MONTH_MAP[mname]
            stmt_year = int(m.group(3))
            break

    # Extract account-holder surnames from the header block (before "Account Number:").
    # Filter single-char tokens to ignore watermark letters ("ANNIE SMITH L" → "smith").
    surnames: set[str] = set()
    for line in lines:
        if re.search(r'Account Number:', line, re.IGNORECASE):
            break
        stripped = line.strip()
        m = re.match(r'^([A-Z]+(?:\s+[A-Z]+)+)\s*$', stripped)
        if m:
            parts = [p for p in stripped.split() if len(p) > 1]
            if parts:
                surnames.add(parts[-1].lower())

    def _full_date(mm_dd: str) -> str:
        mo = int(mm_dd[:2])
        year = stmt_year - 1 if mo > stmt_month else stmt_year
        return f"{mm_dd}/{year}"

    _AMT_TAIL = re.compile(r'^(.*?)\s+\$?([\d,]+\.\d{2})\s*$')

    def _split_last_amount(s: str) -> tuple[str, str | None]:
        m = _AMT_TAIL.match(s)
        return (m.group(1).strip(), m.group(2)) if m else (s.strip(), None)

    def _clean_wf_desc(desc: str) -> str:
        if re.match(r'Bill Pay', desc, re.IGNORECASE):
            m = re.match(r'Bill Pay\s*-\s*(.+?)\s+(?:On-Line|Online|\d{4})', desc, re.IGNORECASE)
            if m:
                return m.group(1).strip().title()
            m = re.match(r'Bill Pay\s*-\s*(.+)', desc, re.IGNORECASE)
            if m:
                return m.group(1).strip().title()
            return "Bill Pay"
        if re.match(r'ATM Withdrawal', desc, re.IGNORECASE):
            return "ATM Withdrawal"
        return desc

    # State machine
    section: str | None = None   # 'deposits' | 'checks' | 'other_withdrawals'
    pending_date: str | None = None
    pending_desc: str | None = None
    transactions: list[dict] = []

    def flush(amount_str: str | None = None) -> None:
        nonlocal pending_date, pending_desc
        if pending_date is not None and amount_str is not None:
            amt = _parse_amount(amount_str)
            if amt is not None:
                desc = _clean_wf_desc(pending_desc or '')
                signed = abs(amt) if section == 'deposits' else -abs(amt)
                transactions.append({
                    'date':        _full_date(pending_date),
                    'description': desc,
                    'amount':      signed,
                })
        pending_date = None
        pending_desc = None

    _DATE_LINE  = re.compile(r'^(\d{2}/\d{2})\s+(.*)')
    _CHECKS_PAT = re.compile(r'(\d+)\*?\s+(\d{2}/\d{2})\s+([\d,]+\.\d{2})')
    # Suffix allowing 1-3 trailing uppercase letters (watermark noise, e.g. "Other withdrawals PP")
    _WM = r'(?:\s+[A-Z]{1,3})?\s*$'

    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue
        if re.match(r'^[.\-]{10,}', line):
            continue

        # Section transitions; _WM allows trailing watermark noise
        if re.match(r'Deposits and interest' + _WM, line, re.IGNORECASE):
            flush(); section = 'deposits'; continue
        if re.match(r'Checks' + _WM, line, re.IGNORECASE):
            flush(); section = 'checks'; continue
        if re.match(r'Other withdrawals' + _WM, line, re.IGNORECASE):
            flush(); section = 'other_withdrawals'; continue
        if re.match(r'Total\b', line, re.IGNORECASE):
            flush(); section = None; continue

        if section is None:
            continue

        # Checks: "5254 04/08 21.33  5259 04/23 40.00" (two-column)
        if section == 'checks':
            for num, date_str, amt_str in _CHECKS_PAT.findall(line):
                amt = _parse_amount(amt_str)
                if amt is not None:
                    transactions.append({
                        'date':        _full_date(date_str),
                        'description': f'Check #{num}',
                        'amount':      -abs(amt),
                    })
            continue

        # Skip column headers
        if re.match(r'Date\s+Description\s+Amount', line, re.IGNORECASE):
            continue

        date_m = _DATE_LINE.match(line)
        if date_m:
            flush()
            date_str = date_m.group(1)
            rest = date_m.group(2).strip()
            text_part, amt_str = _split_last_amount(rest)
            if amt_str:
                # Single-line transaction
                pending_date = date_str
                pending_desc = text_part
                flush(amt_str)
            else:
                pending_date = date_str
                pending_desc = text_part
        else:
            # Continuation line
            if pending_date is None:
                continue
            text_part, amt_str = _split_last_amount(line)
            if amt_str is None:
                pending_desc = f"{pending_desc} {line}".strip() if pending_desc else line
                continue

            text_lower = text_part.lower()
            # "POS Purchase" may be corrupted by watermark letters (e.g. "POS PMMurchase")
            if pending_desc and re.match(r'POS\s+P[A-Z]*urchase', pending_desc, re.IGNORECASE):
                # Continuation is "Merchant City State Zip" — strip city/state/zip
                merchant = re.sub(
                    r'\s+\S+(?:,\s*)?\s+(?:USA?|[A-Z]{2})\s+\d{5}\b.*$', '', text_part
                ).strip()
                merchant = re.sub(r'(\s+\d+)+\s*$', '', merchant).strip()
                pending_desc = merchant or 'POS Purchase'
            elif pending_desc and re.match(r'ATM Withdrawal', pending_desc, re.IGNORECASE):
                pass  # keep pending_desc; _clean_wf_desc will reduce it to "ATM Withdrawal"
            elif text_lower in surnames or not text_lower:
                pass  # surname-only line — keep original description
            else:
                pending_desc = f"{pending_desc} {text_part}".strip() if pending_desc else text_part

            flush(amt_str)

    flush()
    return transactions


def parse_pdf(content: bytes) -> list[dict]:
    """Extract transactions from a bank-statement PDF. Thin wrapper around
    parse_pdf_with_report() for callers that don't need OCR/reconciliation
    metadata — kept so the plain-list contract other call sites and tests
    already depend on doesn't change."""
    txns, _ = parse_pdf_with_report(content)
    return txns


# ── Format registry ───────────────────────────────────────────────────────────
#
# Dispatch used to be an implicit ladder inside parse_pdf_with_report: Wells
# Fargo first, then "if fewer than 3 table rows try the text parser", then OCR
# repeating the same ladder. The ordering carried unwritten assumptions (why 3?)
# and, more importantly, nothing forced a new format to prove its parse was
# complete — which is how a credit-card statement came to save zero of its nine
# transactions without erroring.
#
# Now each format states its own detection, parsing and — required —
# reconciliation. Existing parsers are wrapped, not rewritten: their bodies and
# tests are untouched, they just gain an explicit reconcile.

_DEPOSIT_SUMMARY_RE = re.compile(r'DEPOSIT\s+ACCOUNT\s+SUMMARY', re.IGNORECASE)
# "SAVINGS ACCOUNT 1000000101 1,831.65 .500 13.88" — product, account number,
# then the closing balance as the first figure.
_SUMMARY_LINE_RE = re.compile(r"^([A-Z][A-Z'&.\- ]+?)\s+(\d{6,})\s+(-?[\d,]*\.\d{2})\b")


def _closing_balance_checks(text: str) -> list[formats.ReconcileCheck]:
    """
    Each account section ends with a summary printing its closing balance. The
    last balance the parsed rows reach must equal it — the one check that can
    see a row dropped from the END of a section, where the running chain has
    nothing left to contradict it.

    Sections pair with their summary by order, not account number: checking
    and savings share one member number. A section whose opening balance was
    unreadable is skipped rather than guessed at.
    """
    checks: list[formats.ReconcileCheck] = []
    last: Optional[float] = None
    in_summary = False
    for line in text.splitlines():
        line = _strip_page_break_marker(line.rstrip())
        bf = _BALANCE_FORWARD_RE.search(line)
        if bf:
            last = _parse_amount(bf.group(1))
            continue
        if _BALANCE_FORWARD_ANY_RE.search(line):
            last = None
            continue
        if _DEPOSIT_SUMMARY_RE.search(line):
            in_summary = True
            continue
        if in_summary:
            m = _SUMMARY_LINE_RE.match(line.strip())
            if m:
                printed = _parse_amount(m.group(3))
                if last is not None and printed is not None:
                    checks.append(formats.ReconcileCheck(
                        f"closing balance, {string.capwords(m.group(1).strip().lower())}", printed, last,
                    ))
                in_summary, last = False, None
            continue
        m = _TXN_LINE_RE.match(line)
        if m and 'balance' not in m.group(2).lower():
            bal = _parse_amount(m.group(4))
            if bal is not None:
                last = bal
    return checks


def _reconcile_balance_chain(txns: list[dict], text: str) -> formats.ReconcileResult:
    """
    Two checks, both against figures the statement printed itself:
    - every row's running balance follows from the one before (catches a
      misread amount — OCR's usual failure);
    - each account's last balance equals the closing balance in its account
      summary (catches a dropped row, which a consistent chain can't).
    A statement with no account summary (Chase) can only get the first, which
    proves consistency, not completeness — so it says so.
    """
    _, warnings = _parse_text_statement(text)
    chain = [
        formats.ReconcileCheck(
            f"running balance at {w['description'][:40]}",
            w["expected_balance"], w["printed_balance"],
        )
        for w in warnings
    ]
    closing = _closing_balance_checks(text)
    if chain or closing:
        return formats.ReconcileResult(checked=True, checks=closing + chain)
    return formats.ReconcileResult.unverifiable(
        "running balances are self-consistent (does not prove no rows were dropped)"
    )


def _build_format_registry(learned_errors: Optional[list] = None) -> list[formats.StatementFormat]:
    """
    Dispatch order, explicit and in one place. First match wins.

    Hand-written formats come first: they're proven on real statements. Then
    layouts described as data in learned_formats/ (see spec_format.py), which
    are held to the same reconciliation. A spec that can't be used is skipped
    and its reason appended to `learned_errors`.
    """
    learned, problems = spec_format.load_learned_formats(LEARNED_FORMATS_DIR)
    if learned_errors is not None:
        learned_errors.extend(problems)
    return _builtin_formats() + learned


def _builtin_formats() -> list[formats.StatementFormat]:
    return [
        # Most specific first: this needs the issuer AND the credit-card summary
        # structure, so it can't be confused with a UWCU *bank* statement.
        formats.StatementFormat(
            name="uwcu_credit_card",
            detect=formats.detect_uwcu_cc,
            parse=formats.parse_uwcu_cc,
            reconcile=formats.reconcile_uwcu_cc,
            flip_sign=True,   # statements print charges positive; we store expenses negative
        ),
        formats.StatementFormat(
            name="chase_credit_card",
            detect=formats.detect_chase_cc,
            parse=formats.parse_chase_cc,
            reconcile=formats.reconcile_chase_cc,
            flip_sign=True,   # charges print positive; we store expenses negative
        ),
        formats.StatementFormat(
            name="wells_fargo",
            detect=_is_wells_fargo,
            parse=_parse_wells_fargo_statement,
            reconcile=lambda txns, text: formats.ReconcileResult.unverifiable(
                "Wells Fargo section totals are not yet cross-checked"
            ),
        ),
        formats.StatementFormat(
            name="running_balance_statement",   # UWCU bank, Chase text
            detect=lambda text: bool(_parse_text_statement(text)[0]),
            parse=lambda text: _parse_text_statement(text)[0],
            reconcile=_reconcile_balance_chain,
        ),
    ]


def _read_pdf(content: bytes) -> tuple[str, str, int, list[dict]]:
    """(text, "native"|"ocr", page count, rows found in pdfplumber tables)."""
    table_txns: list[dict] = []
    full_text_pages: list[str] = []
    source = "native"
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        page_count = len(pdf.pages)
        for page in pdf.pages:
            for table in (page.extract_tables() or []):
                table_txns.extend(_parse_table(table))
            full_text_pages.append(page.extract_text() or '')
    text = '\n'.join(full_text_pages)

    # No text layer but full-page images => scanned. Read it with OCR.
    if not text.strip():
        scanned, ocr_pages = ocr.is_scanned(content)
        if scanned:
            source, page_count = "ocr", ocr_pages
            text = ocr.extract_text(content)
    return text, source, page_count, table_txns


def extract_statement_text(content: bytes) -> tuple[str, str]:
    """A PDF statement's text and how it was read ("native" or "ocr")."""
    text, source, _, _ = _read_pdf(content)
    return text, source


def parse_pdf_with_report(content: bytes) -> tuple[list[dict], dict]:
    """
    Extract transactions from a statement PDF, plus a report on how it was read:
        {"source": "native"|"ocr", "format": str|None, "page_count": int,
         "balance_warnings": [...], "reconciliation": {...},
         "text_sample": str, "shaped_lines": int}

    Text comes from pdfplumber; if the PDF is a scanned image (no text layer)
    ocr.py rasterizes it and the same parsers run on the OCR output.

    Every parse is reconciled against figures the statement printed itself. The
    caller decides what to do with a failure — this function reports, it does
    not raise.
    """
    report: dict = {
        "source": "native", "format": None, "page_count": 0,
        "balance_warnings": [], "reconciliation": None,
        "text_sample": "", "shaped_lines": 0,
    }

    text, report["source"], report["page_count"], table_txns = _read_pdf(content)

    report["text_sample"] = text[:1500]
    report["shaped_lines"] = formats.looks_like_it_has_transactions(text)
    # For the file check on the Upload page: over the whole text, since the
    # bank's name can sit past the sample (UWCU prints it in the footer).
    report["bank"] = _bank_in_text(text)
    report["looks_like_card"] = bool(_CARD_TEXT.search(text))

    report["learned_format_errors"] = []
    for fmt in _build_format_registry(report["learned_format_errors"]):
        try:
            if not fmt.detect(text):
                continue
        except Exception:      # a detector must never take the upload down
            continue

        txns = fmt.parse(text)
        recon = fmt.reconcile(txns, text)

        if fmt.flip_sign:
            # Reconciliation compared statement-sign figures against the
            # statement's own totals; only now convert to our convention.
            for t in txns:
                t["amount"] = -t["amount"]

        stmt_end = _extract_statement_end(text)
        for t in txns:
            if t.get("date") and str(t["date"]).count('/') == 1:
                t["date"] = _stamp_year(t["date"], stmt_end)

        report["format"] = fmt.name
        report["reconciliation"] = recon.to_dict()
        if fmt.name == "running_balance_statement":
            report["balance_warnings"] = _parse_text_statement(text)[1]
        return txns, report

    # Chase-style tables: no dedicated format entry, so it lands here.
    if table_txns:
        report["format"] = "table"
        report["reconciliation"] = formats.ReconcileResult.unverifiable(
            "table-extracted statement has no summary totals to check against"
        ).to_dict()
        return table_txns, report

    # Nothing matched. The generic floor decides whether that's an empty
    # statement or a parser that failed on a format nobody has written yet.
    report["reconciliation"] = formats.reconcile_generic([], text).to_dict()
    return [], report

# AMEX CSVs embed "           WI" style city+state suffix in the Description field.
_AMEX_STATE_RE = re.compile(r'\s{3,}[A-Z]{2}\s*$')

# Cities AMEX appends to merchant descriptions, sometimes with no space separator
# (e.g. "OPENAI *CHATGPT SUBSSAN FRANCISCO" = merchant "SUBS" + city "SAN FRANCISCO").
_AMEX_CITIES_RE = re.compile(
    r'\s*(SAN FRANCISCO|SAN JOSE|LOS ANGELES|NEW YORK|CHICAGO|SEATTLE|'
    r'AUSTIN|BOSTON|MIAMI|DALLAS|DENVER|ATLANTA|PORTLAND)\s*$',
    re.IGNORECASE,
)

def _clean_amex_desc(desc: str, city: str = '') -> str:
    """Strip trailing city/state from AMEX fixed-width description field."""
    s = _AMEX_STATE_RE.sub('', desc).rstrip()
    if city and len(city) >= 3:
        # Strip city when separated by 2+ spaces (original rule)
        s = re.sub(r'\s{2,}' + re.escape(city.upper()) + r'$', '', s, flags=re.I).rstrip()
    # Strip hardcoded cities — catches both spaced and zero-space concatenation
    # e.g. "CHATGPT SUBSSAN FRANCISCO" → "CHATGPT SUBS" (the "SAN" at end of "SUBS"+"SAN" aligns)
    s = _AMEX_CITIES_RE.sub('', s).rstrip()
    return s


def parse_csv(content: bytes) -> list[dict]:
    text = content.decode("utf-8-sig")  # strip BOM if present
    txns = []
    try:
        reader = csv.DictReader(io.StringIO(text))
        headers = reader.fieldnames or []
        fl = {k.strip().lower(): k for k in headers}  # case-insensitive key map

        # Detect AMEX format by its unique column names
        is_amex = 'city/state' in fl or 'appears on your statement as' in fl

        # Resolve column keys case-insensitively
        desc_key = fl.get('description')
        amt_key  = fl.get('amount')
        date_key = next((fl[k] for k in fl if k == 'date'), None)
        city_state_key = fl.get('city/state')

        if not desc_key or not amt_key:
            raise KeyError("'description' and 'amount' columns are required")

        for i, row in enumerate(reader):
            desc = row[desc_key].strip()

            if is_amex:
                # Parse "CITY\nSTATE" from the dedicated City/State column
                city_raw = ''
                if city_state_key:
                    parts = row[city_state_key].replace('\r', '').split('\n')
                    city_raw = parts[0].strip() if parts else ''
                desc = _clean_amex_desc(desc, city_raw)

            amt_text = (row[amt_key] or '').replace(',', '').strip()
            # A row with no amount at all (a memo line, a pending hold, a blank
            # line) isn't a transaction. It used to raise and reject the whole
            # file; a non-empty amount that isn't a number still does.
            if not amt_text:
                continue
            raw_amt = float(amt_text)
            # AMEX CSVs use positive = charge; our system uses negative = expense
            amount = -raw_amt if is_amex else raw_amt

            txns.append({
                "id": i,
                "desc": desc,
                "amount": amount,
                "date": row.get(date_key) if date_key else None,
            })
    except (KeyError, ValueError) as e:
        raise HTTPException(400, f"CSV parse error: {e}")
    return txns

# ── Credit card payment auto-detection ───────────────────────────────────────

_CC_PAYMENT_RE = re.compile(
    r'\b(AMEX|AMERICAN EXPRESS|CHASE CARD|CITI(?:BANK)?|DISCOVER|CAPITAL ONE|'
    r'CREDIT CARD PAYMENT|CARD PAYMENT|BARCLAYS|SYNCHRONY|APPLE CARD|WELLS FARGO CARD|'
    r'UWCU VISA PAYMENT|UW CREDIT UNION.*VISA)\b',
    re.I,
)

# The same payment seen from the card's side. A credit-card statement records
# it as a credit ("PAYMENT - THANK YOU"), which after the sign flip becomes a
# POSITIVE amount — i.e. it would land in income and inflate earnings, the exact
# mirror of the double-count the bank-side rule prevents.
_CARD_SIDE_PAYMENT_RE = re.compile(
    r'\bPAYMENT\s*[-–—]?\s*THANK\s*YOU\b|\bPAYMENT\s+RECEIVED\b|'
    r'\bONLINE\s+PAYMENT\b|\bAUTOPAY\b',
    re.I,
)


def is_cc_payment(desc: str, account_type: str, amount: float) -> bool:
    """
    True when this row is a credit-card payment rather than real activity —
    money moving between the user's own accounts, so it belongs in Transfers
    and must not be counted as either spending or income.

    Both sides of the same payment are caught:
      bank account,  outflow  →  "UWCU VISA PAYMENT"     (money leaving)
      credit card,   inflow   →  "PAYMENT - THANK YOU"   (debt reduced)
    """
    if account_type == "bank" and amount < 0:
        return bool(_CC_PAYMENT_RE.search(desc))
    if account_type == "credit_card" and amount > 0:
        return bool(_CARD_SIDE_PAYMENT_RE.search(desc))
    return False


# ── Display name helper ───────────────────────────────────────────────────────

def _add_display_names(transactions: list) -> None:
    for t in transactions:
        t['display_name'] = clean_description(t.get('description', ''))


# ── Recurring helpers ─────────────────────────────────────────────────────────

def enrich_with_recurring(transactions: list, ref: date_type) -> tuple[list, list]:
    """Tag each transaction with its recurring metadata and return (transactions, patterns)."""
    # Exclude Transfers from recurring detection to avoid CC payments skewing patterns
    non_transfers = [t for t in transactions if t.get('category') != 'Transfers']
    patterns = detect_recurring(non_transfers, reference_date=ref)
    pattern_map = {p['merchant_key']: p for p in patterns}
    for t in transactions:
        # Must be the same identity detect_recurring keys patterns by — a
        # different normaliser here meant no row ever found its pattern.
        key = merchant_key(t.get('description', ''))
        if key and key in pattern_map:
            p = pattern_map[key]
            t['recurring_frequency'] = p['frequency']
            t['recurring_type']      = p['type']
        else:
            t.pop('recurring_frequency', None)
            t.pop('recurring_type', None)
    return transactions, patterns


# ── History helpers ───────────────────────────────────────────────────────────

def save_to_history(label: str, transactions: list, summary: list,
                    source_hash: str = "", empty_statement: bool = False,
                    account_name: str = "") -> str:
    HISTORY_DIR.mkdir(exist_ok=True)
    # Second-resolution IDs collide when statements are uploaded back to back,
    # and the second one silently overwrote the first one's file — losing an
    # upload outright from an archive whose whole purpose is a complete record.
    # Suffixed rather than made finer-grained so existing IDs stay valid.
    upload_id = datetime.now().strftime("%Y%m%d%H%M%S")
    if (HISTORY_DIR / f"{upload_id}.json").exists():
        n = 2
        while (HISTORY_DIR / f"{upload_id}-{n}.json").exists():
            n += 1
        upload_id = f"{upload_id}-{n}"
    entry = {
        "id": upload_id,
        "label": label,
        "uploaded_at": datetime.now().isoformat(),
        # Hash of the uploaded file, so re-uploading the identical statement is
        # caught outright instead of silently doubling every one of its rows.
        "source_hash": source_hash,
        "transactions": transactions,
        "summary": summary,
        # A month with no activity, kept so the archive reads as a continuous
        # run rather than showing a gap where a quiet month was.
        "empty_statement": empty_statement,
        # Recorded on the upload itself, not inferred from its rows: an empty
        # statement has no rows to carry the account, and without this it was
        # filed under whichever account happened to sort next to it.
        "account_name": account_name,
    }
    write_json(HISTORY_DIR / f"{upload_id}.json", entry)
    return upload_id

# ── Protected endpoints ───────────────────────────────────────────────────────

# Statements here run 35–500 kB (the largest, a scanned PDF). Without a limit
# one wrong file was read whole into memory and handed to OCR.
MAX_UPLOAD_BYTES = 25_000_000


# Which bank a statement is from. PDFs print their name; the earliest one in
# the text wins, since a transaction further down can name another bank
# ("Payment to Chase card" on a UWCU statement). OFX files carry an ID instead.
_BANK_NAMES = [
    ("UWCU", re.compile(r"UW CREDIT UNION|UNIVERSITY OF WISCONSIN CREDIT UNION|\bUWCU\b", re.I)),
    ("Chase", re.compile(r"JPMORGAN CHASE|\bCHASE\b", re.I)),
    ("Amex", re.compile(r"AMERICAN EXPRESS", re.I)),
    ("Wells Fargo", re.compile(r"WELLS FARGO", re.I)),
]
_OFX_FIDS = {"10898": "Chase"}
# The first word an account of that bank is named with here.
_BANK_WORDS = {"UWCU": {"UWCU"}, "Chase": {"CHASE"}, "Amex": {"AMEX", "AMERICAN"}, "Wells Fargo": {"WELLS"}}
_FORMAT_TYPES = {"uwcu_credit_card": "credit_card", "chase_credit_card": "credit_card", "running_balance_statement": "bank", "wells_fargo": "bank"}
_CARD_TEXT = re.compile(r"MINIMUM PAYMENT|NEW BALANCE|CREDIT LIMIT|PAYMENT DUE DATE", re.I)


def _bank_in_text(text: str) -> Optional[str]:
    hits = [(m.start(), name) for name, rx in _BANK_NAMES if (m := rx.search(text))]
    return min(hits)[1] if hits else None


def _check_content(content: bytes, filename: str) -> dict:
    """What a file is, before anything is saved or sent to the model: its
    format, bank, account type, dates and row count, whether it adds up, which
    of your accounts it belongs to, and whether it was already uploaded."""
    ext = filename.lower().rsplit('.', 1)[-1] if '.' in filename else ''
    if ext not in ('pdf', 'ofx', 'qfx', 'csv'):
        raise HTTPException(400, "Choose a PDF, QFX/OFX or CSV statement.")

    duplicate_of = None
    incoming_hash = dedup.file_hash(content)
    for path in HISTORY_DIR.glob("*.json"):
        prior = read_json(path, {})
        if prior.get("source_hash") == incoming_hash:
            duplicate_of = prior.get("label") or "a previous upload"
            break

    bank = account_type = None
    adds_up: Optional[bool] = None
    rows: list[dict] = []
    if ext == 'pdf':
        try:
            rows, report = parse_pdf_with_report(content)
        except Exception as e:
            raise HTTPException(400, f"That PDF couldn't be read: {e}")
        bank = report.get("bank")
        account_type = _FORMAT_TYPES.get(report.get("format") or "") or (
            "credit_card" if report.get("looks_like_card") else None)
        recon = report.get("reconciliation") or {}
        adds_up = recon.get("ok") if recon.get("checked") else None
        kind = "pdf"
    elif ext in ('ofx', 'qfx'):
        stmt = ofx.parse_ofx(content)
        rows = stmt.transactions
        account_type = stmt.account_type
        fid = re.search(rb"<(?:FID|INTU\.BID)>\s*(\d+)", content[:4000])
        bank = _OFX_FIDS.get(fid.group(1).decode()) if fid else None
        adds_up = ofx.reconcile_ofx(stmt).ok
        kind = "ofx"
    else:
        try:
            rows = [{"date": t.get("date")} for t in parse_csv(content)]
        except Exception as e:
            raise HTTPException(400, f"That CSV couldn't be read: {e}")
        kind = "csv"

    dates = sorted((d for d in (str(t.get("date") or "") for t in rows) if d), key=merchants.date_sort_key)
    period = None
    if dates:
        k = merchants.date_sort_key(dates[-1])
        period = k[:7] if re.match(r"\d{4}-\d{2}", k) else None

    # Your account for this bank and type, when exactly one fits.
    account = new_account = None
    if bank:
        words = _BANK_WORDS.get(bank, {bank.upper()})
        fits = [a for a in load_accounts() if a.get("in_use", True)
                and (a["name"].upper().split() or [""])[0] in words
                and (account_type is None or a.get("type") == account_type)]
        if len(fits) == 1:
            account = fits[0]["name"]
            account_type = account_type or fits[0].get("type")
        elif not fits and account_type:
            new_account = {"name": bank if account_type == "bank" else f"{bank} Credit Card", "type": account_type}

    label = None
    if period:
        who = account or (new_account or {}).get("name") or bank
        mon = _MONTH_NAMES_SHORT[int(period[5:]) - 1]
        label = f"{who} {mon} {period[:4]}" if who else f"{mon} {period[:4]}"

    return {
        "kind": kind, "bank": bank, "account_type": account_type,
        "account": account, "new_account": new_account,
        "count": len(rows), "first": dates[0] if dates else None, "last": dates[-1] if dates else None,
        "period": period, "label": label, "adds_up": adds_up, "duplicate_of": duplicate_of,
    }


_MONTH_NAMES_SHORT = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']


@app.post("/upload/check")
async def check_upload(file: UploadFile = File(...), _: str = Depends(require_auth)):
    """Read a file the moment it's chosen, so the page can say what it is and
    pick its account. Nothing is saved and nothing goes to the model."""
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, f"That file is over {MAX_UPLOAD_BYTES // 1_000_000} MB.")
    return await anyio.to_thread.run_sync(_check_content, content, file.filename or "")


@app.post("/categorize")
async def categorize_upload(
    file: UploadFile = File(...),
    label: str = Form(default="Unlabeled"),
    account_name: str = Form(default=""),
    account_type: str = Form(default=""),
    # Escape hatch: save even when the statement's own totals don't add up.
    # Deliberately opt-in, so an unusual-but-valid statement is never a dead
    # end, while the default stays "don't save numbers we can't prove".
    force: bool = Form(default=False),
    _: str = Depends(require_auth),
):
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, f"That file is over {MAX_UPLOAD_BYTES // 1_000_000} MB. "
                                 "A statement is usually well under 1 MB; check it's the right file.")
    # Everything after the read is blocking work: PDF parsing, OCR and the
    # model, which can take a minute. Run on the event loop, it froze the whole
    # server — no page could load until the upload finished. In a worker
    # thread, reads carry on; writes still wait their turn (one_write_at_a_time).
    return await anyio.to_thread.run_sync(
        _categorize_content, content, file.filename or "", label, account_name, account_type, force)


def _refuse_unreconciled(parse_report: dict, force: bool) -> None:
    """
    A parse that doesn't reconcile against the statement's own printed totals
    is not saved. This replaces the previous `allow_empty` rule, which quietly
    accepted a zero-transaction OCR result and is why a credit-card statement
    with nine transactions saved none of them without erroring.
    """
    recon = parse_report.get("reconciliation") or {}
    if recon.get("checked") and not recon.get("ok") and not force:
        raise HTTPException(422, detail={
            "error": "reconciliation_failed",
            "message": (
                "This statement didn't add up, so nothing was saved. "
                + recon.get("summary", "")
            ),
            "format": parse_report.get("format"),
            "source": parse_report.get("source"),
            "reconciliation": recon,
            "hint": "Re-upload with force=true to save it anyway.",
            "learned_format_errors": parse_report.get("learned_format_errors", []),
        })


def _categorize_content(content: bytes, filename: str, label: str, account_name: str,
                        account_type: str, force: bool) -> dict:
    ext = filename.lower().split('.')[-1]

    # Same bytes already ingested? Every row would be counted twice.
    incoming_hash = dedup.file_hash(content)
    for path in HISTORY_DIR.glob("*.json"):
        # A damaged upload fails loudly (DataFileError) rather than being
        # skipped: skipped, its statement could be imported a second time.
        prior = read_json(path, {})
        if prior.get("source_hash") and prior["source_hash"] == incoming_hash:
            raise HTTPException(
                409,
                f"This exact file was already uploaded as \"{prior.get('label', 'a previous upload')}\". "
                f"Uploading it again would double-count every transaction in it.",
            )

    parse_report: dict = {"source": "native", "balance_warnings": [], "reconciliation": None}
    empty_statement = False
    if ext == 'pdf':
        try:
            raw, parse_report = parse_pdf_with_report(content)
        except Exception as e:
            raise HTTPException(400, f"Could not extract transactions from PDF: {e}")

        _refuse_unreconciled(parse_report, force)

        # A month with no activity is a real statement and worth keeping: the
        # point of the archive is an unbroken run of months, and a missing one
        # reads as a gap in the record rather than a quiet period. It is only
        # safe to store because emptiness is *proven* — nothing in the text
        # looks like a transaction, and where the statement prints balances,
        # the opening and closing figures agree. A document that clearly does
        # contain rows we failed to read still fails loudly below.
        empty_statement = not raw and not parse_report.get("shaped_lines")

        if not raw and not empty_statement:
            raise HTTPException(422, detail={
                "error": "no_transactions",
                "message": (
                    "No transactions could be read from this statement. "
                    f"{parse_report['shaped_lines']} lines look like transactions, "
                    "so this is a format we can't read yet rather than an empty statement."
                ),
                "format": parse_report.get("format"),
                "source": parse_report.get("source"),
                "shaped_lines": parse_report.get("shaped_lines", 0),
                "text_sample": parse_report.get("text_sample", "")[:800],
                # A spec in learned_formats/ that was skipped may be why.
                "learned_format_errors": parse_report.get("learned_format_errors", []),
            })
        txns = [{"id": i, "desc": t["description"], "amount": t["amount"], "date": t.get("date")} for i, t in enumerate(raw)]
    elif ext in ('ofx', 'qfx'):
        # The bank's own export: dates are full, signs already ours, and each
        # row carries the bank's transaction ID (fitid) for duplicate checks.
        stmt = ofx.parse_ofx(content)
        parse_report = {"source": "ofx", "format": "ofx", "balance_warnings": [],
                        "reconciliation": ofx.reconcile_ofx(stmt).to_dict()}
        _refuse_unreconciled(parse_report, force)
        if not account_type and stmt.account_type:
            account_type = stmt.account_type
        txns = [{"id": i, "desc": t["description"], "amount": t["amount"], "date": t["date"],
                 **({"fitid": t["fitid"]} if t.get("fitid") else {})}
                for i, t in enumerate(stmt.transactions)]
    elif ext == 'csv':
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError:
            raise HTTPException(400, "CSV must be UTF-8 encoded")
        txns = parse_csv(content)
    else:
        raise HTTPException(400, "Please upload a .csv, .pdf, .ofx or .qfx file")

    # An empty PDF statement is kept on purpose (see above); an empty CSV is
    # still an error, since there is nothing in it to prove it was ever a
    # statement at all.
    if not txns and not empty_statement:
        raise HTTPException(400, "No transactions found in file")

    cache = load_cache(CACHE_PATH)
    user_rules = load_user_rules()
    results = {}
    llm_batch = []

    for t in txns:
        key = merchant_key(t["desc"])
        # A remembered model guess is not the user's word; a rule they wrote is.
        # The guess used to win, so a rule never fixed a merchant the model had
        # already (mis)guessed — the opposite of what the README promises.
        rule_cat = match_user_rules(t["desc"], user_rules)
        if key and key in cache and is_provisional(cache[key]) and rule_cat:
            results[t["id"]] = {"category": rule_cat, "confidence": 1.0, "source": "user_rule"}
        elif key and key in cache:
            cat = get_category_from_cache(cache[key])
            # A remembered guess is not a settled answer: it keeps the low
            # confidence it was given so the row stays in the review queue,
            # rather than arriving as though the user had confirmed it.
            provisional = is_provisional(cache[key])
            results[t["id"]] = {
                "category":   cat,
                "confidence": cache[key].get("confidence", LOCAL_MAX_CONFIDENCE) if provisional else 1.0,
                # Its own source, not "llm": the model was not called here, and
                # reporting otherwise would keep these counted as model calls
                # forever — the exact number this change exists to drive down.
                "source":     "cache_provisional" if provisional else "cache",
            }
        else:
            # User rules run ahead of the built-in table on purpose: a user
            # rule exists because the categorizer produced the wrong answer,
            # so it has to be able to beat a built-in that was the cause. The
            # exact-match cache still outranks both — specific beats general.
            cat = rule_cat
            source = "user_rule"
            if not cat:
                cat, source = match_rules(t["desc"]), "rule"
            if cat:
                results[t["id"]] = {"category": cat, "confidence": 1.0, "source": source}
            else:
                llm_batch.append(t)

    if llm_batch:
        by_id = {t["id"]: t for t in llm_batch}
        dirty = False
        for r in run_llm(llm_batch):
            cat = r["category"] if r["category"] in ALLOWED else "Other"
            results[r["id"]] = {"category": cat, "confidence": r["confidence"], "source": "llm"}
            # Remember it, provisionally. Without this the same description is
            # re-asked on every upload — 39% of all model calls were repeats —
            # and because the model is not deterministic those repeats came
            # back with different categories for the same merchant.
            src = by_id.get(r["id"])
            if src:
                mkey = merchant_key(src["desc"])
                # No key means the descriptor named no merchant, so there is
                # nothing a remembered answer could correctly speak for.
                if mkey:
                    cache[mkey] = provisional_entry(cat, r["confidence"])
                    dirty = True
        if dirty:
            save_cache(CACHE_PATH, cache)

    transactions = []
    totals = {}
    for t in txns:
        r = results.get(t["id"], {"category": "Other", "confidence": 0.0, "source": "llm"})
        category = r["category"]
        auto_transfer = False
        if is_cc_payment(t["desc"], account_type, t["amount"]):
            category = "Credit Card Bill"
            auto_transfer = True
        txn = {
            "id": t["id"],
            "description": t["desc"],
            "amount": t["amount"],
            "date": t.get("date"),
            "category": category,
            "confidence": r["confidence"],
            "source": "auto" if auto_transfer else r["source"],
            # A remembered guess is as unconfirmed as a fresh one — both wait
            # in the review queue until the user settles them. Whatever the
            # model's confidence: a confident Claude guess used to skip Review
            # here, then reappear in it on reload (every remembered guess is
            # provisional), so the flag flipped between the two views.
            "needs_review": (not auto_transfer
                             and r["source"] in ("llm", "cache_provisional")),
        }
        if account_name:
            txn["account_name"] = account_name
            txn["account_type"] = account_type
        if auto_transfer:
            txn["auto_transfer"] = True
        if t.get("fitid"):
            txn["fitid"] = t["fitid"]
        transactions.append(txn)
        totals[category] = round(totals.get(category, 0.0) + t["amount"], 2)

    summary = [
        {"category": k, "total": v}
        for k, v in sorted(totals.items(), key=lambda x: x[1])
    ]

    transactions, recurring = enrich_with_recurring(transactions, date_type.today())

    # Rows that already exist in history — typically statement periods that
    # overlap at a month boundary. Reported, never dropped: the user decides
    # whether it is a real repeat charge or a genuine duplicate.
    duplicates = dedup.find_duplicates(
        transactions, dedup.build_index(_load_all_transactions())
    )

    upload_id = save_to_history(label, transactions, summary, incoming_hash,
                                empty_statement, account_name)
    # Already saved, so the whole-history universe includes this upload.
    _annotate_settle(transactions)
    _add_display_names(transactions)
    return {
        "upload_id":   upload_id,
        "transactions": transactions,
        "summary":     summary,
        "recurring":   recurring,
        "duplicates":  duplicates,
        # How the PDF was read, so the UI can ask for a closer look when it
        # matters: "ocr" means this came from a scanned image via Tesseract,
        # not a real text layer, and balance_warnings lists any transaction
        # whose printed running balance didn't reconcile against the
        # previous one — the signature of a misread digit.
        "parse_source":     parse_report.get("source", "native"),
        "balance_warnings": parse_report.get("balance_warnings", []),
        # Which layout was recognised, and the arithmetic proving the parse
        # was complete against the statement's own totals.
        "statement_format": parse_report.get("format"),
        "reconciliation":   parse_report.get("reconciliation"),
        "forced":           bool(force),
        # A month with no activity, stored deliberately so the archive has no
        # gap. Flagged so the results page can say so rather than showing an
        # empty table that looks like a failure.
        "empty_statement":  bool(empty_statement),
    }


class ReviewPayload(BaseModel):
    description: str
    category: str

@app.post("/review")
def save_review(payload: ReviewPayload, _: str = Depends(require_auth)):
    if payload.category not in ALLOWED:
        raise HTTPException(400, f"Category must be one of: {', '.join(sorted(ALLOWED))}")
    cache = load_cache(CACHE_PATH)
    key = merchant_key(payload.description)
    if not key:
        raise HTTPException(400, "That description doesn't name a merchant, so it can't be saved as a rule.")
    previous = cache.get(key)
    cache[key] = payload.category
    save_cache(CACHE_PATH, cache)
    logged_at = datetime.now().isoformat(timespec="seconds")
    append_confirmations([{"key": key, "description": payload.description,
                           "category": payload.category, "at": logged_at}])
    # What was there before goes back to the page, so Undo can put it back.
    return {"status": "saved", "key": key, "category": payload.category,
            "previous": previous, "logged_at": logged_at}


@app.get("/cache")
def get_cache(_: str = Depends(require_auth)):
    cache = load_cache(CACHE_PATH)
    entries = []
    for k, v in sorted(cache.items()):
        if isinstance(v, dict):
            entries.append({"key": k, "category": v.get("category", "Other"), "source": v.get("source", "")})
        else:
            entries.append({"key": k, "category": str(v), "source": ""})
    return {"entries": entries}


class CorrectPayload(BaseModel):
    description: str
    category: str
    # What the categorizer had guessed, so the correction records a
    # before-and-after rather than just an answer. Optional: an older client
    # that doesn't send them still corrects fine, it just logs less.
    predicted_category:   Optional[str]   = None
    predicted_source:     Optional[str]   = None
    predicted_confidence: Optional[float] = None

@app.post("/correct")
def save_correction(payload: CorrectPayload, _: str = Depends(require_auth)):
    if payload.category not in ALLOWED:
        raise HTTPException(400, f"Category must be one of: {', '.join(sorted(ALLOWED))}")
    cache = load_cache(CACHE_PATH)
    key = merchant_key(payload.description)
    if not key:
        raise HTTPException(400, "That description doesn't name a merchant, so a correction can't be remembered for it.")
    previous = cache.get(key)
    cache[key] = {"category": payload.category, "source": "user_correction", "confidence": 1.0}
    save_cache(CACHE_PATH, cache)

    # The cache write above is destructive — it replaces the guess with the
    # answer. Logging here is what preserves the pair, and is the only record
    # of what the categorizer actually got wrong.
    logged_at = None
    if payload.predicted_category and payload.predicted_category != payload.category:
        logged_at = datetime.now().isoformat(timespec="seconds")
        append_correction({
            "key":         key,
            "description": payload.description,
            "predicted":   payload.predicted_category,
            "corrected":   payload.category,
            "source":      payload.predicted_source,
            "confidence":  payload.predicted_confidence,
            "at":          logged_at,
            "origin":      "logged",
        })
    return {"status": "saved", "key": key, "category": payload.category,
            "previous": previous, "logged_at": logged_at}


@app.delete("/cache")
def delete_cache_entry(key: str, _: str = Depends(require_auth)):
    cache = load_cache(CACHE_PATH)
    if key not in cache:
        raise HTTPException(404, f"Key '{key}' not found in cache")
    safety = _safety_backup("answer")
    del cache[key]
    save_cache(CACHE_PATH, cache)
    return {"status": "deleted", "key": key, "backup": safety}


_MONTH_FROM_NAME: dict[str, int] = {
    'jan': 1, 'feb': 2, 'mar': 3, 'apr': 4, 'may': 5, 'jun': 6,
    'jul': 7, 'aug': 8, 'sep': 9, 'sept': 9, 'oct': 10, 'nov': 11, 'dec': 12,
    'january': 1, 'february': 2, 'march': 3, 'april': 4, 'june': 6,
    'july': 7, 'august': 8, 'september': 9, 'october': 10, 'november': 11, 'december': 12,
}

def _label_to_date(label: str) -> str | None:
    """Return a YYYY-MM-01 fallback date extracted from a statement label.

    Handles labels like 'UWCU Jan 2026', 'Chase Oct 2025', 'Amex (12th Dec 2025)'.
    Returns None if neither a month name nor a 4-digit year can be found.
    """
    year_m = re.search(r'\b(20\d{2})\b', label)
    if not year_m:
        return None
    year = year_m.group(1)
    for name, month in _MONTH_FROM_NAME.items():
        if re.search(r'\b' + name + r'\b', label, re.IGNORECASE):
            return f"{year}-{month:02d}-01"
    return None


def _apply_label_date_fallback(transactions: list, label: str) -> None:
    """For any transaction missing a date, inject a synthetic YYYY-MM-01 derived from the label."""
    fallback = _label_to_date(label)
    if not fallback:
        return
    for t in transactions:
        if not t.get("date"):
            t["date"] = fallback


def _upload_meta(transactions: list) -> dict:
    """Return max_txn_date (ISO str) and account_name for a list of transactions."""
    from recurring import _parse_date
    ref = date_type.today()
    dates = []
    account_name = ""
    for t in transactions:
        d = _parse_date(t.get("date"), ref)
        if d:
            dates.append(d)
        if not account_name and t.get("account_name"):
            account_name = t["account_name"]
    return {
        "max_txn_date": max(dates).isoformat() if dates else None,
        "account_name": account_name,
    }


@app.get("/history")
def list_history(_: str = Depends(require_auth)):
    HISTORY_DIR.mkdir(exist_ok=True)
    uploads = []
    # Totals per upload use the same categories and peer-transfer rule as the
    # dashboard, so a year's uploads add up to that year's months.
    cat_cache, user_rules = load_cache(CACHE_PATH), load_user_rules()
    known = _classify_universe(_load_all_transactions())
    for path in sorted(HISTORY_DIR.glob("*.json"), reverse=True):
        data = read_json(path)
        _apply_label_date_fallback(data["transactions"], data.get("label", ""))
        apply_saved_categories(data["transactions"], cat_cache, user_rules)
        apply_cc_payment_rule(data["transactions"])
        _annotate_settle(data["transactions"], known=known)
        meta = _upload_meta(data["transactions"])
        # Prefer the account stored on the upload; fall back to whatever its
        # rows say, for records saved before that was recorded.
        meta["account_name"] = data.get("account_name") or meta["account_name"]
        uploads.append({
            "id": data["id"],
            "label": data["label"],
            "uploaded_at": data["uploaded_at"],
            "transaction_count": len(data["transactions"]),
            "summary": data["summary"],
            "totals": _cashflow_totals(data["transactions"]),
            "max_txn_date": meta["max_txn_date"],
            "account_name": meta["account_name"],
            # A month deliberately kept with no activity, so the list can say
            # "no activity" rather than showing a bare "0 txns" that reads as
            # a failed import.
            "empty_statement": data.get("empty_statement", False),
        })
    return {"uploads": uploads}


def _statement_month(data: dict) -> Optional[str]:
    """The month a statement covers: from its label ('UWCU Oct 2026'), or
    failing that the month of its latest transaction. 'YYYY-MM'."""
    from recurring import _parse_date
    label_date = _label_to_date(data.get("label", ""))
    if label_date:
        return label_date[:7]
    dates = [d for d in (_parse_date(t.get("date"), date_type.today()) for t in data["transactions"]) if d]
    return max(dates).strftime("%Y-%m") if dates else None


@app.get("/statements/coverage")
def statements_coverage(_: str = Depends(require_auth)):
    """
    Which statements you have, as accounts × months, and which are missing.

    A cell is one of:
      statement   one or more uploads cover it (with their totals)
      empty       uploaded, and the month had no activity
      missing     the account was in use and no statement covers the month
      due         this month: its statement isn't issued until the month ends
      none_issued you said the bank issued no statement (e.g. a zero balance)
      before      earlier than the account's first statement
      closed      after the last statement of an account you've marked as not in use
    Spending uses the dashboard's rule; `shade` leaves out Education so a
    tuition month doesn't wash out every other cell.
    """
    from recurring import _parse_date
    today = date_type.today()
    current = today.strftime("%Y-%m")
    known = _classify_universe(_load_all_transactions())
    cat_cache, user_rules = load_cache(CACHE_PATH), load_user_rules()

    cells: dict[tuple[str, str], list[dict]] = {}
    for path in HISTORY_DIR.glob("*.json"):
        data = read_json(path)
        txns = data["transactions"]
        _apply_label_date_fallback(txns, data.get("label", ""))
        apply_saved_categories(txns, cat_cache, user_rules)
        apply_cc_payment_rule(txns)
        _annotate_settle(txns, known=known)
        month = _statement_month(data)
        account = data.get("account_name") or next((t.get("account_name") for t in txns if t.get("account_name")), None)
        if not month or not account:
            continue
        dates = sorted(d for d in (_parse_date(t.get("date"), today) for t in txns) if d)
        totals = _cashflow_totals(txns)
        shade = round(sum(settle.contribution(t)[0] for t in txns if t.get("category") != "Education"), 2)
        cells.setdefault((account, month), []).append({
            "id": data["id"], "label": data.get("label", ""), "uploaded_at": data.get("uploaded_at"),
            "count": len(txns), "empty": bool(data.get("empty_statement")),
            "spending": totals["spending"], "income": totals["income"], "shade": shade,
            "start": dates[0].isoformat() if dates else None,
            "end": dates[-1].isoformat() if dates else None,
        })

    settings = {a["name"]: a for a in load_accounts()}
    names = sorted({a for a, _ in cells} | set(settings), key=lambda n: (
        min((m for a, m in cells if a == n), default="9999"), n))
    first = min((m for _, m in cells), default=current)
    months, (y, m) = [], (int(first[:4]), int(first[5:7]))
    while f"{y}-{m:02d}" <= current:
        months.append(f"{y}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)

    accounts = []
    for name in names:
        s = settings.get(name, {})
        have = sorted(mo for a, mo in cells if a == name)
        in_use = s.get("in_use", True)
        none_issued = set(s.get("no_statement_months", []))
        row = []
        for mo in months:
            ups = cells.get((name, mo))
            if ups:
                kind = "empty" if all(u["empty"] for u in ups) else "statement"
            elif not have or mo < have[0]:
                kind = "before"
            elif mo in none_issued:
                kind = "none_issued"
            elif not in_use and mo > have[-1]:
                kind = "closed"
            elif mo == current:
                kind = "due"
            else:
                kind = "missing"
            row.append({"month": mo, "kind": kind, "statements": ups or []})
        accounts.append({
            "name": name, "type": s.get("type"), "in_use": in_use,
            "first": have[0] if have else None, "last": have[-1] if have else None,
            "missing": sum(c["kind"] == "missing" for c in row), "cells": row,
        })
    return {
        "months": months,
        "accounts": accounts,
        "statement_count": sum(len(v) for v in cells.values()),
        "missing": sum(a["missing"] for a in accounts),
        "due": sum(c["kind"] == "due" for a in accounts for c in a["cells"]),
    }


@app.get("/history/{upload_id}")
def get_history_entry(upload_id: str, _: str = Depends(require_auth)):
    path = HISTORY_DIR / f"{upload_id}.json"
    if not path.exists():
        raise HTTPException(404, "Upload not found")
    data = read_json(path)
    ref = datetime.fromisoformat(data.get("uploaded_at", datetime.now().isoformat())).date()

    # Inject synthetic dates for transactions that have none (e.g. UWCU PDFs uploaded
    # before date extraction was added). Uses the statement label as the source.
    _apply_label_date_fallback(data["transactions"], data.get("label", ""))

    # Re-apply everything the user has decided, so corrections and rules
    # survive reloads. Skips auto-detected CC payments.
    apply_saved_categories(data["transactions"], load_cache(CACHE_PATH), load_user_rules())

    # Same rule as the dashboard applies, so a single upload's view can't
    # disagree with the totals it feeds.
    apply_cc_payment_rule(data["transactions"])
    _annotate_settle(data["transactions"])

    _, recurring = enrich_with_recurring(data["transactions"], ref)
    _add_display_names(data["transactions"])
    data["recurring"] = recurring
    return data


@app.delete("/history/{upload_id}")
def delete_history_entry(upload_id: str, _: str = Depends(require_auth)):
    path = HISTORY_DIR / f"{upload_id}.json"
    if not path.exists():
        raise HTTPException(404, "Upload not found")
    safety = _safety_backup("statement")
    path.unlink()
    return {"status": "deleted", "id": upload_id, "backup": safety}


class LabelPayload(BaseModel):
    label: str

@app.patch("/history/{upload_id}/label")
def rename_label(upload_id: str, payload: LabelPayload, _: str = Depends(require_auth)):
    label = payload.label.strip()
    if not label:
        raise HTTPException(400, "Label cannot be empty")
    if len(label) > 50:
        raise HTTPException(400, "Label must be 50 characters or fewer")
    path = HISTORY_DIR / f"{upload_id}.json"
    if not path.exists():
        raise HTTPException(404, "Upload not found")
    data = read_json(path)
    data["label"] = label
    write_json(path, data)
    return {"id": upload_id, "label": label}


class RecurringPayload(BaseModel):
    transactions: list

@app.post("/recurring")
def get_recurring(payload: RecurringPayload, _: str = Depends(require_auth)):
    txns, patterns = enrich_with_recurring(payload.transactions, date_type.today())
    return {"transactions": txns, "recurring": patterns}


# ── Settle Up ─────────────────────────────────────────────────────────────────

def load_settle_overrides() -> dict:
    return read_json(SETTLE_OVERRIDES_PATH, {})


def save_settle_overrides(data: dict) -> None:
    write_json(SETTLE_OVERRIDES_PATH, data)


def _annotate_settle(txns: list[dict], universe: Optional[list[dict]] = None,
                     known: Optional[dict] = None) -> list[dict]:
    """Stamp Zelle rows with their settle kind, judged against the whole
    history, so every view can total them with settle.contribution and agree
    with the dashboard and Settle Up. A caller annotating statement after
    statement passes `known` (_classify_universe), so the history is
    classified once rather than once per statement."""
    if known is None and universe is None:
        universe = _load_all_transactions()
    return settle.annotate(txns, load_settle_overrides(), universe=universe, known=known)


def _classify_universe(universe: list[dict]) -> dict:
    return settle.classify(universe, load_settle_overrides())


def _cashflow_totals(txns: list[dict]) -> dict:
    """{spending, income} for annotated rows; spending is a magnitude."""
    spend = income = 0.0
    for t in txns:
        s, i = settle.contribution(t)
        spend += s
        income += i
    return {"spending": round(spend, 2), "income": round(income, 2)}


@app.get("/settle/summary")
def settle_summary(_: str = Depends(require_auth)):
    """Spending and income restated with peer transfers accounted for."""
    return settle.summarize(_load_all_transactions(), load_settle_overrides())


@app.get("/settle/review")
def settle_review(_: str = Depends(require_auth)):
    """Large peer transfers awaiting the user's call on what they are."""
    return {"pending": settle.needs_review(_load_all_transactions(), load_settle_overrides())}


class SettleClassifyPayload(BaseModel):
    key:  str
    kind: str   # 'settlement' | 'transfer' | 'income'


@app.post("/settle/classify")
def settle_classify(payload: SettleClassifyPayload, _: str = Depends(require_auth)):
    if payload.kind not in ("settlement", "transfer", "income"):
        raise HTTPException(400, "kind must be settlement, transfer, or income")
    overrides = load_settle_overrides()
    overrides[payload.key] = payload.kind
    save_settle_overrides(overrides)
    return {"ok": True, "key": payload.key, "kind": payload.kind}


@app.delete("/settle/classify")
def settle_unclassify(key: str = Query(...), _: str = Depends(require_auth)):
    overrides = load_settle_overrides()
    if overrides.pop(key, None) is None:
        raise HTTPException(404, "No override set for that transaction")
    save_settle_overrides(overrides)
    return {"ok": True}


def load_corrections() -> list:
    return read_json(CORRECTIONS_LOG_PATH, [])


def append_correction(entry: dict) -> None:
    log = load_corrections()
    log.append(entry)
    write_json(CORRECTIONS_LOG_PATH, log)


def load_confirmations() -> list:
    return read_json(REVIEW_LOG_PATH, [])


def append_confirmations(entries: list) -> None:
    if entries:
        write_json(REVIEW_LOG_PATH, load_confirmations() + entries)


def load_user_rules() -> list:
    rules = read_json(USER_RULES_PATH, [])
    return rules if isinstance(rules, list) else []


def save_user_rules(rules: list) -> None:
    write_json(USER_RULES_PATH, rules)


class UserRulePayload(BaseModel):
    pattern:  str
    category: str


@app.get("/accuracy")
def get_accuracy(_: str = Depends(require_auth)):
    """How the categorizer is doing, and which rules would fix its mistakes."""
    return accuracy.summarize(
        _load_all_transactions(),
        load_corrections(),
        load_cache(CACHE_PATH),
        load_user_rules(),
    )


@app.get("/review-queue")
def get_review_queue(_: str = Depends(require_auth)):
    """
    Every categorization the model produced that nobody has confirmed.

    Grouped by description, because that is the unit a decision applies to:
    confirming "TACO BELL" settles it everywhere, not just on the row you
    happened to be looking at. Ungrouped, these 23 rows are scattered across
    8 statements with no way to work through them — which is why only 8 of 73
    descriptions were ever confirmed.
    """
    rows = _load_all_transactions()
    groups: dict[str, dict] = {}
    for t in rows:
        if not t.get("needs_review"):
            continue
        # Rows with no identifiable merchant group under their raw text: they
        # can't share an answer, so each stays its own decision.
        key = merchant_key(t.get("description", "")) or t.get("description", "")
        g = groups.setdefault(key, {
            "key":          key,
            "name":         clean_description(t.get("description", "")) or t.get("description", ""),
            "description":  t.get("description", ""),
            "category":     t.get("category"),
            "confidence":   t.get("confidence"),
            "count":        0,
            "total":        0.0,
            "money":        0.0,
            "accounts":     set(),
            "last_seen":    None,
            "transactions": [],
        })
        g["count"] += 1
        g["total"] = round(g["total"] + float(t.get("amount", 0)), 2)
        g["money"] = round(g["money"] + abs(float(t.get("amount", 0))), 2)
        if t.get("account_name"):
            g["accounts"].add(t["account_name"])
        d = str(t.get("date") or "")
        if d and (g["last_seen"] is None or merchants.date_sort_key(d) > merchants.date_sort_key(g["last_seen"])):
            g["last_seen"] = d
        g["transactions"].append({"date": d, "amount": float(t.get("amount", 0)),
                                  "account": t.get("account_name") or "",
                                  "description": t.get("description", "")})

    log = load_corrections()
    out = []
    for g in groups.values():
        g["accounts"] = sorted(g["accounts"])
        g["transactions"].sort(key=lambda x: merchants.date_sort_key(x["date"]), reverse=True)
        g["alternatives"] = _review_alternatives(g["category"], g["total"], log)
        out.append(g)
    out.sort(key=lambda g: (-g["count"], -abs(g["total"])))
    return {"pending": out, "count": sum(g["count"] for g in out), "descriptions": len(out),
            "start": _review_start(out), "recent": _recent_decisions(log, load_confirmations(), rows)}


# A new user's first statements leave a hundred or more guesses, far more than
# anyone will confirm one by one. The money isn't spread evenly: in real data
# the ten largest held 97% of it. So the page asks for those first.
START_MAX = 10
START_SHARE = 0.9


def _review_start(groups: list) -> dict | None:
    """The fewest merchants (at most START_MAX) holding START_SHARE of the
    money waiting, largest first. None when the whole queue is already that
    short, or holds no money to rank by."""
    if len(groups) <= START_MAX:
        return None
    total = sum(g["money"] for g in groups)
    if total <= 0:
        return None
    keys, money = [], 0.0
    for g in sorted(groups, key=lambda g: -g["money"]):
        keys.append(g["key"])
        money += g["money"]
        if len(keys) == START_MAX or money >= START_SHARE * total:
            break
    return {"keys": keys, "money": round(money, 2), "total_money": round(total, 2)}


# Offered when your past corrections say nothing about a guess. Money in and
# money out get different ones: a deposit is rarely Dining.
_ALT_FALLBACK_OUT = ["Shopping", "Dining", "Groceries", "Transfers", "Other"]
_ALT_FALLBACK_IN = ["Income", "Transfers", "Zelle", "Other"]


def _review_alternatives(guess: str | None, total: float, log: list, n: int = 3) -> list:
    """The categories most likely to be right instead of the guess: the ones
    you've moved this guess to before, most often first, then fallbacks."""
    moved: dict[str, int] = {}
    for e in log:
        if e.get("predicted") == guess and e.get("corrected") in ALLOWED and e.get("corrected") != guess:
            moved[e["corrected"]] = moved.get(e["corrected"], 0) + 1
    ranked = sorted(moved, key=lambda c: -moved[c])
    fallback = _ALT_FALLBACK_IN if total > 0 else _ALT_FALLBACK_OUT
    out: list[str] = []
    for c in ranked + fallback:
        if c != guess and c not in out:
            out.append(c)
    return out[:n]


def _recent_decisions(log: list, confirmations: list, rows: list, n: int = 50) -> list:
    """The AI's guesses you decided on lately, changed or confirmed, one per
    merchant, newest first, with the category each merchant has now (you may
    have changed it again since). Confirmations count too: a merchant
    confirmed with Confirm all used to leave no trace here to check."""
    cache = load_cache(CACHE_PATH)
    names = {}
    for t in rows:
        k = merchant_key(t.get("description", ""))
        if k and k not in names:
            names[k] = clean_description(t["description"])
    decisions = ([{**e, "kind": "changed"} for e in log]
                 + [{"key": e.get("key"), "predicted": e.get("category"), "corrected": e.get("category"),
                     "at": e.get("at"), "kind": "confirmed"} for e in confirmations])
    out, seen = [], set()
    for e in sorted(decisions, key=lambda e: e.get("at") or "", reverse=True):
        key = e.get("key")
        if not key or key in seen or key not in names:
            continue
        seen.add(key)
        entry = cache.get(key)
        now = entry.get("category") if isinstance(entry, dict) else entry
        out.append({"key": key, "name": names[key], "from": e.get("predicted"),
                    "to": now or e.get("corrected"), "at": e.get("at"), "kind": e["kind"]})
        if len(out) == n:
            break
    return out


class ConfirmAllPayload(BaseModel):
    # The merchants the page showed. Anything that arrived in the queue since
    # isn't confirmed by a click that never saw it.
    keys: list[str]
    # Categories picked on the page but not yet saved, by merchant key. They
    # used to be dropped: a merchant you'd set to Dining was confirmed as the
    # AI's guess. Each is saved and logged as a correction, as its own Save
    # button would.
    changes: dict[str, str] = {}


@app.post("/review/confirm-all")
def confirm_all(payload: ConfirmAllPayload, _: str = Depends(require_auth)):
    """Accept the AI's guess for each listed merchant still waiting, or the
    category picked for it on the page."""
    bad = sorted(c for c in payload.changes.values() if c not in ALLOWED)
    if bad:
        raise HTTPException(400, f"Category must be one of: {', '.join(sorted(ALLOWED))}")
    queue = {g["key"]: g for g in get_review_queue()["pending"]}
    cache = load_cache(CACHE_PATH)
    previous, confirmed, changed, confirmations = {}, [], [], []
    logged_at = datetime.now().isoformat(timespec="seconds")
    for key in payload.keys:
        g = queue.get(key)
        # Raw-text groups have no merchant to save an answer under.
        if not g or g["category"] not in ALLOWED or merchant_key(g["description"]) != key:
            continue
        previous[key] = cache.get(key)
        pick = payload.changes.get(key)
        if pick and pick != g["category"]:
            cache[key] = {"category": pick, "source": "user_correction", "confidence": 1.0}
            # One timestamp for the whole click, so one Undo removes every line.
            append_correction({"key": key, "description": g["description"], "predicted": g["category"],
                               "corrected": pick, "source": "llm", "confidence": g.get("confidence"),
                               "at": logged_at, "origin": "logged"})
            changed.append(key)
        else:
            cache[key] = g["category"]
            confirmed.append(key)
            confirmations.append({"key": key, "description": g["description"],
                                  "category": g["category"], "at": logged_at})
    save_cache(CACHE_PATH, cache)
    append_confirmations(confirmations)
    return {"confirmed": confirmed, "changed": changed, "previous": previous,
            "logged_at": logged_at if previous else None}


class UndoPayload(BaseModel):
    # {merchant key: the saved entry before, or null if there was none}
    previous: dict[str, Optional[dict | str]]
    # A change wrote a corrections-log line and a confirm a review-log line;
    # their timestamp, to remove them.
    logged_at: Optional[str] = None


@app.post("/review/undo")
def undo_review(payload: UndoPayload, _: str = Depends(require_auth)):
    """Put back what a confirm, change or confirm-all replaced."""
    cache = load_cache(CACHE_PATH)
    for key, entry in payload.previous.items():
        cat = entry.get("category") if isinstance(entry, dict) else entry
        if entry is not None and cat not in ALLOWED:
            raise HTTPException(400, f"Can't restore '{key}': unknown category")
    for key, entry in payload.previous.items():
        if entry is None:
            cache.pop(key, None)
        else:
            cache[key] = entry
    save_cache(CACHE_PATH, cache)
    if payload.logged_at:
        keys = set(payload.previous)
        log = load_corrections()
        kept = [e for e in log if not (e.get("key") in keys and e.get("at") == payload.logged_at
                                       and e.get("origin") == "logged")]
        if len(kept) != len(log):
            write_json(CORRECTIONS_LOG_PATH, kept)
        confirms = load_confirmations()
        kept = [e for e in confirms if not (e.get("key") in keys and e.get("at") == payload.logged_at)]
        if len(kept) != len(confirms):
            write_json(REVIEW_LOG_PATH, kept)
    return {"restored": sorted(payload.previous)}


@app.get("/rules")
def get_user_rules(_: str = Depends(require_auth)):
    return {"rules": load_user_rules()}


@app.post("/rules")
def add_user_rule(payload: UserRulePayload, _: str = Depends(require_auth)):
    if payload.category not in ALLOWED:
        raise HTTPException(400, f"Category must be one of: {', '.join(sorted(ALLOWED))}")
    pattern = payload.pattern.strip().upper()
    if not pattern:
        raise HTTPException(400, "Pattern cannot be empty")

    rules = load_user_rules()
    if any(r.get("pattern") == pattern for r in rules):
        return {"ok": True, "rules": rules}          # applying twice is a no-op
    rules.append({
        "pattern":  pattern,
        "category": payload.category,
        "created":  datetime.now().isoformat(timespec="seconds"),
    })
    save_user_rules(rules)
    return {"ok": True, "rules": rules}


@app.delete("/rules")
def remove_user_rule(pattern: str = Query(...), _: str = Depends(require_auth)):
    rules = load_user_rules()
    remaining = [r for r in rules if r.get("pattern") != pattern.strip().upper()]
    if len(remaining) == len(rules):
        raise HTTPException(404, "No such rule")
    save_user_rules(remaining)
    return {"ok": True, "rules": remaining}


def _sample(rows: list[dict], n: int = 5) -> list[dict]:
    rows = sorted(rows, key=lambda t: _txn_sort_date(t), reverse=True)[:n]
    return [{"date": t.get("date"), "name": t.get("display_name") or t.get("description"),
             "amount": t.get("amount"), "category": t.get("category")} for t in rows]


def _txn_sort_date(t: dict) -> str:
    d = str(t.get("date") or "")
    return f"{d[6:10]}-{d[:2]}-{d[3:5]}" if len(d) == 10 and d[2] == "/" else d


def _rule_matches(pattern: str, category: str, rows: list[dict], cache: dict) -> dict:
    """What a rule catches. A merchant with a saved answer keeps it (saved
    answers are checked first), so those matches are counted as overridden."""
    rule = [{"pattern": pattern, "category": category}]
    matched = [t for t in rows if not t.get("auto_transfer") and match_user_rules(t.get("description", ""), rule)]
    def saved(t):
        k = merchant_key(t.get("description", ""))
        return bool(k) and k in cache and not is_provisional(cache[k])
    effective = [t for t in matched if not saved(t)]
    return {
        "matches": len(matched),
        "overridden": len(matched) - len(effective),
        "would_change": sum(1 for t in effective if t.get("category") != category),
        "sample": _sample(effective or matched),
    }


@app.get("/rules/overview")
def rules_overview(_: str = Depends(require_auth)):
    """
    Everything the Rules page shows: how each transaction gets its category
    (the first step that decides it, in the order the app applies them),
    your rules and what they catch, suggestions, and saved answers.
    """
    rows = _load_all_transactions()
    cache = load_cache(CACHE_PATH)
    rules = load_user_rules()

    steps = {"saved": 0, "rules": 0, "builtin": 0, "ai": 0}
    per_key: dict[str, list[dict]] = {}
    for t in rows:
        desc = t.get("description", "")
        k = merchant_key(desc)
        if k:
            per_key.setdefault(k, []).append(t)
        if t.get("auto_transfer"):
            steps["builtin"] += 1                       # card-payment detection
        elif k and k in cache and not is_provisional(cache[k]):
            steps["saved"] += 1
        elif match_user_rules(desc, rules):
            steps["rules"] += 1
        elif match_rules(desc):
            steps["builtin"] += 1
        else:
            steps["ai"] += 1

    saved = []
    for k, entry in cache.items():
        if is_provisional(entry):
            continue
        ts = per_key.get(k, [])
        saved.append({"key": k, "name": ts[0].get("display_name") if ts else k.title(),
                      "category": get_category_from_cache(entry), "transactions": len(ts)})
    saved.sort(key=lambda s: (-s["transactions"], s["name"]))

    corrections = load_corrections()
    suggestions = []
    for s in accuracy.suggest_rules(rows, corrections, cache, rules):
        suggestions.append({"pattern": s["pattern"], "category": s["category"],
                            **_rule_matches(s["pattern"], s["category"], rows, cache)})

    return {
        "total": len(rows),
        "steps": steps,
        "review": sum(1 for t in rows if t.get("needs_review")),
        "builtin_rules": len(RULES),
        "rules": [{"pattern": r["pattern"], "category": r["category"], "created": r.get("created"),
                   **_rule_matches(r["pattern"], r["category"], rows, cache)} for r in rules],
        "suggestions": suggestions,
        "saved": saved,
    }


class RulePreviewPayload(BaseModel):
    pattern: str
    category: str = "Other"


@app.post("/rules/preview")
def preview_rule(payload: RulePreviewPayload, _: str = Depends(require_auth)):
    """What a rule would catch, before it's saved. Writes nothing."""
    pattern = payload.pattern.strip().upper()
    if len(pattern) < 2:
        return {"matches": 0, "overridden": 0, "would_change": 0, "sample": []}
    return _rule_matches(pattern, payload.category, _load_all_transactions(), load_cache(CACHE_PATH))


@app.patch("/rules")
def change_rule_category(payload: UserRulePayload, _: str = Depends(require_auth)):
    if payload.category not in ALLOWED:
        raise HTTPException(400, f"Category must be one of: {', '.join(sorted(ALLOWED))}")
    rules = load_user_rules()
    rule = next((r for r in rules if r.get("pattern") == payload.pattern.strip().upper()), None)
    if not rule:
        raise HTTPException(404, "No such rule")
    rule["category"] = payload.category
    save_user_rules(rules)
    return {"ok": True, "rules": rules}


class SavedAnswerPayload(BaseModel):
    key: str
    category: str


@app.patch("/cache")
def change_saved_answer(payload: SavedAnswerPayload, _: str = Depends(require_auth)):
    """Set or change a merchant's saved answer. Every transaction from that
    merchant follows it on the next read. Not logged as a model error: it's
    you deciding, not a correction of a guess."""
    if payload.category not in ALLOWED:
        raise HTTPException(400, f"Category must be one of: {', '.join(sorted(ALLOWED))}")
    cache = load_cache(CACHE_PATH)
    # A merchant with no saved answer yet (Merchants lets you set one) must be
    # one that actually appears in your statements: a key that matches nothing
    # would be a saved answer for no transaction.
    if payload.key not in cache and not any(
            merchant_key(t.get("description", "")) == payload.key for t in _load_all_transactions()):
        raise HTTPException(404, "No merchant by that name in your statements")
    cache[payload.key] = {"category": payload.category, "source": "user_correction", "confidence": 1.0}
    save_cache(CACHE_PATH, cache)
    return {"status": "saved", "key": payload.key, "category": payload.category}


def load_anomaly_dismissals() -> list:
    return read_json(ANOMALY_DISMISSALS_PATH, [])


def save_anomaly_dismissals(keys: list) -> None:
    write_json(ANOMALY_DISMISSALS_PATH, keys)


class AnomalyDismissPayload(BaseModel):
    key: str


@app.get("/merchants")
def get_merchants(sort: str = Query(default="total"), _: str = Depends(require_auth)):
    """
    Spending grouped by merchant, with charges that are unusual for that
    merchant flagged inline.
    """
    result = merchants.summarize(_load_all_transactions(), load_anomaly_dismissals())
    # The merchant's saved answer, if it has one, so its category can be
    # changed from here the same way as on Rules.
    cache = load_cache(CACHE_PATH)
    for m in result["merchants"]:
        entry = cache.get(m["key"])
        m["saved_category"] = get_category_from_cache(entry) if entry and not is_provisional(entry) else None

    keys = {
        "total":  lambda m: -m["total"],
        "count":  lambda m: -m["count"],
        "recent": lambda m: merchants.date_sort_key(m["last_seen"]),
        "name":   lambda m: m["display_name"].upper(),
    }
    if sort not in keys:
        raise HTTPException(400, f"sort must be one of: {', '.join(sorted(keys))}")
    result["merchants"].sort(key=keys[sort], reverse=(sort == "recent"))
    result["sort"] = sort
    return result


@app.post("/merchants/dismiss")
def dismiss_anomaly(payload: AnomalyDismissPayload, _: str = Depends(require_auth)):
    """Stop flagging one charge. The merchant keeps its row; only the flag goes."""
    keys = load_anomaly_dismissals()
    if payload.key not in keys:
        keys.append(payload.key)
        save_anomaly_dismissals(keys)
    return {"ok": True, "key": payload.key}


@app.delete("/merchants/dismiss")
def restore_anomaly(key: str = Query(...), _: str = Depends(require_auth)):
    keys = load_anomaly_dismissals()
    if key not in keys:
        raise HTTPException(404, "That charge is not dismissed")
    keys.remove(key)
    save_anomaly_dismissals(keys)
    return {"ok": True}


@app.get("/settle/suggest")
def settle_suggest(key: str = Query(...), _: str = Depends(require_auth)):
    """
    Expenses a repayment might belong to. Suggestions only — 73% of repayments
    have more than one plausible parent, so this never auto-links.
    """
    all_txns = _load_all_transactions()
    target = next((t for k, t in settle.keyed(all_txns) if k == key), None)
    if target is None:
        raise HTTPException(404, "Transaction not found")
    return {"candidates": settle.suggest_matches(all_txns, target)}


@app.get("/zelle-aliases")
def get_zelle_aliases(_: str = Depends(require_auth)):
    return {"aliases": load_zelle_names()}

class ZelleAliasPayload(BaseModel):
    aliases: dict

@app.post("/zelle-aliases")
def save_zelle_aliases(payload: ZelleAliasPayload, _: str = Depends(require_auth)):
    names = load_zelle_names()
    names.update(payload.aliases)
    save_zelle_names(names)
    return {"status": "saved", "count": len(payload.aliases)}


@app.get("/accounts")
def get_accounts(_: str = Depends(require_auth)):
    return {"accounts": load_accounts()}

def _card_for_payment(desc: str, cards: list[dict]) -> str | None:
    """The card account a bank-side card payment pays: the one whose name
    starts with the payment's first word ("UWCU VISA PAYMENT" → "UWCU Credit
    Card"). None when no card of yours matches."""
    words = clean_description(desc).upper().split()
    if not words:
        return None
    hits = [c["name"] for c in cards if c["name"].upper().split()[:1] == words[:1]]
    return hits[0] if len(hits) == 1 else None


@app.get("/accounts/overview")
def accounts_overview(_: str = Depends(require_auth)):
    """Each account with its statements by month, what was spent through it,
    and which of your accounts pays which card. Card payments to a card that
    isn't an account are listed separately: its purchases are missing from
    every total."""
    coverage = statements_coverage()
    saved = {a["name"]: a for a in load_accounts()}
    rows = _load_all_transactions()
    _annotate_settle(rows, universe=rows)
    cards = [a for a in saved.values() if a.get("type") == "credit_card"]

    per: dict[str, dict] = {name: {"n": 0, "spent": 0.0, "cats": {}, "pays": {}, "paid_from": {}} for name in saved}
    unmatched: dict[tuple, dict] = {}
    for t in rows:
        name = t.get("account_name")
        if name not in per:
            continue
        p = per[name]
        p["n"] += 1
        spend, _income = settle.contribution(t)
        if spend:
            p["spent"] += spend
            p["cats"][t["category"]] = p["cats"].get(t["category"], 0.0) + spend
        # The bank side of a card payment: money leaving a bank account.
        # Matched by the pattern, not the auto_transfer mark: a payment whose
        # category came from a saved answer never gets the mark.
        if saved[name].get("type") == "bank" and is_cc_payment(t.get("description", ""), "bank", float(t.get("amount", 0))):
            amt = -float(t["amount"])
            card = _card_for_payment(t.get("description", ""), cards)
            if card:
                for side, other in ((p["pays"], card), (per[card]["paid_from"], name)):
                    e = side.setdefault(other, {"count": 0, "total": 0.0})
                    e["count"] += 1
                    e["total"] += amt
            else:
                issuer = (clean_description(t.get("description", "")).split() or ["A"])[0]
                u = unmatched.setdefault((name, issuer), {"bank": name, "issuer": issuer,
                                                          "suggested_name": f"{issuer} Credit Card",
                                                          "count": 0, "total": 0.0, "payments": []})
                u["count"] += 1
                u["total"] += amt
                u["payments"].append({"date": t.get("date"), "amount": round(amt, 2)})

    def links(d):
        return [{"account": k, "count": v["count"], "total": round(v["total"], 2)} for k, v in sorted(d.items())]

    out = []
    for a in coverage["accounts"]:
        p = per.get(a["name"])
        if p is None:
            continue
        s = saved[a["name"]]
        out.append({
            "name": a["name"], "type": a["type"], "in_use": a["in_use"],
            "cycle_start_day": s.get("cycle_start_day"),
            "first": a["first"], "last": a["last"], "missing": a["missing"],
            "cells": [{"month": c["month"], "kind": c["kind"],
                       "spending": round(sum((x.get("shade") or 0) for x in c["statements"]), 2),
                       "statements": len(c["statements"])} for c in a["cells"]],
            "statements": sum(len(c["statements"]) for c in a["cells"]),
            "transactions": p["n"],
            "spent": round(p["spent"], 2),
            "top_categories": [{"category": k, "spent": round(v, 2)}
                               for k, v in sorted(p["cats"].items(), key=lambda kv: -kv[1]) if v > 0][:4],
            "pays": links(p["pays"]),
            "paid_from": links(p["paid_from"]),
        })
    for u in unmatched.values():
        u["total"] = round(u["total"], 2)
        u["payments"].sort(key=lambda x: merchants.date_sort_key(x["date"] or ""))
    return {"months": coverage["months"], "accounts": out, "unknown_cards": list(unmatched.values())}


class AccountPayload(BaseModel):
    name: str
    type: str  # "bank" or "credit_card"

@app.post("/accounts")
def add_account(payload: AccountPayload, _: str = Depends(require_auth)):
    if payload.type not in ("bank", "credit_card"):
        raise HTTPException(400, "type must be 'bank' or 'credit_card'")
    accounts = load_accounts()
    if not any(a["name"].lower() == payload.name.lower() for a in accounts):
        accounts.append({"name": payload.name, "type": payload.type})
        save_accounts(accounts)
    return {"accounts": accounts}


class AccountInUsePayload(BaseModel):
    name: str
    in_use: bool


@app.patch("/accounts/in-use")
def set_account_in_use(payload: AccountInUsePayload, _: str = Depends(require_auth)):
    """An account you no longer use (a closed card) stops having 'missing'
    statements after its last one. Its statements and history are kept."""
    accounts = load_accounts()
    acct = next((a for a in accounts if a["name"].lower() == payload.name.lower()), None)
    if not acct:
        raise HTTPException(404, f"Account '{payload.name}' not found")
    if payload.in_use:
        acct.pop("in_use", None)
    else:
        acct["in_use"] = False
    save_accounts(accounts)
    return {"accounts": accounts}


class NoStatementPayload(BaseModel):
    name: str
    month: str          # YYYY-MM
    none_issued: bool


@app.patch("/accounts/no-statement")
def set_no_statement(payload: NoStatementPayload, _: str = Depends(require_auth)):
    """Say a month had no statement (or undo it), so it stops counting as missing."""
    y, m = _parse_month(payload.month)
    month = f"{y}-{m:02d}"
    accounts = load_accounts()
    acct = next((a for a in accounts if a["name"].lower() == payload.name.lower()), None)
    if not acct:
        raise HTTPException(404, f"Account '{payload.name}' not found")
    months = set(acct.get("no_statement_months", []))
    months.add(month) if payload.none_issued else months.discard(month)
    if months:
        acct["no_statement_months"] = sorted(months)
    else:
        acct.pop("no_statement_months", None)
    save_accounts(accounts)
    return {"accounts": accounts}


class CyclePayload(BaseModel):
    name: str
    cycle_start_day: int | None = None  # None clears the field

@app.patch("/accounts/cycle")
def update_cycle(payload: CyclePayload, _: str = Depends(require_auth)):
    if payload.cycle_start_day is not None and not (1 <= payload.cycle_start_day <= 31):
        raise HTTPException(400, "cycle_start_day must be between 1 and 31")
    accounts = load_accounts()
    acct = next((a for a in accounts if a["name"].lower() == payload.name.lower()), None)
    if not acct:
        raise HTTPException(404, f"Account '{payload.name}' not found")
    if acct.get("type") != "credit_card":
        raise HTTPException(400, "Billing cycles only apply to credit card accounts")
    if payload.cycle_start_day is None:
        acct.pop("cycle_start_day", None)
    else:
        acct["cycle_start_day"] = payload.cycle_start_day
    save_accounts(accounts)
    return {"accounts": accounts}


@app.delete("/accounts")
def delete_account(name: str, _: str = Depends(require_auth)):
    accounts = load_accounts()
    new_accounts = [a for a in accounts if a["name"].lower() != name.lower()]
    if len(new_accounts) == len(accounts):
        raise HTTPException(404, f"Account '{name}' not found")
    safety = _safety_backup("account")
    save_accounts(new_accounts)
    return {"accounts": new_accounts, "backup": safety}


@app.get("/orphaned-uploads")
def get_orphaned_uploads(_: str = Depends(require_auth)):
    """Return uploads that contain transactions with no account_name assigned."""
    HISTORY_DIR.mkdir(exist_ok=True)
    orphaned = []
    for path in sorted(HISTORY_DIR.glob("*.json")):
        data = read_json(path)
        count = sum(1 for t in data.get("transactions", []) if not t.get("account_name"))
        if count > 0:
            orphaned.append({
                "id": data["id"],
                "label": data.get("label", "Unlabeled"),
                "orphaned_count": count,
            })
    return {"uploads": orphaned}


class AccountAssignment(BaseModel):
    upload_id: str
    account_name: str
    account_type: str

class AssignAccountsPayload(BaseModel):
    assignments: list[AccountAssignment]

@app.post("/assign-accounts")
def assign_accounts(payload: AssignAccountsPayload, _: str = Depends(require_auth)):
    """Bulk-assign account_name + account_type to all unassigned transactions in each upload."""
    total = 0
    for a in payload.assignments:
        path = HISTORY_DIR / f"{a.upload_id}.json"
        if not path.exists():
            continue
        data = read_json(path)
        for t in data.get("transactions", []):
            if not t.get("account_name"):
                t["account_name"] = a.account_name
                t["account_type"] = a.account_type
                total += 1
        write_json(path, data)
    return {"assigned": total}


class PatchHistoryPayload(BaseModel):
    transactions: list

@app.patch("/history/{upload_id}")
def patch_history_entry(upload_id: str, payload: PatchHistoryPayload, _: str = Depends(require_auth)):
    path = HISTORY_DIR / f"{upload_id}.json"
    if not path.exists():
        raise HTTPException(404, "Upload not found")
    data = read_json(path)
    # Only a row's category can change here, matched by id. This used to store
    # whatever list the client sent: rows could be added, dropped or have their
    # amounts changed, and display-only fields (display_name, recurring_*,
    # synthetic dates) were written into the statement.
    stored = {t.get("id"): t for t in data.get("transactions", [])}
    updates = []
    for t in payload.transactions:
        if not isinstance(t, dict) or t.get("id") not in stored:
            raise HTTPException(400, "Each transaction must be a row of this upload, identified by its id.")
        cat = t.get("category")
        if cat not in ALLOWED:
            raise HTTPException(400, f"Category must be one of: {', '.join(sorted(ALLOWED))}")
        updates.append((stored[t["id"]], t))
    for row, t in updates:
        if row.get("category") != t["category"]:
            row["category"] = t["category"]
            row["source"] = "user_correction"
            row["confidence"] = 1.0
        if "needs_review" in t:
            row["needs_review"] = bool(t["needs_review"])
    totals = {}
    for t in data["transactions"]:
        cat = t["category"]
        totals[cat] = round(totals.get(cat, 0.0) + t["amount"], 2)
    data["summary"] = [
        {"category": k, "total": v}
        for k, v in sorted(totals.items(), key=lambda x: x[1])
    ]
    write_json(path, data)
    return {"status": "updated"}


# ── Dashboard helpers ─────────────────────────────────────────────────────────

_MONTH_FULL = [
    'January','February','March','April','May','June',
    'July','August','September','October','November','December',
]

def _history_fingerprint() -> str:
    """
    MD5 of (name, mtime_ns, size) for every history file — changes on any
    add/modify — plus the detection-algorithm version.

    The version matters: without it, changing how detect_recurring works does
    NOT invalidate the cache, so the app keeps serving patterns computed by the
    old algorithm until the TTL happens to expire. Bump RECURRING_ALGO_VERSION
    whenever detection logic or the pattern shape changes.
    """
    files = sorted(HISTORY_DIR.glob("*.json"))
    # Saved answers and rules too: detection skips some categories, so a
    # correction can add or remove a pattern. A correction in the "All YYYY"
    # view writes only cache.json, not a statement, and without these the
    # dashboard kept the old recurring list for up to RECURRING_CACHE_TTL.
    files += [f for f in (CACHE_PATH, USER_RULES_PATH) if f.exists()]
    parts = [(f.name, f.stat().st_mtime_ns, f.stat().st_size) for f in files]
    payload = {"algo": RECURRING_ALGO_VERSION, "files": parts}
    return hashlib.md5(json.dumps(payload).encode()).hexdigest()

def _load_recurring_cache() -> dict | None:
    # Derived data, rebuilt from history whenever it's missing or stale, so a
    # damaged copy is simply recomputed rather than an error.
    try:
        return read_json(RECURRING_CACHE_PATH, None)
    except DataFileError:
        return None

def _save_recurring_cache(fingerprint: str, patterns: list) -> None:
    write_json(RECURRING_CACHE_PATH,
               {"computed_at": datetime.now(timezone.utc).isoformat(),
                "fingerprint": fingerprint, "patterns": patterns}, indent=None)

def _recurring_cache_valid(cached: dict, fingerprint: str) -> bool:
    if cached.get("fingerprint") != fingerprint:
        return False
    try:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(cached["computed_at"])).total_seconds()
        return age < RECURRING_CACHE_TTL
    except (KeyError, ValueError):
        return False

def apply_saved_categories(txns: list[dict], cache: dict, user_rules: list) -> None:
    """
    Re-apply everything the user has decided, in the same order the upload
    pipeline uses: exact corrections first, then their rules.

    User rules belong here, not only in /categorize. They used to run at upload
    time alone, so adding one quietly fixed future statements and left every
    statement already imported wrong — the opposite of what the Categorizer
    page promises when it says a rule "would cover 41 transactions".

    A row answered from a provisional entry keeps its review flag: the category
    is remembered so it stays consistent, but nobody has confirmed it yet.
    """
    for t in txns:
        if t.get("auto_transfer"):
            continue
        key = merchant_key(t.get("description", ""))
        cat = match_user_rules(t.get("description", ""), user_rules)
        # A confirmed answer beats a rule (specific beats general); a model's
        # remembered guess does not — the user's rule does.
        if key and key in cache and not (is_provisional(cache[key]) and cat):
            t["category"] = get_category_from_cache(cache[key])
            t["needs_review"] = is_provisional(cache[key])
            continue
        if cat:
            t["category"] = cat
            t["source"] = "user_rule"
            t["needs_review"] = False


def apply_cc_payment_rule(txns: list[dict]) -> int:
    """
    Re-classify credit-card payments as Credit Card Bill, at READ time.

    Paying your card from your own checking account moves money between two
    accounts you own. It is not spending and not income — and the purchases it
    settles were already counted on the card statement, so counting the payment
    too would double-count them.

    This has to run on read, not just on upload. `is_cc_payment` used to be
    applied only inside POST /categorize, so widening its pattern never fixed
    statements already imported: a real "Web Branch:UWCU VISA PAYMENT XX-0000"
    stayed filed under Subscriptions and inflated spending, because it was
    uploaded before the UWCU pattern existed. Running it here means any future
    improvement retroactively corrects history instead of only helping the next
    upload.

    Credit Card Bill, not Transfers: both are left out of spending and income
    alike, but this one says what the row is. They used to be filed as
    Transfers, which disagreed with the Credit Card Bill a saved answer gave
    the same merchant, so one card's payments sat in two categories. Rows
    stored as Transfers by that older rule move over here; a row you
    corrected by hand keeps your answer.

    Returns the number of rows reclassified.
    """
    fixed = 0
    for t in txns:
        if t.get("category") == "Credit Card Bill" or t.get("source") == "user_correction":
            continue
        if is_cc_payment(t.get("description", ""), t.get("account_type", ""), t.get("amount", 0)):
            t["category"] = "Credit Card Bill"
            t["auto_transfer"] = True
            # Detected by rule, not guessed — there is nothing here for the
            # user to confirm, so it must not sit in the review queue.
            t["needs_review"] = False
            fixed += 1
    return fixed


def _load_all_transactions() -> list[dict]:
    """Load every history transaction with label-date fallback and cache corrections applied."""
    HISTORY_DIR.mkdir(exist_ok=True)
    cat_cache = load_cache(CACHE_PATH)
    user_rules = load_user_rules()
    all_txns: list[dict] = []
    for path in HISTORY_DIR.glob("*.json"):
        data = read_json(path)
        txns = data["transactions"]
        _apply_label_date_fallback(txns, data.get("label", ""))
        apply_saved_categories(txns, cat_cache, user_rules)
        # After the cache, so a stale cached category can't leave a card payment
        # counted as spending.
        apply_cc_payment_rule(txns)
        all_txns.extend(txns)
    _add_display_names(all_txns)
    return all_txns


# ── Dashboard endpoint ────────────────────────────────────────────────────────

def _parse_month(month: str) -> tuple[int, int]:
    """(year, month) from "YYYY-MM", or a 400. Slicing alone accepted
    "2026-13", and date(2026, 13, 1) then failed as a 500."""
    m = re.fullmatch(r'(\d{4})-(\d{2})', month or "")
    if not m or not 1 <= int(m.group(2)) <= 12:
        raise HTTPException(400, "month must be a real month in YYYY-MM format, e.g. 2026-03")
    return int(m.group(1)), int(m.group(2))


@app.get("/dashboard/opening-month")
def get_dashboard_opening_month(_: str = Depends(require_auth)):
    """
    The month the Month page opens on: the newest month that has ended and
    has any transactions, because a month is reviewed once it's over and its
    statements are out. On December 4th that's November, not a December of
    a few card charges. This month only when nothing earlier has data (a
    first upload of the month still running, or no data at all).
    """
    from recurring import _parse_date

    today = date_type.today()
    this = (today.year, today.month)
    ended = set()
    for t in _load_all_transactions():
        d = _parse_date(t.get("date"), today)
        if d is not None and (d.year, d.month) < this:
            ended.add((d.year, d.month))
    y, m = max(ended) if ended else this
    return {"month": f"{y}-{m:02d}"}


@app.get("/dashboard")
def get_dashboard(month: str = Query(default=None), _: str = Depends(require_auth)):
    from recurring import _parse_date

    today = date_type.today()

    # Parse optional ?month=YYYY-MM, default to current month
    if month:
        cur_y, cur_m = _parse_month(month)
    else:
        cur_y, cur_m = today.year, today.month

    last_end  = date_type(cur_y, cur_m, 1) - timedelta(days=1)
    last_y, last_m = last_end.year, last_end.month

    all_txns = _load_all_transactions()
    # Peer transfers counted the Settle Up way: a friend paying you back
    # reduces spending instead of posing as income, and a large transfer
    # awaiting your call counts as neither.
    _annotate_settle(all_txns, universe=all_txns)

    def get_dt(t):
        return _parse_date(t.get("date"), today)

    def in_month(t, y, m):
        d = get_dt(t)
        return d is not None and d.year == y and d.month == m

    cur_txns  = [t for t in all_txns if in_month(t, cur_y,  cur_m)]
    last_txns = [t for t in all_txns if in_month(t, last_y, last_m)]

    def month_stats(txns):
        totals = _cashflow_totals(txns)
        # The dashboard's convention: spending is negative.
        return -totals["spending"], totals["income"]

    cur_sp,  cur_inc  = month_stats(cur_txns)
    last_sp, last_inc = month_stats(last_txns)
    cur_net  = round(cur_sp  + cur_inc,  2)
    last_net = round(last_sp + last_inc, 2)

    # Top 5 spending categories this month
    # Same rule as the headline, so Zelle appears as what you actually paid
    # for shared costs (sent minus paid back), not as gross transfers out.
    cat_totals: dict[str, float] = {}
    for t in cur_txns:
        spend, _income = settle.contribution(t)
        if spend:
            cat = t.get("category", "Other")
            cat_totals[cat] = cat_totals.get(cat, 0.0) + spend
    cat_totals = {c: round(a, 2) for c, a in cat_totals.items() if round(a, 2) > 0}
    total_spend = sum(cat_totals.values())
    top_categories = [
        {"category": cat, "amount": amt,
         "pct": round(amt / total_spend * 100, 1) if total_spend else 0}
        for cat, amt in sorted(cat_totals.items(), key=lambda x: -x[1])[:5]
    ]

    # Upcoming recurring — use file cache to avoid re-running detection on every load
    fingerprint = _history_fingerprint()
    cached      = _load_recurring_cache()
    if cached and _recurring_cache_valid(cached, fingerprint):
        patterns = cached["patterns"]
    else:
        patterns = detect_recurring(all_txns, today)
        _save_recurring_cache(fingerprint, patterns)

    upcoming: list[dict] = []
    for p in patterns:
        ne = p.get("next_expected")
        if not ne:
            continue
        try:
            ne_date = date_type.fromisoformat(ne)
        except ValueError:
            continue
        days = (ne_date - today).days
        if 0 <= days <= 30:
            upcoming.append({
                "display_name":   clean_description(p["display_name"]),
                "typical_amount": p["typical_amount"],
                "next_expected":  ne,
                "days_until":     days,
                "type":           p.get("type", ""),
            })
    upcoming.sort(key=lambda x: x["days_until"])

    # Subscriptions that stopped charging — cancelled, or a payment that
    # silently failed. Either way the user wants to know, and until now these
    # were being rolled forward and advertised as upcoming charges instead.
    lapsed = [
        {
            "display_name":    clean_description(p["display_name"]),
            "typical_amount":  p["typical_amount"],
            "last_seen":       p["last_seen"],
            "days_since_last": p["days_since_last"],
            "frequency":       p.get("frequency", ""),
            "type":            p.get("type", ""),
        }
        for p in patterns
        if p.get("status") == "lapsed"
    ]
    lapsed.sort(key=lambda x: -x["days_since_last"])

    # Price moves on anything still active — the "your subscription quietly
    # went up" signal.
    price_changes = [
        {
            "display_name": clean_description(p["display_name"]),
            "frequency":    p.get("frequency", ""),
            **p["price_change"],
        }
        for p in patterns
        if p.get("price_change") and p.get("status") != "lapsed"
    ]
    price_changes.sort(key=lambda x: -abs(x.get("annual_delta") or 0))

    # 8 most recent transactions across all accounts
    dated = [(t, get_dt(t)) for t in all_txns]
    dated = [(t, d) for t, d in dated if d is not None]
    dated.sort(key=lambda x: x[1], reverse=True)
    recent = [
        {
            "date":         t.get("date"),
            "display_name": t.get("display_name") or t.get("description"),
            "description":  t.get("description"),
            "amount":       t.get("amount"),
            "category":     t.get("category"),
            "account_name": t.get("account_name"),
        }
        for t, _ in dated[:8]
    ]

    return {
        "current_month": {
            "label":   f"{_MONTH_FULL[cur_m - 1]} {cur_y}",
            "spending": cur_sp,
            "income":   cur_inc,
            "net":      cur_net,
            "vs_last_month": {
                "label":          _MONTH_FULL[last_m - 1],
                "spending_delta": round(cur_sp  - last_sp,  2),
                "income_delta":   round(cur_inc - last_inc, 2),
                "net_delta":      round(cur_net - last_net, 2),
            },
        },
        "top_categories":      top_categories,
        "category_count":      len(cat_totals),
        "upcoming_recurring":  upcoming[:5],
        "lapsed_recurring":    lapsed[:5],
        "price_changes":       price_changes[:5],
        "recent_transactions": recent,
    }


@app.get("/dashboard/calendar")
def get_dashboard_calendar(month: str = Query(...), _: str = Depends(require_auth)):
    """
    The month as a calendar: spending per day for the 12 months ending at
    `month`, the chosen month's days split by category (so the calendar can be
    narrowed to one), and which accounts have no statement for it yet.

    Spending per day uses the same rule as every headline total
    (settle.contribution), so the days of a month add up to its Total Spent.
    """
    from recurring import _parse_date

    today = date_type.today()
    y, m = _parse_month(month)
    months = []
    for back in range(11, -1, -1):
        mm = m - back
        yy = y + (mm - 1) // 12
        months.append((yy, (mm - 1) % 12 + 1))

    all_txns = _load_all_transactions()
    _annotate_settle(all_txns, universe=all_txns)

    days: dict[tuple[int, int], dict[int, float]] = {k: {} for k in months}
    by_category: dict[int, dict[str, float]] = {}
    covered: dict[str, set[tuple[int, int]]] = {}
    for t in all_txns:
        d = _parse_date(t.get("date"), today)
        if d is None:
            continue
        if t.get("account_name"):
            covered.setdefault(t["account_name"], set()).add((d.year, d.month))
        spend, _income = settle.contribution(t)
        if not spend or (d.year, d.month) not in days:
            continue
        bucket = days[(d.year, d.month)]
        bucket[d.day] = bucket.get(d.day, 0.0) + spend
        if (d.year, d.month) == (y, m):
            cats = by_category.setdefault(d.day, {})
            cat = t.get("category", "Other")
            cats[cat] = cats.get(cat, 0.0) + spend

    # A month with no activity is still a statement on file: it has no rows to
    # date it, so its label says which month it covers.
    for path in HISTORY_DIR.glob("*.json"):
        upload = read_json(path, {})
        if upload.get("empty_statement") and upload.get("account_name"):
            fallback = _label_to_date(upload.get("label", ""))
            if fallback:
                covered.setdefault(upload["account_name"], set()).add(
                    (int(fallback[:4]), int(fallback[5:7])))

    # An account that had a statement last month but none this month: the
    # month is incomplete, and its totals are missing that account's money.
    prev = (y - 1, 12) if m == 1 else (y, m - 1)
    # Not for an account you've marked as no longer used, or a month you've
    # said had no statement (a card with a zero balance often gets none).
    settings = {a["name"]: a for a in load_accounts()}
    def expected(acct: str) -> bool:
        s = settings.get(acct, {})
        return s.get("in_use", True) and f"{y}-{m:02d}" not in s.get("no_statement_months", [])
    # A month that hasn't ended has no statements yet, so nothing is missing
    # from it: Statements calls it "due". Warning there taught people to ignore
    # the one warning colour, early in every month.
    month_over = (y, m) < (today.year, today.month)
    missing = sorted(a for a, ms in covered.items()
                     if month_over and prev in ms and (y, m) not in ms and expected(a))

    return {
        "months": [
            {
                "month": f"{yy}-{mm:02d}",
                "total": round(sum(days[(yy, mm)].values()), 2),
                "days": {str(k): round(v, 2) for k, v in sorted(days[(yy, mm)].items())},
            }
            for yy, mm in months
        ],
        "days_by_category": {
            str(day): {c: round(v, 2) for c, v in cats.items() if round(v, 2) != 0}
            for day, cats in sorted(by_category.items())
        },
        "missing_accounts": missing,
    }


@app.get("/dashboard/transactions")
def get_dashboard_transactions(
    month: str = Query(...),
    category: str = Query(default=None),
    kind: str = Query(default=None),
    _: str = Depends(require_auth),
):
    """Drill-down: transactions for a given month, optionally narrowed to a category or kind (spending/income)."""
    from recurring import _parse_date

    today = date_type.today()
    y, m = _parse_month(month)

    all_txns = _load_all_transactions()
    _annotate_settle(all_txns, universe=all_txns)

    def get_dt(t):
        return _parse_date(t.get("date"), today)

    # The rows behind the dashboard's figures, chosen by the same rule — so a
    # reimbursement shows up under spending, where it reduced the total.
    matches = []
    for t in all_txns:
        d = get_dt(t)
        if d is None or d.year != y or d.month != m:
            continue
        spend, income = settle.contribution(t)
        if not spend and not income:
            continue
        if category and t.get("category") != category:
            continue
        if kind == 'spending' and not spend:
            continue
        if kind == 'income' and not income:
            continue
        matches.append((t, d))

    matches.sort(key=lambda x: x[1], reverse=True)

    return {
        "transactions": [
            {
                "date":         t.get("date"),
                "display_name": t.get("display_name") or t.get("description"),
                "description":  t.get("description"),
                "amount":       t.get("amount"),
                "category":     t.get("category"),
                "account_name": t.get("account_name"),
            }
            for t, _ in matches
        ],
    }
