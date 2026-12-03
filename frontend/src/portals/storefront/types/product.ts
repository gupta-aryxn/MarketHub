/**
 * MarketHub Public Storefront Product Types
 */

export interface ProductVariant {
  id: number
  product_id: number
  sku: string
  title: string
  attributes: Record<string, unknown>
  price: number
  mrp?: number | null
  stock_quantity: number
  is_active: boolean
  is_in_stock: boolean
  images?: string[]
}

export interface SellerPublicInfo {
  seller_id: number
  shop_name: string
  slug?: string | null
  business_description?: string | null
  city?: string | null
  state?: string | null
  is_verified: boolean
  member_since?: string | null
  average_rating?: number | null
  total_reviews: number
  has_sufficient_ratings: boolean
  other_products: PublicProduct[]
}

export interface DeliveryCheckResult {
  pincode: string
  is_serviceable: boolean
  estimated_delivery_days: number
  estimated_delivery_date: string
  shipping_fee: number
  cod_available: boolean
  message: string
}

export interface ProductInquiryReply {
  id: number
  query_id: number
  sender_id?: number | null
  sender_role: string
  sender_name?: string | null
  message: string
  created_at?: string | null
}

export interface ProductInquiry {
  id: number
  product_id: number
  seller_id?: number | null
  user_id?: number | null
  name: string
  question: string
  subject: string
  status: string
  created_at?: string | null
  replies: ProductInquiryReply[]
}

export interface PublicProduct {
  id: number
  name: string
  description?: string | null
  price: number
  category_id: number
  category_name?: string | null
  category?: string | null
  image_url?: string | null
  images?: string[] | null
  stock_quantity: number
  is_in_stock: boolean
  availability_status: 'IN_STOCK' | 'LOW_STOCK' | 'OUT_OF_STOCK'
  store_name?: string | null
  store_slug?: string | null
  seller_id?: number | null
  specifications?: Record<string, unknown> | null
  is_cod_eligible?: boolean
  is_returnable?: boolean
  return_window_days?: number
  warranty_duration?: string | null
  warranty_details?: string | null
  min_price?: number | null
  max_price?: number | null
  has_variants?: boolean
  variant_count?: number
  variants?: ProductVariant[]
  seller_info?: SellerPublicInfo | null
  similarity_score?: number | null
}

export interface SimilarProductsResponse {
  items: PublicProduct[]
  total: number
  is_semantic: boolean
}

export interface PublicProductsResponse {
  total: number
  total_count?: number
  current_page?: number
  page_size?: number
  total_pages?: number
  products: PublicProduct[]
}

export interface StorefrontCategory {
  id: number
  name: string
  slug: string
  image: string
  description?: string | null
  product_count?: number
}

export type ProductSortOption = 'relevance' | 'price_asc' | 'price_desc' | 'newest'

export interface SearchProductsParams {
  q?: string
  categoryId?: number
  minPrice?: number
  maxPrice?: number
  inStock?: boolean
  sellerId?: number
  sort?: ProductSortOption
  page?: number
  limit?: number
  suggest?: boolean
}

export interface SearchProductsResponse {
  total: number
  page: number
  limit: number
  total_pages: number
  products: PublicProduct[]
  original_query?: string
  normalized_query?: string
  category_facets?: Record<string, number>
  search_mode?: 'hybrid' | 'keyword' | 'semantic_fallback' | 'postgresql_fallback' | string
  search_diagnostics?: Record<string, unknown> | null
}

export interface AICompareProductItem {
  id: number
  name: string
  image_url?: string | null
  price: number
  original_price?: number | null
  deal_percentage?: number | null
  average_rating: number
  review_count: number
  stock_quantity: number
  is_in_stock: boolean
  warranty_duration?: string | null
  return_window_days: number
  is_cod_eligible: boolean
  store_name?: string | null
  specifications: Record<string, unknown>
  winner_tag?: string | null
  is_current: boolean
}

export interface AICompareResponse {
  source_product_id: number
  source_category_id?: number | null
  source_category_name?: string | null
  items: AICompareProductItem[]
  comparison_summary: string
  spec_keys: string[]
  provider: string
  is_fallback: boolean
}

export interface ProductAskAIResponse {
  product_id: number
  question: string
  answer: string
  grounded_sources: string[]
  provider: string
  is_fallback: boolean
}
