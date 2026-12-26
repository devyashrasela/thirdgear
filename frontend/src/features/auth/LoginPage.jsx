import { useState } from 'react'
import { ArrowRight } from 'lucide-react'
import { Navigate, useNavigate } from 'react-router-dom'
import { Brand } from '../../components/Brand.jsx'
import { Button } from '../../components/Button.jsx'
import { useAuth } from './authContext.jsx'

function homeForRole(user) {
  if (user.role === 'learner') return '/me/account'
  if (user.role === 'parent') return `/family/${user.learner_id}`
  return '/app'
}

export default function LoginPage() {
  const { user, login } = useAuth()
  const navigate = useNavigate()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [submitting, setSubmitting] = useState(false)

  if (user) {
    return <Navigate to={homeForRole(user)} replace />
  }

  async function handleSubmit(event) {
    event.preventDefault()
    setError('')
    setSubmitting(true)
    try {
      const signedIn = await login(email.trim(), password)
      navigate(homeForRole(signedIn), { replace: true })
    } catch (err) {
      setError(err.message || 'Sign in failed.')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <main className="entry">
      <section className="entry-panel">
        <Brand />
        <h1>Sign in to ThirdGear</h1>
        <p>Use your FirstGear staff account to manage enquiries, learners, and lessons.</p>
        <form className="auth-form" onSubmit={handleSubmit}>
          {error && <p className="form-error" role="alert">{error}</p>}
          <label className="field">
            <span>Email</span>
            <input
              type="email"
              required
              autoComplete="username"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="owner@firstgear.in"
            />
          </label>
          <label className="field">
            <span>Password</span>
            <input
              type="password"
              required
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Enter password"
            />
          </label>
          <Button type="submit" variant="primary" disabled={submitting}>
            {submitting ? 'Signing in…' : 'Sign in'}
            <ArrowRight size={17} aria-hidden="true" />
          </Button>
        </form>
      </section>
    </main>
  )
}
