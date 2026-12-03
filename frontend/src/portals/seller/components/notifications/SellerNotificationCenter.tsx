import React, { useState, useEffect, useRef } from 'react'
import type { SellerNotificationItem, SellerActiveTab, SellerNavigateOptions } from '../../types'
import {
  getSellerNotifications,
  markSellerNotificationRead,
  markAllSellerNotificationsRead,
} from '../../services/sellerService'

interface SellerNotificationCenterProps {
  onNavigateTab: (tab: SellerActiveTab, options?: SellerNavigateOptions) => void
}

export const SellerNotificationCenter: React.FC<SellerNotificationCenterProps> = ({
  onNavigateTab,
}) => {
  const [isOpen, setIsOpen] = useState(false)
  const [notifications, setNotifications] = useState<SellerNotificationItem[]>([])
  const [unreadCount, setUnreadCount] = useState(0)
  const [selectedCategory, setSelectedCategory] = useState<string>('ALL')
  const [isLoading, setIsLoading] = useState(false)
  const panelRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    let active = true
    getSellerNotifications(
      selectedCategory === 'ALL' ? undefined : selectedCategory,
      false,
      1,
      30
    )
      .then((res) => {
        if (active) {
          setNotifications(res.items || [])
          setUnreadCount(res.unread_count || 0)
          setIsLoading(false)
        }
      })
      .catch((err) => {
        console.error('Failed to load notifications:', err)
        if (active) setIsLoading(false)
      })

    const timer = setInterval(() => {
      getSellerNotifications(
        selectedCategory === 'ALL' ? undefined : selectedCategory,
        false,
        1,
        30
      )
        .then((res) => {
          if (active) {
            setNotifications(res.items || [])
            setUnreadCount(res.unread_count || 0)
          }
        })
        .catch((err) => {
          console.error('Failed to poll notifications:', err)
        })
    }, 45000)

    return () => {
      active = false
      clearInterval(timer)
    }
  }, [selectedCategory])

  // Close on outside click or Escape key
  useEffect(() => {
    const handleOutsideClick = (e: MouseEvent) => {
      if (panelRef.current && !panelRef.current.contains(e.target as Node)) {
        setIsOpen(false)
      }
    }

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setIsOpen(false)
      }
    }

    if (isOpen) {
      document.addEventListener('mousedown', handleOutsideClick)
      document.addEventListener('keydown', handleKeyDown)
    }
    return () => {
      document.removeEventListener('mousedown', handleOutsideClick)
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [isOpen])

  const handleMarkAsRead = async (id: number, e: React.MouseEvent) => {
    e.stopPropagation()
    try {
      await markSellerNotificationRead(id)
      setNotifications((prev) =>
        prev.map((n) => (n.id === id ? { ...n, is_read: true } : n))
      )
      setUnreadCount((c) => Math.max(0, c - 1))
    } catch (err) {
      console.error('Failed to mark notification read:', err)
    }
  }

  const handleMarkAllRead = async () => {
    try {
      await markAllSellerNotificationsRead()
      setNotifications((prev) => prev.map((n) => ({ ...n, is_read: true })))
      setUnreadCount(0)
    } catch (err) {
      console.error('Failed to mark all read:', err)
    }
  }

  const handleItemClick = async (item: SellerNotificationItem) => {
    if (!item.is_read) {
      try {
        await markSellerNotificationRead(item.id)
        setNotifications((prev) =>
          prev.map((n) => (n.id === item.id ? { ...n, is_read: true } : n))
        )
        setUnreadCount((c) => Math.max(0, c - 1))
      } catch (err) {
        console.error(err)
      }
    }

    setIsOpen(false)

    // Map link or category to dashboard tab with appropriate filter context
    const cat = (item.category || '').toUpperCase()
    const link = (item.link || '').toLowerCase()

    if (cat === 'ORDER' || link.includes('order')) {
      onNavigateTab('orders', { orderStatus: 'AWAITING_FULFILLMENT' })
    } else if (cat === 'STOCK' || cat === 'INVENTORY' || link.includes('inventory') || link.includes('stock')) {
      onNavigateTab('inventory', { stockFilter: 'LOW_STOCK' })
    } else if (cat === 'RETURN' || link.includes('return')) {
      onNavigateTab('returns', { subTab: 'returns', returnStatus: 'PENDING' })
    } else if (cat === 'REFUND' || link.includes('refund')) {
      onNavigateTab('returns', { subTab: 'refunds' })
    } else if (cat === 'INQUIRY' || link.includes('inquiry') || link.includes('query')) {
      onNavigateTab('inquiries', { inquiryFilter: 'UNANSWERED' })
    } else if (cat === 'REVIEW' || link.includes('review')) {
      onNavigateTab('reviews')
    } else if (cat === 'PRODUCT' || link.includes('product')) {
      onNavigateTab('products')
    } else {
      onNavigateTab('overview')
    }
  }

  const getCategoryBadgeClass = (category: string) => {
    const c = category.toUpperCase()
    if (c === 'ORDER') return 'notif-badge-order'
    if (c === 'STOCK') return 'notif-badge-stock'
    if (c === 'RETURN') return 'notif-badge-return'
    if (c === 'INQUIRY') return 'notif-badge-inquiry'
    return 'notif-badge-default'
  }

  return (
    <div className="seller-notification-center-container" ref={panelRef}>
      <button
        type="button"
        className="seller-notification-bell-btn"
        onClick={() => setIsOpen((prev) => !prev)}
        aria-label={unreadCount > 0 ? `Store notifications, ${unreadCount} unread` : 'Store notifications'}
        title="Store notifications"
        aria-haspopup="dialog"
        aria-expanded={isOpen}
      >
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9" />
          <path d="M10.3 21a1.94 1.94 0 0 0 3.4 0" />
        </svg>
        {unreadCount > 0 && (
          <span className="seller-notification-counter" aria-hidden="true">
            {unreadCount > 99 ? '99+' : unreadCount}
          </span>
        )}
      </button>

      {isOpen && (
        <div
          className="seller-notification-dropdown"
          role="dialog"
          aria-label="Store Notifications"
        >
          {/* Header */}
          <div className="seller-notification-header">
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
              <span className="seller-notification-title">
                Notifications
              </span>
              {unreadCount > 0 && (
                <span className="notif-badge-order">
                  {unreadCount} unread
                </span>
              )}
            </div>
            {unreadCount > 0 && (
              <button
                type="button"
                onClick={handleMarkAllRead}
                className="seller-notification-mark-all"
              >
                Mark all read
              </button>
            )}
          </div>

          {/* Filter Chips */}
          <div
            className="seller-notification-filter-chips"
            role="tablist"
            aria-label="Notification categories"
          >
            {['ALL', 'ORDER', 'STOCK', 'RETURN', 'INQUIRY'].map((cat) => (
              <button
                key={cat}
                type="button"
                role="tab"
                aria-selected={selectedCategory === cat}
                onClick={() => setSelectedCategory(cat)}
                className={`seller-notification-chip ${selectedCategory === cat ? 'is-active' : ''}`}
              >
                {cat === 'ALL' ? 'All' : cat.charAt(0) + cat.slice(1).toLowerCase() + 's'}
              </button>
            ))}
          </div>

          {/* List items */}
          <div className="seller-notification-list" role="list">
            {isLoading && notifications.length === 0 ? (
              <div style={{ padding: '2rem', textAlign: 'center', color: 'var(--seller-text-muted, #64748B)' }}>
                Loading alerts...
              </div>
            ) : notifications.length === 0 ? (
              <div className="seller-notification-empty">
                <p className="seller-notification-empty-title">
                  No notifications yet
                </p>
                <p className="seller-notification-empty-desc">
                  New orders, return requests, and stock alerts will appear here.
                </p>
              </div>
            ) : (
              notifications.map((item) => (
                <div
                  key={item.id}
                  role="listitem"
                  onClick={() => handleItemClick(item)}
                  className={`seller-notification-item ${!item.is_read ? 'is-unread' : ''}`}
                >
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', marginBottom: '0.25rem', flexWrap: 'wrap' }}>
                      <span className={getCategoryBadgeClass(item.category)}>
                        {item.category}
                      </span>
                      <span style={{ fontWeight: 600, fontSize: '0.82rem', color: 'var(--seller-text-primary, #0F172A)' }}>
                        {item.title}
                      </span>
                      {!item.is_read && (
                        <span
                          style={{
                            width: '6px',
                            height: '6px',
                            borderRadius: '50%',
                            backgroundColor: 'var(--status-info-text, #2563EB)',
                            display: 'inline-block',
                          }}
                          aria-label="Unread"
                        />
                      )}
                    </div>
                    <p
                      style={{
                        margin: 0,
                        fontSize: '0.78rem',
                        color: 'var(--seller-text-secondary, #475569)',
                        lineHeight: 1.4,
                        wordBreak: 'break-word',
                      }}
                    >
                      {item.message}
                    </p>
                    <span style={{ fontSize: '0.7rem', color: 'var(--seller-text-muted, #64748B)', marginTop: '0.3rem', display: 'block' }}>
                      {item.created_at ? new Date(item.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', month: 'short', day: 'numeric' }) : ''}
                    </span>
                  </div>

                  {!item.is_read && (
                    <button
                      type="button"
                      title="Mark as read"
                      aria-label="Mark as read"
                      onClick={(e) => handleMarkAsRead(item.id, e)}
                      style={{
                        background: 'none',
                        border: 'none',
                        color: 'var(--seller-text-muted, #64748B)',
                        cursor: 'pointer',
                        padding: '0.2rem',
                        alignSelf: 'flex-start',
                      }}
                    >
                      ✓
                    </button>
                  )}
                </div>
              ))
            )}
          </div>
        </div>
      )}
    </div>
  )
}

