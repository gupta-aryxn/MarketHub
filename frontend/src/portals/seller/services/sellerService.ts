/** Seller API service for boutique storefront, catalog, inventory, and orders. */

import { API_BASE_URL, SELLER_ENDPOINTS } from '../../../shared/constants/auth'
import { getToken, handleSessionExpired } from '../../../shared/services/authService'
import type {
  SellerApplicationCreatePayload,
  SellerRegisterRequest,
  SellerRegisterResponse,
  SellerDraftPayload,
  SellerDraftResponse,
  SellerApplicationStatusResponse,
  SellerApplicationSubmitResponse,
  SellerDashboardResponse,
  SellerCategory,
  SellerProduct,
  SellerProductVariant,
  ProductVariantCreatePayload,
  ProductVariantUpdatePayload,
  ImageUploadResponse,
  ProductCreatePayload,
  ProductUpdatePayload,
  SellerProductsListResponse,
  SellerInventoryResponse,
  InventoryAdjustmentPayload,
  InventoryAdjustmentItem,
  SellerOrdersListResponse,
  SellerOrderItem,
  FulfillmentUpdatePayload,
  SellerReturnsListResponse,
  SellerReturnItem,
  ReturnReviewPayload,
  PickupSchedulePayload,
  PickupStatusPayload,
  ReturnInspectionPayload,
  ReplacementDispatchPayload,
  SellerRefundsListResponse,
  SellerRefundItem,
  RefundReviewPayload,
  SellerOverviewStats,
  SellerShopProfile,
  SellerOfferItem,
  SellerOfferCreatePayload,
  SellerOfferUpdatePayload,
  SellerOffersListResponse,
  UpdateSellerProfilePayload,
  CustomerReviewItem,
  PaginatedSellerReviews,
  SellerAnalyticsData,
  SellerInquiriesListResponse,
  SellerInquiryReplyItem,
  SellerNotificationListResponse,
  BulkPricePreviewResponse,
  InventoryForecastResponse,
  ProductProfitabilityResponse,
  ProductDemandResponse,
  ShippingAnalyticsResponse,
  CustomerInsightsResponse,
  SellerAuditLogResponse,
  SellerAIListingRequest,
  SellerAIListingResponse,
  SellerAIDraftReplyRequest,
  SellerAIDraftReplyResponse,
} from '../types'

export class SellerApiError extends Error {
  status?: number
  isNetworkError: boolean

  constructor(message: string, status?: number, isNetworkError = false) {
    super(message)
    this.name = 'SellerApiError'
    this.status = status
    this.isNetworkError = isNetworkError
  }
}

// Safely extract friendly error messages from backend response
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
 * In-flight request tracker for deduplicating concurrent GET requests.
 * Ensures simultaneous callers (e.g. React StrictMode effect replay, multiple components,
 * or concurrent data fetches) share a single active network request without stale caching.
 */
const inFlightRequests = new Map<string, Promise<unknown>>()

// Authenticated fetch wrapper injecting Bearer token
async function authFetch<T>(
  url: string,
  options: RequestInit = {}
): Promise<T> {
  const token = getToken()
  if (!token) {
    handleSessionExpired('Your session has expired. Please sign in again.')
    throw new SellerApiError('Authentication required. Please sign in.', 401)
  }

  const method = (options.method || 'GET').toUpperCase()
  const isGet = method === 'GET'
  const requestKey = isGet ? `${token}:${url}` : null

  // Deduplicate concurrent in-flight GET requests for the exact same token and URL
  if (requestKey && inFlightRequests.has(requestKey)) {
    return inFlightRequests.get(requestKey) as Promise<T>
  }

  const fetchPromise = (async (): Promise<T> => {
    const headers: Record<string, string> = {
      Authorization: `Bearer ${token}`,
      ...((options.headers as Record<string, string>) || {}),
    }

    if (options.body && !headers['Content-Type']) {
      headers['Content-Type'] = 'application/json'
    }

    const cleanBase = (API_BASE_URL || '').replace(/\/+$/, '')
    const resolvedUrl = url.startsWith('http://') || url.startsWith('https://')
      ? url
      : `${cleanBase}/${url.replace(/^\/+/, '')}`

    let response: Response
    try {
      response = await fetch(resolvedUrl, { ...options, headers })
    } catch {
      throw new SellerApiError(
        'Cannot connect to MarketHub backend. Please verify the server is running.',
        undefined,
        true
      )
    }

    const data = await response.json().catch(() => null)

    // Safety guard: Ensure the token has not changed or been cleared while this request was in flight
    const currentToken = getToken()
    if (!currentToken || currentToken !== token) {
      throw new SellerApiError('Authentication session changed or expired.', 401)
    }

    if (!response.ok) {
      let fallback = `Request failed (${response.status})`
      if (response.status === 401) {
        fallback = 'Your session has expired. Please sign in again.'
        handleSessionExpired(fallback)
      }
      if (response.status === 403) fallback = 'Access denied. Approved seller privileges required.'
      if (response.status === 404) fallback = 'Requested resource not found.'
      if (response.status === 409) fallback = 'A conflict occurred with this request.'

      const message = extractErrorMessage(data, fallback)
      throw new SellerApiError(message, response.status)
    }

    return data as T
  })()

  if (requestKey) {
    inFlightRequests.set(requestKey, fetchPromise)
  }

  try {
    return await fetchPromise
  } finally {
    if (requestKey) {
      inFlightRequests.delete(requestKey)
    }
  }
}

// --- Onboarding & Status ---

export async function registerAsSeller(
  payload: SellerRegisterRequest
): Promise<SellerRegisterResponse> {
  const token = getToken()
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
  }
  if (token) {
    headers['Authorization'] = `Bearer ${token}`
  }

  let response: Response
  try {
    response = await fetch(SELLER_ENDPOINTS.REGISTER, {
      method: 'POST',
      headers,
      body: JSON.stringify(payload),
    })
  } catch {
    throw new SellerApiError(
      'Cannot connect to MarketHub backend. Please verify the server is running.',
      undefined,
      true
    )
  }

  const data = await response.json().catch(() => null)

  if (!response.ok) {
    let fallback = `Registration failed (${response.status})`
    if (response.status === 409) fallback = 'An account with this email already exists.'
    if (response.status === 422) fallback = 'Please check the information entered and try again.'

    const message = extractErrorMessage(data, fallback)
    throw new SellerApiError(message, response.status)
  }

  return data as SellerRegisterResponse
}

export async function saveSellerDraft(
  payload: SellerDraftPayload
): Promise<SellerDraftResponse> {
  const token = getToken()
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
  }
  if (token) {
    headers['Authorization'] = `Bearer ${token}`
  }

  let response: Response
  try {
    response = await fetch(SELLER_ENDPOINTS.DRAFT, {
      method: 'POST',
      headers,
      body: JSON.stringify(payload),
    })
  } catch {
    throw new SellerApiError(
      'Cannot connect to MarketHub backend. Please verify the server is running.',
      undefined,
      true
    )
  }

  const data = await response.json().catch(() => null)

  if (!response.ok) {
    let fallback = `Draft save failed (${response.status})`
    if (response.status === 401) fallback = 'Invalid email or password.'
    if (response.status === 409) fallback = 'An application conflict occurred.'
    if (response.status === 422) fallback = 'Please verify your information and try again.'

    const message = extractErrorMessage(data, fallback)
    throw new SellerApiError(message, response.status)
  }

  return data as SellerDraftResponse
}

export async function getSellerDraft(): Promise<SellerDraftResponse> {
  return authFetch<SellerDraftResponse>(SELLER_ENDPOINTS.DRAFT)
}

export async function applyAsSeller(
  payload: SellerApplicationCreatePayload
): Promise<SellerApplicationSubmitResponse> {
  return authFetch<SellerApplicationSubmitResponse>(SELLER_ENDPOINTS.APPLY, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function getSellerApplicationStatus(): Promise<SellerApplicationStatusResponse> {
  return authFetch<SellerApplicationStatusResponse>(SELLER_ENDPOINTS.STATUS)
}

const PENDING_SELLER_APP_KEY_PREFIX = 'markethub_pending_seller_app_'

/**
 * Check whether a user has a known active pending seller application on this client.
 * Returns false by default for normal buyers who have never submitted an application.
 */
export function getPendingSellerAppFlag(userId: number): boolean {
  if (typeof window === 'undefined') return false
  try {
    return localStorage.getItem(`${PENDING_SELLER_APP_KEY_PREFIX}${userId}`) === 'true'
  } catch {
    return false
  }
}

/**
 * Set or clear the active pending seller application marker for a user.
 * Kept strictly synchronized when applications are submitted, approved, or rejected.
 */
export function setPendingSellerAppFlag(userId: number, isPending: boolean): void {
  if (typeof window === 'undefined') return
  try {
    const key = `${PENDING_SELLER_APP_KEY_PREFIX}${userId}`
    if (isPending) {
      localStorage.setItem(key, 'true')
    } else {
      localStorage.removeItem(key)
    }
  } catch {
    // Ignore storage quota or security exceptions in restricted environments
  }
}

export async function getSellerDashboard(): Promise<SellerDashboardResponse> {
  return authFetch<SellerDashboardResponse>(SELLER_ENDPOINTS.DASHBOARD)
}

// --- Overview & Categories ---

export async function getSellerOverviewStats(): Promise<SellerOverviewStats> {
  return authFetch<SellerOverviewStats>(SELLER_ENDPOINTS.OVERVIEW_STATS)
}

export async function getSellerCategories(): Promise<SellerCategory[]> {
  return authFetch<SellerCategory[]>(SELLER_ENDPOINTS.CATEGORIES)
}

// --- Image Upload ---

export async function uploadProductImage(file: File): Promise<ImageUploadResponse> {
  const token = getToken()
  if (!token) {
    handleSessionExpired('Your session has expired. Please sign in again.')
    throw new SellerApiError('Authentication required. Please sign in.', 401)
  }

  const formData = new FormData()
  formData.append('file', file)

  let response: Response
  try {
    response = await fetch(SELLER_ENDPOINTS.UPLOAD_IMAGE, {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${token}`,
      },
      body: formData,
    })
  } catch {
    throw new SellerApiError(
      'Cannot connect to MarketHub backend. Please verify the server is running.',
      undefined,
      true
    )
  }

  const data = await response.json().catch(() => null)
  if (!response.ok) {
    const fallback = `Image upload failed (${response.status})`
    const message = extractErrorMessage(data, fallback)
    throw new SellerApiError(message, response.status)
  }

  return data as ImageUploadResponse
}

// --- Product Management ---

export async function getSellerProducts(
  categoryId?: number,
  isActive?: boolean,
  search?: string,
  limit = 10,
  offset = 0
): Promise<SellerProductsListResponse> {
  return authFetch<SellerProductsListResponse>(
    SELLER_ENDPOINTS.PRODUCTS(categoryId, isActive, search, limit, offset)
  )
}

export async function getSellerProduct(id: number): Promise<SellerProduct> {
  return authFetch<SellerProduct>(SELLER_ENDPOINTS.PRODUCT_ITEM(id))
}

export async function createSellerProduct(payload: ProductCreatePayload): Promise<SellerProduct> {
  return authFetch<SellerProduct>(`${SELLER_ENDPOINTS.PRODUCTS()}`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function updateSellerProduct(
  id: number,
  payload: ProductUpdatePayload
): Promise<SellerProduct> {
  return authFetch<SellerProduct>(SELLER_ENDPOINTS.PRODUCT_ITEM(id), {
    method: 'PATCH',
    body: JSON.stringify(payload),
  })
}

export async function deleteSellerProduct(id: number): Promise<{ message: string }> {
  return authFetch<{ message: string }>(SELLER_ENDPOINTS.PRODUCT_ITEM(id), {
    method: 'DELETE',
  })
}

export async function bulkUpdateProductPrices(payload: {
  category_id?: number | null
  percentage_change?: number | null
  fixed_change?: number | null
}): Promise<{ message: string; updated_count: number }> {
  return authFetch<{ message: string; updated_count: number }>(
    SELLER_ENDPOINTS.BULK_PRICE_UPDATE,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  )
}

export async function previewBulkPriceUpdate(payload: {
  category_id?: number | null
  percentage_change?: number | null
  fixed_change?: number | null
}): Promise<BulkPricePreviewResponse> {
  return authFetch<BulkPricePreviewResponse>(
    SELLER_ENDPOINTS.BULK_PRICE_PREVIEW,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  )
}

// --- Product Variants ---

export async function getSellerProductVariants(productId: number): Promise<SellerProductVariant[]> {
  return authFetch<SellerProductVariant[]>(SELLER_ENDPOINTS.PRODUCT_VARIANTS(productId))
}

export async function createSellerProductVariant(
  productId: number,
  payload: ProductVariantCreatePayload
): Promise<SellerProductVariant> {
  return authFetch<SellerProductVariant>(SELLER_ENDPOINTS.PRODUCT_VARIANTS(productId), {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function updateSellerProductVariant(
  variantId: number,
  payload: ProductVariantUpdatePayload
): Promise<SellerProductVariant> {
  return authFetch<SellerProductVariant>(SELLER_ENDPOINTS.VARIANT_ITEM(variantId), {
    method: 'PUT',
    body: JSON.stringify(payload),
  })
}

export async function deleteSellerProductVariant(variantId: number): Promise<{ message: string }> {
  return authFetch<{ message: string }>(SELLER_ENDPOINTS.VARIANT_ITEM(variantId), {
    method: 'DELETE',
  })
}

// --- Inventory Management ---

export async function getSellerInventory(
  page = 1,
  limit = 10,
  search?: string,
  stockStatus?: 'ALL' | 'LOW_STOCK' | 'OUT_OF_STOCK'
): Promise<SellerInventoryResponse> {
  return authFetch<SellerInventoryResponse>(SELLER_ENDPOINTS.INVENTORY(page, limit, search, stockStatus))
}

export async function adjustInventory(
  productId: number,
  payload: InventoryAdjustmentPayload
): Promise<InventoryAdjustmentItem> {
  return authFetch<InventoryAdjustmentItem>(SELLER_ENDPOINTS.INVENTORY_ADJUST(productId), {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function getInventoryAdjustments(limit = 10, offset = 0): Promise<InventoryAdjustmentItem[]> {
  return authFetch<InventoryAdjustmentItem[]>(SELLER_ENDPOINTS.INVENTORY_LOGS(limit, offset))
}

// --- Order Management ---

export async function getSellerOrders(
  status?: string,
  search?: string,
  limit = 10,
  offset = 0,
  paymentStatus?: string,
  startDate?: string,
  endDate?: string
): Promise<SellerOrdersListResponse> {
  return authFetch<SellerOrdersListResponse>(
    SELLER_ENDPOINTS.ORDERS(status, search, limit, offset, paymentStatus, startDate, endDate)
  )
}

export async function updateOrderFulfillment(
  orderItemId: number,
  payload: FulfillmentUpdatePayload
): Promise<SellerOrderItem> {
  return authFetch<SellerOrderItem>(SELLER_ENDPOINTS.ORDER_FULFILLMENT(orderItemId), {
    method: 'PATCH',
    body: JSON.stringify(payload),
  })
}

// --- Returns & Refunds ---

export async function getSellerReturns(status?: string, requestType?: string, limit = 10, offset = 0): Promise<SellerReturnsListResponse> {
  return authFetch<SellerReturnsListResponse>(SELLER_ENDPOINTS.RETURNS(status, requestType, limit, offset))
}

export async function reviewReturnRequest(
  returnId: number,
  payload: ReturnReviewPayload
): Promise<SellerReturnItem> {
  return authFetch<SellerReturnItem>(SELLER_ENDPOINTS.RETURN_REVIEW(returnId), {
    method: 'PATCH',
    body: JSON.stringify(payload),
  })
}

export async function scheduleReturnPickup(returnId: number, payload: PickupSchedulePayload): Promise<SellerReturnItem> {
  return authFetch<SellerReturnItem>(SELLER_ENDPOINTS.RETURN_PICKUP_SCHEDULE(returnId), {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function updateReturnPickupStatus(returnId: number, payload: PickupStatusPayload): Promise<SellerReturnItem> {
  return authFetch<SellerReturnItem>(SELLER_ENDPOINTS.RETURN_PICKUP_STATUS(returnId), {
    method: 'PATCH',
    body: JSON.stringify(payload),
  })
}

export async function inspectReturn(returnId: number, payload: ReturnInspectionPayload): Promise<SellerReturnItem> {
  return authFetch<SellerReturnItem>(SELLER_ENDPOINTS.RETURN_INSPECTION(returnId), {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function dispatchReplacement(returnId: number, payload: ReplacementDispatchPayload): Promise<SellerReturnItem> {
  return authFetch<SellerReturnItem>(SELLER_ENDPOINTS.REPLACEMENT_DISPATCH(returnId), {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function getSellerRefunds(status?: string, limit = 10, offset = 0): Promise<SellerRefundsListResponse> {
  return authFetch<SellerRefundsListResponse>(SELLER_ENDPOINTS.REFUNDS(status, limit, offset))
}

export async function reviewRefundRequest(
  refundId: number,
  payload: RefundReviewPayload
): Promise<SellerRefundItem> {
  return authFetch<SellerRefundItem>(SELLER_ENDPOINTS.REFUND_REVIEW(refundId), {
    method: 'PATCH',
    body: JSON.stringify(payload),
  })
}

// --- Shop Profile ---

export async function getSellerProfile(): Promise<SellerShopProfile> {
  return authFetch<SellerShopProfile>(SELLER_ENDPOINTS.PROFILE)
}

export async function updateSellerProfile(
  payload: string | UpdateSellerProfilePayload
): Promise<{ message: string; shop_name?: string }> {
  const body = typeof payload === 'string' ? { shop_name: payload } : payload
  return authFetch<{ message: string; shop_name?: string }>(SELLER_ENDPOINTS.STORE, {
    method: 'PATCH',
    body: JSON.stringify(body),
  })
}

// --- Customer Reviews, Inquiries & Analytics ---

export async function getSellerReviews(
  rating?: number,
  search?: string,
  limit = 10,
  offset = 0
): Promise<PaginatedSellerReviews> {
  const data = await authFetch<PaginatedSellerReviews | CustomerReviewItem[]>(
    SELLER_ENDPOINTS.REVIEWS(rating, search, limit, offset)
  )
  if (Array.isArray(data)) {
    return { total: data.length, reviews: data }
  }
  return data
}

export async function replyToSellerReview(
  reviewId: number,
  response: string
): Promise<{ message: string; review_id: number; seller_response: string; seller_response_at?: string }> {
  return authFetch<{ message: string; review_id: number; seller_response: string; seller_response_at?: string }>(
    SELLER_ENDPOINTS.REVIEW_REPLY(reviewId),
    {
      method: 'POST',
      body: JSON.stringify({ response }),
    }
  )
}

export async function getSellerInquiries(status?: string, limit = 10, offset = 0, search?: string): Promise<SellerInquiriesListResponse> {
  return authFetch<SellerInquiriesListResponse>(SELLER_ENDPOINTS.INQUIRIES(status, limit, offset, search))
}

export async function replyToSellerInquiry(
  queryId: number,
  message: string
): Promise<SellerInquiryReplyItem> {
  return authFetch<SellerInquiryReplyItem>(SELLER_ENDPOINTS.INQUIRY_REPLY(queryId), {
    method: 'POST',
    body: JSON.stringify({ message }),
  })
}

export async function getSellerAnalytics(period = '30d', startDate?: string, endDate?: string): Promise<SellerAnalyticsData> {
  return authFetch<SellerAnalyticsData>(SELLER_ENDPOINTS.ANALYTICS(period, startDate, endDate))
}

// Function aliases for fetch-style naming
export const fetchSellerOverviewStats = getSellerOverviewStats
export const fetchSellerCategories = getSellerCategories
export const fetchSellerReviews = getSellerReviews
export const fetchSellerInquiries = getSellerInquiries
export const fetchSellerProducts = async (categoryId?: number, isActive?: boolean, search?: string) => {
  const res = await getSellerProducts(categoryId, isActive, search)
  return res.products
}
export const fetchSellerInventory = async () => {
  const res = await getSellerInventory()
  return res.inventory
}
export const adjustProductStock = adjustInventory
export const fetchInventoryAdjustments = getInventoryAdjustments
export const fetchSellerOrders = async (status?: string, search?: string) => {
  const res = await getSellerOrders(status, search)
  return res.orders
}
export const fetchSellerReturns = async (status?: string) => {
  const res = await getSellerReturns(status)
  return res.returns
}
export const updateReturnRequest = reviewReturnRequest
export const fetchSellerRefunds = async (status?: string) => {
  const res = await getSellerRefunds(status)
  return res.refunds
}
export const updateRefundRequest = reviewRefundRequest
export const fetchSellerProfile = getSellerProfile

// ==========================================
// PHASE 4: NOTIFICATIONS
// ==========================================

export async function getSellerNotifications(
  category?: string,
  unreadOnly?: boolean,
  page = 1,
  limit = 10
): Promise<SellerNotificationListResponse> {
  return authFetch<SellerNotificationListResponse>(SELLER_ENDPOINTS.NOTIFICATIONS(category, unreadOnly, page, limit))
}

export async function markSellerNotificationRead(notificationId: number): Promise<{ success: boolean; id: number; is_read: boolean }> {
  return authFetch<{ success: boolean; id: number; is_read: boolean }>(SELLER_ENDPOINTS.NOTIFICATION_READ(notificationId), {
    method: 'PATCH',
  })
}

export async function markAllSellerNotificationsRead(): Promise<{ success: boolean; updated_count: number }> {
  return authFetch<{ success: boolean; updated_count: number }>(SELLER_ENDPOINTS.NOTIFICATION_MARK_ALL, {
    method: 'POST',
  })
}

// ==========================================
// PHASE 4: INVENTORY FORECASTING
// ==========================================

export async function getInventoryForecast(
  statusFilter?: string,
  search?: string
): Promise<InventoryForecastResponse> {
  return authFetch<InventoryForecastResponse>(SELLER_ENDPOINTS.FORECAST(statusFilter, search))
}

// ==========================================
// PHASE 4: PROFITABILITY ANALYSIS
// ==========================================

export async function getProductProfitability(period = '30d', startDate?: string, endDate?: string): Promise<ProductProfitabilityResponse> {
  return authFetch<ProductProfitabilityResponse>(SELLER_ENDPOINTS.PROFITABILITY(period, startDate, endDate))
}

// ==========================================
// PHASE 4: DEMAND INSIGHTS
// ==========================================

export async function getProductDemandInsights(period = '30d', startDate?: string, endDate?: string): Promise<ProductDemandResponse> {
  return authFetch<ProductDemandResponse>(SELLER_ENDPOINTS.DEMAND(period, startDate, endDate))
}

// ==========================================
// PHASE 4: SHIPPING PERFORMANCE
// ==========================================

export async function getShippingAnalytics(period = '30d', startDate?: string, endDate?: string): Promise<ShippingAnalyticsResponse> {
  return authFetch<ShippingAnalyticsResponse>(SELLER_ENDPOINTS.SHIPPING(period, startDate, endDate))
}

// ==========================================
// PHASE 4: CUSTOMER INSIGHTS
// ==========================================

export async function getCustomerInsights(period = '30d', startDate?: string, endDate?: string): Promise<CustomerInsightsResponse> {
  return authFetch<CustomerInsightsResponse>(SELLER_ENDPOINTS.CUSTOMERS(period, startDate, endDate))
}

// ==========================================
// PHASE 4: SELLER AUDIT LOGS
// ==========================================

export async function getSellerAuditLogs(
  category?: string,
  action?: string,
  search?: string,
  page = 1,
  limit = 10
): Promise<SellerAuditLogResponse> {
  return authFetch<SellerAuditLogResponse>(SELLER_ENDPOINTS.AUDIT_LOGS(category, action, search, page, limit))
}

// ==========================================
// PHASE 3: SELLER OFFERS & DEALS
// ==========================================

export async function getSellerOffers(
  status?: string,
  productId?: number,
  search?: string,
  limit = 50,
  offset = 0
): Promise<SellerOffersListResponse> {
  return authFetch<SellerOffersListResponse>(SELLER_ENDPOINTS.OFFERS(status, productId, search, limit, offset))
}

export async function getSellerOfferDetail(id: number): Promise<SellerOfferItem> {
  return authFetch<SellerOfferItem>(SELLER_ENDPOINTS.OFFER_ITEM(id))
}

export async function createSellerOffer(payload: SellerOfferCreatePayload): Promise<SellerOfferItem> {
  return authFetch<SellerOfferItem>(`${API_BASE_URL}/api/seller/offers`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
}

export async function updateSellerOffer(id: number, payload: SellerOfferUpdatePayload): Promise<SellerOfferItem> {
  return authFetch<SellerOfferItem>(SELLER_ENDPOINTS.OFFER_ITEM(id), {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
}

export async function submitSellerOfferForApproval(id: number): Promise<SellerOfferItem> {
  return authFetch<SellerOfferItem>(SELLER_ENDPOINTS.SUBMIT_OFFER(id), {
    method: 'POST',
  })
}

export async function publishSellerOffer(id: number): Promise<SellerOfferItem> {
  return authFetch<SellerOfferItem>(`${API_BASE_URL}/api/seller/offers/${id}/publish`, {
    method: 'POST',
  })
}

export async function pauseSellerOffer(id: number): Promise<SellerOfferItem> {
  return authFetch<SellerOfferItem>(SELLER_ENDPOINTS.PAUSE_OFFER(id), {
    method: 'POST',
  })
}

export async function resumeSellerOffer(id: number): Promise<SellerOfferItem> {
  return authFetch<SellerOfferItem>(SELLER_ENDPOINTS.RESUME_OFFER(id), {
    method: 'POST',
  })
}

export async function endSellerOffer(id: number): Promise<SellerOfferItem> {
  return authFetch<SellerOfferItem>(`${API_BASE_URL}/api/seller/offers/${id}/end`, {
    method: 'POST',
  })
}

export async function deleteSellerOffer(id: number): Promise<{ message: string }> {
  return authFetch<{ message: string }>(SELLER_ENDPOINTS.OFFER_ITEM(id), {
    method: 'DELETE',
  })
}

export async function generateSellerListingDraft(
  payload: SellerAIListingRequest
): Promise<SellerAIListingResponse> {
  return authFetch<SellerAIListingResponse>(SELLER_ENDPOINTS.GENERATE_AI_LISTING, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function draftSellerReply(
  payload: SellerAIDraftReplyRequest
): Promise<SellerAIDraftReplyResponse> {
  return authFetch<SellerAIDraftReplyResponse>(SELLER_ENDPOINTS.DRAFT_AI_REPLY, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

