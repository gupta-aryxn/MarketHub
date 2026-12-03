import React, { useState, useId, useMemo, useEffect } from 'react'
import type {
  InventoryItem,
  InventoryAdjustmentPayload,
  SellerInventoryResponse,
} from '../../types'
import { SellerNotification } from '../notifications/SellerNotification'
import { useAutoDismissNotification } from '../../hooks/useAutoDismissNotification'
import { formatPrice } from '../../../../shared/utils/currency'
import { SellerInventoryForecasting } from './SellerInventoryForecasting'

interface SellerInventoryTabProps {
  inventory: InventoryItem[]
  inventoryMeta: SellerInventoryResponse | null
  isLoading: boolean
  error: string | null
  targetFilter?: 'ALL' | 'LOW_STOCK' | 'OUT_OF_STOCK' | null
  targetSearch?: string | null
  onAdjustStock: (productId: number, payload: InventoryAdjustmentPayload) => Promise<void>
  onInventoryQuery: (page: number, search: string, stockStatus: 'ALL' | 'LOW_STOCK' | 'OUT_OF_STOCK') => Promise<void>
}

export function SellerInventoryTab({
  inventory,
  inventoryMeta,
  isLoading,
  error,
  targetFilter: initialTargetFilter,
  targetSearch: initialTargetSearch,
  onAdjustStock,
  onInventoryQuery,
}: SellerInventoryTabProps) {
  const [subTab, setSubTab] = useState<'stock' | 'forecast'>('stock')
  const [searchTerm, setSearchTerm] = useState(initialTargetSearch || '')
  const [filterMode, setFilterMode] = useState<'ALL' | 'LOW_STOCK' | 'OUT_OF_STOCK'>(initialTargetFilter || 'ALL')
  const [currentPage, setCurrentPage] = useState(1)
  const pageSize = 10
  const [adjustingItem, setAdjustingItem] = useState<InventoryItem | null>(null)
  const { notification, showSuccess, showError, clearNotification } = useAutoDismissNotification(3000)

  // Sync with external target filter navigation during render
  const normalizedTargetFilter = initialTargetFilter || null
  const [prevTargetFilter, setPrevTargetFilter] = useState<'ALL' | 'LOW_STOCK' | 'OUT_OF_STOCK' | null>(normalizedTargetFilter)
  if (normalizedTargetFilter !== prevTargetFilter) {
    setPrevTargetFilter(normalizedTargetFilter)
    setFilterMode(normalizedTargetFilter || 'ALL')
    setCurrentPage(1)
  }

  // Sync with external target search navigation during render
  const normalizedTargetSearch = initialTargetSearch || null
  const [prevTargetSearch, setPrevTargetSearch] = useState<string | null>(normalizedTargetSearch)
  if (normalizedTargetSearch !== prevTargetSearch) {
    setPrevTargetSearch(normalizedTargetSearch)
    setSearchTerm(normalizedTargetSearch || '')
    setCurrentPage(1)
  }

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void onInventoryQuery(currentPage, searchTerm, filterMode)
    }, searchTerm ? 250 : 0)
    return () => window.clearTimeout(timer)
  }, [currentPage, searchTerm, filterMode, onInventoryQuery])

  // Adjustment modal form states
  const [adjustType, setAdjustType] = useState<'ADD' | 'REMOVE'>('ADD')
  const [adjustQty, setAdjustQty] = useState('5')
  const [adjustReason, setAdjustReason] = useState('RESTOCK')
  const [adjustNotes, setAdjustNotes] = useState('')
  const [modalError, setModalError] = useState<string | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)

  // Escape key handler for adjustment modal
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && adjustingItem && !isSubmitting) {
        setAdjustingItem(null)
      }
    }
    if (adjustingItem) {
      window.addEventListener('keydown', handleKeyDown)
    }
    return () => {
      window.removeEventListener('keydown', handleKeyDown)
    }
  }, [adjustingItem, isSubmitting])

  // Accessible unique IDs for form elements
  const qtyInputId = useId()
  const reasonSelectId = useId()
  const notesTextareaId = useId()

  const handleOpenAdjust = (item: InventoryItem) => {
    setAdjustingItem(item)
    setAdjustType('ADD')
    setAdjustQty('5')
    setAdjustReason('RESTOCK')
    setAdjustNotes('')
    setModalError(null)
  }

  const handleAdjustSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!adjustingItem) return
    setModalError(null)

    const parsedQty = parseInt(adjustQty, 10)
    if (isNaN(parsedQty) || parsedQty <= 0) {
      setModalError('Please enter a valid quantity greater than 0.')
      return
    }

    if (adjustingItem.has_variants) {
      setModalError('This product uses variant inventory. Please adjust stock on individual variants via the Products tab.')
      return
    }

    const delta = adjustType === 'ADD' ? parsedQty : -parsedQty
    const calculatedNewStock = adjustingItem.stock_quantity + delta

    if (calculatedNewStock < 0) {
      setModalError(
        `Cannot deduct ${parsedQty} items. Current stock is ${adjustingItem.stock_quantity}. Negative stock is prohibited.`
      )
      return
    }

    setIsSubmitting(true)
    try {
      await onAdjustStock(adjustingItem.id, {
        change_quantity: delta,
        reason: adjustReason,
        notes: adjustNotes.trim() || undefined,
      })
      showSuccess(`Stock adjusted by ${delta > 0 ? `+${delta}` : delta} units for "${adjustingItem.name}".`)
      setAdjustingItem(null)
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Stock adjustment failed.'
      setModalError(msg)
      showError(msg)
    } finally {
      setIsSubmitting(false)
    }
  }

  // Summary counts
  const totalItems = inventoryMeta?.total !== undefined ? inventoryMeta.total : inventory.length
  const lowStockItems = inventoryMeta?.low_stock_total !== undefined ? inventoryMeta.low_stock_total : inventory.filter((i) => i.is_low_stock).length
  const outOfStockItems = inventoryMeta?.out_of_stock_total !== undefined ? inventoryMeta.out_of_stock_total : inventory.filter((i) => i.is_out_of_stock).length

  // Filtered list
  const filteredList = useMemo(() => {
    return inventory.filter((item) => {
      if (filterMode === 'LOW_STOCK' && !item.is_low_stock) return false
      if (filterMode === 'OUT_OF_STOCK' && !item.is_out_of_stock) return false
      if (searchTerm.trim()) {
        const q = searchTerm.toLowerCase()
        const matchName = item.name.toLowerCase().includes(q)
        const matchSku = item.sku.toLowerCase().includes(q)
        if (!matchName && !matchSku) return false
      }
      return true
    })
  }, [inventory, filterMode, searchTerm])

  const totalPages = Math.ceil(totalItems / pageSize) || 1
  const pagedInventory = useMemo(() => {
    return filteredList
  }, [filteredList])

  return (
    <div className="seller-inventory">
      <SellerNotification
        message={notification?.message}
        type={notification?.type}
        onClose={clearNotification}
      />

      {/* Subtab Navigation */}
      <div className="seller-subtab-nav" style={{ marginBottom: '1.25rem' }}>
        <button
          type="button"
          className={`seller-subtab-btn ${subTab === 'stock' ? 'is-active' : ''}`}
          onClick={() => setSubTab('stock')}
        >
          Stock Levels
        </button>
        <button
          type="button"
          className={`seller-subtab-btn ${subTab === 'forecast' ? 'is-active' : ''}`}
          onClick={() => setSubTab('forecast')}
        >
          AI Demand &amp; Stock Forecasting
        </button>
      </div>

      {subTab === 'forecast' ? (
        <SellerInventoryForecasting />
      ) : (
        <div className="seller-card">
          {/* Action / Filter Bar */}
          <div className="seller-filter-bar">
            <div style={{ display: 'flex', gap: '0.75rem', alignItems: 'center', flexWrap: 'wrap' }}>
              <div className="seller-search-box">
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="#8D9088" strokeWidth="2">
                  <circle cx="11" cy="11" r="8" />
                  <path d="m21 21-4.3-4.3" />
                </svg>
                <input
                  type="text"
                  placeholder="Search inventory by title or SKU..."
                  value={searchTerm}
                  onChange={(e) => {
                    setSearchTerm(e.target.value)
                    setCurrentPage(1)
                  }}
                />
              </div>

              <div className="seller-filter-tabs">
                <button
                  type="button"
                  className={`seller-filter-tab ${filterMode === 'ALL' ? 'is-active' : ''}`}
                  onClick={() => {
                    setFilterMode('ALL')
                    setCurrentPage(1)
                  }}
                >
                  All Items ({totalItems})
                </button>
                <button
                  type="button"
                  className={`seller-filter-tab ${filterMode === 'LOW_STOCK' ? 'is-active' : ''}`}
                  onClick={() => {
                    setFilterMode('LOW_STOCK')
                    setCurrentPage(1)
                  }}
                >
                  Low Stock ({lowStockItems})
                </button>
                <button
                  type="button"
                  className={`seller-filter-tab ${filterMode === 'OUT_OF_STOCK' ? 'is-active' : ''}`}
                  onClick={() => {
                    setFilterMode('OUT_OF_STOCK')
                    setCurrentPage(1)
                  }}
                >
                  Out of Stock ({outOfStockItems})
                </button>
              </div>
            </div>
          </div>

          {/* Inventory Table */}
          {isLoading ? (
            <div className="seller-loading-state">
              <div className="seller-spinner" />
              <p>Loading inventory balances...</p>
            </div>
          ) : error ? (
            <div className="seller-empty-state">
              <p style={{ color: 'var(--status-danger-text, #EF4444)' }}>{error}</p>
            </div>
          ) : pagedInventory.length === 0 ? (
            <div className="seller-empty-state">
              <svg width="44" height="44" viewBox="0 0 24 24" fill="none" stroke="#8D9088" strokeWidth="1.5">
                <rect x="2" y="7" width="20" height="14" rx="2" ry="2" />
                <path d="M16 21V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16" />
              </svg>
              <h3>No inventory items found</h3>
              <p>
                {inventory.length === 0
                  ? 'No inventory tracked yet. Add products to begin monitoring stock levels.'
                  : 'No items match your active search and filter criteria.'}
              </p>
            </div>
          ) : (
            <>
              <div className="seller-table-container">
                <table className="seller-table">
                  <thead>
                    <tr>
                      <th>Item &amp; Details</th>
                      <th>SKU</th>
                      <th>Current Stock</th>
                      <th>Unit Price</th>
                      <th>Status</th>
                      <th style={{ textAlign: 'right' }}>Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {pagedInventory.map((item) => (
                      <tr key={item.id}>
                        <td>
                          <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{item.name}</div>
                          <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>
                            Category: {item.category_name || 'Unassigned'}
                            {item.has_variants && ' • Multi-variant'}
                          </div>
                        </td>
                        <td>
                          <span style={{ fontFamily: 'monospace', fontSize: '0.82rem', color: 'var(--text-secondary)' }}>
                            {item.sku || '—'}
                          </span>
                        </td>
                        <td>
                          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                            <span
                              style={{
                                fontSize: '1rem',
                                fontWeight: 800,
                                color: item.stock_quantity === 0
                                  ? 'var(--status-danger-text, #EF4444)'
                                  : item.stock_quantity <= 5
                                  ? 'var(--status-warning-text, #F59E0B)'
                                  : 'var(--text-primary)',
                              }}
                            >
                              {item.stock_quantity}
                            </span>
                            <span style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>units</span>
                          </div>
                        </td>
                        <td>
                          <span style={{ fontWeight: 600 }}>{formatPrice(item.price)}</span>
                        </td>
                        <td>
                          <span
                            className={`status-pill ${item.stock_quantity === 0 ? 'danger' : item.stock_quantity <= 5 ? 'warning' : 'success'}`}
                          >
                            {item.stock_quantity === 0 ? 'Out of Stock' : item.stock_quantity <= 5 ? 'Low Stock' : 'In Stock'}
                          </span>
                        </td>
                        <td style={{ textAlign: 'right' }}>
                          {item.has_variants ? (
                            <span
                              style={{
                                display: 'inline-block',
                                fontSize: '0.75rem',
                                padding: '0.25rem 0.5rem',
                                borderRadius: '4px',
                                background: 'var(--bg-tertiary, #f1f5f9)',
                                color: 'var(--text-muted, #64748b)',
                                fontWeight: 500,
                                border: '1px solid var(--border-subtle, rgba(0, 0, 0, 0.08))'
                              }}
                              title="Product stock is managed at the variant level in Products → Variants"
                            >
                              Managed in Variants
                            </span>
                          ) : (
                            <button
                              type="button"
                              className="seller-btn-secondary seller-btn-sm"
                              onClick={() => handleOpenAdjust(item)}
                            >
                              Adjust Stock
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {/* Pagination */}
              {totalPages > 1 && (
                <div className="seller-pagination">
                  <button
                    type="button"
                    className="seller-btn-secondary seller-btn-sm"
                    onClick={() => setCurrentPage((p) => Math.max(1, p - 1))}
                    disabled={currentPage === 1}
                  >
                    Previous
                  </button>
                  <span className="seller-pagination-info">
                    Page {currentPage} of {totalPages} ({totalItems} items)
                  </span>
                  <button
                    type="button"
                    className="seller-btn-secondary seller-btn-sm"
                    onClick={() => setCurrentPage((p) => Math.min(totalPages, p + 1))}
                    disabled={currentPage === totalPages}
                  >
                    Next
                  </button>
                </div>
              )}
            </>
          )}
        </div>
      )}

      {/* Stock Adjustment Modal */}
      {adjustingItem && (
        <div className="seller-modal-overlay">
          <div className="seller-modal-dialog">
            <div className="seller-modal-header">
              <h3 className="seller-modal-title">Adjust Inventory: {adjustingItem.name}</h3>
              <button
                type="button"
                className="seller-modal-close"
                onClick={() => setAdjustingItem(null)}
                disabled={isSubmitting}
              >
                &times;
              </button>
            </div>

            <form onSubmit={handleAdjustSubmit}>
              <div className="seller-modal-body">
                {modalError && (
                  <div className="seller-form-error" style={{ marginBottom: '1rem' }}>
                    {modalError}
                  </div>
                )}

                <div className="seller-form-group">
                  <span className="seller-form-label">Current Balance</span>
                  <div style={{ fontSize: '1.25rem', fontWeight: 800, color: 'var(--text-primary)' }}>
                    {adjustingItem.stock_quantity} units
                  </div>
                </div>

                <div className="seller-form-group">
                  <span className="seller-form-label">Adjustment Type</span>
                  <div style={{ display: 'flex', gap: '1rem', marginTop: '0.25rem' }}>
                    <label style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', cursor: 'pointer', fontSize: '0.88rem' }}>
                      <input
                        type="radio"
                        name="adjustType"
                        value="ADD"
                        checked={adjustType === 'ADD'}
                        onChange={() => setAdjustType('ADD')}
                      />
                      Add Stock (Restock)
                    </label>
                    <label style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', cursor: 'pointer', fontSize: '0.88rem' }}>
                      <input
                        type="radio"
                        name="adjustType"
                        value="REMOVE"
                        checked={adjustType === 'REMOVE'}
                        onChange={() => setAdjustType('REMOVE')}
                      />
                      Deduct Stock (Damage / Loss)
                    </label>
                  </div>
                </div>

                <div className="seller-form-group">
                  <label htmlFor={qtyInputId} className="seller-form-label">Quantity</label>
                  <input
                    id={qtyInputId}
                    type="number"
                    min="1"
                    className="seller-form-input"
                    value={adjustQty}
                    onChange={(e) => setAdjustQty(e.target.value)}
                    required
                  />
                </div>

                <div className="seller-form-group">
                  <label htmlFor={reasonSelectId} className="seller-form-label">Reason</label>
                  <select
                    id={reasonSelectId}
                    className="seller-form-select"
                    value={adjustReason}
                    onChange={(e) => setAdjustReason(e.target.value)}
                  >
                    <option value="RESTOCK">Supplier Restock</option>
                    <option value="COUNT_CORRECTION">Cycle Count Correction</option>
                    <option value="DAMAGE">Damaged Goods</option>
                    <option value="RETURN">Customer Return Restock</option>
                    <option value="INTERNAL_USE">Internal Use / Promotion</option>
                    <option value="OTHER">Other</option>
                  </select>
                </div>

                <div className="seller-form-group">
                  <label htmlFor={notesTextareaId} className="seller-form-label">Notes (Optional)</label>
                  <textarea
                    id={notesTextareaId}
                    className="seller-form-textarea"
                    rows={2}
                    placeholder="Provide reference (e.g. PO #8928, damaged during transit)..."
                    value={adjustNotes}
                    onChange={(e) => setAdjustNotes(e.target.value)}
                  />
                </div>
              </div>

              <div className="seller-modal-footer">
                <button
                  type="button"
                  className="seller-btn-secondary"
                  onClick={() => setAdjustingItem(null)}
                  disabled={isSubmitting}
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="seller-btn-primary"
                  disabled={isSubmitting}
                >
                  {isSubmitting ? 'Updating...' : 'Save Stock Adjustment'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  )
}
