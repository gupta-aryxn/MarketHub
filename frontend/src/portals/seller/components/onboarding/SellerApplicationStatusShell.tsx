import { useState, useEffect } from 'react'
import type { AuthUser } from '../../../../shared/types/auth'
import type { SellerApplicationStatusResponse } from '../../types'
import { getSellerApplicationStatus } from '../../services/sellerService'
import { formatDate } from '../../../../shared/utils/date'
import { ThemeToggle } from '../../../../shared/components/ThemeToggle'
import '../../../../styles/components/SellerDashboard.css'

export interface SellerApplicationStatusShellProps {
  currentUser: AuthUser
  onLogout: () => void
  onResumeApplication?: () => void
  onReapply?: () => void
  onApproved?: () => void
}

export function SellerApplicationStatusShell({
  currentUser,
  onLogout,
  onResumeApplication,
  onReapply,
  onApproved,
}: SellerApplicationStatusShellProps) {
  const [appStatus, setAppStatus] = useState<SellerApplicationStatusResponse | null>(null)
  const [isCheckingStatus, setIsCheckingStatus] = useState(true)
  const [currentTime, setCurrentTime] = useState<Date>(() => new Date())

  useEffect(() => {
    let mounted = true
    const checkStatus = async () => {
      try {
        const status = await getSellerApplicationStatus()
        if (!mounted) return
        setAppStatus(status)
        if (status.status === 'APPROVED' && onApproved) {
          onApproved()
        }
      } catch (err) {
        console.error('Failed to check seller application status:', err)
      } finally {
        if (mounted) setIsCheckingStatus(false)
      }
    }

    void checkStatus()
    return () => {
      mounted = false
    }
  }, [onApproved])

  useEffect(() => {
    if (appStatus?.status !== 'REJECTED') return
    const interval = setInterval(() => {
      setCurrentTime(new Date())
    }, 10000)
    return () => clearInterval(interval)
  }, [appStatus?.status])

  if (isCheckingStatus) {
    return (
      <div
        style={{
          minHeight: '100vh',
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          backgroundColor: 'var(--bg-primary, #F8F9FA)',
          color: 'var(--text-primary, #1A1D1F)',
        }}
      >
        <div className="seller-spinner" />
        <p style={{ marginTop: '1.25rem', fontSize: '0.92rem', color: 'var(--text-muted, #6C727A)' }}>
          Verifying merchant application status...
        </p>
      </div>
    )
  }

  const isDraft = !appStatus || !appStatus.status || appStatus.status === 'DRAFT'
  const isPending = appStatus?.status === 'PENDING'
  const isRejected = appStatus?.status === 'REJECTED'

  const eligibleDate = appStatus?.reapply_available_at ? new Date(appStatus.reapply_available_at) : null
  const isCooldownExpired = eligibleDate ? currentTime.getTime() >= eligibleDate.getTime() : false
  const canReapply = Boolean(appStatus?.can_reapply || isCooldownExpired)

  let daysRemaining = 0
  if (eligibleDate && !canReapply) {
    const diffMs = eligibleDate.getTime() - currentTime.getTime()
    if (diffMs > 0) {
      daysRemaining = Math.max(1, Math.ceil(diffMs / (1000 * 60 * 60 * 24)))
    }
  } else if (!canReapply && typeof appStatus?.days_remaining === 'number') {
    daysRemaining = Math.max(0, appStatus.days_remaining)
  }

  return (
    <div className="seller-restricted-layout">
      <header className="seller-restricted-header">
        <div className="seller-restricted-header-inner">
          <div className="seller-restricted-brand">
            <span className="seller-restricted-brand-dot" />
            <span>MarketHub</span>
            <span className="seller-restricted-badge">Seller Portal</span>
          </div>

          <div className="seller-restricted-actions">
            <span className="seller-restricted-user-name">
              {currentUser.name}
            </span>
            <ThemeToggle className="theme-toggle-dashboard" />
            <button
              type="button"
              className="seller-btn-logout"
              onClick={onLogout}
              title="Sign out of seller portal"
            >
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
                <polyline points="16 17 21 12 16 7" />
                <line x1="21" y1="12" x2="9" y2="12" />
              </svg>
              <span>Logout</span>
            </button>
          </div>
        </div>
      </header>

      <div className="seller-restricted-content">
        <div className="seller-restricted-card">
          {isDraft && (
            <>
              <div className="seller-restricted-card-icon seller-restricted-icon-draft">
                <svg width="36" height="36" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
                  <polyline points="14 2 14 8 20 8" />
                  <line x1="16" y1="13" x2="8" y2="13" />
                  <line x1="16" y1="17" x2="8" y2="17" />
                  <polyline points="10 9 9 9 8 9" />
                </svg>
              </div>

              <div className="seller-restricted-status-pill pill-draft">
                Application Incomplete
              </div>

              <h1 className="seller-restricted-title">
                Complete Your Seller Application
              </h1>

              <p className="seller-restricted-lead">
                You have an unsubmitted merchant application in progress. Complete all steps to activate your boutique storefront.
              </p>

              <div className="seller-restricted-cta-group">
                <button
                  type="button"
                  className="seller-restricted-btn-primary"
                  onClick={onResumeApplication}
                >
                  Resume Application →
                </button>
              </div>
            </>
          )}

          {isPending && (
            <>
              <div className="seller-restricted-card-icon seller-restricted-icon-pending">
                <svg width="36" height="36" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <circle cx="12" cy="12" r="10" />
                  <polyline points="12 6 12 12 16 14" />
                </svg>
              </div>

              <div className="seller-restricted-status-pill pill-pending">
                Under Administrative Review
              </div>

              <h1 className="seller-restricted-title">
                Application Submitted
              </h1>

              <p className="seller-restricted-lead">
                Thank you for applying to sell on MarketHub! Our merchant curation team is currently reviewing your application documents and boutique identity.
              </p>

              <div className="seller-restricted-info-box">
                <div className="seller-restricted-info-row">
                  <span className="info-label">Shop Name:</span>
                  <span className="info-val">{appStatus?.shop_name || 'Boutique Storefront'}</span>
                </div>
                <div className="seller-restricted-info-row">
                  <span className="info-label">Submitted On:</span>
                  <span className="info-val">
                    {appStatus?.created_at
                      ? formatDate(appStatus.created_at)
                      : 'Recently'}
                  </span>
                </div>
                <div className="seller-restricted-info-row">
                  <span className="info-label">Current Status:</span>
                  <span className="info-val" style={{ color: 'var(--status-warning-text, #D97706)' }}>Pending Administrative Decision</span>
                </div>
              </div>
            </>
          )}

          {isRejected && (
            <div className="seller-rejection-card">
              <div className="seller-restricted-card-icon seller-restricted-icon-rejected">
                <svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <circle cx="12" cy="12" r="10" />
                  <line x1="15" y1="9" x2="9" y2="15" />
                  <line x1="9" y1="9" x2="15" y2="15" />
                </svg>
              </div>

              <div className="seller-restricted-status-pill pill-rejected">
                Application Rejected
              </div>

              <h1 className="seller-restricted-title">
                Application Rejected
              </h1>

              <p className="seller-restricted-lead">
                Our merchant curation team has reviewed your application and was unable to approve it at this time.
              </p>

              <div className="seller-rejection-reason-box">
                <div className="seller-rejection-reason-title">
                  <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                    <circle cx="12" cy="12" r="10" />
                    <line x1="12" y1="8" x2="12" y2="12" />
                    <line x1="12" y1="16" x2="12.01" y2="16" />
                  </svg>
                  <span>Reason for Rejection</span>
                </div>
                <div className="seller-rejection-reason-text">
                  {appStatus?.rejection_reason || 'Incomplete documentation or business verification criteria not met.'}
                </div>
              </div>

              {canReapply ? (
                <div className="seller-cooldown-notice is-eligible">
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M22 11.08V12a10 10 0 1 1-5.93-9.14" />
                    <polyline points="22 4 12 14.01 9 11.01" />
                  </svg>
                  <span>You can reapply now! Please update your shop details and submit a new application.</span>
                </div>
              ) : (
                <div className="seller-cooldown-notice is-waiting">
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                    <circle cx="12" cy="12" r="10" />
                    <polyline points="12 6 12 12 16 14" />
                  </svg>
                  <span>
                    {daysRemaining === 1
                      ? 'Reapplication cooldown is active. You can reapply tomorrow.'
                      : `Reapplication cooldown is active. Reapplication available in ${daysRemaining} days.`}
                  </span>
                </div>
              )}

              <div className="seller-restricted-cta-group">
                {canReapply ? (
                  <button
                    type="button"
                    className="seller-restricted-btn-primary"
                    onClick={onReapply}
                  >
                    Reapply Now →
                  </button>
                ) : (
                  <button
                    type="button"
                    className="seller-restricted-btn-primary is-disabled"
                    disabled
                    title="Reapplication will be unlocked when the 30-day cooldown expires."
                  >
                    Reapply Now ({daysRemaining === 1 ? 'Available in 1 day' : `Available in ${daysRemaining} days`})
                  </button>
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
