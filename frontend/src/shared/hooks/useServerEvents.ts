import { useEffect, useRef } from 'react'
import { getToken, handleSessionExpired, refreshAccessToken } from '../services/authService'

export interface ServerEventEnvelope {
  event_id?: string
  event: string
  entity_id?: number | string
  data?: Record<string, unknown>
  created_at?: string
}

/**
 * Pure parser for incremental SSE text chunks.
 * Returns parsed event envelopes and any remaining incomplete frame buffer.
 */
export function parseSseFrames(
  buffer: string
): { events: ServerEventEnvelope[]; remainder: string } {
  const normalized = buffer.replace(/\r\n/g, '\n')
  const parts = normalized.split('\n\n')
  const remainder = parts.pop() ?? ''
  const events: ServerEventEnvelope[] = []

  for (const block of parts) {
    const trimmed = block.trim()
    if (!trimmed) continue

    let eventName = 'message'
    let eventId: string | undefined
    const dataLines: string[] = []

    for (const line of block.split('\n')) {
      if (!line || line.startsWith(':')) continue
      if (line.startsWith('id:')) {
        eventId = line.slice(3).trim()
      } else if (line.startsWith('event:')) {
        eventName = line.slice(6).trim()
      } else if (line.startsWith('data:')) {
        dataLines.push(line.slice(5).trim())
      }
    }

    if (dataLines.length === 0) continue
    const rawData = dataLines.join('\n')
    try {
      const parsed = JSON.parse(rawData) as Record<string, unknown>
      events.push({
        event_id: (parsed.event_id as string | undefined) ?? eventId,
        event: (parsed.event as string | undefined) ?? eventName,
        entity_id: parsed.entity_id as number | string | undefined,
        data: (parsed.data as Record<string, unknown> | undefined) ?? parsed,
        created_at: parsed.created_at as string | undefined,
      })
    } catch {
      events.push({
        event_id: eventId,
        event: eventName,
        data: { raw: rawData },
      })
    }
  }

  return { events, remainder }
}

export interface UseServerEventsOptions {
  url: string | null
  enabled?: boolean
  onEvent: (event: ServerEventEnvelope) => void
}

/**
 * Authenticated fetch-based SSE hook using ReadableStream + AbortController.
 * Sends Authorization: Bearer <token>, ignores `: ping` heartbeats,
 * deduplicates by event_id, and reconnects with exponential backoff.
 */
export function useServerEvents({ url, enabled = true, onEvent }: UseServerEventsOptions): void {
  const onEventRef = useRef(onEvent)
  useEffect(() => {
    onEventRef.current = onEvent
  }, [onEvent])

  useEffect(() => {
    if (!enabled || !url) return
    const token = getToken()
    if (!token) return

    let isDisposed = false
    let activeController: AbortController | null = null
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null
    let backoffMs = 1000
    let currentToken: string | null = token
    const seenEventIds = new Set<string>()

    const connect = async () => {
      if (isDisposed || !currentToken) return
      const controller = new AbortController()
      activeController = controller

      try {
        let response = await fetch(url, {
          method: 'GET',
          headers: {
            Authorization: `Bearer ${currentToken}`,
            Accept: 'text/event-stream',
          },
          signal: controller.signal,
        })

        if (response.status === 401 && !isDisposed) {
          const refreshed = await refreshAccessToken()
          if (!refreshed) {
            isDisposed = true
            handleSessionExpired('Your session has expired. Please sign in again.')
            return
          }
          currentToken = refreshed
          response = await fetch(url, {
            method: 'GET',
            headers: {
              Authorization: `Bearer ${currentToken}`,
              Accept: 'text/event-stream',
            },
            signal: controller.signal,
          })
          if (response.status === 401) {
            isDisposed = true
            handleSessionExpired('Your session has expired. Please sign in again.')
            return
          }
        }

        if (!response.ok || !response.body) {
          throw new Error(`SSE connection failed (${response.status})`)
        }

        backoffMs = 1000
        const reader = response.body.getReader()
        const decoder = new TextDecoder()
        let buffer = ''

        while (!isDisposed) {
          const { done, value } = await reader.read()
          if (done) break
          buffer += decoder.decode(value, { stream: true })
          const { events, remainder } = parseSseFrames(buffer)
          buffer = remainder

          for (const ev of events) {
            if (ev.event_id) {
              if (seenEventIds.has(ev.event_id)) continue
              seenEventIds.add(ev.event_id)
              if (seenEventIds.size > 500) seenEventIds.clear()
            }
            onEventRef.current(ev)
          }
        }
      } catch {
        // Reconnect with exponential backoff unless unmounted/aborted
      }

      if (!isDisposed) {
        const delay = Math.min(30000, backoffMs + Math.floor(Math.random() * 400))
        backoffMs = Math.min(30000, backoffMs * 2)
        reconnectTimer = setTimeout(() => {
          void connect()
        }, delay)
      }
    }

    void connect()

    return () => {
      isDisposed = true
      if (reconnectTimer) clearTimeout(reconnectTimer)
      if (activeController) activeController.abort()
    }
  }, [url, enabled])
}
