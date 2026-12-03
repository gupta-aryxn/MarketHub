import type { AuthUser } from './auth'

export interface UserProfileResponse extends AuthUser {
  phone?: string | null
  gender?: string | null
  date_of_birth?: string | null
  order_emails_enabled: boolean
  promotional_emails_enabled: boolean
  account_status: string
  has_password: boolean
  has_google_linked: boolean
  created_at?: string | null
}

export interface UserProfileUpdatePayload {
  name?: string
  gender?: string | null
  date_of_birth?: string | null
}

export interface EmailUpdateRequest {
  new_email: string
}

export interface EmailUpdateVerify {
  new_email: string
  code: string
}

export interface PhoneUpdateRequest {
  new_phone: string
}

export interface PhoneUpdateVerify {
  new_phone: string
  code: string
}

export interface ChangePasswordPayload {
  current_password?: string
  new_password: string
}

export interface NotificationPreferences {
  order_emails_enabled: boolean
  promotional_emails_enabled: boolean
}

export interface AccountDeletePrecheck {
  can_delete: boolean
  blockers: string[]
  warnings: string[]
  pending_orders_count: number
  active_returns_count: number
  requires_password: boolean
}

export interface AccountDeletePayload {
  password?: string
  confirmation: string
  code?: string
}
