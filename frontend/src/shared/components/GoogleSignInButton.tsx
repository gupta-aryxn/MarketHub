import React, { useEffect, useRef, useState } from 'react'
import { useTheme } from '../context/ThemeContext'

interface GoogleCredentialResponse {
  credential?: string
  select_by?: string
}

declare global {
  interface Window {
    google?: {
      accounts?: {
        id?: {
          initialize: (config: {
            client_id: string
            callback: (response: GoogleCredentialResponse) => void
            auto_select?: boolean
            cancel_on_tap_outside?: boolean
          }) => void
          renderButton: (
            parent: HTMLElement,
            options: {
              type?: 'standard' | 'icon'
              theme?: 'outline' | 'filled_blue' | 'filled_black'
              size?: 'large' | 'medium' | 'small'
              text?: 'signin_with' | 'signup_with' | 'continue_with' | 'signin'
              shape?: 'rectangular' | 'pill' | 'circle' | 'square'
              logo_alignment?: 'left' | 'center'
              width?: number | string
            }
          ) => void
          prompt?: (momentListener?: (notification: unknown) => void) => void
        }
      }
    }
  }
}

interface GoogleSignInButtonProps {
  onSuccess: (credential: string) => void
  onError?: (error: string) => void
  text?: 'signin_with' | 'signup_with' | 'continue_with'
  disabled?: boolean
}

export const GoogleSignInButton: React.FC<GoogleSignInButtonProps> = ({
  onSuccess,
  onError,
  text = 'continue_with',
  disabled = false,
}) => {
  const containerRef = useRef<HTMLDivElement>(null)
  const { theme } = useTheme()
  const [isScriptLoaded, setIsScriptLoaded] = useState(() => (
    typeof window !== 'undefined' && Boolean(window.google?.accounts?.id)
  ))
  const clientId = import.meta.env.VITE_GOOGLE_CLIENT_ID || ''

  useEffect(() => {
    if (isScriptLoaded) return

    const interval = setInterval(() => {
      if (window.google?.accounts?.id) {
        setIsScriptLoaded(true)
        clearInterval(interval)
      }
    }, 100)

    const timer = setTimeout(() => {
      clearInterval(interval)
      if (!window.google?.accounts?.id) {
        onError?.('Google Sign-In failed to load. Please check your internet connection.')
      }
    }, 6000)

    return () => {
      clearInterval(interval)
      clearTimeout(timer)
    }
  }, [isScriptLoaded, onError])

  useEffect(() => {
    if (!isScriptLoaded || !containerRef.current || !clientId) return

    try {
      window.google?.accounts?.id?.initialize({
        client_id: clientId,
        callback: (response: GoogleCredentialResponse) => {
          if (response.credential) {
            onSuccess(response.credential)
          } else {
            onError?.('Google authentication did not return a valid credential.')
          }
        },
        auto_select: false,
        cancel_on_tap_outside: true,
      })

      // Clean container before re-rendering button (e.g. on theme change)
      containerRef.current.innerHTML = ''

      window.google?.accounts?.id?.renderButton(containerRef.current, {
        type: 'standard',
        theme: theme === 'dark' ? 'filled_black' : 'outline',
        size: 'large',
        text,
        shape: 'rectangular',
        logo_alignment: 'left',
        width: 320,
      })
    } catch (err) {
      console.error('Failed to render Google Sign-In button:', err)
      onError?.('Could not initialize Google Sign-In.')
    }
  }, [isScriptLoaded, clientId, theme, text, onSuccess, onError])

  if (!clientId) {
    if (import.meta.env.DEV) {
      return (
        <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)', textAlign: 'center', padding: '0.5rem' }}>
          Google Sign-In disabled (VITE_GOOGLE_CLIENT_ID missing in .env)
        </div>
      )
    }
    return null
  }

  return (
    <div
      className="auth-google-wrapper"
      style={{
        opacity: disabled ? 0.6 : 1,
        pointerEvents: disabled ? 'none' : 'auto',
      }}
    >
      <div ref={containerRef} />
    </div>
  )
}
