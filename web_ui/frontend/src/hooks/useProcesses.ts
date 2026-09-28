import { useCallback, useEffect, useState } from 'react'
import { dashboardApi } from '../lib/api'
import type { ProcessInventory } from '../types'

/**
 * Live process metrics. Polled on a short interval rather than pushed, because
 * these are OS-level numbers with no meaningful change event to key on.
 */
export function useProcesses(intervalMs = 3000) {
  const [data, setData] = useState<ProcessInventory | null>(null)
  const [error, setError] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    try {
      const res = await dashboardApi.processes()
      setData(res.data)
      setError(null)
    } catch {
      setError('process metrics unavailable')
    }
  }, [])

  useEffect(() => {
    refresh()
    const id = setInterval(refresh, intervalMs)
    return () => clearInterval(id)
  }, [refresh, intervalMs])

  return { data, error, refresh }
}
