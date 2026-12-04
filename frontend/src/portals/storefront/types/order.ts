import type { PublicProduct } from './product'

export interface Address {
  id: number
  user_id: number
  full_name: string
  phone: string
  street_address: string
  apartment?: string | null
  city: string
  state: string
  pincode: string
  country: string
  is_default: boolean
  address_type: 'HOME' | 'WORK' | 'OTHER' | string
  created_at: string
  updated_at: string
}

export interface AddressCreatePayload {
  full_name: string
  phone: string
  street_address: string
  apartment?: string
  city: string
  state: string
  pincode: string
  country?: string
  is_default?: boolean
  address_type?: string
}

export type AddressUpdatePayload = Partial<AddressCreatePayload>

export interface CartItemDetail {
  id: number
  product_id: number
  product_name: string
  price: number
  image_url?: string | null
  variant_id?: number | null
  variant_title?: string | null
  sku?: string | null
  quantity: number
  max_stock: number
  seller_id: number
  store_name?: string | null
  subtotal: number
  is_available: boolean
}

export interface CartResponse {
  id: number
  items: CartItemDetail[]
  item_count: number
  subtotal: number
  shipping_estimate: number
  discount_amount: number
  total: number
}

export interface DirectBuyItem {
  product_id: number
  variant_id?: number | null
  quantity: number
}

export interface CheckoutLineItem {
  product_id: number
  product_name: string
  variant_id?: number | null
  variant_title?: string | null
  sku?: string | null
  image_url?: string | null
  unit_price: number
  quantity: number
  subtotal: number
  is_available: boolean
  seller_id: number
  store_name?: string | null
}

export interface CheckoutSellerGroup {
  seller_id: number
  store_name: string
  items: CheckoutLineItem[]
  group_subtotal: number
  group_shipping: number
  group_discount?: number
}

export interface CheckoutSummaryResponse {
  groups: CheckoutSellerGroup[]
  item_count: number
  subtotal: number
  shipping_fee: number
  discount_amount: number
  total: number
  cod_eligible_all: boolean
}

export interface OrderCreatePayload {
  address_id?: number | null
  shipping_address?: string
  shipping_city?: string
  shipping_state?: string
  shipping_pincode?: string
  shipping_phone?: string
  customer_name?: string
  payment_method?: 'COD' | 'PREPAID_PENDING' | string
  direct_buy_item?: DirectBuyItem | null
  customer_notes?: string
  idempotency_key?: string
}

export interface OrderItemPublic {
  id: number
  order_id: number
  product_id: number
  product_name: string
  variant_id?: number | null
  variant_title?: string | null
  sku?: string | null
  image_url?: string | null
  seller_id: number
  store_name?: string | null
  quantity: number
  price_at_purchase: number
  subtotal: number
  fulfillment_status: 'PROCESSING' | 'READY_TO_SHIP' | 'SHIPPED' | 'DELIVERED' | 'CANCELLED' | string
  carrier_name?: string | null
  tracking_number?: string | null
  shipped_at?: string | null
  delivered_at?: string | null
  return_request_id?: number | null
  return_status?: 'PENDING' | 'ACCEPTED' | 'REJECTED' | 'COMPLETED' | string | null
  return_request_type?: 'RETURN' | 'EXCHANGE' | 'REPLACEMENT' | string | null
  return_pickup_status?: string | null
  return_reason?: string | null
  return_requested_at?: string | null
  return_seller_notes?: string | null
}

export interface OrderSellerFulfillmentGroup {
  seller_id: number
  store_name: string
  fulfillment_status: string
  items: OrderItemPublic[]
  group_subtotal: number
}

export interface OrderResponse {
  id: number
  order_number: string
  buyer_id: number | null
  customer_name: string
  customer_email: string
  shipping_address: string
  shipping_phone?: string | null
  shipping_city?: string | null
  shipping_state?: string | null
  shipping_pincode?: string | null
  subtotal: number
  shipping_fee: number
  discount_amount: number
  total_amount: number
  payment_status: 'PENDING' | 'PAID' | 'FAILED' | 'REFUNDED' | string
  payment_method: 'COD' | 'PREPAID_PENDING' | string
  status: 'PENDING' | 'CONFIRMED' | 'PROCESSING' | 'SHIPPED' | 'DELIVERED' | 'CANCELLED' | string
  created_at: string
  items: OrderItemPublic[]
  seller_groups: OrderSellerFulfillmentGroup[]
}

export interface OrderListResponse {
  orders: OrderResponse[]
  total: number
  page?: number
  limit?: number
  total_pages?: number
}

export interface PublicStoreProfile {
  seller_id: number
  shop_name: string
  slug?: string | null
  business_type?: string | null
  business_description?: string | null
  city?: string | null
  state?: string | null
  logo_url?: string | null
  banner_url?: string | null
  is_verified: boolean
  member_since?: string | null
  product_count: number
  rating?: number | null
  average_rating?: number | null
  total_reviews: number
  has_sufficient_ratings: boolean
  categories: string[]
  products: PublicProduct[]
}

export type AddressResponse = Address
export type AddressCreate = AddressCreatePayload
export type AddressUpdate = AddressUpdatePayload
export type PublicStoreProfileResponse = PublicStoreProfile
