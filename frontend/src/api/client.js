const baseUrl = (import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000/api/v1').replace(/\/$/, '')

export class ApiError extends Error {
  constructor(status, error) {
    super(error?.message || `Request failed (${status}).`)
    this.name = 'ApiError'
    this.status = status
    this.code = error?.code
    this.fields = error?.fields
    this.requestId = error?.request_id
  }
}

// Set by the auth provider: resolves to a fresh access token, or null once the session is over.
let renewSession = null

export function setSessionRenewer(renew) {
  renewSession = renew
  return () => {
    renewSession = null
  }
}

function send(path, { token, body, headers, ...options }) {
  const requestHeaders = new Headers(headers)
  requestHeaders.set('Accept', 'application/json')
  if (token) requestHeaders.set('Authorization', `Bearer ${token}`)
  if (body !== undefined) requestHeaders.set('Content-Type', 'application/json')

  return fetch(`${baseUrl}/${path.replace(/^\//, '')}`, {
    ...options,
    headers: requestHeaders,
    body: body === undefined ? undefined : JSON.stringify(body),
  })
}

// The raw response. A rejected access token is renewed once and the request repeated;
// a 401 means nothing ran, and the same idempotency key is sent again.
export async function apiFetch(path, options = {}) {
  const response = await send(path, options)
  if (response.status !== 401 || !options.token || !renewSession) return response
  const token = await renewSession(options.token)
  return token ? send(path, { ...options, token }) : response
}

export async function apiRequest(path, options = {}) {
  const response = await apiFetch(path, options)
  const isJson = response.headers.get('content-type')?.includes('application/json')
  const data = isJson ? await response.json() : null
  if (!response.ok) throw new ApiError(response.status, data?.error)
  return data
}
