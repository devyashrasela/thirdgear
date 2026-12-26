const baseUrl = (import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000/api/v1').replace(/\/$/, '')
const requestTimeoutMs = 15_000

const messages = {
  ACCOUNT_EXISTS: 'This learner already has a sign-in.',
  ALREADY_ENROLLED: 'This learner still has lessons left on that course.',
  ALREADY_SIGNED: 'This form is already signed.',
  BLOCK_OVERLAP: 'That time overlaps an existing vehicle block.',
  BREAKDOWN_OPEN: 'Resolve the open breakdown first.',
  CONFIRMATION_CHANGED: 'The cost changed. Review it and confirm again.',
  COURSE_EXISTS: 'A course with this name already exists.',
  DUPLICATE_REFERENCE: 'That payment reference was already used.',
  DUPLICATE_REGISTRATION: 'That registration is already in use.',
  DUPLICATE_VEHICLE: 'That vehicle name is already in use.',
  EMAIL_EXISTS: 'This email already has an account.',
  ENQUIRY_CONVERTED: 'This enquiry has already become an enrollment.',
  FILE_TOO_LARGE: 'Keep files under 2 MB.',
  FORM_CHANGED: 'The form changed. Read it again and sign.',
  INSTRUCTOR_LINKED: 'That instructor already has a login.',
  INVALID_AMOUNT: 'Check the amounts and try again.',
  INVALID_DATE: 'Choose a valid date or date range.',
  INVALID_FILE: 'Choose a readable JPG, PNG or PDF file.',
  INVALID_LOGIN: 'Check your email and password.',
  INVALID_SIGNATURE: 'Draw your signature again.',
  INVALID_SLOT: 'Select a current slot.',
  LAST_OWNER: 'Keep at least one active owner.',
  COURSE_FEE_TOO_LOW: 'The fee must cover the government charge.',
  LATE_MOVE: 'It is too late to move that lesson.',
  LICENCE_REQUIRED: 'An existing licence is required for this course.',
  NO_CREDIT: 'There is insufficient credit for this refund.',
  NO_CREDITS: 'There are no lesson credits left.',
  NOT_STARTED: 'The lesson has not started yet.',
  NOTHING_TO_INVOICE: 'There are no charges to invoice.',
  OVERPAYMENT: 'The payment exceeds the amount due.',
  PRACTICE_CAR: 'The practice car is unavailable.',
  SHIFT_OVERLAP: 'Shifts cannot overlap.',
  SIGN_LINK_INVALID: 'This signing link has expired or is not valid.',
  SLOT_UNAVAILABLE: 'That slot is unavailable. Choose another.',
  STALE_VERSION: 'This record changed. Refresh and try again.',
  TEST_DATE: 'Choose a test date within the licence dates.',
  TEST_NOT_ENDED: 'The test has not ended yet.',
  TEST_PASSED: 'This learner has already passed the test.',
  TEST_STATUS: 'Check the current test booking before trying again.',
  TRIAL_EXISTS: 'This learner already has a trial lesson.',
}

const statusMessages = {
  400: 'Check the input and try again.',
  401: 'Please sign in again.',
  403: 'You do not have access.',
  404: 'That record could not be found.',
  409: 'This action conflicts with the current record. Review it and try again.',
  422: 'Check the input and try again.',
  429: 'Too many requests. Please try again later.',
}

export class ApiError extends Error {
  constructor(status, error) {
    const recognized = status >= 400 && status < 500 && Object.hasOwn(messages, error?.code)
    super((recognized && messages[error.code]) || statusMessages[status] || 'The service could not complete your request. Please try again.')
    this.name = 'ApiError'
    this.status = status
    if (status === 422 && error?.fields && typeof error.fields === 'object') this.fields = error.fields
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
async function apiFetch(path, options) {
  const response = await send(path, options)
  if (response.status !== 401 || !options.token || !renewSession) return response
  const token = await renewSession(options.token)
  return token ? send(path, { ...options, token }) : response
}

async function request(path, options, read) {
  const deadline = new AbortController()
  const timer = setTimeout(() => deadline.abort(), requestTimeoutMs)
  const signal = options.signal ? AbortSignal.any([options.signal, deadline.signal]) : deadline.signal
  let onAbort
  try {
    const cancelled = new Promise((_, reject) => {
      onAbort = () => reject(signal.reason)
      if (signal.aborted) onAbort()
      else signal.addEventListener('abort', onAbort, { once: true })
    })
    const response = apiFetch(path, { ...options, signal }).then(async (result) => {
      const isJson = result.headers.get('content-type')?.includes('application/json')
      if (!result.ok) {
        const data = isJson ? await result.json().catch(() => null) : null
        throw new ApiError(result.status, data?.error)
      }
      return read(result, isJson)
    })
    return await Promise.race([response, cancelled])
  } catch (error) {
    if (deadline.signal.aborted) throw new Error('The request took too long. Please try again.')
    if (options.signal?.aborted) throw new Error('The request was cancelled.')
    if (error instanceof ApiError) throw error
    throw new Error('Could not reach the service. Please try again.')
  } finally {
    clearTimeout(timer)
    signal.removeEventListener('abort', onAbort)
  }
}

export function apiRequest(path, options = {}) {
  return request(path, options, async (response, isJson) => {
    if (response.status === 204) return null
    const data = isJson ? await response.json().catch(() => null) : null
    if (!data || typeof data !== 'object') throw new ApiError(502)
    return data
  })
}

export function apiDownload(path, options = {}) {
  return request(path, options, (response) => response.blob())
}
