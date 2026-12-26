import { LogOut, Menu, X } from 'lucide-react'
import { Suspense, useEffect, useRef, useState } from 'react'
import { Link, Outlet, matchRoutes, useLocation } from 'react-router-dom'
import { Brand } from '../components/Brand.jsx'
import { ThemeToggle } from '../components/ThemeToggle.jsx'
import { Button } from '../components/Button.jsx'
import { ErrorBoundary } from '../components/ErrorBoundary.jsx'
import { PageLoading } from '../components/Feedback.jsx'
import { preloadPages } from '../utils/preloadPages.js'

function WorkspaceNav({ items, onNavigate }) {
  const { pathname, hash } = useLocation()
  return (
    <nav className="workspace-nav" aria-label="Workspace">
      {items.map(({ to, label, icon: Icon }) => {
        const active = to === pathname || to === pathname + hash
        return (
          <Link
            key={to}
            to={to}
            onClick={onNavigate}
            className={active ? 'current' : undefined}
            aria-current={active ? (hash ? 'location' : 'page') : undefined}
          >
            {Icon && <Icon size={17} aria-hidden="true" />}
            {label}
          </Link>
        )
      })}
    </nav>
  )
}

function makeNavigation(routes, role, basePath = '/app') {
  return routes.flatMap(({ index, path, handle }) => {
    const root = index ? basePath : path && `${basePath}/${path}`
    if (!root || !handle?.navigation) return []
    if (handle.roles && role && !handle.roles.includes(role)) return []
    return [
      { to: root, ...handle.navigation },
      ...(handle.sections ?? []).map((section) => ({ ...section, to: root + section.hash })),
    ]
  })
}

function initials(name) {
  if (!name) return 'TG'
  return name
    .split(/\s+/)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase() ?? '')
    .join('')
}

export function AppLayout({ onSignOut, routes, user, basePath = '/app' }) {
  const menu = useRef(null)
  const [signingOut, setSigningOut] = useState(false)
  const [signOutError, setSignOutError] = useState(false)
  const { pathname, hash } = useLocation()
  const currentRoute = matchRoutes([{ path: basePath, children: routes }], pathname)?.at(-1)?.route
  const title = currentRoute?.handle?.title
  const navigation = makeNavigation(routes, user?.role, basePath)

  useEffect(() => preloadPages(routes, user?.role), [routes, user?.role])

  async function handleSignOut() {
    setSigningOut(true)
    setSignOutError(false)
    try {
      await onSignOut()
    } catch {
      setSignOutError(true)
    } finally {
      setSigningOut(false)
    }
  }

  useEffect(() => {
    if (!hash) {
      window.scrollTo(0, 0)
      return
    }

    const target = document.getElementById(hash.slice(1))
    target?.scrollIntoView()
    target?.focus({ preventScroll: true })
  }, [pathname, hash])

  return (
    <div className="shell">
      <a href="#main-content" className="skip-link">Skip to content</a>
      <aside className="sidebar">
        <Link className="sidebar-brand" to="/"><Brand /></Link>
        <div className="nav-label">Workspace</div>
        <WorkspaceNav items={navigation} />
        <div className="sidebar-account">
          <span className="avatar">{initials(user?.name)}</span>
          <span>
            <strong>{user?.name || 'Staff'}</strong>
            <small>{user?.role || 'Workspace'}</small>
          </span>
        </div>
      </aside>
      <div className="work-area">
        <header className="topbar">
          <button className="icon-button mobile-menu" aria-label="Open navigation" onClick={() => menu.current?.showModal()}>
            <Menu size={22} />
          </button>
          <Link className="mobile-brand" to="/"><Brand /></Link>
          <span className="breadcrumb">Workspace {title && <><span>/</span> {title}</>}</span>
          <div className="topbar-actions">
            <ThemeToggle />
            <Button onClick={handleSignOut} disabled={signingOut}>
              <LogOut size={15} aria-hidden="true" /> {signingOut ? 'Signing out…' : 'Sign out'}
            </Button>
          </div>
        </header>
        <main id="main-content" className="main-content" tabIndex={-1}>
          {signOutError && <p className="form-error" role="alert">Could not sign out. Try again.</p>}
          <ErrorBoundary key={pathname}>
            <Suspense fallback={<PageLoading />}><Outlet /></Suspense>
          </ErrorBoundary>
        </main>
      </div>
      <dialog ref={menu} className="mobile-drawer" aria-label="Workspace navigation">
        <div className="drawer-header">
          <Brand />
          <button className="icon-button" aria-label="Close navigation" onClick={() => menu.current?.close()}>
            <X size={22} />
          </button>
        </div>
        <WorkspaceNav items={navigation} onNavigate={() => menu.current?.close()} />
      </dialog>
    </div>
  )
}
