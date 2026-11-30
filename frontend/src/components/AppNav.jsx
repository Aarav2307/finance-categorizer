// The one navigation bar, on every page. Each page used to draw its own: six
// links on the dashboard, a different "← Back" bar everywhere else, so there
// was no way to tell where you were or reach Merchants without going home.

const ITEMS = [
  { view: 'dashboard', label: 'Month' },
  { view: 'history',   label: 'Statements', also: ['results'] },
  { view: 'merchants', label: 'Merchants' },
  { view: 'review',    label: 'Review' },
  { view: 'accuracy',  label: 'Rules' },
  { view: 'accounts',  label: 'Accounts' },
]

export default function AppNav({ view, onNavigate, reviewCount = 0, user, onLogout }) {
  return (
    <header className="app-nav">
      <span className="app-nav-mark">Ledger</span>
      <nav aria-label="Main">
        <ul className="app-nav-list">
          {ITEMS.map(item => {
            const current = item.view === view || item.also?.includes(view)
            return (
              <li key={item.view}>
                <button
                  type="button"
                  className={`app-nav-link${current ? ' current' : ''}`}
                  aria-current={current ? 'page' : undefined}
                  onClick={() => onNavigate(item.view)}
                >
                  {item.label}
                  {item.view === 'review' && reviewCount > 0 && (
                    <span className="app-nav-count" aria-label={`${reviewCount} waiting`}>{reviewCount}</span>
                  )}
                </button>
              </li>
            )
          })}
        </ul>
      </nav>
      <div className="app-nav-end">
        <button
          type="button"
          className={`app-nav-upload${view === 'upload' ? ' current' : ''}`}
          aria-current={view === 'upload' ? 'page' : undefined}
          onClick={() => onNavigate('upload')}
        >
          Upload statement
        </button>
        <span className="app-nav-user" title={user?.email}>
          <span className="app-nav-avatar" aria-hidden="true">{(user?.first_name || '?')[0].toUpperCase()}</span>
          <button type="button" className="app-nav-logout" onClick={onLogout}>Log out</button>
        </span>
      </div>
    </header>
  )
}
