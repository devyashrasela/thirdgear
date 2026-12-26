import { SearchSelect } from '../../components/fields/SearchSelect.jsx'
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiRequest } from '../../api/client.js'
import { Button } from '../../components/Button.jsx'
import { Feedback, PageLoading } from '../../components/Feedback.jsx'
import { Panel } from '../../components/Panel.jsx'
import { SidePanel } from '../../components/SidePanel.jsx'
import { StatusBadge } from '../../components/StatusBadge.jsx'
import { useAuth } from '../auth/authContext.jsx'

export default function UsersPage() {
  const { token } = useAuth()
  const queryClient = useQueryClient()
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [role, setRole] = useState('receptionist')
  const [learnerId, setLearnerId] = useState('')
  const [instructorId, setInstructorId] = useState('')
  const [formError, setFormError] = useState('')
  const [provisionOpen, setProvisionOpen] = useState(false)

  const usersQuery = useQuery({
    queryKey: ['users'],
    queryFn: () => apiRequest('/users', { token }),
    enabled: Boolean(token),
  })

  const learnersQuery = useQuery({
    queryKey: ['learners'],
    queryFn: () => apiRequest('/learners', { token }),
    enabled: Boolean(token),
  })

  const instructorsQuery = useQuery({
    queryKey: ['instructors'],
    queryFn: () => apiRequest('/instructors', { token }),
    enabled: Boolean(token),
  })

  const createMutation = useMutation({
    mutationFn: (payload) => apiRequest('/users', { method: 'POST', token, body: payload }),
    onSuccess: () => {
      setName('')
      setEmail('')
      setPassword('')
      setLearnerId('')
      setInstructorId('')
      queryClient.invalidateQueries({ queryKey: ['instructors'] })
      setFormError('')
      queryClient.invalidateQueries({ queryKey: ['users'] })
    },
    onError: (err) => setFormError(err.message || 'Could not provision user.'),
  })

  const toggleMutation = useMutation({
    mutationFn: ({ id, active }) =>
      apiRequest(`/users/${id}`, { method: 'PATCH', token, body: { active } }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['users'] }),
  })

  if (usersQuery.isPending) return <PageLoading />
  if (usersQuery.isError) {
    return <Feedback title="Couldn’t load users" description={usersQuery.error.message} action="Try again" onAction={() => usersQuery.refetch()} />
  }

  const users = usersQuery.data?.items ?? []
  const activeOwnerCount = users.filter((item) => item.active && item.role === 'owner').length
  const learners = learnersQuery.data?.items ?? []
  const needsLearner = role === 'learner' || role === 'parent'
  const unlinkedInstructors = (instructorsQuery.data?.items ?? []).filter((i) => !i.user_id)

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>Users & roles</h1>
          <p>Provision staff, instructor, learner, and parent accounts (Owner only).</p>
        </div>
        <Button variant="primary" onClick={() => setProvisionOpen(true)}>Provision account</Button>
      </div>

      <div className="management-grid">
        <Panel title="Provision account" description="Passwords must be at least 10 characters">
          <form
            className="stack-form"
            onSubmit={(e) => {
              e.preventDefault()
              createMutation.mutate({
                name: name.trim(),
                email: email.trim(),
                password,
                role,
                learner_id: needsLearner ? learnerId || learners[0]?.id || null : null,
                instructor_id: role === 'instructor' ? instructorId || null : null,
              })
            }}
          >
            {formError && <p className="form-error" role="alert">{formError}</p>}
            <label className="field">
              <span>Full name</span>
              <input required value={name} onChange={(e) => setName(e.target.value)} placeholder="Priya Nair" />
            </label>
            <label className="field">
              <span>Email</span>
              <input required type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="desk@firstgear.in" />
            </label>
            <label className="field">
              <span>Temporary password</span>
              <input required type="password" minLength={10} value={password} onChange={(e) => setPassword(e.target.value)} />
            </label>
            <SearchSelect label="Role" value={role} onChange={setRole}>
              <option value="receptionist">Receptionist</option>
              <option value="instructor">Instructor</option>
              <option value="owner">Owner</option>
              <option value="learner">Learner</option>
              <option value="parent">Parent</option>
            </SearchSelect>
            {needsLearner && (
              <SearchSelect label="Linked learner" required value={learnerId || learners[0]?.id || ''} onChange={setLearnerId}>
                {learners.map((l) => (
                  <option key={l.id} value={l.id}>{l.name} ({l.phone})</option>
                ))}
              </SearchSelect>
            )}
            {role === 'instructor' && (
              <SearchSelect label="Instructor profile" required value={instructorId} onChange={setInstructorId}>
                <option value="">
                  {instructorsQuery.isPending
                    ? 'Loading…'
                    : unlinkedInstructors.length
                      ? 'Choose a profile'
                      : 'No profile without a login'}
                </option>
                {unlinkedInstructors.map((i) => (
                  <option key={i.id} value={i.id}>{i.name}</option>
                ))}
              </SearchSelect>
            )}
            <Button type="submit" variant="primary" disabled={createMutation.isPending}>
              {createMutation.isPending ? 'Creating…' : 'Create account'}
            </Button>
          </form>
        </Panel>

        <Panel title="Accounts" description={`${users.length} provisioned users`}>
          {toggleMutation.isError && <p className="form-error" role="alert">{toggleMutation.error.message}</p>}
          <table className="lesson-table">
            <thead>
              <tr>
                <th scope="col">User</th>
                <th scope="col">Role</th>
                <th scope="col">Status</th>
                <th scope="col">Action</th>
              </tr>
            </thead>
            <tbody>
              {users.map((item) => (
                <tr key={item.id}>
                  <td>
                    <strong>{item.name}</strong>
                    <small>{item.email}</small>
                  </td>
                  <td>{item.role}</td>
                  <td>
                    <StatusBadge tone={item.active ? 'ok' : 'warn'}>
                      {item.active ? 'Active' : 'Disabled'}
                    </StatusBadge>
                  </td>
                  <td>
                    <Button
                      variant="secondary"
                      onClick={() => {
                        if (item.active && !window.confirm(`Disable the account for ${item.name}?`)) return
                        toggleMutation.mutate({ id: item.id, active: !item.active })
                      }}
                      disabled={toggleMutation.isPending || (item.active && item.role === 'owner' && activeOwnerCount === 1)}
                    >
                      {item.active ? 'Disable' : 'Enable'}
                    </Button>
                    {item.active && item.role === 'owner' && activeOwnerCount === 1 && <small>Keep one active owner.</small>}
                  </td>
                </tr>
              ))}
            </SearchSelect>
          )}
          {role === 'instructor' && (
            <SearchSelect label="Instructor profile" required value={instructorId} onChange={setInstructorId}>
              <option value="">
                {instructorsQuery.isPending
                  ? 'Loading…'
                  : unlinkedInstructors.length
                    ? 'Choose a profile'
                    : 'No profile without a login'}
              </option>
              {unlinkedInstructors.map((i) => (
                <option key={i.id} value={i.id}>{i.name}</option>
              ))}
            </SearchSelect>
          )}
          <Button type="submit" variant="primary" disabled={createMutation.isPending}>
            {createMutation.isPending ? 'Creating…' : 'Create account'}
          </Button>
        </form>
      </SidePanel>
    </>
  )
}
