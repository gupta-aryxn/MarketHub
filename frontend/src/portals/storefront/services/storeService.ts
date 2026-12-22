import { STORE_ENDPOINTS } from '../../../shared/constants/auth'
import { authorizedFetch, getToken } from '../../../shared/services/authService'
import type { PublicStoreProfile } from '../types/order'

async function authFetch<T>(url: string, options: RequestInit = {}): Promise<T> {
  const token = getToken()
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...((options.headers as Record<string, string>) || {}),
  }
  if (token) {
    headers['Authorization'] = `Bearer ${token}`
  }

  const res = await authorizedFetch(url, { ...options, headers })
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}))
    const msg = errorData.detail || errorData.message || 'Request failed'
    throw new Error(typeof msg === 'string' ? msg : JSON.stringify(msg))
  }
  return res.json()
}

export async function getPublicStoreProfile(sellerId: number | string): Promise<PublicStoreProfile> {
  const res = await fetch(STORE_ENDPOINTS.PUBLIC_PROFILE(sellerId))
  if (!res.ok) {
    throw new Error('Merchant store not found or unavailable')
  }
  return res.json()
}

export async function updateSellerStore(payload: {
  shop_name?: string
  logo_url?: string
  banner_url?: string
  business_description?: string
}): Promise<{ message: string; shop_name?: string; logo_url?: string; banner_url?: string }> {
  return authFetch(STORE_ENDPOINTS.UPDATE_STORE, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  })
}

export interface SellerAnalyticsData {
  total_sales: number
  total_orders: number
  average_order_value: number
  total_products: number
  active_products: number
  low_stock_products: number
  out_of_stock_products: number
  pending_orders: number
  processing_orders: number
  shipped_orders: number
  delivered_orders: number
  cancelled_orders: number
  pending_returns: number
}

export async function getSellerAnalytics(): Promise<SellerAnalyticsData> {
  return authFetch<SellerAnalyticsData>(STORE_ENDPOINTS.ANALYTICS)
}

export const storeService = {
  getPublicStoreProfile,
  updateSellerStore,
  getSellerAnalytics,
}
