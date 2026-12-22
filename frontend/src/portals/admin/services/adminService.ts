/** Admin API service for dashboard statistics, user management, and seller reviews. */

import { ADMIN_ENDPOINTS } from '../../../shared/constants/auth'
import { authorizedFetch, getToken, handleSessionExpired } from '../../../shared/services/authService'
import type {
  AdminDashboardStatsResponse,
  AdminUsersListResponse,
  AdminApplicationsListResponse,
  AdminSupportQueriesResponse,
  AdminSupportQueryItem,
  AdminSupportQueryReplyItem,
  AdminProductItem,
  AdminProductVariantItem,
  AdminProductsListResponse,
  AdminProductModerationPayload,
  AdminAuditLogsResponse,
  AdminPlatformSettingItem,
  AdminInventoryAdjustmentsResponse,
  AdminInventoryAdjustPayload,
  AdminReviewItem,
  AdminReviewsListResponse,
  AdminReviewModerationPayload,
  AdminReturnStatusUpdatePayload,
  AdminRefundStatusUpdatePayload,
  AdminOfferReviewPayload,
} from '../types'
import type { OrderListResponse, OrderResponse } from '../../storefront/types/order'
import type { SellerCategory, SellerOfferItem, SellerOffersListResponse } from '../../seller/types'

/**
 * Custom error class for Admin API failures.
 * Captures the HTTP response status (e.g. 403 Forbidden) and network status.
 */
export class AdminApiError extends Error {
  status?: number
  isNetworkError: boolean

  constructor(message: string, status?: number, isNetworkError = false) {
    super(message)
    this.name = 'AdminApiError'
    this.status = status
    this.isNetworkError = isNetworkError
  }
}

/**
 * Safely extracts user-friendly error messages from FastAPI JSON error payloads.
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
 * In-flight request tracker for deduplicating concurrent GET requests.
 * Ensures simultaneous callers (e.g. React StrictMode effect replay, multiple components,
 * or concurrent data fetches) share a single active network request without stale caching.
 */
const inFlightRequests = new Map<string, Promise<unknown>>()

/**
 * Generic authenticated fetch wrapper.
 * Automatically injects the Bearer JWT token from sessionStorage,
 * sets Content-Type headers when sending a request body,
 * deduplicates concurrent identical in-flight GET requests,
 * and formats any error responses into friendly AdminApiError instances.
 */
async function authFetch<T>(
  url: string,
  options: RequestInit = {}
): Promise<T> {
  const token = getToken()
  if (!token) {
    handleSessionExpired('Your session has expired. Please sign in again.')
    throw new AdminApiError('Authentication required. Administrator privileges required.', 401)
  }

  const method = (options.method || 'GET').toUpperCase()
  const isGet = method === 'GET'
  const requestKey = isGet ? `${token}:${url}` : null

  // Deduplicate concurrent in-flight GET requests for the exact same token and URL
  if (requestKey && inFlightRequests.has(requestKey)) {
    return inFlightRequests.get(requestKey) as Promise<T>
  }

  const fetchPromise = (async (): Promise<T> => {
    // Inject Authorization Bearer token header
    const headers: Record<string, string> = {
      Authorization: `Bearer ${token}`,
      ...((options.headers as Record<string, string>) || {}),
    }

    // Set default JSON content-type if sending request payload
    if (options.body && !headers['Content-Type']) {
      headers['Content-Type'] = 'application/json'
    }

    let response: Response
    try {
      response = await authorizedFetch(url, { ...options, headers })
    } catch {
      throw new AdminApiError(
        'Cannot connect to MarketHub backend server. Please verify the backend is running.',
        undefined,
        true
      )
    }

    const data = await response.json().catch(() => null)

    if (!response.ok) {
      let fallback = `Admin request failed (${response.status})`
      if (response.status === 401) {
        fallback = 'Your session has expired. Please sign in again.'
        handleSessionExpired(fallback)
      }
      if (response.status === 403) fallback = 'Access denied. Administrator privileges required.'
      if (response.status === 404) fallback = 'Requested admin resource not found.'
      if (response.status === 409) fallback = 'Conflict occurred during update.'

      const message = extractErrorMessage(data, fallback)
      throw new AdminApiError(message, response.status)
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

/**
 * Fetch marketplace metrics, 14-day registration trends, and recent records.
 * Used by the Admin Overview dashboard tab.
 */
export async function getAdminStats(
  startDate?: string,
  endDate?: string
): Promise<AdminDashboardStatsResponse> {
  return authFetch<AdminDashboardStatsResponse>(ADMIN_ENDPOINTS.STATS(startDate, endDate))
}

export async function getAdminCategories(): Promise<SellerCategory[]> {
  return authFetch<SellerCategory[]>(ADMIN_ENDPOINTS.CATEGORIES)
}

/**
 * Fetch user accounts with optional role filter, search term, and pagination.
 * Used by the Users Management tab.
 *
 * @param role - Filter by 'BUYER', 'SELLER', 'ADMIN', or undefined for all
 * @param search - Substring match on name, email, or merchant shop name
 * @param limit - Number of records per page (default: 100)
 * @param offset - Starting index for pagination (default: 0)
 */
export async function getAdminUsers(
  role?: string,
  search?: string,
  limit = 10,
  offset = 0,
  applicationStatus?: string,
  sortBy = 'registered_desc',
  startDate?: string,
  endDate?: string
): Promise<AdminUsersListResponse> {
  return authFetch<AdminUsersListResponse>(
    ADMIN_ENDPOINTS.USERS(role, search, limit, offset, applicationStatus, sortBy, startDate, endDate)
  )
}

/**
 * Fetch seller applications with optional status filter, search, and date range.
 * Used by the Seller Applications review tab.
 *
 * @param status - Filter by 'ALL', 'PENDING', 'APPROVED', or 'REJECTED'
 */
export async function getAdminApplications(
  status = 'ALL',
  limit = 10,
  offset = 0,
  search?: string,
  startDate?: string,
  endDate?: string
): Promise<AdminApplicationsListResponse> {
  return authFetch<AdminApplicationsListResponse>(
    ADMIN_ENDPOINTS.APPLICATIONS(status, limit, offset, search, startDate, endDate)
  )
}

/**
 * Review a seller application (Approve or Reject).
 * Updates the application status in PostgreSQL and promotes the user to SELLER if approved.
 *
 * @param applicationId - The database ID of the seller application
 * @param status - The decision: 'APPROVED' or 'REJECTED'
 */
export async function reviewApplication(
  applicationId: number,
  status: 'APPROVED' | 'REJECTED',
  rejectionReason?: string
): Promise<{ message: string; application: { id: number; shop_name: string; status: string } }> {
  return authFetch(ADMIN_ENDPOINTS.REVIEW(applicationId), {
    method: 'PATCH',
    body: JSON.stringify({ status, rejection_reason: rejectionReason }),
  })
}

/**
 * Trigger or retry applicant notification for an approved or rejected seller application.
 *
 * @param applicationId - The database ID of the seller application
 */
export async function retryApplicationNotification(
  applicationId: number
): Promise<{
  success: boolean
  message: string
  notification_status?: string
  notification_sent_at?: string | null
  notification_error?: string | null
}> {
  return authFetch(ADMIN_ENDPOINTS.NOTIFY(applicationId), {
    method: 'POST',
  })
}

/**
 * Fetch platform support queries for Admin Queries tab with optional status filter,
 * search term, sorting, pagination, and date range.
 */
export async function getAdminSupportQueries(
  status?: string,
  search?: string,
  sort = 'newest',
  limit = 10,
  offset = 0,
  startDate?: string,
  endDate?: string
): Promise<AdminSupportQueriesResponse> {
  return authFetch<AdminSupportQueriesResponse>(
    ADMIN_ENDPOINTS.SUPPORT_QUERIES(status, search, sort, limit, offset, startDate, endDate)
  )
}

/**
 * Fetch a single support query by ID with complete message and details.
 */
export async function getAdminSupportQuery(
  id: number
): Promise<AdminSupportQueryItem> {
  return authFetch<AdminSupportQueryItem>(ADMIN_ENDPOINTS.SUPPORT_QUERY_ITEM(id))
}

/**
 * Update support query status (OPEN, IN_PROGRESS, RESOLVED, CLOSED) and optional admin notes.
 */
export async function updateAdminSupportQueryStatus(
  id: number,
  status: string,
  adminNotes?: string
): Promise<AdminSupportQueryItem> {
  return authFetch<AdminSupportQueryItem>(ADMIN_ENDPOINTS.SUPPORT_QUERY_ITEM(id), {
    method: 'PATCH',
    body: JSON.stringify({
      status,
      admin_notes: adminNotes !== undefined ? adminNotes : null,
    }),
  })
}

/**
 * Send an administrator customer reply for a support ticket.
 * Optionally updates the ticket status (e.g. to IN_PROGRESS or RESOLVED).
 */
export async function sendAdminSupportQueryReply(
  queryId: number,
  message: string,
  status?: string
): Promise<AdminSupportQueryReplyItem> {
  return authFetch<AdminSupportQueryReplyItem>(ADMIN_ENDPOINTS.SUPPORT_QUERY_REPLIES(queryId), {
    method: 'POST',
    body: JSON.stringify({
      message,
      status: status || undefined,
    }),
  })
}

/**
 * Fetch chronological conversation reply history for a support ticket.
 */
export async function getAdminSupportQueryReplies(
  queryId: number
): Promise<AdminSupportQueryReplyItem[]> {
  return authFetch<AdminSupportQueryReplyItem[]>(ADMIN_ENDPOINTS.SUPPORT_QUERY_REPLIES(queryId))
}

/**
 * Retry email delivery for a failed or saved support query reply.
 */
export async function retrySupportReplyNotification(
  queryId: number,
  replyId: number
): Promise<{
  success: boolean
  message: string
  delivery_status: string
  email_sent: boolean
  delivery_error?: string | null
}> {
  return authFetch(ADMIN_ENDPOINTS.RETRY_SUPPORT_QUERY_REPLY(queryId, replyId), {
    method: 'POST',
  })
}

/**
 * Fetch failed and in-progress notifications across seller applications and support replies.
 */
export async function getFailedNotifications(
  status = 'ALL',
  limit = 10,
  offset = 0,
  sellerPage = 1,
  supportPage = 1,
  pageSize = 10
): Promise<{
  summary: {
    total_failed_seller: number
    total_pending_seller: number
    total_failed_support: number
    total_pending_support: number
    total_issues: number
  }
  pagination?: {
    seller_total: number
    seller_page: number
    seller_page_size: number
    support_total: number
    support_page: number
    support_page_size: number
  }
  seller_notifications: Array<{
    application_id: number
    user_id: number
    applicant_name: string
    applicant_email: string
    shop_name: string | null
    notification_type: string
    delivery_status: string
    delivery_error: string | null
    last_attempt_at: string | null
    attempt_count: number
    can_retry: boolean
  }>
  support_notifications: Array<{
    reply_id: number
    query_id: number
    recipient_name: string
    recipient_email: string
    ticket_subject: string
    message_snippet: string
    delivery_status: string
    delivery_error: string | null
    last_attempt_at: string | null
    attempt_count: number
    can_retry: boolean
  }>
}> {
  return authFetch(ADMIN_ENDPOINTS.FAILED_NOTIFICATIONS(status, limit, offset, sellerPage, supportPage, pageSize))
}

/**
 * Fetch platform-wide merchant products for admin inspection.
 */
export async function getAdminProducts(
  categoryId?: number,
  status?: string,
  moderationStatus?: string,
  search?: string,
  limit = 10,
  offset = 0,
  page?: number,
  sellerId?: number
): Promise<AdminProductsListResponse> {
  return authFetch<AdminProductsListResponse>(
    ADMIN_ENDPOINTS.PRODUCTS(categoryId, status, moderationStatus, search, limit, offset, page, sellerId)
  )
}

export async function getAdminOrders(
  limit = 10,
  offset = 0,
  sellerId?: number,
  status?: string,
  search?: string,
  paymentStatus?: string,
  startDate?: string,
  endDate?: string
): Promise<OrderListResponse> {
  return authFetch<OrderListResponse>(
    ADMIN_ENDPOINTS.ORDERS(status, search, limit, offset, sellerId, paymentStatus, startDate, endDate)
  )
}

export async function getAdminOrder(orderId: number): Promise<OrderResponse> {
  return authFetch<OrderResponse>(ADMIN_ENDPOINTS.ORDER_ITEM(orderId))
}

/**
 * Moderate a merchant product listing (APPROVED or SUSPENDED) with an optional reason.
 */
export async function moderateProduct(
  productId: number,
  payload: AdminProductModerationPayload
): Promise<AdminProductItem> {
  return authFetch<AdminProductItem>(ADMIN_ENDPOINTS.PRODUCT_MODERATE(productId), {
    method: 'PATCH',
    body: JSON.stringify(payload),
  })
}

/**
 * Fetch SKU variants for a specific product for admin inspection.
 */
export async function getAdminProductVariants(productId: number): Promise<AdminProductVariantItem[]> {
  return authFetch<AdminProductVariantItem[]>(ADMIN_ENDPOINTS.PRODUCT_VARIANTS(productId))
}

/**
 * Update a user's account status (ACTIVE or SUSPENDED) with a mandatory reason.
 * Administrative account suspension and reactivation endpoint.
 */
export async function updateSellerAccountStatus(
  userId: number,
  accountStatus: 'ACTIVE' | 'SUSPENDED',
  reason: string
): Promise<{ user_id: number; account_status: string }> {
  return authFetch(ADMIN_ENDPOINTS.ACCOUNT_STATUS(userId), {
    method: 'PATCH',
    body: JSON.stringify({ account_status: accountStatus, reason }),
  })
}

export const updateUserAccountStatus = updateSellerAccountStatus

/**
 * Create a new category.
 */
export async function createAdminCategory(payload: {
  name: string
  slug: string
  description?: string | null
  image_url?: string | null
}): Promise<SellerCategory> {
  return authFetch<SellerCategory>(ADMIN_ENDPOINTS.CATEGORIES, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

/**
 * Update an existing category by ID.
 */
export async function updateAdminCategory(
  id: number,
  payload: {
    name?: string | null
    slug?: string | null
    description?: string | null
    image_url?: string | null
  }
): Promise<SellerCategory> {
  return authFetch<SellerCategory>(ADMIN_ENDPOINTS.CATEGORY_ITEM(id), {
    method: 'PATCH',
    body: JSON.stringify(payload),
  })
}

/**
 * Delete an existing category by ID.
 */
export async function deleteAdminCategory(id: number): Promise<{ message: string; deleted_id: number }> {
  return authFetch<{ message: string; deleted_id: number }>(ADMIN_ENDPOINTS.CATEGORY_ITEM(id), {
    method: 'DELETE',
  })
}

/**
 * Fetch paginated admin audit logs with optional filtering.
 */
export async function getAdminAuditLogs(
  action?: string,
  entityType?: string,
  search?: string,
  limit = 10,
  offset = 0,
  status?: string
): Promise<AdminAuditLogsResponse> {
  return authFetch<AdminAuditLogsResponse>(
    ADMIN_ENDPOINTS.AUDIT_LOGS(action, entityType, search, limit, offset, status)
  )
}

/**
 * Fetch all platform settings.
 */
export async function getAdminPlatformSettings(): Promise<AdminPlatformSettingItem[]> {
  return authFetch<AdminPlatformSettingItem[]>(ADMIN_ENDPOINTS.SETTINGS)
}

/**
 * Update a single platform setting by key.
 */
export async function updateAdminPlatformSetting(
  key: string,
  value: string
): Promise<AdminPlatformSettingItem> {
  return authFetch<AdminPlatformSettingItem>(ADMIN_ENDPOINTS.SETTING_ITEM(key), {
    method: 'PATCH',
    body: JSON.stringify({ value }),
  })
}

/**
 * Admin reviews and sets status on a customer return request (ACCEPTED | REJECTED).
 */
export async function updateAdminReturnStatus(
  returnId: number,
  payload: AdminReturnStatusUpdatePayload
): Promise<{ message: string; id: number; status: string }> {
  return authFetch<{ message: string; id: number; status: string }>(
    ADMIN_ENDPOINTS.RETURN_ITEM(returnId),
    {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }
  )
}

/**
 * Admin reviews and updates status on a customer refund request (APPROVED | PROCESSED | REJECTED).
 */
export async function updateAdminRefundStatus(
  refundId: number,
  payload: AdminRefundStatusUpdatePayload
): Promise<{ message: string; id: number; status: string; notes?: string }> {
  return authFetch<{ message: string; id: number; status: string; notes?: string }>(
    ADMIN_ENDPOINTS.REFUND_ITEM(refundId),
    {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }
  )
}

/**
 * Manually adjust or set inventory stock level for a product.
 */
export async function adjustAdminInventory(
  productId: number,
  payload: AdminInventoryAdjustPayload
): Promise<{
  message: string
  product_id: number
  previous_stock: number
  new_stock: number
  change: number
}> {
  return authFetch(ADMIN_ENDPOINTS.INVENTORY_ADJUST(productId), {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

/**
 * Retrieve paginated audit history of inventory adjustments across the marketplace.
 */
export async function getAdminInventoryAdjustments(
  productId?: number,
  sellerId?: number,
  limit = 10,
  offset = 0
): Promise<AdminInventoryAdjustmentsResponse> {
  return authFetch<AdminInventoryAdjustmentsResponse>(
    ADMIN_ENDPOINTS.INVENTORY_ADJUSTMENTS(productId, sellerId, limit, offset)
  )
}

/**
 * Retrieve paginated list of product reviews for administrative content moderation.
 */
export async function getAdminReviews(
  productId?: number,
  rating?: number,
  search?: string,
  page = 1,
  limit = 10
): Promise<AdminReviewsListResponse> {
  return authFetch<AdminReviewsListResponse>(
    ADMIN_ENDPOINTS.REVIEWS(productId, rating, search, page, limit)
  )
}

/**
 * Moderate a product review (APPROVE, HIDE, or DELETE).
 */
export async function moderateAdminReview(
  reviewId: number,
  payload: AdminReviewModerationPayload
): Promise<AdminReviewItem | { message: string }> {
  return authFetch(ADMIN_ENDPOINTS.REVIEW_MODERATE(reviewId), {
    method: 'PATCH',
    body: JSON.stringify(payload),
  })
}

// ==========================================
// PHASE 3: PROMOTIONAL OFFERS REVIEW
// ==========================================

export async function getAdminOffers(
  status?: string,
  sellerId?: number,
  search?: string,
  limit = 50,
  offset = 0
): Promise<SellerOffersListResponse> {
  return authFetch<SellerOffersListResponse>(ADMIN_ENDPOINTS.OFFERS(status, sellerId, search, limit, offset))
}

export async function getAdminOfferDetail(id: number): Promise<SellerOfferItem> {
  return authFetch<SellerOfferItem>(ADMIN_ENDPOINTS.OFFER_ITEM(id))
}

export async function reviewAdminOffer(
  id: number,
  payload: AdminOfferReviewPayload
): Promise<SellerOfferItem> {
  return authFetch<SellerOfferItem>(ADMIN_ENDPOINTS.REVIEW_OFFER(id), {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function pauseAdminOffer(
  id: number,
  reason: string
): Promise<SellerOfferItem> {
  return authFetch<SellerOfferItem>(ADMIN_ENDPOINTS.PAUSE_OFFER(id), {
    method: 'POST',
    body: JSON.stringify({ reason }),
  })
}

export async function resumeAdminOffer(id: number): Promise<SellerOfferItem> {
  return authFetch<SellerOfferItem>(ADMIN_ENDPOINTS.RESUME_OFFER(id), {
    method: 'POST',
  })
}

export async function endAdminOffer(
  id: number,
  reason: string
): Promise<SellerOfferItem> {
  return authFetch<SellerOfferItem>(ADMIN_ENDPOINTS.END_OFFER(id), {
    method: 'POST',
    body: JSON.stringify({ reason }),
  })
}

export interface SearchSyncDlqItem {
  id: number
  job_id: string
  product_id: number | null
  entity_id: number | null
  action: string
  event_type: string
  status: string
  retry_count: number
  max_retries: number
  last_error: string | null
  failed_at: string | null
  created_at: string | null
  next_retry_at: string | null
}

export interface SearchSyncDlqResponse {
  items: SearchSyncDlqItem[]
  total: number
  page: number
  limit: number
  total_pages: number
  summary: {
    dead_count: number
    pending_count: number
    processing_count: number
    succeeded_count: number
  }
}

export async function getSearchSyncDlq(page = 1, limit = 10): Promise<SearchSyncDlqResponse> {
  return authFetch<SearchSyncDlqResponse>(ADMIN_ENDPOINTS.SEARCH_SYNC_DLQ(page, limit))
}

export async function replaySearchSyncDlqEvent(
  eventId: number
): Promise<{ message: string; id: number; status: string }> {
  return authFetch<{ message: string; id: number; status: string }>(
    ADMIN_ENDPOINTS.SEARCH_SYNC_DLQ_REPLAY(eventId),
    { method: 'POST' }
  )
}

export async function replayAllSearchSyncDlq(): Promise<{ message: string; replayed_count: number }> {
  return authFetch<{ message: string; replayed_count: number }>(
    ADMIN_ENDPOINTS.SEARCH_SYNC_DLQ_REPLAY_ALL,
    { method: 'POST' }
  )
}

