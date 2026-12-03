import { useState, useEffect, useCallback } from 'react'
import type { AuthUser } from '../types/auth'
import { submitSupportQuery } from '../services/supportService'
import '../../styles/components/AuthModal.css'

interface ContactSupportModalProps {
  isOpen: boolean
  onClose: () => void
  currentUser: AuthUser | null
  initialSubject?: string
  productId?: number
  onSubmitted?: () => void
}

export function ContactSupportModal({
  isOpen,
  onClose,
  currentUser,
  initialSubject = '',
  productId,
  onSubmitted,
}: ContactSupportModalProps) {
  const [name, setName] = useState(currentUser?.name || '')
  const [email, setEmail] = useState(currentUser?.email || '')
  const [subject, setSubject] = useState(initialSubject)
  const [message, setMessage] = useState('')

  const [isLoading, setIsLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [success, setSuccess] = useState<string | null>(null)
  const [ticketId, setTicketId] = useState<number | null>(null)

  const handleClose = useCallback(() => {
    if (!isLoading) {
      setError(null)
      setSuccess(null)
      setTicketId(null)
      setSubject(initialSubject)
      setMessage('')
      if (!currentUser) {
        setName('')
        setEmail('')
      }
      onClose()
    }
  }, [isLoading, currentUser, initialSubject, onClose])

  // Escape key handler
  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && isOpen) {
        handleClose()
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [isOpen, handleClose])

  // Lock body scroll while modal is active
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

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (isLoading) return
    setError(null)
    setSuccess(null)

    const trimmedName = name.trim()
    const trimmedEmail = email.trim()
    const trimmedSubject = subject.trim()
    const trimmedMessage = message.trim()

    // Form validation
    if (trimmedName.length < 2) {
      setError('Full name must be at least 2 characters.')
      return
    }

    const emailRegex = /^[^\s@]+@[^\s@]+\.[^\s@]+$/
    if (!emailRegex.test(trimmedEmail)) {
      setError('Please enter a valid email address.')
      return
    }

    if (trimmedSubject.length < 3) {
      setError('Subject must be at least 3 characters.')
      return
    }

    if (trimmedMessage.length < 10) {
      setError('Please describe your issue with at least 10 characters.')
      return
    }

    setIsLoading(true)

    try {
      const res = await submitSupportQuery({
        name: trimmedName,
        email: trimmedEmail,
        subject: trimmedSubject,
        message: trimmedMessage,
        product_id: productId || null,
      })

      setTicketId(res.query.id)
      setSuccess(
        productId
          ? `Your question has been submitted to the merchant and support team (Reference ID ${res.query.id}).`
          : `Thank you! Your support ticket ${res.query.id} has been submitted. Our support team will review it shortly.`
      )
      onSubmitted?.()
    } catch (err) {
      const msg =
        err instanceof Error ? err.message : 'Could not submit your support request. Please try again.'
      setError(msg)
    } finally {
      setIsLoading(false)
    }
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
      aria-labelledby="contact-support-modal-title"
    >
      <div className="auth-modal-card" style={{ maxWidth: '480px' }}>
        {/* Close Button */}
        <button
          type="button"
          className="auth-modal-close-btn"
          aria-label="Close contact support modal"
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
          <span className="auth-modal-badge">
            Support & Help Desk
          </span>
          <h3 id="contact-support-modal-title" className="auth-modal-title">
            Contact Support
          </h3>
          <p className="auth-modal-subtitle">
            Have questions or encountered an issue? Send us a message and our support team will assist you.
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

        {success ? (
          <div style={{ marginTop: '1.25rem', textAlign: 'center' }}>
            <p style={{ color: 'var(--text-secondary)', fontSize: '0.9rem', marginBottom: '1.25rem' }}>
              Reference ID: <strong>{ticketId}</strong>. We sent confirmation to <strong>{email}</strong>.
            </p>
            <button
              type="button"
              className="auth-submit-btn"
              onClick={handleClose}
            >
              Close Window
            </button>
          </div>
        ) : (
          <form className="auth-form" onSubmit={handleSubmit} noValidate>
            <div className="auth-field">
              <label htmlFor="contact-support-name" className="auth-label">
                Full Name
              </label>
              <input
                id="contact-support-name"
                type="text"
                className="auth-input"
                placeholder="e.g. Jane Doe"
                value={name}
                onChange={(e) => setName(e.target.value)}
                disabled={isLoading}
                required
              />
            </div>

            <div className="auth-field">
              <label htmlFor="contact-support-email" className="auth-label">
                Email Address
              </label>
              <input
                id="contact-support-email"
                type="email"
                className="auth-input"
                placeholder="you@domain.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                disabled={isLoading}
                required
              />
            </div>

            <div className="auth-field">
              <label htmlFor="contact-support-subject" className="auth-label">
                Subject
              </label>
              <input
                id="contact-support-subject"
                type="text"
                className="auth-input"
                placeholder="Brief summary of your inquiry"
                value={subject}
                onChange={(e) => setSubject(e.target.value)}
                disabled={isLoading}
                required
              />
            </div>

            <div className="auth-field">
              <label htmlFor="contact-support-message" className="auth-label">
                Describe Your Issue
              </label>
              <textarea
                id="contact-support-message"
                className="auth-input"
                placeholder="Please provide details about what happened, error messages, or questions..."
                value={message}
                onChange={(e) => setMessage(e.target.value)}
                disabled={isLoading}
                rows={4}
                style={{
                  resize: 'vertical',
                  minHeight: '90px',
                  fontFamily: 'inherit',
                  lineHeight: '1.4',
                }}
                required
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
                  <span>Submitting Ticket...</span>
                </span>
              ) : (
                'Submit Support Request'
              )}
            </button>
          </form>
        )}
      </div>
    </div>
  )
}
