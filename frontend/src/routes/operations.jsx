import { lazy } from 'react'
import { CalendarDays, CarFront, IdCard } from 'lucide-react'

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
