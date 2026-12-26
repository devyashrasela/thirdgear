import { lazy } from 'react'
import { CalendarDays, GraduationCap, Link2, Receipt } from 'lucide-react'
import { Navigate, Outlet, useNavigate, useRoutes } from 'react-router-dom'
import { Feedback } from '../components/Feedback.jsx'
import { useAuth } from '../features/auth/authContext.jsx'
import LoginPage from '../features/auth/LoginPage.jsx'
import { AppLayout } from '../layout/AppLayout.jsx'
import { managementRoutes } from './management.jsx'
import { operationsRoutes } from './operations.jsx'

const LearnerAccountPage = lazy(() => import('../features/account/LearnerAccountPage.jsx'))
const LearnerBillingPage = lazy(() => import('../features/billing/LearnerBillingPage.jsx'))
const LearnerLessonsPage = lazy(() => import('../features/scheduling/LearnerLessonsPage.jsx'))
const PracticePage = lazy(() => import('../features/quizzes/PracticePage.jsx'))
const FamilyProgressPage = lazy(() => import('../features/family/FamilyProgressPage.jsx'))

const workspaceRoutes = [...managementRoutes, ...operationsRoutes]
const learnerRoutes = [
  { index: true, element: <Navigate to="/me/lessons" replace /> },
  {
    path: 'lessons',
    element: <LearnerLessonsPage />,
    handle: { title: 'Lessons', navigation: { label: 'My lessons', icon: CalendarDays } },
  },
  {
    path: 'practice',
    element: <PracticePage />,
    handle: { title: 'Practice and test', navigation: { label: 'Practice & test', icon: GraduationCap } },
  },
  {
    path: 'account',
    element: <LearnerAccountPage />,
    handle: { title: 'Account', navigation: { label: 'Account & linking', icon: Link2 } },
  },
  {
    path: 'billing',
    element: <LearnerBillingPage />,
    handle: { title: 'Billing', navigation: { label: 'My billing', icon: Receipt } },
  },
]

export function RequireRole({ user, roles, children }) {
  if (!user) return <Navigate to="/login" replace />
  if (roles && !roles.includes(user.role)) return <Navigate to="/forbidden" replace />
  return children ?? <Outlet />
}

export function AppRoutes() {
  const { user, logout, restoringSession, sessionRestoreFailed, retryRestore } = useAuth()
  const navigate = useNavigate()

  async function handleSignOut() {
    await logout()
    navigate('/login', { replace: true })
  }

  const home = user
    ? user.role === 'learner'
      ? '/me/lessons'
      : user.role === 'parent'
        ? `/family/${user.learner_id}`
        : '/app'
    : '/login'

  const routes = useRoutes([
    { path: '/', element: <Navigate to={home} replace /> },
    { path: '/login', element: <LoginPage /> },
    {
      path: '/forbidden',
      element: (
        <main className="entry">
          <Feedback title="Access denied" description="Your account does not have permission for this screen." action="Back to workspace" to={home} />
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
    {
      path: '/me',
      element: (
        <RequireRole user={user} roles={['learner']}>
          <AppLayout routes={learnerRoutes} user={user} basePath="/me" onSignOut={handleSignOut} />
        </RequireRole>
      ),
      children: [
        ...learnerRoutes,
        { path: '*', element: <Feedback title="Page not found" action="Back to account" to="/me/account" /> },
      ],
    },
    {
      path: '/family/:learnerId',
      element: (
        <RequireRole user={user} roles={['parent', 'owner', 'receptionist']}>
          <AppLayout routes={[{ path: ':learnerId', element: <FamilyProgressPage />, handle: { title: 'Family progress' } }]} user={user} basePath="/family" onSignOut={handleSignOut} />
        </RequireRole>
      ),
      children: [{ index: true, element: <FamilyProgressPage /> }],
    },
    { path: '*', element: <main className="entry"><Feedback title="Page not found" action="Back to home" to="/" /></main> },
  ])

  if (restoringSession) {
    return <main className="entry"><Feedback title="Checking your session…" busy /></main>
  }

  if (sessionRestoreFailed) {
    return <main className="entry"><Feedback title="Couldn’t check your session" action="Try again" onAction={retryRestore}>Check your connection and try again.</Feedback></main>
  }

  return routes
}
