import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { apiRequest } from '../../api/client.js'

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
  const [restore, setRestore] = useState(readSavedSession)
  const queryClient = useQueryClient()

  useEffect(() => {
    if (!restore || restore.failed) return

    const { token } = restore
    const request = new AbortController()
    apiRequest('/auth/me', { token, signal: request.signal, cache: 'no-store' })
      .then((user) => {
        if (request.signal.aborted) return
        if (!user?.role) throw new Error('Invalid session response.')
        setSession({ token, user })
        setRestore(null)
      })
      .catch((error) => {
        if (request.signal.aborted) return
        if (error.status === 401) {
          saveToken(null)
          setRestore(null)
        } else {
          setRestore({ token, failed: true })
        }
      })

    return () => request.abort()
  }, [restore])

  const retryRestore = useCallback(() => {
    setRestore((current) => current?.failed ? { token: current.token, failed: false } : current)
  }, [])

  const login = useCallback(async (email, password) => {
    const data = await apiRequest('/auth/login', {
      method: 'POST',
      body: { email, password },
    })
    saveToken(data.access_token)
    setSession({ token: data.access_token, user: data.user })
    return data.user
  }, [])

  const logout = useCallback(async () => {
    const token = session?.token
    saveToken(null)
    setSession(null)
    queryClient.clear()
    if (token) {
      try {
        await apiRequest('/auth/logout', { method: 'POST', token })
      } catch {
        // Token may already be expired; local session and cache are cleared.
      }
    }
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

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider')
  return ctx
}
