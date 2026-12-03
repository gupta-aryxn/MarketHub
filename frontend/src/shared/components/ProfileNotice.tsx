import type { ProfileNoticeState } from '../types/auth'
import '../../styles/components/ProfileNotice.css'

interface ProfileNoticeProps {
  notice: ProfileNoticeState | null
  onClose: () => void
}

export function ProfileNotice({ notice, onClose }: ProfileNoticeProps) {
  if (!notice) return null

  return (
    <div
      className={`auth-toast-notification auth-toast-${notice.type}`}
      role="status"
      aria-live="polite"
    >
      <div className="auth-toast-icon">
        {notice.type === 'success' ? (
          <svg
            width="18"
            height="18"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2.5"
            aria-hidden="true"
          >
            <path d="M20 6L9 17l-5-5" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        ) : (
          <svg
            width="18"
            height="18"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            aria-hidden="true"
          >
            <circle cx="12" cy="12" r="10" />
            <line x1="12" y1="8" x2="12" y2="12" />
            <line x1="12" y1="16" x2="12.01" y2="16" />
          </svg>
        )}
      </div>
      <span className="auth-toast-message">{notice.message}</span>
      <button
        type="button"
        className="auth-toast-close"
        onClick={onClose}
        aria-label="Dismiss notification"
      >
        ×
      </button>
    </div>
  )
}
