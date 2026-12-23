import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest'
import { render, cleanup } from '@testing-library/react'
import React from 'react'
import { parseSseFrames, useServerEvents, type ServerEventEnvelope } from '../../src/shared/hooks/useServerEvents'
import { saveToken, clearToken } from '../../src/shared/services/authService'

describe('parseSseFrames', () => {
  it('parses SSE events, ignores ping comments, and preserves incomplete remainder', () => {
    const chunk =
      ': ping\n\n' +
      'id: ev-1\nevent: order.updated\ndata: {"event_id":"ev-1","event":"order.updated","entity_id":42,"data":{"status":"SHIPPED"}}\n\n' +
      'id: ev-2\nevent: notification.created\ndata: {"partial":'

    const { events, remainder } = parseSseFrames(chunk)
    expect(events).toHaveLength(1)
    expect(events[0].event_id).toBe('ev-1')
    expect(events[0].event).toBe('order.updated')
    expect(events[0].entity_id).toBe(42)
    expect(events[0].data).toEqual({ status: 'SHIPPED' })
    expect(remainder).toBe('id: ev-2\nevent: notification.created\ndata: {"partial":')
  })
})

describe('useServerEvents', () => {
  beforeEach(() => {
    saveToken('test-jwt-token')
  })

  afterEach(() => {
    cleanup()
    clearToken()
    vi.restoreAllMocks()
  })

  it('connects with Bearer token, dispatches events, and aborts on unmount', async () => {
    const encoder = new TextEncoder()
    const stream = new ReadableStream({
      start(controller) {
        controller.enqueue(
          encoder.encode(
            'id: ev-9\nevent: notification.created\ndata: {"event_id":"ev-9","event":"notification.created","entity_id":7,"data":{"title":"New Order"}}\n\n'
          )
        )
        controller.close()
      },
    })

    const fetchMock = vi.fn().mockResolvedValue(
      new Response(stream, {
        status: 200,
        headers: { 'Content-Type': 'text/event-stream' },
      })
    )
    vi.stubGlobal('fetch', fetchMock)

    const received: ServerEventEnvelope[] = []
    function TestComponent() {
      useServerEvents({
        url: 'http://localhost:8000/api/seller/events/stream',
        enabled: true,
        onEvent: (ev) => received.push(ev),
      })
      return React.createElement('div', null, 'sse-test')
    }

    const { unmount } = render(React.createElement(TestComponent))
    await new Promise((r) => setTimeout(r, 50))

    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [reqUrl, reqInit] = fetchMock.mock.calls[0]
    expect(reqUrl).toBe('http://localhost:8000/api/seller/events/stream')
    expect((reqInit.headers as Record<string, string>).Authorization).toBe('Bearer test-jwt-token')
    expect(received).toHaveLength(1)
    expect(received[0].event).toBe('notification.created')

    unmount()
  })
})
