import { createContext, useCallback, useContext, useMemo, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { apiRequest } from '../../api/client.js'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [session, setSession] = useState(null)
  const queryClient = useQueryClient()

  const login = useCallback(async (email, password) => {
    const data = await apiRequest('/auth/login', {
      method: 'POST',
      body: { email, password },
    })
    setSession({ token: data.access_token, user: data.user })
    return data.user
  }, [])

  const logout = useCallback(async () => {
    const token = session?.token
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
      login,
      logout,
    }),
    [session, login, logout],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider')
  return ctx
}
