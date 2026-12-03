import { API_BASE_URL, PUBLIC_ENDPOINTS } from '../../../shared/constants/auth'
import type {
  PublicProduct,
  PublicProductsResponse,
  StorefrontCategory,
  SearchProductsParams,
  SearchProductsResponse,
  DeliveryCheckResult,
  ProductInquiry,
  SimilarProductsResponse,
  AICompareResponse,
  ProductAskAIResponse,
} from '../types/product'

/**
 * Resolves a category cover image from genuine database records.
 * If no image URL was registered in the database, returns an empty string
 * allowing the UI to render a clean, modern category placeholder without mock stock imagery.
 */
export function getCategoryCoverImage(_slug: string, imageUrl?: string | null): string {
  if (imageUrl && imageUrl.trim()) {
    return resolveProductImageUrl(imageUrl)
  }
  return ''
}

/**
 * Dynamically resolves storefront categories using genuine server categories combined with
 * any additional categories discovered on active database products.
 */
export function deriveStorefrontCategories(
  products: PublicProduct[],
  baseCategories: StorefrontCategory[] = []
): StorefrontCategory[] {
  const isTestCategory = (name?: string, slug?: string) => {
    const n = (name || '').toLowerCase()
    const s = (slug || '').toLowerCase()
    return n.includes('test') || s.includes('test')
  }

  const map = new Map<number, StorefrontCategory>(
    baseCategories
      .filter((cat) => !isTestCategory(cat.name, cat.slug))
      .map((cat) => [cat.id, { ...cat }])
  )

  for (const product of products) {
    if (product.category_id && !map.has(product.category_id)) {
      const name = product.category_name || product.category || `Category ${product.category_id}`
      const slug = name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/(^-|-$)/g, '')
      if (isTestCategory(name, slug)) {
        continue
      }
      map.set(product.category_id, {
        id: product.category_id,
        name,
        slug,
        image: getCategoryCoverImage(slug),
        product_count: undefined,
      })
    }
  }

  return Array.from(map.values()).sort((a, b) => a.id - b.id)
}

/**
 * Calculates dynamic product count for each category from the currently loaded products.
 */
export function calculateCategoryCounts(products: PublicProduct[]): Record<number, number> {
  const counts: Record<number, number> = {}
  for (const product of products) {
    if (product.category_id) {
      counts[product.category_id] = (counts[product.category_id] || 0) + 1
    }
  }
  return counts
}

/**
 * Formats product count string, e.g. "1 Product" vs "3 Products" vs "0 Products".
 */
export function formatProductCount(count: number): string {
  if (count === 1) return '1 Product'
  return `${count} Products`
}

/**
 * Normalizes and resolves a product image URL.
 * Supports absolute external URLs, data URLs, and relative local paths (e.g. /uploads/products/...)
 */
export function resolveProductImageUrl(url?: string | null): string {
  if (!url) return ''
  const trimmed = url.trim()
  if (trimmed.startsWith('http://') || trimmed.startsWith('https://') || trimmed.startsWith('data:')) {
    return trimmed
  }
  const cleanBase = API_BASE_URL.replace(/\/+$/, '')
  const cleanPath = trimmed.startsWith('/') ? trimmed : `/${trimmed}`
  return `${cleanBase}${cleanPath}`
}

// Concurrent in-flight request deduplication maps.
// Prevents duplicate HTTP requests when multiple components mount simultaneously
// or during React StrictMode mount/remount cycles.
// Entries are deleted as soon as the request settles (succeeds or fails),
// ensuring no unnecessary global caching and guaranteeing fresh data on intentional refresh.
const inFlightPublicProductRequests = new Map<string, Promise<PublicProductsResponse>>()
const inFlightProductDetailRequests = new Map<string | number, Promise<PublicProduct>>()
const inFlightSearchRequests = new Map<string, Promise<SearchProductsResponse>>()

/**
 * Wraps a shared underlying network promise with an individual caller's AbortSignal.
 * If the individual caller unmounts or aborts, their local promise rejects with AbortError,
 * while the shared network request completes undisturbed for other concurrent subscribers
 * (such as React StrictMode double mounts or sibling components).
 */
function wrapWithSignal<T>(sharedPromise: Promise<T>, signal?: AbortSignal): Promise<T> {
  if (!signal) return sharedPromise
  if (signal.aborted) {
    return Promise.reject(new DOMException('Aborted', 'AbortError'))
  }
  return new Promise<T>((resolve, reject) => {
    const onAbort = () => {
      signal.removeEventListener('abort', onAbort)
      reject(new DOMException('Aborted', 'AbortError'))
    }
    signal.addEventListener('abort', onAbort)
    sharedPromise
      .then((data) => {
        signal.removeEventListener('abort', onAbort)
        resolve(data)
      })
      .catch((err) => {
        signal.removeEventListener('abort', onAbort)
        reject(err)
      })
  })
}

let inFlightCategoriesRequest: Promise<StorefrontCategory[]> | null = null

/**
 * Fetches all live active product categories from the public catalog API.
 * Automatically deduplicates identical concurrent in-flight requests.
 * Returns genuine database categories only; never fabricates dummy categories on network failure.
 */
export async function fetchPublicCategories(signal?: AbortSignal): Promise<StorefrontCategory[]> {
  if (!inFlightCategoriesRequest) {
    inFlightCategoriesRequest = fetch(PUBLIC_ENDPOINTS.CATEGORIES)
      .then(async (res) => {
        if (!res.ok) {
          throw new Error(`Failed to load categories: HTTP ${res.status}`)
        }
        const data = await res.json()
        if (!Array.isArray(data)) {
          return []
        }
        return data.map((item: { id: number; name: string; slug: string; description?: string | null; image_url?: string | null; product_count?: number }) => ({
          id: item.id,
          name: item.name,
          slug: item.slug,
          description: item.description || undefined,
          image: getCategoryCoverImage(item.slug, item.image_url),
          product_count: typeof item.product_count === 'number' ? item.product_count : undefined,
        }))
      })
      .finally(() => {
        inFlightCategoriesRequest = null
      })
  }

  return wrapWithSignal(inFlightCategoriesRequest, signal)
}

/**
 * Fetches active products published by approved sellers from the public catalog API with full pagination metadata.
 * Does not require authentication or buyer login.
 * Automatically deduplicates identical concurrent in-flight requests.
 */
export async function fetchPublicProductsResponse(
  options?: {
    categoryId?: number
    search?: string
    limit?: number
    offset?: number
    page?: number
  },
  signal?: AbortSignal
): Promise<PublicProductsResponse> {
  const url = PUBLIC_ENDPOINTS.PRODUCTS(
    options?.categoryId,
    options?.search,
    options?.limit,
    options?.offset,
    options?.page
  )

  if (signal?.aborted) {
    throw new DOMException('Aborted', 'AbortError')
  }

  // Deduplicate identical concurrent in-flight requests without binding the underlying fetch
  // to an individual caller's transient AbortSignal.
  let sharedPromise = inFlightPublicProductRequests.get(url)
  if (!sharedPromise) {
    sharedPromise = (async (): Promise<PublicProductsResponse> => {
      const response = await fetch(url, {
        method: 'GET',
        headers: {
          Accept: 'application/json',
        },
      })

      if (!response.ok) {
        let errorMessage = `Failed to load products (HTTP ${response.status})`
        try {
          const errorData = await response.json()
          if (errorData?.detail) {
            errorMessage = typeof errorData.detail === 'string' ? errorData.detail : JSON.stringify(errorData.detail)
          }
        } catch {
          // Fallback to HTTP status message
        }
        throw new Error(errorMessage)
      }

      const data: PublicProductsResponse | PublicProduct[] = await response.json()
      if (Array.isArray(data)) {
        return {
          total: data.length,
          total_count: data.length,
          current_page: options?.page || 1,
          page_size: options?.limit || 20,
          total_pages: Math.max(1, Math.ceil(data.length / (options?.limit || 20))),
          products: data,
        }
      }
      return {
        total: data.total || 0,
        total_count: data.total_count ?? data.total ?? 0,
        current_page: data.current_page || 1,
        page_size: data.page_size || 20,
        total_pages: data.total_pages || 1,
        products: data.products || [],
      }
    })()

    inFlightPublicProductRequests.set(url, sharedPromise)
    sharedPromise
      .finally(() => {
        inFlightPublicProductRequests.delete(url)
      })
      .catch(() => {})
  }

  return wrapWithSignal(sharedPromise, signal)
}

/**
 * Fetches active products published by approved sellers from the public catalog API.
 * Does not require authentication or buyer login.
 */
export async function fetchPublicProducts(
  options?: {
    categoryId?: number
    search?: string
    limit?: number
    offset?: number
    page?: number
  },
  signal?: AbortSignal
): Promise<PublicProduct[]> {
  const res = await fetchPublicProductsResponse(options, signal)
  return res.products
}

/**
 * Fetches public details for a single active product by ID.
 * Returns HTTP 404 error if nonexistent, suspended, or belonging to an unapproved seller.
 * Automatically deduplicates concurrent requests for the same product ID.
 */
export async function fetchProductById(id: number | string, signal?: AbortSignal): Promise<PublicProduct> {
  if (signal?.aborted) {
    throw new DOMException('Aborted', 'AbortError')
  }

  let sharedPromise = inFlightProductDetailRequests.get(id)
  if (!sharedPromise) {
    const url = PUBLIC_ENDPOINTS.PRODUCT_DETAIL(id)

    sharedPromise = (async (): Promise<PublicProduct> => {
      const response = await fetch(url, {
        method: 'GET',
        headers: {
          Accept: 'application/json',
        },
      })

      if (!response.ok) {
        let errorMessage = `Product not found (HTTP ${response.status})`
        try {
          const errorData = await response.json()
          if (errorData?.detail) {
            errorMessage = typeof errorData.detail === 'string' ? errorData.detail : JSON.stringify(errorData.detail)
          }
        } catch {
          // Fallback
        }
        throw new Error(errorMessage)
      }

      const data: PublicProduct = await response.json()
      return data
    })()

    inFlightProductDetailRequests.set(id, sharedPromise)
    sharedPromise
      .finally(() => {
        inFlightProductDetailRequests.delete(id)
      })
      .catch(() => {})
  }

  return wrapWithSignal(sharedPromise, signal)
}

/**
 * Searches marketplace products using the dedicated Meilisearch-powered search API
 * with transparent PostgreSQL fallback.
 * Supports keyword search, typo-tolerance, category/price/stock/seller filtering, sorting, and pagination.
 * Automatically deduplicates concurrent identical search queries.
 */
export async function searchProducts(
  params?: SearchProductsParams,
  signal?: AbortSignal
): Promise<SearchProductsResponse> {
  const url = PUBLIC_ENDPOINTS.SEARCH_PRODUCTS(params)

  if (signal?.aborted) {
    throw new DOMException('Aborted', 'AbortError')
  }

  let sharedPromise = inFlightSearchRequests.get(url)
  if (!sharedPromise) {
    sharedPromise = (async (): Promise<SearchProductsResponse> => {
      const response = await fetch(url, {
        method: 'GET',
        headers: {
          Accept: 'application/json',
        },
      })

      if (!response.ok) {
        let errorMessage = `Search request failed (HTTP ${response.status})`
        try {
          const errorData = await response.json()
          if (errorData?.detail) {
            errorMessage =
              typeof errorData.detail === 'string'
                ? errorData.detail
                : JSON.stringify(errorData.detail)
          }
        } catch {
          // Fallback
        }
        throw new Error(errorMessage)
      }

      const data: SearchProductsResponse = await response.json()
      return data
    })()

    inFlightSearchRequests.set(url, sharedPromise)
    sharedPromise
      .finally(() => {
        inFlightSearchRequests.delete(url)
      })
      .catch(() => {})
  }

  return wrapWithSignal(sharedPromise, signal)
}

/**
 * Checks Indian postal pincode delivery serviceability, estimated delivery date, and COD eligibility for a product.
 */
export async function checkProductDelivery(
  productId: number,
  pincode: string
): Promise<DeliveryCheckResult> {
  const url = `${API_BASE_URL}/api/products/${productId}/check-delivery`
  const res = await fetch(url, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    body: JSON.stringify({ pincode: pincode.trim() }),
  })

  if (!res.ok) {
    const data = await res.json().catch(() => null)
    let msg = `Delivery check failed (HTTP ${res.status})`
    if (data?.detail) {
      msg = typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail)
    }
    throw new Error(msg)
  }

  return (await res.json()) as DeliveryCheckResult
}

/**
 * Fetches public questions and store answers for a product.
 */
export async function fetchProductInquiries(productId: number): Promise<ProductInquiry[]> {
  const url = `${API_BASE_URL}/api/products/${productId}/inquiries`
  const res = await fetch(url, {
    method: 'GET',
    headers: {
      Accept: 'application/json',
    },
  })

  if (!res.ok) {
    const data = await res.json().catch(() => null)
    const message = typeof data?.detail === 'string'
      ? data.detail
      : `Unable to load product inquiries (HTTP ${res.status})`
    throw new Error(message)
  }

  const data = await res.json()
  return (data?.inquiries || []) as ProductInquiry[]
}

/**
 * Fetches semantically similar products for a product using Ollama nomic-embed-text embeddings.
 */
export async function fetchSimilarProducts(
  productId: number,
  limit: number = 8
): Promise<SimilarProductsResponse> {
  const url = `${API_BASE_URL}/api/products/${productId}/similar?limit=${limit}`
  const res = await fetch(url, {
    method: 'GET',
    headers: {
      Accept: 'application/json',
    },
  })

  if (!res.ok) {
    const data = await res.json().catch(() => null)
    const message = typeof data?.detail === 'string'
      ? data.detail
      : `Unable to load similar products (HTTP ${res.status})`
    throw new Error(message)
  }

  return (await res.json()) as SimilarProductsResponse
}

export interface PickedForYouResponse {
  items: PublicProduct[]
  source: 'hybrid' | 'recent_views' | 'account_history' | 'none'
  is_semantic: boolean
}

/**
 * Fetches personalized 'Picked For You' products based on recent views + Cart/Wishlist/Orders embeddings.
 */
export async function fetchPickedForYouProducts(params: {
  recentIds: number[]
  excludeId?: number
  limit?: number
  token?: string | null
}): Promise<PickedForYouResponse> {
  const qs = new URLSearchParams()
  if (params.recentIds.length > 0) {
    qs.set('recent_ids', params.recentIds.join(','))
  }
  if (params.excludeId !== undefined) {
    qs.set('exclude_id', String(params.excludeId))
  }
  qs.set('limit', String(params.limit ?? 10))

  const headers: Record<string, string> = { Accept: 'application/json' }
  if (params.token) {
    headers.Authorization = `Bearer ${params.token}`
  }

  const res = await fetch(`${API_BASE_URL}/api/products/recommendations/picked-for-you?${qs.toString()}`, {
    method: 'GET',
    headers,
  })
  if (!res.ok) {
    return { items: [], source: 'none', is_semantic: false }
  }
  return (await res.json()) as PickedForYouResponse
}

export async function fetchProductAICompare(
  productId: number,
  compareIds?: number[]
): Promise<AICompareResponse> {
  const res = await fetch(PUBLIC_ENDPOINTS.PRODUCT_AI_COMPARE(productId, compareIds), {
    method: 'GET',
    headers: { Accept: 'application/json' },
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || `Failed to load AI comparison (HTTP ${res.status})`)
  }
  return (await res.json()) as AICompareResponse
}

export async function askProductAI(productId: number, question: string): Promise<ProductAskAIResponse> {
  const res = await fetch(PUBLIC_ENDPOINTS.PRODUCT_ASK_AI(productId), {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    body: JSON.stringify({ question }),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || `Failed to get AI answer (HTTP ${res.status})`)
  }
  return (await res.json()) as ProductAskAIResponse
}


