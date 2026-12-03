/**
 * TypeScript type definitions for the MarketHub Admin-Controlled Homepage Management System.
 * Fully backed by PostgreSQL genuine catalog tables and admin draft/published configurations.
 */

import type { PublicProduct, StorefrontCategory } from './product'

export type HomepageSectionKey =
  | 'categories'
  | 'trending'
  | 'deals'
  | 'featured'
  | 'new_arrivals'
  | string

export type HomepageSectionMode = 'MANUAL' | 'AUTOMATIC'

export interface HomepageItem {
  id: number
  section_id: number
  product_id?: number | null
  category_id?: number | null
  display_order: number
  badge_text?: string | null
  original_price?: number | null
  deal_price?: number | null
  discount_percentage?: number | null
  start_date?: string | null
  end_date?: string | null
  is_active: boolean
  product?: PublicProduct | null
  category?: StorefrontCategory | null
}

export interface HomepageSection {
  id: number
  section_key: HomepageSectionKey
  title: string
  subtitle?: string | null
  is_enabled: boolean
  display_order: number
  mode: HomepageSectionMode
  max_items: number
  is_published: boolean
  updated_at?: string | null
  items: HomepageItem[]
  products: PublicProduct[]
  categories: StorefrontCategory[]
}

export interface HomepageConfig {
  sections: HomepageSection[]
  is_published: boolean
  has_unpublished_changes: boolean
  published_at?: string | null
}

export interface CatalogProductsResponse {
  total: number
  items: PublicProduct[]
}

export interface HomepageSectionUpdatePayload {
  title?: string
  subtitle?: string
  is_enabled?: boolean
  display_order?: number
  mode?: HomepageSectionMode
  max_items?: number
}

export interface HomepageItemCreatePayload {
  product_id?: number
  category_id?: number
  display_order?: number
  badge_text?: string
  original_price?: number
  deal_price?: number
  discount_percentage?: number
  start_date?: string
  end_date?: string
  is_active?: boolean
}

export interface HomepageItemUpdatePayload {
  display_order?: number
  badge_text?: string | null
  original_price?: number | null
  deal_price?: number | null
  discount_percentage?: number | null
  start_date?: string | null
  end_date?: string | null
  is_active?: boolean
}

export interface HomepageReorderSectionsPayload {
  section_orders: Array<{
    section_key: string
    display_order: number
  }>
}

export interface HomepageReorderItemsPayload {
  item_orders: Array<{
    id: number
    display_order: number
  }>
}


