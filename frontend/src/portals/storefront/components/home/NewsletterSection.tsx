import { useEffect, useState, type FormEvent } from 'react'
import { API_BASE_URL } from '../../../../shared/constants/auth'

export function NewsletterSection() {
  const [email, setEmail] = useState('')
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [feedback, setFeedback] = useState<{ type: 'success' | 'error'; message: string } | null>(() => {
    if (typeof window === 'undefined') return null
    const flag = new URLSearchParams(window.location.search).get('newsletter')
    if (flag === 'confirmed') {
      return { type: 'success', message: 'Your newsletter subscription is confirmed!' }
    }
    if (flag === 'invalid') {
      return { type: 'error', message: 'Invalid or expired newsletter confirmation link.' }
    }
    return null
  })

  useEffect(() => {
    if (typeof window === 'undefined') return
    const confirmToken = new URLSearchParams(window.location.search).get('newsletter_confirm')
    if (!confirmToken) return

    let cancelled = false
    const confirm = async () => {
      try {
        const res = await fetch(
          `${API_BASE_URL}/api/newsletter/confirm?token=${encodeURIComponent(confirmToken)}`
        )
        const data = (await res.json().catch(() => null)) as { message?: string; detail?: string } | null
        if (!cancelled) {
          if (res.ok) {
            setFeedback({
              type: 'success',
              message: data?.message || 'Your newsletter subscription is now confirmed.',
            })
          } else {
            setFeedback({
              type: 'error',
              message: data?.detail || 'Invalid or expired confirmation link.',
            })
          }
        }
      } catch {
        if (!cancelled) {
          setFeedback({ type: 'error', message: 'Unable to confirm subscription right now.' })
        }
      }
    }
    void confirm()
    return () => {
      cancelled = true
    }
  }, [])

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault()
    const trimmed = email.trim()
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmed)) {
      setFeedback({ type: 'error', message: 'Please enter a valid email address.' })
      return
    }

    setIsSubmitting(true)
    setFeedback(null)
    try {
      const res = await fetch(`${API_BASE_URL}/api/newsletter/subscribe`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: trimmed }),
      })
      const data = (await res.json().catch(() => null)) as { message?: string; detail?: string } | null
      if (res.ok) {
        setFeedback({
          type: 'success',
          message: data?.message || 'Check your inbox to confirm your subscription.',
        })
        setEmail('')
      } else {
        setFeedback({
          type: 'error',
          message: data?.detail || 'Could not subscribe right now. Please try again.',
        })
      }
    } catch {
      setFeedback({ type: 'error', message: 'Network error. Please try again.' })
    } finally {
      setIsSubmitting(false)
    }
  }

  return (
    <section
      aria-label="Newsletter signup"
      style={{
        padding: '2.5rem 1.25rem',
        borderTop: '1px solid var(--border-color)',
        backgroundColor: 'var(--bg-secondary)',
      }}
    >
      <div
        style={{
          maxWidth: '720px',
          margin: '0 auto',
          padding: '1.75rem',
          borderRadius: '14px',
          backgroundColor: 'var(--bg-card)',
          border: '1px solid var(--border-color)',
          textAlign: 'center',
        }}
      >
        <h2
          style={{
            margin: '0 0 0.4rem',
            fontSize: '1.35rem',
            fontWeight: 700,
            color: 'var(--text-primary)',
          }}
        >
          Stay in the loop with MarketHub
        </h2>
        <p
          style={{
            margin: '0 0 1.25rem',
            fontSize: '0.92rem',
            color: 'var(--text-secondary)',
          }}
        >
          Get verified seller drops, seasonal deals, and curated picks delivered to your inbox.
        </p>

        <form
          onSubmit={(e) => void handleSubmit(e)}
          style={{
            display: 'flex',
            gap: '0.6rem',
            justifyContent: 'center',
            flexWrap: 'wrap',
          }}
        >
          <input
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="you@example.com"
            aria-label="Email address"
            disabled={isSubmitting}
            style={{
              flex: '1 1 260px',
              maxWidth: '340px',
              padding: '0.65rem 0.9rem',
              borderRadius: '8px',
              border: '1px solid var(--border-color)',
              backgroundColor: 'var(--bg-primary)',
              color: 'var(--text-primary)',
              fontSize: '0.92rem',
            }}
          />
          <button
            type="submit"
            disabled={isSubmitting}
            style={{
              padding: '0.65rem 1.25rem',
              borderRadius: '8px',
              border: 'none',
              backgroundColor: 'var(--accent-primary, #16a34a)',
              color: '#ffffff',
              fontWeight: 600,
              fontSize: '0.92rem',
              cursor: isSubmitting ? 'not-allowed' : 'pointer',
              opacity: isSubmitting ? 0.7 : 1,
            }}
          >
            {isSubmitting ? 'Subscribing...' : 'Subscribe'}
          </button>
        </form>

        {feedback && (
          <p
            role="status"
            style={{
              marginTop: '0.85rem',
              marginBottom: 0,
              fontSize: '0.88rem',
              fontWeight: 500,
              color:
                feedback.type === 'success'
                  ? 'var(--status-success-text, #16a34a)'
                  : 'var(--status-danger-text, #dc2626)',
            }}
          >
            {feedback.message}
          </p>
        )}
      </div>
    </section>
  )
}
