import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { describe, it, expect, vi } from 'vitest'
import { AuthModal } from '../../src/shared/components/AuthModal'
import * as authService from '../../src/shared/services/authService'

vi.mock('../../src/shared/components/GoogleSignInButton', () => ({
  GoogleSignInButton: () => <div data-testid="google-signin-mock" />,
}))

describe('AuthModal', () => {
  it('validates short password before calling login API', async () => {
    const loginSpy = vi.spyOn(authService, 'login')
    render(<AuthModal isOpen={true} onClose={vi.fn()} onSuccess={vi.fn()} />)

    fireEvent.change(screen.getByLabelText(/email address/i), {
      target: { value: 'buyer@example.com' },
    })
    fireEvent.change(screen.getByLabelText(/password/i), {
      target: { value: 'short' },
    })
    fireEvent.submit(screen.getByRole('button', { name: /sign in/i }).closest('form')!)

    expect(await screen.findByText(/Password must be at least 8 characters/i)).toBeInTheDocument()
    expect(loginSpy).not.toHaveBeenCalled()
  })

  it('calls login service and triggers onSuccess with authenticated user', async () => {
    const mockUser = { id: 1, name: 'Test Buyer', email: 'buyer@example.com', role: 'BUYER' }
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        headers: new Headers({ 'content-type': 'application/json' }),
        json: async () => ({
          access_token: 'tok-123',
          token_type: 'bearer',
          user: mockUser,
        }),
      } as Response)
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        headers: new Headers({ 'content-type': 'application/json' }),
        json: async () => mockUser,
      } as Response)

    const onSuccess = vi.fn()
    render(<AuthModal isOpen={true} onClose={vi.fn()} onSuccess={onSuccess} />)

    fireEvent.change(screen.getByLabelText(/email address/i), {
      target: { value: 'buyer@example.com' },
    })
    fireEvent.change(screen.getByLabelText(/password/i), {
      target: { value: 'strongpass123' },
    })
    fireEvent.submit(screen.getByRole('button', { name: /sign in/i }).closest('form')!)

    await waitFor(() => {
      expect(onSuccess).toHaveBeenCalledWith(mockUser, expect.any(String))
    })
  })
})
