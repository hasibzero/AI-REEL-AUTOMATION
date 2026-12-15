import { useCallback, useEffect, useRef, useState } from 'react'
import { voicesApi } from '../lib/api'

/**
 * One audio element shared by every voice preview on a page.
 *
 * Each row owning its own <audio> meant clicking a second voice played both at
 * once, so a page of voices carried a dozen players that had to be kept in
 * step. One element, keyed by `${voiceId}:${sample}`: starting a sound stops
 * the last, and the row for the playing key shows as playing.
 *
 * A sample nobody has played yet is synthesized on the server, which takes a
 * few seconds. `loading` covers that window so a row can show it instead of
 * appearing to ignore the click.
 */
export function useVoicePreview() {
  const audioRef = useRef<HTMLAudioElement | null>(null)
  const [playing, setPlaying] = useState<string | null>(null)
  const [loading, setLoading] = useState<string | null>(null)
  const [failed, setFailed] = useState<string | null>(null)

  useEffect(() => () => { audioRef.current?.pause() }, [])

  const play = useCallback((voiceId: string, sample = 0) => {
    const audio = audioRef.current
    if (!audio) return
    const key = `${voiceId}:${sample}`
    if (playing === key) {
      audio.pause()
      setPlaying(null)
      return
    }
    audio.pause()
    setFailed(null)
    setLoading(key)
    // Called straight from the click, so this is still user-initiated and the
    // browser lets it start without a muted autoplay.
    audio.src = voicesApi.sampleUrl(voiceId, sample)
    audio.play()
      .then(() => { setLoading(null); setPlaying(key) })
      .catch(() => { setLoading(null); setFailed(key) })
  }, [playing])

  const attach = useCallback((el: HTMLAudioElement | null) => {
    audioRef.current = el
  }, [])

  const stop = useCallback(() => {
    audioRef.current?.pause()
    setPlaying(null)
    setLoading(null)
  }, [])

  return { attach, play, stop, playing, loading, failed, onEnded: useCallback(() => setPlaying(null), []) }
}