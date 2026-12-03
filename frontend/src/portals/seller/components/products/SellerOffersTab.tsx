import { useState, useEffect, useCallback } from 'react'
import type {
  SellerOfferItem,
  SellerOfferCreatePayload,
  SellerOfferUpdatePayload,
  SellerProduct,
  SellerProductVariant,
} from '../../types'
import {
  getSellerOffers,
  createSellerOffer,
  updateSellerOffer,
  publishSellerOffer,
  pauseSellerOffer,
  resumeSellerOffer,
  endSellerOffer,
  deleteSellerOffer,
  getSellerProducts,
  getSellerProductVariants,
} from '../../services/sellerService'

export function SellerOffersTab() {
  const [offers, setOffers] = useState<SellerOfferItem[]>([])
  const [isLoading, setIsLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [statusFilter, setStatusFilter] = useState<string>('ALL')
  const [searchTerm, setSearchTerm] = useState<string>('')

  // Create / Edit Modal State
  const [isModalOpen, setIsModalOpen] = useState(false)
  const [editingOffer, setEditingOffer] = useState<SellerOfferItem | null>(null)
  const [myProducts, setMyProducts] = useState<SellerProduct[]>([])
  const [selectedProductId, setSelectedProductId] = useState<number | ''>('')
  const [availableVariants, setAvailableVariants] = useState<SellerProductVariant[]>([])
  const [selectedVariantId, setSelectedVariantId] = useState<number | ''>('')
  const [offerTitle, setOfferTitle] = useState('')
  const [discountType, setDiscountType] = useState<'FIXED_PRICE' | 'PERCENTAGE'>('FIXED_PRICE')
  const [offerPrice, setOfferPrice] = useState<string>('')
  const [discountPercent, setDiscountPercent] = useState<string>('')
  const [startDate, setStartDate] = useState<string>('')
  const [endDate, setEndDate] = useState<string>('')
  const [modalError, setModalError] = useState<string | null>(null)
  const [isSaving, setIsSaving] = useState(false)

  const loadOffers = useCallback(async () => {
    try {
      setIsLoading(true)
      setError(null)
      const res = await getSellerOffers(statusFilter === 'ALL' ? undefined : statusFilter, undefined, searchTerm)
      setOffers(res.items || [])
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Failed to load offers.')
    } finally {
      setIsLoading(false)
    }
  }, [statusFilter, searchTerm])

  useEffect(() => {
    let active = true
    getSellerOffers(statusFilter === 'ALL' ? undefined : statusFilter, undefined, searchTerm)
      .then((res) => {
        if (active) {
          setOffers(res.items || [])
          setIsLoading(false)
          setError(null)
        }
      })
      .catch((err: unknown) => {
        if (active) {
          setError(err instanceof Error ? err.message : 'Failed to load offers.')
          setIsLoading(false)
        }
      })
    return () => {
      active = false
    }
  }, [statusFilter, searchTerm])

  // Helper to load all active merchant products respecting the backend pageSize limit (le=10)
  const loadActiveProducts = async (): Promise<SellerProduct[]> => {
    let all: SellerProduct[] = []
    let offset = 0
    const pageSize = 10
    while (true) {
      const pRes = await getSellerProducts(undefined, true, undefined, pageSize, offset)
      const batch = pRes.products || []
      all = [...all, ...batch]
      offset += pageSize
      if (batch.length < pageSize || all.length >= (pRes.total || 0)) {
        break
      }
    }
    return all
  }

  // Load seller products when modal opens
  const openCreateModal = async () => {
    setEditingOffer(null)
    setSelectedProductId('')
    setSelectedVariantId('')
    setOfferTitle('')
    setDiscountType('FIXED_PRICE')
    setOfferPrice('')
    setDiscountPercent('')
    setModalError(null)

    // Default dates: starts now, ends in 7 days
    const now = new Date()
    const inAWeek = new Date(now.getTime() + 7 * 24 * 60 * 60 * 1000)
    setStartDate(now.toISOString().slice(0, 16))
    setEndDate(inAWeek.toISOString().slice(0, 16))

    setIsModalOpen(true)
    try {
      const prods = await loadActiveProducts()
      setMyProducts(prods)
    } catch (err: unknown) {
      setModalError(err instanceof Error ? err.message : 'Failed to load merchant catalog products.')
    }
  }

  const openEditModal = async (off: SellerOfferItem) => {
    setEditingOffer(off)
    setSelectedProductId(off.product_id)
    setSelectedVariantId(off.variant_id || '')
    setOfferTitle(off.title || '')
    const isPct = off.discount_type === 'PERCENTAGE'
    setDiscountType(isPct ? 'PERCENTAGE' : 'FIXED_PRICE')
    setOfferPrice(String(off.offer_price))
    const computedPct =
      off.discount_value && off.discount_value > 0
        ? off.discount_value
        : off.original_price > 0
          ? Math.round(((off.original_price - off.offer_price) / off.original_price) * 10000) / 100
          : 0
    setDiscountPercent(isPct && computedPct > 0 ? String(computedPct) : '')
    setStartDate(new Date(off.start_date).toISOString().slice(0, 16))
    setEndDate(new Date(off.end_date).toISOString().slice(0, 16))
    setModalError(null)
    setIsModalOpen(true)

    try {
      const prods = await loadActiveProducts()
      setMyProducts(prods)
      if (off.product_id) {
        const vRes = await getSellerProductVariants(off.product_id)
        setAvailableVariants(vRes || [])
      }
    } catch (err: unknown) {
      setModalError(err instanceof Error ? err.message : 'Failed to load product details.')
    }
  }

  // Load variants when product selection changes
  const handleProductChange = async (pId: number) => {
    setSelectedProductId(pId)
    setSelectedVariantId('')
    setAvailableVariants([])
    try {
      const vRes = await getSellerProductVariants(pId)
      const variantsList = vRes || []
      setAvailableVariants(variantsList)
      // When product has variants and "All Variants" is selected, default to PERCENTAGE
      if (variantsList.length > 0 && !editingOffer) {
        setDiscountType('PERCENTAGE')
      }
    } catch {
      // variants may not exist
    }
  }

  // Base price for calculation
  const selectedProduct = myProducts.find((p) => p.id === Number(selectedProductId))
  const selectedVariant = availableVariants.find((v) => v.id === Number(selectedVariantId))
  const currentBasePrice = selectedVariant
    ? selectedVariant.price
    : availableVariants.length === 1
      ? availableVariants[0].price
      : selectedProduct
        ? selectedProduct.price
        : null

  const handleSaveOffer = async (publish: boolean) => {
    setModalError(null)

    if (!selectedProductId) {
      setModalError('Please select a product.')
      return
    }

    let priceNum = parseFloat(offerPrice)
    if (discountType === 'PERCENTAGE') {
      const pctNum = parseFloat(discountPercent)
      if (isNaN(pctNum) || pctNum <= 0 || pctNum >= 100) {
        setModalError('Please enter a valid discount percentage between 1 and 99.')
        return
      }
      if (currentBasePrice === null || currentBasePrice <= 0) {
        setModalError('Base price is required to calculate percentage discount.')
        return
      }
      priceNum = Number((currentBasePrice * (1 - pctNum / 100)).toFixed(2))
    } else {
      if (isNaN(priceNum) || priceNum <= 0) {
        setModalError('Please enter a valid offer price greater than zero.')
        return
      }
    }

    if (currentBasePrice !== null && priceNum >= currentBasePrice) {
      setModalError(`Offer price (₹${priceNum}) must be strictly lower than base price (₹${currentBasePrice}).`)
      return
    }

    if (!startDate || !endDate) {
      setModalError('Please specify start and end dates.')
      return
    }

    const startDt = new Date(startDate)
    const endDt = new Date(endDate)
    if (startDt >= endDt) {
      setModalError('Start date must be before end date.')
      return
    }
    if (endDt <= new Date()) {
      setModalError('End date must be in the future.')
      return
    }

    try {
      setIsSaving(true)
      if (editingOffer) {
        const payload: SellerOfferUpdatePayload = {
          title: offerTitle.trim() || undefined,
          discount_type: discountType,
          discount_value: discountType === 'PERCENTAGE' ? parseFloat(discountPercent) : undefined,
          offer_price: priceNum,
          start_date: new Date(startDate).toISOString(),
          end_date: new Date(endDate).toISOString(),
          publish,
          submit_for_approval: publish,
        }
        await updateSellerOffer(editingOffer.id, payload)
      } else {
        const payload: SellerOfferCreatePayload = {
          product_id: Number(selectedProductId),
          variant_id: selectedVariantId ? Number(selectedVariantId) : null,
          title: offerTitle.trim() || undefined,
          discount_type: discountType,
          discount_value: discountType === 'PERCENTAGE' ? parseFloat(discountPercent) : undefined,
          offer_price: priceNum,
          start_date: new Date(startDate).toISOString(),
          end_date: new Date(endDate).toISOString(),
          publish,
          submit_for_approval: publish,
        }
        await createSellerOffer(payload)
      }
      setIsModalOpen(false)
      void loadOffers()
    } catch (err: unknown) {
      setModalError(err instanceof Error ? err.message : 'Failed to save offer.')
    } finally {
      setIsSaving(false)
    }
  }

  const handlePublishOffer = async (id: number) => {
    try {
      await publishSellerOffer(id)
      void loadOffers()
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : 'Failed to publish deal.')
    }
  }

  const handlePause = async (id: number) => {
    try {
      await pauseSellerOffer(id)
      void loadOffers()
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : 'Failed to pause offer.')
    }
  }

  const handleResume = async (id: number) => {
    try {
      await resumeSellerOffer(id)
      void loadOffers()
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : 'Failed to resume offer.')
    }
  }

  const handleEnd = async (id: number) => {
    if (!window.confirm('End this deal permanently? Ended deals cannot be resumed.')) return
    try {
      await endSellerOffer(id)
      void loadOffers()
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : 'Failed to end offer.')
    }
  }

  const handleDelete = async (id: number) => {
    if (!window.confirm('Are you sure you want to delete this offer?')) return
    try {
      await deleteSellerOffer(id)
      void loadOffers()
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : 'Failed to delete offer.')
    }
  }

  const getStatusBadgeClass = (status: string) => {
    switch (status) {
      case 'ACTIVE':
        return 'seller-badge-active'
      case 'SCHEDULED':
      case 'APPROVED':
        return 'seller-badge-approved'
      case 'PENDING':
        return 'seller-badge-pending'
      case 'DRAFT':
        return 'seller-badge-draft'
      case 'PAUSED':
        return 'seller-badge-paused'
      case 'ENDED':
        return 'seller-badge-rejected'
      case 'REJECTED':
        return 'seller-badge-rejected'
      case 'EXPIRED':
        return 'seller-badge-expired'
      default:
        return 'seller-badge-neutral'
    }
  }

  return (
    <div className="seller-tab-content">
      <div className="seller-tab-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: '1rem' }}>
        <div>
          <h2 className="seller-tab-title">Promotional Offers &amp; Deals</h2>
          <p className="seller-tab-subtitle">
            Create and publish promotional discount deals on your merchandise. Published deals automatically appear on the storefront homepage and Deals catalog without requiring Administrator approval.
          </p>
        </div>
        <button
          type="button"
          className="seller-btn-primary"
          onClick={openCreateModal}
          style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', padding: '0.65rem 1.25rem', borderRadius: '8px' }}
        >
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <line x1="12" y1="5" x2="12" y2="19" />
            <line x1="5" y1="12" x2="19" y2="12" />
          </svg>
          <span>Create New Offer</span>
        </button>
      </div>

      {/* Filter and Search Bar */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.75rem', margin: '1.25rem 0' }}>
        <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
          {['ALL', 'ACTIVE', 'SCHEDULED', 'PAUSED', 'ENDED', 'EXPIRED', 'DRAFT'].map((st) => (
            <button
              key={st}
              type="button"
              className={`seller-filter-btn ${statusFilter === st ? 'is-active' : ''}`}
              onClick={() => setStatusFilter(st)}
              style={{
                padding: '0.4rem 0.85rem',
                fontSize: '0.82rem',
                borderRadius: '20px',
                border: '1px solid var(--border-color, #E2E8F0)',
                background: statusFilter === st ? 'var(--text-primary, #1A202C)' : 'transparent',
                color: statusFilter === st ? '#FFF' : 'inherit',
                cursor: 'pointer',
              }}
            >
              {st}
            </button>
          ))}
        </div>

        <div style={{ position: 'relative', minWidth: '240px' }}>
          <input
            type="text"
            className="seller-search-input"
            placeholder="Search offers or products..."
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            style={{ width: '100%', padding: '0.45rem 0.75rem', borderRadius: '6px', border: '1px solid var(--border-color, #E2E8F0)' }}
          />
        </div>
      </div>

      {error && (
        <div style={{ padding: '1rem', background: '#FFF5F5', border: '1px solid #FEB2B2', color: '#C53030', borderRadius: '8px', marginBottom: '1rem' }}>
          {error}
        </div>
      )}

      {/* Offers Table */}
      {isLoading ? (
        <div style={{ padding: '3rem', textAlign: 'center', color: 'var(--seller-text-muted, #718096)' }}>Loading merchant offers...</div>
      ) : offers.length === 0 ? (
        <div style={{ padding: '3rem', textAlign: 'center', background: 'var(--seller-surface-bg, #FFFFFF)', border: '1px dashed var(--seller-border-subtle, #CBD5E0)', borderRadius: '12px', color: 'var(--seller-text-muted, #718096)' }}>
          <p style={{ fontSize: '1rem', fontWeight: 500, marginBottom: '0.5rem' }}>No offers found.</p>
          <p style={{ fontSize: '0.85rem' }}>Click &quot;Create New Offer&quot; above to launch a promotion on your merchandise.</p>
        </div>
      ) : (
        <div className="seller-table-container" style={{ background: 'var(--seller-surface-bg, #FFFFFF)', borderRadius: '12px', border: '1px solid var(--seller-border-subtle, #E2E8F0)', overflow: 'hidden' }}>
          <table className="seller-table" style={{ width: '100%', borderCollapse: 'collapse', textAlign: 'left', fontSize: '0.88rem' }}>
            <thead>
              <tr style={{ background: 'var(--bg-secondary, #F7FAFC)', borderBottom: '1px solid var(--seller-border-subtle, #E2E8F0)' }}>
                <th style={{ padding: '0.75rem 1rem' }}>Product / Variant</th>
                <th style={{ padding: '0.75rem 1rem' }}>Offer Title</th>
                <th style={{ padding: '0.75rem 1rem' }}>Pricing</th>
                <th style={{ padding: '0.75rem 1rem' }}>Validity Period</th>
                <th style={{ padding: '0.75rem 1rem' }}>Status</th>
                <th style={{ padding: '0.75rem 1rem', textAlign: 'right' }}>Actions</th>
              </tr>
            </thead>
            <tbody>
              {offers.map((off) => (
                <tr key={off.id} style={{ borderBottom: '1px solid var(--seller-border-subtle, #E2E8F0)' }}>
                  <td style={{ padding: '0.75rem 1rem' }}>
                    <div style={{ fontWeight: 600 }}>{off.product_name}</div>
                    {off.variant_title && (
                      <div style={{ fontSize: '0.78rem', color: 'var(--seller-text-secondary, #4A5568)', marginTop: '2px' }}>
                        Variant: <span style={{ fontWeight: 500 }}>{off.variant_title}</span>
                      </div>
                    )}
                    <div style={{ fontSize: '0.74rem', color: '#A0AEC0' }}>ID #{off.id}</div>
                  </td>
                  <td style={{ padding: '0.75rem 1rem' }}>
                    {off.title ? (
                      <span style={{ fontWeight: 500 }}>{off.title}</span>
                    ) : (
                      <span style={{ color: '#A0AEC0', fontStyle: 'italic' }}>Standard Discount</span>
                    )}
                  </td>
                  <td style={{ padding: '0.75rem 1rem' }}>
                    <div style={{ display: 'flex', alignItems: 'baseline', gap: '0.5rem' }}>
                      <span style={{ fontSize: '1rem', fontWeight: 700, color: '#2B6CB0' }}>₹{off.offer_price.toFixed(2)}</span>
                      <span style={{ textDecoration: 'line-through', color: '#A0AEC0', fontSize: '0.82rem' }}>
                        ₹{off.original_price.toFixed(2)}
                      </span>
                    </div>
                    <span style={{ display: 'inline-block', marginTop: '2px', padding: '1px 6px', fontSize: '0.72rem', background: '#EBF8FF', color: '#2B6CB0', borderRadius: '4px', fontWeight: 600 }}>
                      {off.discount_percentage}% OFF
                    </span>
                  </td>
                  <td style={{ padding: '0.75rem 1rem', fontSize: '0.8rem', color: '#4A5568' }}>
                    <div>From: {new Date(off.start_date).toLocaleDateString()} {new Date(off.start_date).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</div>
                    <div>Until: {new Date(off.end_date).toLocaleDateString()} {new Date(off.end_date).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</div>
                  </td>
                  <td style={{ padding: '0.75rem 1rem' }}>
                    <span className={`seller-status-badge ${getStatusBadgeClass(off.status)}`} style={{ padding: '3px 8px', borderRadius: '12px', fontSize: '0.75rem', fontWeight: 600 }}>
                      {off.status === 'ENDED' ? 'ENDED' : off.status}
                    </span>
                    {off.status === 'PAUSED' && off.paused_by_admin && (
                      <div style={{ marginTop: '2px', fontSize: '0.72rem', color: '#DD6B20', fontWeight: 600 }}>
                        (Admin Hold)
                      </div>
                    )}
                    {off.status === 'REJECTED' && off.rejection_reason && (
                      <div style={{ marginTop: '4px', fontSize: '0.74rem', color: '#E53E3E', maxWidth: '200px' }}>
                        Reason: {off.rejection_reason}
                      </div>
                    )}
                    {off.status === 'PAUSED' && off.admin_action_reason && (
                      <div style={{ marginTop: '4px', fontSize: '0.74rem', color: '#DD6B20', maxWidth: '220px' }}>
                        Admin Note: {off.admin_action_reason}
                      </div>
                    )}
                    {off.status === 'ENDED' && (
                      <div style={{ marginTop: '4px', fontSize: '0.74rem', color: '#C53030', maxWidth: '220px' }}>
                        {off.admin_action_reason ? `Terminated by Admin: ${off.admin_action_reason}` : 'Deal Ended'}
                      </div>
                    )}
                  </td>
                  <td style={{ padding: '0.75rem 1rem', textAlign: 'right' }}>
                    <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.4rem', flexWrap: 'wrap' }}>
                      {(off.status === 'DRAFT' || off.status === 'REJECTED') && (
                        <button
                          type="button"
                          className="seller-btn-secondary"
                          onClick={() => handlePublishOffer(off.id)}
                          style={{ padding: '0.3rem 0.6rem', fontSize: '0.78rem', borderRadius: '4px' }}
                        >
                          Publish Deal
                        </button>
                      )}
                      {(off.status === 'ACTIVE' || off.status === 'SCHEDULED' || off.status === 'APPROVED') && (
                        <button
                          type="button"
                          className="seller-btn-secondary"
                          onClick={() => handlePause(off.id)}
                          style={{ padding: '0.3rem 0.6rem', fontSize: '0.78rem', borderRadius: '4px' }}
                        >
                          Pause
                        </button>
                      )}
                      {off.status === 'PAUSED' && (
                        <button
                          type="button"
                          className="seller-btn-secondary"
                          onClick={() => handleResume(off.id)}
                          disabled={off.paused_by_admin}
                          title={
                            off.paused_by_admin
                              ? `Paused by administrator (${off.admin_action_reason || 'Administrative hold'}). Only an administrator can resume this deal.`
                              : undefined
                          }
                          style={{
                            padding: '0.3rem 0.6rem',
                            fontSize: '0.78rem',
                            borderRadius: '4px',
                            color: off.paused_by_admin ? '#A0AEC0' : '#38A169',
                            cursor: off.paused_by_admin ? 'not-allowed' : 'pointer',
                          }}
                        >
                          Resume
                        </button>
                      )}
                      {(off.status === 'ACTIVE' || off.status === 'SCHEDULED' || off.status === 'APPROVED' || (off.status === 'PAUSED' && !off.paused_by_admin)) && (
                        <button
                          type="button"
                          className="seller-btn-danger"
                          onClick={() => handleEnd(off.id)}
                          style={{ padding: '0.3rem 0.6rem', fontSize: '0.78rem', borderRadius: '4px', color: '#E53E3E' }}
                        >
                          End Deal
                        </button>
                      )}
                      {off.status !== 'PENDING' && off.status !== 'ENDED' && (
                        <button
                          type="button"
                          className="seller-btn-secondary"
                          onClick={() => openEditModal(off)}
                          style={{ padding: '0.3rem 0.6rem', fontSize: '0.78rem', borderRadius: '4px' }}
                        >
                          Edit
                        </button>
                      )}
                      {(off.status === 'DRAFT' || off.status === 'REJECTED') && (
                        <button
                          type="button"
                          className="seller-btn-danger"
                          onClick={() => handleDelete(off.id)}
                          style={{ padding: '0.3rem 0.6rem', fontSize: '0.78rem', borderRadius: '4px', color: '#E53E3E' }}
                        >
                          Delete
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Create / Edit Offer Modal */}
      {isModalOpen && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            backgroundColor: 'rgba(0,0,0,0.5)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 1000,
            padding: '1rem',
          }}
        >
          <div
            style={{
              background: 'var(--seller-surface-bg, #FFFFFF)',
              color: 'var(--seller-text-primary, #0F172A)',
              borderRadius: '12px',
              maxWidth: '540px',
              width: '100%',
              padding: '1.5rem',
              maxHeight: '90vh',
              overflowY: 'auto',
              border: '1px solid var(--seller-border-subtle, #E2E8F0)',
              boxShadow: 'var(--shadow-lg)',
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1.25rem' }}>
              <h3 style={{ fontSize: '1.15rem', fontWeight: 600 }}>
                {editingOffer ? `Edit Offer #${editingOffer.id}` : 'Create Promotional Offer'}
              </h3>
              <button
                type="button"
                onClick={() => setIsModalOpen(false)}
                style={{ background: 'transparent', border: 'none', cursor: 'pointer', fontSize: '1.25rem', color: '#A0AEC0' }}
              >
                &times;
              </button>
            </div>

            {modalError && (
              <div style={{ padding: '0.75rem', background: '#FFF5F5', border: '1px solid #FEB2B2', color: '#C53030', borderRadius: '6px', fontSize: '0.82rem', marginBottom: '1rem' }}>
                {modalError}
              </div>
            )}

            <form onSubmit={(e) => { e.preventDefault(); void handleSaveOffer(true); }}>
              {/* Product Selector */}
              <div style={{ marginBottom: '1rem' }}>
                <label style={{ display: 'block', fontSize: '0.82rem', fontWeight: 600, marginBottom: '0.25rem' }}>
                  Select Product *
                </label>
                <select
                  disabled={Boolean(editingOffer)}
                  value={selectedProductId}
                  onChange={(e) => handleProductChange(Number(e.target.value))}
                  style={{ width: '100%', padding: '0.5rem', borderRadius: '6px', border: '1px solid var(--border-color, #CBD5E0)', background: 'var(--input-bg, #FFFFFF)', color: 'var(--input-text, #1A1D1F)' }}
                  required
                >
                  <option value="">-- Choose a product from your catalog --</option>
                  {myProducts.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name} (Base Price: ₹{p.price.toFixed(2)})
                    </option>
                  ))}
                </select>
              </div>

              {/* Optional Variant Selector */}
              {availableVariants.length > 0 && (
                <div style={{ marginBottom: '1rem' }}>
                  <label style={{ display: 'block', fontSize: '0.82rem', fontWeight: 600, marginBottom: '0.25rem' }}>
                    Specific Variant (Optional)
                  </label>
                  <select
                    disabled={Boolean(editingOffer)}
                    value={selectedVariantId}
                    onChange={(e) => setSelectedVariantId(e.target.value ? Number(e.target.value) : '')}
                    style={{ width: '100%', padding: '0.5rem', borderRadius: '6px', border: '1px solid var(--border-color, #CBD5E0)', background: 'var(--input-bg, #FFFFFF)', color: 'var(--input-text, #1A1D1F)' }}
                  >
                    <option value="">Apply to product starting price (All variants)</option>
                    {availableVariants.map((v) => (
                      <option key={v.id} value={v.id}>
                        {v.title} - SKU: {v.sku} (Base Price: ₹{v.price.toFixed(2)})
                      </option>
                    ))}
                  </select>
                </div>
              )}

              {/* Offer Title */}
              <div style={{ marginBottom: '1rem' }}>
                <label style={{ display: 'block', fontSize: '0.82rem', fontWeight: 600, marginBottom: '0.25rem' }}>
                  Offer Title / Badge Text (Optional)
                </label>
                <input
                  type="text"
                  placeholder="e.g. Flash Deal, Festive Savings"
                  value={offerTitle}
                  onChange={(e) => setOfferTitle(e.target.value)}
                  maxLength={150}
                  style={{ width: '100%', padding: '0.5rem', borderRadius: '6px', border: '1px solid var(--border-color, #CBD5E0)', background: 'var(--input-bg, #FFFFFF)', color: 'var(--input-text, #1A1D1F)' }}
                />
              </div>

              {/* Discount Type Selector */}
              <div style={{ marginBottom: '1rem' }}>
                <label style={{ display: 'block', fontSize: '0.82rem', fontWeight: 600, marginBottom: '0.35rem' }}>
                  Discount Type *
                </label>
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.5rem' }}>
                  <button
                    type="button"
                    onClick={() => setDiscountType('PERCENTAGE')}
                    style={{
                      padding: '0.5rem 0.75rem',
                      borderRadius: '6px',
                      fontSize: '0.82rem',
                      fontWeight: 600,
                      cursor: 'pointer',
                      border: discountType === 'PERCENTAGE' ? '1.5px solid #2563EB' : '1px solid var(--border-color, #CBD5E0)',
                      background: discountType === 'PERCENTAGE' ? 'rgba(37, 99, 235, 0.1)' : 'var(--input-bg, #FFFFFF)',
                      color: discountType === 'PERCENTAGE' ? '#2563EB' : 'var(--input-text, #1A1D1F)',
                    }}
                  >
                    Percentage (% OFF)
                  </button>
                  <button
                    type="button"
                    onClick={() => setDiscountType('FIXED_PRICE')}
                    style={{
                      padding: '0.5rem 0.75rem',
                      borderRadius: '6px',
                      fontSize: '0.82rem',
                      fontWeight: 600,
                      cursor: 'pointer',
                      border: discountType === 'FIXED_PRICE' ? '1.5px solid #2563EB' : '1px solid var(--border-color, #CBD5E0)',
                      background: discountType === 'FIXED_PRICE' ? 'rgba(37, 99, 235, 0.1)' : 'var(--input-bg, #FFFFFF)',
                      color: discountType === 'FIXED_PRICE' ? '#2563EB' : 'var(--input-text, #1A1D1F)',
                    }}
                  >
                    Offer Price (₹)
                  </button>
                </div>
              </div>

              {/* Base Price & Offer Input */}
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1rem', marginBottom: '1rem' }}>
                <div>
                  <label style={{ display: 'block', fontSize: '0.82rem', fontWeight: 600, marginBottom: '0.25rem' }}>
                    Current Base Price
                  </label>
                  <input
                    type="text"
                    disabled
                    value={currentBasePrice !== null ? `₹${currentBasePrice.toFixed(2)}` : 'Select product'}
                    style={{ width: '100%', padding: '0.5rem', borderRadius: '6px', border: '1px solid var(--seller-border-subtle, #E2E8F0)', background: 'var(--input-disabled-bg, #EDF2F7)', color: 'var(--seller-text-muted, #718096)' }}
                  />
                </div>
                {discountType === 'PERCENTAGE' ? (
                  <div>
                    <label style={{ display: 'block', fontSize: '0.82rem', fontWeight: 600, marginBottom: '0.25rem' }}>
                      Discount Percentage (%) *
                    </label>
                    <input
                      type="number"
                      step="0.5"
                      min="1"
                      max="99"
                      placeholder="e.g. 18"
                      value={discountPercent}
                      onChange={(e) => setDiscountPercent(e.target.value)}
                      required
                      style={{ width: '100%', padding: '0.5rem', borderRadius: '6px', border: '1px solid var(--border-color, #CBD5E0)', background: 'var(--input-bg, #FFFFFF)', color: 'var(--input-text, #1A1D1F)' }}
                    />
                    {currentBasePrice !== null && parseFloat(discountPercent) > 0 && parseFloat(discountPercent) < 100 && (
                      <div style={{ fontSize: '0.75rem', color: '#059669', marginTop: '0.25rem', fontWeight: 600 }}>
                        Deal Price: ₹{(currentBasePrice * (1 - parseFloat(discountPercent) / 100)).toFixed(2)}
                        {availableVariants.length > 0 && !selectedVariantId ? ' (applies to all variants)' : ''}
                      </div>
                    )}
                  </div>
                ) : (
                  <div>
                    <label style={{ display: 'block', fontSize: '0.82rem', fontWeight: 600, marginBottom: '0.25rem' }}>
                      Offer Price (₹) *
                    </label>
                    <input
                      type="number"
                      step="0.01"
                      min="0.01"
                      placeholder="e.g. 799.00"
                      value={offerPrice}
                      onChange={(e) => setOfferPrice(e.target.value)}
                      required
                      style={{ width: '100%', padding: '0.5rem', borderRadius: '6px', border: '1px solid var(--border-color, #CBD5E0)', background: 'var(--input-bg, #FFFFFF)', color: 'var(--input-text, #1A1D1F)' }}
                    />
                    {currentBasePrice !== null && parseFloat(offerPrice) > 0 && parseFloat(offerPrice) < currentBasePrice && (
                      <div style={{ fontSize: '0.75rem', color: '#059669', marginTop: '0.25rem', fontWeight: 600 }}>
                        {Math.round(((currentBasePrice - parseFloat(offerPrice)) / currentBasePrice) * 100)}% OFF (Save ₹{(currentBasePrice - parseFloat(offerPrice)).toFixed(2)})
                      </div>
                    )}
                  </div>
                )}
              </div>

              {/* Dates */}
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1rem', marginBottom: '1rem' }}>
                <div>
                  <label style={{ display: 'block', fontSize: '0.82rem', fontWeight: 600, marginBottom: '0.25rem' }}>
                    Start Date &amp; Time *
                  </label>
                  <input
                    type="datetime-local"
                    value={startDate}
                    onChange={(e) => setStartDate(e.target.value)}
                    required
                    style={{ width: '100%', padding: '0.5rem', borderRadius: '6px', border: '1px solid var(--border-color, #CBD5E0)', background: 'var(--input-bg, #FFFFFF)', color: 'var(--input-text, #1A1D1F)' }}
                  />
                </div>
                <div>
                  <label style={{ display: 'block', fontSize: '0.82rem', fontWeight: 600, marginBottom: '0.25rem' }}>
                    End Date &amp; Time *
                  </label>
                  <input
                    type="datetime-local"
                    value={endDate}
                    onChange={(e) => setEndDate(e.target.value)}
                    required
                    style={{ width: '100%', padding: '0.5rem', borderRadius: '6px', border: '1px solid var(--border-color, #CBD5E0)', background: 'var(--input-bg, #FFFFFF)', color: 'var(--input-text, #1A1D1F)' }}
                  />
                </div>
              </div>

              {/* Footer buttons */}
              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.75rem', marginTop: '1.5rem' }}>
                <button
                  type="button"
                  className="seller-btn-secondary"
                  onClick={() => setIsModalOpen(false)}
                  disabled={isSaving}
                  style={{ padding: '0.5rem 1rem', borderRadius: '6px' }}
                >
                  Cancel
                </button>
                {(!editingOffer || editingOffer.status === 'DRAFT' || editingOffer.status === 'REJECTED') ? (
                  <>
                    <button
                      type="button"
                      className="seller-btn-secondary"
                      onClick={() => void handleSaveOffer(false)}
                      disabled={isSaving}
                      style={{ padding: '0.5rem 1rem', borderRadius: '6px' }}
                    >
                      {isSaving ? 'Saving...' : 'Save Draft'}
                    </button>
                    <button
                      type="button"
                      className="seller-btn-primary"
                      onClick={() => void handleSaveOffer(true)}
                      disabled={isSaving}
                      style={{ padding: '0.5rem 1.25rem', borderRadius: '6px' }}
                    >
                      {isSaving ? 'Publishing...' : 'Publish Deal'}
                    </button>
                  </>
                ) : (
                  <button
                    type="button"
                    className="seller-btn-primary"
                    onClick={() => void handleSaveOffer(true)}
                    disabled={isSaving}
                    style={{ padding: '0.5rem 1.25rem', borderRadius: '6px' }}
                  >
                    {isSaving ? 'Updating...' : 'Update Deal'}
                  </button>
                )}
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  )
}
