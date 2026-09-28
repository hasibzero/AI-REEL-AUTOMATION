import { useState, useEffect, useCallback } from 'react'
import { topicsApi, analyticsApi } from '../lib/api'
import { Topic } from '../types'

export function useTopics(filters?: { status?: string; niche?: string; limit?: number; offset?: number }) {
  const [topics, setTopics] = useState<Topic[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [total, setTotal] = useState(0)

  const fetchTopics = useCallback(async () => {
    try {
      setLoading(true)
      const response = await topicsApi.list(filters)
      setTopics(response.data.topics)
      setTotal(response.data.total)
    } catch (err) {
      setError('Failed to fetch topics')
    } finally {
      setLoading(false)
    }
  }, [filters])

  useEffect(() => {
    fetchTopics()
  }, [fetchTopics])

  const createTopic = async (data: { niche: string; topic_text: string; platforms?: string[]; caption_position?: string; voice?: string | null }) => {
    const response = await topicsApi.create(data)
    await fetchTopics()
    return response.data
  }

  const retryTopic = async (id: string) => {
    await topicsApi.retry(id)
    await fetchTopics()
  }

  const deleteTopic = async (id: string) => {
    await topicsApi.delete(id)
    await fetchTopics()
  }

  return { topics, loading, error, total, createTopic, retryTopic, deleteTopic, refetch: fetchTopics }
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