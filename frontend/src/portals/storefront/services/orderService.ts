import { API_BASE_URL, ORDER_ENDPOINTS } from '../../../shared/constants/auth'
import { authorizedFetch, getToken, handleSessionExpired } from '../../../shared/services/authService'
import type {
  CheckoutSummaryResponse,
  OrderCreatePayload,
  OrderResponse,
  OrderListResponse,
  DirectBuyItem,
} from '../types/order'

export type ReturnRequestType = 'RETURN' | 'EXCHANGE' | 'REPLACEMENT'

export interface ReturnVariantOption {
  id: number
  title: string
  sku: string
  price: number
  stock_quantity: number
  attributes: Record<string, unknown>
}

export interface BuyerReturnPickup {
  pickup_mode?: string | null
  pickup_name?: string | null
  pickup_phone?: string | null
  pickup_address?: string | null
  pickup_city?: string | null
  pickup_state?: string | null
  pickup_pincode?: string | null
  scheduled_at?: string | null
  courier_name?: string | null
  tracking_number?: string | null
  tracking_url?: string | null
  status?: string | null
}

export interface BuyerReturnRequest {
  id: number
  order_item_id: number
  order_id: number
  product_name: string
  quantity: number
  reason: string
  request_type: ReturnRequestType
  status: string
  price_difference_amount?: number | null
  price_difference_status?: string | null
  seller_notes?: string | null
  pickup_status: string
  pickup?: BuyerReturnPickup | null
  inspection_passed?: boolean | null
  inspection_notes?: string | null
  replacement_carrier_name?: string | null
  replacement_tracking_number?: string | null
  replacement_tracking_url?: string | null
  replacement_dispatched_at?: string | null
  evidence_urls?: string[]
  tracking_events?: Array<{
    status: string
    description: string
    location?: string | null
    created_at: string
  }>
  refunds?: Array<{ id: number; amount: number; status: string; notes?: string | null }>
}

export interface ReturnRequestPayload {
  request_type: ReturnRequestType
  reason: string
  quantity: number
  requested_variant_id?: number
  evidence_urls?: string[]
}

async function authFetch<T>(url: string, options: RequestInit = {}): Promise<T> {
  const token = getToken()
  if (!token) {
    throw new Error('Please sign in to view your orders.')
  }

  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...((options.headers as Record<string, string>) || {}),
  }
  headers['Authorization'] = `Bearer ${token}`

  const cleanBase = (API_BASE_URL || '').replace(/\/+$/, '')
  const resolvedUrl = url.startsWith('http://') || url.startsWith('https://')
    ? url
    : `${cleanBase}/${url.replace(/^\/+/, '')}`

  const res = await authorizedFetch(resolvedUrl, { ...options, headers })
  if (res.status === 401) {
    handleSessionExpired()
  }
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}))
    const msg = errorData.detail || errorData.message || 'Order operation failed'
    throw new Error(typeof msg === 'string' ? msg : JSON.stringify(msg))
  }
  return res.json()
}

export async function fetchCheckoutSummary(params: {
  address_id?: number | null
  direct_buy_item?: DirectBuyItem | null
  shipping_pincode?: string
}): Promise<CheckoutSummaryResponse> {
  return authFetch<CheckoutSummaryResponse>(ORDER_ENDPOINTS.CHECKOUT_SUMMARY, {
    method: 'POST',
    body: JSON.stringify(params),
  })
}

export async function submitOrder(payload: OrderCreatePayload): Promise<OrderResponse> {
  return authFetch<OrderResponse>(ORDER_ENDPOINTS.CREATE, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function fetchBuyerOrders(page = 1, limit = 10): Promise<OrderListResponse> {
  return authFetch<OrderListResponse>(ORDER_ENDPOINTS.LIST(page, limit))
}

export async function fetchOrderDetail(orderId: number): Promise<OrderResponse> {
  return authFetch<OrderResponse>(ORDER_ENDPOINTS.ITEM(orderId))
}

export async function cancelOrder(orderId: number, reason?: string): Promise<OrderResponse> {
  return authFetch<OrderResponse>(ORDER_ENDPOINTS.CANCEL(orderId), {
    method: 'POST',
    body: JSON.stringify({ reason: reason || 'Cancelled by buyer' }),
  })
}

export async function submitOrderItemReturn(
  orderItemId: number,
  reason: string,
  quantity = 1,
  requestType: ReturnRequestType = 'RETURN',
  requestedVariantId?: number,
  evidenceUrls: string[] = []
): Promise<{ message: string; request_id: number }> {
  return authFetch<{ message: string; request_id: number }>(ORDER_ENDPOINTS.RETURN_ITEM(orderItemId), {
    method: 'POST',
    body: JSON.stringify({
      request_type: requestType,
      reason,
      quantity,
      requested_variant_id: requestedVariantId,
      evidence_urls: evidenceUrls,
    }),
  })
}

export async function fetchExchangeOptions(orderItemId: number): Promise<ReturnVariantOption[]> {
  return authFetch<ReturnVariantOption[]>(ORDER_ENDPOINTS.RETURN_OPTIONS(orderItemId))
}

export async function uploadReturnEvidence(file: File): Promise<{ image_url: string }> {
  const token = getToken()
  const headers: Record<string, string> = {}
  if (token) headers.Authorization = `Bearer ${token}`
  const body = new FormData()
  body.append('file', file)
  const response = await authorizedFetch(ORDER_ENDPOINTS.RETURN_EVIDENCE, { method: 'POST', headers, body })
  if (!response.ok) {
    const data = await response.json().catch(() => ({}))
    throw new Error(data.detail || 'Evidence upload failed')
  }
  return response.json()
}

export async function fetchBuyerReturnRequests(): Promise<{ total: number; requests: BuyerReturnRequest[] }> {
  return authFetch<{ total: number; requests: BuyerReturnRequest[] }>(ORDER_ENDPOINTS.RETURNS)
}

export const orderService = {
  fetchCheckoutSummary,
  getCheckoutSummary: fetchCheckoutSummary,
  submitOrder,
  createOrder: submitOrder,
  fetchBuyerOrders,
  getMyOrders: fetchBuyerOrders,
  fetchOrderDetail,
  cancelOrder,
  submitOrderItemReturn,
  fetchExchangeOptions,
  uploadReturnEvidence,
  fetchBuyerReturnRequests,
  requestReturn: submitOrderItemReturn,
}
