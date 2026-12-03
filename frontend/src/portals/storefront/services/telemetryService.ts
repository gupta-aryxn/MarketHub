/**
 * MarketHub Telemetry Service (Phase 3B)
 *
 * Provides non-blocking, privacy-preserving event dispatching for market-level demand signals.
 * Strictly anonymous: stores NO buyer IDs, NO personal profiles, and NO auth tokens.
 * All requests are fire-and-forget; telemetry failures will NEVER block shopping actions.
 */

import { API_BASE_URL } from '../../../shared/constants/auth'

export type ProductDemandEventType =
  | 'PRODUCT_VIEW'
  | 'PRODUCT_IMPRESSION'
  | 'PRODUCT_CLICK'
  | 'CART_ADD'
  | 'CART_REMOVE'
  | 'WISHLIST_ADD'
  | 'WISHLIST_REMOVE'

export type DemandEventSource =
  | 'PDP'
  | 'SEARCH'
  | 'HOMEPAGE'
  | 'CATEGORY'
  | 'CART'
  | 'WISHLIST'

const ANON_SESSION_STORAGE_KEY = 'markethub_anon_session_id'

class TelemetryService {
  private inMemoryDeduplication = new Set<string>()

  /**
   * Retrieves or initializes an ephemeral anonymous session identifier.
   * Stored in sessionStorage (destroyed on browser tab close).
   * Not tied to any user account, cookie, or personal identity.
   */
  getAnonymousSessionId(): string {
    if (typeof window === 'undefined') {
      return 'anon-ssr-placeholder'
    }

    try {
      let sessionId = sessionStorage.getItem(ANON_SESSION_STORAGE_KEY)
      if (!sessionId || sessionId.length < 8) {
        if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
          sessionId = `anon-${crypto.randomUUID()}`
        } else {
          sessionId = `anon-${Math.random().toString(36).substring(2, 12)}-${Date.now().toString(36)}`
        }
        sessionStorage.setItem(ANON_SESSION_STORAGE_KEY, sessionId)
      }
      return sessionId
    } catch {
      return 'anon-fallback-session'
    }
  }

  /**
   * Generates a unique idempotency key for deduplicating repeated network requests.
   */
  private generateIdempotencyKey(prefix: string, identifier: string | number): string {
    const sessionId = this.getAnonymousSessionId().replace(/^anon-/, '').substring(0, 16)
    const randomPart = Math.random().toString(36).substring(2, 8)
    const timestamp = Date.now().toString(36)
    return `${prefix}-${identifier}-${sessionId}-${timestamp}-${randomPart}`
  }

  /**
   * Dispatches a product demand event to the ingestion endpoint.
   * Completely non-blocking and fire-and-forget.
   */
  async trackProductEvent(params: {
    productId: number
    eventType: ProductDemandEventType
    source: DemandEventSource
    idempotencyKey?: string
    deduplicateInSession?: boolean
  }): Promise<void> {
    if (typeof window === 'undefined' || !params.productId || params.productId <= 0) {
      return
    }

    const { productId, eventType, source, deduplicateInSession = false } = params

    // In-memory deduplication (e.g. for React StrictMode or repeated PDP mounts)
    if (deduplicateInSession) {
      const dedupKey = `${eventType}:${productId}:${source}`
      if (this.inMemoryDeduplication.has(dedupKey)) {
        return
      }
      this.inMemoryDeduplication.add(dedupKey)
    }

    const sessionId = this.getAnonymousSessionId()
    const idempotencyKey =
      params.idempotencyKey || this.generateIdempotencyKey(`prod-${eventType.toLowerCase()}`, productId)

    try {
      fetch(`${API_BASE_URL}/api/telemetry/events`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          product_id: productId,
          event_type: eventType,
          source,
          anonymous_session_id: sessionId,
          idempotency_key: idempotencyKey,
        }),
      }).catch(() => {
        // Telemetry must never throw or alert the user
      })
    } catch {
      // Fire-and-forget safeguard
    }
  }

  /**
   * Dispatches a search demand event to the search telemetry endpoint.
   */
  async trackSearchEvent(params: {
    query: string
    resultCount: number
    source?: DemandEventSource
    idempotencyKey?: string
  }): Promise<void> {
    if (typeof window === 'undefined') {
      return
    }

    const trimmed = (params.query || '').trim()
    if (!trimmed) {
      return
    }

    const source = params.source || 'SEARCH'
    const sessionId = this.getAnonymousSessionId()
    const idempotencyKey =
      params.idempotencyKey ||
      this.generateIdempotencyKey('search', trimmed.toLowerCase().replace(/[^a-z0-9]/g, '').substring(0, 16))

    try {
      fetch(`${API_BASE_URL}/api/telemetry/search`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          query: trimmed,
          result_count: Math.max(0, params.resultCount),
          source,
          anonymous_session_id: sessionId,
          idempotency_key: idempotencyKey,
        }),
      }).catch(() => {
        // Fire-and-forget safeguard
      })
    } catch {
      // Safe guard
    }
  }

  /**
   * Helper: Dispatches a product view event (PDP), deduplicated per session visit.
   */
  trackProductView(productId: number, source: DemandEventSource = 'PDP'): void {
    this.trackProductEvent({
      productId,
      eventType: 'PRODUCT_VIEW',
      source,
      deduplicateInSession: true,
    })
  }

  /**
   * Helper: Dispatches a product impression event (viewport intersection).
   */
  trackProductImpression(productId: number, source: DemandEventSource = 'CATEGORY'): void {
    this.trackProductEvent({
      productId,
      eventType: 'PRODUCT_IMPRESSION',
      source,
      deduplicateInSession: true,
    })
  }

  /**
   * Helper: Dispatches a product click event.
   */
  trackProductClick(productId: number, source: DemandEventSource = 'CATEGORY'): void {
    this.trackProductEvent({
      productId,
      eventType: 'PRODUCT_CLICK',
      source,
      deduplicateInSession: false,
    })
  }

  /**
   * Helper: Dispatches a cart add event.
   */
  trackCartAdd(productId: number, source: DemandEventSource = 'CART'): void {
    this.trackProductEvent({
      productId,
      eventType: 'CART_ADD',
      source,
      deduplicateInSession: false,
    })
  }

  /**
   * Helper: Dispatches a cart remove event.
   */
  trackCartRemove(productId: number, source: DemandEventSource = 'CART'): void {
    this.trackProductEvent({
      productId,
      eventType: 'CART_REMOVE',
      source,
      deduplicateInSession: false,
    })
  }

  /**
   * Helper: Dispatches a wishlist add event.
   */
  trackWishlistAdd(productId: number, source: DemandEventSource = 'WISHLIST'): void {
    this.trackProductEvent({
      productId,
      eventType: 'WISHLIST_ADD',
      source,
      deduplicateInSession: false,
    })
  }

  /**
   * Helper: Dispatches a wishlist remove event.
   */
  trackWishlistRemove(productId: number, source: DemandEventSource = 'WISHLIST'): void {
    this.trackProductEvent({
      productId,
      eventType: 'WISHLIST_REMOVE',
      source,
      deduplicateInSession: false,
    })
  }

  /**
   * Helper: Dispatches a search query event.
   */
  trackSearchQuery(query: string, resultCount: number, source: DemandEventSource = 'SEARCH'): void {
    this.trackSearchEvent({
      query,
      resultCount,
      source,
    })
  }
}

export const telemetryService = new TelemetryService()
