import { useEffect, useState } from 'react'
import { voicesApi } from '../lib/api'
import type { VoiceCatalog } from '../types'

const EMPTY: VoiceCatalog = {
  voices: [],
  samples: [],
  niche_defaults: {},
  installed: 0,
  model_present: false,
}

/**
 * The installed voice list, from the API rather than a hardcoded array.
 *
 * A failure is not fatal: the picker falls back to offering only the niche
 * default, which is what a topic gets when no voice is chosen anyway. That is
 * better than a page of names that may not be installed.
 */
export function useVoices() {
  const [catalog, setCatalog] = useState<VoiceCatalog>(EMPTY)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let live = true
    voicesApi.list()
      .then(r => { if (live) { setCatalog(r.data); setError(null) } })
      .catch(e => {
        if (live) setError(e?.response?.data?.detail ?? 'Could not load the voice list')
      })
      .finally(() => { if (live) setLoading(false) })
    return () => { live = false }
  }, [])

  return { ...catalog, loading, error }
}