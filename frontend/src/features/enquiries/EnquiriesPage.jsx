import { CalendarField } from '../../components/fields/CalendarField.jsx'
import { SearchSelect } from '../../components/fields/SearchSelect.jsx'
import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { apiRequest } from '../../api/client.js'
import { Button } from '../../components/Button.jsx'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { StatusBadge } from '../../components/StatusBadge.jsx'
import { formatIstDate, istDate } from '../../utils/format.js'
import { useAuth } from '../auth/authContext.jsx'
import './enquiries.css'

const STAGE_TONE = {
  new: 'neutral',
  contacted: 'neutral',
  trial: 'warn',
  converted: 'ok',
  lost: 'warn',
}

const PHONE_ERROR = 'Enter a 10-digit phone number'
const PHONE_INACTIVITY_MS = 2000

const FIELD_MESSAGES = {
  name: 'Enter a full name of up to 250 characters.',
  phone: PHONE_ERROR,
  course_id: 'Choose a valid course.',
  pickup: 'Keep pickup details to 250 characters or fewer.',
  notes: 'Keep notes to 1,000 characters or fewer.',
  source: 'Choose a valid enquiry source.',
  learner_licence_issued_on: 'Choose a valid learner’s licence issue date.',
  licence_holder: 'Confirm whether the learner holds an existing driving licence.',
  consent: 'Confirm that the learner consented to contact.',
}

function parseIndianMobile(raw) {
  const compact = raw.replace(/[\s().-]/g, '')
  if (compact.startsWith('+')) {
    if (!compact.startsWith('+91')) return { status: 'invalid_country' }
    const digits = compact.slice(3)
    if (!/^\d*$/.test(digits)) return { status: 'invalid_chars' }
    if (digits.length > 10) return { status: 'too_long' }
    return { status: 'ok', digits }
  }
  if (!/^\d*$/.test(compact)) return { status: 'invalid_chars' }
  if (compact.length > 10) return { status: 'too_long' }
  return { status: 'ok', digits: compact }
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
  const [phoneError, setPhoneError] = useState('')
  const [phoneNotice, setPhoneNotice] = useState('')
  const [formError, setFormError] = useState('')
  const phoneTimerRef = useRef(null)
  const phoneInputRef = useRef(null)

  useEffect(() => () => clearTimeout(phoneTimerRef.current), [])

  function clearPhoneTimer() {
    if (phoneTimerRef.current !== null) {
      clearTimeout(phoneTimerRef.current)
      phoneTimerRef.current = null
    }
  }

  function applyPhoneDigits(digits) {
    setPhone(digits)
    setPhoneError('')
    setPhoneNotice('')
    clearPhoneTimer()
    if (digits.length === 10 || digits.length === 0) return
    phoneTimerRef.current = window.setTimeout(() => {
      phoneTimerRef.current = null
      setPhoneError(PHONE_ERROR)
    }, PHONE_INACTIVITY_MS)
  }

  function handlePhoneChange(event) {
    const parsed = parseIndianMobile(event.target.value)
    if (parsed.status === 'ok') {
      applyPhoneDigits(parsed.digits)
      return
    }
    if (parsed.status === 'too_long') {
      clearPhoneTimer()
      setPhoneNotice(`Number has more than 10 digits. ${PHONE_ERROR}`)
    }
  }

  function handlePhonePaste(event) {
    const pasted = event.clipboardData?.getData('text') ?? ''
    const start = event.currentTarget.selectionStart ?? phone.length
    const end = event.currentTarget.selectionEnd ?? phone.length
    const combined = phone.slice(0, start) + pasted + phone.slice(end)
    const parsed = parseIndianMobile(combined)

    event.preventDefault()
    if (parsed.status === 'too_long') {
      clearPhoneTimer()
      setPhoneNotice(`Pasted number has more than 10 digits. ${PHONE_ERROR}`)
      return
    }
    if (parsed.status === 'invalid_country') {
      clearPhoneTimer()
      setPhoneNotice(`Only +91 numbers are supported. ${PHONE_ERROR}`)
      return
    }
    if (parsed.status !== 'ok') {
      clearPhoneTimer()
      setPhoneNotice(PHONE_ERROR)
      return
    }
    applyPhoneDigits(parsed.digits)
  }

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
      clearPhoneTimer()
      setName('')
      setPhone('')
      setPhoneError('')
      setPhoneNotice('')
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
    clearPhoneTimer()
    setPhoneNotice('')
    const fullName = name.trim()
    if (!fullName) {
      setFormError(FIELD_MESSAGES.name)
      return
    }
    if (!/^\d{10}$/.test(phone)) {
      setPhoneError(PHONE_ERROR)
      phoneInputRef.current?.focus()
      return
    }
    if (!selectedCourse) {
      setFormError('Select a course first.')
      return
    }
    setPhoneError('')
    setFormError('')
    createMutation.mutate({
      name: fullName,
      phone: `+91${phone}`,
      course_id: selectedCourse,
      pickup: pickup.trim(),
      notes: notes.trim(),
      source,
      licence_holder: licenceHolder,
      learner_licence_issued_on: learnerLicence || null,
      consent,
    })
  }

  const phoneFeedback = phoneNotice || phoneError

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
            <div className="field phone-field">
              <label id="enquiry-phone-label" htmlFor="enquiry-phone">Phone</label>
              <div className="phone-input-group" data-invalid={Boolean(phoneError)}>
                <span id="enquiry-phone-prefix" className="phone-prefix">+91</span>
                <input
                  ref={phoneInputRef}
                  id="enquiry-phone"
                  type="tel"
                  inputMode="numeric"
                  autoComplete="tel-national"
                  maxLength={10}
                  aria-required="true"
                  aria-labelledby="enquiry-phone-label enquiry-phone-prefix"
                  aria-invalid={Boolean(phoneError)}
                  aria-describedby={phoneFeedback ? 'enquiry-phone-error' : undefined}
                  value={phone}
                  onChange={handlePhoneChange}
                  onPaste={handlePhonePaste}
                  placeholder="9820055443"
                />
              </div>
              {phoneFeedback && (
                <p
                  id="enquiry-phone-error"
                  className={phoneError ? 'phone-error' : 'phone-notice'}
                  role={phoneError ? 'alert' : 'status'}
                >
                  {phoneFeedback}
                </p>
              )}
            </div>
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
