# Finance Categorizer

An AI-powered personal finance tool that automatically categorizes bank transactions, detects recurring subscriptions and price changes, untangles peer-to-peer reimbursements, and visualizes spending trends.

**By default, transaction data never leaves your machine.** Categorization runs on a local model (Qwen 2.5 7B) via Ollama. A cloud model (Claude) is available, but it is opt-in and must be enabled deliberately — see [Where your data goes](#where-your-data-goes). Your data is kept outside the project folder, away from anything that syncs it off the Mac — see [Where your data is stored](#where-your-data-is-stored).

## Features

- Automatic categorization via a 3-tier pipeline: cache → regex rules → local LLM
- Supports CSV and PDF uploads from UWCU (bank **and credit card**), AMEX, Chase, and Wells Fargo — including scanned statements (OCR fallback)
- Reads **OFX/QFX downloads from any bank** — the "Download for Quicken" / "Web Connect" option most US banks offer next to CSV. It's the bank's own data, so it's the most reliable way to add a bank that has no PDF parser here
- **Parses are checked against the statement's own arithmetic.** Where a statement prints totals or balances, the parse must add up to them, and an upload that doesn't is refused rather than silently saved. UWCU bank and credit card statements are proven complete this way; Chase and Wells Fargo statements are checked only as far as their layout allows, and CSV uploads aren't checked at all (see [How a statement is read](#how-a-statement-is-read-and-how-you-know-its-right))
- Recurring subscription and bill detection, including **lapsed subscriptions** (cancelled, or a payment that failed quietly) and **price increases**. Tuition and other per-term billing is deliberately excluded — its installments imply a cadence it doesn't really have
- **Settle Up** — peer transfers (Zelle) are not treated as income; money friends send back reduces what you actually spent, and large transfers are surfaced for you to classify rather than guessed at
- **Months with no activity are kept**, so the archive reads as a continuous run instead of showing a gap. Stored only when nothing in the text looks like a transaction, and — where the statement prints an opening and closing balance — the two agree. A statement that prints no balances can't prove it, and is kept anyway
- **Upload page** — lists the statements still to add (first, missing or due), and reads a file the moment you choose it, before anything is saved or sent to the model: which bank, card or bank account, the dates, whether it adds up, and whether it was already uploaded. It picks the account and label, and warns if the file doesn't match what you chose
- Duplicate detection on upload — the exact same file is refused, so it can't double-count. A *different* statement whose period overlaps one already imported is saved, and the rows it shares with history are listed on upload for you to check
- **Merchants view** — spending grouped by merchant, with charges that are unusual *for that merchant* flagged inline and dismissable
- **Review queue** — every category the model guessed at, grouped by merchant, with a count in the nav. The likeliest alternatives (from your past corrections) are one key away, every decision can be undone, and recently decided merchants can be changed. Confirming or changing one settles that merchant everywhere it appears
- **Categorizer report** — which tier categorized what, how often the model was wrong (a floor, not a rate — only mistakes you caught are counted), and one-click rules that fix repeated mistakes. Your rules run ahead of the built-in table and ahead of any model guess the app remembered; a correction you saved for that merchant still beats them all
- Monthly spending charts with category breakdown
- Credit card billing cycle support (configurable per card)
- **Accounts** — each account's statements by month, what was spent through it, and which account pays which card. Card payments are filed as Credit Card Bill and left out of spending on both sides; a payment to a card that isn't an account here is called out, because nothing bought on that card is counted
- Category correction that learns from your edits over time
- Dashboard with month summary, upcoming charges, and recent transactions

## Tech Stack

- **Frontend:** React, Recharts, Framer Motion
- **Backend:** Python, FastAPI
- **AI:** Qwen 2.5 7B via Ollama (local, default) — Claude optional

## Where your data goes

Tiers 1 and 2 (cache and regex rules) are pure local computation and cover most
transactions. Tier 3 only sees descriptions the first two tiers couldn't match.

`LLM_PROVIDER` controls where that third tier runs:

| Value | Behavior |
|---|---|
| `local` *(default)* | Qwen 2.5 7B via Ollama, on this machine. Nothing leaves the device. |
| `anthropic` | Claude. **Sends transaction descriptions and amounts to the Anthropic API.** Requires `ANTHROPIC_API_KEY`. |
| `none` | Skips tier 3. Unmatched transactions are marked `Other` and flagged for review. |

Local results are deliberately capped below the review threshold, so every
local-model guess lands in the **Review** queue and gets confirmed once — after
which the cache answers for good. A small local model reports high confidence even when
it's wrong, so its self-assessment isn't trusted.

A guess is *remembered* as soon as it's made, marked provisional, so the same
description always gets the same category and is never asked about twice.
Remembered is not the same as confirmed: provisional rows stay in the Review
queue until you settle them. Without this the model was re-asked on every
upload and, being non-deterministic, gave the same merchant different
categories in different months.

If the configured model is unreachable, the upload still succeeds: affected
transactions are marked `Other` for review rather than failing the whole
statement.

## Where your data is stored

Nothing is kept beside the code. Wherever you clone the project — even a
Desktop or Documents folder that iCloud syncs — the data stays in two folders
that don't sync:

| Folder | What's in it | Change it with |
|---|---|---|
| `~/Library/Application Support/Finance Categorizer` | statements as read, saved answers, rules, accounts, logins (`~/.local/share/finance-categorizer` on Linux) | `FC_DATA_DIR` |
| `~/Finance Statements` | the statement files you download from your bank, one folder per bank. The app doesn't read these; the tests that check parsing against real statements do | `FC_STATEMENTS_DIR` |

Backups go to `~/finance-backups` ([below](#backups-and-restore)).

If you point either setting into iCloud Drive, Dropbox, OneDrive or Google
Drive, the server warns when it starts and the Upload page says so: those
copy the folder to someone else's servers.

**Upgrading from a version that kept data beside the code?** The server won't
start until it's moved:

```bash
python move_data.py           # shows what will move; changes nothing
python move_data.py --apply   # backs up, copies, checks every copy, then removes the originals
```

If the project was in a synced folder, the provider may keep deleted files for
a while (iCloud Drive: *Recently Deleted* on iCloud.com, 30 days). Empty it to
finish removing them.

## Setup

### Prerequisites

- Python 3.13+
- Node.js 18+
- [Ollama](https://ollama.com) with Qwen 2.5 7B pulled (`ollama pull qwen2.5:7b`, 4.7 GB; any 16 GB Mac runs it) — for the default local path
- **Optional, for scanned statements:** [Tesseract](https://github.com/tesseract-ocr/tesseract) and Poppler — a statement that's a scanned image rather than a native PDF has no text layer for `pdfplumber` to read, so it falls back to OCR. macOS: `brew install tesseract poppler`. Without these, a scanned PDF fails to parse with a clear error instead of silently returning nothing.

### Run locally

Backend:

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

Frontend (separate terminal):

```bash
cd frontend
npm install
npm run dev
```

Visit `http://localhost:5173`

### Optional configuration

```bash
LLM_PROVIDER=local          # local (default) | anthropic | none
OLLAMA_MODEL=qwen2.5:7b      # any Ollama model; llama3.2 is smaller and much less accurate
OLLAMA_HOST=http://localhost:11434
ANTHROPIC_API_KEY=...       # only needed when LLM_PROVIDER=anthropic
FC_DATA_DIR=...             # where the app keeps its data (see Where your data is stored)
FC_STATEMENTS_DIR=...       # where your downloaded statements live
```

## One merchant identity

`clean.py` resolves a raw descriptor once, and everything downstream uses that
answer: the display name you see, the cache key your corrections are stored
under, the grouping behind Merchants and Recurring. They cannot drift apart,
so **correcting a merchant fixes every variant of it** — past statements and
future ones.

That was not true before: the cache keyed on the raw-ish descriptor, so one
Chipotle was six separate entries and one vending company was seventeen.
Correcting a merchant fixed one variant and the rest went back to the model.

Two things deliberately do *not* collapse:

- **Pass-through processors.** `PAYPAL *WALGREEN CO` is Walgreens, not PayPal —
  otherwise a pharmacy, a subscription and a peer payment share one category.
  Same for buy-now-pay-later: "Pay in 4 — Coach USA" is financing, not a bus fare.
- **Descriptors naming no merchant.** `POS 7884:PURCHASE 03/10/26` is five
  different purchases sharing one string, so it gets no key and no cached
  answer; those rows go to Review instead.

Deduplication deliberately keeps the older, stricter comparison — it asks "is
this literally the same transaction", where extra collapsing would make two
different merchants at the same date and amount look like one row.

## How a statement is read, and how you know it's right

Text comes from the PDF's text layer, or via OCR when the statement is a scanned
image. It's then matched against a registry of known layouts (`formats.py`);
each one declares how to detect it, how to parse it, and — required — **how a
parse of it gets proven complete**.

Proof comes from the statement itself:

| Statement type | Self-check |
|---|---|
| Credit card | `Previous Balance − Payments + Purchases = New Balance`, and parsed charges/credits against the printed totals |
| Bank (running balance) | each row's amount against the balance printed beside it, and — where the statement prints an account summary (UWCU) — each account's last balance against its printed closing balance, which is what catches a row dropped from the end of a section. Without a summary (Chase) the parse is consistent but not proven complete, and the report says so |
| Anything else | a document full of transaction-shaped lines that parsed to nothing is a parser failure, not an empty statement |
| A quiet month | zero transactions is accepted when the opening and closing balances agree — money that moved must have rows explaining it. A statement that prints no balances can't prove this, and its empty month is kept as unverified |
| OFX / QFX | every transaction in the file must become a row; one with an unreadable amount or date fails the upload. OFX has no opening balance, so totals can't be cross-checked. Each row keeps the bank's transaction ID, which decides whether an overlapping download's rows are duplicates |
| CSV | not checked: a CSV export carries no totals to check against |

**An upload that fails its own arithmetic is refused, not saved.** The error
states the gap ("found $617.97, statement says $727.88"). If a statement is
genuinely unusual, `force=true` saves it anyway — deliberately opt-in.

Adding a new layout means adding one entry to the registry; you cannot register
it without saying how it will be verified.

A layout can also be **described as data instead of code**: a JSON file in
`learned_formats/` (gitignored) giving the text that identifies the statement,
a pattern for a transaction line, how money out is printed, and where the
printed totals are. See `spec_format.py` for the fields. It goes through the
same detect → parse → reconcile path as the hand-written formats, after them, and
a spec that names no totals to check against is refused. To write or debug one:

    python spec_format.py check learned_formats/my-bank.json "$HOME/Finance Statements/My Bank/Nov 2026.pdf"

which prints the rows found and each check (found / statement says / gap). The
description language is tested by re-describing two existing layouts — UWCU
credit card and Chase checking — and requiring the same rows as their
hand-written parsers on every real statement.

## Accounts

There is one set of data, and **every account sees all of it** — statements,
answers, Settle Up decisions, rules. So:

- **Sign-up only creates the first account.** After that `/register` is closed,
  and the login page stops offering it.
- **More accounts are added on this computer, deliberately:**
  `python manage_users.py add EMAIL FIRST LAST` (asks for the password),
  `python manage_users.py remove EMAIL` (backs up first), `python manage_users.py list`.
- **A removed account is locked out at once:** every request checks the
  account still exists, rather than trusting its token until it expires.
- **Only this computer's names are answered** (`localhost`, `127.0.0.1`,
  `[::1]`). A web page can re-point its own domain at your machine ("DNS
  rebinding") and reach a local server as if it were that site; its Host
  header gives it away, and it gets a 400.
- **Guessing is slowed:** after 5 wrong passwords for an email within 15
  minutes, login is refused for that email until the window passes.

## Backups and restore

Everything you've entered — statements, saved answers, Settle Up decisions,
rules, accounts — lives in JSON files in the data folder, so the app backs them up
itself, to `~/finance-backups/` (or `$FC_BACKUP_DIR`). That's outside the
project folder on purpose, and private (folder 0700, files 0600).

- **Daily:** the first change you make each day is preceded by a backup.
- **Before every delete:** deleting a statement, a saved answer or an account
  backs up first, and is refused if that backup can't be made. The response
  names the backup.
- **Before migrations:** the scripts in `scripts/` that rewrite data back up
  before writing.
- **Verified:** each backup is read back before it counts; one that doesn't
  read back is discarded.
- **Kept:** the newest 60, any before-delete/restore/migration backup from
  the last 90 days, and the newest backup of every month for good, so a
  mistake noticed months later still has something from before it.
- **Off this Mac:** `~/finance-backups` is on the same disk as your data, so
  it undoes mistakes but not a lost or broken Mac. Use Time Machine with an
  external drive (encrypted) for that. The Upload page and the server log say
  when Time Machine has never backed up, hasn't in 30 days, or skips the data
  folder. If you copy it some other way, `FC_OFF_MAC_CHECK=off` silences this.
  Don't point `FC_BACKUP_DIR` at an external drive instead: deletes need a
  backup first, so they'd be refused whenever the drive is unplugged.

```bash
python backup.py list                     # newest first, with statement counts
python backup.py now                      # take one now
python backup.py restore <name>           # bring one back
```

A restore makes your data exactly what it was in that backup — statements
uploaded since are removed — after first backing up the current state, so a
restore can itself be undone. `recurring_cache.json` (rebuilt automatically)
and `.secret_key` (losing it only means logging in again) aren't backed up.
Older hand-made `~/finance-backup-*.tgz` files from before this existed are
plain tarballs of the project's JSON files.

## Guarding the numbers

Every parsing bug this project has had was found the same way: a figure looked
wrong, and a one-off script over the statement files turned up the cause. The unit
tests never caught one, because each bug lived in the gap between "the code
does what the test says" and "the statement adds up".

`test_real_data_invariants.py` closes that gap. It sweeps every real statement
and asserts each still reconciles, pins each parse against a hand-verified
baseline, and checks the invariants reconciliation can't see — no card payment
counted as real money, one merchant resolving to one identity, no transaction
without a date, and the headline totals unchanged.

Each check was verified by reintroducing the bug it exists for and confirming
it fails. It reads your statement files (`FC_STATEMENTS_DIR`) and history
(`FC_DATA_DIR`), so on a machine without them it skips cleanly.

When a change to the numbers is deliberate, update the baselines in that file —
never to make a red test green.

## Maintenance scripts

See [scripts/README.md](scripts/README.md) for the palette generator, the
live contrast checker, and the one-off date-backfill migration.

## Known limitations

- **Single-user.** Login exists, but all accounts share one dataset — there is
  no per-user separation. Don't treat it as multi-tenant.
- `SECRET_KEY` in `main.py` is a hardcoded development value.
- **OCR is less reliable than a real text layer.** Reconciliation catches the
  errors that matter (a misread digit breaks the arithmetic), but prefer the
  native/digital PDF from your bank when one is available.
- **A statement layout nobody has written a parser for still won't import.**
  It will now say so loudly instead of appearing to succeed — see below.
