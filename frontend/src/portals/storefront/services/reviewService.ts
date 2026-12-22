/**
 * MarketHub Product Reviews & Ratings API Service
 */

import { API_BASE_URL } from '../../../shared/constants/auth'
import { authorizedFetch, handleSessionExpired } from '../../../shared/services/authService'

export interface ProductReviewItem {
  id: number
  product_id: number
  user_id?: number | null
  user_name: string
  rating: number // 1 to 5
  title: string
  comment: string
  verified_purchase: boolean
  helpful_count: number
  has_voted_helpful?: boolean
  seller_response?: string | null
  seller_response_at?: string | null
  created_at?: string | null
  updated_at?: string | null
}

export interface ProductReviewsSummary {
  product_id: number
  average_rating: number
  total_reviews: number
  rating_distribution: Record<string, number>
  user_review?: ProductReviewItem | null
  can_review?: boolean
  is_verified_purchaser?: boolean
  reviews: ProductReviewItem[]
}

export interface ReviewCreatePayload {
  rating: number
  title: string
  comment: string
}

export interface ReviewUpdatePayload {
  rating?: number
  title?: string
  comment?: string
}

export interface VoteHelpfulResponse {
  message: string
  helpful_count: number
  voted: boolean
}

export async function fetchProductReviews(
  productId: number,
  token?: string | null
): Promise<ProductReviewsSummary> {
  const url = `${API_BASE_URL}/api/products/${productId}/reviews`
  const headers: Record<string, string> = {
    Accept: 'application/json',
  }
  if (token) {
    headers['Authorization'] = `Bearer ${token}`
  }

  const res = token ? await authorizedFetch(url, { headers }) : await fetch(url, { headers })

  if (res.status === 401 && token) handleSessionExpired()
  if (!res.ok) {
    throw new Error(`Failed to load product reviews (Status ${res.status})`)
  }

  return (await res.json()) as ProductReviewsSummary
}

export async function submitProductReview(
  productId: number,
  payload: ReviewCreatePayload,
  token?: string | null
): Promise<ProductReviewItem> {
  const url = `${API_BASE_URL}/api/products/${productId}/reviews`
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    Accept: 'application/json',
  }

  if (token) {
    headers['Authorization'] = `Bearer ${token}`
  }

  const res = token
    ? await authorizedFetch(url, {
        method: 'POST',
        headers,
        body: JSON.stringify(payload),
      })
    : await fetch(url, {
        method: 'POST',
        headers,
        body: JSON.stringify(payload),
      })

  if (res.status === 401 && token) handleSessionExpired()
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}))

    let message = 'Unable to submit your review. Please try again.'

    if (typeof errorData.detail === 'string') {
      message = errorData.detail
    } else if (Array.isArray(errorData.detail)) {
      const error = errorData.detail[0]

      if (error?.type === 'string_too_short' && error?.loc?.includes('comment')) {
        message = 'Please add at least 5 characters in your detailed feedback.'
      } else if (error?.loc?.includes('rating')) {
        message = 'Please select a valid rating between 1 and 5 stars.'
      } else if (error?.loc?.includes('title')) {
        message = 'Please enter a valid review headline.'
      } else if (error?.msg) {
        message = error.msg
      }
    }

    throw new Error(message)
  }

  return (await res.json()) as ProductReviewItem
}

export async function updateProductReview(
  productId: number,
  reviewId: number,
  payload: ReviewUpdatePayload,
  token: string
): Promise<ProductReviewItem> {
  const url = `${API_BASE_URL}/api/products/${productId}/reviews/${reviewId}`
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    Accept: 'application/json',
    Authorization: `Bearer ${token}`,
  }

  const res = await authorizedFetch(url, {
    method: 'PUT',
    headers,
    body: JSON.stringify(payload),
  })

  if (res.status === 401) handleSessionExpired()
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}))
    const detail = typeof errorData.detail === 'string' ? errorData.detail : 'Failed to update review'
    throw new Error(detail)
  }

  return (await res.json()) as ProductReviewItem
}

export async function deleteProductReview(
  productId: number,
  reviewId: number,
  token: string
): Promise<{ message: string }> {
  const url = `${API_BASE_URL}/api/products/${productId}/reviews/${reviewId}`
  const headers: Record<string, string> = {
    Accept: 'application/json',
    Authorization: `Bearer ${token}`,
  }

  const res = await authorizedFetch(url, {
    method: 'DELETE',
    headers,
  })

  if (res.status === 401) handleSessionExpired()
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}))
    const detail = typeof errorData.detail === 'string' ? errorData.detail : 'Failed to delete review'
    throw new Error(detail)
  }

  return (await res.json()) as { message: string }
}

export async function voteReviewHelpful(
  productId: number,
  reviewId: number,
  token: string
): Promise<VoteHelpfulResponse> {
  const url = `${API_BASE_URL}/api/products/${productId}/reviews/${reviewId}/helpful`
  const res = await authorizedFetch(url, {
    method: 'POST',
    headers: {
      Accept: 'application/json',
      Authorization: `Bearer ${token}`,
    },
  })

  if (res.status === 401) handleSessionExpired()
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}))
    const detail = typeof errorData.detail === 'string' ? errorData.detail : 'Failed to record helpful vote'
    throw new Error(detail)
  }

  return (await res.json()) as VoteHelpfulResponse
}
