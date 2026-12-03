/**
 * MarketHub Client-side Recently Viewed Products Service
 * Automatically records viewed products in localStorage for quick navigation.
 */

import type { PublicProduct } from '../types/product'

const RECENTLY_VIEWED_KEY = 'markethub_recently_viewed'
const MAX_RECENT_ITEMS = 10

class RecentlyViewedService {
  getRecentlyViewed(excludeProductId?: number): PublicProduct[] {
    if (typeof window === 'undefined') return []
    try {
      const raw = localStorage.getItem(RECENTLY_VIEWED_KEY)
      if (!raw) return []
      const items = JSON.parse(raw) as PublicProduct[]
      if (excludeProductId) {
        return items.filter((p) => p.id !== excludeProductId)
      }
      return items
    } catch {
      return []
    }
  }

  addRecentlyViewed(product: PublicProduct): void {
    if (typeof window === 'undefined' || !product || !product.id) return
    try {
      let items = this.getRecentlyViewed()
      // Remove product if already present so it moves to front
      items = items.filter((p) => p.id !== product.id)
      items.unshift(product)
      if (items.length > MAX_RECENT_ITEMS) {
        items = items.slice(0, MAX_RECENT_ITEMS)
      }
      localStorage.setItem(RECENTLY_VIEWED_KEY, JSON.stringify(items))
    } catch {
      // ignore
    }
  }
}

export const recentlyViewedService = new RecentlyViewedService()

