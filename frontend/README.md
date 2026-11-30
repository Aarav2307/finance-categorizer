# Finance Categorizer — frontend

React 19 + Vite single-page app for the Finance Categorizer backend. It talks to
the FastAPI server at `http://localhost:8000` (hard-coded in `src/api.js`), so
start the backend first — see the repository README.

## Run

```sh
npm install
npm run dev      # http://localhost:5173
npm run lint     # ESLint (react-hooks rules included)
npm run build    # production build into dist/
```

## Where things live

- `src/main.jsx` — entry point; wraps the app in framer-motion's
  `<MotionConfig reducedMotion="user">`.
- `src/App.jsx` — the whole app shell. There is no router: a `view` state picks
  one of the components below, and is mirrored into the URL hash (`#dashboard`,
  `#history`, `#review`, …) so back/forward and reload work. `#results` needs a
  statement in memory, so a cold load of it falls back to History.
- `src/components/` — one file per view or card (Dashboard, Upload, History,
  Accounts, Merchants, Accuracy, Review, Migration, the results table, charts).
  `SpendingTrends` and `SummaryPanel` hold the Recharts charts and are
  lazy-loaded to keep the main bundle small.
- `src/api.js` — `apiFetch`, which adds the auth token and handles expired
  sessions.
- `src/constants.js` — category list and colour palette (`CATEGORIES`,
  `CATEGORY_COLORS`, `categoryColor`, `mutedPillStyle`). Use these instead of
  writing category names or colours by hand.
- `src/format.js` — `fmtMoney` (`$1,234.56`, `−$1,234.56`) and `fmtAmt` (the
  bare number). Money should always go through `fmtMoney`.
- `src/totals.js` — spending/income rules, a deliberate port of `settle.py` on
  the backend. Change both together.
- `src/index.css` — all styles, built on the design tokens at the top of the file.

## Design

The visual system is "The Paper Ledger", described in `DESIGN.md` at the
repository root (with product and voice guidance in `PRODUCT.md`). Read both
before changing how anything looks. The files in `.impeccable/` describe the
retired dark theme and are out of date.
