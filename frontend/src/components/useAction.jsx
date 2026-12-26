import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiRequest } from '../api/client.js'
import { useAuth } from '../features/auth/authContext.jsx'
import { useIntentKey } from './useIntentKey.js'
import { Toast } from './Toast.jsx'

// One write at a time: sends an idempotency key, refreshes every list and reports the outcome.
export function useAction() {
  const { token } = useAuth()
  const queryClient = useQueryClient()
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const intent = useIntentKey()

  const mutation = useMutation({
    mutationFn: ({ path, method = 'POST', body }) =>
      apiRequest(path, { method, token, body, headers: { 'Idempotency-Key': intent.keyFor([method, path, body]) } }),
    onMutate: () => {
      setError('')
      setMessage('')
    },
    onSuccess: (data, { done, then }) => {
      intent.done()
      if (done) setMessage(done)
      then?.(data)
    },
    onError: (err) => setError(err.message || 'That did not work. Please try again.'),
    // Refresh even after a conflict so stale slots and versions disappear.
    onSettled: () => queryClient.invalidateQueries(),
  })

  const notices = (
    <>
      {error && <p className="form-error" role="alert">{error}</p>}
      <Toast message={message} onClose={() => setMessage('')} />
    </>
  )

  const clear = () => {
    setError('')
    setMessage('')
  }

  return { run: mutation.mutate, busy: mutation.isPending, notices, hasNotice: Boolean(error || message), clear }
}

export function useApi(key, path, enabled = true) {
  const { token } = useAuth()
  const refresh = key[0] === 'schedule' || key[0] === 'notifications'
  return useQuery({
    queryKey: key,
    queryFn: () => apiRequest(path, { token }),
    enabled: Boolean(token) && enabled,
    refetchInterval: refresh ? 30_000 : false,
  })
}
