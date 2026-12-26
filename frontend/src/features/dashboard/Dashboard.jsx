import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ArrowRight, CalendarDays, CarFront, Clock3, UserPlus } from 'lucide-react'
import { Link } from 'react-router-dom'
import { apiRequest } from '../../api/client.js'
import { Button } from '../../components/Button.jsx'
import { Feedback } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { SidePanel } from '../../components/SidePanel.jsx'
import { StatusBadge } from '../../components/StatusBadge.jsx'
import { formatIstDateTime, formatIstTime } from '../../utils/format.js'
import { useAuth } from '../auth/authContext.jsx'
import { BreakdownAlerts } from './BreakdownAlerts.jsx'
import { DashboardList, Pager } from './DashboardList.jsx'
import { OfficeAlerts } from './OfficeAlerts.jsx'
import { isActive } from '../scheduling/BookingCard.jsx'

const LESSONS_PER_PAGE = 10

function BookingStatus({ status }) {
  const tone = status === 'scheduled' || status === 'complete' ? 'ok' : 'warn'
  const label = status === 'needs_reassignment' ? 'Needs reassignment' : status
  return <StatusBadge tone={tone}>{label}</StatusBadge>
}

function LessonDetails({ lesson, onClose }) {
  return (
    <SidePanel
      open={Boolean(lesson)}
      title={lesson?.learner_name ?? 'Lesson details'}
      subtitle="Booking details"
      closeLabel="Close lesson details"
      onClose={onClose}
    >
      {lesson && (
        <dl>
          <div><dt>Kind</dt><dd>{lesson.kind}</dd></div>
          <div><dt>Start</dt><dd>{formatIstDateTime(lesson.starts_at)}</dd></div>
          <div><dt>End</dt><dd>{formatIstTime(lesson.ends_at)} IST</dd></div>
          <div><dt>Instructor</dt><dd>{lesson.instructor_name || lesson.instructor_id}</dd></div>
          <div><dt>Vehicle</dt><dd>{lesson.vehicle_label || lesson.vehicle_id}</dd></div>
          <div><dt>Status</dt><dd><BookingStatus status={lesson.status} /></dd></div>
        </dl>
      )}
    </SidePanel>
  )
}

export default function Dashboard() {
  const { token, user } = useAuth()
  const canViewEnquiries = ['owner', 'receptionist'].includes(user?.role)
  const [onlyAttention, setOnlyAttention] = useState(false)
  const [page, setPage] = useState(0)
  // A different filter is a different list, so it starts again at the first page.
  const showOnly = (attention) => {
    setOnlyAttention(attention)
    setPage(0)
  }
  const [selectedLesson, setSelectedLesson] = useState(null)

  const scheduleQuery = useQuery({
    queryKey: ['schedule'],
    queryFn: () => apiRequest('/schedule', { token }),
    enabled: Boolean(token),
  })

  const enquiriesQuery = useQuery({
    queryKey: ['enquiries'],
    queryFn: () => apiRequest('/enquiries', { token }),
    enabled: Boolean(token) && canViewEnquiries,
  })

  const expiringLicencesQuery = useQuery({
    queryKey: ['licences', 'expiring'],
    queryFn: () => apiRequest('/licences/expiring', { token }),
    enabled: Boolean(token) && canViewEnquiries,
  })

  if (scheduleQuery.isError) {
    return (
      <Feedback
        title="Couldn’t load the schedule"
        description={scheduleQuery.error.message}
        action="Try again"
        onAction={() => scheduleQuery.refetch()}
      />
    )
  }

  const lessons = scheduleQuery.data?.items ?? []
  const flagged = lessons.filter((lesson) => lesson.status === 'needs_reassignment')
  const openEnquiries = (enquiriesQuery.data?.items ?? []).filter(
    (e) => e.stage !== 'converted' && e.stage !== 'lost',
  )
  const enquiriesLoading = canViewEnquiries && enquiriesQuery.isPending
  const enquiriesEmptyState = enquiriesLoading ? (
    <Feedback title="Loading enquiries…" busy />
  ) : enquiriesQuery.isError ? (
    <Feedback title="Couldn’t load enquiries" action="Try again" onAction={() => enquiriesQuery.refetch()} />
  ) : undefined
  const expiringLicences = expiringLicencesQuery.data?.items ?? []
  const upcoming = lessons.filter((lesson) => isActive(lesson) && new Date(lesson.ends_at) > new Date())
  // Soonest first, so that page 1 is what happens next.
  const visible = [...(onlyAttention ? flagged : upcoming)].sort((a, b) => new Date(a.starts_at) - new Date(b.starts_at))
  const pageCount = Math.ceil(visible.length / LESSONS_PER_PAGE)
  const currentPage = Math.min(page, Math.max(pageCount - 1, 0))
  const pageLessons = visible.slice(currentPage * LESSONS_PER_PAGE, (currentPage + 1) * LESSONS_PER_PAGE)

  const stats = [
    { label: 'Upcoming lessons', value: scheduleQuery.isPending ? '—' : upcoming.length, note: 'Active bookings' },
    { label: 'Needs attention', value: scheduleQuery.isPending ? '—' : flagged.length, note: 'Pending reassignment' },
    { label: 'Open enquiries', value: enquiriesLoading || enquiriesQuery.isError ? '—' : openEnquiries.length, note: 'Follow-up queue' },
    { label: 'Total roster', value: scheduleQuery.isPending ? '—' : lessons.length, note: 'All visible bookings' },
  ]

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>Driving school overview</h1>
          <p>Which lessons need attention today? Live bookings and enquiries in IST.</p>
        </div>
        <div className="dashboard-actions">
          {canViewEnquiries && (
            <Button variant="secondary" to="/app/enquiries">
              <UserPlus size={16} aria-hidden="true" /> Enquiries
            </Button>
          )}
          <Button variant="primary" to="/app#lessons" onClick={() => showOnly(false)}>
            <CalendarDays size={16} aria-hidden="true" /> View lessons
          </Button>
        </div>
      </div>

      <section className="stats" aria-label="Today’s schedule summary">
        {stats.map(({ label, value, note }) => (
          <div className="stat" key={label}>
            <h2>{label}</h2>
            <strong>{value}</strong>
            <p>{note}</p>
          </div>
        ))}
      </section>

      <div className="dashboard-grid">
        <Panel className="dashboard-panel--list" title="Open enquiries" description="Recent leads awaiting trial or conversion" actions={<span className="chart-total"><strong>{enquiriesLoading || enquiriesQuery.isError ? '—' : openEnquiries.length}</strong> open</span>}>
          <DashboardList
            items={openEnquiries}
            emptyMessage="No open enquiries in the queue."
            emptyState={enquiriesEmptyState}
            renderItem={(item) => (
              <div className="attention-row" key={item.id}>
                <div>
                  <strong><Link to={`/app/enquiries/${item.id}`}>{item.name}</Link></strong>
                  <p>{item.course} · {item.stage} · {item.phone}</p>
                </div>
              </div>
            )}
          />
        </Panel>

        <Panel id="attention" className="dashboard-panel--list" title="Needs attention" description="Lessons requiring reassignment" actions={<span className="attention-count">{flagged.length}</span>}>
          <DashboardList
            items={flagged}
            emptyMessage="All scheduled lessons have an assigned vehicle."
            emptyState={scheduleQuery.isPending ? <Feedback title="Loading schedule…" busy /> : undefined}
            footer={flagged.length > 0 && (
              <Link className="attention-action dashboard-list__footer-link" to="/app#lessons" onClick={() => showOnly(true)}>
                View affected lessons <ArrowRight size={15} aria-hidden="true" />
              </Link>
            )}
            renderItem={(lesson) => (
              <div className="attention-row" key={lesson.id}>
                <span className="attention-icon"><CarFront size={18} aria-hidden="true" /></span>
                <div>
                  <strong><Link to="/app/schedule">{lesson.vehicle_label || 'Vehicle'} · reassign</Link></strong>
                  <p>{lesson.learner_name || lesson.learner_id} · {formatIstTime(lesson.starts_at)} IST</p>
                </div>
              </div>
            )}
          />
        </Panel>

      </div>

      <div className="dashboard-grid dashboard-grid--equal">
        {canViewEnquiries && <Panel className="dashboard-panel--list" title="Expiring licences" description="Expired, or expiring within 30 days" actions={<span className="attention-count">{expiringLicencesQuery.isPending || expiringLicencesQuery.isError ? '—' : expiringLicences.length}</span>}>
          <DashboardList
            items={expiringLicencesQuery.isError ? [] : expiringLicences}
            emptyMessage="No learner licences expired or expiring within 30 days."
            emptyState={expiringLicencesQuery.isPending ? (
              <Feedback title="Loading licences…" busy />
            ) : expiringLicencesQuery.isError ? (
              <Feedback title="Couldn’t load licences" action="Try again" onAction={() => expiringLicencesQuery.refetch()} />
            ) : undefined}
            footer={expiringLicences.length > 0 && (
              <Link className="attention-action dashboard-list__footer-link" to="/app/licences">
                View all on Licences <ArrowRight size={15} aria-hidden="true" />
              </Link>
            )}
            renderItem={(item) => (
              <div className="attention-row" key={item.id}>
                <div>
                  <strong><Link to={`/app/learners/${item.learner_id}`}>{item.learner_name}</Link></strong>
                  <p>Expires {item.data?.expires_on} · {item.days_remaining < 0 ? 'expired' : `${item.days_remaining} days left`}</p>
                  {item.no_outreach && <p>No reminder can reach them. Phone {item.learner_phone}.</p>}
                </div>
                <StatusBadge tone={item.days_remaining <= 7 ? 'warn' : 'neutral'}>
                  {item.alert_level}
                </StatusBadge>
              </div>
            )}
          />
        </Panel>}

        <BreakdownAlerts />
      </div>

      {canViewEnquiries && <OfficeAlerts />}

      <section id="lessons" className="schedule" tabIndex={-1} aria-labelledby="lesson-heading">
        <div className="schedule-header">
          <div>
            <h2 id="lesson-heading">Upcoming lessons</h2>
            <p><Clock3 size={14} aria-hidden="true" /> India Standard Time</p>
          </div>
          <div className="filter" role="group" aria-label="Filter lessons">
            <button aria-pressed={!onlyAttention} onClick={() => showOnly(false)}>All lessons</button>
            <button aria-pressed={onlyAttention} onClick={() => showOnly(true)}>Needs attention</button>
          </div>
        </div>
        {scheduleQuery.isPending ? (
          <Feedback title="Loading schedule…" busy />
        ) : visible.length === 0 ? (
          <Feedback title="No lessons to show" description="Booked lessons and trials will appear here." />
        ) : (
          <>
            <table className="lesson-table">
              <thead>
                <tr>
                  <th scope="col">Time</th>
                  <th scope="col">Learner</th>
                  <th scope="col">Instructor</th>
                  <th scope="col">Vehicle</th>
                  <th scope="col">Status</th>
                </tr>
              </thead>
              <tbody>
                {pageLessons.map((lesson) => (
                  <tr key={lesson.id}>
                    <td><time>{formatIstDateTime(lesson.starts_at)}</time></td>
                    <td>
                      <button className="lesson-link" onClick={() => setSelectedLesson(lesson)}>
                        {lesson.learner_name || lesson.learner_id}
                      </button>
                      <small>{lesson.kind}</small>
                    </td>
                    <td>{lesson.instructor_name || lesson.instructor_id}</td>
                    <td>{lesson.vehicle_label || lesson.vehicle_id}</td>
                    <td><BookingStatus status={lesson.status} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="lesson-cards">
              {pageLessons.map((lesson) => (
                <article className="lesson-card" key={lesson.id}>
                  <div className="lesson-card-header">
                    <div>
                      <button className="lesson-link" onClick={() => setSelectedLesson(lesson)}>
                        {lesson.learner_name || lesson.learner_id}
                      </button>
                      <small>{lesson.kind}</small>
                    </div>
                    <time>{formatIstDateTime(lesson.starts_at)}</time>
                  </div>
                  <div className="lesson-card-meta">
                    <span>{lesson.instructor_name || lesson.instructor_id} · {lesson.vehicle_label || lesson.vehicle_id}</span>
                    <BookingStatus status={lesson.status} />
                  </div>
                </article>
              ))}
            </div>
            {pageCount > 1 && (
              <div className="dashboard-list__footer">
                <span className="chart-total">{currentPage * LESSONS_PER_PAGE + 1}–{currentPage * LESSONS_PER_PAGE + pageLessons.length} of {visible.length}</span>
                <Pager page={currentPage} pageCount={pageCount} onChange={setPage} label="Upcoming lessons pages" />
              </div>
            )}
          </>
        )}
      </section>
      <LessonDetails lesson={selectedLesson} onClose={() => setSelectedLesson(null)} />
    </>
  )
}
