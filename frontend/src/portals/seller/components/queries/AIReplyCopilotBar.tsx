import { useState } from 'react'
import { draftSellerReply } from '../../services/sellerService'
import type { SellerAIDraftReplyResponse, SellerReplyTone } from '../../types'

interface AIReplyCopilotBarProps {
  targetType: 'inquiry' | 'review'
  targetId: number
  defaultTone?: SellerReplyTone
  existingDraft?: string
  disabled?: boolean
  onDraftReady: (draftText: string) => void
}

export function AIReplyCopilotBar({
  targetType,
  targetId,
  defaultTone = 'professional',
  existingDraft = '',
  disabled = false,
  onDraftReady,
}: AIReplyCopilotBarProps) {
  const [tone, setTone] = useState<SellerReplyTone>(defaultTone)
  const [isDrafting, setIsDrafting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [meta, setMeta] = useState<Pick<
    SellerAIDraftReplyResponse,
    'grounded_sources' | 'provider' | 'is_fallback'
  > | null>(null)

  const handleDraft = async () => {
    if (isDrafting || disabled) return
    setIsDrafting(true)
    setError(null)
    try {
      const res = await draftSellerReply({
        target_type: targetType,
        target_id: targetId,
        tone,
        existing_draft: existingDraft.trim() || undefined,
      })
      onDraftReady(res.draft_reply)
      setMeta({
        grounded_sources: res.grounded_sources || [],
        provider: res.provider,
        is_fallback: res.is_fallback,
      })
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not draft AI reply.')
    } finally {
      setIsDrafting(false)
    }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '0.35rem', marginBottom: '0.5rem' }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '0.5rem', flexWrap: 'wrap' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', flexWrap: 'wrap' }}>
          <select
            aria-label="AI Reply Tone"
            className="seller-form-select"
            style={{ padding: '0.24rem 0.45rem', fontSize: '0.75rem', width: 'auto' }}
            value={tone}
            onChange={(e) => setTone(e.target.value as SellerReplyTone)}
            disabled={disabled || isDrafting}
          >
            <option value="professional">Tone: Professional</option>
            <option value="friendly">Tone: Friendly</option>
            <option value="apologetic">Tone: Apologetic</option>
          </select>
          <button
            type="button"
            className="seller-btn-secondary"
            style={{ padding: '0.28rem 0.65rem', fontSize: '0.76rem', fontWeight: 600 }}
            onClick={() => void handleDraft()}
            disabled={disabled || isDrafting}
          >
            {isDrafting ? 'Drafting...' : existingDraft.trim() ? '✨ Improve Reply' : '✨ Draft AI Reply'}
          </button>
        </div>
        {meta && (
          <span style={{ fontSize: '0.72rem', color: 'var(--text-muted, #64748B)' }}>
            {meta.is_fallback ? 'Grounded Fallback' : `AI (${meta.provider})`}
            {meta.grounded_sources.length > 0 ? ` · Grounded in: ${meta.grounded_sources.join(', ')}` : ''}
          </span>
        )}
      </div>
      {error && (
        <div style={{ fontSize: '0.75rem', color: '#B91C1C' }}>
          {error}
        </div>
      )}
    </div>
  )
}
