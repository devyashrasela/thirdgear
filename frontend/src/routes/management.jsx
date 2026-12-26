import { lazy } from 'react'
import {
  BookOpen,
  LayoutDashboard,
  Receipt,
  ShieldCheck,
  UserPlus,
  Users,
} from 'lucide-react'
import { useAuth } from '../features/auth/authContext.jsx'
import { Feedback } from '../components/Feedback.jsx'

const Dashboard = lazy(() => import('../features/dashboard/Dashboard.jsx'))
const EnquiriesPage = lazy(() => import('../features/enquiries/EnquiriesPage.jsx'))
const EnquiryDetailPage = lazy(() => import('../features/enquiries/EnquiryDetailPage.jsx'))
const LearnersPage = lazy(() => import('../features/learners/LearnersPage.jsx'))
const LearnerDetailPage = lazy(() => import('../features/learners/LearnerDetailPage.jsx'))
const CoursesPage = lazy(() => import('../features/courses/CoursesPage.jsx'))
const UsersPage = lazy(() => import('../features/users/UsersPage.jsx'))
const BillingPage = lazy(() => import('../features/billing/BillingPage.jsx'))
const InvoiceDetailPage = lazy(() => import('../features/billing/InvoiceDetailPage.jsx'))

function OwnerOnly({ children }) {
  const { user } = useAuth()
  if (user?.role !== 'owner') {
    return (
      <Feedback
        title="Owner access required"
        description="Only school owners can manage staff accounts and roles."
        action="Back to overview"
        to="/app"
      />
    )
  }
  return children
}

export const managementRoutes = [
  {
    index: true,
    element: <Dashboard />,
    handle: {
      title: 'Overview',
      navigation: { label: 'Overview', icon: LayoutDashboard },
    },
  },
  {
    path: 'enquiries',
    element: <EnquiriesPage />,
    handle: {
      title: 'Enquiries',
      navigation: { label: 'Enquiries', icon: UserPlus },
    },
  },
  {
    path: 'enquiries/:enquiryId',
    element: <EnquiryDetailPage />,
    handle: {
      title: 'Enquiry details',
    },
  },
  {
    path: 'learners',
    element: <LearnersPage />,
    handle: {
      title: 'Learners',
      navigation: { label: 'Learners', icon: Users },
    },
  },
  {
    path: 'learners/:learnerId',
    element: <LearnerDetailPage />,
    handle: {
      title: 'Learner profile',
    },
  },
  {
    path: 'courses',
    element: <CoursesPage />,
    handle: {
      title: 'Courses',
      navigation: { label: 'Courses', icon: BookOpen },
    },
  },
  {
    path: 'billing',
    element: <BillingPage />,
    handle: {
      title: 'Billing',
      roles: ['owner', 'receptionist'],
      navigation: { label: 'Billing', icon: Receipt },
    },
  },
  {
    path: 'invoices/:invoiceId',
    element: <InvoiceDetailPage />,
    handle: {
      title: 'Invoice',
    },
  },
  {
    path: 'users',
    element: <OwnerOnly><UsersPage /></OwnerOnly>,
    handle: {
      title: 'Users',
      roles: ['owner'],
      navigation: { label: 'Users', icon: ShieldCheck },
    },
  },
]
