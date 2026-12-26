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

export async function apiRequest(path, { token, body, headers, ...options } = {}) {
  const requestHeaders = new Headers(headers)
  requestHeaders.set('Accept', 'application/json')
  if (token) requestHeaders.set('Authorization', `Bearer ${token}`)
  if (body !== undefined) requestHeaders.set('Content-Type', 'application/json')

  const response = await fetch(`${baseUrl}/${path.replace(/^\//, '')}`, {
    ...options,
    headers: requestHeaders,
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  const isJson = response.headers.get('content-type')?.includes('application/json')
  const data = isJson ? await response.json() : null
  if (!response.ok) throw new ApiError(response.status, data?.error)
  return data
}
