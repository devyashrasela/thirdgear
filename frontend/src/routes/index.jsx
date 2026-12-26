import { Navigate, Outlet, useNavigate, useRoutes } from 'react-router-dom'
import { Feedback } from '../components/Feedback.jsx'
import { useAuth } from '../features/auth/authContext.jsx'
import LoginPage from '../features/auth/LoginPage.jsx'
import { AppLayout } from '../layout/AppLayout.jsx'
import { managementRoutes } from './management.jsx'
import { operationsRoutes } from './operations.jsx'

const workspaceRoutes = [...managementRoutes, ...operationsRoutes]

export function RequireRole({ user, roles, children }) {
  if (!user) return <Navigate to="/login" replace />
  if (roles && !roles.includes(user.role)) return <Navigate to="/forbidden" replace />
  return children ?? <Outlet />
}

export function AppRoutes() {
  const { user, logout } = useAuth()
  const navigate = useNavigate()

  async function handleSignOut() {
    await logout()
    navigate('/login', { replace: true })
  }

  return useRoutes([
    { path: '/', element: <Navigate to={user ? '/app' : '/login'} replace /> },
    { path: '/login', element: <LoginPage /> },
    {
      path: '/forbidden',
      element: (
        <main className="entry">
          <Feedback title="Access denied" description="Your account does not have permission for this screen." action="Back to workspace" to="/app" />
        </main>
      ),
    },
    {
      path: '/app',
      element: (
        <RequireRole user={user} roles={['owner', 'receptionist', 'instructor']}>
          <AppLayout routes={workspaceRoutes} user={user} onSignOut={handleSignOut} />
        </RequireRole>
      ),
      children: [
        ...workspaceRoutes,
        { path: '*', element: <Feedback title="Page not found" action="Back to overview" to="/app" /> },
      ],
    },
    { path: '*', element: <main className="entry"><Feedback title="Page not found" action="Back to home" to="/" /></main> },
  ])
}
