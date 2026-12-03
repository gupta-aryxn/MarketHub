import React, { useState, useEffect } from 'react'
import type { AuthUser } from '../types/auth'
import type { AccountDeletePrecheck, NotificationPreferences } from '../types/user'
import { userService } from '../services/userService'
import '../../styles/components/BuyerModals.css'
import '../../styles/components/UserProfileModals.css'

interface UserSettingsModalProps {
  isOpen: boolean
  onClose: () => void
  currentUser: AuthUser | null
  onLogout: () => void
  onNotice?: (notice: { type: 'success' | 'error'; message: string }) => void
}

type SettingsTab = 'security' | 'notifications' | 'privacy'

export function UserSettingsModal({
  isOpen,
  onClose,
  currentUser,
  onLogout,
  onNotice,
}: UserSettingsModalProps) {
  const [activeTab, setActiveTab] = useState<SettingsTab>('security')
  const [feedback, setFeedback] = useState<{ type: 'success' | 'error'; message: string } | null>(null)

  // Password Change State
  const [currentPassword, setCurrentPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [isChangingPassword, setIsChangingPassword] = useState(false)
  const [showPasswords, setShowPasswords] = useState(false)

  // Notification Preferences State
  const [orderEmails, setOrderEmails] = useState(true)
  const [promotionalEmails, setPromotionalEmails] = useState(false)
  const [isLoadingPrefs, setIsLoadingPrefs] = useState(false)
  const [isSavingPrefs, setIsSavingPrefs] = useState(false)

  // Multi-Device Logout State
  const [isLoggingOutAll, setIsLoggingOutAll] = useState(false)

  // Account Deletion State
  const [deletePrecheck, setDeletePrecheck] = useState<AccountDeletePrecheck | null>(null)
  const [isLoadingPrecheck, setIsLoadingPrecheck] = useState(false)
  const [deleteConfirmationText, setDeleteConfirmationText] = useState('')
  const [deletePasswordInput, setDeletePasswordInput] = useState('')
  const [isDeletingAccount, setIsDeletingAccount] = useState(false)
  const [isConfirmingDelete, setIsConfirmingDelete] = useState(false)

  useEffect(() => {
    if (!isOpen) return
    let isSubscribed = true

    // Load initial notification preferences
    userService
      .getNotificationPreferences()
      .then((prefs: NotificationPreferences) => {
        if (!isSubscribed) return
        setOrderEmails(prefs.order_emails_enabled)
        setPromotionalEmails(prefs.promotional_emails_enabled)
        setIsLoadingPrefs(false)
      })
      .catch(() => {
        if (isSubscribed) setIsLoadingPrefs(false)
      })

    // Load deletion precheck
    userService
      .precheckDeleteAccount()
      .then((data: AccountDeletePrecheck) => {
        if (!isSubscribed) return
        setDeletePrecheck(data)
        setIsLoadingPrecheck(false)
      })
      .catch(() => {
        if (isSubscribed) setIsLoadingPrecheck(false)
      })

    return () => {
      isSubscribed = false
    }
  }, [isOpen])

  if (!isOpen) return null

  // Password Strength Evaluation
  const hasMinLength = newPassword.length >= 8
  const hasUpper = /[A-Z]/.test(newPassword)
  const hasLower = /[a-z]/.test(newPassword)
  const hasNumberOrSymbol = /[0-9!@#$%^&*(),.?":{}|<>]/.test(newPassword)
  const isPasswordStrong = hasMinLength && hasUpper && hasLower && hasNumberOrSymbol

  // 1. Handle Change Password
  const handleChangePassword = async (e: React.FormEvent) => {
    e.preventDefault()
    setFeedback(null)

    if (!isPasswordStrong) {
      setFeedback({
        type: 'error',
        message: 'Password must be at least 8 characters with upper, lower, and numbers/symbols.',
      })
      return
    }

    if (newPassword !== confirmPassword) {
      setFeedback({ type: 'error', message: 'New password and confirmation do not match.' })
      return
    }

    setIsChangingPassword(true)
    try {
      const res = await userService.changePassword({
        current_password: currentPassword.trim() || undefined,
        new_password: newPassword,
      })
      setFeedback({ type: 'success', message: res.message })
      setCurrentPassword('')
      setNewPassword('')
      setConfirmPassword('')
    } catch (err) {
      setFeedback({
        type: 'error',
        message: err instanceof Error ? err.message : 'Failed to change password.',
      })
    } finally {
      setIsChangingPassword(false)
    }
  }

  // 2. Handle Logout From All Devices
  const handleLogoutAllDevices = async () => {
    if (
      !window.confirm(
        'Are you sure you want to log out from all devices? This will immediately terminate your session on all browsers and devices.'
      )
    ) {
      return
    }

    setIsLoggingOutAll(true)
    try {
      await userService.logoutAllDevices()
      onClose()
      onNotice?.({
        type: 'success',
        message: 'You have been logged out of all active devices.',
      })
      onLogout()
    } catch (err) {
      setIsLoggingOutAll(false)
      setFeedback({
        type: 'error',
        message: err instanceof Error ? err.message : 'Could not log out from all devices.',
      })
    }
  }

  // 3. Handle Save Notification Preferences
  const handleSavePreferences = async () => {
    setFeedback(null)
    setIsSavingPrefs(true)
    try {
      const updated = await userService.updateNotificationPreferences({
        order_emails_enabled: orderEmails,
        promotional_emails_enabled: promotionalEmails,
      })
      setOrderEmails(updated.order_emails_enabled)
      setPromotionalEmails(updated.promotional_emails_enabled)
      setFeedback({ type: 'success', message: 'Notification preferences saved successfully!' })
    } catch (err) {
      setFeedback({
        type: 'error',
        message: err instanceof Error ? err.message : 'Failed to update preferences.',
      })
    } finally {
      setIsSavingPrefs(false)
    }
  }

  // 4. Handle Account Deletion
  const handleDeleteAccount = async () => {
    if (!deletePrecheck?.can_delete) {
      setFeedback({
        type: 'error',
        message: 'Cannot deactivate account while there are active commitments.',
      })
      return
    }

    const trimmedConfirm = deleteConfirmationText.trim()
    if (trimmedConfirm.toUpperCase() !== 'DELETE' && trimmedConfirm !== currentUser?.email) {
      setFeedback({
        type: 'error',
        message: `Please type 'DELETE' or '${currentUser?.email}' to confirm deactivation.`,
      })
      return
    }

    setIsDeletingAccount(true)
    setFeedback(null)
    try {
      const res = await userService.deleteAccount({
        password: deletePasswordInput ? deletePasswordInput.trim() : undefined,
        confirmation: trimmedConfirm,
      })
      onClose()
      onNotice?.({
        type: 'success',
        message: res.message || 'Your account has been deactivated.',
      })
      onLogout()
    } catch (err) {
      setIsDeletingAccount(false)
      setFeedback({
        type: 'error',
        message: err instanceof Error ? err.message : 'Failed to deactivate account.',
      })
    }
  }

  return (
    <div className="buyer-modal-overlay" onClick={onClose}>
      <div className="buyer-modal user-settings-modal" onClick={(e) => e.stopPropagation()}>
        {/* Modal Header */}
        <div className="buyer-modal-header">
          <div className="buyer-modal-title-group">
            <div className="buyer-modal-icon-badge">
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <circle cx="12" cy="12" r="3" />
                <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z" />
              </svg>
            </div>
            <div>
              <h2 className="buyer-modal-title" style={{ margin: 0 }}>Account Settings</h2>
              <span style={{ fontSize: '0.82rem', color: 'var(--text-secondary)' }}>
                Security, device sessions, notification preferences & privacy
              </span>
            </div>
          </div>
          <button
            type="button"
            className="checkout-close-btn"
            onClick={onClose}
            aria-label="Close settings"
          >
            ✕
          </button>
        </div>

        {/* Tab Navigation */}
        <div className="settings-tab-list">
          <button
            type="button"
            className={`settings-tab-btn ${activeTab === 'security' ? 'is-active' : ''}`}
            onClick={() => setActiveTab('security')}
          >
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <rect width="18" height="11" x="3" y="11" rx="2" ry="2" />
              <path d="M7 11V7a5 5 0 0 1 10 0v4" />
            </svg>
            <span>Security & Sessions</span>
          </button>

          <button
            type="button"
            className={`settings-tab-btn ${activeTab === 'notifications' ? 'is-active' : ''}`}
            onClick={() => setActiveTab('notifications')}
          >
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9" />
              <path d="M10.3 21a1.94 1.94 0 0 0 3.4 0" />
            </svg>
            <span>Notification Preferences</span>
          </button>

          <button
            type="button"
            className={`settings-tab-btn ${activeTab === 'privacy' ? 'is-active' : ''}`}
            onClick={() => setActiveTab('privacy')}
          >
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10" />
            </svg>
            <span>Privacy & Deletion</span>
          </button>
        </div>

        {/* Modal Body */}
        <div className="buyer-modal-body" style={{ padding: '1.5rem 1.75rem', overflowY: 'auto' }}>
          {/* Feedback Flash Alert */}
          {feedback && (
            <div
              style={{
                padding: '0.75rem 1rem',
                borderRadius: '10px',
                marginBottom: '1.25rem',
                fontSize: '0.86rem',
                display: 'flex',
                alignItems: 'center',
                gap: '0.5rem',
                background:
                  feedback.type === 'success'
                    ? 'rgba(34, 197, 94, 0.12)'
                    : 'rgba(239, 68, 68, 0.12)',
                color:
                  feedback.type === 'success'
                    ? 'var(--color-lime-text, #15803D)'
                    : 'var(--status-danger-text, #EF4444)',
                border: `1px solid ${
                  feedback.type === 'success' ? 'rgba(34, 197, 94, 0.3)' : 'rgba(239, 68, 68, 0.3)'
                }`,
              }}
            >
              {feedback.type === 'success' ? (
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5">
                  <path d="M20 6 9 17l-5-5" />
                </svg>
              ) : (
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5">
                  <circle cx="12" cy="12" r="10" />
                  <line x1="12" y1="8" x2="12" y2="12" />
                  <line x1="12" y1="16" x2="12.01" y2="16" />
                </svg>
              )}
              <span>{feedback.message}</span>
            </div>
          )}

          {/* TAB 1: Security & Sessions */}
          {activeTab === 'security' && (
            <div>
              {/* Change Password Card */}
              <div className="settings-card">
                <h3 className="settings-card-title">Change Account Password</h3>
                <p className="settings-card-desc">
                  Ensure your account uses a strong, unique password to prevent unauthorized access.
                </p>

                <form onSubmit={handleChangePassword} style={{ display: 'flex', flexDirection: 'column', gap: '0.85rem' }}>
                  <div className="checkout-form-group">
                    <label className="checkout-form-label">Current Password</label>
                    <input
                      type={showPasswords ? 'text' : 'password'}
                      className="checkout-form-input"
                      placeholder="Enter current password"
                      value={currentPassword}
                      onChange={(e) => setCurrentPassword(e.target.value)}
                    />
                  </div>

                  <div className="checkout-form-group">
                    <label className="checkout-form-label">New Password</label>
                    <input
                      type={showPasswords ? 'text' : 'password'}
                      required
                      className="checkout-form-input"
                      placeholder="At least 8 characters"
                      value={newPassword}
                      onChange={(e) => setNewPassword(e.target.value)}
                    />
                  </div>

                  {/* Password Strength Checklist */}
                  {newPassword && (
                    <div
                      style={{
                        padding: '0.65rem 0.85rem',
                        background: 'var(--bg-surface-secondary, rgba(0,0,0,0.02))',
                        borderRadius: '8px',
                        fontSize: '0.78rem',
                        display: 'grid',
                        gridTemplateColumns: '1fr 1fr',
                        gap: '0.4rem',
                      }}
                    >
                      <span style={{ color: hasMinLength ? '#16A34A' : 'var(--text-muted)' }}>
                        {hasMinLength ? '✓' : '○'} 8+ characters
                      </span>
                      <span style={{ color: hasUpper ? '#16A34A' : 'var(--text-muted)' }}>
                        {hasUpper ? '✓' : '○'} Uppercase letter
                      </span>
                      <span style={{ color: hasLower ? '#16A34A' : 'var(--text-muted)' }}>
                        {hasLower ? '✓' : '○'} Lowercase letter
                      </span>
                      <span style={{ color: hasNumberOrSymbol ? '#16A34A' : 'var(--text-muted)' }}>
                        {hasNumberOrSymbol ? '✓' : '○'} Number or symbol
                      </span>
                    </div>
                  )}

                  <div className="checkout-form-group">
                    <label className="checkout-form-label">Confirm New Password</label>
                    <input
                      type={showPasswords ? 'text' : 'password'}
                      required
                      className="checkout-form-input"
                      placeholder="Re-enter new password"
                      value={confirmPassword}
                      onChange={(e) => setConfirmPassword(e.target.value)}
                    />
                  </div>

                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginTop: '0.5rem' }}>
                    <label style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', fontSize: '0.82rem', cursor: 'pointer', color: 'var(--text-secondary)' }}>
                      <input
                        type="checkbox"
                        checked={showPasswords}
                        onChange={(e) => setShowPasswords(e.target.checked)}
                      />
                      <span>Show passwords</span>
                    </label>

                    <button
                      type="submit"
                      className="checkout-btn-place-order"
                      style={{ padding: '0.55rem 1.4rem', fontSize: '0.86rem' }}
                      disabled={isChangingPassword}
                    >
                      {isChangingPassword ? 'Updating...' : 'Update Password'}
                    </button>
                  </div>
                </form>
              </div>

              {/* Sessions & Logout All Card */}
              <div className="settings-card">
                <h3 className="settings-card-title">Active Devices & Sessions</h3>
                <p className="settings-card-desc">
                  If you lost a device or suspect suspicious activity, you can sign out of all browsers and devices at once.
                </p>

                <div
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    padding: '0.75rem 0',
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem' }}>
                    <div style={{ width: '8px', height: '8px', borderRadius: '50%', background: '#16A34A' }} />
                    <span style={{ fontSize: '0.88rem', fontWeight: 600, color: 'var(--text-primary)' }}>
                      Current Device Session Active
                    </span>
                  </div>

                  <button
                    type="button"
                    className="address-action-btn"
                    style={{ color: 'var(--status-danger-text, #EF4444)' }}
                    onClick={handleLogoutAllDevices}
                    disabled={isLoggingOutAll}
                  >
                    {isLoggingOutAll ? 'Logging Out All...' : 'Logout From All Devices'}
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* TAB 2: Notification Preferences */}
          {activeTab === 'notifications' && (
            <div className="settings-card">
              <h3 className="settings-card-title">Email Notifications</h3>
              <p className="settings-card-desc">
                Choose the transactional and marketing updates you wish to receive from MarketHub.
              </p>

              {isLoadingPrefs ? (
                <div style={{ textAlign: 'center', padding: '2rem', color: 'var(--text-muted)' }}>
                  Loading preferences...
                </div>
              ) : (
                <div>
                  {/* Order Updates Toggle */}
                  <div className="settings-toggle-row">
                    <div className="settings-toggle-label">
                      <span className="settings-toggle-title">Order & Shipment Updates</span>
                      <span className="settings-toggle-desc">
                        Transactional emails including order confirmation, tracking updates, delivery status, and returns.
                      </span>
                    </div>
                    <label className="toggle-switch">
                      <input
                        type="checkbox"
                        checked={orderEmails}
                        onChange={(e) => setOrderEmails(e.target.checked)}
                      />
                      <span className="toggle-slider" />
                    </label>
                  </div>

                  {/* Promotional Emails Toggle */}
                  <div className="settings-toggle-row">
                    <div className="settings-toggle-label">
                      <span className="settings-toggle-title">Promotions & Curated Drops</span>
                      <span className="settings-toggle-desc">
                        Exclusive boutique releases, weekly editor picks, discount vouchers, and sale events.
                      </span>
                    </div>
                    <label className="toggle-switch">
                      <input
                        type="checkbox"
                        checked={promotionalEmails}
                        onChange={(e) => setPromotionalEmails(e.target.checked)}
                      />
                      <span className="toggle-slider" />
                    </label>
                  </div>

                  <div style={{ marginTop: '1.5rem', display: 'flex', justifyContent: 'flex-end' }}>
                    <button
                      type="button"
                      className="checkout-btn-place-order"
                      style={{ padding: '0.55rem 1.4rem', fontSize: '0.86rem' }}
                      onClick={handleSavePreferences}
                      disabled={isSavingPrefs}
                    >
                      {isSavingPrefs ? 'Saving...' : 'Save Notification Preferences'}
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}

          {/* TAB 3: Privacy & Account Deletion */}
          {activeTab === 'privacy' && (
            <div>
              <div className="settings-card">
                <h3 className="settings-card-title">Data Privacy & Account Protection</h3>
                <p className="settings-card-desc">
                  MarketHub safeguards your personal information with strict encryption, multi-layered role controls, and secure session validation.
                </p>
                <div style={{ fontSize: '0.84rem', color: 'var(--text-secondary)', lineHeight: '1.5' }}>
                  <p>
                    When you deactivate your account, your personal details (name, email, phone number, saved addresses, and active login credentials) are permanently anonymized. Past completed transactional orders are retained solely to comply with financial accounting and tax regulations.
                  </p>
                </div>
              </div>

              {/* Danger Zone: Account Deletion */}
              <div className="settings-card settings-danger-card">
                <h3 className="settings-card-title" style={{ color: 'var(--status-danger-text, #EF4444)' }}>
                  Deactivate & Delete Account
                </h3>
                <p className="settings-card-desc">
                  Permanently deactivate your MarketHub account. This action is irreversible.
                </p>

                {isLoadingPrecheck ? (
                  <div style={{ padding: '1rem', color: 'var(--text-muted)' }}>
                    Checking account obligations...
                  </div>
                ) : deletePrecheck && !deletePrecheck.can_delete ? (
                  <div className="settings-blocker-alert">
                    <strong style={{ fontSize: '0.88rem' }}>Deletion Blocked</strong>
                    <p style={{ margin: '0.35rem 0 0', fontSize: '0.82rem' }}>
                      Your account cannot be deactivated at this time because you have pending obligations:
                    </p>
                    <ul>
                      {deletePrecheck.blockers.map((blocker, idx) => (
                        <li key={idx}>{blocker}</li>
                      ))}
                    </ul>
                  </div>
                ) : (
                  <div>
                    {!isConfirmingDelete ? (
                      <div>
                        <div style={{ fontSize: '0.82rem', color: 'var(--text-secondary)', marginBottom: '1rem' }}>
                          ✓ Your account is eligible for deactivation with no pending orders or open returns.
                        </div>
                        <button
                          type="button"
                          className="settings-btn-danger"
                          onClick={() => setIsConfirmingDelete(true)}
                        >
                          I Want to Deactivate My Account
                        </button>
                      </div>
                    ) : (
                      <div
                        style={{
                          background: 'var(--bg-surface, #FFFFFF)',
                          padding: '1.25rem',
                          borderRadius: '10px',
                          border: '1px solid rgba(239, 68, 68, 0.3)',
                          display: 'flex',
                          flexDirection: 'column',
                          gap: '0.85rem',
                        }}
                      >
                        <strong style={{ color: 'var(--status-danger-text, #EF4444)', fontSize: '0.92rem' }}>
                          Final Confirmation Required
                        </strong>
                        <p style={{ margin: 0, fontSize: '0.82rem', color: 'var(--text-secondary)' }}>
                          Please confirm your identity and authorization before proceeding.
                        </p>

                        {deletePrecheck?.requires_password && (
                          <div className="checkout-form-group">
                            <label className="checkout-form-label">Account Password *</label>
                            <input
                              type="password"
                              className="checkout-form-input"
                              placeholder="Enter your current password"
                              value={deletePasswordInput}
                              onChange={(e) => setDeletePasswordInput(e.target.value)}
                            />
                          </div>
                        )}

                        <div className="checkout-form-group">
                          <label className="checkout-form-label">
                            Type <strong>DELETE</strong> or your email (<strong>{currentUser?.email}</strong>) to confirm:
                          </label>
                          <input
                            type="text"
                            className="checkout-form-input"
                            placeholder="Type DELETE to confirm"
                            value={deleteConfirmationText}
                            onChange={(e) => setDeleteConfirmationText(e.target.value)}
                          />
                        </div>

                        <div style={{ display: 'flex', gap: '0.65rem', marginTop: '0.5rem' }}>
                          <button
                            type="button"
                            className="settings-btn-danger"
                            onClick={handleDeleteAccount}
                            disabled={isDeletingAccount}
                          >
                            {isDeletingAccount ? 'Deactivating...' : 'Confirm Permanent Deactivation'}
                          </button>
                          <button
                            type="button"
                            className="cart-btn-clear"
                            onClick={() => {
                              setIsConfirmingDelete(false)
                              setDeleteConfirmationText('')
                              setDeletePasswordInput('')
                            }}
                          >
                            Cancel
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
