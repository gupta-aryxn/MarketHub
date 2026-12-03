import { useState, useEffect, useCallback, useMemo } from 'react'
import type { SellerCategory } from '../../../seller/types'
import { getAdminCategories, createAdminCategory, updateAdminCategory, deleteAdminCategory } from '../../services/adminService'
import { AdminNotification } from '../notifications/AdminNotification'

const SLUG_REGEX = /^[a-z0-9]+(?:-[a-z0-9]+)*$/

function slugify(text: string): string {
  return text
    .toLowerCase()
    .trim()
    .replace(/[^a-z0-9\s-]/g, '')
    .replace(/[\s_-]+/g, '-')
    .replace(/^-+|-+$/g, '')
}

export function AdminCategoriesTab() {
  const [categories, setCategories] = useState<SellerCategory[]>([])
  const [isLoading, setIsLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [searchTerm, setSearchTerm] = useState('')

  // Create / Edit modal state
  const [isCreateModalOpen, setIsCreateModalOpen] = useState(false)
  const [editingCategory, setEditingCategory] = useState<SellerCategory | null>(null)
  const [formName, setFormName] = useState('')
  const [formSlug, setFormSlug] = useState('')
  const [formDescription, setFormDescription] = useState('')
  const [formImageUrl, setFormImageUrl] = useState('')
  const [isSlugManuallyEdited, setIsSlugManuallyEdited] = useState(false)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [modalError, setModalError] = useState<string | null>(null)
  const [successToast, setSuccessToast] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)

  // In-app Confirmation Modal State for Deletion
  const [categoryToDelete, setCategoryToDelete] = useState<SellerCategory | null>(null)
  const [isDeleting, setIsDeleting] = useState(false)

  const fetchCategories = useCallback(async () => {
    setIsLoading(true)
    setError(null)
    try {
      const data = await getAdminCategories()
      setCategories(data)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to retrieve categories.')
    } finally {
      setIsLoading(false)
    }
  }, [])

  // Initial loading effect
  useEffect(() => {
    let active = true
    getAdminCategories()
      .then((data) => {
        if (active) {
          setCategories(data)
          setIsLoading(false)
          setError(null)
        }
      })
      .catch((err) => {
        if (active) {
          setError(err instanceof Error ? err.message : 'Failed to retrieve categories.')
          setIsLoading(false)
        }
      })
    return () => {
      active = false
    }
  }, [])

  // Universal Escape key listener for modals
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (categoryToDelete && !isDeleting) {
          setCategoryToDelete(null)
        } else if (isCreateModalOpen && !isSubmitting) {
          setIsCreateModalOpen(false)
          setEditingCategory(null)
          setModalError(null)
        }
      }
    }
    if (isCreateModalOpen || categoryToDelete) {
      window.addEventListener('keydown', handleKeyDown)
    }
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [isCreateModalOpen, categoryToDelete, isSubmitting, isDeleting])

  const openCreateModal = () => {
    setEditingCategory(null)
    setFormName('')
    setFormSlug('')
    setFormDescription('')
    setFormImageUrl('')
    setIsSlugManuallyEdited(false)
    setModalError(null)
    setIsCreateModalOpen(true)
  }

  const openEditModal = (cat: SellerCategory) => {
    setEditingCategory(cat)
    setFormName(cat.name)
    setFormSlug(cat.slug)
    setFormDescription(cat.description || '')
    setFormImageUrl(cat.image_url || '')
    setIsSlugManuallyEdited(true)
    setModalError(null)
    setIsCreateModalOpen(true)
  }

  const closeModal = () => {
    setIsCreateModalOpen(false)
    setEditingCategory(null)
    setModalError(null)
  }

  const handleNameChange = (val: string) => {
    setFormName(val)
    if (!isSlugManuallyEdited) {
      setFormSlug(slugify(val))
    }
    if (modalError) setModalError(null)
  }

  const handleSlugChange = (val: string) => {
    setIsSlugManuallyEdited(true)
    setFormSlug(val.toLowerCase().replace(/\s+/g, '-'))
    if (modalError) setModalError(null)
  }

  const validateForm = (): string | null => {
    const trimmedName = formName.trim()
    const trimmedSlug = formSlug.trim()
    if (trimmedName.length < 2) {
      return 'Category name must be at least 2 characters.'
    }
    if (trimmedName.length > 100) {
      return 'Category name cannot exceed 100 characters.'
    }
    if (!trimmedSlug) {
      return 'Slug is required.'
    }
    if (trimmedSlug.length < 2 || trimmedSlug.length > 100) {
      return 'Slug must be between 2 and 100 characters.'
    }
    if (!SLUG_REGEX.test(trimmedSlug)) {
      return 'Slug can only contain lowercase letters, numbers, and single hyphens (e.g. "electronics" or "home-kitchen").'
    }

    // Client-side instant duplicate check
    const lowerName = trimmedName.toLowerCase()
    const lowerSlug = trimmedSlug.toLowerCase()
    const duplicate = categories.find(
      (c) =>
        (!editingCategory || c.id !== editingCategory.id) &&
        (c.name.toLowerCase() === lowerName || c.slug.toLowerCase() === lowerSlug)
    )
    if (duplicate) {
      return `A category with this ${duplicate.name.toLowerCase() === lowerName ? 'name' : 'slug'} already exists.`
    }

    return null
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    const validationErr = validateForm()
    if (validationErr) {
      setModalError(validationErr)
      return
    }

    setIsSubmitting(true)
    setModalError(null)

    const payload = {
      name: formName.trim(),
      slug: formSlug.trim(),
      description: formDescription.trim() || null,
      image_url: formImageUrl.trim() || null,
    }

    try {
      if (editingCategory) {
        await updateAdminCategory(editingCategory.id, payload)
        setSuccessToast(`Category "${payload.name}" updated successfully.`)
      } else {
        await createAdminCategory(payload)
        setSuccessToast(`Category "${payload.name}" created successfully.`)
      }
      closeModal()
      await fetchCategories()
      window.dispatchEvent(new CustomEvent('markethub:categories-updated'))
    } catch (err) {
      setModalError(err instanceof Error ? err.message : 'An unexpected error occurred while saving the category.')
    } finally {
      setIsSubmitting(false)
    }
  }

  const handleDeleteCategory = (cat: SellerCategory) => {
    // If category has associated products, immediately block deletion and inform user
    if ((cat.product_count ?? 0) > 0) {
      const count = cat.product_count!
      const plural = count === 1 ? '' : 's'
      setActionError(
        `Cannot delete category "${cat.name}" because it contains ${count} associated product${plural}. Please reassign or delete the products first.`
      )
      return
    }

    // Open accessible in-app confirmation dialog instead of native browser popup
    setCategoryToDelete(cat)
  }

  const handleConfirmDelete = async () => {
    if (!categoryToDelete) return
    setIsDeleting(true)
    setActionError(null)
    try {
      await deleteAdminCategory(categoryToDelete.id)
      setSuccessToast(`Category "${categoryToDelete.name}" deleted successfully.`)
      setCategoryToDelete(null)
      await fetchCategories()
      window.dispatchEvent(new CustomEvent('markethub:categories-updated'))
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Failed to delete category.')
    } finally {
      setIsDeleting(false)
    }
  }

  const filteredCategories = useMemo(() => {
    if (!searchTerm.trim()) return categories
    const raw = searchTerm.trim()
    const isExplicitId = raw.startsWith('#')
    const clean = raw.replace(/^#/, '').trim()
    if (!clean) return categories

    if (isExplicitId) {
      return categories.filter((cat) => String(cat.id).includes(clean))
    }

    if (/^\d+$/.test(clean)) {
      return categories.filter((cat) => {
        if (String(cat.id).includes(clean)) return true
        const textWords = `${cat.name} ${cat.slug} ${cat.description || ''}`
          .toLowerCase()
          .split(/[\s,.-]+/)
        return textWords.includes(clean)
      })
    }

    const term = clean.toLowerCase()
    return categories.filter(
      (cat) =>
        cat.name.toLowerCase().includes(term) ||
        cat.slug.toLowerCase().includes(term) ||
        (cat.description && cat.description.toLowerCase().includes(term))
    )
  }, [categories, searchTerm])

  return (
    <div className="admin-categories-tab">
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

      {/* Clean Header Bar */}
      <section className="admin-seller-management" style={{ marginBottom: '1.25rem' }}>
        <div className="admin-seller-management-heading" style={{ alignItems: 'center' }}>
          <div>
            <h2 style={{ margin: 0, fontSize: '1.25rem', fontWeight: 700 }}>
              Category Management <span style={{ fontSize: '0.9rem', fontWeight: 500, color: 'var(--text-muted)' }}>({categories.length})</span>
            </h2>
          </div>
          <button
            type="button"
            className="admin-btn-primary"
            onClick={openCreateModal}
          >
            <span>+ Create Category</span>
          </button>
        </div>
      </section>

      {/* Categories Content Card */}
      <div className="admin-card">
        {/* Toolbar: Search input */}
        <div className="admin-toolbar" style={{ justifyContent: 'space-between', flexWrap: 'wrap', gap: '0.75rem' }}>
          <div className="admin-search-wrap" style={{ maxWidth: '380px', width: '100%' }}>
            <input
              type="text"
              className="admin-search-input"
              placeholder="Search by ID, category name, or slug…"
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
            />
            {searchTerm && (
              <button
                type="button"
                className="admin-search-clear"
                onClick={() => setSearchTerm('')}
                aria-label="Clear search"
              >
                ✕
              </button>
            )}
          </div>
          <div style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>
            Showing {filteredCategories.length} of {categories.length} categories
          </div>
        </div>

        {/* Table / Error / Loading / Empty State */}
        <div className="admin-table-container">
          {error ? (
            <div className="admin-state-box">
              <div
                className="admin-state-icon"
                style={{ backgroundColor: 'var(--status-danger-bg, rgba(239, 68, 68, 0.15))', color: 'var(--status-danger-text)' }}
              >
                <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <circle cx="12" cy="12" r="10" />
                  <line x1="12" y1="8" x2="12" y2="12" />
                  <line x1="12" y1="16" x2="12.01" y2="16" />
                </svg>
              </div>
              <div className="admin-error-title">Failed to Load Categories</div>
              <div className="admin-state-msg">{error}</div>
              <button type="button" className="admin-btn-retry" onClick={fetchCategories}>
                Retry Request
              </button>
            </div>
          ) : isLoading ? (
            <div className="admin-state-box">
              <div
                style={{
                  width: '36px',
                  height: '36px',
                  border: '3px solid var(--border-color)',
                  borderTopColor: 'var(--color-purple, var(--brand-primary, #6366F1))',
                  borderRadius: '50%',
                  animation: 'spin 0.8s linear infinite',
                  marginBottom: '0.5rem',
                }}
              />
              <div className="admin-state-msg">Loading categories from database…</div>
            </div>
          ) : filteredCategories.length === 0 ? (
            <div className="admin-state-box">
              <div
                className="admin-state-icon"
                style={{ backgroundColor: 'var(--bg-muted)', color: 'var(--text-muted)' }}
              >
                <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <path d="M4 9h16M4 15h16M10 3L8 21M16 3l-2 18" />
                </svg>
              </div>
              <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>No Categories Found</div>
              <div className="admin-state-msg">
                {searchTerm
                  ? 'No categories match your search keywords.'
                  : 'No categories exist yet. Click "Create Category" to add one.'}
              </div>
              {searchTerm && (
                <button type="button" className="admin-btn-retry" onClick={() => setSearchTerm('')}>
                  Clear Search
                </button>
              )}
            </div>
          ) : (
            <table className="admin-table">
              <thead>
                <tr>
                  <th style={{ width: '60px' }}>ID</th>
                  <th style={{ width: '60px' }}>Image</th>
                  <th>Category Name</th>
                  <th>Slug</th>
                  <th style={{ width: '130px' }}>Products</th>
                  <th>Description</th>
                  <th style={{ textAlign: 'right', width: '120px' }}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {filteredCategories.map((cat) => (
                  <tr key={cat.id}>
                    <td style={{ fontWeight: 700, color: 'var(--text-muted)' }}>{cat.id}</td>
                    <td>
                      {cat.image_url ? (
                        <img
                          src={cat.image_url}
                          alt={cat.name}
                          style={{
                            width: '36px',
                            height: '36px',
                            objectFit: 'cover',
                            borderRadius: '6px',
                            border: '1px solid var(--border-color)',
                          }}
                          onError={(e) => {
                            ;(e.target as HTMLImageElement).style.display = 'none'
                          }}
                        />
                      ) : (
                        <div
                          style={{
                            width: '36px',
                            height: '36px',
                            borderRadius: '6px',
                            backgroundColor: 'var(--bg-muted)',
                            display: 'flex',
                            alignItems: 'center',
                            justifyContent: 'center',
                            color: 'var(--text-muted)',
                            fontSize: '0.75rem',
                          }}
                        >
                          —
                        </div>
                      )}
                    </td>
                    <td>
                      <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{cat.name}</div>
                    </td>
                    <td>
                      <code
                        style={{
                          backgroundColor: 'var(--bg-secondary)',
                          padding: '0.2rem 0.45rem',
                          borderRadius: '4px',
                          fontSize: '0.8rem',
                          color: 'var(--color-purple, var(--text-primary))',
                        }}
                      >
                        {cat.slug}
                      </code>
                    </td>
                    <td>
                      <span
                        style={{
                          display: 'inline-flex',
                          alignItems: 'center',
                          padding: '0.2rem 0.55rem',
                          borderRadius: '6px',
                          fontSize: '0.78rem',
                          fontWeight: 700,
                          backgroundColor:
                            (cat.product_count ?? 0) > 0
                              ? 'var(--status-success-bg, rgba(52, 211, 153, 0.12))'
                              : 'var(--bg-muted, rgba(156, 163, 175, 0.15))',
                          color: (cat.product_count ?? 0) > 0 ? 'var(--status-success-text)' : 'var(--text-muted)',
                          border: `1px solid ${
                            (cat.product_count ?? 0) > 0
                              ? 'var(--status-success-border, rgba(52, 211, 153, 0.25))'
                              : 'var(--border-subtle, rgba(156, 163, 175, 0.2))'
                          }`,
                        }}
                      >
                        {cat.product_count ?? 0} {(cat.product_count ?? 0) === 1 ? 'product' : 'products'}
                      </span>
                    </td>
                    <td style={{ color: 'var(--text-secondary)', fontSize: '0.85rem', maxWidth: '320px' }}>
                      {cat.description || <span style={{ color: 'var(--text-muted)' }}>No description</span>}
                    </td>
                    <td style={{ textAlign: 'right' }}>
                      <div style={{ display: 'inline-flex', gap: '0.5rem', alignItems: 'center' }}>
                        <button
                          type="button"
                          className="admin-pagination-btn"
                          onClick={() => openEditModal(cat)}
                          title="Edit category details"
                          style={{ padding: '0.35rem 0.85rem' }}
                        >
                          Edit
                        </button>
                        <button
                          type="button"
                          className="admin-pagination-btn"
                          onClick={() => handleDeleteCategory(cat)}
                          title={
                            (cat.product_count ?? 0) > 0
                              ? `Cannot delete: contains ${cat.product_count} product${(cat.product_count ?? 0) === 1 ? '' : 's'}`
                              : 'Delete category'
                          }
                          style={{
                            padding: '0.35rem 0.85rem',
                            color: (cat.product_count ?? 0) > 0 ? 'var(--text-muted)' : 'var(--status-danger-text)',
                            borderColor:
                              (cat.product_count ?? 0) > 0
                                ? 'var(--border-color)'
                                : 'var(--status-danger-border, rgba(239, 68, 68, 0.4))',
                          }}
                        >
                          Delete
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>

      {/* Confirmation Modal for Category Deletion */}
      {categoryToDelete && (
        <div
          className="admin-seller-modal-backdrop"
          role="presentation"
          onMouseDown={(e) => {
            if (e.target === e.currentTarget && !isDeleting) setCategoryToDelete(null)
          }}
        >
          <div
            className="admin-card"
            style={{
              maxWidth: '460px',
              width: '92%',
              margin: 'auto',
              padding: '1.5rem',
              boxShadow: 'var(--admin-shadow-lg, 0 20px 25px -5px rgba(0, 0, 0, 0.2))',
              borderRadius: '12px',
              border: '1px solid var(--border-color)',
              backgroundColor: 'var(--bg-surface, var(--bg-secondary))',
            }}
            role="dialog"
            aria-modal="true"
            aria-labelledby="delete-category-modal-title"
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1rem' }}>
              <h3 id="delete-category-modal-title" style={{ margin: 0, fontSize: '1.15rem', color: 'var(--status-danger-text)' }}>
                Delete Category
              </h3>
              <button
                type="button"
                className="admin-seller-modal-close"
                onClick={() => setCategoryToDelete(null)}
                disabled={isDeleting}
                aria-label="Close dialog"
              >
                ×
              </button>
            </div>
            <p style={{ fontSize: '0.88rem', color: 'var(--text-secondary)', lineHeight: 1.5, margin: '0 0 1.25rem 0' }}>
              Are you sure you want to permanently delete category <strong>"{categoryToDelete.name}"</strong>? This action cannot be undone.
            </p>
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.75rem' }}>
              <button
                type="button"
                className="admin-btn-secondary"
                onClick={() => setCategoryToDelete(null)}
                disabled={isDeleting}
              >
                Cancel
              </button>
              <button
                type="button"
                className="admin-action-btn-reject"
                onClick={handleConfirmDelete}
                disabled={isDeleting}
              >
                {isDeleting ? 'Deleting…' : 'Delete Category'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Create / Edit Category Modal */}
      {isCreateModalOpen && (
        <div
          className="admin-seller-modal-backdrop"
          role="presentation"
          onMouseDown={(e) => {
            if (e.target === e.currentTarget && !isSubmitting) closeModal()
          }}
        >
          <div
            className="admin-card"
            style={{
              maxWidth: '520px',
              width: '92%',
              margin: 'auto',
              padding: '1.75rem',
              boxShadow: 'var(--admin-shadow-lg, 0 25px 50px -12px rgba(0, 0, 0, 0.5))',
              borderRadius: '12px',
              border: '1px solid var(--border-color)',
            }}
            role="dialog"
            aria-modal="true"
            aria-labelledby="category-modal-title"
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1.25rem' }}>
              <h3 id="category-modal-title" style={{ margin: 0, fontSize: '1.2rem', color: 'var(--text-primary)' }}>
                {editingCategory ? `Edit Category ${editingCategory.id}` : 'Create New Category'}
              </h3>
              <button
                type="button"
                className="admin-seller-modal-close"
                onClick={closeModal}
                disabled={isSubmitting}
                aria-label="Close modal"
              >
                ×
              </button>
            </div>

            <AdminNotification
              message={modalError}
              type="error"
              onClose={() => setModalError(null)}
              style={{ marginBottom: '1rem', padding: '0.65rem 0.85rem' }}
            />

            <form onSubmit={handleSubmit}>
              <div style={{ marginBottom: '1rem' }}>
                <label htmlFor="category-form-name" style={{ display: 'block', fontSize: '0.85rem', fontWeight: 600, marginBottom: '0.35rem', color: 'var(--text-primary)' }}>
                  Category Name <span style={{ color: 'var(--status-danger-text)' }}>*</span>
                </label>
                <input
                  id="category-form-name"
                  type="text"
                  value={formName}
                  onChange={(e) => handleNameChange(e.target.value)}
                  placeholder="e.g. Electronics, Clothing, Home & Living"
                  required
                  style={{
                    width: '100%',
                    padding: '0.65rem 0.85rem',
                    borderRadius: '8px',
                    border: '1px solid var(--border-color)',
                    backgroundColor: 'var(--bg-secondary)',
                    color: 'var(--text-primary)',
                    fontSize: '0.875rem',
                    boxSizing: 'border-box',
                  }}
                />
              </div>

              <div style={{ marginBottom: '1rem' }}>
                <label htmlFor="category-form-slug" style={{ display: 'block', fontSize: '0.85rem', fontWeight: 600, marginBottom: '0.35rem', color: 'var(--text-primary)' }}>
                  URL Slug <span style={{ color: 'var(--status-danger-text)' }}>*</span>
                  <span style={{ fontWeight: 400, color: 'var(--text-muted)', marginLeft: '0.5rem', fontSize: '0.78rem' }}>
                    (lowercase alphanumeric and hyphens only)
                  </span>
                </label>
                <input
                  id="category-form-slug"
                  type="text"
                  value={formSlug}
                  onChange={(e) => handleSlugChange(e.target.value)}
                  placeholder="e.g. electronics, home-living"
                  required
                  style={{
                    width: '100%',
                    padding: '0.65rem 0.85rem',
                    borderRadius: '8px',
                    border: '1px solid var(--border-color)',
                    backgroundColor: 'var(--bg-secondary)',
                    color: 'var(--text-primary)',
                    fontSize: '0.875rem',
                    boxSizing: 'border-box',
                    fontFamily: 'monospace',
                  }}
                />
              </div>

              <div style={{ marginBottom: '1rem' }}>
                <label htmlFor="category-form-desc" style={{ display: 'block', fontSize: '0.85rem', fontWeight: 600, marginBottom: '0.35rem', color: 'var(--text-primary)' }}>
                  Description <span style={{ fontWeight: 400, color: 'var(--text-muted)' }}>(Optional)</span>
                </label>
                <textarea
                  id="category-form-desc"
                  value={formDescription}
                  onChange={(e) => setFormDescription(e.target.value)}
                  placeholder="Short merchandising description for storefront navigation"
                  rows={2}
                  style={{
                    width: '100%',
                    padding: '0.65rem 0.85rem',
                    borderRadius: '8px',
                    border: '1px solid var(--border-color)',
                    backgroundColor: 'var(--bg-secondary)',
                    color: 'var(--text-primary)',
                    fontSize: '0.875rem',
                    boxSizing: 'border-box',
                    fontFamily: 'inherit',
                    resize: 'vertical',
                  }}
                />
              </div>

              <div style={{ marginBottom: '1.5rem' }}>
                <label htmlFor="category-form-image" style={{ display: 'block', fontSize: '0.85rem', fontWeight: 600, marginBottom: '0.35rem', color: 'var(--text-primary)' }}>
                  Image URL <span style={{ fontWeight: 400, color: 'var(--text-muted)' }}>(Optional)</span>
                </label>
                <input
                  id="category-form-image"
                  type="url"
                  value={formImageUrl}
                  onChange={(e) => setFormImageUrl(e.target.value)}
                  placeholder="https://example.com/images/category.jpg"
                  style={{
                    width: '100%',
                    padding: '0.65rem 0.85rem',
                    borderRadius: '8px',
                    border: '1px solid var(--border-color)',
                    backgroundColor: 'var(--bg-secondary)',
                    color: 'var(--text-primary)',
                    fontSize: '0.875rem',
                    boxSizing: 'border-box',
                  }}
                />
              </div>

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.75rem' }}>
                <button
                  type="button"
                  className="admin-btn-secondary"
                  onClick={closeModal}
                  disabled={isSubmitting}
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="admin-btn-primary"
                  disabled={isSubmitting}
                >
                  {isSubmitting
                    ? 'Saving…'
                    : editingCategory
                    ? 'Save Changes'
                    : 'Create Category'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  )
}
