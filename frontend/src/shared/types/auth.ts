
// Represents an authenticated user profile returned by the backend
export interface AuthUser {
  id: number
  name: string
  email: string
  role?: 'BUYER' | 'SELLER' | 'ADMIN' | string
  profile_picture_url?: string | null
  seller_approval_pending_ack?: boolean
  has_seller_application?: boolean
  seller_application_status?: string
  seller_application_step?: number
}

// Request payload sent when signing up for a new account
export interface UserCreatePayload {
  name: string
  email: string
  password: string
}

// Backend-enforced authentication entry point
export type LoginContext = 'home' | 'seller'

// Request payload sent when logging into an existing account
export interface UserLoginPayload {
  email: string
  password: string
  context?: LoginContext | string
}

// Request payload sent when authenticating with Google Identity Services
export interface GoogleAuthPayload {
  id_token: string
  context?: LoginContext | string
  password?: string
}

// Response payload returned by the backend upon successful login or signup
export interface AuthResponse {
  access_token?: string
  token_type: string
  message: string
  user: AuthUser
}

// Active mode in the authentication modal (switching between Sign In and Sign Up)
export type AuthMode = 'login' | 'signup'

// Flash banner / notification state displayed to the user
export interface ProfileNoticeState {
  type: 'success' | 'error'
  message: string
}
