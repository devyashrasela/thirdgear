import { CalendarField } from '../../components/fields/CalendarField.jsx'
import { SearchSelect } from '../../components/fields/SearchSelect.jsx'
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { apiRequest } from '../../api/client.js'
import { Button } from '../../components/Button.jsx'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { StatusBadge } from '../../components/StatusBadge.jsx'
import { formatIstDate, istDate } from '../../utils/format.js'
import { useAuth } from '../auth/authContext.jsx'

const STAGE_TONE = {
  new: 'neutral',
  contacted: 'neutral',
  trial: 'warn',
  converted: 'ok',
  lost: 'warn',
}

const FIELD_MESSAGES = {
  name: 'Enter a full name of up to 250 characters.',
  phone: 'Enter a 10-digit Indian number or include the international country code.',
  course_id: 'Choose a valid course.',
  pickup: 'Keep pickup details to 250 characters or fewer.',
  notes: 'Keep notes to 1,000 characters or fewer.',
  source: 'Choose a valid enquiry source.',
  learner_licence_issued_on: 'Choose a valid learner’s licence issue date.',
  licence_holder: 'Confirm whether the learner holds an existing driving licence.',
  consent: 'Confirm that the learner consented to contact.',
}

function normalizeEnquiryPhone(input) {
  const compact = input.replace(/[\s().-]/g, '')
  return /^\d{10}$/.test(compact) ? `+91${compact}` : compact
}

function enquiryError(error) {
  const details = Object.entries(error.fields ?? {})
    .filter(([path]) => path.startsWith('body.'))
    .map(([path, messages]) => {
      const field = path.slice(5)
      return FIELD_MESSAGES[field] ?? `${field.replaceAll('_', ' ')} — ${[].concat(messages).join(' ')}`
    })
  return details.join(' ') || error.message || 'Could not create enquiry.'
}

export default function EnquiriesPage() {
  const { token } = useAuth()
  const queryClient = useQueryClient()
  const [name, setName] = useState('')
  const [phone, setPhone] = useState('')
  const [courseId, setCourseId] = useState('')
  const [pickup, setPickup] = useState('')
  const [notes, setNotes] = useState('')
  const [source, setSource] = useState('walk-in')
  const [licenceHolder, setLicenceHolder] = useState(false)
  const [learnerLicence, setLearnerLicence] = useState('')
  const [consent, setConsent] = useState(true)
  const [formError, setFormError] = useState('')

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

  const createMutation = useMutation({
    mutationFn: (payload) =>
      apiRequest('/enquiries', {
        method: 'POST',
        token,
        headers: { 'Idempotency-Key': crypto.randomUUID() },
        body: payload,
      }),
    onSuccess: () => {
      setName('')
      setPhone('')
      setPickup('')
      setNotes('')
      setLearnerLicence('')
      setLicenceHolder(false)
      setFormError('')
      queryClient.invalidateQueries({ queryKey: ['enquiries'] })
    },
    onError: (err) => setFormError(enquiryError(err)),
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
  const selectedCourse = courseId || courses[0]?.id || ''

  function selectLicenceDate(date) {
    setLearnerLicence(date)
    if (date) setLicenceHolder(true)
  }

  function handleSubmit(event) {
    event.preventDefault()
    const fullName = name.trim()
    const contactPhone = normalizeEnquiryPhone(phone)
    if (!fullName) {
      setFormError(FIELD_MESSAGES.name)
      return
    }
    if (!/^\+[1-9][0-9]{7,14}$/.test(contactPhone)) {
      setFormError(FIELD_MESSAGES.phone)
      return
    }
    if (!selectedCourse) {
      setFormError('Select a course first.')
      return
    }
    setFormError('')
    createMutation.mutate({
      name: fullName,
      phone: contactPhone,
      course_id: selectedCourse,
      pickup: pickup.trim(),
      notes: notes.trim(),
      source,
      licence_holder: licenceHolder,
      learner_licence_issued_on: learnerLicence || null,
      consent,
    })
  }

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>Enquiries</h1>
          <p>Capture walk-in, phone, and WhatsApp leads and move them to trial or enrollment.</p>
        </div>
      </div>

      <div className="management-grid">
        <Panel title="New enquiry" description="Consent is required before saving a lead">
          <form className="stack-form" onSubmit={handleSubmit}>
            {formError && <p className="form-error" role="alert">{formError}</p>}
            <label className="field">
              <span>Full name</span>
              <input required maxLength={250} value={name} onChange={(e) => setName(e.target.value)} placeholder="Riya Deshmukh" />
            </label>
            <label className="field">
              <span>Phone</span>
              <input type="tel" autoComplete="tel" required value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="98200 55443 or +91 98200 55443" />
            </label>
            <SearchSelect label="Course and vehicle they want to drive" value={selectedCourse} onChange={setCourseId}>
              {courses.map((c) => (
                <option key={c.id} value={c.id}>{c.name} ({c.vehicle_class})</option>
              ))}
            </SearchSelect>
            <SearchSelect label="Source" value={source} onChange={setSource}>
              <option value="walk-in">Walk-in</option>
              <option value="phone">Phone</option>
              <option value="whatsapp">WhatsApp</option>
              <option value="web">Web</option>
            </SearchSelect>
            <label className="field">
              <span>Where to pick them up</span>
              <input maxLength={250} value={pickup} onChange={(e) => setPickup(e.target.value)} placeholder="Kothrud, Pune" />
            </label>
            <CalendarField label="Already has a learner's licence? Issue date (optional)" value={learnerLicence} onChange={selectLicenceDate} max={istDate()} />
            <label className="field">
              <span>Notes</span>
              <textarea rows={2} maxLength={1000} value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Preferred batch or questions" />
            </label>
            <label className="checkbox-field">
              <input type="checkbox" checked={licenceHolder} onChange={(e) => setLicenceHolder(e.target.checked)} />
              <span>Holds an existing driving licence</span>
            </label>
            <label className="checkbox-field">
              <input type="checkbox" required checked={consent} onChange={(e) => setConsent(e.target.checked)} />
              <span>Learner consented to contact</span>
            </label>
            <Button type="submit" variant="primary" disabled={createMutation.isPending}>
              {createMutation.isPending ? 'Saving…' : 'Create enquiry'}
            </Button>
          </form>
        </Panel>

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
      </div>
    </>
  )
}
