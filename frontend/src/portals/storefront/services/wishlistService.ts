/**
 * MarketHub client-side wishlist with guest storage and authenticated persistence.
 */

import { WISHLIST_ENDPOINTS } from '../../../shared/constants/auth'
import { authorizedFetch, getToken, handleSessionExpired } from '../../../shared/services/authService'
import { telemetryService } from './telemetryService'

export interface WishlistItem {
  productId: number
  name: string
  price: number
  imageUrl?: string | null
  categoryTitle?: string | null
  isInStock?: boolean
  stockQuantity?: number
  discount?: number | string | null
  addedAt: string
}

interface ApiWishlistItem {
  product_id: number
  name: string
  price: number
  image_url?: string | null
  category_name?: string | null
  is_in_stock?: boolean
  added_at: string
}

interface ApiWishlistResponse {
  items: ApiWishlistItem[]
  total: number
}

const WISHLIST_STORAGE_KEY = 'markethub_wishlist'
const ACTIVE_USER_STORAGE_KEY = 'markethub_wishlist_user'

class WishlistService {
  private activeUserId: number | null = this.readActiveUserId()
  private pendingUpdates = new Map<number, Promise<void>>()
  private wishlistRevision = 0

  getWishlist(): WishlistItem[] {
    if (typeof window === 'undefined') return []
    return this.readWishlist(this.storageKey())
  }

  isInWishlist(productId: number): boolean {
    return this.getWishlist().some((item) => item.productId === productId)
  }

  toggleWishlist(product: {
    id: number
    name: string
    price: number
    image_url?: string | null
    category_name?: string | null
    category?: string | null
    is_in_stock?: boolean
    stock_quantity?: number
    discount?: number | string | null
  }): { inWishlist: boolean; message: string; wishlist: WishlistItem[] } {
    let wishlist = this.getWishlist()
    const exists = wishlist.some((item) => item.productId === product.id)

    if (exists) {
      wishlist = wishlist.filter((item) => item.productId !== product.id)
    } else {
      const inStock =
        product.is_in_stock !== undefined
          ? product.is_in_stock
          : product.stock_quantity !== undefined
            ? product.stock_quantity > 0
            : true

      wishlist.unshift({
        productId: product.id,
        name: product.name,
        price: product.price,
        imageUrl: product.image_url,
        categoryTitle: product.category_name || product.category || 'Curated',
        isInStock: inStock,
        stockQuantity: product.stock_quantity,
        discount: product.discount ?? null,
        addedAt: new Date().toISOString(),
      })
    }

    this.wishlistRevision += 1
    this.saveWishlist(wishlist)

    // Fire-and-forget demand telemetry
    if (exists) {
      telemetryService.trackWishlistRemove(product.id, 'WISHLIST')
    } else {
      telemetryService.trackWishlistAdd(product.id, 'WISHLIST')
    }

    if (getToken() && this.activeUserId !== null) {
      this.queueProductUpdate(product.id)
    }

    return {
      inWishlist: !exists,
      message: exists
        ? `Removed ${product.name} from your wishlist`
        : `Saved ${product.name} to your wishlist!`,
      wishlist,
    }
  }

  addToWishlist(product: {
    id: number
    name: string
    price: number
    image_url?: string | null
    category_name?: string | null
    category?: string | null
    is_in_stock?: boolean
    stock_quantity?: number
    discount?: number | string | null
  }): { added: boolean; message: string; wishlist: WishlistItem[] } {
    const wishlist = this.getWishlist()
    if (wishlist.some((item) => item.productId === product.id)) {
      return {
        added: false,
        message: `${product.name} is already in your wishlist`,
        wishlist,
      }
    }

    const inStock =
      product.is_in_stock !== undefined
        ? product.is_in_stock
        : product.stock_quantity !== undefined
          ? product.stock_quantity > 0
          : true

    wishlist.unshift({
      productId: product.id,
      name: product.name,
      price: product.price,
      imageUrl: product.image_url,
      categoryTitle: product.category_name || product.category || 'Curated',
      isInStock: inStock,
      stockQuantity: product.stock_quantity,
      discount: product.discount ?? null,
      addedAt: new Date().toISOString(),
    })

    this.wishlistRevision += 1
    this.saveWishlist(wishlist)

    // Fire-and-forget demand telemetry
    telemetryService.trackWishlistAdd(product.id, 'WISHLIST')

    if (getToken() && this.activeUserId !== null) {
      this.queueProductUpdate(product.id)
    }

    return {
      added: true,
      message: `Saved ${product.name} to your wishlist!`,
      wishlist,
    }
  }

  removeFromWishlist(productId: number): { message: string; wishlist: WishlistItem[] } {
    let wishlist = this.getWishlist()
    const item = wishlist.find((i) => i.productId === productId)
    const name = item?.name || 'Item'

    wishlist = wishlist.filter((i) => i.productId !== productId)
    this.wishlistRevision += 1
    this.saveWishlist(wishlist)

    // Fire-and-forget demand telemetry
    telemetryService.trackWishlistRemove(productId, 'WISHLIST')

    if (getToken() && this.activeUserId !== null) {
      this.queueProductUpdate(productId)
    }

    return {
      message: `Removed ${name} from your wishlist`,
      wishlist,
    }
  }

  clearWishlist(): void {
    const previous = this.getWishlist()
    this.saveWishlist([])
    this.wishlistRevision += 1

    if (getToken() && this.activeUserId !== null) {
      for (const item of previous) {
        this.queueProductUpdate(item.productId)
      }
    }
  }

  async refreshFromServer(): Promise<WishlistItem[]> {
    const token = getToken()
    if (!token || this.activeUserId === null) {
      return this.getWishlist()
    }

    try {
      const response = await authorizedFetch(WISHLIST_ENDPOINTS.GET, {
        headers: { Authorization: `Bearer ${token}` },
      })
      if (!response.ok) {
        this.handleApiError(response.status, 'Could not fetch your saved wishlist.')
        return this.getWishlist()
      }
      const data = (await response.json()) as ApiWishlistResponse
      const items = this.fromApiWishlist(data)
      this.saveWishlist(items)
      return items
    } catch {
      return this.getWishlist()
    }
  }

  getWishlistCount(): number {
    return this.getWishlist().length
  }

  async syncOnLogin(userId: number): Promise<void> {
    const token = getToken()
    if (!token || !Number.isInteger(userId) || userId <= 0) return

    this.activeUserId = userId
    this.saveActiveUserId(userId)
    const guestWishlist = this.readWishlist(WISHLIST_STORAGE_KEY)

    try {
      const response = await authorizedFetch(WISHLIST_ENDPOINTS.GET, {
        headers: { Authorization: `Bearer ${token}` },
      })
      if (!response.ok) {
        this.handleApiError(response.status, 'Could not load your saved wishlist.')
        throw new Error(`Wishlist request failed with status ${response.status}`)
      }

      const remoteWishlist = this.fromApiWishlist((await response.json()) as ApiWishlistResponse)
      const remoteIds = new Set(remoteWishlist.map((item) => item.productId))
      const guestItemsToSync = guestWishlist.filter((item) => !remoteIds.has(item.productId))

      for (const item of guestItemsToSync) {
        const addResponse = await authorizedFetch(WISHLIST_ENDPOINTS.ADD, {
          method: 'POST',
          headers: {
            Authorization: `Bearer ${token}`,
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({ product_id: item.productId }),
        })
        if (!addResponse.ok) {
          this.handleApiError(addResponse.status, 'Some saved items could not be synchronized.')
          throw new Error(`Wishlist item synchronization failed with status ${addResponse.status}`)
        }
      }

      await Promise.all(this.pendingUpdates.values())
      const revisionBeforeRefresh = this.wishlistRevision
      const finalResponse = await authorizedFetch(WISHLIST_ENDPOINTS.GET, {
        headers: { Authorization: `Bearer ${token}` },
      })
      if (!finalResponse.ok) {
        this.handleApiError(finalResponse.status, 'Could not refresh your saved wishlist.')
        throw new Error(`Wishlist refresh failed with status ${finalResponse.status}`)
      }

      if (this.activeUserId !== userId) return
      const synchronizedWishlist = this.fromApiWishlist((await finalResponse.json()) as ApiWishlistResponse)
      if (revisionBeforeRefresh === this.wishlistRevision) {
        this.saveWishlist(synchronizedWishlist)
        localStorage.removeItem(WISHLIST_STORAGE_KEY)
      }
    } catch (error) {
      if (this.activeUserId !== userId) return
      const localWishlist = this.readWishlist(this.storageKey())
      const existingIds = new Set(localWishlist.map((item) => item.productId))
      const fallbackWishlist = [
        ...localWishlist,
        ...guestWishlist.filter((item) => !existingIds.has(item.productId)),
      ]
      if (this.activeUserId === userId) this.saveWishlist(fallbackWishlist)
      this.dispatchSyncError(
        error instanceof Error ? error.message : 'Wishlist synchronization failed. Please retry.'
      )
    }
  }

  clearActiveUser(): void {
    this.activeUserId = null
    try {
      sessionStorage.removeItem(ACTIVE_USER_STORAGE_KEY)
    } catch {
      // Storage may be disabled; the in-memory state is still cleared.
    }
    this.dispatchUpdate(this.getWishlist())
  }

  private queueProductUpdate(productId: number): void {
    const userId = this.activeUserId
    const previous = this.pendingUpdates.get(productId) || Promise.resolve()
    const update = previous
      .catch(() => undefined)
      .then(async () => {
        const token = getToken()
        if (!token || userId === null || this.activeUserId !== userId) return
        const shouldExist = this.isInWishlist(productId)
        const response = shouldExist
          ? await fetch(WISHLIST_ENDPOINTS.ADD, {
            method: 'POST',
            headers: {
              Authorization: `Bearer ${token}`,
              'Content-Type': 'application/json',
            },
            body: JSON.stringify({ product_id: productId }),
          })
          : await fetch(WISHLIST_ENDPOINTS.REMOVE_ITEM(productId), {
            method: 'DELETE',
            headers: { Authorization: `Bearer ${token}` },
          })
        if (!response.ok) {
          this.handleApiError(response.status, 'Wishlist changes could not be synchronized.')
          throw new Error(`Wishlist update failed with status ${response.status}`)
        }
      })
      .catch((error: unknown) => {
        if (this.activeUserId === userId) {
          this.dispatchSyncError(
            error instanceof Error ? error.message : 'Wishlist changes could not be synchronized.'
          )
        }
      })
      .finally(() => {
        if (this.pendingUpdates.get(productId) === update) {
          this.pendingUpdates.delete(productId)
        }
      })

    this.pendingUpdates.set(productId, update)
  }

  private fromApiWishlist(response: ApiWishlistResponse): WishlistItem[] {
    return response.items.map((item) => ({
      productId: item.product_id,
      name: item.name,
      price: item.price,
      imageUrl: item.image_url,
      categoryTitle: item.category_name || 'Curated',
      isInStock: item.is_in_stock ?? true,
      addedAt: item.added_at,
    }))
  }

  private storageKey(): string {
    return this.activeUserId === null
      ? WISHLIST_STORAGE_KEY
      : `${WISHLIST_STORAGE_KEY}_${this.activeUserId}`
  }

  private readWishlist(key: string): WishlistItem[] {
    try {
      const raw = localStorage.getItem(key)
      if (!raw) return []
      const parsed: unknown = JSON.parse(raw)
      if (!Array.isArray(parsed)) return []
      return parsed.filter(
        (item): item is WishlistItem =>
          typeof item === 'object' &&
          item !== null &&
          'productId' in item &&
          typeof item.productId === 'number'
      )
    } catch {
      return []
    }
  }

  private readActiveUserId(): number | null {
    try {
      const userId = Number(sessionStorage.getItem(ACTIVE_USER_STORAGE_KEY))
      return Number.isInteger(userId) && userId > 0 ? userId : null
    } catch {
      return null
    }
  }

  private saveActiveUserId(userId: number): void {
    try {
      sessionStorage.setItem(ACTIVE_USER_STORAGE_KEY, String(userId))
    } catch {
      this.dispatchSyncError('Wishlist could not be stored for this session.')
    }
  }

  private saveWishlist(wishlist: WishlistItem[]): void {
    if (typeof window === 'undefined') return
    try {
      localStorage.setItem(this.storageKey(), JSON.stringify(wishlist))
    } catch {
      this.dispatchSyncError('Wishlist changes could not be saved in this browser.')
    }
    this.dispatchUpdate(wishlist)
  }

  private dispatchUpdate(wishlist: WishlistItem[]): void {
    if (typeof window === 'undefined') return
    window.dispatchEvent(
      new CustomEvent('markethub:wishlist-updated', {
        detail: { wishlist, count: wishlist.length },
      })
    )
  }

  private handleApiError(status: number, message: string): void {
    if (status === 401) {
      handleSessionExpired(message)
    }
  }

  private dispatchSyncError(message: string): void {
    if (typeof window !== 'undefined') {
      const cleanMessage =
        !message || message.toLowerCase().includes('failed to fetch')
          ? 'Wishlist changes could not be synchronized. Please verify your connection.'
          : message
      window.dispatchEvent(new CustomEvent('markethub:wishlist-sync-error', { detail: { message: cleanMessage } }))
    }
  }
}

export const wishlistService = new WishlistService()
