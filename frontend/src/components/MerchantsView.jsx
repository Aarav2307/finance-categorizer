import { useState, useEffect, useCallback } from 'react'
import { motion } from 'framer-motion'
import { AlertTriangle } from 'lucide-react'
import { apiFetch } from '../api'
import { fmtAmt } from '../format'

const SORTS = [
  { key: 'total',  label: 'Total spent' },
  { key: 'count',  label: 'Visits' },
  { key: 'recent', label: 'Most recent' },
  { key: 'name',   label: 'Name' },
]

async function fetchMerchants(sortKey) {
  const res = await apiFetch(`/merchants?sort=${sortKey}`)
  if (!res.ok) throw new Error('Could not load merchants')
  return res.json()
}

/**
 * Spending grouped by merchant, with charges that are unusual for that
 * merchant flagged inline.
 *
 * A flag needs a baseline to mean anything, so most merchants never carry one:
 * across 14 months of real data exactly one charge qualifies. That is the
 * intended behaviour — the rule is deliberately quiet so that when it does
 * speak, it is worth reading.
 */
export default function MerchantsView({ onBack, onUpload, onViewHistory, userBadge }) {
  const [data, setData] = useState(null)
  const [sort, setSort] = useState('total')
  const [busy, setBusy] = useState(null)
  const [error, setError] = useState(null)

  // State is only set in the promise callbacks, after the response arrives.
  const load = useCallback(sortKey => fetchMerchants(sortKey).then(
    d => { setData(d); setError(null) },
    e => setError(e.message),
  ), [])

  useEffect(() => { load(sort) }, [sort, load])

  // No optimistic update: the dismissal changes a server-side count, and
  // refetching keeps this view and the stored state from drifting apart.
  async function dismiss(key, undo) {
    setBusy(key)
    try {
      const res = await apiFetch(
        undo ? `/merchants/dismiss?key=${encodeURIComponent(key)}` : '/merchants/dismiss',
        undo
          ? { method: 'DELETE' }
          : {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ key }),
            },
      )
      if (!res.ok) throw new Error('Could not save that')
      await load(sort)
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(null)
    }
  }

  const { merchants = [], anomaly_count = 0, tracked_total = 0 } = data || {}

  return (
    <div className="accounts-view">
      <div className="accounts-nav">
        <button className="back-btn" onClick={onBack}>← Back</button>
        <span className="history-nav-title">Merchants</span>
        <div className="dashboard-nav-right">
          <button className="nav-link" onClick={onUpload}>↑ Upload</button>
          <button className="nav-link" onClick={onViewHistory}>History →</button>
          {userBadge}
        </div>
      </div>

      <motion.div
        className="accounts-content wide"
        initial={{ opacity: 0, y: 10 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.22, ease: 'easeOut' }}
      >
        <div className="accounts-heading">
          <h1>Merchants</h1>
          <p className="accounts-subtitle">
            {data
              ? `${merchants.length} merchants · $${fmtAmt(tracked_total)} tracked`
              : 'Loading…'}
            {anomaly_count > 0 && (
              <>
                {' · '}
                <span className="merchant-anomaly-count">
                  <AlertTriangle size={13} aria-hidden="true" />
                  {anomaly_count} unusual {anomaly_count === 1 ? 'charge' : 'charges'}
                </span>
              </>
            )}
          </p>
        </div>

        {error && <p className="dash-empty" role="alert">{error}</p>}

        {data && merchants.length === 0 && (
          <p className="dash-empty">No merchant spending yet. Upload a statement to get started.</p>
        )}

        {merchants.length > 0 && (
          <>
            <div className="merchant-sorts" role="group" aria-label="Sort merchants">
              {SORTS.map(s => (
                <button
                  key={s.key}
                  className={`type-pill ${sort === s.key ? 'active' : ''}`}
                  onClick={() => setSort(s.key)}
                  aria-pressed={sort === s.key}
                >
                  {s.label}
                </button>
              ))}
            </div>

            <div className="merchant-table-wrap">
              <table className="merchant-table">
                <thead>
                  <tr>
                    <th scope="col">Merchant</th>
                    <th scope="col" className="num">Visits</th>
                    <th scope="col" className="num">Total</th>
                    <th scope="col" className="num">Average</th>
                    <th scope="col" className="num">Last seen</th>
                  </tr>
                </thead>
                <tbody>
                  {merchants.map(m => (
                    <MerchantRow key={m.key} m={m} busy={busy} onDismiss={dismiss} />
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </motion.div>
    </div>
  )
}

function MerchantRow({ m, busy, onDismiss }) {
  const flagged = m.anomalies.filter(a => !a.dismissed)
  const dismissed = m.anomalies.filter(a => a.dismissed)

  return (
    <>
      <tr className={flagged.length > 0 ? 'merchant-row flagged' : 'merchant-row'}>
        <td>
          <span className="merchant-name">{m.display_name}</span>
          {m.categories.length > 0 && (
            <span className="merchant-cats">{m.categories.join(' · ')}</span>
          )}
        </td>
        <td className="num">{m.count}</td>
        <td className="num">${fmtAmt(m.total)}</td>
        <td className="num">${fmtAmt(m.average)}</td>
        <td className="num muted">{m.last_seen || '—'}</td>
      </tr>

      {[...flagged, ...dismissed].map(a => (
        <tr key={a.key} className="merchant-anomaly-row">
          <td colSpan={5}>
            <div className="merchant-anomaly">
              <AlertTriangle size={13} aria-hidden="true" className="merchant-anomaly-icon" />
              <span className={a.dismissed ? 'merchant-anomaly-text dismissed' : 'merchant-anomaly-text'}>
                {a.date} — <strong>${fmtAmt(a.amount)}</strong> against a usual ${fmtAmt(a.usual)}
              </span>
              {!a.dismissed && <span className="dash-delta-badge up">{a.times_usual}×</span>}
              <button
                className="settle-btn merchant-dismiss"
                disabled={busy === a.key}
                onClick={() => onDismiss(a.key, a.dismissed)}
              >
                {busy === a.key ? '…' : a.dismissed ? 'Restore' : 'Dismiss'}
              </button>
            </div>
          </td>
        </tr>
      ))}
    </>
  )
}
