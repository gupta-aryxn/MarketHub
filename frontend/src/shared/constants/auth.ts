export const AUTH_TOKEN_KEY = 'markethub_auth_token'

/**
 * Resolves the API base URL dynamically:
 * - When accessed locally (localhost or 127.0.0.1), preserves standard localhost development pointing to http://127.0.0.1:8000.
 * - When accessed across the LAN (e.g. http://192.168.0.101:5173), dynamically routes API requests
 *   to the backend on the same host machine (http://192.168.0.101:8000) or configured LAN URL.
 */
export function getApiBaseUrl(): string {
  const configured = (import.meta.env.VITE_API_BASE_URL || import.meta.env.VITE_API_URL)?.trim()

  if (typeof window !== 'undefined' && window.location) {
    const { hostname, protocol } = window.location
    const isLoopback = hostname === 'localhost' || hostname === '127.0.0.1' || hostname === '::1'

    if (isLoopback) {
      if (configured && (configured.includes('localhost') || configured.includes('127.0.0.1'))) {
        return configured.replace(/\/+$/, '')
      }
      return 'http://127.0.0.1:8000'
    }

    // Accessed via LAN IP / network host
    // If configured with an explicit matching host or external non-IP domain, use configured value
    if (configured && !configured.includes('localhost') && !configured.includes('127.0.0.1')) {
      try {
        const parsed = new URL(configured)
        if (parsed.hostname === hostname || !/^\d+\.\d+\.\d+\.\d+$/.test(parsed.hostname)) {
          return configured.replace(/\/+$/, '')
        }
      } catch {
        // Fallback to dynamic host
      }
    }

    // If configured URL is empty or points to localhost, rewrite host to match the accessed LAN hostname
    return `${protocol}//${hostname}:8000`
  }

  // Non-browser fallback (SSR, tests, build)
  return (configured || (import.meta.env.DEV ? 'http://127.0.0.1:8000' : '')).replace(/\/+$/, '')
}

export const API_BASE_URL = getApiBaseUrl().replace(/\/+$/, '')

export const AUTH_ENDPOINTS = {
  SIGNUP: `${API_BASE_URL}/api/auth/signup`,
  LOGIN: `${API_BASE_URL}/api/auth/login`,
  GOOGLE: `${API_BASE_URL}/api/auth/google`,
  ME: `${API_BASE_URL}/api/auth/me`,
  REFRESH: `${API_BASE_URL}/api/auth/refresh`,
  LOGOUT: `${API_BASE_URL}/api/auth/logout`,
} as const

export const USER_ENDPOINTS = {
  PROFILE: `${API_BASE_URL}/api/user/profile`,
  PICTURE: `${API_BASE_URL}/api/user/profile-picture`,
  EMAIL_REQUEST: `${API_BASE_URL}/api/user/email/request-update`,
  EMAIL_VERIFY: `${API_BASE_URL}/api/user/email/verify-update`,
  PHONE_REQUEST: `${API_BASE_URL}/api/user/phone/request-update`,
  PHONE_VERIFY: `${API_BASE_URL}/api/user/phone/verify-update`,
  CHANGE_PASSWORD: `${API_BASE_URL}/api/user/change-password`,
  LOGOUT_ALL: `${API_BASE_URL}/api/user/logout-all-devices`,
  PREFERENCES: `${API_BASE_URL}/api/user/notification-preferences`,
  DELETE_PRECHECK: `${API_BASE_URL}/api/user/delete-account/precheck`,
  DELETE_ACCOUNT: `${API_BASE_URL}/api/user/delete-account`,
} as const

export const SUPPORT_ENDPOINTS = {
  SUBMIT: `${API_BASE_URL}/api/support/queries`,
} as const

export const PUBLIC_ENDPOINTS = {
  CATEGORIES: `${API_BASE_URL}/api/categories`,
  PRODUCTS: (categoryId?: number, search?: string, limit = 12, offset = 0, page?: number) => {
    const params = new URLSearchParams()
    if (categoryId) params.append('category_id', String(categoryId))
    if (search && search.trim()) params.append('search', search.trim())
    if (page !== undefined && page > 0) params.append('page', String(page))
    params.append('limit', String(limit))
    params.append('offset', String(offset))
    return `${API_BASE_URL}/api/products?${params.toString()}`
  },
  PRODUCT_DETAIL: (productId: number | string) => `${API_BASE_URL}/api/products/${productId}`,
  PRODUCT_AI_COMPARE: (productId: number | string, compareIds?: number[]) => {
    const base = `${API_BASE_URL}/api/products/${productId}/ai-compare`
    if (compareIds && compareIds.length > 0) {
      return `${base}?compare_ids=${encodeURIComponent(compareIds.join(','))}`
    }
    return base
  },
  PRODUCT_ASK_AI: (productId: number | string) => `${API_BASE_URL}/api/products/${productId}/ask-ai`,
  SEARCH_PRODUCTS: (params?: {
    q?: string
    categoryId?: number
    minPrice?: number
    maxPrice?: number
    inStock?: boolean
    sellerId?: number
    sort?: string
    page?: number
    limit?: number
    suggest?: boolean
  }) => {
    const searchParams = new URLSearchParams()
    if (params?.q && params.q.trim()) searchParams.append('q', params.q.trim())
    if (params?.categoryId !== undefined && params.categoryId !== null) {
      searchParams.append('category_id', String(params.categoryId))
    }
    if (params?.minPrice !== undefined && params.minPrice !== null && !isNaN(params.minPrice)) {
      searchParams.append('min_price', String(params.minPrice))
    }
    if (params?.maxPrice !== undefined && params.maxPrice !== null && !isNaN(params.maxPrice)) {
      searchParams.append('max_price', String(params.maxPrice))
    }
    if (params?.inStock !== undefined && params.inStock !== null) {
      searchParams.append('in_stock', String(params.inStock))
    }
    if (params?.sellerId !== undefined && params.sellerId !== null) {
      searchParams.append('seller_id', String(params.sellerId))
    }
    if (params?.sort && params.sort.trim()) {
      searchParams.append('sort', params.sort.trim())
    }
    if (params?.page !== undefined && params.page !== null) {
      searchParams.append('page', String(params.page))
    }
    if (params?.limit !== undefined && params.limit !== null) {
      searchParams.append('limit', String(params.limit))
    } else {
      searchParams.append('limit', '12')
    }
    if (params?.suggest) {
      searchParams.append('suggest', 'true')
    }
    const qs = searchParams.toString()
    return `${API_BASE_URL}/api/search/products${qs ? `?${qs}` : ''}`
  },
} as const

export const SELLER_ENDPOINTS = {
  REGISTER: `${API_BASE_URL}/api/seller/register`,
  DRAFT: `${API_BASE_URL}/api/seller/draft`,
  APPLY: `${API_BASE_URL}/api/seller/apply`,
  STATUS: `${API_BASE_URL}/api/seller/application-status`,
  DASHBOARD: `${API_BASE_URL}/api/seller/dashboard`,
  OVERVIEW_STATS: `${API_BASE_URL}/api/seller/overview-stats`,
  CATEGORIES: `${API_BASE_URL}/api/seller/categories`,
  PROFILE: `${API_BASE_URL}/api/seller/profile`,
  STORE: `${API_BASE_URL}/api/seller/store`,
  UPLOAD_IMAGE: `${API_BASE_URL}/api/seller/upload-image`,

  // Offers & Deals
  OFFERS: (status?: string, productId?: number, search?: string, limit = 50, offset = 0) => {
    const params = new URLSearchParams()
    if (status && status !== 'ALL') params.append('status', status)
    if (productId) params.append('product_id', String(productId))
    if (search && search.trim()) params.append('search', search.trim())
    params.append('limit', String(limit))
    params.append('offset', String(offset))
    return `${API_BASE_URL}/api/seller/offers?${params.toString()}`
  },
  OFFER_ITEM: (id: number) => `${API_BASE_URL}/api/seller/offers/${id}`,
  SUBMIT_OFFER: (id: number) => `${API_BASE_URL}/api/seller/offers/${id}/submit`,
  PAUSE_OFFER: (id: number) => `${API_BASE_URL}/api/seller/offers/${id}/pause`,
  RESUME_OFFER: (id: number) => `${API_BASE_URL}/api/seller/offers/${id}/resume`,


  // Products CRUD
  PRODUCTS: (categoryId?: number, isActive?: boolean, search?: string, limit = 10, offset = 0) => {
    const params = new URLSearchParams()
    if (categoryId) params.append('category_id', String(categoryId))
    if (isActive !== undefined) params.append('is_active', String(isActive))
    if (search && search.trim()) params.append('search', search.trim())
    params.append('limit', String(limit))
    params.append('offset', String(offset))
    return `${API_BASE_URL}/api/seller/products?${params.toString()}`
  },
  PRODUCT_ITEM: (id: number) => `${API_BASE_URL}/api/seller/products/${id}`,
  BULK_PRICE_UPDATE: `${API_BASE_URL}/api/seller/products/bulk-price-update`,
  BULK_PRICE_PREVIEW: `${API_BASE_URL}/api/seller/products/bulk-price-preview`,
  PRODUCT_VARIANTS: (productId: number) => `${API_BASE_URL}/api/seller/products/${productId}/variants`,
  VARIANT_ITEM: (variantId: number) => `${API_BASE_URL}/api/seller/variants/${variantId}`,

  // Analytics
  ANALYTICS: (period = '30d', startDate?: string, endDate?: string) => {
    const params = new URLSearchParams()
    if (period) params.append('period', period)
    if (startDate) params.append('start_date', startDate)
    if (endDate) params.append('end_date', endDate)
    return `${API_BASE_URL}/api/seller/analytics?${params.toString()}`
  },

  // Inventory & Stock
  INVENTORY: (page = 1, limit = 10, search?: string, stockStatus?: string) => {
    const params = new URLSearchParams({ page: String(page), limit: String(limit) })
    if (search?.trim()) params.append('search', search.trim())
    if (stockStatus && stockStatus !== 'ALL') params.append('stock_status', stockStatus)
    return `${API_BASE_URL}/api/seller/inventory?${params.toString()}`
  },
  INVENTORY_ADJUST: (id: number) => `${API_BASE_URL}/api/seller/inventory/${id}/adjust`,
  INVENTORY_LOGS: (limit = 10, offset = 0) => `${API_BASE_URL}/api/seller/inventory/adjustments?limit=${limit}&offset=${offset}`,

  // Orders & Fulfillment
  ORDERS: (
    status?: string,
    search?: string,
    limit = 10,
    offset = 0,
    paymentStatus?: string,
    startDate?: string,
    endDate?: string
  ) => {
    const params = new URLSearchParams()
    if (status && status !== 'ALL') params.append('status', status)
    if (paymentStatus && paymentStatus !== 'ALL') params.append('payment_status', paymentStatus)
    if (search && search.trim()) params.append('search', search.trim())
    if (startDate && startDate.trim()) params.append('start_date', startDate.trim())
    if (endDate && endDate.trim()) params.append('end_date', endDate.trim())
    params.append('limit', String(limit))
    params.append('offset', String(offset))
    return `${API_BASE_URL}/api/seller/orders?${params.toString()}`
  },
  ORDER_FULFILLMENT: (id: number) => `${API_BASE_URL}/api/seller/orders/${id}/fulfillment`,

  // Returns & Refunds
  RETURNS: (status?: string, requestType?: string, limit = 10, offset = 0) => {
    const params = new URLSearchParams()
    if (status && status !== 'ALL') params.append('status', status)
    if (requestType && requestType !== 'ALL') params.append('request_type', requestType)
    params.append('limit', String(limit))
    params.append('offset', String(offset))
    return `${API_BASE_URL}/api/seller/returns?${params.toString()}`
  },
  RETURN_REVIEW: (id: number) => `${API_BASE_URL}/api/seller/returns/${id}`,
  RETURN_PICKUP_SCHEDULE: (id: number) => `${API_BASE_URL}/api/seller/returns/${id}/pickup/schedule`,
  RETURN_PICKUP_STATUS: (id: number) => `${API_BASE_URL}/api/seller/returns/${id}/pickup`,
  RETURN_INSPECTION: (id: number) => `${API_BASE_URL}/api/seller/returns/${id}/inspection`,
  REPLACEMENT_DISPATCH: (id: number) => `${API_BASE_URL}/api/seller/returns/${id}/replacement-dispatch`,
  REFUNDS: (status?: string, limit = 10, offset = 0) => {
    const params = new URLSearchParams()
    if (status && status !== 'ALL') params.append('status', status)
    params.append('limit', String(limit))
    params.append('offset', String(offset))
    return `${API_BASE_URL}/api/seller/refunds?${params.toString()}`
  },
  REFUND_REVIEW: (id: number) => `${API_BASE_URL}/api/seller/refunds/${id}`,

  // Reviews & Inquiries
  REVIEWS: (rating?: number, search?: string, limit = 10, offset = 0) => {
    const params = new URLSearchParams()
    if (rating !== undefined && rating !== null) params.append('rating', String(rating))
    if (search && search.trim()) params.append('search', search.trim())
    params.append('limit', String(limit))
    params.append('offset', String(offset))
    return `${API_BASE_URL}/api/seller/reviews?${params.toString()}`
  },
  REVIEW_REPLY: (reviewId: number) => `${API_BASE_URL}/api/seller/reviews/${reviewId}/reply`,
  INQUIRIES: (status?: string, limit = 10, offset = 0, search?: string) => {
    const params = new URLSearchParams()
    if (status && status !== 'ALL') params.append('status', status)
    if (search && search.trim()) params.append('search', search.trim())
    params.append('limit', String(limit))
    params.append('offset', String(offset))
    return `${API_BASE_URL}/api/seller/inquiries?${params.toString()}`
  },
  INQUIRY_REPLY: (id: number) => `${API_BASE_URL}/api/seller/inquiries/${id}/replies`,

  // Notifications
  NOTIFICATIONS: (category?: string, unreadOnly = false, page = 1, limit = 10) => {
    const params = new URLSearchParams()
    if (category && category !== 'ALL') params.append('category', category)
    if (unreadOnly) params.append('unread_only', 'true')
    params.append('page', String(page))
    params.append('limit', String(limit))
    return `${API_BASE_URL}/api/seller/notifications?${params.toString()}`
  },
  NOTIFICATION_READ: (id: number) => `${API_BASE_URL}/api/seller/notifications/${id}/read`,
  NOTIFICATION_MARK_ALL: `${API_BASE_URL}/api/seller/notifications/mark-all-read`,

  // Inventory & Analytics
  FORECAST: (statusFilter?: string, search?: string) => {
    const params = new URLSearchParams()
    if (statusFilter && statusFilter !== 'ALL') params.append('status_filter', statusFilter)
    if (search && search.trim()) params.append('search', search.trim())
    return `${API_BASE_URL}/api/seller/inventory/forecast?${params.toString()}`
  },
  PROFITABILITY: (period = '30d', startDate?: string, endDate?: string) => {
    const params = new URLSearchParams()
    if (period) params.append('period', period)
    if (startDate) params.append('start_date', startDate)
    if (endDate) params.append('end_date', endDate)
    return `${API_BASE_URL}/api/seller/analytics/profitability?${params.toString()}`
  },
  DEMAND: (period = '30d', startDate?: string, endDate?: string) => {
    const params = new URLSearchParams()
    if (period) params.append('period', period)
    if (startDate) params.append('start_date', startDate)
    if (endDate) params.append('end_date', endDate)
    return `${API_BASE_URL}/api/seller/analytics/demand?${params.toString()}`
  },
  SHIPPING: (period = '30d', startDate?: string, endDate?: string) => {
    const params = new URLSearchParams()
    if (period) params.append('period', period)
    if (startDate) params.append('start_date', startDate)
    if (endDate) params.append('end_date', endDate)
    return `${API_BASE_URL}/api/seller/analytics/shipping?${params.toString()}`
  },
  CUSTOMERS: (period = '30d', startDate?: string, endDate?: string) => {
    const params = new URLSearchParams()
    if (period) params.append('period', period)
    if (startDate) params.append('start_date', startDate)
    if (endDate) params.append('end_date', endDate)
    return `${API_BASE_URL}/api/seller/analytics/customers?${params.toString()}`
  },

  // Store Activity History
  AUDIT_LOGS: (category?: string, action?: string, search?: string, page = 1, limit = 10) => {
    const params = new URLSearchParams()
    if (category && category !== 'ALL') params.append('category', category)
    if (action && action !== 'ALL') params.append('action', action)
    if (search && search.trim()) params.append('search', search.trim())
    params.append('page', String(page))
    params.append('limit', String(limit))
    return `${API_BASE_URL}/api/seller/audit-logs?${params.toString()}`
  },
} as const


/**
 * Admin Endpoints:
 * Restricted routes accessible only to users with role === 'ADMIN'.
 * Includes dynamic URL builder functions that handle query parameters safely.
 */
export const ADMIN_ENDPOINTS = {
  // Aggregate statistics, registration trends, and distribution charts
  STATS: (startDate?: string, endDate?: string) => {
    const params = new URLSearchParams()
    if (startDate) params.append('start_date', startDate)
    if (endDate) params.append('end_date', endDate)
    const query = params.toString()
    return `${API_BASE_URL}/api/admin/stats${query ? `?${query}` : ''}`
  },

  // User management directory with query parameters for filtering, search, and pagination
  USERS: (
    role?: string,
    search?: string,
    limit = 10,
    offset = 0,
    applicationStatus?: string,
    sortBy = 'registered_desc',
    startDate?: string,
    endDate?: string
  ) => {
    const params = new URLSearchParams()
    if (role && role !== 'ALL') params.append('role', role)
    if (search && search.trim()) params.append('search', search.trim())
    if (applicationStatus && applicationStatus !== 'ALL') {
      params.append('application_status', applicationStatus)
    }
    if (sortBy) params.append('sort_by', sortBy)
    if (startDate) params.append('start_date', startDate)
    if (endDate) params.append('end_date', endDate)
    params.append('limit', String(limit))
    params.append('offset', String(offset))
    return `${API_BASE_URL}/api/admin/users?${params.toString()}`
  },

  // Seller applications list with status filter, search, and date range
  APPLICATIONS: (status = 'ALL', limit = 10, offset = 0, search?: string, startDate?: string, endDate?: string) => {
    const params = new URLSearchParams()
    params.append('status', status)
    if (search && search.trim()) params.append('search', search.trim())
    if (startDate) params.append('start_date', startDate)
    if (endDate) params.append('end_date', endDate)
    params.append('limit', String(limit))
    params.append('offset', String(offset))
    return `${API_BASE_URL}/api/admin/seller-applications?${params.toString()}`
  },

  // Review a specific seller application (PATCH status: APPROVED | REJECTED)
  REVIEW: (id: number) => `${API_BASE_URL}/api/admin/seller-applications/${id}`,

  // Retry or trigger notification for an approved or rejected seller application
  NOTIFY: (id: number) => `${API_BASE_URL}/api/admin/seller-applications/${id}/notify`,
  CATEGORIES: `${API_BASE_URL}/api/admin/categories`,
  CATEGORY_ITEM: (id: number) => `${API_BASE_URL}/api/admin/categories/${id}`,
  ACCOUNT_STATUS: (userId: number) => `${API_BASE_URL}/api/admin/users/${userId}/account-status`,
  AUDIT_LOGS: (action?: string, entityType?: string, search?: string, limit = 10, offset = 0, status?: string) => {
    const params = new URLSearchParams()
    if (action && action.trim()) params.append('action', action.trim())
    if (entityType && entityType.trim()) params.append('entity_type', entityType.trim())
    if (search && search.trim()) params.append('search', search.trim())
    if (status && status.trim() && status.trim().toUpperCase() !== 'ALL') params.append('status', status.trim())
    params.append('limit', String(limit))
    params.append('offset', String(offset))
    return `${API_BASE_URL}/api/admin/audit-logs?${params.toString()}`
  },
  SETTINGS: `${API_BASE_URL}/api/admin/settings`,
  SETTING_ITEM: (key: string) => `${API_BASE_URL}/api/admin/settings/${key}`,

  // Platform support queries management (Contact Support tickets)
  SUPPORT_QUERIES: (status?: string, search?: string, sort = 'newest', limit = 10, offset = 0, startDate?: string, endDate?: string) => {
    const params = new URLSearchParams()
    if (status && status !== 'ALL') params.append('status', status)
    if (search && search.trim()) params.append('search', search.trim())
    if (sort) params.append('sort', sort)
    if (startDate) params.append('start_date', startDate)
    if (endDate) params.append('end_date', endDate)
    params.append('limit', String(limit))
    params.append('offset', String(offset))
    return `${API_BASE_URL}/api/admin/support/queries?${params.toString()}`
  },
  SUPPORT_QUERY_ITEM: (id: number) => `${API_BASE_URL}/api/admin/support/queries/${id}`,
  SUPPORT_QUERY_REPLIES: (id: number) => `${API_BASE_URL}/api/admin/support/queries/${id}/replies`,
  RETRY_SUPPORT_QUERY_REPLY: (queryId: number, replyId: number) =>
    `${API_BASE_URL}/api/admin/support/queries/${queryId}/replies/${replyId}/retry`,
  FAILED_NOTIFICATIONS: (
    status = 'ALL',
    limit = 10,
    offset = 0,
    sellerPage = 1,
    supportPage = 1,
    pageSize = 10
  ) => {
    const params = new URLSearchParams()
    params.append('status_filter', status)
    params.append('limit', String(limit))
    params.append('offset', String(offset))
    params.append('seller_page', String(sellerPage))
    params.append('support_page', String(supportPage))
    params.append('page_size', String(pageSize))
    return `${API_BASE_URL}/api/admin/notifications/failed?${params.toString()}`
  },

  // Platform-wide merchant products and administrative moderation
  PRODUCTS: (categoryId?: number, status?: string, moderationStatus?: string, search?: string, limit = 10, offset = 0, page?: number, sellerId?: number) => {
    const params = new URLSearchParams()
    if (categoryId) params.append('category_id', String(categoryId))
    if (status && status !== 'ALL') params.append('status', status)
    if (moderationStatus && moderationStatus !== 'ALL') params.append('moderation_status', moderationStatus)
    if (search && search.trim()) params.append('search', search.trim())
    if (sellerId !== undefined) params.append('seller_id', String(sellerId))
    if (page !== undefined && page > 0) params.append('page', String(page))
    params.append('limit', String(limit))
    params.append('offset', String(offset))
    return `${API_BASE_URL}/api/admin/products?${params.toString()}`
  },
  PRODUCT_MODERATE: (id: number) => `${API_BASE_URL}/api/admin/products/${id}/moderate`,
  PRODUCT_VARIANTS: (id: number) => `${API_BASE_URL}/api/admin/products/${id}/variants`,

  // Platform-wide customer orders
  ORDERS: (
    status?: string,
    search?: string,
    limit = 10,
    offset = 0,
    sellerId?: number,
    paymentStatus?: string,
    startDate?: string,
    endDate?: string
  ) => {
    const params = new URLSearchParams()
    if (status && status !== 'ALL') params.append('status', status)
    if (search && search.trim()) params.append('search', search.trim())
    if (sellerId !== undefined) params.append('seller_id', String(sellerId))
    if (paymentStatus && paymentStatus !== 'ALL') params.append('payment_status', paymentStatus)
    if (startDate) params.append('start_date', startDate)
    if (endDate) params.append('end_date', endDate)
    params.append('limit', String(limit))
    params.append('offset', String(offset))
    return `${API_BASE_URL}/api/admin/orders?${params.toString()}`
  },
  ORDER_ITEM: (id: number) => `${API_BASE_URL}/api/admin/orders/${id}`,

  // Platform reverse logistics and refund management
  RETURNS: (status = 'ALL', search?: string, limit = 10, offset = 0, startDate?: string, endDate?: string) => {
    const params = new URLSearchParams()
    if (status && status !== 'ALL') params.append('status', status)
    if (search && search.trim()) params.append('search', search.trim())
    if (startDate) params.append('start_date', startDate)
    if (endDate) params.append('end_date', endDate)
    params.append('limit', String(limit))
    params.append('offset', String(offset))
    return `${API_BASE_URL}/api/admin/returns?${params.toString()}`
  },
  RETURN_ITEM: (id: number) => `${API_BASE_URL}/api/admin/returns/${id}`,
  REFUNDS: (status = 'ALL', search?: string, limit = 10, offset = 0, startDate?: string, endDate?: string) => {
    const params = new URLSearchParams()
    if (status && status !== 'ALL') params.append('status', status)
    if (search && search.trim()) params.append('search', search.trim())
    if (startDate) params.append('start_date', startDate)
    if (endDate) params.append('end_date', endDate)
    params.append('limit', String(limit))
    params.append('offset', String(offset))
    return `${API_BASE_URL}/api/admin/refunds?${params.toString()}`
  },
  REFUND_ITEM: (id: number) => `${API_BASE_URL}/api/admin/refunds/${id}`,

  // Platform inventory controls and adjustment audit history
  INVENTORY_ADJUST: (productId: number) => `${API_BASE_URL}/api/admin/products/${productId}/inventory`,
  INVENTORY_ADJUSTMENTS: (productId?: number, sellerId?: number, limit = 10, offset = 0) => {
    const params = new URLSearchParams()
    if (productId !== undefined) params.append('product_id', String(productId))
    if (sellerId !== undefined) params.append('seller_id', String(sellerId))
    params.append('limit', String(limit))
    params.append('offset', String(offset))
    return `${API_BASE_URL}/api/admin/inventory/adjustments?${params.toString()}`
  },

  // Customer reviews moderation
  REVIEWS: (productId?: number, rating?: number, search?: string, page = 1, limit = 10) => {
    const params = new URLSearchParams()
    if (productId !== undefined) params.append('product_id', String(productId))
    if (rating !== undefined) params.append('rating', String(rating))
    if (search && search.trim()) params.append('search', search.trim())
    params.append('page', String(page))
    params.append('limit', String(limit))
    return `${API_BASE_URL}/api/admin/reviews?${params.toString()}`
  },
  REVIEW_MODERATE: (reviewId: number) => `${API_BASE_URL}/api/admin/reviews/${reviewId}/moderate`,

  // Promotional Offers Review
  OFFERS: (status?: string, sellerId?: number, search?: string, limit = 50, offset = 0) => {
    const params = new URLSearchParams()
    if (status && status !== 'ALL') params.append('status', status)
    if (sellerId) params.append('seller_id', String(sellerId))
    if (search && search.trim()) params.append('search', search.trim())
    params.append('limit', String(limit))
    params.append('offset', String(offset))
    return `${API_BASE_URL}/api/admin/offers?${params.toString()}`
  },
  OFFER_ITEM: (id: number) => `${API_BASE_URL}/api/admin/offers/${id}`,
  REVIEW_OFFER: (id: number) => `${API_BASE_URL}/api/admin/offers/${id}/review`,
  PAUSE_OFFER: (id: number) => `${API_BASE_URL}/api/admin/offers/${id}/pause`,
  RESUME_OFFER: (id: number) => `${API_BASE_URL}/api/admin/offers/${id}/resume`,
  END_OFFER: (id: number) => `${API_BASE_URL}/api/admin/offers/${id}/end`,

  // Search Sync Outbox DLQ
  SEARCH_SYNC_DLQ: (page = 1, limit = 10) =>
    `${API_BASE_URL}/api/admin/search-sync/dlq?page=${page}&limit=${limit}`,
  SEARCH_SYNC_DLQ_REPLAY: (eventId: number) =>
    `${API_BASE_URL}/api/admin/search-sync/dlq/${eventId}/replay`,
  SEARCH_SYNC_DLQ_REPLAY_ALL: `${API_BASE_URL}/api/admin/search-sync/dlq/replay-all`,
} as const

export const ADDRESS_ENDPOINTS = {
  LIST: `${API_BASE_URL}/api/addresses`,
  CREATE: `${API_BASE_URL}/api/addresses`,
  ITEM: (id: number) => `${API_BASE_URL}/api/addresses/${id}`,
  DEFAULT: (id: number) => `${API_BASE_URL}/api/addresses/${id}/default`,
} as const

export const CART_ENDPOINTS = {
  GET: `${API_BASE_URL}/api/cart`,
  ADD: `${API_BASE_URL}/api/cart`,
  UPDATE_ITEM: (id: number) => `${API_BASE_URL}/api/cart/items/${id}`,
  REMOVE_ITEM: (id: number) => `${API_BASE_URL}/api/cart/items/${id}`,
  CLEAR: `${API_BASE_URL}/api/cart`,
  SYNC: `${API_BASE_URL}/api/cart/sync`,
} as const

export const WISHLIST_ENDPOINTS = {
  GET: `${API_BASE_URL}/api/wishlist`,
  ADD: `${API_BASE_URL}/api/wishlist`,
  REMOVE_ITEM: (productId: number) => `${API_BASE_URL}/api/wishlist/items/${productId}`,
  MOVE_TO_CART: `${API_BASE_URL}/api/wishlist/move-to-cart`,
} as const

export const ORDER_ENDPOINTS = {
  CHECKOUT_SUMMARY: `${API_BASE_URL}/api/checkout/summary`,
  CREATE: `${API_BASE_URL}/api/orders`,
  LIST: (page = 1, limit = 10) => `${API_BASE_URL}/api/orders?page=${page}&limit=${limit}`,
  ITEM: (id: number) => `${API_BASE_URL}/api/orders/${id}`,
  CANCEL: (id: number) => `${API_BASE_URL}/api/orders/${id}/cancel`,
  RETURN_ITEM: (itemId: number) => `${API_BASE_URL}/api/orders/items/${itemId}/return`,
  RETURN_OPTIONS: (itemId: number) => `${API_BASE_URL}/api/orders/items/${itemId}/return-options`,
  RETURN_EVIDENCE: `${API_BASE_URL}/api/orders/returns/evidence`,
  RETURNS: `${API_BASE_URL}/api/orders/returns`,
  RETURN_DETAIL: (id: number) => `${API_BASE_URL}/api/orders/returns/${id}`,
} as const

export const STORE_ENDPOINTS = {
  PUBLIC_PROFILE: (sellerId: number | string) => `${API_BASE_URL}/api/stores/${sellerId}`,
  UPDATE_STORE: `${API_BASE_URL}/api/seller/store`,
  ANALYTICS: `${API_BASE_URL}/api/seller/analytics`,
} as const

export const HOMEPAGE_ENDPOINTS = {
  PUBLIC: `${API_BASE_URL}/api/homepage`,
} as const
