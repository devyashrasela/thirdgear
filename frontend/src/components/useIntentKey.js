import { useRef } from 'react'

// One Idempotency-Key per intended action: a retry of the same payload reuses it,
// so a request that timed out after saving is not recorded twice.
export function useIntentKey() {
  const intent = useRef({})
  return {
    keyFor(payload) {
      const body = JSON.stringify(payload ?? null)
      if (intent.current.body !== body) intent.current = { body, key: crypto.randomUUID() }
      return intent.current.key
    },
    done() {
      intent.current = {}
    },
  }
}
