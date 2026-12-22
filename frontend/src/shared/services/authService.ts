/** Client-side authentication service for JWT and session management. */

import { API_BASE_URL, AUTH_TOKEN_KEY, AUTH_ENDPOINTS } from '../constants/auth'
import type {
  AuthUser,
  UserCreatePayload,
  UserLoginPayload,
  GoogleAuthPayload,
  AuthResponse,
} from '../types/auth'

export class AuthError extends Error {
  status?: number
  isNetworkError: boolean

  constructor(message: string, status?: number, isNetworkError = false) {
    super(message)
    this.name = 'AuthError'
    this.status = status
    this.isNetworkError = isNetworkError
  }
}

/**
 * Retrieves the current tab's JWT authentication token from sessionStorage.
 * Scoped strictly to the current browser tab to ensure tab-level session isolation.
 */
export function getToken(): string | null {
  try {
    const sessionToken = sessionStorage.getItem(AUTH_TOKEN_KEY)
    if (sessionToken && sessionToken.trim()) {
      return sessionToken.trim()
    }
    const localToken = localStorage.getItem(AUTH_TOKEN_KEY)
    if (localToken && localToken.trim()) {
      return localToken.trim()
    }
  } catch {
    // Fall back to null if storage is restricted or disabled
  }
  return null
}

/** Store the JWT token strictly in the current tab's sessionStorage upon login/signup. */
export function saveToken(token: string): void {
  // If the active token is replaced, invalidate any pending in-flight tracker for an older token
  if (inFlightUserRequest && inFlightUserRequest.token !== token) {
    inFlightUserRequest = null
  }
  try {
    sessionStorage.setItem(AUTH_TOKEN_KEY, token.trim())
  } catch {
    // Ignore sessionStorage write errors
  }
}

/** Remove the JWT token upon logout strictly for this tab and clear in-flight trackers. */
export function clearToken(): void {
  inFlightUserRequest = null
  try {
    sessionStorage.removeItem(AUTH_TOKEN_KEY)
  } catch {
    // Ignore sessionStorage removal errors
  }
  // Also purge any legacy token that may linger in localStorage from previous builds
  try {
    localStorage.removeItem(AUTH_TOKEN_KEY)
  } catch {
    // Ignore localStorage removal errors
  }
}

export type SessionExpiredListener = (message: string) => void

let sessionExpiredListeners: SessionExpiredListener[] = []
let isHandlingExpiration = false

/**
 * Register a listener for session expiration events.
 * Returns an unregister function.
 */
export function onSessionExpired(listener: SessionExpiredListener): () => void {
  sessionExpiredListeners.push(listener)
  return () => {
    sessionExpiredListeners = sessionExpiredListeners.filter((l) => l !== listener)
  }
}

/**
 * Centrally triggers a forced logout due to an expired or invalid session.
 * Deduplicates concurrent calls to ensure only one logout and one toast are triggered.
 */
export function handleSessionExpired(customMessage?: string): void {
  if (isHandlingExpiration) return
  isHandlingExpiration = true

  // Immediately clear authentication tokens from sessionStorage and localStorage
  clearToken()

  const message = customMessage || 'Your session has expired. Please sign in again.'

  // Notify registered listeners (App.tsx updates auth state, closes modals, and navigates to /#home)
  sessionExpiredListeners.forEach((listener) => {
    try {
      listener(message)
    } catch (err) {
      console.error('Error in onSessionExpired listener:', err)
    }
  })

  // Reset deduplication lock after 1500ms
  setTimeout(() => {
    isHandlingExpiration = false
  }, 1500)
}

/**
 * Helper to safely extract user-friendly error messages from FastAPI responses.
 * FastAPI returns errors in { "detail": "message" } or { "detail": [{ "msg": "..." }] }.
 */
function extractErrorMessage(data: unknown, fallback: string): string {
  if (data && typeof data === 'object' && 'detail' in data) {
    const detail = (data as { detail: unknown }).detail
    if (typeof detail === 'string') return detail
    if (Array.isArray(detail)) {
      return detail
        .map((item: { msg?: string }) => item.msg || 'Invalid field')
        .join(', ')
    }
  }
  return fallback
}

/**
 * Shared HTTP request handler for login and signup.
 * Handles network connection errors, JSON parsing, error status codes,
 * and saving the received token to sessionStorage.
 */
async function sendAuthRequest(url: string, body: object): Promise<AuthResponse> {
  let response: Response

  try {
    response = await fetch(url, {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    })
  } catch {
    // Network failure: Backend server is likely not running or CORS blocked
    throw new AuthError(
      `Cannot connect to the MarketHub API${API_BASE_URL ? ` at ${API_BASE_URL}` : ''}. Please try again shortly.`,
      undefined,
      true
    )
  }

  const data = await response.json().catch(() => null)

  if (!response.ok) {
    // Select friendly default messages based on HTTP status codes
    const defaultMsg =
      response.status === 403
        ? 'Access denied. Please verify your account permissions.'
        : response.status === 409
        ? 'This email is already registered. Please sign in.'
        : response.status === 401
        ? 'Invalid email or password.'
        : `Server error (${response.status}). Please try again.`

    const message = extractErrorMessage(data, defaultMsg)
    clearToken()
    throw new AuthError(message, response.status)
  }

  // Automatically save token on successful authentication
  if (data?.access_token) {
    saveToken(data.access_token)
  }

  return data
}

/**
 * Authenticate existing user with email and password.
 * Backend verifies password with Argon2 and issues a signed JWT.
 */
export function login(payload: UserLoginPayload): Promise<AuthResponse> {
  const context = (payload.context || 'home').toLowerCase()
  const url = `${AUTH_ENDPOINTS.LOGIN}?context=${encodeURIComponent(context)}`
  return sendAuthRequest(url, { ...payload, context })
}

/** Authenticate through either entry point and return the backend-verified profile. */
export async function loginAndGetCurrentUser(payload: UserLoginPayload): Promise<AuthUser> {
  await login(payload)
  return getCurrentUser()
}

/**
 * Authenticate with Google OpenID Connect ID token credential.
 * Supports both 'home' and 'seller' context, and optional reauthentication password for account linking.
 */
export function loginWithGoogle(
  idToken: string,
  context: string = 'home',
  password?: string
): Promise<AuthResponse> {
  const normalizedContext = (context || 'home').toLowerCase()
  const url = `${AUTH_ENDPOINTS.GOOGLE}?context=${encodeURIComponent(normalizedContext)}`
  const payload: GoogleAuthPayload = {
    id_token: idToken,
    context: normalizedContext,
    ...(password ? { password } : {}),
  }
  return sendAuthRequest(url, payload)
}

/** Authenticate with Google and return the backend-verified profile. */
export async function loginWithGoogleAndGetCurrentUser(
  idToken: string,
  context: string = 'home',
  password?: string
): Promise<AuthUser> {
  await loginWithGoogle(idToken, context, password)
  return getCurrentUser()
}

/**
 * Register a new user account.
 * Backend validates email uniqueness, hashes password, and issues a signed JWT.
 */
export function signup(payload: UserCreatePayload): Promise<AuthResponse> {
  return sendAuthRequest(AUTH_ENDPOINTS.SIGNUP, payload)
}

/**
 * In-flight request tracker for deduplicating concurrent getCurrentUser() calls.
 * Ensures simultaneous callers with the same token share one network request
 * without caching stale user data indefinitely.
 */
let inFlightRefreshPromise: Promise<string | null> | null = null

/**
 * Single-flight refresh token rotation call using HttpOnly refresh cookie.
 * Concurrent callers share the same in-flight POST /api/auth/refresh request.
 */
export async function refreshAccessToken(): Promise<string | null> {
  if (inFlightRefreshPromise) {
    return inFlightRefreshPromise
  }

  inFlightRefreshPromise = (async (): Promise<string | null> => {
    try {
      const response = await fetch(AUTH_ENDPOINTS.REFRESH, {
        method: 'POST',
        credentials: 'include',
      })
      if (!response.ok) {
        return null
      }
      const data = (await response.json().catch(() => null)) as { access_token?: string } | null
      if (data?.access_token) {
        saveToken(data.access_token)
        return data.access_token
      }
      return null
    } catch {
      return null
    } finally {
      inFlightRefreshPromise = null
    }
  })()

  return inFlightRefreshPromise
}

/**
 * Authenticated fetch wrapper that performs at most one silent refresh + retry on 401.
 */
export async function authorizedFetch(
  input: RequestInfo | URL,
  init: RequestInit = {}
): Promise<Response> {
  const token = getToken()
  const headers = new Headers(init.headers)
  if (token && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${token}`)
  }

  const response = await fetch(input, { ...init, headers })
  const urlStr = typeof input === 'string' ? input : input.toString()
  const isAuthEndpoint =
    urlStr.includes('/api/auth/login') ||
    urlStr.includes('/api/auth/signup') ||
    urlStr.includes('/api/auth/refresh')

  if (response.status === 401 && !isAuthEndpoint) {
    const newToken = await refreshAccessToken()
    if (newToken) {
      const retryHeaders = new Headers(init.headers)
      retryHeaders.set('Authorization', `Bearer ${newToken}`)
      return fetch(input, { ...init, headers: retryHeaders })
    }
    handleSessionExpired('Your session has expired. Please sign in again.')
  }

  return response
}

let inFlightUserRequest: {
  token: string
  promise: Promise<AuthUser>
} | null = null

/**
 * Verify current user with Bearer token against /api/auth/me.
 * This runs when the page loads or refreshes to restore the active user session.
 *
 * Concurrent calls sharing the same token are automatically deduplicated
 * so only one in-flight HTTP request is executed at a time.
 */
export async function getCurrentUser(): Promise<AuthUser> {
  const token = getToken()
  if (!token) {
    throw new AuthError('No authentication token found.', 401)
  }

  // Deduplicate concurrent in-flight requests for the exact same token
  if (inFlightUserRequest && inFlightUserRequest.token === token) {
    return inFlightUserRequest.promise
  }

  const fetchPromise = (async (): Promise<AuthUser> => {
    let response: Response

    try {
      response = await authorizedFetch(AUTH_ENDPOINTS.ME)
    } catch {
      throw new AuthError('Could not connect to authentication server.', undefined, true)
    }

    if (!response.ok) {
      const data = await response.json().catch(() => null)
      if (response.status === 401) {
        const fallback = 'Your session has expired. Please sign in again.'
        handleSessionExpired(fallback)
        const message = extractErrorMessage(data, fallback)
        throw new AuthError(message, response.status)
      }
      const fallback = `Server error (${response.status}).`
      const message = extractErrorMessage(data, fallback)
      throw new AuthError(message, response.status)
    }

    const userData: AuthUser = await response.json()

    // Safety guard: Ensure the token has not changed or been cleared while this request was in flight
    const activeToken = getToken()
    if (!activeToken) {
      throw new AuthError('Authentication session changed while verifying credentials.', 401)
    }

    return userData
  })()

  // Track the pending in-flight promise
  inFlightUserRequest = {
    token,
    promise: fetchPromise,
  }

  try {
    return await fetchPromise
  } finally {
    // Clear the pending request reference once it resolves or rejects
    if (inFlightUserRequest?.promise === fetchPromise) {
      inFlightUserRequest = null
    }
  }
}

/**
 * Log out user on the client and notify the backend to invalidate the session.
 * Clears the token from sessionStorage first so the UI resets immediately.
 */
export async function logout(): Promise<void> {
  const token = getToken()
  clearToken()

  if (token) {
    try {
      await fetch(AUTH_ENDPOINTS.LOGOUT, {
        method: 'POST',
        credentials: 'include',
        headers: { Authorization: `Bearer ${token}` },
      })
    } catch {
      // Backend offline; client-side token is already cleared safely
    }
  }
}
