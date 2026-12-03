/**
 * Homepage API Service for MarketHub.
 * Interacts with FastAPI backend for public storefront automatic layout.
 */

import { HOMEPAGE_ENDPOINTS } from '../../../shared/constants/auth'
import { getToken } from '../../../shared/services/authService'
import type { HomepageConfig } from '../types/homepage'

export class HomepageApiError extends Error {
  status?: number
  isNetworkError: boolean

  constructor(message: string, status?: number, isNetworkError = false) {
    super(message)
    this.name = 'HomepageApiError'
    this.status = status
    this.isNetworkError = isNetworkError
  }
}

/**
 * Fetch the public live automatic homepage configuration.
 */
export async function getPublicHomepage(): Promise<HomepageConfig> {
  try {
    const token = getToken()
    const headers: Record<string, string> = {
      Accept: 'application/json',
    }
    if (token) {
      headers.Authorization = `Bearer ${token}`
    }
    const res = await fetch(HOMEPAGE_ENDPOINTS.PUBLIC, { headers })
    if (!res.ok) {
      throw new Error(`Failed to load homepage (Status: ${res.status})`)
    }
    return (await res.json()) as HomepageConfig
  } catch (err) {
    if (err instanceof HomepageApiError) throw err
    throw new HomepageApiError(
      err instanceof Error ? err.message : 'Failed to fetch public homepage',
      undefined,
      true
    )
  }
}
