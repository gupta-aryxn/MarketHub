import { useEffect, useState } from 'react'
import type { AuthUser } from '../types/auth'
import * as authService from '../services/authService'
import { GoogleSignInButton } from './GoogleSignInButton'
import '../../styles/components/AuthModal.css'

interface SellerAuthModalProps {
  isOpen: boolean
  onClose: () => void
  onSuccess: (user: AuthUser, welcomeMessage: string) => void
}

export function SellerAuthModal({ isOpen, onClose, onSuccess }: SellerAuthModalProps) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [isLoading, setIsLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && isOpen && !isLoading) onClose()
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [isOpen, isLoading, onClose])

  useEffect(() => {
    if (!isOpen) return
    document.body.style.overflow = 'hidden'
    return () => {
      document.body.style.overflow = ''
    }
  }, [isOpen])

  if (!isOpen) return null

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault()
    setError(null)
    if (password.length < 8) {
      setError('Password must be at least 8 characters.')
      return
    }

    setIsLoading(true)
    try {
      const user = await authService.loginAndGetCurrentUser({
        email: email.trim(),
        password,
        context: 'seller',
      })
      const welcomeMessage = `Welcome back, ${user.name}!`
      setPassword('')
      onClose()
      onSuccess(user, welcomeMessage)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Authentication failed. Please try again.')
      setIsLoading(false)
    }
  }

  const handleGoogleSuccess = async (credential: string) => {
    setError(null)
    setIsLoading(true)
    try {
      const user = await authService.loginWithGoogleAndGetCurrentUser(credential, 'seller')
      const welcomeMessage = `Welcome back, ${user.name}!`
      setPassword('')
      onClose()
      onSuccess(user, welcomeMessage)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Google authentication failed. Please try again.')
      setIsLoading(false)
    }
  }

  const handleGoogleError = (errorMessage: string) => {
    setError(errorMessage)
  }

  return (
    <div
      className="auth-modal-overlay"
      onClick={(event) => {
        if (event.target === event.currentTarget && !isLoading) onClose()
      }}
      role="dialog"
      aria-modal="true"
      aria-labelledby="seller-auth-modal-title"
    >
      <div className="auth-modal-card">
        <button
          type="button"
          className="auth-modal-close-btn"
          aria-label="Close seller sign in"
          onClick={onClose}
          disabled={isLoading}
        >
          <svg
            width="16"
            height="16"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2.5"
            strokeLinecap="round"
            strokeLinejoin="round"
            aria-hidden="true"
          >
            <line x1="18" y1="6" x2="6" y2="18" />
            <line x1="6" y1="6" x2="18" y2="18" />
          </svg>
        </button>

        <div className="auth-modal-header">
          <span className="auth-modal-badge">MarketHub Seller</span>
          <h3 id="seller-auth-modal-title" className="auth-modal-title">Welcome Back</h3>
          <p className="auth-modal-subtitle">
            Sign in to access your curated storefront and orders
          </p>
        </div>

        {error && (
          <div className="auth-alert auth-alert-error" role="alert">
            <svg
              width="18"
              height="18"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <circle cx="12" cy="12" r="10" />
              <line x1="12" y1="8" x2="12" y2="12" />
              <line x1="12" y1="16" x2="12.01" y2="16" />
            </svg>
            <span>{error}</span>
          </div>
        )}

        <form className="auth-form" onSubmit={handleSubmit}>
          <div className="auth-field">
            <label htmlFor="seller-auth-email" className="auth-label">Email Address</label>
            <input
              id="seller-auth-email"
              type="email"
              required
              disabled={isLoading}
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              placeholder="alex@example.com"
              className="auth-input"
              autoComplete="email"
            />
          </div>

          <div className="auth-field">
            <label htmlFor="seller-auth-password" className="auth-label">Password</label>
            <input
              id="seller-auth-password"
              type="password"
              required
              disabled={isLoading}
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              placeholder="Enter your password"
              className="auth-input"
              autoComplete="current-password"
            />
          </div>

          <button type="submit" className="auth-submit-btn" disabled={isLoading}>
            {isLoading ? (
              <span className="auth-btn-loading-content">
                <span className="auth-spinner" aria-hidden="true" />
                <span>Signing In...</span>
              </span>
            ) : (
              <span>Sign In to MarketHub</span>
            )}
          </button>
        </form>

        {/* OAuth / Google Sign-In */}
        <div className="auth-divider">
          <span>or continue with</span>
        </div>

        <GoogleSignInButton
          onSuccess={handleGoogleSuccess}
          onError={handleGoogleError}
          text="signin_with"
          disabled={isLoading}
        />
      </div>
    </div>
  )
}
