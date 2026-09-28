import { useState, useEffect, useCallback } from 'react'
import { topicsApi, analyticsApi } from '../lib/api'
import { Topic } from '../types'

export function useTopics(
  filters?: { status?: string; niche?: string; limit?: number; offset?: number },
  pollMs?: number,
) {
  const [topics, setTopics] = useState<Topic[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [total, setTotal] = useState(0)

  // Depend on a stable key of the filter *values*. Callers pass an object
  // literal, so depending on the object itself changes identity every render,
  // which re-created the callback, re-fired the effect and refetched forever.
  const { status, niche, limit, offset } = filters ?? {}
  const filterKey = `${status ?? ''}|${niche ?? ''}|${limit ?? ''}|${offset ?? ''}`

  const fetchTopics = useCallback(async (quiet = false) => {
    // Only show the blocking spinner on the first load; later refreshes keep
    // the current rows on screen instead of flashing "Loading…".
    if (!quiet) setLoading(true)
    try {
      const response = await topicsApi.list({ status, niche, limit, offset })
      setTopics(response.data.topics)
      setTotal(response.data.total)
      setError(null)
    } catch {
      setError('Failed to fetch topics')
    } finally {
      setLoading(false)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filterKey])

  useEffect(() => {
    fetchTopics()
  }, [fetchTopics])

  useEffect(() => {
    if (!pollMs) return
    const id = setInterval(() => fetchTopics(true), pollMs)
    return () => clearInterval(id)
  }, [fetchTopics, pollMs])

  const createTopic = async (data: { niche: string; topic_text: string; platforms?: string[]; caption_position?: string; voice?: string | null; require_approval?: boolean }) => {
    const response = await topicsApi.create(data)
    await fetchTopics(true)
    return response.data
  }

  const retryTopic = async (id: string) => {
    await topicsApi.retry(id)
    await fetchTopics(true)
  }

  const deleteTopic = async (id: string) => {
    await topicsApi.delete(id)
    await fetchTopics(true)
  }

  // Exposed without the quiet flag so it can be passed straight to onClick.
  const refetch = useCallback(() => fetchTopics(true), [fetchTopics])

  return { topics, loading, error, total, createTopic, retryTopic, deleteTopic, refetch }
}

export function useAnalytics() {
  const [summary, setSummary] = useState<any>(null)
  const [timeseries, setTimeseries] = useState<any>(null)
  const [loading, setLoading] = useState(true)

  const fetchAnalytics = async () => {
    try {
      const [summaryRes, timeseriesRes] = await Promise.all([
        analyticsApi.summary(),
        analyticsApi.timeseries(30),
      ])
      setSummary(summaryRes.data)
      setTimeseries(timeseriesRes.data)
    } catch (err) {
      console.error('Failed to fetch analytics:', err)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    fetchAnalytics()
  }, [])

  return { summary, timeseries, loading, refetch: fetchAnalytics }
}