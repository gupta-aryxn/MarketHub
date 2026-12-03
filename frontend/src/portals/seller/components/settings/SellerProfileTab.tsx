import React, { useState } from 'react';
import type { SellerProfile, UpdateSellerProfilePayload } from '../../types';
import { SellerNotification } from '../notifications/SellerNotification';
import { useAutoDismissNotification } from '../../hooks/useAutoDismissNotification';
import { formatDate as formatStandardDate } from '../../../../shared/utils/date';

interface SellerProfileTabProps {
  profile: SellerProfile | null;
  onUpdateProfile: (payload: UpdateSellerProfilePayload) => Promise<boolean>;
  isLoading: boolean;
}

export const SellerProfileTab: React.FC<SellerProfileTabProps> = ({
  profile,
  onUpdateProfile,
  isLoading
}) => {
  const [shopName, setShopName] = useState(profile?.shop_name || '');
  const [logoUrl, setLogoUrl] = useState(profile?.logo_url || '');
  const [bannerUrl, setBannerUrl] = useState(profile?.banner_url || '');
  const [businessDescription, setBusinessDescription] = useState(profile?.business_description || '');
  const [businessType, setBusinessType] = useState(profile?.business_type || '');
  const [city, setCity] = useState(profile?.city || '');
  const [state, setState] = useState(profile?.state || '');
  const [prevProfile, setPrevProfile] = useState(profile);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const { notification, showSuccess, showError, clearNotification } = useAutoDismissNotification(3000);

  // Sync state if profile prop changes across renders
  if (profile && profile !== prevProfile) {
    setPrevProfile(profile);
    setShopName(profile.shop_name || '');
    setLogoUrl(profile.logo_url || '');
    setBannerUrl(profile.banner_url || '');
    setBusinessDescription(profile.business_description || '');
    setBusinessType(profile.business_type || '');
    setCity(profile.city || '');
    setState(profile.state || '');
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!shopName.trim()) {
      showError('Shop name cannot be blank.');
      return;
    }

    setIsSubmitting(true);

    const success = await onUpdateProfile({
      shop_name: shopName.trim(),
      logo_url: logoUrl.trim() || null,
      banner_url: bannerUrl.trim() || null,
      business_description: businessDescription.trim() || null,
      business_type: businessType.trim() || null,
      city: city.trim() || null,
      state: state.trim() || null,
    });
    setIsSubmitting(false);

    if (success) {
      showSuccess('Shop profile & boutique branding updated successfully!');
    } else {
      showError('Failed to update shop profile. Please try again.');
    }
  };

  const formatDate = (dateStr?: string) => {
    if (!dateStr) return 'N/A';
    return formatStandardDate(dateStr);
  };

  if (isLoading && !profile) {
    return (
      <div className="seller-tab-content">
        <div className="seller-loading-state">
          <div className="seller-spinner" />
          <p>Loading shop profile...</p>
        </div>
      </div>
    );
  }

  return (
    <div className="seller-tab-content">
      <div className="seller-tab-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '1rem' }}>
        <div>
          <h2 className="seller-tab-title">Shop Profile &amp; Settings</h2>
          <p className="seller-tab-subtitle">
            Manage your store information, live branding previews, and public boutique presence.
          </p>
        </div>
        {profile?.seller_id && (
          <a
            href={`/store/${profile.seller_id}`}
            target="_blank"
            rel="noopener noreferrer"
            className="seller-btn seller-btn-secondary"
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: '0.4rem',
              textDecoration: 'none',
              padding: '0.5rem 0.9rem',
              fontSize: '0.82rem',
              fontWeight: 600,
            }}
          >
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6" />
              <polyline points="15 3 21 3 21 9" />
              <line x1="10" y1="14" x2="21" y2="3" />
            </svg>
            <span>View Public Storefront</span>
          </a>
        )}
      </div>

      <SellerNotification
        message={notification?.message}
        type={notification?.type}
        onClose={clearNotification}
      />

      <div className="seller-two-col-grid">
        {/* Profile Details Card */}
        <div className="seller-card">
          <div className="seller-card-header">
            <div>
              <h3 className="seller-card-title">Store Information</h3>
              <p className="seller-card-subtitle">Public storefront and branding details</p>
            </div>
          </div>

          <form onSubmit={handleSubmit}>
            <div className="seller-form-group" style={{ marginBottom: '1rem' }}>
              <label className="seller-form-label">
                Store / Shop Name *
              </label>
              <input
                type="text"
                className="seller-form-input"
                value={shopName}
                onChange={(e) => setShopName(e.target.value)}
                required
                maxLength={100}
                placeholder="Enter your shop name"
              />
              <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', marginTop: '0.25rem', display: 'block' }}>
                This name is displayed to buyers on your product listings.
              </span>
            </div>

            <div className="seller-form-group" style={{ marginBottom: '1rem' }}>
              <label className="seller-form-label">
                Owner Name
              </label>
              <input
                type="text"
                className="seller-form-input"
                value={profile?.seller_name || 'N/A'}
                disabled
                style={{ opacity: 0.7, cursor: 'not-allowed' }}
              />
            </div>

            <div className="seller-form-group" style={{ marginBottom: '1rem' }}>
              <label className="seller-form-label">
                Registered Account Email
              </label>
              <input
                type="text"
                className="seller-form-input"
                value={profile?.seller_email || 'N/A'}
                disabled
                style={{ opacity: 0.7, cursor: 'not-allowed' }}
              />
            </div>

            <div className="seller-form-group" style={{ marginBottom: '1rem' }}>
              <label className="seller-form-label">
                Boutique Bio / Description
              </label>
              <textarea
                className="seller-form-textarea"
                value={businessDescription}
                onChange={(e) => setBusinessDescription(e.target.value)}
                rows={3}
                placeholder="Share your artisan story, craftsmanship, or store philosophy with buyers..."
              />
            </div>

            <div className="seller-form-group" style={{ marginBottom: '1rem' }}>
              <label className="seller-form-label">
                Store Logo URL
              </label>
              <input
                type="url"
                className="seller-form-input"
                value={logoUrl}
                onChange={(e) => setLogoUrl(e.target.value)}
                placeholder="https://example.com/logo.png"
              />
              {logoUrl.trim() && (
                <div style={{ marginTop: '0.5rem', display: 'flex', alignItems: 'center', gap: '0.65rem' }}>
                  <img
                    src={logoUrl.trim()}
                    alt="Store logo preview"
                    style={{ width: '42px', height: '42px', borderRadius: '50%', objectFit: 'cover', border: '1px solid var(--border-medium, #cbd5e1)' }}
                    onError={(e) => { (e.target as HTMLElement).style.display = 'none'; }}
                  />
                  <span style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>Live Logo Preview</span>
                </div>
              )}
            </div>

            <div className="seller-form-group" style={{ marginBottom: '1rem' }}>
              <label className="seller-form-label">
                Store Banner URL
              </label>
              <input
                type="url"
                className="seller-form-input"
                value={bannerUrl}
                onChange={(e) => setBannerUrl(e.target.value)}
                placeholder="https://example.com/banner.jpg"
              />
              {bannerUrl.trim() && (
                <div style={{ marginTop: '0.5rem' }}>
                  <img
                    src={bannerUrl.trim()}
                    alt="Store banner preview"
                    style={{ width: '100%', maxHeight: '80px', borderRadius: '6px', objectFit: 'cover', border: '1px solid var(--border-medium, #cbd5e1)' }}
                    onError={(e) => { (e.target as HTMLElement).style.display = 'none'; }}
                  />
                  <span style={{ fontSize: '0.72rem', color: 'var(--text-muted)', display: 'block', marginTop: '0.2rem' }}>Live Banner Preview</span>
                </div>
              )}
            </div>

            <div className="seller-form-group" style={{ marginBottom: '1rem' }}>
              <label className="seller-form-label">
                Business Category / Type
              </label>
              <input
                type="text"
                className="seller-form-input"
                value={businessType}
                onChange={(e) => setBusinessType(e.target.value)}
                placeholder="e.g. Handmade Crafts, Vintage Apparel, Artisan Home"
              />
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.75rem', marginBottom: '1.25rem' }}>
              <div className="seller-form-group">
                <label className="seller-form-label">
                  City
                </label>
                <input
                  type="text"
                  className="seller-form-input"
                  value={city}
                  onChange={(e) => setCity(e.target.value)}
                  placeholder="e.g. Mumbai, New York"
                />
              </div>
              <div className="seller-form-group">
                <label className="seller-form-label">
                  State / Province
                </label>
                <input
                  type="text"
                  className="seller-form-input"
                  value={state}
                  onChange={(e) => setState(e.target.value)}
                  placeholder="e.g. Maharashtra, NY"
                />
              </div>
            </div>

            <button
              type="submit"
              disabled={isSubmitting}
              className="seller-btn seller-btn-primary"
              style={{
                opacity: isSubmitting ? 0.6 : 1,
                cursor: isSubmitting ? 'not-allowed' : 'pointer'
              }}
            >
              {isSubmitting ? 'Saving Changes...' : 'Save Profile Changes'}
            </button>
          </form>
        </div>

        {/* Account Status Card */}
        <div className="seller-card" style={{ display: 'flex', flexDirection: 'column', justifyContent: 'space-between' }}>
          <div>
            <div className="seller-card-header">
              <div>
                <h3 className="seller-card-title">Verification &amp; Metrics</h3>
                <p className="seller-card-subtitle">Approved seller status and catalog scope</p>
              </div>
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
              <div
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  padding: '0.75rem 0.85rem',
                  backgroundColor: 'var(--bg-surface-hover, #F8F9FA)',
                  borderRadius: '6px',
                  border: '1px solid var(--border-subtle, rgba(0,0,0,0.08))'
                }}
              >
                <span style={{ fontSize: '0.84rem', color: 'var(--text-muted)' }}>Seller Status</span>
                <span className="seller-badge">
                  {profile?.application_status || 'APPROVED'}
                </span>
              </div>

              <div
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  padding: '0.75rem 0.85rem',
                  backgroundColor: 'var(--bg-surface-hover, #F8F9FA)',
                  borderRadius: '6px',
                  border: '1px solid var(--border-subtle, rgba(0,0,0,0.08))'
                }}
              >
                <span style={{ fontSize: '0.84rem', color: 'var(--text-muted)' }}>Seller ID</span>
                <span style={{ fontSize: '0.84rem', fontWeight: 600, color: 'var(--text-primary)', fontFamily: 'ui-monospace, monospace' }}>
                  {profile?.seller_id || 'N/A'}
                </span>
              </div>

              <div
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  padding: '0.75rem 0.85rem',
                  backgroundColor: 'var(--bg-surface-hover, #F8F9FA)',
                  borderRadius: '6px',
                  border: '1px solid var(--border-subtle, rgba(0,0,0,0.08))'
                }}
              >
                <span style={{ fontSize: '0.84rem', color: 'var(--text-muted)' }}>Active Products</span>
                <span style={{ fontSize: '0.84rem', fontWeight: 600, color: 'var(--status-success-text, #059669)', fontFamily: 'ui-monospace, monospace' }}>
                  {profile?.total_products ?? 0}
                </span>
              </div>

              <div
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  padding: '0.75rem 0.85rem',
                  backgroundColor: 'var(--bg-surface-hover, #F8F9FA)',
                  borderRadius: '6px',
                  border: '1px solid var(--border-subtle, rgba(0,0,0,0.08))'
                }}
              >
                <span style={{ fontSize: '0.84rem', color: 'var(--text-muted)' }}>Total Orders Fulfilled</span>
                <span style={{ fontSize: '0.84rem', fontWeight: 600, color: 'var(--text-primary)', fontFamily: 'ui-monospace, monospace' }}>
                  {profile?.total_orders ?? 0}
                </span>
              </div>

              <div
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  padding: '0.75rem 0.85rem',
                  backgroundColor: 'var(--bg-surface-hover, #F8F9FA)',
                  borderRadius: '6px',
                  border: '1px solid var(--border-subtle, rgba(0,0,0,0.08))'
                }}
              >
                <span style={{ fontSize: '0.84rem', color: 'var(--text-muted)' }}>Approved On</span>
                <span style={{ fontSize: '0.84rem', color: 'var(--text-secondary)' }}>
                  {formatDate(profile?.approved_at || profile?.member_since || undefined)}
                </span>
              </div>
            </div>
          </div>

          <div
            style={{
              marginTop: '1.25rem',
              padding: '0.85rem 1rem',
              backgroundColor: 'var(--bg-surface-hover, #F8F9FA)',
              border: '1px solid var(--border-subtle, rgba(0, 0, 0, 0.08))',
              borderRadius: '6px',
              fontSize: '0.78rem',
              color: 'var(--text-secondary)',
              lineHeight: 1.45,
            }}
          >
            <strong>Merchant Account Notice:</strong> Profile verification and payout detail updates require administrative confirmation via support ticket.
          </div>
        </div>
      </div>
    </div>
  );
};
