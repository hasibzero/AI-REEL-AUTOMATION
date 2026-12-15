import { useCallback, useEffect, useState } from 'react'
import { llmApi } from '../lib/api'
import type { QuotaInfo } from '../types'

/** Gemini quota guard state. Polled slowly; usage only moves per script job. */
export function useQuota(intervalMs = 15000) {
  const [quota, setQuota] = useState<QuotaInfo | null>(null)
  const [error, setError] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    try {
      const res = await llmApi.quota()
      setQuota(res.data)
      setError(null)
    } catch {
      setError('quota unavailable')
    }
  }, [])

  useEffect(() => {
    refresh()
    const id = setInterval(refresh, intervalMs)
    return () => clearInterval(id)
  }, [refresh, intervalMs])

  const save = useCallback(async (data: { daily_limit?: number; enabled?: boolean; kilo_enabled?: boolean; groq_enabled?: boolean }) => {
    const res = await llmApi.update(data)
    setQuota(res.data)
  }, [])

  const reset = useCallback(async () => {
    const res = await llmApi.reset()
    setQuota(res.data)
  }, [])

  return { quota, error, refresh, save, reset }
}
