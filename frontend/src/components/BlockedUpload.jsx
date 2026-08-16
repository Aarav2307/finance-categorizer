import { AlertTriangle } from 'lucide-react'

/**
 * A statement that didn't add up, and wasn't saved.
 *
 * Every statement prints its own totals, so a parse can be checked against
 * them arithmetically. When that check fails the upload is blocked rather than
 * silently stored — a credit-card statement once saved zero of its nine
 * transactions with no error at all, and this is what stops that recurring.
 *
 * The exact arithmetic is shown, not just "something went wrong", because the
 * numbers are the whole point: "found $617.97, statement says $727.88" tells
 * you immediately that rows were dropped.
 */
export default function BlockedUpload({ blocked, onForce, onDismiss, busy }) {
  if (!blocked) return null

  const isReconcile = blocked.error === 'reconciliation_failed'
  const checks = blocked.reconciliation?.checks || []
  const failed = checks.filter(c => !c.ok)

  return (
    <div className="blocked-upload" role="alert">
      <div className="blocked-upload-head">
        <AlertTriangle size={16} aria-hidden="true" className="blocked-upload-icon" />
        <div>
          <h3 className="blocked-upload-title">
            {isReconcile ? "This statement didn't add up" : "Couldn't read this statement"}
          </h3>
          <p className="blocked-upload-sub">Nothing was saved.</p>
        </div>
      </div>

      <p className="blocked-upload-msg">{blocked.message}</p>

      {failed.length > 0 && (
        <ul className="blocked-upload-checks">
          {failed.map((c, i) => (
            <li key={i}>
              <strong>{c.name}</strong> — found ${Math.abs(c.actual).toLocaleString(undefined, { minimumFractionDigits: 2 })},
              statement says ${Math.abs(c.expected).toLocaleString(undefined, { minimumFractionDigits: 2 })}
              <span className="blocked-upload-delta">
                {c.delta > 0 ? '+' : '−'}${Math.abs(c.delta).toLocaleString(undefined, { minimumFractionDigits: 2 })}
              </span>
            </li>
          ))}
        </ul>
      )}

      {blocked.shaped_lines > 0 && !isReconcile && (
        <p className="blocked-upload-msg">
          {blocked.shaped_lines} lines look like transactions, so this is most likely a statement
          layout that isn't supported yet rather than an empty statement.
        </p>
      )}

      <div className="blocked-upload-actions">
        <button className="settle-btn" onClick={onDismiss} disabled={busy}>Cancel</button>
        <button className="settle-btn blocked-upload-force" onClick={onForce} disabled={busy}>
          {busy ? 'Saving…' : 'Save anyway'}
        </button>
      </div>
      <p className="blocked-upload-foot">
        Saving anyway stores the numbers as read — only do this if you've checked them
        against the statement yourself.
      </p>
    </div>
  )
}
