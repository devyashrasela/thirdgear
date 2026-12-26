import { lazy } from 'react'
import { CalendarDays, CarFront, IdCard, UserRound } from 'lucide-react'

const InstructorsPage = lazy(() => import('../features/instructors/InstructorsPage.jsx'))

const SchedulePage = lazy(() => import('../features/scheduling/SchedulePage.jsx'))
const FleetPage = lazy(() => import('../features/fleet/FleetPage.jsx'))
const LicencesPage = lazy(() => import('../features/licences/LicencesPage.jsx'))

export const operationsRoutes = [
  {
    path: 'schedule',
    element: <SchedulePage />,
    handle: { title: 'Schedule', navigation: { label: 'Schedule', icon: CalendarDays } },
  },
  {
    path: 'instructors',
    element: <InstructorsPage />,
    handle: { title: 'Instructors', roles: ['owner', 'receptionist'], navigation: { label: 'Instructors', icon: UserRound } },
  },
  {
    path: 'fleet',
    element: <FleetPage />,
    handle: { title: 'Vehicles', navigation: { label: 'Vehicles', icon: CarFront } },
  },
  {
    path: 'licences',
    element: <LicencesPage />,
    handle: { title: 'Licences', roles: ['owner', 'receptionist'], navigation: { label: 'Licences & tests', icon: IdCard } },
  },
]
