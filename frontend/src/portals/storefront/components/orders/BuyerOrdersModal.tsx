import { useState, useEffect, useMemo, useCallback, useRef } from 'react'
import type { OrderResponse, OrderItemPublic } from '../../types/order'
import {
  orderService,
  type BuyerReturnRequest,
  type ReturnRequestType,
  type ReturnVariantOption,
} from '../../services/orderService'
import { getToken } from '../../../../shared/services/authService'
import { API_BASE_URL } from '../../../../shared/constants/auth'
import { useServerEvents } from '../../../../shared/hooks/useServerEvents'
import { resolveProductImageUrl } from '../../services/productService'
import { cartService } from '../../services/cartService'
import { formatPrice } from '../../../../shared/utils/currency'
import { formatDate, formatDateTime } from '../../../../shared/utils/date'
import '../../../../styles/components/BuyerModals.css'

interface BuyerOrdersModalProps {
  isOpen: boolean
  onClose: () => void
  onNavigateProduct?: (productId: number) => void
  onAddToCartNotice?: (message: string) => void
  currentUser?: { id: number; email: string; name?: string; role?: string } | null
  onOpenAuthModal?: () => void
}

type OrderFilterTab = 'ALL' | 'ACTIVE' | 'DELIVERED' | 'CANCELLED' | 'RETURNS'

export function BuyerOrdersModal({
  isOpen,
  onClose,
  onNavigateProduct,
  onAddToCartNotice,
  currentUser,
  onOpenAuthModal,
}: BuyerOrdersModalProps) {
  const overlayRef = useRef<HTMLDivElement>(null)
  const modalBodyRef = useRef<HTMLDivElement>(null)

  const [orders, setOrders] = useState<OrderResponse[]>([])
  const [totalOrders, setTotalOrders] = useState(0)
  const [ordersPage, setOrdersPage] = useState(1)
  const [isLoadingMoreOrders, setIsLoadingMoreOrders] = useState(false)
  const ordersPageSize = 10
  const [returnRequests, setReturnRequests] = useState<BuyerReturnRequest[]>([])
  const [isLoading, setIsLoading] = useState(false)
  const [isRefreshing, setIsRefreshing] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [isAuthRequired, setIsAuthRequired] = useState(false)

  // Filters & Search
  const [statusFilter, setStatusFilter] = useState<OrderFilterTab>('ALL')
  const [searchQuery, setSearchQuery] = useState('')

  // UI state
  const [copiedOrderId, setCopiedOrderId] = useState<number | null>(null)
  const [expandedTracking, setExpandedTracking] = useState<Record<number, boolean>>({})
  const [addedItemNotice, setAddedItemNotice] = useState<number | null>(null)

  // Cancel action states
  const [cancellingOrderId, setCancellingOrderId] = useState<number | null>(null)
  const [cancelReason, setCancelReason] = useState('')
  const [isSubmittingCancel, setIsSubmittingCancel] = useState(false)

  // Return request states
  const [returningItemId, setReturningItemId] = useState<number | null>(null)
  const [returnReason, setReturnReason] = useState('')
  const [isSubmittingReturn, setIsSubmittingReturn] = useState(false)
  const [returnType, setReturnType] = useState<ReturnRequestType>('RETURN')
  const [returnQuantity, setReturnQuantity] = useState(1)
  const [requestedVariantId, setRequestedVariantId] = useState<number | null>(null)
  const [exchangeOptions, setExchangeOptions] = useState<ReturnVariantOption[]>([])
  const [isLoadingOptions, setIsLoadingOptions] = useState(false)
  const [evidenceFiles, setEvidenceFiles] = useState<File[]>([])
  const [returnFormError, setReturnFormError] = useState<string | null>(null)

  const fetchOrdersData = useCallback(async () => {
    const token = getToken()
    if (!token) {
      setIsAuthRequired(true)
      setIsLoading(false)
      setIsRefreshing(false)
      return
    }

    try {
      const [ordersRes, returnsRes] = await Promise.allSettled([
        orderService.getMyOrders(1, ordersPageSize),
        orderService.fetchBuyerReturnRequests(),
      ])

      if (ordersRes.status === 'fulfilled') {
        setOrders(ordersRes.value.orders || [])
        setTotalOrders(ordersRes.value.total || 0)
        setOrdersPage(1)
      } else {
        const reason = ordersRes.reason
        const errMsg = reason instanceof Error ? reason.message : 'Could not retrieve your purchase history.'
        if (errMsg.toLowerCase().includes('sign in') || errMsg.toLowerCase().includes('authenticated')) {
          setIsAuthRequired(true)
        } else {
          setError(errMsg)
        }
      }

      if (returnsRes.status === 'fulfilled') {
        setReturnRequests(returnsRes.value.requests || [])
      } else {
        console.warn('Could not retrieve return requests:', returnsRes.reason)
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'An unexpected error occurred while loading your orders.')
    } finally {
      setIsLoading(false)
      setIsRefreshing(false)
    }
  }, [ordersPageSize])

  const activeStreamOrderId = useMemo(() => {
    const activeOrder = orders.find(
      (o) => o.status !== 'DELIVERED' && o.status !== 'CANCELLED'
    )
    return activeOrder ? activeOrder.id : null
  }, [orders])

  useServerEvents({
    url: activeStreamOrderId ? `${API_BASE_URL}/api/orders/${activeStreamOrderId}/events/stream` : null,
    enabled: isOpen && activeStreamOrderId !== null && !isAuthRequired,
    onEvent: (ev) => {
      if (
        ev.event === 'order.updated' ||
        ev.event === 'return.updated' ||
        ev.event === 'return.tracking_updated'
      ) {
        void fetchOrdersData()
      }
    },
  })

  useEffect(() => {
    if (!isOpen) return
    let active = true

    const run = async () => {
      // Defer execution to next microtask so no synchronous state update occurs directly in the effect turn
      await Promise.resolve()
      if (!active) return

      const token = getToken()
      if (!token) {
        setIsAuthRequired(true)
        setIsLoading(false)
        return
      }

      setIsAuthRequired(false)
      setIsLoading(true)
      setError(null)

      try {
        const [ordersRes, returnsRes] = await Promise.allSettled([
          orderService.getMyOrders(1, ordersPageSize),
          orderService.fetchBuyerReturnRequests(),
        ])

        if (!active) return

        if (ordersRes.status === 'fulfilled') {
          setOrders(ordersRes.value.orders || [])
          setTotalOrders(ordersRes.value.total || 0)
          setOrdersPage(1)
        } else {
          const reason = ordersRes.reason
          const errMsg = reason instanceof Error ? reason.message : 'Could not retrieve your purchase history.'
          if (errMsg.toLowerCase().includes('sign in') || errMsg.toLowerCase().includes('authenticated')) {
            setIsAuthRequired(true)
          } else {
            setError(errMsg)
          }
        }

        if (returnsRes.status === 'fulfilled') {
          setReturnRequests(returnsRes.value.requests || [])
        }
      } catch (err) {
        if (!active) return
        setError(err instanceof Error ? err.message : 'Failed to load purchase history.')
      } finally {
        setIsLoading(false)
      }
    }

    void run()

    return () => {
      active = false
    }
  }, [isOpen, currentUser?.id, ordersPageSize])

  const handleLoadMoreOrders = async () => {
    if (isLoadingMoreOrders || orders.length >= totalOrders) return
    setIsLoadingMoreOrders(true)
    try {
      const nextPage = ordersPage + 1
      const result = await orderService.getMyOrders(nextPage, ordersPageSize)
      setOrders((previous) => {
        const knownIds = new Set(previous.map((order) => order.id))
        return [...previous, ...result.orders.filter((order) => !knownIds.has(order.id))]
      })
      setTotalOrders(result.total || 0)
      setOrdersPage(nextPage)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load more orders.')
    } finally {
      setIsLoadingMoreOrders(false)
    }
  }

  const handleManualRefresh = async () => {
    setIsRefreshing(true)
    setError(null)
    await fetchOrdersData()
  }

  // Fetch exchange variants when opening exchange mode
  useEffect(() => {
    if (!returningItemId || returnType !== 'EXCHANGE') return
    let active = true

    const loadOptions = async () => {
      await Promise.resolve()
      if (!active) return
      setIsLoadingOptions(true)
      setReturnFormError(null)

      try {
        const options = await orderService.fetchExchangeOptions(returningItemId)
        if (active) {
          setExchangeOptions(options)
          setRequestedVariantId(options[0]?.id ?? null)
        }
      } catch (err) {
        if (active) {
          setReturnFormError(err instanceof Error ? err.message : 'Could not load exchange options.')
        }
      } finally {
        if (active) {
          setIsLoadingOptions(false)
        }
      }
    }

    void loadOptions()

    return () => {
      active = false
    }
  }, [returningItemId, returnType])

  // 1. Lock document and body scrolling whenever modal is open and compensate scrollbar width
  useEffect(() => {
    if (!isOpen) return

    const originalHtmlOverflow = document.documentElement.style.overflow
    const originalHtmlOverscroll = document.documentElement.style.overscrollBehavior
    const originalBodyOverflow = document.body.style.overflow
    const originalBodyPaddingRight = document.body.style.paddingRight
    const scrollbarWidth = window.innerWidth - document.documentElement.clientWidth

    document.documentElement.classList.add('modal-scroll-locked')
    document.body.classList.add('modal-scroll-locked')
    document.documentElement.style.overflow = 'hidden'
    document.documentElement.style.overscrollBehavior = 'none'
    document.body.style.overflow = 'hidden'
    if (scrollbarWidth > 0) {
      document.body.style.paddingRight = `${scrollbarWidth}px`
    }

    return () => {
      document.documentElement.classList.remove('modal-scroll-locked')
      document.body.classList.remove('modal-scroll-locked')
      document.documentElement.style.overflow = originalHtmlOverflow
      document.documentElement.style.overscrollBehavior = originalHtmlOverscroll
      document.body.style.overflow = originalBodyOverflow
      document.body.style.paddingRight = originalBodyPaddingRight
    }
  }, [isOpen])

  // 2. Close modal on Escape key press and restore scrolling
  useEffect(() => {
    if (!isOpen) return

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose()
      }
    }

    window.addEventListener('keydown', handleKeyDown)
    return () => {
      window.removeEventListener('keydown', handleKeyDown)
    }
  }, [isOpen, onClose])

  // 3. Prevent background scrolling when wheel/touch occurs on backdrop or non-body modal areas
  // While allowing full native smooth scrolling (mouse wheel, touchpad, scrollbar) inside modal body
  useEffect(() => {
    if (!isOpen) return
    const overlay = overlayRef.current
    if (!overlay) return

    const handleBackdropWheel = (e: WheelEvent) => {
      const target = e.target as HTMLElement | null
      if (!target || !target.closest('.buyer-modal-body')) {
        e.preventDefault()
      }
    }

    const handleBackdropTouch = (e: TouchEvent) => {
      const target = e.target as HTMLElement | null
      if (!target || !target.closest('.buyer-modal-body')) {
        if (e.cancelable) e.preventDefault()
      }
    }

    overlay.addEventListener('wheel', handleBackdropWheel, { passive: false })
    overlay.addEventListener('touchmove', handleBackdropTouch, { passive: false })

    return () => {
      overlay.removeEventListener('wheel', handleBackdropWheel)
      overlay.removeEventListener('touchmove', handleBackdropTouch)
    }
  }, [isOpen])

  // 4. Store independent scroll position for each tab
  const tabScrollPositions = useRef<Record<OrderFilterTab, number>>({
    ALL: 0,
    ACTIVE: 0,
    DELIVERED: 0,
    CANCELLED: 0,
    RETURNS: 0,
  })

  // Tab switch handler with scroll memory
  const handleSelectTab = (tab: OrderFilterTab) => {
    if (tab === statusFilter) return

    // Save current scroll position of the active tab
    if (modalBodyRef.current) {
      tabScrollPositions.current[statusFilter] = modalBodyRef.current.scrollTop
    }

    setStatusFilter(tab)
  }

  // Restore independent scroll position when switching tabs
  useEffect(() => {
    const el = modalBodyRef.current
    if (!el) return

    const savedPos = tabScrollPositions.current[statusFilter] ?? 0
    requestAnimationFrame(() => {
      if (el) {
        const maxScroll = Math.max(0, el.scrollHeight - el.clientHeight)
        el.scrollTop = Math.min(savedPos, maxScroll)
      }
    })
  }, [statusFilter])

  // Reset scroll positions when modal opens
  useEffect(() => {
    if (!isOpen) return
    tabScrollPositions.current = {
      ALL: 0,
      ACTIVE: 0,
      DELIVERED: 0,
      CANCELLED: 0,
      RETURNS: 0,
    }
    if (modalBodyRef.current) {
      modalBodyRef.current.scrollTop = 0
    }
  }, [isOpen])

  const handleSearchChange = (val: string) => {
    setSearchQuery(val)
    if (modalBodyRef.current) {
      modalBodyRef.current.scrollTop = 0
    }
  }

  // Derive effective status of order based on items fulfillment
  const getEffectiveStatus = useCallback((order: OrderResponse): string => {
    const rawStatus = (order.status || '').toUpperCase()
    if (['DELIVERED', 'CANCELLED'].includes(rawStatus)) {
      return rawStatus
    }
    if (order.items && order.items.length > 0) {
      const itemStatuses = order.items.map((it) => (it.fulfillment_status || '').toUpperCase()).filter(Boolean)
      if (itemStatuses.length > 0 && itemStatuses.every((s) => s === 'DELIVERED')) {
        return 'DELIVERED'
      }
      if (itemStatuses.length > 0 && itemStatuses.every((s) => s === 'CANCELLED')) {
        return 'CANCELLED'
      }
      if (itemStatuses.some((s) => s === 'SHIPPED')) {
        return 'SHIPPED'
      }
      if (itemStatuses.some((s) => s === 'PROCESSING' || s === 'READY_TO_SHIP')) {
        return 'PROCESSING'
      }
    }
    return rawStatus || 'PROCESSING'
  }, [])

  // Copy order number helper
  const handleCopyOrderNumber = (order: OrderResponse) => {
    const textToCopy = order.order_number || `ORDER-${order.id}`
    navigator.clipboard.writeText(textToCopy).then(() => {
      setCopiedOrderId(order.id)
      setTimeout(() => setCopiedOrderId(null), 2200)
    })
  }

  // Toggle order tracking stepper
  const toggleTracking = (orderId: number) => {
    setExpandedTracking((prev) => ({
      ...prev,
      [orderId]: !prev[orderId],
    }))
  }

  // Cancel order handler
  const handleCancelOrder = async (orderId: number) => {
    setIsSubmittingCancel(true)
    try {
      await orderService.cancelOrder(orderId, cancelReason.trim() || undefined)
      setCancellingOrderId(null)
      setCancelReason('')
      await fetchOrdersData()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to cancel order.')
    } finally {
      setIsSubmittingCancel(false)
    }
  }

  // Return request actions
  const openReturnForm = (itemId: number) => {
    setReturningItemId(itemId)
    setReturnType('RETURN')
    setReturnQuantity(1)
    setRequestedVariantId(null)
    setIsLoadingOptions(false)
    setEvidenceFiles([])
    setReturnReason('')
    setReturnFormError(null)
  }

  const closeReturnForm = () => {
    setReturningItemId(null)
    setReturnFormError(null)
  }

  const handleReturnItem = async (itemId: number) => {
    if (!returnReason.trim()) {
      setReturnFormError('Please provide a reason for this request.')
      return
    }
    if (returnType === 'EXCHANGE' && requestedVariantId === null) {
      setReturnFormError('Choose an available variant for the exchange.')
      return
    }
    setIsSubmittingReturn(true)
    setReturnFormError(null)
    try {
      const evidence = await Promise.all(evidenceFiles.map((file) => orderService.uploadReturnEvidence(file)))
      await orderService.submitOrderItemReturn(
        itemId,
        returnReason.trim(),
        returnQuantity,
        returnType,
        requestedVariantId ?? undefined,
        evidence.map((item) => item.image_url)
      )
      closeReturnForm()
      await fetchOrdersData()
    } catch (err) {
      setReturnFormError(err instanceof Error ? err.message : 'Failed to submit request.')
    } finally {
      setIsSubmittingReturn(false)
    }
  }

  // Buy Again handler
  const handleBuyAgain = (it: OrderItemPublic) => {
    const res = cartService.addToCart({
      productId: it.product_id,
      variantId: it.variant_id ?? null,
      variant: it.variant_title ?? null,
      name: it.product_name,
      price: it.price_at_purchase,
      imageUrl: it.image_url,
      quantity: 1,
      maxStock: 99,
      sellerId: it.seller_id,
      storeName: it.store_name,
    })

    setAddedItemNotice(it.id)
    setTimeout(() => setAddedItemNotice(null), 2500)

    if (onAddToCartNotice) {
      onAddToCartNotice(res.message || `${it.product_name} added to your bag.`)
    }
  }

  // Navigate to product detail page
  const handleViewProduct = (productId: number) => {
    if (onNavigateProduct) {
      onNavigateProduct(productId)
    } else {
      onClose()
      window.history.pushState(null, '', `/products/${productId}`)
      window.dispatchEvent(new PopStateEvent('popstate'))
      window.scrollTo({ top: 0, behavior: 'smooth' })
    }
  }

  // Counts for filter pills
  const counts = useMemo(() => {
    let active = 0
    let delivered = 0
    let cancelled = 0
    let returns = 0

    const returnItemIds = new Set(returnRequests.map((r) => r.order_item_id))

    for (const o of orders) {
      const st = getEffectiveStatus(o)
      if (['PENDING', 'CONFIRMED', 'PROCESSING', 'READY_TO_SHIP', 'SHIPPED', 'PARTIALLY_DELIVERED'].includes(st)) {
        active++
      } else if (st === 'DELIVERED') {
        delivered++
      } else if (st === 'CANCELLED') {
        cancelled++
      }

      const hasReturn = o.items.some((it) => it.return_status || returnItemIds.has(it.id))
      if (hasReturn) {
        returns++
      }
    }

    return {
      all: orders.length,
      active,
      delivered,
      cancelled,
      returns,
    }
  }, [orders, returnRequests, getEffectiveStatus])

  // Filtered orders list
  const filteredOrders = useMemo(() => {
    const q = searchQuery.trim().toLowerCase()
    const returnItemIds = new Set(returnRequests.map((r) => r.order_item_id))

    return orders.filter((o) => {
      const st = getEffectiveStatus(o)

      // Tab filter
      if (statusFilter === 'ACTIVE') {
        if (!['PENDING', 'CONFIRMED', 'PROCESSING', 'READY_TO_SHIP', 'SHIPPED', 'PARTIALLY_DELIVERED'].includes(st)) return false
      } else if (statusFilter === 'DELIVERED') {
        if (st !== 'DELIVERED') return false
      } else if (statusFilter === 'CANCELLED') {
        if (st !== 'CANCELLED') return false
      } else if (statusFilter === 'RETURNS') {
        const hasReturn = o.items.some((it) => it.return_status || returnItemIds.has(it.id))
        if (!hasReturn) return false
      }

      // Search filter
      if (q) {
        const numMatch = (o.order_number || '').toLowerCase().includes(q)
        const idMatch = String(o.id).includes(q)
        const itemMatch = o.items.some((it) => (it.product_name || '').toLowerCase().includes(q))
        const storeMatch = o.items.some((it) => (it.store_name || '').toLowerCase().includes(q))
        return numMatch || idMatch || itemMatch || storeMatch
      }

      return true
    })
  }, [orders, statusFilter, searchQuery, returnRequests, getEffectiveStatus])

  if (!isOpen) return null

  return (
    <div
      ref={overlayRef}
      className="buyer-modal-overlay"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-labelledby="orders-modal-title"
    >
      <div className="buyer-modal" onClick={(e) => e.stopPropagation()}>
        {/* Header */}
        <header className="buyer-modal-header">
          <div className="buyer-modal-title-group">
            <div className="buyer-modal-icon-badge" aria-hidden="true">
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round">
                <path d="M6 2L3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4z" />
                <line x1="3" y1="6" x2="21" y2="6" />
                <path d="M16 10a4 4 0 0 1-8 0" />
              </svg>
            </div>
            <div>
              <h2 id="orders-modal-title" className="buyer-modal-title">
                My Orders &amp; Purchases
              </h2>
              <p className="buyer-modal-subtitle">
                Track shipments, manage deliveries, returns &amp; exchanges
              </p>
            </div>
          </div>

          <div className="buyer-modal-header-actions">
            <span className="buyer-modal-count-pill">
              {orders.length < totalOrders ? `${orders.length} of ${totalOrders}` : totalOrders} {totalOrders === 1 ? 'Order' : 'Orders'}
            </span>
            <button
              type="button"
              className="buyer-modal-refresh-btn"
              onClick={handleManualRefresh}
              title="Refresh order history"
              aria-label="Refresh orders"
              disabled={isRefreshing}
            >
              <svg
                width="16"
                height="16"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2.2"
                strokeLinecap="round"
                strokeLinejoin="round"
                style={{ animation: isRefreshing ? 'spin 1s linear infinite' : 'none' }}
              >
                <path d="M21.5 2v6h-6M21.34 15.57a10 10 0 1 1-.57-8.38l5.67-5.67" />
              </svg>
            </button>
            <button
              type="button"
              className="buyer-modal-close-btn"
              onClick={onClose}
              aria-label="Close orders modal"
            >
              ✕
            </button>
          </div>
        </header>

        {/* Filters & Search Controls */}
        <div className="buyer-modal-controls">
          <div className="buyer-filter-tabs" role="tablist" aria-label="Filter orders by status">
            <button
              type="button"
              role="tab"
              aria-selected={statusFilter === 'ALL'}
              className={`buyer-filter-tab ${statusFilter === 'ALL' ? 'is-active' : ''}`}
              onClick={() => handleSelectTab('ALL')}
            >
              <span>All Orders</span>
              <span className="buyer-filter-tab-badge">{counts.all}</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={statusFilter === 'ACTIVE'}
              className={`buyer-filter-tab ${statusFilter === 'ACTIVE' ? 'is-active' : ''}`}
              onClick={() => handleSelectTab('ACTIVE')}
            >
              <span>In Progress</span>
              <span className="buyer-filter-tab-badge">{counts.active}</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={statusFilter === 'DELIVERED'}
              className={`buyer-filter-tab ${statusFilter === 'DELIVERED' ? 'is-active' : ''}`}
              onClick={() => handleSelectTab('DELIVERED')}
            >
              <span>Delivered</span>
              <span className="buyer-filter-tab-badge">{counts.delivered}</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={statusFilter === 'CANCELLED'}
              className={`buyer-filter-tab ${statusFilter === 'CANCELLED' ? 'is-active' : ''}`}
              onClick={() => handleSelectTab('CANCELLED')}
            >
              <span>Cancelled</span>
              <span className="buyer-filter-tab-badge">{counts.cancelled}</span>
            </button>
            {counts.returns > 0 && (
              <button
                type="button"
                role="tab"
                aria-selected={statusFilter === 'RETURNS'}
                className={`buyer-filter-tab ${statusFilter === 'RETURNS' ? 'is-active' : ''}`}
                onClick={() => handleSelectTab('RETURNS')}
              >
                <span>Returns / Exchanges</span>
                <span className="buyer-filter-tab-badge">{counts.returns}</span>
              </button>
            )}
          </div>

          <div className="buyer-search-input-wrap">
            <span className="buyer-search-icon" aria-hidden="true">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                <circle cx="11" cy="11" r="8" />
                <line x1="21" y1="21" x2="16.65" y2="16.65" />
              </svg>
            </span>
            <input
              type="search"
              placeholder="Search by order ID, item, store…"
              value={searchQuery}
              onChange={(e) => handleSearchChange(e.target.value)}
              className="buyer-search-input"
              aria-label="Search orders"
            />
          </div>
        </div>

        {/* Modal Body: Single Smooth Scrollbar */}
        <div ref={modalBodyRef} className="buyer-modal-body">
          {isAuthRequired ? (
            <div className="buyer-empty-orders">
              <div className="buyer-empty-icon-wrap">
                <svg width="34" height="34" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2" />
                  <circle cx="12" cy="7" r="4" />
                </svg>
              </div>
              <h3 className="buyer-empty-title">Sign In to View Your Orders</h3>
              <p className="buyer-empty-desc">
                Please sign in with your MarketHub account to view your past purchases, track live shipments, and request returns or exchanges.
              </p>
              <button
                type="button"
                className="btn-order-action btn-order-action-primary"
                onClick={() => {
                  onClose()
                  if (onOpenAuthModal) onOpenAuthModal()
                }}
              >
                Sign In to Account
              </button>
            </div>
          ) : (isLoading && orders.length === 0 && !error) ? (
            <div className="order-skeletons-list" aria-busy="true" aria-label="Loading purchase history">
              {[1, 2, 3].map((skeletonId) => (
                <div key={skeletonId} className="order-card-skeleton">
                  <div className="order-header-strip">
                    <div className="order-meta-grid">
                      <div className="order-meta-col">
                        <div className="skeleton-bone skeleton-bone-label" />
                        <div className="skeleton-bone skeleton-bone-val" />
                      </div>
                      <div className="order-meta-col">
                        <div className="skeleton-bone skeleton-bone-label" />
                        <div className="skeleton-bone skeleton-bone-val" />
                      </div>
                      <div className="order-meta-col">
                        <div className="skeleton-bone skeleton-bone-label" />
                        <div className="skeleton-bone skeleton-bone-val" />
                      </div>
                      <div className="order-meta-col">
                        <div className="skeleton-bone skeleton-bone-label" />
                        <div className="skeleton-bone skeleton-bone-val" />
                      </div>
                    </div>
                    <div className="skeleton-bone skeleton-bone-badge" />
                  </div>

                  <div className="order-tracking-section">
                    <div className="skeleton-bone skeleton-bone-stepper" />
                  </div>

                  <div className="order-items-container">
                    <div className="order-item-card">
                      <div className="order-item-primary">
                        <div className="skeleton-bone skeleton-bone-thumb" />
                        <div className="order-item-details" style={{ width: '100%' }}>
                          <div className="skeleton-bone skeleton-bone-title" />
                          <div className="skeleton-bone skeleton-bone-subtitle" />
                          <div className="skeleton-bone skeleton-bone-status" />
                        </div>
                      </div>
                      <div className="order-item-secondary">
                        <div className="skeleton-bone skeleton-bone-price" />
                        <div className="skeleton-bone skeleton-bone-btn" />
                      </div>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          ) : error ? (
            <div className="buyer-empty-orders">
              <div className="buyer-empty-icon-wrap" style={{ color: 'var(--status-danger-text, #EF4444)' }}>
                <svg width="34" height="34" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2">
                  <circle cx="12" cy="12" r="10" />
                  <line x1="12" y1="8" x2="12" y2="12" />
                  <line x1="12" y1="16" x2="12.01" y2="16" />
                </svg>
              </div>
              <h3 className="buyer-empty-title">Could Not Load Orders</h3>
              <p className="buyer-empty-desc">{error}</p>
              <button
                type="button"
                className="btn-order-action btn-order-action-primary"
                onClick={() => {
                  setIsLoading(true)
                  void fetchOrdersData()
                }}
              >
                Try Again
              </button>
            </div>
          ) : filteredOrders.length === 0 ? (
            <div className="buyer-empty-orders">
              <div className="buyer-empty-icon-wrap">
                <svg width="36" height="36" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M6 2L3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4z" />
                  <line x1="3" y1="6" x2="21" y2="6" />
                  <path d="M16 10a4 4 0 0 1-8 0" />
                </svg>
              </div>
              <h3 className="buyer-empty-title">
                {searchQuery ? 'No Orders Match Your Search' : statusFilter !== 'ALL' ? `No ${statusFilter.toLowerCase()} orders found` : 'No Orders Placed Yet'}
              </h3>
              <p className="buyer-empty-desc">
                {searchQuery
                  ? `We couldn't find any orders matching "${searchQuery}". Try searching for another item or clear your search query.`
                  : 'Discover unique goods, studio audio, apparel, and artisan decor from independent boutiques across MarketHub.'}
              </p>
              {searchQuery ? (
                <button
                  type="button"
                  className="btn-order-action"
                  onClick={() => handleSearchChange('')}
                >
                  Clear Search
                </button>
              ) : statusFilter !== 'ALL' ? (
                <button
                  type="button"
                  className="btn-order-action"
                  onClick={() => handleSelectTab('ALL')}
                >
                  Show All Orders
                </button>
              ) : null}
            </div>
          ) : (
            filteredOrders.map((order) => {
              const statusUpper = getEffectiveStatus(order)
              const isCancelled = statusUpper === 'CANCELLED'
              const isDelivered = statusUpper === 'DELIVERED'
              const isShipped = statusUpper === 'SHIPPED'
              const isProcessing = statusUpper === 'PROCESSING' || statusUpper === 'CONFIRMED' || statusUpper === 'READY_TO_SHIP'
              const isPending = statusUpper === 'PENDING'

              // Show tracking stepper by default for active or delivered orders, unless toggled
              const isTrackingOpen = expandedTracking[order.id] ?? (isProcessing || isShipped)

              // Formatted date
              const placedDateStr = order.created_at
                ? formatDate(order.created_at)
                : 'Recent'

              // Carrier & Tracking from first shipped item if present
              const shippedItem = order.items.find((it) => it.tracking_number || it.carrier_name)

              return (
                <article key={order.id} className="order-card">
                  {/* Top Editorial Metadata Strip */}
                  <div className="order-header-strip">
                    <div className="order-meta-grid">
                      <div className="order-meta-col">
                        <span className="order-meta-label">ORDER PLACED</span>
                        <span className="order-meta-val">{placedDateStr}</span>
                      </div>

                      <div className="order-meta-col">
                        <span className="order-meta-label">TOTAL AMOUNT</span>
                        <span className="order-meta-val order-meta-val-accent">
                          {formatPrice(order.total_amount)}
                        </span>
                      </div>

                      <div className="order-meta-col">
                        <span className="order-meta-label">SHIP TO</span>
                        <span className="order-meta-val" title={`${order.customer_name || 'Buyer'} - ${order.shipping_city || ''}`}>
                          {order.customer_name || 'Verified Buyer'}
                        </span>
                      </div>

                      <div className="order-meta-col">
                        <span className="order-meta-label">ORDER ID</span>
                        <div className="order-number-row">
                          <span className="order-number-tag">{order.order_number || `MH-${order.id}`}</span>
                          <button
                            type="button"
                            className="order-copy-btn"
                            onClick={() => handleCopyOrderNumber(order)}
                            title="Copy order number"
                            aria-label="Copy order number"
                          >
                            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round">
                              <rect width="14" height="14" x="8" y="8" rx="2" ry="2" />
                              <path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2" />
                            </svg>
                          </button>
                          {copiedOrderId === order.id && (
                            <span className="order-copy-tooltip">Copied!</span>
                          )}
                        </div>
                      </div>
                    </div>

                    {/* Master Status Badge */}
                    <div className="order-header-status-wrap">
                      <span className={`order-status-badge status-badge-${statusUpper.toLowerCase()}`}>
                        {isDelivered && (
                          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round">
                            <polyline points="20 6 9 17 4 12" />
                          </svg>
                        )}
                        {isShipped && (
                          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                            <rect width="16" height="13" x="1" y="3" rx="2" />
                            <polygon points="16 8 20 8 23 11 23 16 16 16 16 8" />
                            <circle cx="5.5" cy="18.5" r="2.5" />
                            <circle cx="18.5" cy="18.5" r="2.5" />
                          </svg>
                        )}
                        {isProcessing && (
                          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                            <path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z" />
                          </svg>
                        )}
                        {isPending && (
                          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                            <circle cx="12" cy="12" r="10" />
                            <polyline points="12 6 12 12 16 14" />
                          </svg>
                        )}
                        {isCancelled && (
                          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                            <circle cx="12" cy="12" r="10" />
                            <line x1="15" y1="9" x2="9" y2="15" />
                            <line x1="9" y1="9" x2="15" y2="15" />
                          </svg>
                        )}
                        <span>{statusUpper}</span>
                      </span>
                    </div>
                  </div>

                  {/* Visual Order-Tracking Timeline Stepper */}
                  <div className="order-tracking-section">
                    {isCancelled ? (
                      <div className="order-cancelled-banner">
                        <span className="order-cancelled-banner-icon">⚠️</span>
                        <div className="order-cancelled-banner-text">
                          This order was cancelled. Any reserved stock has been restocked to merchant inventory.
                        </div>
                      </div>
                    ) : (
                      <>
                        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '0.4rem' }}>
                          <span style={{ fontSize: '0.78rem', fontWeight: 700, color: 'var(--text-secondary)' }}>
                            Fulfillment Journey
                          </span>
                          <button
                            type="button"
                            className="order-copy-btn"
                            onClick={() => toggleTracking(order.id)}
                            style={{ fontSize: '0.75rem', fontWeight: 700, display: 'inline-flex', gap: '0.3rem' }}
                          >
                            <span>{isTrackingOpen ? 'Hide Stages' : 'View Stages'}</span>
                            <span style={{ transform: isTrackingOpen ? 'rotate(180deg)' : 'none', transition: 'transform 0.2s' }}>▼</span>
                          </button>
                        </div>

                        {isTrackingOpen && (
                          <div className="order-stepper" role="region" aria-label="Order Progress Stepper">
                            <div className="order-stepper-track">
                              <div
                                className="order-stepper-fill"
                                style={{
                                  width: isDelivered ? '100%' : isShipped ? '66%' : isProcessing ? '33%' : '0%',
                                }}
                              />
                            </div>

                            {/* Step 1: Placed */}
                            <div className="order-step-node is-completed">
                              <div className="order-step-circle">✓</div>
                              <span className="order-step-title">Order Placed</span>
                              <span className="order-step-date">{placedDateStr}</span>
                            </div>

                            {/* Step 2: Confirmed & Packed */}
                            <div className={`order-step-node ${isProcessing || isShipped || isDelivered ? (isShipped || isDelivered ? 'is-completed' : 'is-current') : ''}`}>
                              <div className="order-step-circle">{isShipped || isDelivered ? '✓' : '2'}</div>
                              <span className="order-step-title">Packed</span>
                              <span className="order-step-date">
                                {isProcessing ? 'Preparing batch' : isShipped || isDelivered ? 'Completed' : 'Pending'}
                              </span>
                            </div>

                            {/* Step 3: Shipped & In Transit */}
                            <div className={`order-step-node ${isShipped || isDelivered ? (isDelivered ? 'is-completed' : 'is-current') : ''}`}>
                              <div className="order-step-circle">{isDelivered ? '✓' : '3'}</div>
                              <span className="order-step-title">On the Way</span>
                              <span className="order-step-date">
                                {shippedItem?.carrier_name ? shippedItem.carrier_name : isShipped ? 'In Transit' : isDelivered ? 'Completed' : 'Pending'}
                              </span>
                            </div>

                            {/* Step 4: Delivered */}
                            <div className={`order-step-node ${isDelivered ? 'is-completed' : ''}`}>
                              <div className="order-step-circle">{isDelivered ? '✓' : '4'}</div>
                              <span className="order-step-title">Delivered</span>
                              <span className="order-step-date">
                                {isDelivered ? 'Order Received' : 'Estimated soon'}
                              </span>
                            </div>
                          </div>
                        )}
                      </>
                    )}
                  </div>

                  {/* Items List (No cramped tables! Clean modern card rows) */}
                  <div className="order-items-container">
                    {order.items.map((it) => {
                      const resolvedImage = resolveProductImageUrl(it.image_url)
                      const itemFulfillmentUpper = (it.fulfillment_status || 'PROCESSING').toUpperCase()

                      // Associated return request from live API if present
                      const relatedReturn = returnRequests.find((r) => r.order_item_id === it.id)

                      return (
                        <div key={it.id} className="order-item-card">
                          {/* Left: Thumbnail & Details */}
                          <div className="order-item-primary">
                            <div
                              role="button"
                              tabIndex={0}
                              className="order-item-thumb"
                              onClick={() => handleViewProduct(it.product_id)}
                              onKeyDown={(e) => {
                                if (e.key === 'Enter' || e.key === ' ') handleViewProduct(it.product_id)
                              }}
                              style={{ cursor: 'pointer' }}
                              aria-label={`View ${it.product_name}`}
                            >
                              {resolvedImage ? (
                                <img
                                  src={resolvedImage}
                                  alt={it.product_name}
                                  className="order-item-img"
                                  loading="lazy"
                                />
                              ) : (
                                <div className="order-item-fallback-icon">
                                  <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
                                    <path d="M6 2L3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4z" />
                                    <line x1="3" y1="6" x2="21" y2="6" />
                                  </svg>
                                </div>
                              )}
                            </div>

                            <div className="order-item-details">
                              <h4
                                className="order-item-name"
                                onClick={() => handleViewProduct(it.product_id)}
                                title={it.product_name}
                              >
                                {it.product_name || `Product ${it.product_id}`}
                              </h4>

                              <div className="order-item-badges">
                                {it.variant_title && (
                                  <span className="order-item-pill">
                                    Option: {it.variant_title}
                                  </span>
                                )}
                                <span className="order-item-merchant">
                                  Boutique: <strong>{it.store_name || `Merchant Studio ${it.seller_id}`}</strong>
                                </span>
                              </div>

                              <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', flexWrap: 'wrap', marginTop: '0.2rem' }}>
                                <span className={`order-status-badge status-badge-${itemFulfillmentUpper.toLowerCase()}`} style={{ fontSize: '0.68rem', padding: '0.2rem 0.6rem' }}>
                                  {it.fulfillment_status}
                                </span>

                                {it.tracking_number && (
                                  <div className="order-item-tracking-info">
                                    <span>Tracking:</span>
                                    <span className="order-item-tracking-pill">
                                      {it.carrier_name ? `${it.carrier_name} ` : ''}
                                      {it.tracking_number}
                                    </span>
                                  </div>
                                )}
                              </div>

                              {/* Active Return / Exchange Tracking Card */}
                              {(it.return_status || relatedReturn) && (
                                <div className="order-return-card">
                                  <div className="order-return-header">
                                    <span className="order-return-tag">
                                      {it.return_request_type || relatedReturn?.request_type || 'RETURN'} · STATUS: {it.return_status || relatedReturn?.status}
                                    </span>
                                    {relatedReturn?.pickup_status && (
                                      <span style={{ fontSize: '0.72rem', fontWeight: 700, color: 'var(--text-secondary)' }}>
                                        Pickup: {relatedReturn.pickup_status.replace(/_/g, ' ')}
                                      </span>
                                    )}
                                  </div>

                                  {(it.return_reason || relatedReturn?.reason) && (
                                    <div className="order-return-reason">
                                      <strong>Reason:</strong> {it.return_reason || relatedReturn?.reason}
                                    </div>
                                  )}

                                  {(it.return_seller_notes?.trim() || relatedReturn?.seller_notes?.trim()) && (
                                    <div className="order-return-seller-notes">
                                      <strong>Merchant Note:</strong> {(it.return_seller_notes || relatedReturn?.seller_notes || '').trim()}
                                    </div>
                                  )}

                                  {/* Quality Inspection Assessment */}
                                  {relatedReturn?.inspection_passed !== null && relatedReturn?.inspection_passed !== undefined && (
                                    <div className={`order-return-inspection-box ${relatedReturn.inspection_passed ? 'is-passed' : 'is-failed'}`}>
                                      <span className="order-return-inspection-badge">
                                        {relatedReturn.inspection_passed ? '✓ Quality Inspection Passed' : '✕ Quality Inspection Rejected'}
                                      </span>
                                      {relatedReturn.inspection_notes && (
                                        <span className="order-return-inspection-notes">
                                          Inspector Note: {relatedReturn.inspection_notes}
                                        </span>
                                      )}
                                    </div>
                                  )}

                                  {/* Scheduled Courier Pickup Details */}
                                  {relatedReturn?.pickup && (
                                    <div className="order-return-pickup-box">
                                      <div className="order-return-pickup-title">
                                        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                                          <rect x="1" y="3" width="15" height="13" />
                                          <polygon points="16 8 20 8 23 11 23 16 16 16 8" />
                                          <circle cx="5.5" cy="18.5" r="2.5" />
                                          <circle cx="18.5" cy="18.5" r="2.5" />
                                        </svg>
                                        <span>Scheduled Courier Pickup</span>
                                        {relatedReturn.pickup.pickup_mode && (
                                          <span className="order-return-mode-badge">{relatedReturn.pickup.pickup_mode}</span>
                                        )}
                                      </div>
                                      <div className="order-return-pickup-grid">
                                        {relatedReturn.pickup.scheduled_at && (
                                          <div className="order-return-pickup-col">
                                            <span className="order-return-pickup-label">Pickup Time</span>
                                            <span className="order-return-pickup-val">
                                              {formatDateTime(relatedReturn.pickup.scheduled_at)}
                                            </span>
                                          </div>
                                        )}
                                        {(relatedReturn.pickup.pickup_address || relatedReturn.pickup.pickup_city) && (
                                          <div className="order-return-pickup-col">
                                            <span className="order-return-pickup-label">Pickup Location</span>
                                            <span className="order-return-pickup-val">
                                              {[
                                                relatedReturn.pickup.pickup_address,
                                                relatedReturn.pickup.pickup_city,
                                                relatedReturn.pickup.pickup_state,
                                                relatedReturn.pickup.pickup_pincode,
                                              ]
                                                .filter(Boolean)
                                                .join(', ')}
                                            </span>
                                          </div>
                                        )}
                                        {(relatedReturn.pickup.pickup_name || relatedReturn.pickup.pickup_phone) && (
                                          <div className="order-return-pickup-col">
                                            <span className="order-return-pickup-label">Contact Person</span>
                                            <span className="order-return-pickup-val">
                                              {[relatedReturn.pickup.pickup_name, relatedReturn.pickup.pickup_phone]
                                                .filter(Boolean)
                                                .join(' · ')}
                                            </span>
                                          </div>
                                        )}
                                        {relatedReturn.pickup.courier_name && (
                                          <div className="order-return-pickup-col">
                                            <span className="order-return-pickup-label">Courier Agent</span>
                                            <span className="order-return-pickup-val">
                                              {relatedReturn.pickup.courier_name} {relatedReturn.pickup.tracking_number ? `(${relatedReturn.pickup.tracking_number})` : ''}
                                            </span>
                                          </div>
                                        )}
                                      </div>
                                    </div>
                                  )}

                                  {/* Replacement Item Tracking (Dispatched for Exchange / Replacement) */}
                                  {(relatedReturn?.replacement_carrier_name || relatedReturn?.replacement_tracking_number) && (
                                    <div className="order-return-replacement-box">
                                      <div className="order-return-replacement-title">
                                        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                                          <path d="M21.5 2v6h-6M21.34 15.57a10 10 0 1 1-.57-8.38l5.67-5.67" />
                                        </svg>
                                        <span>Replacement Item Dispatched</span>
                                      </div>
                                      <div className="order-return-pickup-grid">
                                        {relatedReturn.replacement_carrier_name && (
                                          <div className="order-return-pickup-col">
                                            <span className="order-return-pickup-label">Carrier</span>
                                            <span className="order-return-pickup-val">{relatedReturn.replacement_carrier_name}</span>
                                          </div>
                                        )}
                                        {relatedReturn.replacement_tracking_number && (
                                          <div className="order-return-pickup-col">
                                            <span className="order-return-pickup-label">Waybill / Tracking</span>
                                            <span className="order-return-pickup-val">{relatedReturn.replacement_tracking_number}</span>
                                          </div>
                                        )}
                                        {relatedReturn.replacement_dispatched_at && (
                                          <div className="order-return-pickup-col">
                                            <span className="order-return-pickup-label">Dispatched Date</span>
                                            <span className="order-return-pickup-val">
                                              {formatDate(relatedReturn.replacement_dispatched_at)}
                                            </span>
                                          </div>
                                        )}
                                      </div>
                                    </div>
                                  )}

                                  {/* Price Adjustment Details for Exchanges */}
                                  {relatedReturn?.price_difference_amount != null && (
                                    <div style={{ fontSize: '0.76rem', color: 'var(--status-warning-text, #FBBF24)', fontWeight: 600 }}>
                                      {relatedReturn.price_difference_status === 'PAYMENT_REQUIRED'
                                        ? `⚠️ Additional payment of ${formatPrice(relatedReturn.price_difference_amount)} is due prior to dispatch.`
                                        : relatedReturn.price_difference_status === 'REFUND_ELIGIBLE' || relatedReturn.price_difference_status === 'REFUND_REQUESTED'
                                          ? `✓ Price adjustment refund of ${formatPrice(Math.abs(Number(relatedReturn.price_difference_amount)))} will be returned.`
                                          : 'Exchange value is even.'}
                                    </div>
                                  )}

                                  {/* Refunds */}
                                  {relatedReturn?.refunds && relatedReturn.refunds.length > 0 && (
                                    <div style={{ fontSize: '0.74rem', color: 'var(--text-secondary)' }}>
                                      {relatedReturn.refunds.map((ref) => (
                                        <div key={ref.id}>
                                          Refund Status: <strong>{ref.status}</strong> · {formatPrice(ref.amount)}
                                          {ref.notes ? ` (${ref.notes})` : ''}
                                        </div>
                                      ))}
                                    </div>
                                  )}

                                  {/* Uploaded Evidence Photos */}
                                  {relatedReturn?.evidence_urls && relatedReturn.evidence_urls.length > 0 && (
                                    <div className="order-return-evidence-row">
                                      <span className="order-return-evidence-label">Uploaded Evidence</span>
                                      <div className="order-return-evidence-thumbs">
                                        {relatedReturn.evidence_urls.map((url, idx) => (
                                          <a
                                            key={idx}
                                            href={url}
                                            target="_blank"
                                            rel="noopener noreferrer"
                                            className="order-return-evidence-thumb"
                                            title={`Evidence photo ${idx + 1}`}
                                          >
                                            <img src={url} alt={`Evidence photo ${idx + 1}`} />
                                          </a>
                                        ))}
                                      </div>
                                    </div>
                                  )}

                                  {/* Return Tracking Events Timeline */}
                                  {relatedReturn?.tracking_events && relatedReturn.tracking_events.length > 0 && (
                                    <div className="order-return-events">
                                      {relatedReturn.tracking_events.slice(-3).map((evt, idx) => (
                                        <div key={`${evt.status}-${idx}`} className="order-return-event-row">
                                          {formatDate(evt.created_at)} · {evt.description}
                                        </div>
                                      ))}
                                    </div>
                                  )}
                                </div>
                              )}

                              {/* Interactive Return / Exchange Form Box */}
                              {returningItemId === it.id && (
                                <div className="order-return-form-box">
                                  <h5 className="order-return-form-title">
                                    Request Return, Exchange, or Replacement
                                  </h5>

                                  <div className="order-form-type-row">
                                    <button
                                      type="button"
                                      className={`order-form-type-btn ${returnType === 'RETURN' ? 'is-selected' : ''}`}
                                      onClick={() => {
                                        setReturnType('RETURN')
                                        setRequestedVariantId(null)
                                        setReturnFormError(null)
                                      }}
                                    >
                                      Return &amp; Refund
                                    </button>
                                    <button
                                      type="button"
                                      className={`order-form-type-btn ${returnType === 'EXCHANGE' ? 'is-selected' : ''}`}
                                      onClick={() => {
                                        setReturnType('EXCHANGE')
                                        setReturnFormError(null)
                                      }}
                                    >
                                      Exchange Variant
                                    </button>
                                    <button
                                      type="button"
                                      className={`order-form-type-btn ${returnType === 'REPLACEMENT' ? 'is-selected' : ''}`}
                                      onClick={() => {
                                        setReturnType('REPLACEMENT')
                                        setRequestedVariantId(null)
                                        setReturnFormError(null)
                                      }}
                                    >
                                      Replacement (Defect / Damage)
                                    </button>
                                  </div>

                                  <div>
                                    <label style={{ display: 'block', fontSize: '0.74rem', fontWeight: 700, marginBottom: '0.3rem' }}>
                                      {returnType === 'REPLACEMENT'
                                        ? 'Describe damage or defect'
                                        : 'Reason for return/exchange request'}
                                    </label>
                                    <input
                                      type="text"
                                      placeholder={
                                        returnType === 'REPLACEMENT'
                                          ? 'e.g. Broken in transit, missing pieces, hardware defect…'
                                          : 'e.g. Size too small, color different from photo…'
                                      }
                                      value={returnReason}
                                      onChange={(e) => setReturnReason(e.target.value)}
                                      className="buyer-search-input"
                                      style={{ width: '100%', paddingLeft: '0.85rem' }}
                                    />
                                  </div>

                                  <div style={{ display: 'grid', gridTemplateColumns: '120px 1fr', gap: '0.75rem', alignItems: 'end' }}>
                                    <div>
                                      <label style={{ display: 'block', fontSize: '0.74rem', fontWeight: 700, marginBottom: '0.3rem' }}>
                                        Quantity (max {it.quantity})
                                      </label>
                                      <input
                                        type="number"
                                        min={1}
                                        max={it.quantity}
                                        value={returnQuantity}
                                        onChange={(e) =>
                                          setReturnQuantity(
                                            Math.min(it.quantity, Math.max(1, Number(e.target.value) || 1))
                                          )
                                        }
                                        className="buyer-search-input"
                                        style={{ width: '100%', paddingLeft: '0.85rem' }}
                                      />
                                    </div>

                                    {returnType === 'EXCHANGE' && (
                                      <div>
                                        <label style={{ display: 'block', fontSize: '0.74rem', fontWeight: 700, marginBottom: '0.3rem' }}>
                                          Choose Available Exchange Variant
                                        </label>
                                        <select
                                          value={requestedVariantId ?? ''}
                                          onChange={(e) => setRequestedVariantId(Number(e.target.value) || null)}
                                          disabled={isLoadingOptions || exchangeOptions.length === 0}
                                          className="buyer-search-input"
                                          style={{ width: '100%', paddingLeft: '0.85rem' }}
                                        >
                                          <option value="">
                                            {isLoadingOptions
                                              ? 'Loading variants…'
                                              : exchangeOptions.length
                                                ? 'Select alternative variant'
                                                : 'No other variants in stock'}
                                          </option>
                                          {exchangeOptions.map((opt) => (
                                            <option key={opt.id} value={opt.id}>
                                              {opt.title} · {formatPrice(opt.price)} ({opt.stock_quantity} in stock)
                                            </option>
                                          ))}
                                        </select>
                                      </div>
                                    )}
                                  </div>

                                  <div>
                                    <label style={{ display: 'block', fontSize: '0.74rem', fontWeight: 700, marginBottom: '0.3rem' }}>
                                      Evidence Photos (Optional, up to 5)
                                    </label>
                                    <input
                                      type="file"
                                      accept="image/jpeg,image/png,image/webp"
                                      multiple
                                      onChange={(e) => {
                                        setEvidenceFiles(Array.from(e.target.files || []).slice(0, 5))
                                      }}
                                      className="buyer-search-input"
                                      style={{ width: '100%', paddingLeft: '0.85rem', paddingTop: '0.4rem' }}
                                    />
                                    {evidenceFiles.length > 0 && (
                                      <div style={{ display: 'flex', gap: '0.5rem', marginTop: '0.4rem', flexWrap: 'wrap' }}>
                                        {evidenceFiles.map((file, idx) => (
                                          <span key={idx} className="order-item-pill">
                                            📎 {file.name}
                                          </span>
                                        ))}
                                      </div>
                                    )}
                                  </div>

                                  {returnFormError && (
                                    <div role="alert" style={{ color: 'var(--status-danger-text, #EF4444)', fontSize: '0.76rem', fontWeight: 700 }}>
                                      {returnFormError}
                                    </div>
                                  )}

                                  <div style={{ display: 'flex', gap: '0.5rem' }}>
                                    <button
                                      type="button"
                                      className="btn-order-action btn-order-action-primary"
                                      disabled={
                                        isSubmittingReturn ||
                                        isLoadingOptions ||
                                        (returnType === 'EXCHANGE' && exchangeOptions.length === 0)
                                      }
                                      onClick={() => handleReturnItem(it.id)}
                                    >
                                      {isSubmittingReturn ? 'Submitting…' : 'Submit Return Request'}
                                    </button>
                                    <button
                                      type="button"
                                      className="btn-order-action"
                                      disabled={isSubmittingReturn}
                                      onClick={closeReturnForm}
                                    >
                                      Cancel
                                    </button>
                                  </div>
                                </div>
                              )}
                            </div>
                          </div>

                          {/* Right: Subtotal & Contextual Actions */}
                          <div className="order-item-secondary">
                            <div className="order-item-price-block">
                              <span className="order-item-subtotal">
                                {formatPrice(it.price_at_purchase * it.quantity)}
                              </span>
                              <span className="order-item-qty-rate">
                                Qty: {it.quantity} × {formatPrice(it.price_at_purchase)}
                              </span>
                            </div>

                            <div className="order-item-action-btns">
                              {/* Buy Again Button */}
                              <button
                                type="button"
                                className={`btn-order-action ${addedItemNotice === it.id ? 'btn-order-action-primary' : ''}`}
                                onClick={() => handleBuyAgain(it)}
                                title="Add item to shopping bag again"
                              >
                                {addedItemNotice === it.id ? (
                                  <>
                                    <span>✓ Added!</span>
                                  </>
                                ) : (
                                  <>
                                    <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                                      <path d="M6 2L3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4z" />
                                      <line x1="3" y1="6" x2="21" y2="6" />
                                    </svg>
                                    <span>Buy Again</span>
                                  </>
                                )}
                              </button>

                              {/* View Product Button */}
                              <button
                                type="button"
                                className="btn-order-action"
                                onClick={() => handleViewProduct(it.product_id)}
                                title="View product specifications and reviews"
                              >
                                <span>View Item</span>
                              </button>

                              {/* Return / Exchange Button (if delivered) */}
                              {it.fulfillment_status === 'DELIVERED' &&
                                (!it.return_status || it.return_status === 'CANCELLED') &&
                                !returningItemId && (
                                  <button
                                    type="button"
                                    className="btn-order-action btn-order-action-return"
                                    onClick={() => openReturnForm(it.id)}
                                    title="Initiate return or variant exchange"
                                  >
                                    <span>Return / Exchange</span>
                                  </button>
                                )}
                            </div>
                          </div>
                        </div>
                      )
                    })}
                  </div>

                  {/* Dedicated Order Summary Panel (Address, Payment & Breakdown) */}
                  <div className="order-summary-panel">
                    {/* 1. Shipping Address */}
                    <div className="order-summary-col">
                      <span className="order-summary-heading">
                        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2">
                          <path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z" />
                          <circle cx="12" cy="10" r="3" />
                        </svg>
                        <span>Delivery Address</span>
                      </span>
                      <div className="order-summary-text">
                        <strong>{order.customer_name || 'Buyer'}</strong>
                        <div>{order.shipping_address || 'Address provided on file'}</div>
                        <div>
                          {order.shipping_city ? `${order.shipping_city}, ` : ''}
                          {order.shipping_state ? `${order.shipping_state} ` : ''}
                          {order.shipping_pincode ? `- ${order.shipping_pincode}` : ''}
                        </div>
                        {order.shipping_phone && (
                          <div style={{ color: 'var(--text-secondary)', fontSize: '0.76rem', marginTop: '0.2rem' }}>
                            Phone: {order.shipping_phone}
                          </div>
                        )}
                      </div>
                    </div>

                    {/* 2. Payment Method */}
                    <div className="order-summary-col">
                      <span className="order-summary-heading">
                        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2">
                          <rect width="20" height="14" x="2" y="5" rx="2" />
                          <line x1="2" y1="10" x2="22" y2="10" />
                        </svg>
                        <span>Payment Method</span>
                      </span>
                      <div className="order-summary-text">
                        <div>
                          <strong>
                            {order.payment_method === 'COD' ? 'Cash on Delivery (COD)' : 'Prepaid Card / UPI Online'}
                          </strong>
                        </div>
                        <div style={{ marginTop: '0.25rem' }}>
                          <span
                            className="order-item-pill"
                            style={{
                              background:
                                order.payment_status === 'PAID'
                                  ? 'rgba(16, 185, 129, 0.15)'
                                  : 'rgba(245, 158, 11, 0.15)',
                              color: order.payment_status === 'PAID' ? '#059669' : '#D97706',
                              borderColor:
                                order.payment_status === 'PAID'
                                  ? 'rgba(16, 185, 129, 0.3)'
                                  : 'rgba(245, 158, 11, 0.3)',
                            }}
                          >
                            Payment Status: {order.payment_status}
                          </span>
                        </div>
                      </div>
                    </div>

                    {/* 3. Financial Breakdown */}
                    <div className="order-summary-col">
                      <span className="order-summary-heading">
                        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2">
                          <line x1="12" y1="1" x2="12" y2="23" />
                          <path d="M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6" />
                        </svg>
                        <span>Order Summary</span>
                      </span>
                      <div className="order-financial-list">
                        <div className="order-financial-row">
                          <span>Items Subtotal:</span>
                          <span>{formatPrice(order.subtotal ?? (order.total_amount - (order.shipping_fee || 0)))}</span>
                        </div>
                        <div className="order-financial-row">
                          <span>Shipping Fee:</span>
                          <span>{order.shipping_fee > 0 ? formatPrice(order.shipping_fee) : 'FREE'}</span>
                        </div>
                        {order.discount_amount > 0 && (
                          <div className="order-financial-row" style={{ color: 'var(--status-success-text, #10B981)' }}>
                            <span>Savings / Discount:</span>
                            <span>-{formatPrice(order.discount_amount)}</span>
                          </div>
                        )}
                        <div className="order-financial-row is-total">
                          <span>Grand Total:</span>
                          <span className="order-financial-total-amount">
                            {formatPrice(order.total_amount)}
                          </span>
                        </div>
                      </div>
                    </div>
                  </div>

                  {/* Card Bottom Actions (Cancel Order etc.) */}
                  {(isPending || isProcessing) && (
                    <>
                      <div className="order-card-bottom-actions">
                        <span style={{ fontSize: '0.78rem', color: 'var(--text-secondary)' }}>
                          Need to make changes? You can cancel your order prior to dispatch.
                        </span>
                        {!cancellingOrderId && (
                          <button
                            type="button"
                            className="btn-cancel-order"
                            onClick={() => setCancellingOrderId(order.id)}
                          >
                            Cancel Order
                          </button>
                        )}
                      </div>

                      {/* Inline Cancel Reason Input */}
                      {cancellingOrderId === order.id && (
                        <div className="order-cancel-confirm-box">
                          <p className="order-cancel-confirm-prompt">
                            Are you sure you want to cancel Order {order.order_number || order.id}? Reserved inventory will be restocked immediately.
                          </p>
                          <input
                            type="text"
                            placeholder="Optional reason for cancellation…"
                            value={cancelReason}
                            onChange={(e) => setCancelReason(e.target.value)}
                            className="buyer-search-input"
                            style={{ width: '100%', paddingLeft: '0.85rem' }}
                          />
                          <div style={{ display: 'flex', gap: '0.5rem' }}>
                            <button
                              type="button"
                              className="btn-cancel-order"
                              style={{ background: 'var(--status-danger-text, #EF4444)', color: '#FFFFFF', borderColor: 'var(--status-danger-text, #EF4444)' }}
                              disabled={isSubmittingCancel}
                              onClick={() => handleCancelOrder(order.id)}
                            >
                              {isSubmittingCancel ? 'Cancelling…' : 'Confirm Cancellation'}
                            </button>
                            <button
                              type="button"
                              className="btn-order-action"
                              onClick={() => setCancellingOrderId(null)}
                            >
                              Keep Order
                            </button>
                          </div>
                        </div>
                      )}
                    </>
                  )}
                </article>
              )
            })
          )}
          {orders.length < totalOrders && (
            <div style={{ display: 'flex', justifyContent: 'center', padding: '1rem' }}>
              <button
                type="button"
                className="btn-order-action btn-order-action-primary"
                onClick={() => void handleLoadMoreOrders()}
                disabled={isLoadingMoreOrders}
              >
                {isLoadingMoreOrders ? 'Loading more orders…' : `Load more orders (${orders.length} of ${totalOrders})`}
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
