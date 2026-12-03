import { Suspense, lazy } from 'react'
import type { AuthUser, ProfileNoticeState } from '../../../shared/types/auth'
import { RouteLoadingFallback } from '../../../shared/components/RouteLoadingFallback'
import { ProfileNotice } from '../../../shared/components/ProfileNotice'
import { SellerApplicationStatusShell } from '../components/onboarding/SellerApplicationStatusShell'

const SellerDashboard = lazy(() =>
  import('../pages/SellerDashboardPage').then((m) => ({ default: m.SellerDashboardPage }))
)
const SellerRegistrationPage = lazy(() =>
  import('../components/onboarding/SellerRegistrationPage').then((m) => ({
    default: m.SellerRegistrationPage,
  }))
)

export interface SellerRoutesProps {
  currentPath: string
  currentUser: AuthUser | null
  isAuthChecking?: boolean
  profileNotice?: ProfileNoticeState | null
  onCloseProfileNotice?: () => void
  onNavigate: (path: string, user?: AuthUser) => void
  onLogout: () => void
  onOpenSellerLogin?: () => void
  onUserUpdated?: (user: AuthUser) => void
  onApplicationSubmitted?: (user?: AuthUser) => void
}

export function SellerRoutes({
  currentPath,
  currentUser,
  isAuthChecking = false,
  profileNotice,
  onCloseProfileNotice,
  onNavigate,
  onLogout,
  onOpenSellerLogin,
  onUserUpdated,
  onApplicationSubmitted,
}: SellerRoutesProps) {
  // 1. Onboarding / Registration Route
  if (currentPath === '/become-a-seller' || currentPath === '/seller/register') {
    return (
      <Suspense fallback={<RouteLoadingFallback message="Loading Seller Registration…" />}>
        <>
          <SellerRegistrationPage
            currentUser={currentUser}
            onNavigateHome={() => onNavigate('/')}
            onOpenLogin={onOpenSellerLogin || (() => {})}
            onGoToDashboard={() => onNavigate('/seller', currentUser || undefined)}
            onSaveAndExit={(updatedUser) => {
              if (updatedUser && onUserUpdated) {
                onUserUpdated(updatedUser)
              }
              onNavigate('/seller', updatedUser || currentUser || undefined)
            }}
            onApplicationSubmitted={(submittedUser) => {
              if (submittedUser && onUserUpdated) {
                onUserUpdated(submittedUser)
              }
              if (onApplicationSubmitted) {
                onApplicationSubmitted(submittedUser)
              }
              onNavigate('/seller', submittedUser || currentUser || undefined)
            }}
          />
          {profileNotice && (
            <ProfileNotice notice={profileNotice} onClose={onCloseProfileNotice || (() => {})} />
          )}
        </>
      </Suspense>
    )
  }

  // 2. Application Status Route
  if (currentPath === '/seller/application-status') {
    if (isAuthChecking) {
      return <RouteLoadingFallback message="Verifying seller authorization…" />
    }
    if (!currentUser) return null
    return (
      <Suspense fallback={<RouteLoadingFallback message="Loading Application Status…" />}>
        <>
          <SellerApplicationStatusShell
            currentUser={currentUser}
            onLogout={onLogout}
            onResumeApplication={() => onNavigate('/become-a-seller')}
            onReapply={() => onNavigate('/become-a-seller')}
            onApproved={() => onNavigate('/seller', currentUser)}
          />
          {profileNotice && (
            <ProfileNotice notice={profileNotice} onClose={onCloseProfileNotice || (() => {})} />
          )}
        </>
      </Suspense>
    )
  }

  // 3. Active Approved Seller Dashboard Route (/seller)
  if (currentPath === '/seller') {
    if (isAuthChecking) {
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
          <div
            style={{
              width: '40px',
              height: '40px',
              border: '3px solid rgba(200, 241, 105, 0.2)',
              borderTopColor: '#C8F169',
              borderRadius: '50%',
              animation: 'spin 0.8s linear infinite',
            }}
          />
          <p style={{ marginTop: '1.25rem', fontSize: '0.92rem', color: 'var(--text-muted, #6C727A)' }}>
            Verifying seller merchant authorization...
          </p>
        </div>
      )
    }

    if (!currentUser) {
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
            gap: '1rem',
          }}
        >
          <p style={{ fontSize: '0.95rem', color: 'var(--text-muted, #6C727A)' }}>
            Please sign in to access the Seller Dashboard.
          </p>
          <button
            type="button"
            className="seller-btn-primary"
            onClick={onOpenSellerLogin}
            style={{ padding: '0.6rem 1.25rem', borderRadius: '6px' }}
          >
            Sign In to Seller Portal
          </button>
        </div>
      )
    }

    const role = currentUser?.role?.toUpperCase()
    if (role === 'SELLER' || role === 'ADMIN') {
      return (
        <Suspense fallback={<RouteLoadingFallback message="Loading Seller Dashboard…" />}>
          <>
            <SellerDashboard
              currentUser={currentUser}
              onLogout={onLogout}
              onResumeApplication={() => onNavigate('/become-a-seller')}
              onReapply={() => onNavigate('/become-a-seller')}
            />
            {profileNotice && (
              <ProfileNotice notice={profileNotice} onClose={onCloseProfileNotice || (() => {})} />
            )}
          </>
        </Suspense>
      )
    }

    return null
  }

  return null
}
