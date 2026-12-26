import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { apiRequest } from '../../api/client.js'
import { Button } from '../../components/Button.jsx'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { StatusBadge } from '../../components/StatusBadge.jsx'
import { useAuth } from '../auth/authContext.jsx'

export default function LearnersPage() {
  const { token } = useAuth()
  const queryClient = useQueryClient()
  const [search, setSearch] = useState('')
  const [name, setName] = useState('')
  const [phone, setPhone] = useState('+91')
  const [pickup, setPickup] = useState('')
  const [licenceHolder, setLicenceHolder] = useState(false)
  const [formError, setFormError] = useState('')

  const learnersQuery = useQuery({
    queryKey: ['learners'],
    queryFn: () => apiRequest('/learners', { token }),
    enabled: Boolean(token),
  })

  const createMutation = useMutation({
    mutationFn: (payload) => apiRequest('/learners', { method: 'POST', token, body: payload }),
    onSuccess: () => {
      setName('')
      setPhone('+91')
      setPickup('')
      setLicenceHolder(false)
      setFormError('')
      queryClient.invalidateQueries({ queryKey: ['learners'] })
    },
    onError: (err) => setFormError(err.message || 'Could not create learner.'),
  })

  if (learnersQuery.isPending) return <PageLoading />
  if (learnersQuery.isError) {
    return <Feedback title="Couldn’t load learners" description={learnersQuery.error.message} action="Try again" onAction={() => learnersQuery.refetch()} />
  }

  const allLearners = learnersQuery.data?.items ?? []
  const term = search.trim().toLowerCase()
  const visible = term
    ? allLearners.filter(
        (l) => l.name.toLowerCase().includes(term) || l.phone.toLowerCase().includes(term),
      )
    : allLearners

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>Learners</h1>
          <p>Search learner profiles, pickup details, document checklists, and enrollments.</p>
        </div>
        <label className="search-field">
          <span className="skip-link">Search learners</span>
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Filter by name or phone…"
          />
        </label>
      </div>

      <div className="management-grid">
        <Panel title="Add learner" description="Register a learner profile directly">
          <form
            className="stack-form"
            onSubmit={(e) => {
              e.preventDefault()
              createMutation.mutate({
                name: name.trim(),
                phone: phone.trim(),
                pickup: pickup.trim(),
                licence_holder: licenceHolder,
              })
            }}
          >
            {formError && <p className="form-error" role="alert">{formError}</p>}
            <label className="field">
              <span>Full name</span>
              <input required value={name} onChange={(e) => setName(e.target.value)} placeholder="Aarav Kulkarni" />
            </label>
            <label className="field">
              <span>Phone (E.164)</span>
              <input required value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="+919820011223" />
            </label>
            <label className="field">
              <span>Pickup area</span>
              <input value={pickup} onChange={(e) => setPickup(e.target.value)} placeholder="Kothrud, Pune" />
            </label>
            <label className="checkbox-field">
              <input type="checkbox" checked={licenceHolder} onChange={(e) => setLicenceHolder(e.target.checked)} />
              <span>Existing driving licence holder</span>
            </label>
            <Button type="submit" variant="primary" disabled={createMutation.isPending}>
              {createMutation.isPending ? 'Saving…' : 'Create learner'}
            </Button>
          </form>
        </Panel>

        <Panel title="Learner directory" description={`${visible.length} learners shown`}>
          {visible.length === 0 ? (
            <Feedback title="No matching learners" description="Try clearing the filter or adding a new learner." />
          ) : (
            <table className="lesson-table">
              <thead>
                <tr>
                  <th scope="col">Name</th>
                  <th scope="col">Phone</th>
                  <th scope="col">Pickup</th>
                  <th scope="col">Licence</th>
                </tr>
              </thead>
              <tbody>
                {visible.map((item) => (
                  <tr key={item.id}>
                    <td><Link className="lesson-link" to={`/app/learners/${item.id}`}>{item.name}</Link></td>
                    <td>{item.phone}</td>
                    <td>{item.pickup || '—'}</td>
                    <td>
                      <StatusBadge tone={item.licence_holder ? 'ok' : 'neutral'}>
                        {item.licence_holder ? 'Holder' : 'New'}
                      </StatusBadge>
                    </td>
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
