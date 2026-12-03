/**
 * MarketHub Date Formatting Utilities
 * Standardizes all date and datetime displays across the project to DD/MM/YYYY.
 */

/**
 * Format a date string, timestamp, or Date object into DD/MM/YYYY.
 * Examples:
 *   "2026-11-18" -> "18/11/2026"
 *   "2026-05-07T14:30:00Z" -> "07/05/2026"
 *   null / undefined / invalid -> "—"
 */
export function formatDate(value?: string | number | Date | null): string {
  if (!value) return '—'

  if (typeof value === 'string') {
    const trimmed = value.trim()
    if (!trimmed || trimmed === '—') return '—'

    // Fast and timezone-safe parsing for YYYY-MM-DD
    const ymdMatch = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(trimmed)
    if (ymdMatch) {
      const [, y, m, d] = ymdMatch
      return `${d.padStart(2, '0')}/${m.padStart(2, '0')}/${y}`
    }

    // Fast handling if already DD/MM/YYYY
    const dmyMatch = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/.exec(trimmed)
    if (dmyMatch) {
      const [, d, m, y] = dmyMatch
      return `${d.padStart(2, '0')}/${m.padStart(2, '0')}/${y}`
    }
  }

  try {
    const d = value instanceof Date ? value : new Date(value)
    if (Number.isNaN(d.getTime())) return '—'

    const day = String(d.getDate()).padStart(2, '0')
    const month = String(d.getMonth() + 1).padStart(2, '0')
    const year = d.getFullYear()
    return `${day}/${month}/${year}`
  } catch {
    return '—'
  }
}

/**
 * Format a date string or Date object into DD/MM/YYYY with local time (HH:mm).
 * Example:
 *   "2026-11-18T14:30:00Z" -> "18/11/2026, 20:00"
 */
export function formatDateTime(
  value?: string | number | Date | null,
  options?: { includeSeconds?: boolean }
): string {
  if (!value) return '—'

  try {
    const d = value instanceof Date ? value : new Date(value)
    if (Number.isNaN(d.getTime())) return '—'

    const day = String(d.getDate()).padStart(2, '0')
    const month = String(d.getMonth() + 1).padStart(2, '0')
    const year = d.getFullYear()
    const hours = String(d.getHours()).padStart(2, '0')
    const minutes = String(d.getMinutes()).padStart(2, '0')

    const datePart = `${day}/${month}/${year}`
    if (options?.includeSeconds) {
      const seconds = String(d.getSeconds()).padStart(2, '0')
      return `${datePart}, ${hours}:${minutes}:${seconds}`
    }

    return `${datePart}, ${hours}:${minutes}`
  } catch {
    return '—'
  }
}

/**
 * Format a date range into standard DD/MM/YYYY format.
 * Example:
 *   formatDateRange("2026-10-19", "2026-11-18") -> "19/10/2026 – 18/11/2026"
 *   formatDateRange("2026-11-18", "2026-11-18") -> "18/11/2026 (Single day)"
 */
export function formatDateRange(startStr?: string | null, endStr?: string | null): string {
  if (!startStr && !endStr) return '—'
  if (startStr && !endStr) return formatDate(startStr)
  if (!startStr && endStr) return formatDate(endStr)
  if (startStr === endStr) return `${formatDate(startStr)} (Single day)`
  return `${formatDate(startStr)} – ${formatDate(endStr)}`
}
