import {
  BarChart3,
  BookOpen,
  IndianRupee,
  LayoutDashboard,
  Receipt,
  ShieldCheck,
  UserPlus,
  Users,
} from 'lucide-react'
import { useAuth } from '../features/auth/authContext.jsx'
import { Feedback } from '../components/Feedback.jsx'
import { lazyPage } from '../utils/lazyPage.js'

const Dashboard = lazyPage(() => import('../features/dashboard/Dashboard.jsx'))
const EnquiriesPage = lazyPage(() => import('../features/enquiries/EnquiriesPage.jsx'))
const EnquiryDetailPage = lazyPage(() => import('../features/enquiries/EnquiryDetailPage.jsx'))
const LearnersPage = lazyPage(() => import('../features/learners/LearnersPage.jsx'))
const LearnerDetailPage = lazyPage(() => import('../features/learners/LearnerDetailPage.jsx'))
const CoursesPage = lazyPage(() => import('../features/courses/CoursesPage.jsx'))
const UsersPage = lazyPage(() => import('../features/users/UsersPage.jsx'))
const BillingPage = lazyPage(() => import('../features/billing/BillingPage.jsx'))
const InvoiceDetailPage = lazyPage(() => import('../features/billing/InvoiceDetailPage.jsx'))
const ReportsPage = lazyPage(() => import('../features/reports/ReportsPage.jsx'))
const DebtorsPage = lazyPage(() => import('../features/reports/DebtorsPage.jsx'))
const SignedFormPage = lazyPage(() => import('../features/enrollment/SignedFormPage.jsx'))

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
      roles: ['owner', 'receptionist'],
      navigation: { label: 'Enquiries', icon: UserPlus },
    },
  },
  {
    path: 'enquiries/:enquiryId',
    roles: ['owner', 'receptionist'],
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
      roles: ['owner', 'receptionist', 'instructor'],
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
    path: 'forms/:enrollmentId',
    element: <SignedFormPage />,
    handle: {
      title: 'Enrolment form',
      roles: ['owner', 'receptionist'],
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
      roles: ['owner', 'receptionist'],
    },
  },
  {
    path: 'dues',
    element: <DebtorsPage />,
    handle: {
      title: 'Dues',
      roles: ['owner', 'receptionist'],
      navigation: { label: 'Dues', icon: IndianRupee },
    },
  },
  {
    path: 'reports',
    element: <OwnerOnly><ReportsPage /></OwnerOnly>,
    handle: {
      title: 'Reports',
      roles: ['owner'],
      navigation: { label: 'Reports', icon: BarChart3 },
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
