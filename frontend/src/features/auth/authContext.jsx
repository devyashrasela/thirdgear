import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { apiRequest, setSessionRenewer } from '../../api/client.js'
import { Feedback } from '../../components/Feedback.jsx'

const AuthContext = createContext(null)

function validateSession(data) {
  const user = data?.user
  if (typeof data?.access_token !== 'string' || !data.access_token || typeof user?.id !== 'string'
    || typeof user.name !== 'string' || !['owner', 'receptionist', 'instructor', 'learner', 'parent'].includes(user.role)) {
    throw new Error('Could not read your session. Please try again.')
  }
  return data
}

export function AuthProvider({ children }) {
  const [session, setSession] = useState(null)
  const [restoring, setRestoring] = useState(true)
  const [restoreError, setRestoreError] = useState(false)
  const [restoreAttempt, setRestoreAttempt] = useState(0)
  const queryClient = useQueryClient()
  const sessionRef = useRef(null)
  // Access tokens handed out for the signed-in person, so an old request is never
  // repeated under somebody else's sign-in.
  const issuedTokens = useRef(new Set())
  const renewing = useRef(null)

  const updateSession = useCallback((data) => {
    const next = data ? { token: data.access_token, user: data.user } : null
    if (!next || next.user.id !== sessionRef.current?.user.id) issuedTokens.current = new Set()
    if (next) issuedTokens.current.add(next.token)
    sessionRef.current = next
    setSession(next)
  }, [])

  // Access tokens are short-lived and stay in memory. The httpOnly session cookie
  // gets a new one until the session itself ends, which signs the person out.
  useEffect(
    () =>
      setSessionRenewer(async (staleToken) => {
        const current = sessionRef.current
        if (!current || !issuedTokens.current.has(staleToken)) return null
        if (current.token !== staleToken) return current.token
        const end = () => {
          updateSession(null)
          queryClient.clear()
        }
        renewing.current ??= apiRequest('/auth/session', { credentials: 'include' })
          .then(validateSession)
          .then((data) => {
            if (sessionRef.current !== current) return null
            // Another tab signed in as someone else and replaced the cookie.
            if (data.user.id !== current.user.id) {
              end()
              return null
            }
            updateSession(data)
            return data.access_token
          })
          .catch((error) => {
            if (error.status === 401 && sessionRef.current === current) end()
            return null
          })
          .finally(() => {
            renewing.current = null
          })
        return renewing.current
      }),
    [queryClient, updateSession],
  )

  useEffect(() => {
    const controller = new AbortController()
    async function restoreSession() {
      try {
        const data = await apiRequest('/auth/session', {
          credentials: 'include',
          signal: controller.signal,
        })
        if (!controller.signal.aborted) {
          updateSession(validateSession(data))
        }
      } catch (error) {
        if (!controller.signal.aborted && error.status !== 401) {
          setRestoreError(true)
        }
      } finally {
        if (!controller.signal.aborted) setRestoring(false)
      }
    }
    restoreSession()
    return () => controller.abort()
  }, [restoreAttempt, updateSession])

  const login = useCallback(async (email, password) => {
    const data = validateSession(await apiRequest('/auth/login', {
      method: 'POST',
      credentials: 'include',
      body: { email, password },
    }))
    updateSession(data)
    return data.user
  }, [updateSession])

  const logout = useCallback(async () => {
    const token = session?.token
    if (token) {
      try {
        await apiRequest('/auth/logout', { method: 'POST', credentials: 'include', token })
      } catch (error) {
        if (error.status !== 401) throw error
      }
    }
    updateSession(null)
    queryClient.clear()
  }, [queryClient, session?.token, updateSession])

  const value = useMemo(
    () => ({
      session,
      token: session?.token ?? null,
      user: session?.user ?? null,
      login,
      logout,
    }),
    [session, login, logout],
  )

  if (restoring || restoreError) {
    return (
      <main className="entry">
        {restoring ? (
          <Feedback title="Restoring your session…" busy />
        ) : (
          <Feedback
            title="Could not restore your session"
            action="Try again"
            onAction={() => {
              setRestoreError(false)
              setRestoring(true)
              setRestoreAttempt((attempt) => attempt + 1)
            }}
          />
        )}
      </main>
    )
  }

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider')
  return ctx
}
