import { useState, useEffect, useCallback } from 'react'
import { motion } from 'framer-motion'
import { AlertTriangle, Check, Repeat } from 'lucide-react'
import { apiFetch } from '../api'

const SOURCE_LABEL = {
  rule:      'Built-in rules',
  user_rule: 'Your rules',
  cache:     'Remembered corrections',
  llm:       'AI model',
  auto:      'Card-payment detection',
}

async function fetchReport() {
  const res = await apiFetch('/accuracy')
  if (!res.ok) throw new Error('Could not load the report')
  return res.json()
}

/**
 * How the categorizer is doing, and the rules that would fix its mistakes.
 *
 * The headline number is a floor, not a rate, and the page says so plainly: an
 * error you never noticed was never corrected, so it cannot be counted.
 */
export default function AccuracyView({ onBack, onUpload, onViewHistory, userBadge }) {
  const [data, setData] = useState(null)
  const [busy, setBusy] = useState(null)
  const [error, setError] = useState(null)

  // The fetch itself sets no state, so the mount effect below only touches
  // state from the promise callbacks — after the response, never synchronously.
  const load = useCallback(() => fetchReport().then(
    d => { setData(d); setError(null) },
    e => setError(e.message),
  ), [])

  useEffect(() => { load() }, [load])

  async function mutateRule(pattern, category, remove) {
    setBusy(pattern)
    try {
      const res = await apiFetch(
        remove ? `/rules?pattern=${encodeURIComponent(pattern)}` : '/rules',
        remove
          ? { method: 'DELETE' }
          : {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ pattern, category }),
            },
      )
      if (!res.ok) throw new Error('Could not save that rule')
      await load()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(null)
    }
  }

  const {
    coverage = {}, corrections = {}, confused_pairs = [],
    redundant_llm = {}, suggested_rules = [], user_rules = [],
  } = data || {}
  const bySource = coverage.by_source || {}

  return (
    <div className="accounts-view">
      <div className="accounts-nav">
        <button className="back-btn" onClick={onBack}>← Back</button>
        <span className="history-nav-title">Categorizer</span>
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
          <h1>Categorizer</h1>
          <p className="accounts-subtitle">
            {data ? `Across ${coverage.total} categorized transactions` : 'Loading…'}
          </p>
        </div>

        {error && <p className="dash-empty" role="alert">{error}</p>}

        {data && (
          <>
            {/* Where the work happens */}
            <div className="dash-card">
              <h3 className="dash-card-title">Who categorized what</h3>
              <div className="acc-bars">
                {Object.entries(bySource)
                  .sort((a, b) => b[1] - a[1])
                  .map(([src, n]) => (
                    <div className="acc-bar-row" key={src}>
                      <span className="acc-bar-label">{SOURCE_LABEL[src] || src}</span>
                      <div className="acc-bar-track">
                        <div
                          className={`acc-bar-fill ${src === 'llm' ? 'model' : ''}`}
                          style={{ width: `${(n / coverage.total) * 100}%` }}
                        />
                      </div>
                      <span className="acc-bar-value">
                        {n}<span className="acc-bar-pct"> · {Math.round((n / coverage.total) * 100)}%</span>
                      </span>
                    </div>
                  ))}
              </div>
            </div>

            {/* The honest headline */}
            <div className="dash-card">
              <h3 className="dash-card-title">How often the model was wrong</h3>
              {corrections.floor_error_rate === null ? (
                <p className="dash-empty">The model hasn’t categorized anything yet.</p>
              ) : (
                <>
                  <p className="acc-headline">
                    <strong>at least {corrections.floor_error_rate}%</strong>
                    <span className="acc-headline-sub">
                      {corrections.llm_errors} corrected of {corrections.llm_descriptions} descriptions
                      the model was asked about
                    </span>
                  </p>
                  <p className="acc-caveat">
                    This is a floor, not a rate. A mistake only counts here if you noticed and
                    corrected it — anything filed wrong that never caught your eye looks identical
                    to a correct guess. The real number can only be higher.
                    {corrections.by_origin?.reconstructed > 0 && (
                      <> Of {corrections.total} corrections on record,{' '}
                      {corrections.by_origin.reconstructed} were recovered from your history rather
                      than recorded at the time, so those can’t tell a model error from you
                      changing your mind later.</>
                    )}
                  </p>
                </>
              )}

              {confused_pairs.length > 0 && (
                <ul className="acc-confused">
                  {confused_pairs.map((p, i) => (
                    <li key={i}>
                      <span className="acc-from">{p.predicted}</span>
                      <span className="acc-arrow">→</span>
                      <span className="acc-to">{p.corrected}</span>
                      {p.count > 1 && <span className="dash-delta-badge up">×{p.count}</span>}
                    </li>
                  ))}
                </ul>
              )}
            </div>

            {/* Repeat questions */}
            {redundant_llm.redundant > 0 && (
              <div className="dash-card">
                <h3 className="dash-card-title">
                  <Repeat size={13} aria-hidden="true" /> Questions asked twice
                </h3>
                <p className="acc-headline">
                  <strong>{redundant_llm.redundant} of {redundant_llm.calls}</strong>
                  <span className="acc-headline-sub">
                    model calls re-answered a description it had already been asked about
                    ({redundant_llm.distinct_keys} were distinct)
                  </span>
                </p>
                <p className="acc-caveat">
                  These come from statements uploaded before the model’s guesses were remembered.
                  Now a guess is kept the first time a description is asked about (it still waits
                  in Review), so later uploads reuse it instead of asking again.
                </p>
                {redundant_llm.worst?.length > 0 && (
                  <ul className="acc-confused">
                    {redundant_llm.worst.slice(0, 5).map((w, i) => (
                      <li key={i}>
                        <span className="acc-from">{w.key}</span>
                        <span className="dash-delta-badge up">asked {w.calls}×</span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}

            {/* The actionable part */}
            <div className="dash-card">
              <h3 className="dash-card-title">Rules worth adding</h3>
              {suggested_rules.length === 0 ? (
                <p className="dash-empty">
                  Nothing to suggest — every correction you’ve made is already covered by a rule.
                </p>
              ) : (
                <ul className="acc-rules">
                  {suggested_rules.map(s => (
                    <li key={s.pattern} className="acc-rule">
                      <div className="acc-rule-main">
                        <code className="acc-pattern">{s.pattern}</code>
                        <span className="acc-arrow">→</span>
                        <span className="acc-to">{s.category}</span>
                      </div>
                      <span className="acc-rule-meta">
                        would cover {s.transactions} transaction{s.transactions === 1 ? '' : 's'}
                        {s.distinct_keys > 1 && ` across ${s.distinct_keys} descriptions`}
                      </span>
                      <button
                        className="settle-btn acc-apply"
                        disabled={busy === s.pattern}
                        onClick={() => mutateRule(s.pattern, s.category, false)}
                      >
                        {busy === s.pattern ? '…' : 'Add rule'}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            {/* Active rules */}
            {user_rules.length > 0 && (
              <div className="dash-card">
                <h3 className="dash-card-title">
                  <Check size={13} aria-hidden="true" /> Your rules ({user_rules.length})
                </h3>
                <p className="acc-caveat">
                  These run before the built-in rules, so they win when the two disagree. A
                  correction you’ve saved for an exact description still beats both.
                </p>
                <ul className="acc-rules">
                  {user_rules.map(r => (
                    <li key={r.pattern} className="acc-rule">
                      <div className="acc-rule-main">
                        <code className="acc-pattern">{r.pattern}</code>
                        <span className="acc-arrow">→</span>
                        <span className="acc-to">{r.category}</span>
                      </div>
                      <button
                        className="settle-btn acc-apply"
                        disabled={busy === r.pattern}
                        onClick={() => mutateRule(r.pattern, r.category, true)}
                      >
                        {busy === r.pattern ? '…' : 'Remove'}
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {corrections.total === 0 && (
              <p className="dash-empty">
                <AlertTriangle size={13} aria-hidden="true" /> No corrections recorded yet.
                Fix a category on the transactions page and it will show up here.
              </p>
            )}
          </>
        )}
      </motion.div>
    </div>
  )
}
