import { useState, useEffect } from 'react'
import type { AddressResponse, AddressCreate } from '../../types/order'
import { addressService } from '../../services/addressService'
import '../../../../styles/components/BuyerModals.css'

interface AddressManagementModalProps {
  isOpen: boolean
  onClose: () => void
}

export function AddressManagementModal({ isOpen, onClose }: AddressManagementModalProps) {
  const [addresses, setAddresses] = useState<AddressResponse[]>([])
  const [isLoading, setIsLoading] = useState(true)
  const [isEditing, setIsEditing] = useState<number | null>(null) // null = closed, 0 = new, >0 = editing ID
  const [formData, setFormData] = useState<AddressCreate>({
    full_name: '',
    phone: '',
    street_address: '',
    apartment: '',
    city: '',
    state: '',
    pincode: '',
    is_default: false,
    address_type: 'HOME',
  })

  const refreshAddresses = async () => {
    try {
      const list = await addressService.getAddresses()
      setAddresses(list)
    } catch {
      // ignore
    }
  }

  useEffect(() => {
    if (!isOpen) return
    let isSubscribed = true
    addressService.getAddresses()
      .then((list) => {
        if (isSubscribed) {
          setAddresses(list)
          setIsLoading(false)
        }
      })
      .catch(() => {
        if (isSubscribed) {
          setIsLoading(false)
        }
      })
    return () => {
      isSubscribed = false
    }
  }, [isOpen])

  if (!isOpen) return null

  const handleStartCreate = () => {
    setFormData({
      full_name: '',
      phone: '',
      street_address: '',
      apartment: '',
      city: '',
      state: '',
      pincode: '',
      is_default: addresses.length === 0,
      address_type: 'HOME',
    })
    setIsEditing(0)
  }

  const handleStartEdit = (addr: AddressResponse) => {
    setFormData({
      full_name: addr.full_name,
      phone: addr.phone,
      street_address: addr.street_address,
      apartment: addr.apartment || '',
      city: addr.city,
      state: addr.state,
      pincode: addr.pincode,
      is_default: addr.is_default,
      address_type: addr.address_type || 'HOME',
    })
    setIsEditing(addr.id)
  }

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault()
    try {
      if (isEditing === 0) {
        await addressService.createAddress(formData)
      } else if (isEditing && isEditing > 0) {
        await addressService.updateAddress(isEditing, formData)
      }
      setIsEditing(null)
      await refreshAddresses()
    } catch (err) {
      alert(err instanceof Error ? err.message : 'Failed to save address')
    }
  }

  const handleDelete = async (id: number) => {
    if (!window.confirm('Are you sure you want to delete this address?')) return
    try {
      await addressService.deleteAddress(id)
      await refreshAddresses()
    } catch (err) {
      alert(err instanceof Error ? err.message : 'Failed to delete address')
    }
  }

  const handleSetDefault = async (id: number) => {
    try {
      await addressService.setDefaultAddress(id)
      await refreshAddresses()
    } catch (err) {
      alert(err instanceof Error ? err.message : 'Failed to set default address')
    }
  }

  return (
    <div className="buyer-modal-overlay" onClick={onClose}>
      <div className="buyer-modal" onClick={(e) => e.stopPropagation()} style={{ maxWidth: '680px' }}>
        <div className="buyer-modal-header">
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem' }}>
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0Z" />
              <circle cx="12" cy="10" r="3" />
            </svg>
            <h2 className="buyer-modal-title">Saved Delivery Addresses</h2>
          </div>
          <button type="button" className="checkout-close-btn" onClick={onClose} aria-label="Close addresses">✕</button>
        </div>

        <div className="buyer-modal-body">
          {isEditing === null ? (
            <>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span style={{ fontSize: '0.88rem', color: 'var(--text-secondary)' }}>
                  Manage your delivery destinations for faster checkout across all MarketHub boutiques.
                </span>
                <button
                  type="button"
                  className="checkout-step-pill is-active"
                  style={{ border: 'none', cursor: 'pointer', padding: '0.5rem 1rem' }}
                  onClick={handleStartCreate}
                >
                  + Add Address
                </button>
              </div>

              {isLoading ? (
                <div style={{ textAlign: 'center', padding: '2rem', color: 'var(--text-muted)' }}>Loading addresses...</div>
              ) : addresses.length === 0 ? (
                <div style={{ textAlign: 'center', padding: '3rem 1rem', color: 'var(--text-muted)' }}>
                  <p>You have no saved addresses yet.</p>
                </div>
              ) : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '0.85rem' }}>
                  {addresses.map((addr) => (
                    <div key={addr.id} className="address-card-item">
                      <div>
                        <div style={{ fontWeight: 700, fontSize: '0.98rem', color: 'var(--text-primary)', display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                          <span>{addr.full_name}</span>
                          <span
                            style={{
                              fontSize: '0.72rem',
                              padding: '0.12rem 0.45rem',
                              borderRadius: '6px',
                              background: 'var(--bg-surface-secondary, rgba(0, 0, 0, 0.05))',
                              color: 'var(--text-secondary)',
                              fontWeight: 700,
                              textTransform: 'uppercase',
                              letterSpacing: '0.04em',
                            }}
                          >
                            {addr.address_type || 'HOME'}
                          </span>
                          {addr.is_default && (
                            <span className="checkout-address-badge-default" style={{ margin: 0 }}>
                              Default
                            </span>
                          )}
                        </div>
                        <div style={{ fontSize: '0.82rem', color: 'var(--text-muted)', margin: '0.2rem 0 0.4rem' }}>
                          {addr.phone}
                        </div>
                        <div style={{ fontSize: '0.88rem', color: 'var(--text-secondary)', lineHeight: '1.4' }}>
                          {addr.street_address}{addr.apartment ? `, ${addr.apartment}` : ''}<br />
                          {addr.city}, {addr.state} - {addr.pincode}
                        </div>
                      </div>

                      <div className="address-actions">
                        {!addr.is_default && (
                          <button
                            type="button"
                            className="address-action-btn"
                            onClick={() => handleSetDefault(addr.id)}
                          >
                            Set Default
                          </button>
                        )}
                        <button
                          type="button"
                          className="address-action-btn"
                          onClick={() => handleStartEdit(addr)}
                        >
                          Edit
                        </button>
                        <button
                          type="button"
                          className="address-action-btn"
                          style={{ color: 'var(--status-danger-text, #EF4444)' }}
                          onClick={() => handleDelete(addr.id)}
                        >
                          Delete
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </>
          ) : (
            <form onSubmit={handleSave} className="checkout-inline-form" style={{ marginTop: 0, borderTop: 'none' }}>
              <div className="checkout-form-group">
                <label className="checkout-form-label">Full Name *</label>
                <input
                  type="text"
                  required
                  className="checkout-form-input"
                  value={formData.full_name}
                  onChange={(e) => setFormData({ ...formData, full_name: e.target.value })}
                />
              </div>
              <div className="checkout-form-group">
                <label className="checkout-form-label">Phone Number *</label>
                <input
                  type="tel"
                  required
                  className="checkout-form-input"
                  value={formData.phone}
                  onChange={(e) => setFormData({ ...formData, phone: e.target.value })}
                />
              </div>
              <div className="checkout-form-group col-span-2">
                <label className="checkout-form-label">Street Address / House No. *</label>
                <input
                  type="text"
                  required
                  className="checkout-form-input"
                  value={formData.street_address}
                  onChange={(e) => setFormData({ ...formData, street_address: e.target.value })}
                />
              </div>
              <div className="checkout-form-group col-span-2">
                <label className="checkout-form-label">Apartment / Suite (Optional)</label>
                <input
                  type="text"
                  className="checkout-form-input"
                  value={formData.apartment || ''}
                  onChange={(e) => setFormData({ ...formData, apartment: e.target.value })}
                />
              </div>
              <div className="checkout-form-group">
                <label className="checkout-form-label">City *</label>
                <input
                  type="text"
                  required
                  className="checkout-form-input"
                  value={formData.city}
                  onChange={(e) => setFormData({ ...formData, city: e.target.value })}
                />
              </div>
              <div className="checkout-form-group">
                <label className="checkout-form-label">State *</label>
                <input
                  type="text"
                  required
                  className="checkout-form-input"
                  value={formData.state}
                  onChange={(e) => setFormData({ ...formData, state: e.target.value })}
                />
              </div>
              <div className="checkout-form-group">
                <label className="checkout-form-label">Pincode *</label>
                <input
                  type="text"
                  required
                  maxLength={6}
                  className="checkout-form-input"
                  value={formData.pincode}
                  onChange={(e) => setFormData({ ...formData, pincode: e.target.value })}
                />
              </div>
              <div className="checkout-form-group">
                <label className="checkout-form-label">Address Type</label>
                <select
                  className="checkout-form-input"
                  value={formData.address_type || 'HOME'}
                  onChange={(e) => setFormData({ ...formData, address_type: e.target.value as 'HOME' | 'WORK' | 'OTHER' })}
                >
                  <option value="HOME">Home</option>
                  <option value="WORK">Work / Office</option>
                  <option value="OTHER">Other</option>
                </select>
              </div>

              <div className="checkout-form-group" style={{ justifyContent: 'center' }}>
                <label style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', fontSize: '0.82rem', color: 'var(--text-secondary)' }}>
                  <input
                    type="checkbox"
                    checked={formData.is_default}
                    onChange={(e) => setFormData({ ...formData, is_default: e.target.checked })}
                  />
                  Set as default
                </label>
              </div>

              <div className="checkout-form-group col-span-2" style={{ flexDirection: 'row', gap: '0.6rem', marginTop: '1rem' }}>
                <button type="submit" className="checkout-btn-place-order" style={{ padding: '0.6rem 1.5rem', fontSize: '0.88rem' }}>
                  Save Address
                </button>
                <button type="button" className="cart-btn-clear" onClick={() => setIsEditing(null)}>
                  Cancel
                </button>
              </div>
            </form>
          )}
        </div>
      </div>
    </div>
  )
}
