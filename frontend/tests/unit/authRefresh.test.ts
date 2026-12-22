import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest'
import {
  authorizedFetch,
  clearToken,
  getToken,
  refreshAccessToken,
  saveToken,
} from '../../src/shared/services/authService'

describe('authService silent refresh', () => {
  beforeEach(() => {
    clearToken()
    vi.restoreAllMocks()
  })

  afterEach(() => {
    clearToken()
    vi.restoreAllMocks()
  })

  it('deduplicates concurrent refreshAccessToken calls (single-flight)', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ access_token: 'fresh-jwt', token_type: 'bearer' }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    )
    vi.stubGlobal('fetch', fetchMock)

    const [t1, t2, t3] = await Promise.all([
      refreshAccessToken(),
      refreshAccessToken(),
      refreshAccessToken(),
    ])

    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(t1).toBe('fresh-jwt')
    expect(t2).toBe('fresh-jwt')
    expect(t3).toBe('fresh-jwt')
    expect(getToken()).toBe('fresh-jwt')
  })

  it('retries once on 401 with refreshed token in authorizedFetch', async () => {
    saveToken('expired-jwt')
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ detail: 'Expired' }), { status: 401 }))
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ access_token: 'rotated-jwt' }), { status: 200 })
      )
      .mockResolvedValueOnce(new Response(JSON.stringify({ ok: true }), { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)

    const res = await authorizedFetch('http://127.0.0.1:8000/api/orders')
    expect(res.status).toBe(200)
    expect(fetchMock).toHaveBeenCalledTimes(3)
    expect(getToken()).toBe('rotated-jwt')
  })
})
