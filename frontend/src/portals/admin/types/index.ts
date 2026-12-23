
// Key Performance Indicators (KPIs) shown on the Admin Overview tab
export interface AdminOverviewStats {
  total_users: number
  total_buyers: number
  total_sellers: number
  active_sellers: number
  approved_sellers: number
  total_admins: number
  total_applications: number
  pending_applications: number
  approved_applications: number
  rejected_applications: number
  draft_applications?: number
  // Product & order metrics clearly indicate whether the tables exist yet in the database
  total_products: number
  active_products: number
  inactive_products: number
  products_supported: boolean
  products_note?: string
  total_orders: number
  pending_orders: number
  completed_orders: number
  cancelled_orders: number
  orders_supported: boolean
  orders_note?: string
  total_revenue: number
  revenue_supported: boolean
  gross_sales: number
  pending_payments: number
  completed_payments: number
  failed_payments: number
  refunded_payments: number
  payment_totals_supported: boolean
  return_requests: number
  refund_requests: number
  customer_queries: number
  period_start: string
  period_end: string
}

export interface AdminActivityTrendItem {
  date: string
  users: number
  orders: number
  gross_sales: number
}

export interface AdminDistributionItem {
  label: string
  count: number
}

export interface AdminTopProduct {
  product_id: number
  product_name: string
  seller_id: number
  seller_name: string
  units_sold: number
  gross_sales: number
}

export interface AdminTopSeller {
  seller_id: number
  seller_name: string
  shop_name: string
  orders: number
  gross_sales: number
}

// Data point for user registration trends over the past 14 days
export interface RegistrationTrendItem {
  date: string // e.g. "2026-10-24"
  count: number
}

// Slice of seller applications by status (for percentage distribution bars)
export interface ApplicationDistributionItem {
  status: 'PENDING' | 'APPROVED' | 'REJECTED' | 'DRAFT' | string
  count: number
  percentage: number
}

// User summary card for the Admin Overview activity list
export interface AdminRecentUser {
  id: number
  name: string
  email: string
  role: string
  created_at: string | null
}

// Application summary card for the Admin Overview activity list
export interface AdminRecentApplication {
  id: number
  user_id: number
  applicant_name?: string | null
  applicant_email?: string | null
  shop_name?: string | null
  status: 'PENDING' | 'APPROVED' | 'REJECTED' | 'DRAFT' | string
  created_at: string | null
}

// Complete response structure from GET /api/admin/stats
export interface AdminDashboardStatsResponse {
  overview: AdminOverviewStats
  registration_trends: RegistrationTrendItem[]
  seller_registration_trends?: RegistrationTrendItem[]
  application_distribution: ApplicationDistributionItem[]
  activity_trends: AdminActivityTrendItem[]
  order_status_distribution: AdminDistributionItem[]
  payment_status_distribution: AdminDistributionItem[]
  product_category_distribution: AdminDistributionItem[]
  top_products: AdminTopProduct[]
  top_sellers: AdminTopSeller[]
  recent_users: AdminRecentUser[]
  recent_applications: AdminRecentApplication[]
}

// Single row in the Users Management directory table
export interface AdminUserItem {
  id: number
  name: string
  email: string
  phone?: string | null
  role: string
  created_at: string | null
  shop_name: string | null
  application_status: string | null
  application_id?: number | null
  application_created_at?: string | null
  business_type?: string | null
  business_description?: string | null
  business_address?: string | null
  business_phone?: string | null
  city?: string | null
  state?: string | null
  pincode?: string | null
  rejection_reason?: string | null
  product_count?: number
  active_product_count?: number
  inactive_product_count?: number
  order_count?: number
  completed_order_count?: number
  pending_order_count?: number
  sales_total?: number
  return_count?: number
  refund_count?: number
  query_count?: number
  account_status?: string
}

// Paginated response from GET /api/admin/users
export interface AdminUsersListResponse {
  total: number
  users: AdminUserItem[]
}

// Single row in the Seller Applications review table
export interface AdminApplicationItem {
  id: number
  user_id: number
  applicant_name?: string | null
  applicant_email?: string | null
  shop_name?: string | null
  status: 'PENDING' | 'APPROVED' | 'REJECTED' | 'DRAFT'
  phone?: string | null
  business_type?: string | null
  gstin?: string | null
  pan_number?: string | null
  business_email?: string | null
  business_phone?: string | null
  business_address?: string | null
  city?: string | null
  state?: string | null
  pincode?: string | null
  country?: string | null
  pickup_address?: string | null
  categories?: string[] | string | null
  business_description?: string | null
  created_at: string | null
  reviewed_at?: string | null
  rejection_reason?: string | null
  reapplication_eligible_at?: string | null
  notification_status?: 'SENT' | 'FAILED' | 'PENDING' | 'SKIPPED' | string | null
  notification_sent_at?: string | null
  notification_error?: string | null
  notification_type?: string | null
}

// Response from GET /api/admin/seller-applications
export interface AdminApplicationsListResponse {
  count: number
  total: number
  limit: number
  offset: number
  applications: AdminApplicationItem[]
}

// Support queries types for the Admin Queries management section
export type {
  SupportTicketStatus,
  SupportQueryItem as AdminSupportQueryItem,
  SupportQueryReplyItem as AdminSupportQueryReplyItem,
  SupportQuerySummary as AdminSupportQuerySummary,
  AdminSupportQueriesResponse,
} from '../../../shared/types/support'

// Platform-wide product item for Admin Products moderation
export interface AdminProductItem {
  id: number
  seller_id: number
  seller_name?: string | null
  shop_name?: string | null
  category_id: number
  category_name?: string | null
  name: string
  description?: string | null
  price: number
  discount?: number | null
  sku?: string | null
  image_url?: string | null
  images?: string[]
  stock_quantity: number
  is_active: boolean
  moderation_status: 'APPROVED' | 'SUSPENDED'
  moderation_reason?: string | null
  variants_count?: number
  created_at: string | null
  updated_at?: string | null
}

export interface AdminProductVariantItem {
  id: number
  product_id: number
  sku: string
  price: number
  stock_quantity: number
  is_active: boolean
  attributes?: Record<string, unknown> | null
}

export interface AdminProductsListResponse {
  total: number
  total_count: number
  current_page: number
  page_size: number
  total_pages: number
  products: AdminProductItem[]
}

export interface AdminProductModerationPayload {
  moderation_status: 'APPROVED' | 'SUSPENDED'
  moderation_reason?: string
}

export interface AdminAuditLogStats {
  total_events: number
  today_events: number
  admin_actions: number
  security_events: number
}

export interface AdminAuditLogItem {
  id: number
  admin_user_id: number | null
  admin_name: string
  action: string
  entity_type: string
  entity_id: string | null
  previous_value: Record<string, unknown> | null
  new_value: Record<string, unknown> | null
  reason: string | null
  request_ip: string | null
  user_agent?: string | null
  status?: string
  created_at: string | null
}

export interface AdminAuditLogsResponse {
  total: number
  stats?: AdminAuditLogStats
  logs: AdminAuditLogItem[]
}

export interface AdminPlatformSettingItem {
  key: string
  value: string
  description: string | null
  updated_at: string | null
}

// Allowed tabs in the Admin Dashboard sidebar navigation
export type AdminActiveTab =
  // Overview
  | 'overview'
  // User & Seller Management
  | 'users'
  | 'sellers'
  | 'applications'
  // Order Management
  | 'orders'
  | 'returns'
  | 'queries'
  // Catalog Management
  | 'products'
  | 'offers'
  | 'categories'
  | 'reviews'
  // Payments & Finance
  | 'refunds'
  // Analytics & Reports
  | 'analytics'
  | 'analytics-sales'
  | 'analytics-sellers'
  | 'analytics-products'
  // System & Security
  | 'notifications'
  | 'audit-logs'
  | 'settings'

export interface AdminOfferReviewPayload {
  action: 'APPROVE' | 'REJECT'
  rejection_reason?: string
}

// Inventory Adjustment Types
export interface AdminInventoryAdjustmentItem {
  id: number
  product_id: number
  product_name: string
  seller_id: number
  seller_name: string
  change_quantity: number
  previous_stock: number
  new_stock: number
  reason: string
  notes?: string | null
  created_at: string | null
}

export interface AdminInventoryAdjustmentsResponse {
  total: number
  limit: number
  offset: number
  adjustments: AdminInventoryAdjustmentItem[]
}

export interface AdminInventoryAdjustPayload {
  mode: 'ADJUST' | 'SET'
  quantity: number
  reason: string
  notes?: string
}

// Review Moderation Types
export interface AdminReviewItem {
  id: number
  product_id: number
  product_name: string
  user_id: number
  user_name: string
  user_email: string
  rating: number
  title?: string
  comment: string
  verified_purchase: boolean
  helpful_count: number
  seller_response?: string | null
  created_at: string | null
}

export interface AdminReviewsListResponse {
  total: number
  page: number
  limit: number
  reviews: AdminReviewItem[]
}

export interface AdminReviewModerationPayload {
  action: 'APPROVE' | 'HIDE' | 'DELETE'
  reason?: string
}

// Order & Return Management Update Payloads
export interface AdminOrderStatusUpdatePayload {
  status: 'PENDING' | 'CONFIRMED' | 'PROCESSING' | 'SHIPPED' | 'DELIVERED' | 'CANCELLED'
  reason?: string
  restock?: boolean
}

export interface AdminReturnStatusUpdatePayload {
  status: 'ACCEPTED' | 'REJECTED'
  seller_notes?: string
  restock_inventory?: boolean
}

export interface AdminRefundStatusUpdatePayload {
  status: 'APPROVED' | 'PROCESSED' | 'REJECTED'
  notes?: string
  gateway_transaction_id?: string
}

