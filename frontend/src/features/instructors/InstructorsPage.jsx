import { useState } from 'react'
import { Button } from '../../components/Button.jsx'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { StatusBadge } from '../../components/StatusBadge.jsx'
import { useApi } from '../../components/useAction.jsx'
import { InstructorForm } from './InstructorForm.jsx'

const teaches = { both: 'Car and scooter', car: 'Car', scooter: 'Scooter' }

export default function InstructorsPage() {
  const instructors = useApi(['instructors'], '/instructors')
  // `key` changes only on an explicit choice, so saving a new profile keeps the form and its message.
  const [form, setForm] = useState({ key: 0, id: null })

  if (instructors.isPending) return <PageLoading />
  if (instructors.isError) {
    return <Feedback title="Couldn’t load instructors" action="Try again" onAction={() => instructors.refetch()}>{instructors.error.message}</Feedback>
  }

  const items = instructors.data.items
  const choose = (id) => setForm((current) => ({ key: current.key + 1, id }))

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>Instructors</h1>
          <p>Profiles, vehicle types and working hours. Logins are created under Users &amp; roles.</p>
        </div>
      </div>

      <div className="management-grid">
        <InstructorForm
          key={form.key}
          instructor={items.find((i) => i.id === form.id)}
          onSaved={(id) => setForm((current) => ({ ...current, id }))}
          onClose={() => choose(null)}
        />
        <Panel title="Team" description={`${items.length} instructors`}>
          {!items.length && <Feedback title="No instructors yet">Add the first one with the form.</Feedback>}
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
      </div>
    </>
  )
}
