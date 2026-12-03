import { useState } from 'react'
import { generateSellerListingDraft } from '../../services/sellerService'
import type { SellerAIListingResponse } from '../../types'

export interface SpecEntry {
  key: string
  value: string
}

interface AIListingGeneratorSectionProps {
  descInputId: string
  productTitle: string
  categoryId: number
  categoryName?: string
  description: string
  onDescriptionChange: (value: string) => void
  specs: SpecEntry[]
  onSpecsChange: (specs: SpecEntry[]) => void
  disabled?: boolean
}

export function AIListingGeneratorSection({
  descInputId,
  productTitle,
  categoryId,
  categoryName,
  description,
  onDescriptionChange,
  specs,
  onSpecsChange,
  disabled = false,
}: AIListingGeneratorSectionProps) {
  const [showAiInputs, setShowAiInputs] = useState(false)
  const [brandOrMaterial, setBrandOrMaterial] = useState('')
  const [notes, setNotes] = useState('')
  const [tone, setTone] = useState<'balanced' | 'premium' | 'concise' | 'technical'>('balanced')
  const [isGenerating, setIsGenerating] = useState(false)
  const [aiError, setAiError] = useState<string | null>(null)
  const [aiMeta, setAiMeta] = useState<Pick<
    SellerAIListingResponse,
    'validation_status' | 'warnings' | 'errors' | 'provider' | 'is_fallback'
  > | null>(null)

  const canGenerate = productTitle.trim().length >= 2 && !isGenerating && !disabled

  const handleGenerate = async () => {
    if (!canGenerate) return
    setIsGenerating(true)
    setAiError(null)

    const existingSpecsObj: Record<string, string> = {}
    for (const item of specs) {
      if (item.key.trim() && item.value.trim()) {
        existingSpecsObj[item.key.trim()] = item.value.trim()
      }
    }

    try {
      const res = await generateSellerListingDraft({
        title: productTitle.trim(),
        category_id: categoryId,
        category_name: categoryName,
        brand_or_material: brandOrMaterial.trim() || undefined,
        notes: notes.trim() || undefined,
        existing_description: description.trim() || undefined,
        tone,
        existing_specifications: existingSpecsObj,
      })

      onDescriptionChange(res.description)
      const nextSpecs: SpecEntry[] = Object.entries(res.specifications || {}).map(([key, value]) => ({
        key,
        value: String(value),
      }))
      if (nextSpecs.length > 0) {
        onSpecsChange(nextSpecs)
      }
      setAiMeta({
        validation_status: res.validation_status,
        warnings: res.warnings || [],
        errors: res.errors || [],
        provider: res.provider,
        is_fallback: res.is_fallback,
      })
    } catch (err) {
      setAiError(err instanceof Error ? err.message : 'Failed to generate AI listing draft.')
    } finally {
      setIsGenerating(false)
    }
  }

  const handleAddSpec = () => {
    onSpecsChange([...specs, { key: '', value: '' }])
  }

  const handleUpdateSpec = (index: number, field: 'key' | 'value', val: string) => {
    const updated = specs.map((item, idx) => (idx === index ? { ...item, [field]: val } : item))
    onSpecsChange(updated)
  }

  const handleRemoveSpec = (index: number) => {
    onSpecsChange(specs.filter((_, idx) => idx !== index))
  }

  const badgeColors: Record<string, { bg: string; color: string; border: string }> = {
    PASSED: { bg: '#ECFDF5', color: '#065F46', border: '#A7F3D0' },
    WARNING: { bg: '#FFFBEB', color: '#92400E', border: '#FDE68A' },
    FAILED: { bg: '#FEF2F2', color: '#991B1B', border: '#FECACA' },
  }
  const activeBadge = aiMeta ? badgeColors[aiMeta.validation_status] || badgeColors.WARNING : null

  return (
    <div className="seller-form-group" style={{ display: 'flex', flexDirection: 'column', gap: '0.65rem' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap' }}>
        <label htmlFor={descInputId} className="seller-form-label" style={{ margin: 0 }}>
          Product Description
        </label>
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', flexWrap: 'wrap' }}>
          <select
            aria-label="AI Description Tone"
            className="seller-form-select"
            style={{ padding: '0.25rem 0.45rem', fontSize: '0.75rem', width: 'auto' }}
            value={tone}
            onChange={(e) => setTone(e.target.value as 'balanced' | 'premium' | 'concise' | 'technical')}
            disabled={disabled || isGenerating}
          >
            <option value="balanced">Tone: Standard</option>
            <option value="premium">Tone: Premium</option>
            <option value="concise">Tone: Concise</option>
            <option value="technical">Tone: Technical</option>
          </select>
          <button
            type="button"
            className="seller-btn-secondary"
            style={{ padding: '0.28rem 0.6rem', fontSize: '0.76rem' }}
            onClick={() => setShowAiInputs((prev) => !prev)}
            disabled={disabled || isGenerating}
          >
            {showAiInputs ? 'Hide AI Notes' : '+ Brand / Notes'}
          </button>
          <button
            type="button"
            className="seller-btn-primary"
            style={{ padding: '0.3rem 0.7rem', fontSize: '0.78rem' }}
            onClick={() => void handleGenerate()}
            disabled={!canGenerate}
            title={productTitle.trim().length < 2 ? 'Enter a product name first' : 'Generate or improve description & specifications draft'}
          >
            {isGenerating ? 'Generating...' : description.trim() ? '✨ Improve with AI' : '✨ Generate with AI'}
          </button>
        </div>
      </div>

      {showAiInputs && (
        <div
          style={{
            display: 'grid',
            gridTemplateColumns: '1fr 1fr',
            gap: '0.6rem',
            padding: '0.65rem',
            borderRadius: '8px',
            backgroundColor: 'var(--bg-secondary, #F8FAFC)',
            border: '1px solid var(--border-color, #E2E8F0)',
          }}
        >
          <div>
            <label className="seller-form-label" style={{ fontSize: '0.75rem' }}>
              Brand / Material (optional)
            </label>
            <input
              type="text"
              className="seller-form-input"
              placeholder="e.g. 100% Cotton, Handcrafted Brass"
              value={brandOrMaterial}
              onChange={(e) => setBrandOrMaterial(e.target.value)}
              disabled={disabled || isGenerating}
            />
          </div>
          <div>
            <label className="seller-form-label" style={{ fontSize: '0.75rem' }}>
              Rough Notes / Highlights (optional)
            </label>
            <input
              type="text"
              className="seller-form-input"
              placeholder="e.g. Machine washable, 500ml capacity, gift box"
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              disabled={disabled || isGenerating}
            />
          </div>
        </div>
      )}

      {aiError && (
        <div style={{ fontSize: '0.78rem', color: '#B91C1C', background: '#FEF2F2', padding: '0.45rem 0.65rem', borderRadius: '6px' }}>
          {aiError}
        </div>
      )}

      {aiMeta && activeBadge && (
        <div
          style={{
            display: 'flex',
            flexDirection: 'column',
            gap: '0.25rem',
            padding: '0.5rem 0.65rem',
            borderRadius: '6px',
            backgroundColor: activeBadge.bg,
            color: activeBadge.color,
            border: `1px solid ${activeBadge.border}`,
            fontSize: '0.76rem',
          }}
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontWeight: 600 }}>
            <span>AI Grounding Check: {aiMeta.validation_status}</span>
            <span style={{ fontWeight: 400, opacity: 0.85 }}>
              {aiMeta.is_fallback ? 'Grounded Fallback' : `AI (${aiMeta.provider})`} · Draft only — review before saving
            </span>
          </div>
          {[...aiMeta.errors, ...aiMeta.warnings].map((msg, idx) => (
            <div key={idx} style={{ fontSize: '0.74rem' }}>
              • {msg}
            </div>
          ))}
        </div>
      )}

      <textarea
        id={descInputId}
        className="seller-form-textarea"
        placeholder="Describe material, dimensions, key features, or click 'Generate with AI'..."
        maxLength={1000}
        value={description}
        onChange={(e) => onDescriptionChange(e.target.value)}
        disabled={disabled}
      />
      <div style={{ display: 'flex', justifyContent: 'flex-end', fontSize: '0.72rem', color: 'var(--text-muted, #64748B)', marginTop: '-0.35rem' }}>
        {description.length}/1000 characters
      </div>

      {/* Structured Specifications Editor */}
      <div style={{ display: 'flex', flexDirection: 'column', gap: '0.4rem', marginTop: '0.25rem' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <span className="seller-form-label" style={{ margin: 0, fontSize: '0.82rem' }}>
            Specifications ({specs.length})
          </span>
          <button
            type="button"
            className="seller-btn-secondary"
            style={{ padding: '0.22rem 0.55rem', fontSize: '0.75rem' }}
            onClick={handleAddSpec}
            disabled={disabled || specs.length >= 12}
          >
            + Add Spec
          </button>
        </div>
        {specs.map((spec, idx) => (
          <div key={idx} style={{ display: 'grid', gridTemplateColumns: '1fr 1.3fr auto', gap: '0.45rem', alignItems: 'center' }}>
            <input
              type="text"
              className="seller-form-input"
              placeholder="Key (e.g. Material)"
              value={spec.key}
              onChange={(e) => handleUpdateSpec(idx, 'key', e.target.value)}
              disabled={disabled}
            />
            <input
              type="text"
              className="seller-form-input"
              placeholder="Value (e.g. Pure Cotton)"
              value={spec.value}
              onChange={(e) => handleUpdateSpec(idx, 'value', e.target.value)}
              disabled={disabled}
            />
            <button
              type="button"
              className="seller-btn-secondary"
              style={{ padding: '0.35rem 0.55rem', fontSize: '0.75rem' }}
              onClick={() => handleRemoveSpec(idx)}
              disabled={disabled}
              aria-label={`Remove specification ${spec.key || idx + 1}`}
            >
              ✕
            </button>
          </div>
        ))}
      </div>
    </div>
  )
}
