/** Types for Platform Contact Support and Admin Queries management. */

export type SupportTicketStatus = 'OPEN' | 'IN_PROGRESS' | 'RESOLVED' | 'CLOSED'

export interface SupportQueryPayload {
  name: string
  email: string
  subject: string
  message: string
  user_id?: number | null
  product_id?: number | null
}

export interface SupportQueryReplyItem {
  id: number
  query_id: number
  admin_id?: number | null
  admin_name?: string | null
  sender_id?: number | null
  sender_role?: string
  sender_name?: string | null
  message: string
  email_sent: boolean
  delivery_status: string
  delivery_error?: string | null
  created_at?: string | null
}

export interface SupportQueryItem {
  id: number
  user_id?: number | null
  product_id?: number | null
  seller_id?: number | null
  is_public?: boolean
  name: string
  email: string
  subject: string
  message: string
  status: SupportTicketStatus
  admin_notes?: string | null
  created_at?: string | null
  updated_at?: string | null
  replies?: SupportQueryReplyItem[]
}

export interface SupportQuerySubmitResponse {
  message: string
  query: SupportQueryItem
}

export interface SupportQuerySummary {
  total: number
  open: number
  in_progress: number
  resolved: number
  closed: number
}

export interface AdminSupportQueriesResponse {
  total: number
  queries: SupportQueryItem[]
  summary?: SupportQuerySummary | null
}
