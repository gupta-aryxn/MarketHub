import { render, screen } from '@testing-library/react'
import { describe, it, expect, vi } from 'vitest'
import { AdminRoutes } from '../../src/portals/admin/routes/AdminRoutes'
import { SellerRoutes } from '../../src/portals/seller/routes/SellerRoutes'

describe('Dashboard Route Guards', () => {
  it('blocks non-admin users from rendering AdminDashboard', () => {
    const { container } = render(
      <AdminRoutes
        currentPath="/admin"
        currentUser={{ id: 2, name: 'Buyer', email: 'b@test.com', role: 'BUYER' } as never}
        isAuthChecking={false}
        onLogout={vi.fn()}
      />
    )
    expect(container).toBeEmptyDOMElement()
  })

  it('shows authorization spinner while auth is checking on /admin', () => {
    render(
      <AdminRoutes
        currentPath="/admin"
        currentUser={null}
        isAuthChecking={true}
        onLogout={vi.fn()}
      />
    )
    expect(screen.getByText(/Verifying admin authorization/i)).toBeInTheDocument()
  })

  it('renders application status shell for PENDING seller on /seller/application-status', () => {
    render(
      <SellerRoutes
        currentPath="/seller/application-status"
        currentUser={{
          id: 3,
          name: 'Pending Seller',
          email: 's@test.com',
          role: 'SELLER',
          has_seller_application: true,
          seller_application_status: 'PENDING',
        } as never}
        isAuthChecking={false}
        onNavigate={vi.fn()}
        onLogout={vi.fn()}
      />
    )
    expect(screen.getByText(/Application/i)).toBeInTheDocument()
  })
})
