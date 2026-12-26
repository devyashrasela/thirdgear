import { useState } from 'react'
import { ArrowRight, Pause, Play } from 'lucide-react'
import { Navigate, useNavigate } from 'react-router-dom'
import { Brand } from '../../components/Brand.jsx'
import { Button } from '../../components/Button.jsx'
import { useAuth } from './authContext.jsx'
import './login.css'

function LoginScene() {
  const [paused, setPaused] = useState(false)
  const MotionIcon = paused ? Play : Pause

  return (
    <div className="login-scene" data-paused={paused}>
      <div className="login-sky" aria-hidden="true">
        <span className="login-sun" />
        <span className="login-cloud login-cloud-near" />
        <span className="login-cloud login-cloud-far" />
        <span className="login-cloud login-cloud-high" />
      </div>
      <div className="login-landscape">
        <span className="login-ridge login-ridge-far" aria-hidden="true" />
        <span className="login-ridge login-ridge-near" aria-hidden="true" />
        <div className="login-road-sign">
          <span className="login-road-sign-face" lang="hi">सावधान रहें,<br />सतर्क रहें</span>
        </div>
      </div>
      <div className="login-road" aria-hidden="true" />
      <div className="login-car-placement" aria-hidden="true">
        <img
          alt=""
          className="login-car"
          src={`${import.meta.env.BASE_URL}illustrations/login-sport-car-3d.webp`}
        />
      </div>
      <button
        type="button"
        className="icon-button login-motion"
        aria-label={paused ? 'Play scene animation' : 'Pause scene animation'}
        onClick={() => setPaused(!paused)}
      >
        <MotionIcon size={16} aria-hidden="true" />
      </button>
    </div>
  )
}

function homeForRole(user) {
  if (user.role === 'learner') return '/me'
  if (user.role === 'parent') return `/family/${user.learner_id ?? 'none'}`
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
    <main className="login-page">
      <section className="login-content" aria-labelledby="login-heading">
        <Brand />
        <h1 id="login-heading">Sign in to ThirdGear</h1>
        <p>Use your FirstGear account to access your workspace.</p>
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
      <LoginScene />
    </main>
  )
}
