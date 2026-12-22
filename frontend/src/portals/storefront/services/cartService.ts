/**
 * MarketHub Shopping Cart Service
 * Provides reactive CustomEvent synchronization and persistent backend synchronization for authenticated users.
 */

import { CART_ENDPOINTS } from '../../../shared/constants/auth'
import { authorizedFetch, getToken, handleSessionExpired } from '../../../shared/services/authService'
import { telemetryService } from './telemetryService'
import type { CartResponse } from '../types/order'

export interface CartItem {
  id: string // composite key: `${productId}-${variantId || variant || 'standard'}`
  backendItemId?: number
  productId: number
  variantId?: number | null
  name: string
  price: number
  imageUrl?: string | null
  variant?: string | null
  quantity: number
  maxStock: number
  isAvailable?: boolean
  sellerId?: number
  storeName?: string | null
  addedAt: string
}

const GUEST_CART_STORAGE_KEY = 'markethub_cart_guest'
const USER_CART_STORAGE_PREFIX = 'markethub_cart_user_'

class CartService {
  private syncQueues = new Map<string, Promise<void>>()
  private backendItemIds = new Map<string, number>()
  private cartRevision = 0
  private activeUserId: number | null = null
  private backendQueue: Promise<void> = Promise.resolve()
  private activationRequests = new Map<string, Promise<void>>()

  getCart(): CartItem[] {
    if (typeof window === 'undefined') return []
    return this.readCart(this.getStorageKey())
  }

  private getStorageKey(userId = this.activeUserId): string {
    return userId === null
      ? GUEST_CART_STORAGE_KEY
      : `${USER_CART_STORAGE_PREFIX}${userId}`
  }

  private readCart(key: string): CartItem[] {
    try {
      const raw = localStorage.getItem(key)
      if (!raw) return []
      return JSON.parse(raw) as CartItem[]
    } catch {
      return []
    }
  }

  private enqueueBackendOperation<T>(operation: () => Promise<T>): Promise<T> {
    const result = this.backendQueue.then(operation, operation)
    this.backendQueue = result.then(
      () => undefined,
      () => undefined
    )
    return result
  }

  /**
   * Select the active account cart and hydrate it from the server. Guest items
   * are merged once, then removed from guest storage after a successful sync.
   */
  async activateUser(userId: number): Promise<void> {
    const token = getToken()
    if (!token) return

    const requestKey = `${userId}:${token}`
    const existingRequest = this.activationRequests.get(requestKey)
    if (existingRequest) return existingRequest

    const request = this.loadUserCart(userId, token)
    this.activationRequests.set(requestKey, request)
    try {
      await request
    } finally {
      if (this.activationRequests.get(requestKey) === request) {
        this.activationRequests.delete(requestKey)
      }
    }
  }

  private async loadUserCart(userId: number, token: string): Promise<void> {
    this.activeUserId = userId
    this.cartRevision += 1
    this.dispatchUpdate(this.getCart())

    const cachedCart = this.getCart()
    const guestCart = this.readCart(GUEST_CART_STORAGE_KEY)
    const startingRevision = this.cartRevision
    try {
      await this.enqueueBackendOperation(async () => {
        if (getToken() !== token || this.activeUserId !== userId) return
        const response = await authorizedFetch(
          guestCart.length > 0 ? CART_ENDPOINTS.SYNC : CART_ENDPOINTS.GET,
          {
            method: guestCart.length > 0 ? 'POST' : 'GET',
            headers: {
              ...(guestCart.length > 0 ? { 'Content-Type': 'application/json' } : {}),
              Authorization: `Bearer ${token}`,
            },
            ...(guestCart.length > 0
              ? {
                  body: JSON.stringify({
                    items: guestCart.map((item) => ({
                      productId: item.productId,
                      variantId: item.variantId ?? null,
                      quantity: item.quantity,
                    })),
                  }),
                }
              : {}),
          }
        )

        if (response.status === 401) {
          if (getToken() === token) handleSessionExpired()
          return
        }
        if (!response.ok) {
          let detailMessage = ''
          try {
            const errorData = await response.json()
            if (errorData?.detail) {
              detailMessage = typeof errorData.detail === 'string' ? `: ${errorData.detail}` : `: ${JSON.stringify(errorData.detail)}`
            }
          } catch {
            // non-json response
          }
          throw new Error(`Cart synchronization failed (HTTP ${response.status}${detailMessage})`)
        }

        const backendCart: CartResponse = await response.json()
        if (getToken() !== token || this.activeUserId !== userId) return

        const accountCart = this.fromBackendCart(backendCart)
        this.backendItemIds = new Map(
          accountCart.map((item) => [item.id, item.backendItemId!])
        )

        if (this.cartRevision === startingRevision) {
          this.saveCart(accountCart)
        } else {
          const currentCart = this.getCart()
          const startingIds = new Set(cachedCart.map((item) => item.id))
          const currentById = new Map(currentCart.map((item) => [item.id, item]))
          const remoteIds = new Set(accountCart.map((item) => item.id))
          const reconciledCart = accountCart
            .filter((item) => !startingIds.has(item.id) || currentById.has(item.id))
            .map((item) => {
              const currentItem = currentById.get(item.id)
              return currentItem
                ? {
                    ...currentItem,
                    ...item,
                    quantity: currentItem.quantity,
                    backendItemId: item.backendItemId,
                  }
                : item
            })
          for (const item of currentCart) {
            if (!remoteIds.has(item.id)) reconciledCart.push(item)
          }
          this.saveCart(reconciledCart)
        }
        this.consumeGuestSnapshot(guestCart)
      })
    } catch (error) {
      this.dispatchSyncError(error)
    }
  }

  /** Clear account-specific in-memory state when the session ends. */
  setActiveUser(userId: number | null): void {
    if (this.activeUserId === userId) return
    this.activeUserId = userId
    this.cartRevision += 1
    this.backendItemIds.clear()
    this.dispatchUpdate(this.getCart())
  }

  addToCart(item: Omit<CartItem, 'id' | 'addedAt'>): { success: boolean; message: string; cart: CartItem[] } {
    const cart = this.getCart()
    const variantKey = item.variantId ? String(item.variantId) : 'standard'
    const compositeId = `${item.productId}-${variantKey}`

    const existingIndex = cart.findIndex(
      (i) => i.id === compositeId || (i.productId === item.productId && (item.variantId != null ? i.variantId === item.variantId : (i.variantId == null)))
    )

    if (existingIndex > -1) {
      const existing = cart[existingIndex]
      const newQty = existing.quantity + item.quantity
      if (newQty > item.maxStock) {
        return {
          success: false,
          message: `Cannot add more. Limit of ${item.maxStock} reached in stock.`,
          cart,
        }
      }
      cart[existingIndex] = {
        ...existing,
        id: compositeId,
        quantity: newQty,
        variantId: item.variantId ?? existing.variantId,
        variant: item.variant ?? existing.variant,
      }
    } else {
      if (item.quantity > item.maxStock) {
        return {
          success: false,
          message: `Selected quantity exceeds available stock (${item.maxStock}).`,
          cart,
        }
      }
      cart.unshift({
        ...item,
        id: compositeId,
        variantId: item.variantId ?? null,
        addedAt: new Date().toISOString(),
      })
    }

    this.saveCart(cart)

    // Fire-and-forget demand telemetry
    telemetryService.trackCartAdd(item.productId, 'CART')

    // Background sync to backend if user is authenticated
    const token = getToken()
    if (token && this.activeUserId !== null) {
      void this.syncItemToBackend(compositeId)
    }

    return {
      success: true,
      message: `Added ${item.name} ${item.variant ? `(${item.variant})` : ''} to bag!`,
      cart,
    }
  }

  updateQuantity(id: string, newQuantity: number): CartItem[] {
    const cart = this.getCart()
    const item = cart.find((i) => i.id === id)
    if (!item) return cart

    if (newQuantity <= 0) {
      return this.removeFromCart(id)
    }

    item.quantity = Math.min(newQuantity, item.maxStock)
    this.saveCart(cart)

    const token = getToken()
    if (token && this.activeUserId !== null) {
      void this.syncItemToBackend(id)
    }

    return cart
  }

  removeFromCart(id: string): CartItem[] {
    const cart = this.getCart()
    const item = cart.find((i) => i.id === id)
    const updated = cart.filter((i) => i.id !== id)
    this.saveCart(updated)

    // Fire-and-forget demand telemetry
    if (item) {
      telemetryService.trackCartRemove(item.productId, 'CART')
    }

    const token = getToken()
    if (token && this.activeUserId !== null && item) {
      void this.syncItemToBackend(id)
    }

    return updated
  }

  getCartCount(): number {
    return this.getCart().length
  }

  getCartSubtotal(): number {
    return this.getCart().reduce((sum, item) => sum + (item.price * item.quantity), 0)
  }

  async clearCart(): Promise<void> {
    if (typeof window === 'undefined') return
    const storageKey = this.getStorageKey()
    const token = this.activeUserId === null ? null : getToken()
    this.saveCartForKey(storageKey, [])
    this.backendItemIds.clear()
    if (this.activeUserId !== null) {
      this.saveCartForKey(GUEST_CART_STORAGE_KEY, [], false)
    }

    if (!token) return
    try {
      await this.enqueueBackendOperation(async () => {
        const response = await authorizedFetch(CART_ENDPOINTS.CLEAR, {
          method: 'DELETE',
          headers: { Authorization: `Bearer ${token}` },
        })
        if (response.status === 401) {
          if (getToken() === token) handleSessionExpired()
          return
        }
        if (!response.ok) throw new Error(`Cart clearing failed (HTTP ${response.status})`)
      })
    } catch (error) {
      this.dispatchSyncError(error)
    }
  }

  /**
   * Backward-compatible entry point for callers that only have a session.
   */
  async syncOnLogin(): Promise<void> {
    const userId = this.activeUserId
    if (userId !== null) await this.activateUser(userId)
  }

  private syncItemToBackend(compositeId: string): Promise<void> {
    const userId = this.activeUserId
    const token = getToken()
    if (userId === null || !token) return Promise.resolve()

    const previous = this.syncQueues.get(compositeId) || Promise.resolve()
    const task = previous
      .catch(() => {})
      .then(() =>
        this.enqueueBackendOperation(() => this.persistLatestItem(compositeId, userId, token))
      )
      .catch((error: unknown) => {
        this.dispatchSyncError(error)
      })
    this.syncQueues.set(compositeId, task)
    void task.finally(() => {
      if (this.syncQueues.get(compositeId) === task) {
        this.syncQueues.delete(compositeId)
      }
    })
    return task
  }

  private async persistLatestItem(
    compositeId: string,
    userId: number,
    token: string
  ): Promise<void> {
    if (getToken() !== token || this.activeUserId !== userId) return

    const headers = {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${token}`,
    }
    const currentCart = this.readCart(this.getStorageKey(userId))
    let item = currentCart.find((entry) => entry.id === compositeId)
    if (!item && compositeId.endsWith('-standard')) {
      const [prodIdStr] = compositeId.split('-')
      item = currentCart.find((entry) => String(entry.productId) === prodIdStr)
    }

    const backendItemId = item?.backendItemId ?? this.backendItemIds.get(compositeId)
    if (!item) {
      if (!backendItemId) return
      const removeResponse = await authorizedFetch(CART_ENDPOINTS.REMOVE_ITEM(backendItemId), {
        method: 'DELETE',
        headers: { Authorization: `Bearer ${token}` },
      })
      if (removeResponse.status === 401) {
        handleSessionExpired()
        return
      }
      if (removeResponse.status === 404) {
        // Item is already absent on the backend; treat removal as complete.
        this.backendItemIds.delete(compositeId)
        return
      }
      if (!removeResponse.ok) {
        let detailMessage = ''
        try {
          const errorData = await removeResponse.json()
          if (errorData?.detail) {
            detailMessage = typeof errorData.detail === 'string' ? `: ${errorData.detail}` : `: ${JSON.stringify(errorData.detail)}`
          }
        } catch {
          // non-json response
        }
        throw new Error(`Cart item removal failed (HTTP ${removeResponse.status}${detailMessage})`)
      }
      this.backendItemIds.delete(compositeId)
      return
    }

    if (backendItemId) {
      const response = await authorizedFetch(CART_ENDPOINTS.UPDATE_ITEM(backendItemId), {
        method: 'PATCH',
        headers,
        body: JSON.stringify({ quantity: item.quantity }),
      })
      if (response.status === 401) {
        handleSessionExpired()
        return
      }
      if (response.status === 404) {
        // Stale backendItemId (e.g. cart cleared/checked out on server): clear it and fall through to POST /api/cart/items.
        this.backendItemIds.delete(compositeId)
        const refreshedCart = this.readCart(this.getStorageKey(userId))
        const target = refreshedCart.find((entry) => entry.id === compositeId)
        if (target) {
          delete target.backendItemId
          this.saveCartForKey(this.getStorageKey(userId), refreshedCart, false)
        }
      } else if (!response.ok) {
        let detailMessage = ''
        try {
          const errorData = await response.json()
          if (errorData?.detail) {
            detailMessage = typeof errorData.detail === 'string' ? `: ${errorData.detail}` : `: ${JSON.stringify(errorData.detail)}`
          }
        } catch {
          // non-json response
        }
        throw new Error(`Cart quantity update failed (HTTP ${response.status}${detailMessage})`)
      } else {
        return
      }
    }

    const response = await authorizedFetch(CART_ENDPOINTS.ADD, {
      method: 'POST',
      headers,
      body: JSON.stringify({
        product_id: item.productId,
        variant_id: item.variantId ?? null,
        quantity: item.quantity,
      }),
    })
    if (response.status === 401) {
      handleSessionExpired()
      return
    }
    if (!response.ok) {
      if (response.status >= 400 && response.status < 500) {
        // Roll back rejected optimistic item so local bag matches server state
        const latestCart = this.readCart(this.getStorageKey(userId))
        const rolledBack = latestCart.filter((entry) => entry.id !== compositeId)
        if (rolledBack.length !== latestCart.length) {
          this.saveCartForKey(this.getStorageKey(userId), rolledBack, true)
        }
      }
      let detailMessage = ''
      try {
        const errorData = await response.json()
        if (errorData?.detail) {
          detailMessage = typeof errorData.detail === 'string' ? `: ${errorData.detail}` : `: ${JSON.stringify(errorData.detail)}`
        }
      } catch {
        // non-json response
      }
      throw new Error(`Cart item synchronization failed (HTTP ${response.status}${detailMessage})`)
    }

    const data: CartResponse = await response.json()
    if (!getToken() || this.activeUserId !== userId) return
    const matched = data.items.find((entry) => {
      if (item.variantId != null) {
        return entry.product_id === item.productId && entry.variant_id === item.variantId
      }
      return entry.product_id === item.productId
    })
    if (!matched) {
      throw new Error('Cart item synchronization returned no matching item')
    }

    const resolvedVariantId = matched.variant_id ?? null
    const newCompositeId = `${item.productId}-${resolvedVariantId ?? 'standard'}`
    this.backendItemIds.set(newCompositeId, matched.id)
    if (newCompositeId !== compositeId) {
      this.backendItemIds.delete(compositeId)
    }

    const latestCart = this.readCart(this.getStorageKey(userId))
    const latestItem = latestCart.find((entry) => entry.id === compositeId || entry.id === newCompositeId || (entry.productId === item.productId && (entry.variantId ?? null) === (item.variantId ?? null)))
    if (!latestItem) {
      await this.persistLatestItem(newCompositeId, userId, token)
      return
    }
    latestItem.backendItemId = matched.id
    latestItem.id = newCompositeId
    latestItem.variantId = resolvedVariantId
    if (matched.variant_title) {
      latestItem.variant = matched.variant_title
    }
    latestItem.price = matched.price
    latestItem.maxStock = matched.max_stock
    latestItem.quantity = Math.min(latestItem.quantity, matched.max_stock)
    this.saveCart(latestCart)
    if (latestItem.quantity !== matched.quantity && latestItem.quantity > 0) {
      // Only sync once if quantity still differs within valid stock
      const patchRes = await authorizedFetch(CART_ENDPOINTS.UPDATE_ITEM(matched.id), {
        method: 'PATCH',
        headers,
        body: JSON.stringify({ quantity: latestItem.quantity }),
      })
      if (patchRes.status === 401) {
        handleSessionExpired()
      }
    }
  }

  private dispatchSyncError(error: unknown): void {
    if (typeof window === 'undefined') return
    const rawMessage = error instanceof Error ? error.message : ''
    const message =
      rawMessage && !rawMessage.toLowerCase().includes('failed to fetch')
        ? rawMessage
        : 'Cart changes could not be synchronized. Please verify your connection.'
    window.dispatchEvent(new CustomEvent('markethub:cart-sync-error', { detail: { message } }))
  }

  private saveCart(cart: CartItem[]): void {
    if (typeof window === 'undefined') return
    this.saveCartForKey(this.getStorageKey(), cart)
  }

  private saveCartForKey(key: string, cart: CartItem[], dispatchUpdate = true): void {
    if (typeof window === 'undefined') return
    try {
      localStorage.setItem(key, JSON.stringify(cart))
      this.cartRevision += 1
      if (dispatchUpdate) this.dispatchUpdate(cart)
    } catch (error) {
      this.dispatchSyncError(error)
    }
  }

  private consumeGuestSnapshot(snapshot: CartItem[]): void {
    if (snapshot.length === 0) return
    const currentGuestCart = this.readCart(GUEST_CART_STORAGE_KEY)
    const consumed = new Map(snapshot.map((item) => [item.id, item.quantity]))
    const remaining = currentGuestCart.flatMap((item) => {
      const consumedQuantity = consumed.get(item.id)
      if (consumedQuantity === undefined) return [item]
      if (item.quantity <= consumedQuantity) return []
      return [{ ...item, quantity: item.quantity - consumedQuantity }]
    })
    if (remaining.length !== currentGuestCart.length) {
      this.saveCartForKey(GUEST_CART_STORAGE_KEY, remaining)
    }
  }

  private fromBackendCart(backendCart: CartResponse): CartItem[] {
    return backendCart.items.map((item) => ({
      id: `${item.product_id}-${item.variant_id ?? 'standard'}`,
      backendItemId: item.id,
      productId: item.product_id,
      variantId: item.variant_id,
      name: item.product_name,
      price: item.price,
      imageUrl: item.image_url,
      variant: item.variant_title,
      quantity: item.quantity,
      maxStock: item.max_stock,
      isAvailable: item.is_available,
      sellerId: item.seller_id,
      storeName: item.store_name,
      addedAt: new Date().toISOString(),
    }))
  }

  private dispatchUpdate(cart: CartItem[]): void {
    if (typeof window !== 'undefined') {
      window.dispatchEvent(
        new CustomEvent('markethub:cart-updated', {
          detail: {
            cart,
            count: cart.length,
            subtotal: cart.reduce((sum, i) => sum + i.price * i.quantity, 0),
          },
        })
      )
    }
  }
}

export const cartService = new CartService()
