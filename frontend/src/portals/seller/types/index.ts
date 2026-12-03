

export type SellerStatus = 'DRAFT' | 'PENDING' | 'APPROVED' | 'REJECTED'

export type SellerActiveTab =
  | 'overview'
  | 'analytics'
  | 'products'
  | 'offers'
  | 'inventory'
  | 'orders'
  | 'returns'
  | 'refunds'
  | 'reviews'
  | 'inquiries'
  | 'activity'
  | 'profile'

export interface SellerNavigateOptions {
  orderStatus?: string
  paymentStatus?: string
  startDate?: string
  endDate?: string
  stockFilter?: 'ALL' | 'LOW_STOCK' | 'OUT_OF_STOCK'
  inventoryStatus?: 'ALL' | 'LOW_STOCK' | 'OUT_OF_STOCK'
  productStatus?: 'ALL' | 'ACTIVE' | 'INACTIVE'
  inquiryFilter?: 'ALL' | 'UNANSWERED' | 'OPEN' | 'RESOLVED'
  subTab?: 'returns' | 'refunds'
  returnStatus?: string
  refundStatus?: string
  status?: string
  analyticsSubTab?: 'overview' | 'profitability' | 'demand' | 'shipping' | 'customers'
  search?: string
}

export type SellerNavigateHandler = (tab: SellerActiveTab, options?: SellerNavigateOptions) => void

export interface SellerOfferItem {
  id: number
  seller_id: number
  product_id: number
  product_name: string
  product_sku?: string | null
  product_category?: string | null
  product_image_url?: string | null
  available_stock?: number | null
  variant_id?: number | null
  variant_title?: string | null
  variant_sku?: string | null
  title?: string | null
  discount_type: 'FIXED_PRICE' | 'PERCENTAGE'
  discount_value?: number | null
  offer_price: number
  original_price: number
  discount_percentage: number
  start_date: string
  end_date: string
  status: 'DRAFT' | 'PENDING' | 'APPROVED' | 'ACTIVE' | 'SCHEDULED' | 'PAUSED' | 'REJECTED' | 'EXPIRED' | 'ENDED'
  rejection_reason?: string | null
  admin_action_reason?: string | null
  paused_by_admin?: boolean
  ended_at?: string | null
  ended_by?: number | null
  ended_by_name?: string | null
  reviewed_by?: number | null
  reviewed_at?: string | null
  reviewer_name?: string | null
  created_at: string
  updated_at: string
  seller_name?: string | null
  seller_shop_name?: string | null
  seller_email?: string | null
  audit_logs?: Array<{
    id: number
    admin_id: number
    admin_name: string
    action: string
    reason?: string | null
    changes?: Record<string, unknown> | null
    request_ip?: string | null
    created_at: string
  }> | null
}

export interface SellerOfferCreatePayload {
  product_id: number
  variant_id?: number | null
  title?: string
  discount_type?: string
  discount_value?: number | null
  offer_price: number
  start_date: string
  end_date: string
  submit_for_approval?: boolean
  publish?: boolean
}

export interface SellerOfferUpdatePayload {
  title?: string
  discount_type?: string
  discount_value?: number | null
  offer_price?: number
  start_date?: string
  end_date?: string
  submit_for_approval?: boolean
  publish?: boolean
}

export interface PublicDealItem {
  id: number
  offer_id: number
  product_id: number
  product_name: string
  product_sku?: string | null
  product_image_url?: string | null
  category_id?: number | null
  category_name?: string | null
  variant_id?: number | null
  variant_title?: string | null
  title?: string | null
  original_price: number
  offer_price: number
  discount_percentage: number
  available_stock: number
  seller_id: number
  seller_name?: string | null
  seller_shop_name?: string | null
  start_date: string
  end_date: string
  status: string
}

export interface DealCategoryFacet {
  id: number
  name: string
  count: number
}

export interface PublicDealsResponse {
  total: number
  items: PublicDealItem[]
  categories: DealCategoryFacet[]
}

export interface SellerOffersListResponse {
  total: number
  items: SellerOfferItem[]
}

export interface CustomerReviewItem {
  id: number
  product_id?: number
  product_name?: string
  buyer_id?: number
  customer_name: string
  rating: number
  review_title?: string
  review_text: string
  seller_response?: string | null
  seller_response_at?: string | null
  created_at: string
  verified_purchase?: boolean
  helpful_count?: number
}

export interface PaginatedSellerReviews {
  total: number
  reviews: CustomerReviewItem[]
  summary?: SellerReviewsSummary
}

export interface SalesTrendPoint {
  date: string
  sales: number
  orders: number
  paid_sales?: number
  units?: number
}

export interface OrderTrendPoint {
  date: string
  orders: number
  delivered?: number
  delivered_orders?: number
  in_progress?: number
  in_progress_orders?: number
  cancelled?: number
}

export interface TopSellingProduct {
  product_id: number
  name: string
  units_sold: number
  revenue: number
  image_url?: string | null
  sku?: string | null
  current_stock?: number
  is_active?: boolean
}

export interface SellerAnalyticsData {
  period: string
  period_start?: string
  period_end?: string
  gross_sales: number
  total_sales: number
  paid_revenue: number
  refunds_amount: number
  seller_earnings: number
  total_orders: number
  average_order_value: number
  total_products: number
  active_products: number
  inactive_products?: number
  total_inventory?: number
  low_stock_products: number
  out_of_stock_products: number
  pending_orders: number
  processing_orders: number
  ready_to_ship_orders: number
  shipped_orders: number
  delivered_orders: number
  cancelled_orders: number
  total_returns: number
  pending_returns: number
  total_refunds?: number
  pending_refunds?: number
  sales_trend: SalesTrendPoint[]
  orders_trend?: OrderTrendPoint[]
  top_products: TopSellingProduct[]
}

export interface SellerInquiryReplyItem {
  id: number
  message: string
  sender_role: string
  sender_name?: string | null
  created_at: string
}

export interface SellerInquiryItem {
  id: number
  subject: string
  message?: string
  question?: string
  status: string
  priority?: string
  created_at: string
  updated_at?: string
  product_id?: number | null
  product_title?: string | null
  product_name?: string | null
  user_name?: string | null
  customer_name?: string | null
  customer_email?: string | null
  is_public?: boolean
  replies: SellerInquiryReplyItem[]
}

export interface SellerInquiriesListResponse {
  inquiries: SellerInquiryItem[]
  total: number
}

export interface SellerReviewsSummary {
  average_rating: number
  total_reviews: number
  rating_distribution: {
    stars: number
    count: number
    percentage: number
  }[]
}

// --- Application & Onboarding ---

export interface SellerApplicationCreatePayload {
  shop_name: string
  phone?: string
  business_type?: string
  gstin?: string
  pan_number?: string
  business_email?: string
  business_phone?: string
  business_address?: string
  city?: string
  state?: string
  pincode?: string
  country?: string
  pickup_address?: string
  categories?: string[] | string
  business_description?: string
}

export interface SellerRegisterRequest {
  name: string
  email: string
  password?: string
  shop_name: string
  phone?: string
  business_type?: string
  gstin?: string
  pan_number?: string
  business_email?: string
  business_phone?: string
  business_address?: string
  city?: string
  state?: string
  pincode?: string
  country?: string
  pickup_address?: string
  categories?: string[] | string
  business_description?: string
  agree_terms?: boolean
}

export interface SellerRegisterResponse {
  access_token: string
  token_type: string
  message: string
  user: {
    id: number
    name: string
    email: string
    role: string
    seller_approval_pending_ack?: boolean
  }
  application: {
    id: number
    shop_name: string
    status: SellerStatus
    created_at?: string | null
    notification_status?: string | null
  }
}

export interface SellerApplicationStatusResponse {
  has_applied: boolean
  application_id?: number
  shop_name?: string
  status: SellerStatus | null
  current_step?: number
  created_at?: string | null
  reviewed_at?: string | null
  approval_acknowledged_at?: string | null
  is_approval_acknowledged?: boolean
  needs_approval_ack?: boolean
  rejection_reason?: string | null
  can_reapply?: boolean
  reapply_available_at?: string | null
  days_remaining?: number
  cooldown_days?: number
  message: string
}

export interface SellerDraftPayload {
  name?: string
  email?: string
  password?: string
  phone?: string
  shop_name?: string
  business_type?: string
  gstin?: string
  pan_number?: string
  business_email?: string
  business_phone?: string
  business_address?: string
  city?: string
  state?: string
  pincode?: string
  country?: string
  pickup_address?: string
  categories?: string[]
  business_description?: string
  current_step: number
}

export interface SellerDraftResponse {
  has_draft: boolean
  current_step: number
  application_id?: number | null
  status?: SellerStatus | null
  access_token?: string
  token_type?: string
  user?: {
    id: number
    name: string
    email: string
    role: string
  }
  data?: {
    name?: string
    email?: string
    phone?: string
    shop_name?: string
    business_type?: string
    gstin?: string
    pan_number?: string
    business_email?: string
    business_phone?: string
    business_address?: string
    city?: string
    state?: string
    pincode?: string
    country?: string
    pickup_address?: string
    categories?: string[]
    business_description?: string
  }
  message?: string
}

export interface SellerApplicationSubmitResponse {
  message: string
  application: {
    id: number
    shop_name: string
    status: SellerStatus
    created_at?: string | null
  }
}

export interface SellerDashboardResponse {
  message: string
  seller_id: number
  seller_name: string
  shop_name?: string
}

// --- Categories & Products ---

export interface SellerCategory {
  id: number
  name: string
  slug: string
  description?: string | null
  image_url?: string | null
  product_count?: number
}

export interface SellerProductVariant {
  id: number
  product_id: number
  sku: string
  title: string
  attributes?: Record<string, unknown>
  price: number
  cost_price?: number | null
  stock_quantity: number
  specifications?: Record<string, string | number | boolean>
  is_active: boolean
  is_in_stock?: boolean
  images?: string[]
}

export interface ProductVariantCreatePayload {
  sku: string
  title: string
  attributes?: Record<string, unknown>
  price: number
  cost_price?: number | null
  stock_quantity: number
  is_active?: boolean
  images?: string[]
}

export interface ProductVariantUpdatePayload {
  sku?: string
  title?: string
  attributes?: Record<string, unknown>
  price?: number
  cost_price?: number | null
  stock_quantity?: number
  is_active?: boolean
  images?: string[]
}

export interface SellerProduct {
  id: number
  seller_id: number
  category_id: number
  category_name?: string | null
  name: string
  description?: string | null
  price: number
  cost_price?: number | null
  sku?: string | null
  image_url?: string | null
  images?: string[]
  stock_quantity: number
  specifications?: Record<string, string | number | boolean>
  is_active: boolean
  variants_count?: number
  min_variant_price?: number | null
  max_variant_price?: number | null
  variants?: SellerProductVariant[]
  moderation_status?: 'APPROVED' | 'SUSPENDED'
  moderation_reason?: string | null
  created_at?: string | null
  updated_at?: string | null
}

export interface ImageUploadResponse {
  image_url: string
  filename: string
  message: string
}

// In typescript, boolean is boolean
export interface ProductCreatePayload {
  name: string
  description?: string
  price: number
  cost_price?: number | null
  category_id: number
  sku?: string
  image_url?: string
  images?: string[]
  stock_quantity: number
  specifications?: Record<string, string>
  is_active?: boolean
}

export interface ProductUpdatePayload {
  name?: string
  description?: string
  price?: number
  cost_price?: number | null
  category_id?: number
  sku?: string
  image_url?: string
  images?: string[]
  stock_quantity?: number
  specifications?: Record<string, string>
  is_active?: boolean
}

export interface SellerAIListingRequest {
  title: string
  category_id?: number
  category_name?: string
  brand_or_material?: string
  notes?: string
  existing_description?: string
  tone?: 'balanced' | 'premium' | 'concise' | 'technical'
  existing_specifications?: Record<string, string>
}

export interface SellerAIListingResponse {
  description: string
  specifications: Record<string, string>
  validation_status: 'PASSED' | 'WARNING' | 'FAILED' | string
  warnings: string[]
  errors: string[]
  provider: string
  model: string
  is_fallback: boolean
}

export type SellerReplyTone = 'professional' | 'friendly' | 'apologetic'

export interface SellerAIDraftReplyRequest {
  target_type: 'inquiry' | 'review'
  target_id: number
  tone?: SellerReplyTone
  existing_draft?: string
}

export interface SellerAIDraftReplyResponse {
  draft_reply: string
  grounded_sources: string[]
  provider: string
  model: string
  is_fallback: boolean
}

export interface SellerProductsListResponse {
  total: number
  products: SellerProduct[]
}

// --- Inventory ---

export interface InventoryItem {
  id: number
  name: string
  sku: string
  category_name?: string | null
  price: number
  stock_quantity: number
  specifications?: Record<string, string | number | boolean>
  is_active: boolean
  has_variants?: boolean
  variants_count?: number
  is_low_stock: boolean
  is_out_of_stock: boolean
  updated_at?: string | null
  image_url?: string | null
  low_stock_threshold?: number
}

export interface SellerInventoryResponse {
  total: number
  page: number
  limit: number
  total_pages: number
  all_total: number
  low_stock_total: number
  out_of_stock_total: number
  inventory: InventoryItem[]
}

export interface InventoryAdjustmentPayload {
  change_quantity: number
  reason: string
  notes?: string
}

export interface InventoryAdjustmentItem {
  id: number
  product_id: number
  product_name?: string | null
  sku?: string | null
  seller_id: number
  change_quantity: number
  previous_stock: number
  new_stock: number
  reason: string
  notes?: string | null
  created_at?: string | null
}

// --- Orders & Fulfillment ---

export type FulfillmentStatus = 'PENDING' | 'PROCESSING' | 'READY_TO_SHIP' | 'SHIPPED' | 'DELIVERED' | 'CANCELLED'

export interface SellerOrderItem {
  id: number
  order_id: number
  order_number?: string | null
  product_id: number
  product_name: string
  product_image?: string | null
  quantity: number
  price_at_purchase: number
  total_item_price: number
  fulfillment_status: FulfillmentStatus
  tracking_number?: string | null
  carrier_name?: string | null
  order_date?: string | null
  customer_name: string
  customer_email: string
  shipping_address: string
  shipping_city?: string | null
  shipping_state?: string | null
  payment_status: string
  updated_at?: string | null
}

export interface SellerOrdersListResponse {
  total: number
  orders: SellerOrderItem[]
}

export interface FulfillmentUpdatePayload {
  fulfillment_status: FulfillmentStatus
  tracking_number?: string
  carrier_name?: string
}

// --- Returns & Refunds ---

export type ReturnStatus =
  | 'PENDING'
  | 'ACCEPTED'
  | 'REJECTED'
  | 'PICKUP_IN_PROGRESS'
  | 'RECEIVED'
  | 'INSPECTION'
  | 'APPROVED'
  | 'COMPLETED'
  | 'CANCELLED'

export interface SellerReturnItem {
  id: number
  order_item_id: number
  order_id: number
  product_id: number
  product_name: string
  quantity: number
  reason: string
  status: ReturnStatus
  request_type?: 'RETURN' | 'EXCHANGE' | 'REPLACEMENT' | string
  requested_variant_id?: number | null
  price_difference_amount?: number | null
  price_difference_status?: string | null
  evidence_urls?: string[]
  pickup_status?: string
  pickup?: {
    pickup_mode: 'MANUAL' | 'SHIPROCKET' | string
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
  } | null
  inspection_passed?: boolean | null
  inspection_notes?: string | null
  replacement_tracking_number?: string | null
  replacement_dispatched_at?: string | null
  seller_notes?: string | null
  customer_name: string
  created_at?: string | null
  updated_at?: string | null
}

export interface SellerReturnsListResponse {
  total: number
  returns: SellerReturnItem[]
}

export interface ReturnReviewPayload {
  status: 'ACCEPTED' | 'REJECTED'
  seller_notes?: string
  restock_inventory?: boolean
}

export interface PickupSchedulePayload {
  scheduled_at: string
  pickup_name: string
  pickup_phone: string
  pickup_address: string
  pickup_city: string
  pickup_state: string
  pickup_pincode: string
  courier_name?: string
  tracking_number?: string
  tracking_url?: string
}

export interface PickupStatusPayload {
  status: 'ASSIGNED' | 'PICKED_UP' | 'IN_TRANSIT' | 'DELIVERED_TO_SELLER' | 'FAILED' | 'CANCELLED'
  description?: string
  location?: string
  courier_name?: string
  tracking_number?: string
  tracking_url?: string
  failure_reason?: string
}

export interface ReturnInspectionPayload {
  passed: boolean
  notes: string
}

export interface ReplacementDispatchPayload {
  carrier_name: string
  tracking_number: string
  tracking_url?: string
}

export type RefundStatus = 'REQUESTED' | 'APPROVED' | 'PROCESSED' | 'REJECTED'

export interface SellerRefundItem {
  id: number
  order_item_id: number
  order_id: number
  product_name: string
  amount: number
  reason: string
  status: RefundStatus
  notes?: string | null
  customer_name: string
  created_at?: string | null
  updated_at?: string | null
}

export interface SellerRefundsListResponse {
  total: number
  refunds: SellerRefundItem[]
}

export interface RefundReviewPayload {
  status?: 'APPROVED' | 'PROCESSED' | 'REJECTED'
  notes?: string
}

// --- Overview Stats & Profile ---

export interface SellerOverviewStats {
  shop_name: string
  total_products: number
  active_products: number
  inactive_products: number
  low_stock_products: number
  out_of_stock_products: number
  total_inventory?: number
  new_orders: number
  processing_orders: number
  ready_to_ship_orders?: number
  awaiting_shipment: number
  shipped_orders?: number
  completed_orders: number
  cancelled_orders?: number
  total_orders?: number
  pending_returns: number
  pending_refunds: number
  total_sales: number
  gross_sales?: number
  gross_sales_mtd?: number
  gross_sales_all_time?: number
  paid_revenue?: number
  paid_revenue_mtd?: number
  paid_revenue_all_time?: number
  refunds_amount?: number
  net_earnings?: number
  recent_orders: SellerOrderItem[]
  low_stock_items: SellerProduct[]
}

export interface SellerShopProfile {
  seller_id: number
  seller_name: string
  seller_email: string
  shop_name: string
  logo_url?: string | null
  banner_url?: string | null
  business_description?: string | null
  business_type?: string | null
  city?: string | null
  state?: string | null
  application_status: string
  member_since?: string | null
  approved_at?: string | null
  total_products: number
  total_orders: number
}

// Aliases for compatibility
export type SellerProfile = SellerShopProfile
export type CreateProductPayload = ProductCreatePayload
export type UpdateProductPayload = ProductUpdatePayload
export type StockAdjustmentPayload = InventoryAdjustmentPayload
export type UpdateFulfillmentPayload = FulfillmentUpdatePayload
export type UpdateReturnPayload = ReturnReviewPayload
export type UpdateRefundPayload = RefundReviewPayload
export type SellerReturnRequest = SellerReturnItem
export type SellerRefundRequest = SellerRefundItem
export type SellerOrder = SellerOrderItem
export type SellerTab = SellerActiveTab

export interface UpdateSellerProfilePayload {
  shop_name?: string
  logo_url?: string | null
  banner_url?: string | null
  business_description?: string | null
  business_type?: string | null
  city?: string | null
  state?: string | null
}

// ==========================================
// PHASE 4: NOTIFICATIONS, FORECAST, INSIGHTS, AUDIT
// ==========================================

export interface SellerNotificationItem {
  id: number
  seller_id: number
  category: string
  title: string
  message: string
  link?: string | null
  is_read: boolean
  created_at?: string | null
}

export interface SellerNotificationListResponse {
  items: SellerNotificationItem[]
  total: number
  unread_count: number
  page: number
  limit: number
}

export interface InventoryForecastItem {
  product_id: number
  name: string
  sku?: string | null
  image_url?: string | null
  current_stock: number
  units_sold_7d: number
  units_sold_30d: number
  units_sold_90d: number
  daily_velocity: number
  days_remaining: number | null
  projected_stockout_date: string | null
  classification: 'CRITICAL' | 'WARNING' | 'HEALTHY' | 'SLOW_MOVING'
  suggested_reorder_qty: number
}

export interface InventoryForecastResponse {
  status_counts: {
    CRITICAL: number
    WARNING: number
    HEALTHY: number
    SLOW_MOVING: number
  }
  total_products: number
  items: InventoryForecastItem[]
}

export interface ProductProfitabilityItem {
  product_id: number
  name: string
  sku?: string | null
  image_url?: string | null
  selling_price: number
  cost_price: number | null
  has_cost_price: boolean
  unit_profit: number | null
  gross_margin_percent: number | null
  units_sold: number
  revenue: number
  total_cogs: number | null
  gross_profit: number | null
  stock_quantity: number
}

export interface ProductProfitabilityResponse {
  period: string
  total_revenue: number
  total_cogs: number
  total_gross_profit: number
  average_margin_percent: number
  configured_count: number
  unconfigured_count: number
  products: ProductProfitabilityItem[]
}

export interface ProductDemandItem {
  product_id: number
  name: string
  sku?: string | null
  image_url?: string | null
  price: number
  stock_quantity: number
  wishlist_count: number
  cart_quantity: number
  sales_30d: number
  units_sold?: number
  inquiries_count: number
  reviews_count: number
  average_rating: number
  demand_score: number
  is_high_interest_low_stock: boolean
  is_high_wishlist_low_sales: boolean
}

export interface ProductDemandResponse {
  total_products: number
  high_interest_low_stock_count: number
  high_wishlist_low_sales_count: number
  category_demand?: Array<{ category: string; units_sold: number; product_count: number }>
  items: ProductDemandItem[]
}

export interface ShippingAnalyticsResponse {
  period: string
  total_packages: number
  status_breakdown: Record<string, number>
  delivery_success_rate: number
  cancellation_rate: number
  average_dispatch_latency_hours: number
  estimated_transit_days: number
  top_regions: Array<{ state: string; orders_count: number; share_percent: number }>
}

export interface CustomerInsightsResponse {
  total_unique_customers: number
  first_time_customers: number
  repeat_customers: number
  repeat_customer_rate: number
  average_customer_ltv: number
  total_customer_spend: number
  top_customers: Array<{
    customer_name: string
    customer_email?: string | null
    city?: string | null
    state?: string | null
    orders_count: number
    total_spend: number
    first_order_date?: string | null
    latest_order_date?: string | null
  }>
  geographic_distribution: Array<{ location: string; customer_count: number }>
}

export interface SellerAuditLogItem {
  id: number
  seller_id: number
  actor_id?: number | null
  actor_name?: string | null
  actor_role?: string | null
  category: string
  action: string
  entity_type?: string | null
  entity_id?: string | null
  entity_name?: string | null
  previous_values?: Record<string, unknown> | null
  new_values?: Record<string, unknown> | null
  status: string
  reason?: string | null
  ip_address?: string | null
  created_at?: string | null
}

export interface SellerAuditLogResponse {
  items: SellerAuditLogItem[]
  total: number
  page: number
  limit: number
  total_pages: number
  has_next: boolean
  has_previous: boolean
  page_size?: number
  total_records?: number
  has_prev?: boolean
}

export interface BulkPricePreviewItem {
  id: number
  name: string
  sku: string | null
  image_url: string | null
  category_name: string
  category_id: number | null
  current_price: number
  new_price: number
  diff: number
  is_invalid: boolean
  variants_count: number
}

export interface BulkPricePreviewResponse {
  total_affected: number
  items: BulkPricePreviewItem[]
  has_invalid_price: boolean
  invalid_count: number
}

