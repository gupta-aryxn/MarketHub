/**
 * MarketHub Indian Rupee (INR / ₹) Currency Utilities
 * Formats numbers according to Indian numbering system (thousands, lakhs, crores) with the ₹ symbol.
 * Example: formatPrice(125000) => "₹1,25,000.00"
 */

export const CURRENCY_SYMBOL = '₹'
export const CURRENCY_CODE = 'INR'
export const CURRENCY_LOCALE = 'en-IN'

export interface FormatPriceOptions {
  showDecimals?: boolean
  showSymbol?: boolean
}

/**
 * Format an amount in Indian Rupees (₹ / INR) using Indian numbering system.
 * e.g. formatPrice(125000) => "₹1,25,000.00"
 * e.g. formatPrice(30, { showDecimals: false }) => "₹30"
 */
export function formatPrice(
  amount: number | string | null | undefined,
  options?: FormatPriceOptions
): string {
  if (amount === null || amount === undefined || amount === '') {
    return options?.showSymbol === false ? '0.00' : '₹0.00'
  }
  const numericAmount = typeof amount === 'number' ? amount : parseFloat(String(amount))
  if (isNaN(numericAmount)) {
    return options?.showSymbol === false ? '0.00' : '₹0.00'
  }

  const fractionDigits = options?.showDecimals === false ? 0 : 2

  if (options?.showSymbol === false) {
    return numericAmount.toLocaleString(CURRENCY_LOCALE, {
      minimumFractionDigits: fractionDigits,
      maximumFractionDigits: fractionDigits,
    })
  }

  return new Intl.NumberFormat(CURRENCY_LOCALE, {
    style: 'currency',
    currency: CURRENCY_CODE,
    minimumFractionDigits: fractionDigits,
    maximumFractionDigits: fractionDigits,
  }).format(numericAmount)
}

/**
 * Alias for formatPrice
 */
export const formatCurrency = formatPrice

/**
 * Format compact currency for KPI pills, graphs, and metric badges.
 * e.g. formatCompactCurrency(1500000) => "₹15.0L"
 * e.g. formatCompactCurrency(12000000) => "₹1.2Cr"
 * e.g. formatCompactCurrency(4500) => "₹4.5k"
 */
export function formatCompactCurrency(amount: number | null | undefined): string {
  if (!amount || amount === 0 || isNaN(amount)) return '₹0'
  const abs = Math.abs(amount)
  const sign = amount < 0 ? '-' : ''

  if (abs >= 10000000) {
    return `${sign}₹${(abs / 10000000).toFixed(1)}Cr`
  }
  if (abs >= 100000) {
    return `${sign}₹${(abs / 100000).toFixed(1)}L`
  }
  if (abs >= 1000) {
    return `${sign}₹${(abs / 1000).toFixed(1)}k`
  }
  return `${sign}₹${Math.round(abs).toLocaleString(CURRENCY_LOCALE)}`
}

