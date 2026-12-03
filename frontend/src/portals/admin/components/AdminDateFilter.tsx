import { useMemo, useState } from 'react'
import { formatDateRange } from '../../../shared/utils/date'

export interface AdminDateFilterProps {
  startDate: string
  endDate: string
  onDateRangeChange: (start: string, end: string) => void
  isLoading?: boolean
  title?: string
  subtitle?: string
  allowAll?: boolean
  compact?: boolean
  className?: string
}

function isValidDateString(str?: string | null): boolean {
  if (!str || typeof str !== 'string') return false
  if (!/^\d{4}-\d{2}-\d{2}$/.test(str)) return false
  const [y, m, d] = str.split('-').map(Number)
  if (y < 2000 || y > 2100 || m < 1 || m > 12 || d < 1 || d > 31) return false
  const date = new Date(y, m - 1, d)
  return date.getFullYear() === y && date.getMonth() === m - 1 && date.getDate() === d
}

function toLocalDateString(d: Date): string {
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}

function detectPreset(start: string, end: string, allowAll: boolean): string {
  if (allowAll && !start && !end) return 'all'
  if (!start && !end) return '30d'

  const today = toLocalDateString(new Date())
  if (start === end) {
    return start === today ? 'today' : 'single'
  }

  const todayDate = new Date()
  const d7 = new Date(todayDate)
  d7.setDate(d7.getDate() - 6)
  if (start === toLocalDateString(d7) && end === today) return '7d'

  const d30 = new Date(todayDate)
  d30.setDate(d30.getDate() - 29)
  if (start === toLocalDateString(d30) && end === today) return '30d'

  const d90 = new Date(todayDate)
  d90.setDate(d90.getDate() - 89)
  if (start === toLocalDateString(d90) && end === today) return '90d'

  const dYear = new Date(todayDate.getFullYear(), 0, 1)
  if (start === toLocalDateString(dYear) && end === today) return 'year'

  return 'custom'
}

export const AdminDateFilter = ({
  startDate,
  endDate,
  onDateRangeChange,
  isLoading = false,
  title,
  subtitle,
  allowAll = false,
  compact = false,
  className = '',
}: AdminDateFilterProps) => {
  const [prevProps, setPrevProps] = useState({ startDate, endDate, allowAll })
  const [rangePreset, setRangePreset] = useState<string>(() => detectPreset(startDate, endDate, allowAll))
  const [customStart, setCustomStart] = useState<string>(startDate)
  const [customEnd, setCustomEnd] = useState<string>(endDate)
  const [singleDate, setSingleDate] = useState<string>(
    startDate === endDate && startDate ? startDate : toLocalDateString(new Date())
  )

  if (prevProps.startDate !== startDate || prevProps.endDate !== endDate || prevProps.allowAll !== allowAll) {
    setPrevProps({ startDate, endDate, allowAll })
    const detected = detectPreset(startDate, endDate, allowAll)
    setRangePreset(detected)
    setCustomStart(startDate)
    setCustomEnd(endDate)
    if (startDate && startDate === endDate) {
      setSingleDate(startDate)
    }
  }

  const handlePresetChange = (preset: string) => {
    setRangePreset(preset)

    if (preset === 'all') {
      setCustomStart('')
      setCustomEnd('')
      if (startDate !== '' || endDate !== '') {
        onDateRangeChange('', '')
      }
      return
    }

    const today = new Date()
    const endStr = toLocalDateString(today)
    let startStr = endStr

    if (preset === 'today') {
      startStr = endStr
    } else if (preset === '7d') {
      const s = new Date(today)
      s.setDate(s.getDate() - 6)
      startStr = toLocalDateString(s)
    } else if (preset === '30d') {
      const s = new Date(today)
      s.setDate(s.getDate() - 29)
      startStr = toLocalDateString(s)
    } else if (preset === '90d') {
      const s = new Date(today)
      s.setDate(s.getDate() - 89)
      startStr = toLocalDateString(s)
    } else if (preset === 'year') {
      const s = new Date(today.getFullYear(), 0, 1)
      startStr = toLocalDateString(s)
    } else if (preset === 'single') {
      const selected = isValidDateString(singleDate) ? singleDate : endStr
      setSingleDate(selected)
      setCustomStart(selected)
      setCustomEnd(selected)
      if (startDate !== selected || endDate !== selected) {
        onDateRangeChange(selected, selected)
      }
      return
    } else if (preset === 'custom') {
      const initStart = customStart || startDate || ''
      const initEnd = customEnd || endDate || ''
      setCustomStart(initStart)
      setCustomEnd(initEnd)
      if (isValidDateString(initStart) && isValidDateString(initEnd) && initStart <= initEnd) {
        if (startDate !== initStart || endDate !== initEnd) {
          onDateRangeChange(initStart, initEnd)
        }
      }
      return
    }

    setCustomStart(startStr)
    setCustomEnd(endStr)
    if (startDate !== startStr || endDate !== endStr) {
      onDateRangeChange(startStr, endStr)
    }
  }

  const handleSingleDateChange = (val: string) => {
    setSingleDate(val)
    if (isValidDateString(val)) {
      setCustomStart(val)
      setCustomEnd(val)
      if (startDate !== val || endDate !== val) {
        onDateRangeChange(val, val)
      }
    }
  }

  const handleCustomStartChange = (val: string) => {
    setCustomStart(val)
    if (isValidDateString(val) && isValidDateString(customEnd) && val <= customEnd) {
      if (startDate !== val || endDate !== customEnd) {
        onDateRangeChange(val, customEnd)
      }
    }
  }

  const handleCustomEndChange = (val: string) => {
    setCustomEnd(val)
    if (isValidDateString(customStart) && isValidDateString(val) && customStart <= val) {
      if (startDate !== customStart || endDate !== val) {
        onDateRangeChange(customStart, val)
      }
    }
  }

  const formattedPeriod = useMemo(() => {
    if (!startDate && !endDate) return 'All Time'
    return formatDateRange(startDate, endDate)
  }, [startDate, endDate])

  const containerClass = compact
    ? `admin-date-filter-compact ${className}`.trim()
    : `admin-card admin-overview-date-filter ${className}`.trim()

  return (
    <div className={containerClass}>
      {!compact && (
        <div style={{ textAlign: 'left' }}>
          {title && (
            <h2
              className="admin-card-title"
              style={{ fontSize: '0.95rem', fontWeight: 700, letterSpacing: '-0.01em', margin: '0 0 0.25rem 0' }}
            >
              {title}
            </h2>
          )}
          <p
            className="admin-card-subtitle"
            style={{ fontSize: '0.78rem', color: 'var(--admin-text-muted, #64748B)', margin: 0 }}
          >
            {subtitle || (
              <>
                Reporting period: <strong>{formattedPeriod}</strong>
              </>
            )}
          </p>
        </div>
      )}

      <div className="admin-overview-date-controls">
        {isLoading && (
          <div className="admin-date-updating-pill" aria-live="polite">
            <span className="admin-spinner-inline" />
            <span>Updating...</span>
          </div>
        )}

        <label style={{ display: 'inline-flex', alignItems: 'center' }}>
          <span className="admin-seller-visually-hidden">Date filter preset</span>
          <select
            className="admin-search-input"
            value={rangePreset}
            onChange={(event) => handlePresetChange(event.target.value)}
            aria-label="Date filter preset"
          >
            {allowAll && <option value="all">All Time</option>}
            <option value="today">Today</option>
            <option value="7d">Last 7 days</option>
            <option value="30d">Last 30 days</option>
            <option value="90d">Last 90 days</option>
            <option value="year">This year</option>
            <option value="single">Specific date</option>
            <option value="custom">Custom range</option>
          </select>
        </label>

        {rangePreset === 'single' && (
          <div className="admin-custom-date-row">
            <label className="admin-date-input-group">
              <span className="admin-date-input-label">Date:</span>
              <input
                type="date"
                className="admin-search-input admin-date-input"
                value={singleDate}
                onChange={(event) => handleSingleDateChange(event.target.value)}
                aria-label="Specific date"
              />
            </label>
          </div>
        )}

        {rangePreset === 'custom' && (
          <div className="admin-custom-date-row">
            <label className="admin-date-input-group">
              <span className="admin-date-input-label">From:</span>
              <input
                type="date"
                className="admin-search-input admin-date-input"
                value={customStart}
                max={customEnd || undefined}
                onChange={(event) => handleCustomStartChange(event.target.value)}
                aria-label="Start date"
              />
            </label>
            <label className="admin-date-input-group">
              <span className="admin-date-input-label">To:</span>
              <input
                type="date"
                className="admin-search-input admin-date-input"
                value={customEnd}
                min={customStart || undefined}
                onChange={(event) => handleCustomEndChange(event.target.value)}
                aria-label="End date"
              />
            </label>
          </div>
        )}
      </div>
    </div>
  )
}
