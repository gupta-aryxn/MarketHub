/** Service for submitting Contact Support queries. */

import { SUPPORT_ENDPOINTS } from '../constants/auth'
import { getToken, handleSessionExpired } from './authService'
import type { SupportQueryPayload, SupportQuerySubmitResponse } from '../types/support'

export class SupportApiError extends Error {
  status?: number
  isNetworkError: boolean

  constructor(message: string, status?: number, isNetworkError = false) {
    super(message)
    this.name = 'SupportApiError'
    this.status = status
    this.isNetworkError = isNetworkError
  }
}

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
 * Submit a customer inquiry or support ticket from the Contact Support modal.
 * Accessible to both authenticated users and guests.
 */
export async function submitSupportQuery(
  payload: SupportQueryPayload
): Promise<SupportQuerySubmitResponse> {
  const token = getToken()
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
  }
  if (token) {
    headers.Authorization = `Bearer ${token}`
  }

  let response: Response
  try {
    response = await fetch(SUPPORT_ENDPOINTS.SUBMIT, {
      method: 'POST',
      headers,
      body: JSON.stringify(payload),
    })
  } catch {
    throw new SupportApiError(
      'Cannot connect to MarketHub backend server. Please verify your connection.',
      undefined,
      true
    )
  }

  const data = await response.json().catch(() => null)

  if (!response.ok) {
    if (response.status === 401 && token) {
      handleSessionExpired('Your session has expired. Please sign in again.')
    }
    const fallback =
      response.status === 422
        ? 'Please check all required fields and enter valid details.'
        : `Support submission failed (${response.status}). Please try again.`
    const message = extractErrorMessage(data, fallback)
    throw new SupportApiError(message, response.status)
  }

  return data as SupportQuerySubmitResponse
}

