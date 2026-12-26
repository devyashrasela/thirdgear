import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { apiRequest } from '../../api/client.js'
import { Button } from '../../components/Button.jsx'
import { CalendarField } from '../../components/fields/CalendarField.jsx'
import { PhoneField } from '../../components/fields/PhoneField.jsx'
import { SearchSelect } from '../../components/fields/SearchSelect.jsx'
import { useIntentKey } from '../../components/useIntentKey.js'
import { istDate } from '../../utils/format.js'
import { useAuth } from '../auth/authContext.jsx'
import { ACCEPTED, DOCUMENTS, uploadDocument } from '../documents/upload.js'
import { EMPTY_PREFERENCES, PreferenceFields, preferenceProblem } from '../scheduling/PreferenceFields.jsx'

const EMPTY = {
  name: '', phone: '', courseId: '', source: 'walk-in', pickup: '', preferences: null,
  hasLearnerLicence: false, learnerLicence: '', drivingLicence: false, notes: '', consent: false,
}

const FIELD_MESSAGES = {
  name: 'Enter a full name of up to 250 characters.',
  phone: 'Enter a 10-digit Indian mobile number.',
  course_id: 'Choose which vehicle and course they want.',
  pickup: 'Keep the pickup place to 250 characters or fewer.',
  notes: 'Keep notes to 1,000 characters or fewer.',
  learner_licence_issued_on: 'Choose a valid learner’s licence issue date.',
  consent: 'Confirm that the learner consented to contact.',
  preferences: 'Check the lesson days and times.',
}

function errorText(error) {
  const details = Object.keys(error.fields ?? {})
    .map((path) => FIELD_MESSAGES[path.replace('body.', '')])
    .filter(Boolean)
  return details.join(' ') || error.message || 'Could not save.'
}

// One intake form for enquiries and walk-ins, so details are typed in once.
export function IntakeForm({ courses, submitLabel, onSaved }) {
  const { token } = useAuth()
  const queryClient = useQueryClient()
  const intent = useIntentKey()
  const [form, setForm] = useState(EMPTY)
  const [files, setFiles] = useState({})
  const [formKey, setFormKey] = useState(0)
  const [error, setError] = useState('')
  const set = (field) => (value) => setForm((current) => ({ ...current, [field]: value }))
  const typed = (field) => (e) => set(field)(e.target.value)
  const ticked = (field) => (e) => set(field)(e.target.checked)

  const courseId = form.courseId || courses[0]?.id || ''
  const refresher = courses.find((c) => c.id === courseId)?.name === 'Refresher'

  const save = useMutation({
    mutationFn: async (payload) => {
      const saved = await apiRequest('/enquiries', {
        method: 'POST',
        token,
        headers: { 'Idempotency-Key': intent.keyFor(payload) },
        body: payload,
      })
      // The learner is saved at this point; a failed upload is reported, not rolled back.
      const failed = []
      for (const { id, label } of DOCUMENTS) {
        if (!files[id]) continue
        await uploadDocument(`/learners/${saved.learner_id}`, id, files[id], token).catch(() => failed.push(label))
      }
      return { ...saved, failed }
    },
    onMutate: () => setError(''),
    onSuccess: (saved) => {
      intent.done()
      setForm(EMPTY)
      setFiles({})
      setFormKey((key) => key + 1)
      queryClient.invalidateQueries({ queryKey: ['enquiries'] })
      queryClient.invalidateQueries({ queryKey: ['learners'] })
      if (saved.failed.length) setError(`Saved, but these did not upload: ${saved.failed.join(', ')}. Add them from the learner’s page.`)
      else if (saved.licence_note) setError(`Saved. ${saved.licence_note}`)
      else onSaved?.(saved)
    },
    onError: (err) => setError(errorText(err)),
  })

  function submit(event) {
    event.preventDefault()
    if (!courseId) return setError(FIELD_MESSAGES.course_id)
    if (form.hasLearnerLicence && !form.learnerLicence) return setError('Enter the date the learner’s licence was issued.')
    const found = form.preferences && preferenceProblem(form.preferences)
    if (found) return setError(found)
    save.mutate({
      name: form.name.trim(),
      phone: `+91${form.phone}`,
      course_id: courseId,
      pickup: form.pickup.trim(),
      notes: form.notes.trim(),
      // Left out when untouched, so a returning caller keeps what is on file.
      preferences: form.preferences,
      source: form.source,
      licence_holder: refresher && form.drivingLicence,
      learner_licence_issued_on: form.hasLearnerLicence ? form.learnerLicence : null,
      consent: form.consent,
    })
  }

  return (
    <form className="stack-form" onSubmit={submit} key={formKey}>
      {error && <p className="form-error" role="alert">{error}</p>}
      <label className="field">
        <span>Full name</span>
        <input required maxLength={250} value={form.name} onChange={typed('name')} placeholder="Riya Deshmukh" />
      </label>
      <PhoneField required value={form.phone} onChange={set('phone')} />
      <SearchSelect label="Which vehicle they want to drive (course)" value={courseId} onChange={set('courseId')}>
        {courses.map((c) => <option key={c.id} value={c.id}>{c.name} ({c.vehicle_class})</option>)}
      </SearchSelect>
      <label className="checkbox-field">
        <input type="checkbox" checked={form.hasLearnerLicence} onChange={ticked('hasLearnerLicence')} />
        <span>Existing learner’s licence holder</span>
      </label>
      {form.hasLearnerLicence && (
        <CalendarField label="Learner’s licence issue date" required value={form.learnerLicence} onChange={set('learnerLicence')} max={istDate()} />
      )}
      {refresher && (
        <label className="checkbox-field">
          <input type="checkbox" checked={form.drivingLicence} onChange={ticked('drivingLicence')} />
          <span>Holds a full driving licence (needed for Refresher)</span>
        </label>
      )}
      <label className="field">
        <span>Where to pick them up</span>
        <input maxLength={250} value={form.pickup} onChange={typed('pickup')} placeholder="Kothrud, Pune" />
      </label>
      <PreferenceFields value={form.preferences ?? { ...EMPTY_PREFERENCES, auto_schedule: true }} onChange={set('preferences')} />
      <SearchSelect label="Source" value={form.source} onChange={set('source')}>
        <option value="walk-in">Walk-in</option>
        <option value="phone">Phone</option>
        <option value="whatsapp">WhatsApp</option>
        <option value="web">Web</option>
        <option value="telegram">Telegram</option>
      </SearchSelect>
      {DOCUMENTS.map(({ id, label }) => (
        <label className="field" key={id}>
          <span>{label} (optional now)</span>
          <input type="file" accept={ACCEPTED} onChange={(e) => setFiles((current) => ({ ...current, [id]: e.target.files[0] }))} />
        </label>
      ))}
      <label className="field">
        <span>Notes</span>
        <textarea rows={2} maxLength={1000} value={form.notes} onChange={typed('notes')} />
      </label>
      <label className="checkbox-field">
        <input type="checkbox" required checked={form.consent} onChange={ticked('consent')} />
        <span>Learner consented to contact</span>
      </label>
      <Button type="submit" variant="primary" disabled={save.isPending}>
        {save.isPending ? 'Saving…' : submitLabel}
      </Button>
    </form>
  )
}
