import { useCallback, useEffect, useRef, useState } from 'react'
import { dashboardApi, createWebSocket } from '../lib/api'
import type { DashboardPayload, HealthResponse } from '../types'

/**
 * Live dashboard data.
 *
 * The WebSocket pushes a full payload whenever the backend's change-token moves,
 * so we merge rather than refetch. A slow poll is kept as a safety net so the
 * UI still recovers if the socket silently dies.
 */
export function useDashboard() {
  const [data, setData] = useState<DashboardPayload | null>(null)
  const [health, setHealth] = useState<HealthResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [connected, setConnected] = useState(false)
  const socketRef = useRef<WebSocket | null>(null)

  const mergeLive = useCallback((incoming: Partial<DashboardPayload>) => {
    setData(prev => (prev ? { ...prev, ...incoming } : (incoming as DashboardPayload)))
  }, [])

  const refetch = useCallback(async () => {
    try {
      const [dash, hlth] = await Promise.all([dashboardApi.all(), dashboardApi.health()])
      setData(dash.data)
      setHealth(hlth.data)
      setError(null)
    } catch (e) {
      setError('Cannot reach the API')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    refetch()
    const poll = setInterval(refetch, 30000)
    return () => clearInterval(poll)
  }, [refetch])

  useEffect(() => {
    let closed = false
    let retry: ReturnType<typeof setTimeout>
    let attempt = 0

    const connect = () => {
      const ws = createWebSocket()
      socketRef.current = ws

      ws.onopen = () => {
        attempt = 0
        if (!closed) setConnected(true)
      }
      ws.onmessage = ev => {
        try {
          const msg = JSON.parse(ev.data)
          if (msg?.type === 'dashboard') mergeLive(msg)
        } catch {
          /* ignore malformed frame */
        }
      }
      ws.onclose = () => {
        if (closed) return
        setConnected(false)
        // Exponential backoff, capped. Without this, every open tab retries every
        // 3s and stampedes an API that is still starting up.
        attempt += 1
        const delay = Math.min(30000, 1000 * 2 ** Math.min(attempt, 5))
        retry = setTimeout(connect, delay)
      }
      ws.onerror = () => ws.close()
    }

    connect()
    return () => {
      closed = true
      clearTimeout(retry)
      socketRef.current?.close()
    }
  }, [mergeLive])

  return { data, health, loading, error, connected, refetch }
}
