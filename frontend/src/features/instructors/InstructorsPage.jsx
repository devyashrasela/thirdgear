import { useState } from 'react'
import { Button } from '../../components/Button.jsx'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { SidePanel } from '../../components/SidePanel.jsx'
import { StatusBadge } from '../../components/StatusBadge.jsx'
import { useApi } from '../../components/useAction.jsx'
import { InstructorForm } from './InstructorForm.jsx'

const teaches = { both: 'Car and scooter', car: 'Car', scooter: 'Scooter' }

export default function InstructorsPage() {
  const instructors = useApi(['instructors'], '/instructors')
  const [form, setForm] = useState({ key: 0, id: null, open: false })

  if (instructors.isPending) return <PageLoading />
  if (instructors.isError) {
    return <Feedback title="Couldn’t load instructors" action="Try again" onAction={() => instructors.refetch()}>{instructors.error.message}</Feedback>
  }

  const items = instructors.data.items
  const selectedInstructor = items.find((i) => i.id === form.id)
  const choose = (id) => setForm((current) => ({ key: current.key + 1, id, open: true }))
  const close = () => setForm((current) => ({ ...current, open: false }))

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>Instructors</h1>
          <p>Profiles, vehicle types and working hours. Logins are created under Users &amp; roles.</p>
        </div>
        <Button variant="primary" onClick={() => choose(null)}>Add instructor</Button>
      </div>

      <SidePanel
        open={form.open}
        title={form.id ? `Edit ${selectedInstructor?.name ?? 'instructor'}` : 'Add instructor'}
        subtitle="Instructor profile and working hours"
        closeLabel="Close instructor form"
        onClose={close}
      >
        <InstructorForm
          key={form.key}
          instructor={selectedInstructor}
          onSaved={(id) => setForm((current) => ({ ...current, id }))}
          onClose={() => choose(null)}
        />
      </SidePanel>

      <Panel title="Team" description={`${items.length} instructors`}>
        {!items.length && <Feedback title="No instructors yet">Add the first one with the button above.</Feedback>}
        {items.map((i) => (
          <div className="booking" key={i.id}>
            <div className="booking-head">
              <div>
                <strong>{i.name}</strong>
                <p>{teaches[i.qualification] ?? i.qualification} · {i.gender === 'unspecified' ? 'Gender not specified' : i.gender}</p>
                <p>{(i.shifts ?? []).map(([start, end]) => `${start}–${end}`).join(', ') || 'No working hours set'} IST</p>
                <p><StatusBadge tone={i.user_id ? 'ok' : 'neutral'}>{i.user_id ? 'Has login' : 'No login'}</StatusBadge></p>
              </div>
              <Button aria-label={`Edit ${i.name}`} onClick={() => choose(i.id)}>Edit</Button>
            </div>
          </div>
        ))}
      </Panel>
    </>
  )
}
