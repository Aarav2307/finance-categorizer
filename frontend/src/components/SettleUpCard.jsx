import { useEffect, useState } from 'react'
import { motion } from 'framer-motion'
import { apiFetch } from '../api'
import { fmtAmt } from '../format'

async function fetchSettle() {
  const [sRes, rRes] = await Promise.all([
    apiFetch('/settle/summary'),
    apiFetch('/settle/review'),
  ])
  if (!sRes.ok || !rRes.ok) throw new Error('Could not load settle-up data')
  return Promise.all([sRes.json(), rRes.json()])
}

/**
 * Settle Up — peer transfers, honestly accounted.
 *
 * The app used to book every Zelle inflow as income, overstating earnings
 * 2.17x. This card shows the corrected figures and, crucially, asks about the
 * large transfers rather than guessing: only the user knows whether $1,000
 * from a parent is a gift, a loan, or wages.
 */
export default function SettleUpCard({ reduceMotion, introInitial }) {
  const [summary, setSummary] = useState(null)
  const [pending, setPending] = useState([])
  const [busy, setBusy]       = useState(null)
  const [error, setError]     = useState('')

  // State is only set in the promise callbacks, after the responses arrive.
  function load() {
    return fetchSettle().then(
      ([s, r]) => { setSummary(s); setPending(r.pending || []); setError('') },
      e => setError(e.message || 'Could not load settle-up data'),
    )
  }

  useEffect(() => { load() }, [])

  async function decide(key, kind) {
    setBusy(key)
    try {
      const res = await apiFetch('/settle/classify', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ key, kind }),
      })
      if (!res.ok) throw new Error('Could not save that')
      await load()
    } catch (e) {
      setError(e.message || 'Could not save that')
    } finally {
      setBusy(null)
    }
  }

  if (error)   return <div className="dash-card"><p className="dash-empty">{error}</p></div>
  if (!summary) return null

  const owed  = summary.balances.filter(b => b.net > 0.01)
  const owing = summary.balances.filter(b => b.net < -0.01)

  return (
    <motion.div
      className="dash-card dash-alert-card"
      initial={introInitial}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.28, ease: 'easeOut', delay: reduceMotion ? 0 : 0.37 }}
    >
      <div className="dash-card-header">
        <div>
          <h3 className="dash-card-title">Settle Up</h3>
          <p className="dash-card-subtitle">
            Money friends send back isn't income — and the dinner didn't cost what it looked like
          </p>
        </div>
      </div>

      <div className="settle-figures">
        <div className="settle-figure">
          <span className="settle-figure-label">True spending</span>
          <span className="settle-figure-value">${fmtAmt(summary.true_spending)}</span>
          <span className="settle-figure-note">
            ${fmtAmt(summary.gross_spending)} gross · ${fmtAmt(summary.reimbursed)} came back
          </span>
        </div>
        <div className="settle-figure">
          <span className="settle-figure-label">True income</span>
          <span className="settle-figure-value">${fmtAmt(summary.true_income)}</span>
          <span className="settle-figure-note">
            was reported as ${fmtAmt(summary.reported_income)}
          </span>
        </div>
      </div>

      {pending.length > 0 && (
        <div className="settle-review">
          <p className="settle-review-head">
            <strong>${fmtAmt(summary.unclassified_in)}</strong> of large transfers need your call.
            These count as neither income nor spending until you say what they are.
          </p>
          <ul className="dash-recurring-list">
            {pending.slice(0, 5).map(p => (
              <li key={p.key} className="dash-recurring-item settle-review-item">
                <div className="dash-recurring-main">
                  <span className="dash-recurring-name">
                    {p.amount > 0 ? `${p.counterparty} sent you` : `You sent ${p.counterparty}`}
                  </span>
                  <span className="dash-recurring-amount">${fmtAmt(Math.abs(p.amount))}</span>
                </div>
                <div className="dash-recurring-meta">
                  <span className="dash-days-until">{p.date}</span>
                  <span className="settle-actions">
                    <button
                      className="settle-btn"
                      disabled={busy === p.key}
                      onClick={() => decide(p.key, 'income')}
                    >
                      Income
                    </button>
                    <button
                      className="settle-btn"
                      disabled={busy === p.key}
                      onClick={() => decide(p.key, 'settlement')}
                    >
                      Settling up
                    </button>
                  </span>
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}

      {(owed.length > 0 || owing.length > 0) && (
        <div className="settle-balances">
          <h4 className="settle-sub">Where you stand</h4>
          <ul className="dash-recurring-list">
            {[...owed, ...owing].slice(0, 6).map(b => (
              <li key={b.counterparty} className="dash-recurring-item">
                <div className="dash-recurring-main">
                  <span className="dash-recurring-name">{b.counterparty}</span>
                  <span className={`dash-recurring-amount ${b.net > 0 ? 'positive' : 'negative'}`}>
                    {b.net > 0 ? '+' : '−'}${fmtAmt(Math.abs(b.net))}
                  </span>
                </div>
                <div className="dash-recurring-meta">
                  <span className="dash-days-until">
                    they sent ${fmtAmt(b.they_sent)} · you sent ${fmtAmt(b.you_sent)} · {b.count} transfers
                  </span>
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}
    </motion.div>
  )
}
