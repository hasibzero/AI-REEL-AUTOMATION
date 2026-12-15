import { useMemo, useState } from 'react'
import { Play, Square, Loader2, Volume2 } from 'lucide-react'
import { useVoices } from '../hooks/useVoices'
import { useVoicePreview } from '../hooks/useVoicePreview'
import type { VoiceInfo } from '../types'

/**
 * The voice list, shared by the Voices page and the queue modals.
 *
 * Selection is one click on the row, and the play button on the same row
 * auditions that voice without changing the selection -- picking and listening
 * are separate acts, because you often want to hear the next few before
 * committing. `defaultLabel` is the empty value, which means "whatever the
 * niche uses", and it is the only option when the catalog cannot be loaded.
 */
export function VoiceList({
  value,
  onChange,
  defaultLabel = 'Niche default',
  showDefault = true,
  defaultHint,
  maxHeight = 'max-h-64',
}: {
  value: string
  onChange: (voiceId: string) => void
  defaultLabel?: string
  showDefault?: boolean
  defaultHint?: string
  maxHeight?: string
}) {
  const { voices, loading, error } = useVoices()
  const preview = useVoicePreview()
  const [query, setQuery] = useState('')

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return voices
    return voices.filter(v =>
      v.label.toLowerCase().includes(q) ||
      v.language.toLowerCase().includes(q) ||
      v.id.toLowerCase().includes(q))
  }, [voices, query])

  return (
    <div>
      {/* One element for every preview on the page. */}
      <audio ref={preview.attach} onEnded={preview.onEnded} preload="none" className="hidden" />

      {voices.length > 6 && (
        <input
          value={query}
          onChange={e => setQuery(e.target.value)}
          placeholder="Search voices…"
          className="mb-2 w-full px-2.5 py-1.5 text-xs rounded-lg border border-white/15 bg-zinc-900 text-zinc-200 placeholder:text-zinc-600"
        />
      )}

      <div className={`${maxHeight} overflow-y-auto rounded-lg border border-white/10 divide-y divide-white/5`}>
        {showDefault && (
          <Row
            selected={value === ''}
            onSelect={() => onChange('')}
            title={defaultLabel}
            subtitle={defaultHint}
          />
        )}

        {loading && (
          <p className="px-3 py-3 text-xs text-zinc-500">Loading voices…</p>
        )}

        {!loading && error && (
          <p className="px-3 py-3 text-xs text-amber-400/90">
            {error} — only the niche default is offered.
          </p>
        )}

        {!loading && !error && shown.length === 0 && (
          <p className="px-3 py-3 text-xs text-zinc-500">No voice matches “{query}”.</p>
        )}

        {!loading && !error && shown.map(v => (
          <VoiceRow
            key={v.id}
            voice={v}
            selected={value === v.id}
            onSelect={() => onChange(v.id)}
            preview={preview}
          />
        ))}
      </div>

      {voices.length > 0 && (
        <p className="mt-1 text-[11px] text-zinc-500">
          {voices.length} voices installed
        </p>
      )}
    </div>
  )
}

function VoiceRow({
  voice, selected, onSelect, preview,
}: {
  voice: VoiceInfo
  selected: boolean
  onSelect: () => void
  preview: ReturnType<typeof useVoicePreview>
}) {
  const key = `${voice.id}:0`
  const isPlaying = preview.playing === key
  const isLoading = preview.loading === key
  const failed = preview.failed === key

  return (
    <div
      className={`flex items-center gap-2 px-2 py-1.5 cursor-pointer transition-colors ${
        selected ? 'bg-amber-400/10' : 'hover:bg-white/5'}`}
      onClick={onSelect}
      role="option"
      aria-selected={selected}
    >
      <button
        type="button"
        title={isPlaying ? 'Stop' : `Hear ${voice.label}`}
        aria-label={isPlaying ? `Stop ${voice.label}` : `Hear ${voice.label}`}
        onClick={e => { e.stopPropagation(); preview.play(voice.id, 0) }}
        className={`p-1 rounded-md shrink-0 ${
          isPlaying ? 'text-amber-300' : 'text-zinc-500 hover:text-amber-300'}`}
      >
        {isLoading ? <Loader2 size={14} className="animate-spin" />
          : isPlaying ? <Square size={13} />
          : <Play size={14} />}
      </button>

      <div className="min-w-0 flex-1">
        <p className={`text-xs truncate ${selected ? 'text-amber-200 font-medium' : 'text-zinc-300'}`}>
          {voice.label}
          <span className="ml-1.5 text-[10px] text-zinc-600">{voice.id}</span>
        </p>
        <p className="text-[10px] text-zinc-500 truncate">
          {voice.language} · {voice.gender}
          {voice.pitch_hz ? ` · ${voice.pitch_hz}Hz` : ''}
        </p>
      </div>

      {voice.character && (
        <span title={voice.character} className="text-zinc-600 shrink-0">
          <Volume2 size={13} />
        </span>
      )}
      {failed && <span className="text-[10px] text-red-400 shrink-0">no audio</span>}
    </div>
  )
}

function Row({
  selected, onSelect, title, subtitle,
}: {
  selected: boolean
  onSelect: () => void
  title: string
  subtitle?: string
}) {
  return (
    <div
      className={`flex items-center gap-2 px-2 py-1.5 cursor-pointer transition-colors ${
        selected ? 'bg-amber-400/10' : 'hover:bg-white/5'}`}
      onClick={onSelect}
      role="option"
      aria-selected={selected}
    >
      <span className="w-[22px] shrink-0" />
      <div className="min-w-0 flex-1">
        <p className={`text-xs truncate ${selected ? 'text-amber-200 font-medium' : 'text-zinc-300'}`}>
          {title}
        </p>
        {subtitle && <p className="text-[10px] text-zinc-500 truncate">{subtitle}</p>}
      </div>
    </div>
  )
}