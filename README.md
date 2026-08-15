# Finance Categorizer

An AI-powered personal finance tool that automatically categorizes bank transactions, detects recurring subscriptions and price changes, untangles peer-to-peer reimbursements, and visualizes spending trends.

**By default, transaction data never leaves your machine.** Categorization runs on a local llama3.2 model via Ollama. A cloud model (Claude) is available, but it is opt-in and must be enabled deliberately — see [Where your data goes](#where-your-data-goes).

## Features

- Automatic categorization via a 3-tier pipeline: cache → regex rules → local LLM
- Supports CSV and PDF uploads from UWCU, AMEX, Chase, and Wells Fargo
- Recurring subscription and bill detection, including **lapsed subscriptions** (cancelled, or a payment that failed quietly) and **price increases**
- **Settle Up** — peer transfers (Zelle) are not treated as income; money friends send back reduces what you actually spent, and large transfers are surfaced for you to classify rather than guessed at
- Duplicate detection on upload — the same statement, or an overlapping statement period, won't double-count
- Monthly spending charts with category breakdown
- Credit card billing cycle support (configurable per card)
- Multi-account tracking
- Category correction that learns from your edits over time
- Dashboard with month summary, upcoming charges, and recent transactions

## Tech Stack

- **Frontend:** React, Recharts, Framer Motion
- **Backend:** Python, FastAPI
- **AI:** llama3.2 via Ollama (local, default) — Claude optional

## Where your data goes

Tiers 1 and 2 (cache and regex rules) are pure local computation and cover most
transactions. Tier 3 only sees descriptions the first two tiers couldn't match.

`LLM_PROVIDER` controls where that third tier runs:

| Value | Behavior |
|---|---|
| `local` *(default)* | llama3.2 via Ollama, on this machine. Nothing leaves the device. |
| `anthropic` | Claude. **Sends transaction descriptions and amounts to the Anthropic API.** Requires `ANTHROPIC_API_KEY`. |
| `none` | Skips tier 3. Unmatched transactions are marked `Other` and flagged for review. |

Local results are deliberately capped below the review threshold, so every
local-model guess lands in the review queue and gets confirmed once — after
which the cache answers for good. A 3B model reports high confidence even when
it's wrong, so its self-assessment isn't trusted.

If the configured model is unreachable, the upload still succeeds: affected
transactions are marked `Other` for review rather than failing the whole
statement.

## Setup

### Prerequisites

- Python 3.13+
- Node.js 18+
- [Ollama](https://ollama.com) with llama3.2 pulled (`ollama pull llama3.2`) — for the default local path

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
OLLAMA_MODEL=llama3.2
OLLAMA_HOST=http://localhost:11434
ANTHROPIC_API_KEY=...       # only needed when LLM_PROVIDER=anthropic
```

## Maintenance scripts

See [scripts/README.md](scripts/README.md) for the palette generator, the
live contrast checker, and the one-off date-backfill migration.

## Known limitations

- **Single-user.** Login exists, but all accounts share one dataset — there is
  no per-user separation. Don't treat it as multi-tenant.
- `SECRET_KEY` in `main.py` is a hardcoded development value.

## Screenshots

![Dashboard](screenshots/dashboard.png)
![Transactions](screenshots/transactions.png)
![Charts](screenshots/charts.png)
