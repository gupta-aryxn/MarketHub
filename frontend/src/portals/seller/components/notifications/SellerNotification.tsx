import React from 'react'
import { AdminNotification, type AdminNotificationType } from '../../../admin/components/notifications/AdminNotification'

export type SellerNotificationType = AdminNotificationType

export interface SellerNotificationProps {
  message: string | null | undefined
  type?: SellerNotificationType
  onClose: () => void
  duration?: number
  className?: string
  style?: React.CSSProperties
}

/**
 * Auto-dismissing alert/notification toast for the MarketHub Seller Dashboard.
 * Automatically clears after 3 seconds, supports manual dismissal, resets on new message.
 */
export function SellerNotification({
  message,
  type = 'success',
  onClose,
  duration = 3000,
  className = '',
  style,
}: SellerNotificationProps) {
  return (
    <AdminNotification
      message={message}
      type={type}
      onClose={onClose}
      duration={duration}
      className={`seller-notification-toast ${className}`}
      style={{
        marginBottom: '1.25rem',
        ...style,
      }}
    />
  )
}
