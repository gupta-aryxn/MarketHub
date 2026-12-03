import { useState, useRef, useEffect, useCallback } from 'react'
import type { AdminNotificationType } from '../components/notifications/AdminNotification'

/**
 * Hook for managing an auto-dismissing notification with programmatic show/clear methods.
 *
 * Requirements fulfilled:
 * - Automatically disappears after duration (default: 3000ms / 3 seconds).
 * - Timer is reset whenever a new message appears.
 * - Timer is cancelled when manually dismissed.
 * - Prevents memory leaks by clearing timers on unmount.
 */
export function useAutoDismissNotification(duration: number = 3000) {
  const [notification, setNotification] = useState<{
    message: string
    type: AdminNotificationType
  } | null>(null)
  const timerRef = useRef<number | null>(null)

  const clearNotification = useCallback(() => {
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current)
      timerRef.current = null
    }
    setNotification(null)
  }, [])

  const showNotification = useCallback(
    (message: string, type: AdminNotificationType = 'success') => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current)
        timerRef.current = null
      }
      setNotification({ message, type })
      if (duration > 0) {
        timerRef.current = window.setTimeout(() => {
          setNotification(null)
          timerRef.current = null
        }, duration)
      }
    },
    [duration]
  )

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current)
      }
    }
  }, [])

  return {
    notification,
    showNotification,
    clearNotification,
    showSuccess: useCallback(
      (msg: string) => showNotification(msg, 'success'),
      [showNotification]
    ),
    showError: useCallback(
      (msg: string) => showNotification(msg, 'error'),
      [showNotification]
    ),
  }
}

