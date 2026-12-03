import { useState } from 'react'
import { askProductAI } from '../../services/productService'
import type { ProductAskAIResponse } from '../../types/product'

interface AskProductAIProps {
  productId: number
  productName: string
}

export function AskProductAI({ productId, productName }: AskProductAIProps) {
  const [question, setQuestion] = useState('')
  const [isLoading, setIsLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<ProductAskAIResponse | null>(null)

  const submitQuestion = async (qText: string) => {
    const trimmed = qText.trim()
    if (trimmed.length < 2 || isLoading) return

    setQuestion(trimmed)
    setIsLoading(true)
    setError(null)
    try {
      const res = await askProductAI(productId, trimmed)
      setResult(res)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to get AI response right now.')
    } finally {
      setIsLoading(false)
    }
  }

  return (
    <section className="pdp-section pdp-ask-ai-section" aria-labelledby="pdp-ask-ai-heading">
      <div className="pdp-ask-ai-card">
        <div className="pdp-ask-ai-header">
          <div>
            <span className="pdp-ai-eyebrow">Grounded Product Assistant</span>
            <h2 id="pdp-ask-ai-heading" className="pdp-section-title" style={{ margin: '0.2rem 0 0' }}>
              Ask AI About This Product
            </h2>
            <p className="pdp-section-subtitle" style={{ marginTop: '0.2rem' }}>
              Instant answers grounded in {productName}&rsquo;s specs, policy, and verified buyer reviews.
            </p>
          </div>
        </div>

        <form
          className="pdp-ask-ai-form"
          style={{ marginTop: '1rem' }}
          onSubmit={(e) => {
            e.preventDefault()
            submitQuestion(question)
          }}
        >
          <input
            type="text"
            className="pdp-ask-ai-input"
            placeholder="Ask AI about this product..."
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            maxLength={500}
            aria-label="Ask AI about this product"
            disabled={isLoading}
          />
          <button
            type="submit"
            className="pdp-ask-ai-submit"
            disabled={isLoading || question.trim().length < 2}
          >
            {isLoading ? 'Thinking…' : 'Ask AI'}
          </button>
        </form>

        {error && (
          <div className="pdp-ask-ai-error" role="alert">
            {error}
          </div>
        )}

        {result && !error && (
          <div className="pdp-ask-ai-answer-box">
            <div className="pdp-ask-ai-q">Q: {result.question}</div>
            <div className="pdp-ask-ai-a">{result.answer}</div>
            {result.grounded_sources.length > 0 && (
              <div className="pdp-ask-ai-sources">
                <span>Grounded in:</span>
                {result.grounded_sources.map((src) => (
                  <span key={src} className="pdp-ask-ai-source-pill">
                    {src}
                  </span>
                ))}
              </div>
            )}
          </div>
        )}
      </div>
    </section>
  )
}
