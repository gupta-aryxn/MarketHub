export interface SpecEntry {
  key: string
  value: string
}

interface ProductDescriptionSpecsSectionProps {
  descInputId: string
  description: string
  onDescriptionChange: (value: string) => void
  specs: SpecEntry[]
  onSpecsChange: (specs: SpecEntry[]) => void
  disabled?: boolean
}

export function ProductDescriptionSpecsSection({
  descInputId,
  description,
  onDescriptionChange,
  specs,
  onSpecsChange,
  disabled = false,
}: ProductDescriptionSpecsSectionProps) {
  const handleAddSpec = () => {
    if (specs.length >= 12) return
    onSpecsChange([...specs, { key: '', value: '' }])
  }

  const handleUpdateSpec = (index: number, field: 'key' | 'value', val: string) => {
    onSpecsChange(specs.map((item, idx) => (idx === index ? { ...item, [field]: val } : item)))
  }

  const handleRemoveSpec = (index: number) => {
    onSpecsChange(specs.filter((_, idx) => idx !== index))
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '0.55rem' }}>
      <label htmlFor={descInputId} className="seller-form-label" style={{ margin: 0 }}>
        Description
      </label>

      <textarea
        id={descInputId}
        className="seller-form-textarea"
        placeholder="Describe material, dimensions, key features..."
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
