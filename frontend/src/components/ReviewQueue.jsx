import { useState, useEffect, useCallback } from 'react'
import { motion } from 'framer-motion'
import { Check } from 'lucide-react'
import { apiFetch } from '../api'
import { fmtAmt } from '../format'
import { CATEGORIES } from '../constants'

async function fetchQueue() {
  const res = await apiFetch('/review-queue')
  if (!res.ok) throw new Error('Could not load the review queue')
  return res.json()
}

/**
 * Categorizations the model produced that nobody has confirmed.
 *
 * Grouped by description, because that is the unit a decision applies to:
 * confirming "TACO BELL" settles it everywhere. Without this page these rows
 * exist only as a faint tint inside whichever statement is open, which is why
 * 65 of 73 descriptions were never resolved and kept being re-guessed.
 */
export default function ReviewQueue({ onBack, onUpload, onViewHistory, userBadge, onResolved }) {
  const [data, setData] = useState(null)
  const [busy, setBusy] = useState(null)
  const [error, setError] = useState(null)
  const [edits, setEdits] = useState({})

  // State is only set in the promise callbacks, after the response arrives.
  const load = useCallback(() => fetchQueue().then(
    d => { setData(d); setError(null); onResolved?.(d.count) },
    e => setError(e.message),
  ), [onResolved])

  useEffect(() => { load() }, [load])

  // Confirm and change are different events, not the same one with a different
  // value: confirming says the model was right, and must not be recorded as a
  // correction or it would show up as an error in the categorizer report.
  async function resolve(group, category, wasWrong) {
    setBusy(group.key)
    try {
      const res = await apiFetch(wasWrong ? '/correct' : '/review', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(
          wasWrong
            ? {
                description: group.description,
                category,
                predicted_category: group.category,
                predicted_source: 'llm',
                predicted_confidence: group.confidence ?? null,
              }
            : { description: group.description, category },
        ),
      })
      if (!res.ok) throw new Error('Could not save that')
      await load()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(null)
    }
  }

  const { pending = [], count = 0, descriptions = 0 } = data || {}

  return (
    <div className="accounts-view">
      <div className="accounts-nav">
        <button className="back-btn" onClick={onBack}>← Back</button>
        <span className="history-nav-title">Review</span>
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
          <h1>Review</h1>
          <p className="accounts-subtitle">
            {data
              ? count === 0
                ? 'Nothing waiting — every guess has been confirmed.'
                : `${count} transaction${count === 1 ? '' : 's'} across ${descriptions} merchant${descriptions === 1 ? '' : 's'} the model guessed at`
              : 'Loading…'}
          </p>
        </div>

        {error && <p className="dash-empty" role="alert">{error}</p>}

        {data && count === 0 && !error && (
          <div className="dash-card">
            <p className="dash-empty">
              <Check size={14} aria-hidden="true" /> All caught up.
            </p>
          </div>
        )}

        {pending.length > 0 && (
          <>
            <p className="acc-caveat review-intro">
              These were categorized by the model and never confirmed. Until one is resolved it
              stays a guess — confirming or changing it settles that merchant everywhere it appears,
              now and on future statements.
            </p>

            <ul className="review-list">
              {pending.map(g => {
                const chosen = edits[g.key] ?? g.category
                const changed = chosen !== g.category
                return (
                  <li key={g.key} className="review-item">
                    <div className="review-main">
                      <span className="review-desc">{g.description}</span>
                      <span className="review-meta">
                        {g.count > 1 && <span className="review-count">{g.count}×</span>}
                        <span className={g.total < 0 ? 'negative' : 'positive'}>
                          {g.total < 0 ? '−' : '+'}${fmtAmt(Math.abs(g.total))}
                        </span>
                        {g.last_seen && <span className="review-date">{g.last_seen}</span>}
                        {g.accounts?.length > 0 && (
                          <span className="review-acct">{g.accounts.join(' · ')}</span>
                        )}
                      </span>
                    </div>

                    <div className="review-actions">
                      <select
                        className="review-select"
                        value={chosen}
                        onChange={e => setEdits(p => ({ ...p, [g.key]: e.target.value }))}
                        aria-label={`Category for ${g.description}`}
                      >
                        {CATEGORIES.map(c => <option key={c}>{c}</option>)}
                      </select>
                      <button
                        className="settle-btn review-confirm"
                        disabled={busy === g.key}
                        onClick={() => resolve(g, chosen, changed)}
                      >
                        {busy === g.key ? '…' : changed ? 'Save change' : 'Confirm'}
                      </button>
                    </div>
                  </li>
                )
              })}
            </ul>
          </>
        )}
      </motion.div>
    </div>
  )
}
