import React, { useState, useEffect, useRef } from 'react'
import type { AuthUser } from '../types/auth'
import type { UserProfileResponse } from '../types/user'
import { userService } from '../services/userService'
import '../../styles/components/BuyerModals.css'
import '../../styles/components/UserProfileModals.css'

interface UserProfileModalProps {
  isOpen: boolean
  onClose: () => void
  currentUser: AuthUser | null
  onUpdateUser: (updatedUser: AuthUser) => void
  onNavigateToSeller?: () => void
  onNavigateToAdmin?: () => void
}

export function UserProfileModal({
  isOpen,
  onClose,
  currentUser,
  onUpdateUser,
  onNavigateToSeller,
  onNavigateToAdmin,
}: UserProfileModalProps) {
  const [profile, setProfile] = useState<UserProfileResponse | null>(null)
  const [isLoading, setIsLoading] = useState(true)
  const [isSaving, setIsSaving] = useState(false)
  const [feedback, setFeedback] = useState<{ type: 'success' | 'error'; message: string } | null>(null)

  // Editable Form Fields
  const [name, setName] = useState('')
  const [gender, setGender] = useState<string>('')
  const [dob, setDob] = useState<string>('')

  // Avatar Upload State
  const [isUploadingAvatar, setIsUploadingAvatar] = useState(false)
  const fileInputRef = useRef<HTMLInputElement>(null)

  // Email Update Workflow State
  const [isEditingEmail, setIsEditingEmail] = useState(false)
  const [newEmail, setNewEmail] = useState('')
  const [emailCode, setEmailCode] = useState('')
  const [isEmailCodeSent, setIsEmailCodeSent] = useState(false)
  const [isEmailActionBusy, setIsEmailActionBusy] = useState(false)

  // Phone Update Workflow State
  const [isEditingPhone, setIsEditingPhone] = useState(false)
  const [newPhone, setNewPhone] = useState('')
  const [phoneOtp, setPhoneOtp] = useState('')
  const [isPhoneOtpSent, setIsPhoneOtpSent] = useState(false)
  const [isPhoneActionBusy, setIsPhoneActionBusy] = useState(false)

  useEffect(() => {
    if (!isOpen) return
    let isSubscribed = true

    userService
      .getProfile()
      .then((data) => {
        if (!isSubscribed) return
        setProfile(data)
        setName(data.name || '')
        setGender(data.gender || '')
        setDob(data.date_of_birth ? data.date_of_birth.substring(0, 10) : '')
        setIsLoading(false)
      })
      .catch((err) => {
        if (!isSubscribed) return
        setIsLoading(false)
        setFeedback({
          type: 'error',
          message: err instanceof Error ? err.message : 'Could not fetch profile details.',
        })
      })

    return () => {
      isSubscribed = false
    }
  }, [isOpen])

  if (!isOpen) return null

  // 1. Save general profile changes (Name, Gender, DOB)
  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault()
    setFeedback(null)
    const cleanName = name.trim()
    if (cleanName.length < 2) {
      setFeedback({ type: 'error', message: 'Full name must contain at least 2 characters.' })
      return
    }

    setIsSaving(true)
    try {
      const updated = await userService.updateProfile({
        name: cleanName,
        gender: gender || null,
        date_of_birth: dob || null,
      })
      setProfile(updated)
      onUpdateUser({
        ...currentUser!,
        name: updated.name,
        profile_picture_url: updated.profile_picture_url,
      })
      setFeedback({ type: 'success', message: 'Profile information updated successfully!' })
    } catch (err) {
      setFeedback({
        type: 'error',
        message: err instanceof Error ? err.message : 'Failed to update profile.',
      })
    } finally {
      setIsSaving(false)
    }
  }

  // 2. Avatar Photo Upload
  const handleAvatarFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    setFeedback(null)

    if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) {
      setFeedback({ type: 'error', message: 'Please upload a JPEG, PNG, or WebP image.' })
      return
    }

    if (file.size > 5 * 1024 * 1024) {
      setFeedback({ type: 'error', message: 'Image size exceeds the 5 MB limit.' })
      return
    }

    setIsUploadingAvatar(true)
    try {
      const res = await userService.uploadProfilePicture(file)
      if (profile) {
        const next = { ...profile, profile_picture_url: res.profile_picture_url }
        setProfile(next)
        onUpdateUser({ ...currentUser!, profile_picture_url: res.profile_picture_url })
      }
      setFeedback({ type: 'success', message: 'Profile photo updated successfully!' })
    } catch (err) {
      setFeedback({
        type: 'error',
        message: err instanceof Error ? err.message : 'Failed to upload photo.',
      })
    } finally {
      setIsUploadingAvatar(false)
      if (fileInputRef.current) fileInputRef.current.value = ''
    }
  }

  // 3. Remove Avatar Photo
  const handleRemoveAvatar = async () => {
    setFeedback(null)
    setIsUploadingAvatar(true)
    try {
      await userService.removeProfilePicture()
      if (profile) {
        const next = { ...profile, profile_picture_url: null }
        setProfile(next)
        onUpdateUser({ ...currentUser!, profile_picture_url: null })
      }
      setFeedback({ type: 'success', message: 'Profile photo removed.' })
    } catch (err) {
      setFeedback({
        type: 'error',
        message: err instanceof Error ? err.message : 'Failed to remove photo.',
      })
    } finally {
      setIsUploadingAvatar(false)
    }
  }

  // 4. Email Update: Request Code
  const handleRequestEmailCode = async () => {
    const trimmed = newEmail.trim()
    if (!trimmed || !trimmed.includes('@')) {
      setFeedback({ type: 'error', message: 'Please enter a valid email address.' })
      return
    }
    setFeedback(null)
    setIsEmailActionBusy(true)
    try {
      const res = await userService.requestEmailUpdate(trimmed)
      setIsEmailCodeSent(true)
      setFeedback({ type: 'success', message: res.message })
    } catch (err) {
      setFeedback({
        type: 'error',
        message: err instanceof Error ? err.message : 'Failed to send verification code.',
      })
    } finally {
      setIsEmailActionBusy(false)
    }
  }

  // 5. Email Update: Verify Code
  const handleVerifyEmail = async () => {
    const trimmedCode = emailCode.trim()
    if (!trimmedCode) {
      setFeedback({ type: 'error', message: 'Please enter the 6-digit verification code.' })
      return
    }
    setFeedback(null)
    setIsEmailActionBusy(true)
    try {
      const updated = await userService.verifyEmailUpdate(newEmail.trim(), trimmedCode)
      setProfile(updated)
      onUpdateUser({ ...currentUser!, email: updated.email })
      setIsEditingEmail(false)
      setIsEmailCodeSent(false)
      setNewEmail('')
      setEmailCode('')
      setFeedback({ type: 'success', message: 'Email address updated successfully!' })
    } catch (err) {
      setFeedback({
        type: 'error',
        message: err instanceof Error ? err.message : 'Failed to verify email code.',
      })
    } finally {
      setIsEmailActionBusy(false)
    }
  }

  // 6. Phone Update: Request OTP
  const handleRequestPhoneOtp = async () => {
    const trimmed = newPhone.replace(/[\s-]/g, '')
    if (trimmed.length < 10) {
      setFeedback({ type: 'error', message: 'Please enter a valid 10-15 digit phone number.' })
      return
    }
    setFeedback(null)
    setIsPhoneActionBusy(true)
    try {
      const res = await userService.requestPhoneUpdate(trimmed)
      setIsPhoneOtpSent(true)
      setFeedback({ type: 'success', message: res.message })
    } catch (err) {
      setFeedback({
        type: 'error',
        message: err instanceof Error ? err.message : 'Failed to request OTP.',
      })
    } finally {
      setIsPhoneActionBusy(false)
    }
  }

  // 7. Phone Update: Verify OTP
  const handleVerifyPhone = async () => {
    const trimmedOtp = phoneOtp.trim()
    if (!trimmedOtp) {
      setFeedback({ type: 'error', message: 'Please enter the verification OTP.' })
      return
    }
    setFeedback(null)
    setIsPhoneActionBusy(true)
    try {
      const updated = await userService.verifyPhoneUpdate(newPhone.replace(/[\s-]/g, ''), trimmedOtp)
      setProfile(updated)
      setIsEditingPhone(false)
      setIsPhoneOtpSent(false)
      setNewPhone('')
      setPhoneOtp('')
      setFeedback({ type: 'success', message: 'Phone number verified and updated successfully!' })
    } catch (err) {
      setFeedback({
        type: 'error',
        message: err instanceof Error ? err.message : 'Failed to verify phone OTP.',
      })
    } finally {
      setIsPhoneActionBusy(false)
    }
  }

  const roleStr = (profile?.role || currentUser?.role || 'BUYER').toUpperCase()

  return (
    <div className="buyer-modal-overlay" onClick={onClose}>
      <div className="buyer-modal user-profile-modal" onClick={(e) => e.stopPropagation()}>
        {/* Modal Header */}
        <div className="buyer-modal-header">
          <div className="buyer-modal-title-group">
            <div className="buyer-modal-icon-badge">
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2" />
                <circle cx="12" cy="7" r="4" />
              </svg>
            </div>
            <div>
              <h2 className="buyer-modal-title" style={{ margin: 0 }}>My Profile</h2>
              <span style={{ fontSize: '0.82rem', color: 'var(--text-secondary)' }}>
                Personal credentials & contact information
              </span>
            </div>
          </div>
          <button
            type="button"
            className="checkout-close-btn"
            onClick={onClose}
            aria-label="Close profile modal"
          >
            ✕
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

          {isLoading ? (
            <div style={{ textAlign: 'center', padding: '3rem', color: 'var(--text-muted)' }}>
              Loading profile details...
            </div>
          ) : (
            <>
              {/* Role Context Notice */}
              <div className="profile-role-banner">
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem' }}>
                  <span
                    className={`profile-role-badge ${
                      roleStr === 'ADMIN'
                        ? 'is-admin'
                        : roleStr === 'SELLER'
                        ? 'is-seller'
                        : 'is-buyer'
                    }`}
                  >
                    {roleStr} Account
                  </span>
                  <span style={{ fontSize: '0.82rem', color: 'var(--text-secondary)' }}>
                    Personal Account Management
                  </span>
                </div>
                {roleStr === 'SELLER' && onNavigateToSeller && (
                  <button
                    type="button"
                    className="profile-role-link"
                    style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--status-info-text, #0284C7)' }}
                    onClick={() => {
                      onClose()
                      onNavigateToSeller()
                    }}
                  >
                    <span>Seller Dashboard</span>
                    <span>→</span>
                  </button>
                )}
                {roleStr === 'ADMIN' && onNavigateToAdmin && (
                  <button
                    type="button"
                    className="profile-role-link"
                    style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--color-lime-text, #15803D)' }}
                    onClick={() => {
                      onClose()
                      onNavigateToAdmin()
                    }}
                  >
                    <span>Admin Directory</span>
                    <span>→</span>
                  </button>
                )}
              </div>

              {/* Avatar Photo Section */}
              <div className="profile-avatar-row">
                <div className="profile-avatar-large">
                  {profile?.profile_picture_url ? (
                    <img
                      src={profile.profile_picture_url}
                      alt={profile.name}
                      onError={(e) => {
                        const target = e.currentTarget
                        target.style.display = 'none'
                      }}
                    />
                  ) : (
                    <span>{name ? name.charAt(0).toUpperCase() : 'U'}</span>
                  )}
                </div>

                <div className="profile-avatar-actions">
                  <div className="profile-avatar-btn-group">
                    <input
                      type="file"
                      ref={fileInputRef}
                      style={{ display: 'none' }}
                      accept="image/jpeg,image/png,image/webp"
                      onChange={handleAvatarFileChange}
                    />
                    <button
                      type="button"
                      className="profile-btn-upload"
                      onClick={() => fileInputRef.current?.click()}
                      disabled={isUploadingAvatar}
                    >
                      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                        <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                        <polyline points="17 8 12 3 7 8" />
                        <line x1="12" y1="3" x2="12" y2="15" />
                      </svg>
                      <span>{isUploadingAvatar ? 'Uploading...' : 'Change Photo'}</span>
                    </button>

                    {profile?.profile_picture_url && (
                      <button
                        type="button"
                        className="profile-btn-remove"
                        onClick={handleRemoveAvatar}
                        disabled={isUploadingAvatar}
                      >
                        Remove Photo
                      </button>
                    )}
                  </div>
                  <span className="profile-avatar-hint">
                    Supports JPEG, PNG, or WebP up to 5 MB.
                  </span>
                </div>
              </div>

              {/* Main Profile Form */}
              <form onSubmit={handleSaveProfile} className="checkout-inline-form" style={{ marginTop: 0, borderTop: 'none' }}>
                <div className="checkout-form-group col-span-2">
                  <label className="checkout-form-label">Full Name *</label>
                  <input
                    type="text"
                    required
                    className="checkout-form-input"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    placeholder="Enter your full name"
                  />
                </div>

                {/* Email Verification Card */}
                <div className="checkout-form-group col-span-2">
                  <label className="checkout-form-label">Email Address</label>
                  <div className="profile-credential-card" style={{ width: '100%', boxSizing: 'border-box' }}>
                    <div className="profile-credential-header">
                      <div className="profile-credential-value">
                        <span>{profile?.email}</span>
                        <span
                          style={{
                            fontSize: '0.72rem',
                            padding: '0.15rem 0.5rem',
                            borderRadius: '9999px',
                            background: 'rgba(34, 197, 94, 0.12)',
                            color: 'var(--color-lime-text, #15803D)',
                            fontWeight: 700,
                          }}
                        >
                          Verified
                        </span>
                      </div>
                      {!isEditingEmail && (
                        <button
                          type="button"
                          className="address-action-btn"
                          onClick={() => {
                            setIsEditingEmail(true)
                            setNewEmail('')
                            setEmailCode('')
                            setIsEmailCodeSent(false)
                          }}
                        >
                          Change Email
                        </button>
                      )}
                    </div>

                    {isEditingEmail && (
                      <div className="profile-verification-drawer">
                        {!isEmailCodeSent ? (
                          <div className="profile-inline-input-group">
                            <input
                              type="email"
                              className="checkout-form-input"
                              placeholder="Enter new email address"
                              value={newEmail}
                              onChange={(e) => setNewEmail(e.target.value)}
                              style={{ flex: 1 }}
                            />
                            <button
                              type="button"
                              className="checkout-step-pill is-active"
                              style={{ border: 'none', cursor: 'pointer', padding: '0.55rem 1rem' }}
                              onClick={handleRequestEmailCode}
                              disabled={isEmailActionBusy}
                            >
                              {isEmailActionBusy ? 'Sending...' : 'Send Code'}
                            </button>
                            <button
                              type="button"
                              className="cart-btn-clear"
                              onClick={() => setIsEditingEmail(false)}
                            >
                              Cancel
                            </button>
                          </div>
                        ) : (
                          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
                            <span style={{ fontSize: '0.82rem', color: 'var(--text-secondary)' }}>
                              Enter the 6-digit code sent to <strong>{newEmail}</strong>:
                            </span>
                            <div className="profile-inline-input-group">
                              <input
                                type="text"
                                maxLength={6}
                                className="checkout-form-input profile-otp-input"
                                placeholder="000000"
                                value={emailCode}
                                onChange={(e) => setEmailCode(e.target.value)}
                              />
                              <button
                                type="button"
                                className="checkout-step-pill is-active"
                                style={{ border: 'none', cursor: 'pointer', padding: '0.55rem 1rem' }}
                                onClick={handleVerifyEmail}
                                disabled={isEmailActionBusy}
                              >
                                {isEmailActionBusy ? 'Verifying...' : 'Verify & Update'}
                              </button>
                              <button
                                type="button"
                                className="cart-btn-clear"
                                onClick={() => setIsEmailCodeSent(false)}
                              >
                                Back
                              </button>
                            </div>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                </div>

                {/* Phone Verification Card */}
                <div className="checkout-form-group col-span-2">
                  <label className="checkout-form-label">Phone Number</label>
                  <div className="profile-credential-card" style={{ width: '100%', boxSizing: 'border-box' }}>
                    <div className="profile-credential-header">
                      <div className="profile-credential-value">
                        {profile?.phone ? (
                          <>
                            <span>{profile.phone}</span>
                            <span
                              style={{
                                fontSize: '0.72rem',
                                padding: '0.15rem 0.5rem',
                                borderRadius: '9999px',
                                background: 'rgba(34, 197, 94, 0.12)',
                                color: 'var(--color-lime-text, #15803D)',
                                fontWeight: 700,
                              }}
                            >
                              Verified
                            </span>
                          </>
                        ) : (
                          <span style={{ color: 'var(--text-muted)', fontSize: '0.88rem' }}>
                            No phone number added yet
                          </span>
                        )}
                      </div>
                      {!isEditingPhone && (
                        <button
                          type="button"
                          className="address-action-btn"
                          onClick={() => {
                            setIsEditingPhone(true)
                            setNewPhone('')
                            setPhoneOtp('')
                            setIsPhoneOtpSent(false)
                          }}
                        >
                          {profile?.phone ? 'Change Phone' : '+ Add Phone'}
                        </button>
                      )}
                    </div>

                    {isEditingPhone && (
                      <div className="profile-verification-drawer">
                        {!isPhoneOtpSent ? (
                          <div className="profile-inline-input-group">
                            <input
                              type="tel"
                              className="checkout-form-input"
                              placeholder="e.g. +91 98765 43210"
                              value={newPhone}
                              onChange={(e) => setNewPhone(e.target.value)}
                              style={{ flex: 1 }}
                            />
                            <button
                              type="button"
                              className="checkout-step-pill is-active"
                              style={{ border: 'none', cursor: 'pointer', padding: '0.55rem 1rem' }}
                              onClick={handleRequestPhoneOtp}
                              disabled={isPhoneActionBusy}
                            >
                              {isPhoneActionBusy ? 'Sending...' : 'Send OTP'}
                            </button>
                            <button
                              type="button"
                              className="cart-btn-clear"
                              onClick={() => setIsEditingPhone(false)}
                            >
                              Cancel
                            </button>
                          </div>
                        ) : (
                          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
                            <span style={{ fontSize: '0.82rem', color: 'var(--text-secondary)' }}>
                              Enter the 6-digit OTP code sent to <strong>{newPhone}</strong>:
                            </span>
                            <div className="profile-inline-input-group">
                              <input
                                type="text"
                                maxLength={6}
                                className="checkout-form-input profile-otp-input"
                                placeholder="000000"
                                value={phoneOtp}
                                onChange={(e) => setPhoneOtp(e.target.value)}
                              />
                              <button
                                type="button"
                                className="checkout-step-pill is-active"
                                style={{ border: 'none', cursor: 'pointer', padding: '0.55rem 1rem' }}
                                onClick={handleVerifyPhone}
                                disabled={isPhoneActionBusy}
                              >
                                {isPhoneActionBusy ? 'Verifying...' : 'Verify OTP'}
                              </button>
                              <button
                                type="button"
                                className="cart-btn-clear"
                                onClick={() => setIsPhoneOtpSent(false)}
                              >
                                Back
                              </button>
                            </div>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                </div>

                {/* Optional Gender */}
                <div className="checkout-form-group">
                  <label className="checkout-form-label">Gender (Optional)</label>
                  <select
                    className="checkout-form-input"
                    value={gender}
                    onChange={(e) => setGender(e.target.value)}
                  >
                    <option value="">Select Gender</option>
                    <option value="MALE">Male</option>
                    <option value="FEMALE">Female</option>
                    <option value="OTHER">Other</option>
                    <option value="PREFER_NOT_TO_SAY">Prefer not to say</option>
                  </select>
                </div>

                {/* Optional Date of Birth */}
                <div className="checkout-form-group">
                  <label className="checkout-form-label">Date of Birth (Optional)</label>
                  <input
                    type="date"
                    className="checkout-form-input"
                    value={dob}
                    max={new Date().toISOString().split('T')[0]}
                    onChange={(e) => setDob(e.target.value)}
                  />
                </div>

                {/* Submit Row */}
                <div className="checkout-form-group col-span-2" style={{ flexDirection: 'row', gap: '0.75rem', marginTop: '1.25rem' }}>
                  <button
                    type="submit"
                    className="checkout-btn-place-order"
                    style={{ padding: '0.65rem 1.75rem', fontSize: '0.88rem' }}
                    disabled={isSaving}
                  >
                    {isSaving ? 'Saving Changes...' : 'Save Profile Changes'}
                  </button>
                  <button
                    type="button"
                    className="cart-btn-clear"
                    onClick={onClose}
                  >
                    Close
                  </button>
                </div>
              </form>
            </>
          )}
        </div>
      </div>
    </div>
  )
}
