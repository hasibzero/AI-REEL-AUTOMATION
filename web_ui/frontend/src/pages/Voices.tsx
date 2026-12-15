import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { AudioLines, Play, Square, Loader2, AlertTriangle } from 'lucide-react'
import { useVoices } from '../hooks/useVoices'
import { useVoicePreview } from '../hooks/useVoicePreview'
import { nicheLabel } from '../types'

/**
 * Audition the installed voices.
 *
 * The three sample lines are read by every voice, so switching voices switches
 * the speaker rather than the sentence, which is the only way a comparison is
 * fair. Niche defaults are shown per niche because that is what a topic gets
 * when no voice is chosen, and picking a different one here is a per-topic
 * override rather than a global setting.
 */
export function Voices() {
  const { voices, samples, niche_defaults, installed, model_present, loading, error } = useVoices()
  const preview = useVoicePreview()
  const [sample, setSample] = useState(0)
  const [language, setLanguage] = useState('')

  const languages = useMemo(
    () => Array.from(new Set(voices.map(v => v.language))).sort(),
    [voices])

  const shown = useMemo(
    () => (language ? voices.filter(v => v.language === language) : voices),
    [voices, language])

  const isDefaultFor = (id: string) =>
    Object.entries(niche_defaults).filter(([, v]) => v === id).map(([k]) => k)

  return (
    <div className="space-y-4">
      <div>
        <h1 className="font-display text-xl font-bold tracking-tight text-zinc-100 flex items-center gap-2">
          <AudioLines size={22} /> Voices
        </h1>
        <p className="text-sm text-zinc-500">
          Hear every installed voice on the same three lines
          {installed > 0 ? ` — ${installed} available` : ''}
        </p>
      </div>

      {!model_present && !loading && (
        <div className="px-4 py-2.5 rounded-lg border border-amber-500/30 bg-amber-500/10 text-sm text-amber-200 flex items-start gap-2">
          <AlertTriangle size={16} className="mt-0.5 shrink-0" />
          <span>
            {error ?? 'The TTS model could not be loaded, so previews are unavailable.'}{' '}
            Topics still get a voice from their niche default.
          </span>
        </div>
      )}

      {/* One audio element for every card below. */}
      <audio ref={preview.attach} onEnded={preview.onEnded} preload="none" className="hidden" />

      {/* The line every voice reads, so switching voice switches the speaker. */}
      <div className="bg-zinc-900/80 rounded-2xl border border-white/10 p-4">
        <p className="text-xs font-medium text-zinc-400 mb-2">Sample line</p>
        <div className="flex flex-col gap-1.5">
          {samples.map((s, i) => (
            <button
              key={i}
              onClick={() => setSample(i)}
              className={`text-left px-3 py-2 rounded-lg text-sm border transition-colors ${
                sample === i
                  ? 'border-amber-400 bg-amber-400/10 text-amber-100'
                  : 'border-white/10 text-zinc-400 hover:bg-white/5'}`}
            >
              {s}
            </button>
          ))}
          {samples.length === 0 && (
            <p className="text-xs text-zinc-500">No sample lines available.</p>
          )}
        </div>
      </div>

      {languages.length > 1 && (
        <div className="flex flex-wrap gap-1.5">
          <FilterChip active={language === ''} onClick={() => setLanguage('')}>All</FilterChip>
          {languages.map(l => (
            <FilterChip key={l} active={language === l} onClick={() => setLanguage(l)}>
              {l}
            </FilterChip>
          ))}
        </div>
      )}

      {loading ? (
        <p className="p-8 text-center text-sm text-zinc-500">Loading voices…</p>
      ) : shown.length === 0 ? (
        <p className="p-8 text-center text-sm text-zinc-500">No voices to show.</p>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2">
          {shown.map(v => {
            const key = `${v.id}:${sample}`
            const isPlaying = preview.playing === key
            const isLoading = preview.loading === key
            const defaults = isDefaultFor(v.id)
            return (
              <div
                key={v.id}
                className="bg-zinc-900/80 rounded-2xl border border-white/10 p-4 flex gap-3"
              >
                <button
                  onClick={() => preview.play(v.id, sample)}
                  title={isPlaying ? 'Stop' : `Hear ${v.label}`}
                  aria-label={isPlaying ? `Stop ${v.label}` : `Hear ${v.label}`}
                  className={`shrink-0 w-10 h-10 rounded-xl flex items-center justify-center border transition-colors ${
                    isPlaying
                      ? 'bg-amber-400 text-zinc-950 border-amber-400'
                      : 'border-white/15 text-zinc-300 hover:border-amber-400 hover:text-amber-300'}`}
                >
                  {isLoading ? <Loader2 size={17} className="animate-spin" />
                    : isPlaying ? <Square size={15} />
                    : <Play size={17} />}
                </button>

                <div className="min-w-0 flex-1">
                  <div className="flex items-baseline gap-2">
                    <p className="text-sm font-medium text-zinc-100 truncate">{v.label}</p>
                    <span className="text-[11px] text-zinc-600 font-mono truncate">{v.id}</span>
                  </div>
                  <p className="text-xs text-zinc-500">
                    {v.language} · {v.gender}
                    {v.pitch_hz ? ` · ${v.pitch_hz} Hz` : ''}
                  </p>
                  {v.character && (
                    <p className="text-xs text-zinc-400 mt-1 leading-snug">{v.character}</p>
                  )}
                  {defaults.length > 0 && (
                    <p className="text-[11px] text-amber-300/80 mt-1.5">
                      Niche default for {defaults.map(n => nicheLabel(n)).join(', ')}
                    </p>
                  )}
                </div>
              </div>
            )
          })}
        </div>
      )}

      <p className="text-xs text-zinc-500">
        A voice chosen when queueing a topic overrides its niche default for that topic only.
        To hear one on a real script, <Link to="/topics" className="text-amber-300 hover:text-amber-200">queue the topic</Link> with it selected.
      </p>
    </div>
  )
}

function FilterChip({ active, onClick, children }: {
  active: boolean
  onClick: () => void
  children: React.ReactNode
}) {
  return (
    <button
      onClick={onClick}
      className={`px-2.5 py-1 text-xs rounded-lg border transition-colors ${
        active
          ? 'border-amber-400 bg-amber-400/10 text-amber-200 font-medium'
          : 'border-white/15 text-zinc-400 hover:bg-white/5'}`}
    >
      {children}
    </button>
  )
}