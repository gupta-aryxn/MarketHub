import React, { useEffect, useRef } from 'react'

export type AdminNotificationType = 'success' | 'error' | 'info'

export interface AdminNotificationProps {
  message: string | null | undefined
  type?: AdminNotificationType
  onClose: () => void
  duration?: number // duration in ms, default 3000ms (3 seconds)
  className?: string
  style?: React.CSSProperties
}

/**
 * Reusable auto-dismissing alert/notification banner for the MarketHub Admin Dashboard.
 *
 * Requirements fulfilled:
 * 1. Success and error messages automatically disappear after 3 seconds.
 * 2. Manual close (X) button immediately dismisses the notification.
 * 3. Clearing the timer when manually dismissed.
 * 4. Resetting the timer whenever a new notification appears.
 * 5. Memory leak and timer overlap prevention with thorough cleanup.
 * 6. Consistent design, accessible ARIA roles, and theme compatibility.
 */
export function AdminNotification({
  message,
  type,
  onClose,
  duration = 3000,
  className = '',
  style,
}: AdminNotificationProps) {
  const onCloseRef = useRef(onClose)

  useEffect(() => {
    onCloseRef.current = onClose
  }, [onClose])

  useEffect(() => {
    if (!message || duration <= 0) return

    // Start auto-dismiss timer
    const timer = window.setTimeout(() => {
      onCloseRef.current()
    }, duration)

    // Cleanup: clears timer when message changes, is dismissed, or component unmounts
    return () => {
      window.clearTimeout(timer)
    }
  }, [message, duration])

  if (!message) return null

  // Determine notification flavor (auto-detect errors from message prefix if not explicit)
  const isError =
    type === 'error' ||
    (!type &&
      (message.startsWith('Error') ||
        message.startsWith('Failed') ||
        message.toLowerCase().includes('error:')))

  const bg = isError ? 'rgba(239, 68, 68, 0.15)' : 'rgba(16, 185, 129, 0.15)'
  const color = isError ? 'var(--status-danger-text)' : 'var(--status-success-text)'
  const border = isError
    ? '1px solid rgba(239, 68, 68, 0.3)'
    : '1px solid rgba(16, 185, 129, 0.3)'

  return (
    <div
      role={isError ? 'alert' : 'status'}
      aria-live="polite"
      className={`admin-notification-banner ${className}`.trim()}
      style={{
        padding: '0.85rem 1.25rem',
        backgroundColor: bg,
        color: color,
        borderRadius: '10px',
        border: border,
        fontSize: '0.85rem',
        fontWeight: 600,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        marginBottom: '1.25rem',
        animation: 'adminAlertFadeIn 0.2s cubic-bezier(0.16, 1, 0.3, 1)',
        ...style,
      }}
    >
      <span
        style={{
          display: 'inline-flex',
          alignItems: 'center',
          gap: '0.55rem',
          flex: 1,
          marginRight: '0.75rem',
          lineHeight: '1.4',
        }}
      >
        {isError ? (
          <svg
            width="16"
            height="16"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2.5"
            strokeLinecap="round"
            strokeLinejoin="round"
            style={{ flexShrink: 0 }}
            aria-hidden="true"
          >
            <circle cx="12" cy="12" r="10" />
            <line x1="12" y1="8" x2="12" y2="12" />
            <line x1="12" y1="16" x2="12.01" y2="16" />
          </svg>
        ) : (
          <svg
            width="16"
            height="16"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2.5"
            strokeLinecap="round"
            strokeLinejoin="round"
            style={{ flexShrink: 0 }}
            aria-hidden="true"
          >
            <polyline points="20 6 9 17 4 12" />
          </svg>
        )}
        <span>{message}</span>
      </span>

      <button
        type="button"
        onClick={onClose}
        aria-label="Dismiss notification"
        className="admin-notification-dismiss-btn"
        style={{
          background: 'none',
          border: 'none',
          color: 'inherit',
          cursor: 'pointer',
          fontSize: '1rem',
          padding: '0 0.5rem',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          opacity: 0.85,
          lineHeight: 1,
          transition: 'opacity 0.15s ease',
        }}
      >
        ✕
      </button>
    </div>
  )
}
