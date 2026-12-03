/**
 * MarketHub Public Deals Service
 * Authoritative deal retrieval for Storefront & /deals page.
 */

import { API_BASE_URL } from '../../../shared/constants/auth'
import type { PublicDealsResponse } from '../../seller/types'

export interface DealFilterParams {
  category_id?: number
  min_discount?: number
  min_price?: number
  max_price?: number
  search?: string
  sort_by?: 'discount_desc' | 'price_asc' | 'newest'
  limit?: number
  offset?: number
}

export async function getPublicDeals(params: DealFilterParams = {}): Promise<PublicDealsResponse> {
  const query = new URLSearchParams()
  if (params.category_id !== undefined) query.set('category_id', String(params.category_id))
  if (params.min_discount !== undefined) query.set('min_discount', String(params.min_discount))
  if (params.min_price !== undefined) query.set('min_price', String(params.min_price))
  if (params.max_price !== undefined) query.set('max_price', String(params.max_price))
  if (params.search && params.search.trim()) query.set('search', params.search.trim())
  if (params.sort_by) query.set('sort_by', params.sort_by)
  if (params.limit !== undefined) query.set('limit', String(params.limit))
  if (params.offset !== undefined) query.set('offset', String(params.offset))

  const url = `${API_BASE_URL}/api/deals${query.toString() ? `?${query.toString()}` : ''}`
  const res = await fetch(url)
  if (!res.ok) {
    const errorData = await res.json().catch(() => null)
    throw new Error(errorData?.detail || `Failed to fetch deals (${res.status})`)
  }
  return res.json()
}
