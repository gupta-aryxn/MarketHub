import React, { useState } from 'react'
import { uploadProductImage } from '../../services/sellerService'

interface MultipleImageManagerProps {
  label: string
  images: string[]
  onChange: (images: string[]) => void
  maxImages?: number
  helpText?: string
}

export const MultipleImageManager: React.FC<MultipleImageManagerProps> = ({
  label,
  images,
  onChange,
  maxImages = 10,
  helpText = 'First image is the primary view across listings and search',
}) => {
  const [inputMode, setInputMode] = useState<'upload' | 'url'>('upload')
  const [urlInput, setUrlInput] = useState('')
  const [urlPreview, setUrlPreview] = useState<string | null>(null)
  const [urlLoading, setUrlLoading] = useState(false)
  const [isUploading, setIsUploading] = useState(false)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)

  const handlePreviewUrl = (url: string) => {
    setUrlInput(url)
    setErrorMessage(null)
    const cleaned = url.trim()
    if (!cleaned) {
      setUrlPreview(null)
      return
    }

    const lower = cleaned.toLowerCase()
    if (!lower.startsWith('http://') && !lower.startsWith('https://')) {
      setErrorMessage('Image URL must start with http:// or https://')
      setUrlPreview(null)
      return
    }

    if (['<script', '<html', '<iframe', 'javascript:', 'vbscript:'].some((bad) => lower.includes(bad))) {
      setErrorMessage('Invalid or dangerous image URL detected.')
      setUrlPreview(null)
      return
    }

    setUrlLoading(true)
    const testImg = new Image()
    testImg.onload = () => {
      setUrlPreview(cleaned)
      setUrlLoading(false)
      setErrorMessage(null)
    }
    testImg.onerror = () => {
      setUrlPreview(null)
      setUrlLoading(false)
      setErrorMessage('Could not load image from this URL. Please verify the link is accessible.')
    }
    testImg.src = cleaned
  }

  const handleAddUrlImage = () => {
    const cleaned = urlInput.trim()
    if (!cleaned) return
    if (images.length >= maxImages) {
      setErrorMessage(`You can have at most ${maxImages} images.`)
      return
    }
    if (!urlPreview) {
      setErrorMessage('Please wait for the image preview to load successfully before adding.')
      return
    }
    onChange([...images, cleaned])
    setUrlInput('')
    setUrlPreview(null)
    setErrorMessage(null)
  }

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files
    if (!files || files.length === 0) return
    setErrorMessage(null)

    if (images.length + files.length > maxImages) {
      setErrorMessage(`You can upload at most ${maxImages} images total (currently ${images.length}).`)
      e.target.value = ''
      return
    }

    const allowedTypes = ['image/jpeg', 'image/png', 'image/webp', 'image/gif']
    const fileList = Array.from(files)
    for (const f of fileList) {
      if (!allowedTypes.includes(f.type)) {
        setErrorMessage('Invalid format. Supported formats: JPG, PNG, WebP, GIF.')
        e.target.value = ''
        return
      }
      if (f.size > 5 * 1024 * 1024) {
        setErrorMessage('File size cannot exceed 5MB per image.')
        e.target.value = ''
        return
      }
    }

    setIsUploading(true)
    try {
      const uploadedUrls: string[] = []
      for (const f of fileList) {
        const res = await uploadProductImage(f)
        if (res.image_url) {
          uploadedUrls.push(res.image_url)
        }
      }
      onChange([...images, ...uploadedUrls])
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : 'Failed to upload image.')
    } finally {
      setIsUploading(false)
      e.target.value = ''
    }
  }

  const handleRemoveImage = (indexToRemove: number) => {
    onChange(images.filter((_, idx) => idx !== indexToRemove))
  }

  const handleMoveImage = (index: number, direction: 'up' | 'down') => {
    const targetIndex = direction === 'up' ? index - 1 : index + 1
    if (targetIndex < 0 || targetIndex >= images.length) return
    const updated = [...images]
    const temp = updated[index]
    updated[index] = updated[targetIndex]
    updated[targetIndex] = temp
    onChange(updated)
  }

  return (
    <div style={{ borderTop: '1px solid var(--border-subtle)', paddingTop: '0.85rem' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.45rem' }}>
        <label className="seller-form-label" style={{ fontSize: '0.82rem', margin: 0, fontWeight: 600 }}>
          {label} ({images.length}/{maxImages})
        </label>
        <span style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>
          {helpText}
        </span>
      </div>

      {errorMessage && (
        <div className="seller-form-error" role="alert" style={{ margin: '0 0 0.5rem 0', fontSize: '0.75rem' }}>
          {errorMessage}
        </div>
      )}

      {/* Mode Switcher */}
      <div style={{ display: 'flex', gap: '0.5rem', marginBottom: '0.75rem' }}>
        <button
          type="button"
          onClick={() => {
            setInputMode('upload')
            setErrorMessage(null)
          }}
          style={{
            padding: '0.35rem 0.75rem',
            fontSize: '0.76rem',
            fontWeight: 600,
            borderRadius: '6px',
            border: '1px solid',
            borderColor: inputMode === 'upload' ? 'var(--color-lime, #C8F169)' : 'var(--border-subtle)',
            backgroundColor: inputMode === 'upload' ? 'var(--bg-surface)' : 'transparent',
            color: inputMode === 'upload' ? 'var(--text-primary)' : 'var(--text-muted)',
            cursor: 'pointer',
          }}
        >
          📁 Upload Image
        </button>
        <button
          type="button"
          onClick={() => {
            setInputMode('url')
            setErrorMessage(null)
          }}
          style={{
            padding: '0.35rem 0.75rem',
            fontSize: '0.76rem',
            fontWeight: 600,
            borderRadius: '6px',
            border: '1px solid',
            borderColor: inputMode === 'url' ? 'var(--color-lime, #C8F169)' : 'var(--border-subtle)',
            backgroundColor: inputMode === 'url' ? 'var(--bg-surface)' : 'transparent',
            color: inputMode === 'url' ? 'var(--text-primary)' : 'var(--text-muted)',
            cursor: 'pointer',
          }}
        >
          🔗 Add Image URL
        </button>
      </div>

      {/* Mode 1: Manual File Upload */}
      {inputMode === 'upload' && (
        <div style={{ marginBottom: '0.75rem' }}>
          <label
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: '0.5rem',
              padding: '0.45rem 0.85rem',
              borderRadius: 'var(--radius-md, 8px)',
              border: '1px dashed var(--border-medium, #cbd5e1)',
              backgroundColor: 'var(--bg-surface-hover, #f8fafc)',
              cursor: images.length >= maxImages || isUploading ? 'not-allowed' : 'pointer',
              fontSize: '0.78rem',
              fontWeight: 500,
              color: 'var(--text-primary)',
              opacity: images.length >= maxImages || isUploading ? 0.6 : 1,
            }}
          >
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <rect x="3" y="3" width="18" height="18" rx="2" ry="2" />
              <circle cx="8.5" cy="8.5" r="1.5" />
              <polyline points="21 15 16 10 5 21" />
            </svg>
            {isUploading ? 'Uploading Image...' : '+ Select Image File(s)'}
            <input
              type="file"
              accept="image/jpeg,image/png,image/webp,image/gif"
              multiple
              disabled={images.length >= maxImages || isUploading}
              onChange={handleFileUpload}
              style={{ display: 'none' }}
            />
          </label>
        </div>
      )}

      {/* Mode 2: Direct Image URL */}
      {inputMode === 'url' && (
        <div style={{ marginBottom: '0.75rem', display: 'flex', flexDirection: 'column', gap: '0.45rem' }}>
          <div style={{ display: 'flex', gap: '0.5rem' }}>
            <input
              type="url"
              placeholder="https://example.com/images/item.jpg"
              value={urlInput}
              onChange={(e) => handlePreviewUrl(e.target.value)}
              disabled={images.length >= maxImages}
              style={{
                flex: 1,
                padding: '0.42rem 0.65rem',
                fontSize: '0.8rem',
                borderRadius: '6px',
                border: '1px solid var(--border-medium, #cbd5e1)',
                backgroundColor: 'var(--bg-surface)',
                color: 'var(--text-primary)',
              }}
            />
            <button
              type="button"
              disabled={!urlPreview || urlLoading || images.length >= maxImages}
              onClick={handleAddUrlImage}
              className="seller-btn-secondary"
              style={{
                padding: '0.42rem 0.85rem',
                fontSize: '0.78rem',
                fontWeight: 600,
                whiteSpace: 'nowrap',
              }}
            >
              + Add Image
            </button>
          </div>

          {urlLoading && (
            <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>
              Validating image URL...
            </div>
          )}
          {urlPreview && (
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem', padding: '0.4rem', borderRadius: '6px', backgroundColor: 'var(--bg-surface-hover, #f8fafc)', border: '1px solid var(--border-subtle)' }}>
              <img
                src={urlPreview}
                alt="URL preview"
                style={{ width: '40px', height: '40px', objectFit: 'contain', borderRadius: '4px', backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border-subtle)' }}
              />
              <span style={{ fontSize: '0.74rem', color: '#16a34a', fontWeight: 500 }}>
                ✓ Image verified & ready to add
              </span>
            </div>
          )}
        </div>
      )}

      {/* Thumbnails with Reorder and Delete controls */}
      {images.length > 0 && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(80px, 1fr))', gap: '0.65rem' }}>
          {images.map((imgUrl, idx) => (
            <div
              key={idx}
              style={{
                position: 'relative',
                borderRadius: '8px',
                border: idx === 0 ? '2px solid var(--color-lime, #C8F169)' : '1px solid var(--border-subtle)',
                backgroundColor: 'var(--bg-surface)',
                padding: '3px',
                display: 'flex',
                flexDirection: 'column',
                alignItems: 'center',
                overflow: 'hidden',
              }}
            >
              <div style={{ width: '100%', height: '70px', display: 'flex', alignItems: 'center', justifyContent: 'center', overflow: 'hidden' }}>
                <img
                  src={imgUrl}
                  alt={`Angle ${idx + 1}`}
                  style={{ width: '100%', height: '100%', objectFit: 'contain' }}
                  onError={(e) => {
                    (e.target as HTMLImageElement).src = 'data:image/svg+xml;utf8,<svg xmlns="http://www.w3.org/2000/svg" width="60" height="60" viewBox="0 0 24 24" fill="none" stroke="%2394a3b8" stroke-width="2"><rect x="3" y="3" width="18" height="18" rx="2" ry="2"/><line x1="9" y1="9" x2="15" y2="15"/><line x1="15" y1="9" x2="9" y2="15"/></svg>'
                  }}
                />
              </div>

              {idx === 0 && (
                <span
                  style={{
                    position: 'absolute',
                    top: '2px',
                    left: '2px',
                    backgroundColor: 'var(--color-lime, #C8F169)',
                    color: '#121312',
                    fontSize: '0.62rem',
                    fontWeight: 700,
                    padding: '1px 4px',
                    borderRadius: '4px',
                  }}
                >
                  PRIMARY
                </span>
              )}

              {/* Reorder and Delete Toolbar */}
              <div
                style={{
                  display: 'flex',
                  width: '100%',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  marginTop: '3px',
                  padding: '0 2px',
                }}
              >
                <div style={{ display: 'flex', gap: '2px' }}>
                  <button
                    type="button"
                    disabled={idx === 0}
                    onClick={() => handleMoveImage(idx, 'up')}
                    title="Move Earlier"
                    style={{
                      border: 'none',
                      background: 'none',
                      color: 'var(--text-primary)',
                      cursor: idx === 0 ? 'default' : 'pointer',
                      opacity: idx === 0 ? 0.3 : 0.85,
                      padding: '1px 3px',
                      fontSize: '0.75rem',
                      lineHeight: 1,
                    }}
                  >
                    ◀
                  </button>
                  <button
                    type="button"
                    disabled={idx === images.length - 1}
                    onClick={() => handleMoveImage(idx, 'down')}
                    title="Move Later"
                    style={{
                      border: 'none',
                      background: 'none',
                      color: 'var(--text-primary)',
                      cursor: idx === images.length - 1 ? 'default' : 'pointer',
                      opacity: idx === images.length - 1 ? 0.3 : 0.85,
                      padding: '1px 3px',
                      fontSize: '0.75rem',
                      lineHeight: 1,
                    }}
                  >
                    ▶
                  </button>
                </div>
                <button
                  type="button"
                  onClick={() => handleRemoveImage(idx)}
                  title="Remove image"
                  style={{
                    border: 'none',
                    background: 'none',
                    color: '#EF4444',
                    cursor: 'pointer',
                    padding: '1px 3px',
                    fontSize: '0.85rem',
                    lineHeight: 1,
                  }}
                >
                  ×
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
