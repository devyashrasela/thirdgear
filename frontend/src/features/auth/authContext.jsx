import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { apiRequest } from '../../api/client.js'
import { Feedback } from '../../components/Feedback.jsx'

const AuthContext = createContext(null)
const tokenKey = 'thirdgear.access-token'

function readSavedSession() {
  try {
    const token = sessionStorage.getItem(tokenKey)
    return token ? { token, failed: false } : null
  } catch {
    return null
  }
}

function saveToken(token) {
  try {
    if (token) sessionStorage.setItem(tokenKey, token)
    else sessionStorage.removeItem(tokenKey)
  } catch {
    // Sign-in still works in memory when storage is unavailable.
  }
}

export function AuthProvider({ children }) {
  const [session, setSession] = useState(null)
  const [restoring, setRestoring] = useState(true)
  const [restoreError, setRestoreError] = useState(false)
  const [restoreAttempt, setRestoreAttempt] = useState(0)
  const queryClient = useQueryClient()

  useEffect(() => {
    const controller = new AbortController()
    async function restoreSession() {
      try {
        const data = await apiRequest('/auth/session', {
          credentials: 'include',
          signal: controller.signal,
        })
        if (!controller.signal.aborted) {
          setSession({ token: data.access_token, user: data.user })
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
  }, [restoreAttempt])

  const login = useCallback(async (email, password) => {
    const data = await apiRequest('/auth/login', {
      method: 'POST',
      credentials: 'include',
      body: { email, password },
    })
    saveToken(data.access_token)
    setSession({ token: data.access_token, user: data.user })
    return data.user
  }, [])

  const logout = useCallback(async () => {
    const token = session?.token
    if (token) {
      try {
        await apiRequest('/auth/logout', { method: 'POST', credentials: 'include', token })
      } catch (error) {
        if (error.status !== 401) throw error
      }
    }
    setSession(null)
    queryClient.clear()
  }, [queryClient, session?.token])

  const value = useMemo(
    () => ({
      session,
      token: session?.token ?? null,
      user: session?.user ?? null,
      restoringSession: Boolean(restore && !restore.failed),
      sessionRestoreFailed: Boolean(restore?.failed),
      retryRestore,
      login,
      logout,
    }),
    [session, restore, retryRestore, login, logout],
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
