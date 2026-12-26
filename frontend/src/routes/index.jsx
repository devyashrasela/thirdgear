import { CalendarDays, GraduationCap, LayoutDashboard, Link2, Receipt } from 'lucide-react'
import { Navigate, Outlet, useNavigate, useRoutes } from 'react-router-dom'
import { Feedback } from '../components/Feedback.jsx'
import { useAuth } from '../features/auth/authContext.jsx'
import LoginPage from '../features/auth/LoginPage.jsx'
import { AppLayout } from '../layout/AppLayout.jsx'
import { managementRoutes } from './management.jsx'
import { operationsRoutes } from './operations.jsx'
import { lazyPage } from '../utils/lazyPage.js'

const LearnerDashboard = lazyPage(() => import('../features/dashboard/LearnerDashboard.jsx'))
const LearnerAccountPage = lazyPage(() => import('../features/account/LearnerAccountPage.jsx'))
const LearnerBillingPage = lazyPage(() => import('../features/billing/LearnerBillingPage.jsx'))
const LearnerLessonsPage = lazyPage(() => import('../features/scheduling/LearnerLessonsPage.jsx'))
const InvoiceDetailPage = lazyPage(() => import('../features/billing/InvoiceDetailPage.jsx'))
const PracticePage = lazyPage(() => import('../features/quizzes/PracticePage.jsx'))
const FamilyProgressPage = lazyPage(() => import('../features/family/FamilyProgressPage.jsx'))
const SignedFormPage = lazyPage(() => import('../features/enrollment/SignedFormPage.jsx'))
const SignLinkPage = lazyPage(() => import('../features/enrollment/SignLinkPage.jsx'))

const workspaceRoutes = [...managementRoutes, ...operationsRoutes]
const learnerRoutes = [
  {
    index: true,
    element: <LearnerDashboard />,
    handle: { title: 'Dashboard', navigation: { label: 'Dashboard', icon: LayoutDashboard } },
  },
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
    path: 'forms/:enrollmentId',
    element: <SignedFormPage />,
    handle: { title: 'Enrolment form' },
  },
  {
    path: 'billing',
    element: <LearnerBillingPage />,
    handle: { title: 'Billing', navigation: { label: 'My billing', icon: Receipt } },
  },
  {
    path: 'invoices/:invoiceId',
    element: <InvoiceDetailPage />,
    handle: { title: 'Invoice' },
  },
]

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

  const home = user
    ? user.role === 'learner'
      ? '/me'
      : user.role === 'parent'
        ? `/family/${user.learner_id ?? 'none'}`
        : '/app'
    : '/login'

  return useRoutes([
    { path: '/', element: <Navigate to={home} replace /> },
    { path: '/login', element: <LoginPage /> },
    { path: '/sign', element: <SignLinkPage /> },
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
}
