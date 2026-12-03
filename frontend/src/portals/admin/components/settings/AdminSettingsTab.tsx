import { useState, useEffect, useCallback } from 'react'
import type { AdminPlatformSettingItem } from '../../types'
import { getAdminPlatformSettings, updateAdminPlatformSetting } from '../../services/adminService'
import { AdminNotification } from '../notifications/AdminNotification'
import { formatDateTime } from '../../../../shared/utils/date'

function formatDate(iso?: string | null): string {
  if (!iso) return 'Not yet updated'
  return formatDateTime(iso)
}

export function AdminSettingsTab() {
  const [settings, setSettings] = useState<AdminPlatformSettingItem[]>([])
  const [isLoading, setIsLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [successToast, setSuccessToast] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)

  // Edit State
  const [editingKey, setEditingKey] = useState<string | null>(null)
  const [editValue, setEditValue] = useState('')
  const [editError, setEditError] = useState<string | null>(null)

  // Confirmation Modal State
  const [pendingSave, setPendingSave] = useState<{ key: string; oldValue: string; newValue: string } | null>(null)
  const [isSaving, setIsSaving] = useState(false)

  // Escape key support to dismiss confirmation modal or cancel edit
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (pendingSave && !isSaving) {
          setPendingSave(null)
        } else if (editingKey) {
          setEditingKey(null)
          setEditValue('')
          setEditError(null)
        }
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [pendingSave, isSaving, editingKey])

  const fetchSettings = useCallback(async () => {
    setIsLoading(true)
    setError(null)
    try {
      const data = await getAdminPlatformSettings()
      setSettings(data)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to retrieve platform settings.')
      setSettings([])
    } finally {
      setIsLoading(false)
    }
  }, [])

  useEffect(() => {
    let active = true
    getAdminPlatformSettings()
      .then((data) => {
        if (!active) return
        setSettings(data)
        setIsLoading(false)
        setError(null)
      })
      .catch((err) => {
        if (!active) return
        setError(err instanceof Error ? err.message : 'Failed to retrieve platform settings.')
        setSettings([])
        setIsLoading(false)
      })
    return () => {
      active = false
    }
  }, [])

  const startEditing = (setting: AdminPlatformSettingItem) => {
    setEditingKey(setting.key)
    setEditValue(setting.value)
    setEditError(null)
  }

  const cancelEditing = () => {
    setEditingKey(null)
    setEditValue('')
    setEditError(null)
  }

  const handleInitiateSave = (setting: AdminPlatformSettingItem) => {
    const trimmed = editValue.trim()
    if (!trimmed) {
      setEditError('Setting value cannot be empty.')
      return
    }

    if (setting.key === 'seller_reapplication_cooldown_days') {
      const num = parseInt(trimmed, 10)
      if (Number.isNaN(num) || num < 1 || num > 365) {
        setEditError('Cooldown days must be an integer between 1 and 365.')
        return
      }
    }

    if (trimmed === setting.value) {
      cancelEditing()
      return
    }

    setPendingSave({
      key: setting.key,
      oldValue: setting.value,
      newValue: trimmed,
    })
  }

  const handleConfirmSave = async () => {
    if (!pendingSave) return
    setIsSaving(true)
    setEditError(null)
    setActionError(null)

    try {
      const updated = await updateAdminPlatformSetting(pendingSave.key, pendingSave.newValue)
      setSettings((prev) =>
        prev.map((item) => (item.key === updated.key ? updated : item))
      )
      setSuccessToast(`Platform setting "${pendingSave.key}" successfully updated to "${pendingSave.newValue}".`)
      setPendingSave(null)
      cancelEditing()
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to update setting.'
      setEditError(msg)
      setActionError(msg)
      setPendingSave(null)
    } finally {
      setIsSaving(false)
    }
  }

  return (
    <div className="admin-settings-tab">
      {/* Toast Notifications with 3s auto-dismiss & manual close */}
      <AdminNotification
        message={successToast}
        type="success"
        onClose={() => setSuccessToast(null)}
      />
      <AdminNotification
        message={actionError}
        type="error"
        onClose={() => setActionError(null)}
      />

      {/* Clean Heading Bar */}
      <section className="admin-seller-management" style={{ marginBottom: '1.25rem' }}>
        <div className="admin-seller-management-heading" style={{ alignItems: 'center' }}>
          <div>
            <h2 style={{ margin: 0, fontSize: '1.25rem', fontWeight: 700 }}>
              Platform Settings <span style={{ fontSize: '0.9rem', fontWeight: 500, color: 'var(--text-muted)' }}>({settings.length})</span>
            </h2>
          </div>
          <button
            type="button"
            className="admin-btn-secondary"
            onClick={fetchSettings}
            disabled={isLoading}
          >
            Refresh Settings
          </button>
        </div>
      </section>

      {/* Main Settings Card */}
      <div className="admin-card">
        <div className="admin-table-container">
          {error ? (
            <div className="admin-state-box">
              <div
                className="admin-state-icon"
                style={{ backgroundColor: 'var(--status-danger-bg, rgba(239, 68, 68, 0.15))', color: 'var(--status-danger-text, #EF4444)' }}
              >
                <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <circle cx="12" cy="12" r="10" />
                  <line x1="12" y1="8" x2="12" y2="12" />
                  <line x1="12" y1="16" x2="12.01" y2="16" />
                </svg>
              </div>
              <div className="admin-error-title">Failed to Load Platform Settings</div>
              <div className="admin-state-msg">{error}</div>
              <button type="button" className="admin-btn-retry" onClick={fetchSettings}>
                Retry Request
              </button>
            </div>
          ) : isLoading ? (
            <div className="admin-state-box">
              <div className="admin-spinner" style={{ marginBottom: '0.5rem' }} />
              <div className="admin-state-msg">Loading platform configuration…</div>
            </div>
          ) : settings.length === 0 ? (
            <div className="admin-state-box">
              <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>No Settings Found</div>
              <div className="admin-state-msg">No platform settings are currently defined.</div>
            </div>
          ) : (
            <table className="admin-table">
              <thead>
                <tr>
                  <th style={{ width: '260px' }}>Setting Key</th>
                  <th>Description &amp; Impact</th>
                  <th style={{ width: '180px' }}>Configured Value</th>
                  <th style={{ width: '180px' }}>Last Updated</th>
                  <th style={{ textAlign: 'right', width: '120px' }}>Action</th>
                </tr>
              </thead>
              <tbody>
                {settings.map((setting) => {
                  const isEditing = editingKey === setting.key
                  return (
                    <tr key={setting.key}>
                      <td>
                        <code
                          style={{
                            backgroundColor: 'var(--bg-surface-hover)',
                            color: 'var(--text-primary)',
                            padding: '0.2rem 0.45rem',
                            borderRadius: '4px',
                            fontSize: '0.8rem',
                            fontWeight: 600,
                            fontFamily: 'ui-monospace, monospace',
                          }}
                        >
                          {setting.key}
                        </code>
                      </td>
                      <td style={{ color: 'var(--text-secondary)', fontSize: '0.85rem', lineHeight: 1.45 }}>
                        {setting.description || '—'}
                      </td>
                      <td>
                        {isEditing ? (
                          <div>
                            <input
                              type={setting.key.includes('days') ? 'number' : 'text'}
                              min={1}
                              max={365}
                              value={editValue}
                              onChange={(e) => {
                                setEditValue(e.target.value)
                                if (editError) setEditError(null)
                              }}
                              style={{
                                width: '100px',
                                padding: '0.35rem 0.55rem',
                                borderRadius: '6px',
                                border: '1px solid var(--border-color)',
                                backgroundColor: 'var(--bg-secondary)',
                                color: 'var(--text-primary)',
                                fontSize: '0.85rem',
                                fontWeight: 700,
                              }}
                              autoFocus
                            />
                            {editError && (
                              <div style={{ color: 'var(--status-danger-text, #EF4444)', fontSize: '0.75rem', marginTop: '0.25rem' }}>
                                {editError}
                              </div>
                            )}
                          </div>
                        ) : (
                          <div style={{ display: 'flex', alignItems: 'center', gap: '0.35rem' }}>
                            <strong style={{ fontSize: '0.95rem', color: 'var(--text-primary)' }}>
                              {setting.value}
                            </strong>
                            {setting.key.includes('days') && (
                              <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>days</span>
                            )}
                          </div>
                        )}
                      </td>
                      <td style={{ fontSize: '0.8rem', color: 'var(--text-muted)', whiteSpace: 'nowrap' }}>
                        {formatDate(setting.updated_at)}
                      </td>
                      <td style={{ textAlign: 'right' }}>
                        {isEditing ? (
                          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.4rem' }}>
                            <button
                              type="button"
                              className="admin-btn-secondary"
                              onClick={cancelEditing}
                              style={{ padding: '0.25rem 0.6rem', fontSize: '0.78rem', height: '28px' }}
                            >
                              Cancel
                            </button>
                            <button
                              type="button"
                              className="admin-btn-primary"
                              style={{ padding: '0.25rem 0.6rem', fontSize: '0.78rem', height: '28px' }}
                              onClick={() => handleInitiateSave(setting)}
                            >
                              Save
                            </button>
                          </div>
                        ) : (
                          <button
                            type="button"
                            className="admin-pagination-btn"
                            onClick={() => startEditing(setting)}
                            style={{ padding: '0.3rem 0.75rem', fontSize: '0.8rem' }}
                          >
                            Edit
                          </button>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          )}
        </div>

        {/* Business Policy Note */}
        <div
          style={{
            padding: '1.25rem',
            borderTop: '1px solid var(--border-color)',
            backgroundColor: 'var(--bg-secondary)',
            fontSize: '0.82rem',
            color: 'var(--text-muted)',
            lineHeight: 1.5,
          }}
        >
          <strong style={{ color: 'var(--text-secondary)' }}>Note on Marketplace Business Configuration:</strong> Only
          operational settings backed by database persistence and active server-side enforcement are editable here.
          Commercial fee commissions, payment gateway keys, and courier shipping rates are governed by external merchant agreements
          and environment secrets, and cannot be modified via arbitrary dashboard controls.
        </div>
      </div>

      {/* Confirmation Modal */}
      {pendingSave && (
        <div
          className="admin-seller-modal-backdrop"
          style={{ zIndex: 1200, backgroundColor: 'var(--modal-overlay, rgba(0, 0, 0, 0.65))' }}
          role="presentation"
        >
          <div
            className="admin-card"
            style={{
              maxWidth: '480px',
              width: '92%',
              margin: 'auto',
              padding: '1.5rem',
              boxShadow: 'var(--admin-shadow-lg, 0 20px 25px -5px rgba(0, 0, 0, 0.2))',
              borderRadius: '8px',
              border: '1px solid var(--border-subtle)',
            }}
            role="dialog"
            aria-modal="true"
            aria-labelledby="save-settings-modal-title"
          >
            <h3 id="save-settings-modal-title" style={{ margin: '0 0 0.5rem', fontSize: '1.05rem', color: 'var(--text-primary)' }}>
              Confirm Setting Change
            </h3>

            <p style={{ fontSize: '0.85rem', color: 'var(--text-secondary)', lineHeight: 1.5, marginBottom: '1.15rem' }}>
              Are you sure you want to update <code>{pendingSave.key}</code> from{' '}
              <strong>{pendingSave.oldValue}</strong> to <strong>{pendingSave.newValue}</strong>?
            </p>

            <div
              style={{
                padding: '0.75rem 0.85rem',
                backgroundColor: 'var(--bg-surface-hover)',
                border: '1px solid var(--border-subtle)',
                borderRadius: '6px',
                fontSize: '0.8rem',
                color: 'var(--text-secondary)',
                marginBottom: '1.25rem',
              }}
            >
              This modification will be immediately enforced by the backend and permanently recorded in the administrative audit log.
            </div>

            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.65rem' }}>
              <button
                type="button"
                className="admin-btn-secondary"
                onClick={() => setPendingSave(null)}
                disabled={isSaving}
              >
                Cancel
              </button>
              <button
                type="button"
                className="admin-btn-primary"
                onClick={handleConfirmSave}
                disabled={isSaving}
              >
                {isSaving ? 'Saving…' : 'Confirm & Apply'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

