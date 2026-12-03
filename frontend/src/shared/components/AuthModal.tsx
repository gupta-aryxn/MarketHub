import { useState, useEffect, useCallback } from 'react'
import type { AuthUser, AuthMode } from '../types/auth'
import * as authService from '../services/authService'
import { GoogleSignInButton } from './GoogleSignInButton'
import '../../styles/components/AuthModal.css'

interface AuthModalProps {
  isOpen: boolean
  onClose: () => void
  onSuccess: (user: AuthUser, welcomeMessage: string) => void
}

export function AuthModal({
  isOpen,
  onClose,
  onSuccess,
}: AuthModalProps) {
  const [internalMode, setInternalMode] = useState<AuthMode>('login')
  const mode = internalMode
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [isLoading, setIsLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [success, setSuccess] = useState<string | null>(null)

  const handleClose = useCallback(() => {
    if (!isLoading) {
      setPassword('')
      setError(null)
      setSuccess(null)
      setInternalMode('login')
      onClose()
    }
  }, [isLoading, onClose])

  // Close modal when pressing Escape key
  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && isOpen) {
        handleClose()
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [isOpen, handleClose])

  // Lock body scroll while modal is open
  useEffect(() => {
    if (isOpen) {
      document.body.style.overflow = 'hidden'
    } else {
      document.body.style.overflow = ''
    }
    return () => {
      document.body.style.overflow = ''
    }
  }, [isOpen])

  if (!isOpen) return null

  const handleTabSwitch = (newMode: AuthMode) => {
    setInternalMode(newMode)
    setError(null)
    setSuccess(null)
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError(null)
    setSuccess(null)

    // Form input validation
    if (mode === 'signup' && name.trim().length < 2) {
      setError('Name must be at least 2 characters.')
      return
    }

    if (password.length < 8) {
      setError('Password must be at least 8 characters.')
      return
    }

    setIsLoading(true)

    try {
      let user: AuthUser
      let welcomeMsg: string

      if (mode === 'signup') {
        await authService.signup({
          name: name.trim(),
          email: email.trim(),
          password,
        })
        user = await authService.getCurrentUser()
        welcomeMsg = `Welcome to MarketHub, ${user.name}!`
      } else {
        user = await authService.loginAndGetCurrentUser({
          email: email.trim(),
          password,
          context: 'home',
        })
        welcomeMsg = `Welcome back, ${user.name}!`
      }

      setSuccess(welcomeMsg)
      setPassword('')

      const isAdmin = user?.role?.toUpperCase() === 'ADMIN'
      const isSeller = user?.role?.toUpperCase() === 'SELLER'

      if (isAdmin || isSeller) {
        // Immediate redirection for administrator and sellers without delay
        setIsLoading(false)
        handleClose()
        onSuccess(user, welcomeMsg)
      } else {
        // Smooth dismiss for buyers after showing success alert
        setTimeout(() => {
          setIsLoading(false)
          handleClose()
        }, 600)
        onSuccess(user, welcomeMsg)
      }
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Authentication failed. Please try again.'
      setError(message)
      setIsLoading(false)
    }
  }

  const handleGoogleSuccess = async (credential: string) => {
    setError(null)
    setSuccess(null)
    setIsLoading(true)

    try {
      const user = await authService.loginWithGoogleAndGetCurrentUser(credential, 'home')
      const welcomeMsg = `Welcome to MarketHub, ${user.name}!`
      setSuccess(welcomeMsg)

      const isAdmin = user?.role?.toUpperCase() === 'ADMIN'
      const isSeller = user?.role?.toUpperCase() === 'SELLER'

      if (isAdmin || isSeller) {
        setIsLoading(false)
        handleClose()
        onSuccess(user, welcomeMsg)
      } else {
        setTimeout(() => {
          setIsLoading(false)
          handleClose()
        }, 600)
        onSuccess(user, welcomeMsg)
      }
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Google authentication failed. Please try again.'
      setError(message)
      setIsLoading(false)
    }
  }

  const handleGoogleError = (errorMessage: string) => {
    setError(errorMessage)
  }

  return (
    <div
      className="auth-modal-overlay"
      onClick={(e) => {
        if (e.target === e.currentTarget) {
          handleClose()
        }
      }}
      role="dialog"
      aria-modal="true"
      aria-labelledby="auth-modal-title"
    >
      <div className="auth-modal-card">
        {/* Close Button */}
        <button
          type="button"
          className="auth-modal-close-btn"
          aria-label="Close authentication modal"
          onClick={handleClose}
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

        {/* Modal Header */}
        <div className="auth-modal-header">
          <span className="auth-modal-badge">{mode === 'login' ? 'MarketHub Member' : 'Join The Community'}</span>
          <h3 id="auth-modal-title" className="auth-modal-title">
            {mode === 'login' ? 'Welcome Back' : 'Create Account'}
          </h3>
          <p className="auth-modal-subtitle">
            {mode === 'login'
              ? 'Sign in to access your curated storefront and orders'
              : 'Start discovering verified creators and indie goods'}
          </p>
        </div>

        {/* Error Alert */}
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

        {/* Success Alert */}
        {success && (
          <div className="auth-alert auth-alert-success" role="status">
            <svg
              width="18"
              height="18"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.5"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <path d="M20 6L9 17l-5-5" />
            </svg>
            <span>{success}</span>
          </div>
        )}

        {/* Tab Switch: Sign In vs Create Account */}
        <div className="auth-tab-switch" role="tablist" aria-label="Authentication Options">
          <button
            type="button"
            role="tab"
            aria-selected={mode === 'login'}
            className={`auth-tab-btn ${mode === 'login' ? 'is-active' : ''}`}
            onClick={() => handleTabSwitch('login')}
            disabled={isLoading}
          >
            Sign In
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === 'signup'}
            className={`auth-tab-btn ${mode === 'signup' ? 'is-active' : ''}`}
            onClick={() => handleTabSwitch('signup')}
            disabled={isLoading}
          >
            Create Account
          </button>
        </div>

        {/* Auth Form */}
        <form className="auth-form" onSubmit={handleSubmit}>
          {mode === 'signup' && (
            <div className="auth-field">
              <label htmlFor="auth-name" className="auth-label">
                Full Name
              </label>
              <input
                id="auth-name"
                type="text"
                required
                disabled={isLoading}
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. Alex Morgan"
                className="auth-input"
                autoComplete="name"
              />
            </div>
          )}

          <div className="auth-field">
            <label htmlFor="auth-email" className="auth-label">
              Email Address
            </label>
            <input
              id="auth-email"
              type="email"
              required
              disabled={isLoading}
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="alex@example.com"
              className="auth-input"
              autoComplete="email"
            />
          </div>

          <div className="auth-field">
            <label htmlFor="auth-password" className="auth-label">
              Password
            </label>
            <input
              id="auth-password"
              type="password"
              required
              disabled={isLoading}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder={mode === 'signup' ? 'Min. 8 characters' : 'Enter your password'}
              className="auth-input"
              autoComplete={mode === 'signup' ? 'new-password' : 'current-password'}
            />
          </div>

          <button
            type="submit"
            className="auth-submit-btn"
            disabled={isLoading}
          >
            {isLoading ? (
              <span className="auth-btn-loading-content">
                <span className="auth-spinner" aria-hidden="true" />
                <span>{mode === 'login' ? 'Signing In...' : 'Creating Account...'}</span>
              </span>
            ) : (
              <span>{mode === 'login' ? 'Sign In to MarketHub' : 'Create Account'}</span>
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
          text={mode === 'signup' ? 'signup_with' : 'signin_with'}
          disabled={isLoading}
        />

        {/* Footer Toggle Prompt */}
        <div className="auth-footer-toggle">
          {mode === 'login' ? (
            <p>
              Don't have an account yet?{' '}
              <button
                type="button"
                className="auth-toggle-link"
                disabled={isLoading}
                onClick={() => handleTabSwitch('signup')}
              >
                Create one
              </button>
            </p>
          ) : (
            <p>
              Already registered?{' '}
              <button
                type="button"
                className="auth-toggle-link"
                disabled={isLoading}
                onClick={() => handleTabSwitch('login')}
              >
                Sign in here
              </button>
            </p>
          )}
        </div>
      </div>
    </div>
  )
}
