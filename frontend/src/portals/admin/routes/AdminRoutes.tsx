import { Suspense, lazy } from 'react'
import type { AuthUser, ProfileNoticeState } from '../../../shared/types/auth'
import { RouteLoadingFallback } from '../../../shared/components/RouteLoadingFallback'
import { ProfileNotice } from '../../../shared/components/ProfileNotice'

const AdminDashboard = lazy(() =>
  import('../pages/AdminDashboardPage').then((m) => ({ default: m.AdminDashboardPage }))
)

export interface AdminRoutesProps {
  currentPath: string
  currentUser: AuthUser | null
  isAuthChecking: boolean
  onLogout: () => void
  profileNotice?: ProfileNoticeState | null
  onCloseProfileNotice?: () => void
}

export function AdminRoutes({
  currentPath,
  currentUser,
  isAuthChecking,
  onLogout,
  profileNotice,
  onCloseProfileNotice,
}: AdminRoutesProps) {
  if (currentPath !== '/admin') return null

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
          Verifying admin authorization...
        </p>
      </div>
    )
  }

  if (currentUser?.role?.toUpperCase() === 'ADMIN') {
    return (
      <Suspense fallback={<RouteLoadingFallback message="Loading Admin Portal…" />}>
        <>
          <AdminDashboard
            currentUser={currentUser}
            onLogout={onLogout}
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
