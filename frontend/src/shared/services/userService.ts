/** Client-side User Profile and Account Management Service. */

import { USER_ENDPOINTS } from '../constants/auth'
import { getToken, handleSessionExpired } from './authService'
import type {
  UserProfileResponse,
  UserProfileUpdatePayload,
  EmailUpdateRequest,
  EmailUpdateVerify,
  PhoneUpdateRequest,
  PhoneUpdateVerify,
  ChangePasswordPayload,
  NotificationPreferences,
  AccountDeletePrecheck,
  AccountDeletePayload,
} from '../types/user'

async function authFetch<T>(url: string, options: RequestInit = {}): Promise<T> {
  const token = getToken()
  const headers: Record<string, string> = {
    ...((options.headers as Record<string, string>) || {}),
  }
  if (!(options.body instanceof FormData)) {
    headers['Content-Type'] = 'application/json'
  }
  if (token) {
    headers['Authorization'] = `Bearer ${token}`
  }

  let res: Response
  try {
    res = await fetch(url, { ...options, headers })
  } catch {
    throw new Error('Could not connect to the server. Please check your network connection.')
  }

  if (res.status === 401 && token) {
    handleSessionExpired()
  }

  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}))
    const detail = errorData.detail || errorData.message || `Request failed (${res.status})`
    if (typeof detail === 'string') {
      throw new Error(detail)
    }
    if (Array.isArray(detail)) {
      throw new Error(detail.map((d: { msg?: string }) => d.msg || 'Invalid field').join(', '))
    }
    throw new Error(JSON.stringify(detail))
  }

  return res.json()
}

/** Fetch user profile details. */
export async function getProfile(): Promise<UserProfileResponse> {
  return authFetch<UserProfileResponse>(USER_ENDPOINTS.PROFILE)
}

/** Update personal profile information. */
export async function updateProfile(payload: UserProfileUpdatePayload): Promise<UserProfileResponse> {
  return authFetch<UserProfileResponse>(USER_ENDPOINTS.PROFILE, {
    method: 'PUT',
    body: JSON.stringify(payload),
  })
}

/** Upload profile avatar picture. */
export async function uploadProfilePicture(file: File): Promise<{ message: string; profile_picture_url: string }> {
  const formData = new FormData()
  formData.append('file', file)
  return authFetch<{ message: string; profile_picture_url: string }>(USER_ENDPOINTS.PICTURE, {
    method: 'POST',
    body: formData,
  })
}

/** Remove current avatar picture. */
export async function removeProfilePicture(): Promise<{ message: string }> {
  return authFetch<{ message: string }>(USER_ENDPOINTS.PICTURE, {
    method: 'DELETE',
  })
}

/** Request verification code to update email address. */
export async function requestEmailUpdate(newEmail: string): Promise<{ message: string }> {
  const payload: EmailUpdateRequest = { new_email: newEmail }
  return authFetch<{ message: string }>(USER_ENDPOINTS.EMAIL_REQUEST, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

/** Verify code and finalize email update. */
export async function verifyEmailUpdate(newEmail: string, code: string): Promise<UserProfileResponse> {
  const payload: EmailUpdateVerify = { new_email: newEmail, code }
  return authFetch<UserProfileResponse>(USER_ENDPOINTS.EMAIL_VERIFY, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

/** Request OTP to update phone number. */
export async function requestPhoneUpdate(newPhone: string): Promise<{ message: string }> {
  const payload: PhoneUpdateRequest = { new_phone: newPhone }
  return authFetch<{ message: string }>(USER_ENDPOINTS.PHONE_REQUEST, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

/** Verify OTP and finalize phone update. */
export async function verifyPhoneUpdate(newPhone: string, code: string): Promise<UserProfileResponse> {
  const payload: PhoneUpdateVerify = { new_phone: newPhone, code }
  return authFetch<UserProfileResponse>(USER_ENDPOINTS.PHONE_VERIFY, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

/** Change account password with current password verification. */
export async function changePassword(payload: ChangePasswordPayload): Promise<{ message: string }> {
  return authFetch<{ message: string }>(USER_ENDPOINTS.CHANGE_PASSWORD, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

/** Log out of all active devices and sessions. */
export async function logoutAllDevices(): Promise<{ message: string }> {
  return authFetch<{ message: string }>(USER_ENDPOINTS.LOGOUT_ALL, {
    method: 'POST',
  })
}

/** Fetch notification preferences. */
export async function getNotificationPreferences(): Promise<NotificationPreferences> {
  return authFetch<NotificationPreferences>(USER_ENDPOINTS.PREFERENCES)
}

/** Update notification preferences. */
export async function updateNotificationPreferences(payload: NotificationPreferences): Promise<NotificationPreferences> {
  return authFetch<NotificationPreferences>(USER_ENDPOINTS.PREFERENCES, {
    method: 'PUT',
    body: JSON.stringify(payload),
  })
}

/** Pre-check account deletion eligibility and blockers. */
export async function precheckDeleteAccount(): Promise<AccountDeletePrecheck> {
  return authFetch<AccountDeletePrecheck>(USER_ENDPOINTS.DELETE_PRECHECK)
}

/** Safely deactivate and anonymize account. */
export async function deleteAccount(payload: AccountDeletePayload): Promise<{ message: string }> {
  return authFetch<{ message: string }>(USER_ENDPOINTS.DELETE_ACCOUNT, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export const userService = {
  getProfile,
  updateProfile,
  uploadProfilePicture,
  removeProfilePicture,
  requestEmailUpdate,
  verifyEmailUpdate,
  requestPhoneUpdate,
  verifyPhoneUpdate,
  changePassword,
  logoutAllDevices,
  getNotificationPreferences,
  updateNotificationPreferences,
  precheckDeleteAccount,
  deleteAccount,
}
