import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { apiRequest } from '../../api/client.js'
import { Button } from '../../components/Button.jsx'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { SidePanel } from '../../components/SidePanel.jsx'
import { StatusBadge } from '../../components/StatusBadge.jsx'
import { formatIstDate } from '../../utils/format.js'
import { useAuth } from '../auth/authContext.jsx'
import { IntakeForm } from './IntakeForm.jsx'

const STAGE_TONE = {
  new: 'neutral',
  contacted: 'neutral',
  trial: 'warn',
  converted: 'ok',
  lost: 'warn',
}

export default function EnquiriesPage() {
  const { token } = useAuth()
  const [newEnquiryOpen, setNewEnquiryOpen] = useState(false)
  const enquiriesQuery = useQuery({
    queryKey: ['enquiries'],
    queryFn: () => apiRequest('/enquiries', { token }),
    enabled: Boolean(token),
  })

  const coursesQuery = useQuery({
    queryKey: ['courses'],
    queryFn: () => apiRequest('/courses', { token }),
    enabled: Boolean(token),
  })

  if (enquiriesQuery.isPending || coursesQuery.isPending) return <PageLoading />
  if (enquiriesQuery.isError) {
    return <Feedback title="Couldn’t load enquiries" description={enquiriesQuery.error.message} action="Try again" onAction={() => enquiriesQuery.refetch()} />
  }
  if (coursesQuery.isError) {
    return <Feedback title="Couldn’t load courses" action="Try again" onAction={() => coursesQuery.refetch()}>{coursesQuery.error.message}</Feedback>
  }

  const enquiries = enquiriesQuery.data?.items ?? []
  const courses = coursesQuery.data?.items ?? []
  return (
    <>
      <div className="page-heading">
        <div>
          <h1>Enquiries</h1>
          <p>Capture walk-in, phone, and WhatsApp leads and move them to trial or enrollment.</p>
        </div>
        <Button variant="primary" onClick={() => setNewEnquiryOpen(true)}>New enquiry</Button>
      </div>

      <Panel title="Enquiry queue" description={`${enquiries.length} total leads`}>
        {enquiries.length === 0 ? (
          <Feedback title="No enquiries yet" description="Create a new enquiry to begin the intake queue." />
        ) : (
          <table className="lesson-table">
            <thead>
              <tr>
                <th scope="col">Learner</th>
                <th scope="col">Course</th>
                <th scope="col">Source</th>
                <th scope="col">Follow-up</th>
                <th scope="col">Stage</th>
              </tr>
            </thead>
            <tbody>
              {enquiries.map((item) => (
                <tr key={item.id}>
                  <td>
                    <Link className="lesson-link" to={`/app/enquiries/${item.id}`}>{item.name}</Link>
                    <small>{item.phone}</small>
                  </td>
                  <td>{item.course}</td>
                  <td>{item.source}</td>
                  <td>{formatIstDate(item.follow_up)}</td>
                  <td><StatusBadge tone={STAGE_TONE[item.stage] ?? 'neutral'}>{item.stage}</StatusBadge></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>

      <SidePanel
        open={newEnquiryOpen}
        title="New enquiry"
        subtitle="Consent is required before saving a lead"
        closeLabel="Close new enquiry"
        onClose={() => setNewEnquiryOpen(false)}
      >
        <IntakeForm
          courses={courses}
          submitLabel="Create enquiry"
          onSaved={() => setNewEnquiryOpen(false)}
        />
      </SidePanel>
    </>
  )
}
