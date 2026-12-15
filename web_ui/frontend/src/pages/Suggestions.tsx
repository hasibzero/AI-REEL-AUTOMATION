import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Lightbulb, Plus, RefreshCw, Sparkles, Trash2, X, Zap, ShieldCheck } from 'lucide-react'
import { clsx } from 'clsx'
import { suggestionsApi } from '../lib/api'
import { useModelOptions } from '../components/ModelPicker'
import { VoiceList } from '../components/VoiceList'
import { CAPTION_MODE_OPTIONS, CAPTION_OPTIONS, NICHES, PLATFORMS as PLATFORM_CHOICES, QUALITY_OPTIONS, RENDERING_ENGINE_OPTIONS, nicheLabel, type CaptionMode, type QualityTier, type RenderingEngine, type Suggestion } from '../types'

const PLATFORMS = PLATFORM_CHOICES.map(p => ({ value: p.value, label: p.label }))
// The shape next to each aspect in the picker, so choosing one is not a guess:
// the sizes are what the video is actually rendered at.
const PLATFORM_DIM: Record<string, string> = Object.fromEntries(
  PLATFORM_CHOICES.map(p => [p.value, p.w + '×' + p.h]))

export function Suggestions() {
  const [niche, setNiche] = useState('science')
  const [items, setItems] = useState<Suggestion[]>([])
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState<string | null>(null)
  const [notice, setNotice] = useState<{ tone: 'ok' | 'err'; text: string } | null>(null)
  const [queueFor, setQueueFor] = useState<Suggestion | null>(null)
  const [platforms, setPlatforms] = useState<string[]>(['tiktok', 'youtube_shorts', 'instagram_reels'])
  const [requireApproval, setRequireApproval] = useState(false)
  const [quality, setQuality] = useState<QualityTier>('balanced')
  const [writingModel, setWritingModel] = useState('auto')
  const [voice, setVoice] = useState('')
  const [renderEngine, setRenderEngine] = useState<RenderingEngine>('comfyui')
  const [batchOpen, setBatchOpen] = useState(false)
  const [batchNiche, setBatchNiche] = useState('science')
  const [batchCount, setBatchCount] = useState(10)
  const [batchPlatforms, setBatchPlatforms] = useState<string[]>(['tiktok', 'youtube_shorts', 'instagram_reels'])
  const [batchCaptionMode, setBatchCaptionMode] = useState<CaptionMode>('karaoke')
  const [batchCaptionPosition, setBatchCaptionPosition] = useState('bottom')
  const [batchVoice, setBatchVoice] = useState('')
  const [batchRenderEngine, setBatchRenderEngine] = useState<RenderingEngine>('comfyui')
  // Mining and writing are two calls, so the idea miner gets its own model
  // choice: the link that writes good openings is not always the one that
  // writes a good structured package.
  const [miningModel, setMiningModel] = useState('auto')
  const [batchMiningModel, setBatchMiningModel] = useState('auto')
  const BATCH_COUNTS = [5, 10, 20, 30, 40, 50]
  const modelOptions = useModelOptions()

  // Selecting ideas to queue in one go, with one configuration for all of them.
  // The pickers are deliberately separate from the single-idea ones above:
  // what a batch gets is what you set once here, and guessing that from the
  // last idea you queued individually is how a batch ends up half-configured.
  const [selected, setSelected] = useState<string[]>([])
  const [bulkOpen, setBulkOpen] = useState(false)
  const [bulkPlatforms, setBulkPlatforms] = useState<string[]>(['tiktok', 'youtube_shorts', 'instagram_reels'])
  const [bulkVoice, setBulkVoice] = useState('')
  const [bulkModel, setBulkModel] = useState('auto')
  const [bulkCaptionMode, setBulkCaptionMode] = useState<CaptionMode>('karaoke')
  const [bulkCaptionPosition, setBulkCaptionPosition] = useState('bottom')
  const [bulkQuality, setBulkQuality] = useState<QualityTier>('balanced')
  const [bulkRenderEngine, setBulkRenderEngine] = useState<RenderingEngine>('comfyui')
  const [bulkResult, setBulkResult] = useState<{ queued: number; skipped: number; failed: number; why: string[] } | null>(null)
  const [checkingDuplicates, setCheckingDuplicates] = useState(false)

  const toggleSelected = (id: string) =>
    setSelected(prev => prev.includes(id) ? prev.filter(x => x !== id) : [...prev, id])
  const allShownSelected = items.length > 0 && items.every(s => selected.includes(s.id))
  const toggleAll = () =>
    setSelected(allShownSelected ? selected.filter(id => !items.some(s => s.id === id))
                                  : Array.from(new Set([...selected, ...items.map(s => s.id)])))

  /** Queue every selected idea with the settings above. */
  const queueSelected = async () => {
    if (!selected.length) return
    setBusy('bulk')
    setBulkResult(null)
    try {
      const { data } = await suggestionsApi.bulkUse(selected, {
        platforms: bulkPlatforms,
        voice: bulkVoice || null,
        writing_model: bulkModel,
        caption_mode: bulkCaptionMode,
        caption_position: bulkCaptionPosition,
        quality: bulkQuality,
        rendering_engine: bulkRenderEngine,
      })
      const why = [
        ...(data.skipped_items || []).map((s: { topic_text: string; why: string }) => `${s.topic_text.slice(0, 46)} — ${s.why}`),
        ...(data.failed_items || []).map((f: { why: string }) => `failed: ${f.why}`),
      ]
      setBulkResult({ queued: data.queued, skipped: data.skipped, failed: data.failed, why })
      setSelected([])
      setNotice({
        tone: data.queued > 0 ? 'ok' : 'err',
        text: data.queued > 0
          ? `Queued ${data.queued} idea${data.queued === 1 ? '' : 's'}` +
            (data.skipped ? `, skipped ${data.skipped}` : '') +
            (data.failed ? `, ${data.failed} failed` : '')
          : 'Nothing was queued',
      })
      await load()
    } catch (e: any) {
      setNotice({ tone: 'err', text: e?.response?.data?.detail || 'Could not queue those ideas' })
    } finally {
      setBusy(null)
      setBulkOpen(false)
    }
  }

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const r = await suggestionsApi.list({ niche })
      setItems(r.data.suggestions)
    } catch {
      setNotice({ tone: 'err', text: 'Could not load ideas' })
    } finally {
      setLoading(false)
    }
  }, [niche])

  useEffect(() => { load() }, [load])

  const run = async (key: string, fn: () => Promise<unknown>, ok: string) => {
    setBusy(key)
    try {
      const out = await fn()
      setNotice({ tone: 'ok', text: typeof out === 'string' && out ? out : ok })
      await load()
    } catch (e: any) {
      setNotice({ tone: 'err', text: e?.response?.data?.detail ?? 'Action failed' })
    } finally {
      setBusy(null)
    }
  }

  const checkDuplicates = async () => {
      setCheckingDuplicates(true)
      try {
        const { data } = await suggestionsApi.checkDuplicates()
        const total = data.summary.suggestion_dupes + data.summary.topic_dupes +
          data.summary.queued_vs_done
        setNotice({
          tone: total ? 'err' : 'ok',
          text: total
            ? `Found ${total} duplicate match${total === 1 ? '' : 'es'} (${data.summary.suggestion_dupes} ideas, ${data.summary.topic_dupes} topics)`
            : 'No duplicate ideas or topics found',
        })
      } catch (e: any) {
        setNotice({ tone: 'err', text: e?.response?.data?.detail ?? 'Duplicate check failed' })
      } finally {
        setCheckingDuplicates(false)
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="font-display text-xl font-bold tracking-tight text-zinc-100 flex items-center gap-2">
            <Lightbulb size={22} /> Topic ideas
          </h1>
          <p className="text-sm text-zinc-500">AI-mined trending angles per niche — one click to queue</p>
        </div>
        <div className="flex items-center gap-2">
          <select value={niche} onChange={e => setNiche(e.target.value)}
                  className="px-2.5 py-1.5 text-sm border border-white/15 rounded-lg">
            {NICHES.map(n => <option key={n} value={n}>{nicheLabel(n)}</option>)}
          </select>
          <select value={miningModel} onChange={e => setMiningModel(e.target.value)}
                  title="Model that writes the mined idea lines. auto walks the chain; a pinned model is tried first and the chain still covers it if that link is down."
                  aria-label="Mining model"
                  className="px-2.5 py-1.5 text-sm border border-white/15 rounded-lg max-w-[13rem] truncate">
            <option value="auto">mining: auto</option>
            {modelOptions.map(o => (
              <option key={o.value} value={o.value}>{`mining: ${o.label}`}</option>
            ))}
          </select>
          <button onClick={() => run('gen', () => suggestionsApi.generate(niche, 10, miningModel), 'Mining fresh ideas…')}
                  disabled={busy !== null}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm bg-amber-400 text-zinc-950 font-semibold rounded-lg hover:bg-amber-300 disabled:opacity-50">
            {busy === 'gen' ? <RefreshCw size={15} className="animate-spin" /> : <Sparkles size={15} />}
            Mine ideas
          </button>
          <button onClick={checkDuplicates} disabled={busy !== null || checkingDuplicates}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm border border-white/15 rounded-lg hover:bg-white/5 disabled:opacity-50">
            <ShieldCheck size={15} />
            {checkingDuplicates ? 'Checking…' : 'Check duplicates'}
          </button>
          <button onClick={() => { setBatchNiche(niche); setBatchCount(10); setBatchPlatforms(['tiktok', 'youtube_shorts', 'instagram_reels']); setBatchCaptionMode('karaoke'); setBatchCaptionPosition('bottom'); setBatchVoice(''); setBatchMiningModel(miningModel); setBatchOpen(true) }}
                  disabled={busy !== null}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm border border-amber-400/50 text-amber-300 font-semibold rounded-lg hover:bg-amber-400/10 disabled:opacity-50">
            <Zap size={15} />
            One-click batch
          </button>
        </div>
      </div>

      {notice && (
        <div className={notice.tone === 'ok'
          ? 'px-4 py-2.5 rounded-lg border border-green-200 bg-emerald-500/10 text-sm text-green-800'
          : 'px-4 py-2.5 rounded-lg border border-red-500/30 bg-red-500/10 text-sm text-red-800'}>
          {notice.text}
        </div>
      )}

<div className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)] divide-y divide-white/10">
        {/* Select-all only appears once something is on screen, so an empty
            list does not offer to select nothing. */}
        {!loading && items.length > 0 && (
          <div className="px-4 py-2 flex items-center gap-3 border-b border-white/10 bg-white/[0.02]">
            <label className="flex items-center gap-2 text-xs text-zinc-400 cursor-pointer select-none">
              <input type="checkbox" checked={allShownSelected} onChange={toggleAll}
                     className="cursor-pointer" aria-label="Select all listed ideas" />
              {allShownSelected ? 'Deselect all' : 'Select all'}
            </label>
            {selected.length > 0 && (
              <button onClick={() => setBulkOpen(true)}
                      className="ml-auto inline-flex items-center gap-1.5 text-xs font-medium px-3 py-1.5 rounded-lg bg-amber-400 text-zinc-950 hover:bg-amber-300">
                <Zap size={13} />
                Queue {selected.length} selected
              </button>
            )}
          </div>
        )}
        {loading ? (
          <p className="p-8 text-center text-sm text-zinc-500">Loading…</p>
        ) : items.length === 0 ? (
          <p className="p-8 text-center text-sm text-zinc-500">
            No fresh ideas for {niche}. Hit <b>Mine ideas</b> to generate some.
          </p>
        ) : items.map(s => (
          <div key={s.id}
               className={clsx('px-4 py-3 flex items-center gap-3',
                               selected.includes(s.id) && 'bg-amber-400/[0.05]')}>
            <input type="checkbox" checked={selected.includes(s.id)}
                   onChange={() => toggleSelected(s.id)}
                   className="cursor-pointer shrink-0"
                   aria-label={`Select: ${s.topic_text}`} />
            <p className="flex-1 text-sm text-zinc-200">{s.topic_text}</p>
            <span className="text-[11px] text-zinc-500 hidden sm:inline">{new Date(s.created_at).toLocaleDateString()}</span>
            <button onClick={() => {
              setQueueFor(s)
              setPlatforms(['tiktok', 'youtube_shorts', 'instagram_reels'])
              setRequireApproval(false)
              setQuality('balanced')
              setWritingModel('auto')
              setVoice('')
            }}
                    disabled={busy !== null}
                    className="inline-flex items-center gap-1 px-2.5 py-1 text-xs bg-black text-white rounded-lg hover:bg-black disabled:opacity-50">
              <Plus size={13} /> Queue
            </button>
            <button onClick={() => run(`del-${s.id}`, () => suggestionsApi.dismiss(s.id), 'Dismissed')}
                    disabled={busy !== null}
                    className="p-1 text-zinc-500 hover:text-red-400 disabled:opacity-50">
              <Trash2 size={15} />
            </button>
          </div>
        ))}
      </div>

      <Link to="/topics" className="text-sm text-amber-300 hover:text-amber-200">→ Go to Topics</Link>

      {/* Queue options */}
      {queueFor && (
        <div className="fixed inset-0 bg-black/70 backdrop-blur-sm flex items-start justify-center z-50 p-4 overflow-y-auto">
          <div className="bg-zinc-900 rounded-2xl border border-white/10 shadow-2xl max-w-md w-full my-8">
            <div className="p-5 border-b border-white/10 flex items-center justify-between gap-3">
              <div className="min-w-0">
                <h2 className="font-display text-base font-semibold">Queue idea</h2>
                <p className="text-sm text-zinc-500 truncate">{queueFor.topic_text}</p>
              </div>
              <button onClick={() => setQueueFor(null)} className="text-zinc-500 hover:text-zinc-400 shrink-0">
                <X size={18} />
              </button>
            </div>
            <div className="p-5 space-y-4">
              <div>
                <span className="text-xs font-medium text-zinc-400">Platforms</span>
                <div className="mt-1 flex flex-wrap gap-3">
                  {PLATFORMS.map(p => (
                    <label key={p.value} className="flex items-center gap-1.5 text-sm">
                      <input type="checkbox" checked={platforms.includes(p.value)}
                             onChange={e => setPlatforms(e.target.checked
                               ? [...platforms, p.value]
                               : platforms.filter(x => x !== p.value))} />
                      {p.label}
                    </label>
                  ))}
                </div>
                <label className="mt-2 flex items-center gap-1.5 text-sm text-zinc-300">
                  <input type="checkbox" checked={requireApproval}
                         onChange={e => setRequireApproval(e.target.checked)} />
                  Hold for script approval before generating
                </label>
              </div>

              {renderEngine === 'comfyui' && (
              <div>
                <div className="text-xs font-medium text-zinc-400 mb-1">Image quality</div>
                <div className="grid grid-cols-3 gap-2">
                  {QUALITY_OPTIONS.map(q => (
                    <button key={q.value} type="button" onClick={() => setQuality(q.value)}
                            title={q.hint}
                            className={`px-2 py-1.5 text-xs rounded-lg border ${
                              quality === q.value
                                ? 'border-amber-400 bg-amber-400/10 text-amber-200 font-medium'
                                : 'border-white/15 text-zinc-400 hover:bg-white/5'}`}>
                      {q.label}
                    </button>
                  ))}
                </div>
                <div className="mt-1 text-[11px] text-zinc-500">
                  {QUALITY_OPTIONS.find(q => q.value === quality)?.hint}
                </div>
              </div>
            )}

              <div>
                <div className="text-xs font-medium text-zinc-400 mb-1">Voice</div>
                <VoiceList value={voice} onChange={setVoice} defaultHint="Per-niche choice" />
              </div>

              <div>
                <div className="text-xs font-medium text-zinc-400 mb-1">Writing model</div>
                <select value={writingModel} onChange={e => setWritingModel(e.target.value)}
                        className="w-full text-xs px-2 py-1.5 rounded-lg border border-white/15 bg-zinc-900 text-zinc-200">
                  <option value="auto">auto (chain order)</option>
                  {modelOptions.map(o => (
                    <option key={o.value} value={o.value}>{o.label}</option>
                  ))}
                </select>
                <div className="mt-1 text-[11px] text-zinc-500">
                  One call writes the script and the image prompts together, so one
                  model does both.
                </div>
              </div>

              <div>
                <div className="text-xs font-medium text-zinc-400 mb-1">Rendering engine</div>
                <select value={renderEngine} onChange={e => setRenderEngine(e.target.value as RenderingEngine)}
                        className="w-full text-xs px-2 py-1.5 rounded-lg border border-white/15 bg-zinc-900 text-zinc-200">
                  {RENDERING_ENGINE_OPTIONS.map(o => (
                    <option key={o.value} value={o.value} title={o.hint}>{o.label}</option>
                  ))}
                </select>
                <div className="mt-1 text-[11px] text-zinc-500">
                  {RENDERING_ENGINE_OPTIONS.find(o => o.value === renderEngine)?.hint}
                </div>
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button onClick={() => setQueueFor(null)}
                        className="px-3 py-1.5 text-sm border border-white/15 rounded-lg hover:bg-white/5">
                  Cancel
                </button>
                <button
                  onClick={() => {
                    const id = queueFor.id
                    setQueueFor(null)
                    run(`use-${id}`, () => suggestionsApi.use(id, {
                      platforms, require_approval: requireApproval, quality,
                      writing_model: writingModel, voice: voice || null,
                      rendering_engine: renderEngine,
                    }), 'Topic queued')
                  }}
                  disabled={!platforms.length}
                  className="px-3 py-1.5 text-sm bg-amber-400 text-zinc-950 font-semibold rounded-lg hover:bg-amber-300 disabled:opacity-50">
                  Queue topic
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {batchOpen && (
        <div className="fixed inset-0 bg-black/70 backdrop-blur-sm flex items-start justify-center z-50 p-4 overflow-y-auto">
          <div className="bg-zinc-900 rounded-2xl border border-white/10 shadow-2xl max-w-md w-full my-8">
            <div className="p-5 border-b border-white/10 flex items-center justify-between gap-3">
              <div className="min-w-0">
                <h2 className="font-display text-base font-semibold">One-click batch</h2>
                <p className="text-sm text-zinc-500">Mine ideas and queue topics back-to-back</p>
              </div>
              <button onClick={() => setBatchOpen(false)} className="text-zinc-500 hover:text-zinc-400 shrink-0">
                <X size={18} />
              </button>
            </div>
            <div className="p-5 space-y-4">
              <div>
                <div className="text-xs font-medium text-zinc-400 mb-1">Niche</div>
                <div className="grid grid-cols-3 gap-2">
                  {NICHES.map(n => (
                    <button key={n} type="button" onClick={() => setBatchNiche(n)}
                            className={`px-2 py-1.5 text-xs rounded-lg border ${
                              batchNiche === n
                                ? 'border-amber-400 bg-amber-400/10 text-amber-200 font-medium'
                                : 'border-white/15 text-zinc-400 hover:bg-white/5'}`}>
                      {nicheLabel(n)}
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <div className="text-xs font-medium text-zinc-400 mb-1">How many reels?</div>
                <div className="grid grid-cols-6 gap-2">
                  {BATCH_COUNTS.map(c => (
                    <button key={c} type="button" onClick={() => setBatchCount(c)}
                            className={`px-2 py-1.5 text-xs rounded-lg border ${
                              batchCount === c
                                ? 'border-amber-400 bg-amber-400/10 text-amber-200 font-medium'
                                : 'border-white/15 text-zinc-400 hover:bg-white/5'}`}>
                      {c}
                    </button>
                  ))}
                </div>
                <div className="mt-1 text-[11px] text-zinc-500">
                  Topics run one after another — each finishes fully before the next starts.
                </div>
              </div>

              <div>
                <div className="text-xs font-medium text-zinc-400 mb-1">Mining model</div>
                <select value={batchMiningModel} onChange={e => setBatchMiningModel(e.target.value)}
                        className="w-full text-xs px-2 py-1.5 rounded-lg border border-white/15 bg-zinc-900 text-zinc-200">
                  <option value="auto">auto (chain order)</option>
                  {modelOptions.map(o => (
                    <option key={o.value} value={o.value}>{o.label}</option>
                  ))}
                </select>
                <div className="mt-1 text-[11px] text-zinc-500">
                  Writes the idea lines only. The script is written by the topic's
                  writing model, chosen per topic afterwards.
                </div>
              </div>

              <div>
                <div className="text-xs font-medium text-zinc-400 mb-1">Caption style</div>
                <div className="grid grid-cols-3 gap-2">
                  {CAPTION_MODE_OPTIONS.map(m => (
                    <button key={m.value} type="button"
                            title={m.hint}
                            onClick={() => setBatchCaptionMode(m.value)}
                            className={`px-2 py-1.5 text-xs rounded-lg border ${
                              batchCaptionMode === m.value
                                ? 'border-amber-400 bg-amber-400/10 text-amber-200 font-medium'
                                : 'border-white/15 text-zinc-400 hover:bg-white/5'}`}>
                      {m.label}
                    </button>
                  ))}
                </div>
                <div className="mt-1 text-[11px] text-zinc-500">
                  {CAPTION_MODE_OPTIONS.find(m => m.value === batchCaptionMode)?.hint}
                </div>
              </div>

              <div>
                <div className="text-xs font-medium text-zinc-400 mb-1">Caption position</div>
                <div className="grid grid-cols-4 gap-2">
                  {CAPTION_OPTIONS.map(c => (
                    <button key={c.value} type="button"
                            onClick={() => setBatchCaptionPosition(c.value)}
                            className={`px-2 py-1.5 text-xs rounded-lg border ${
                              batchCaptionPosition === c.value
                                ? 'border-amber-400 bg-amber-400/10 text-amber-200 font-medium'
                                : 'border-white/15 text-zinc-400 hover:bg-white/5'}`}>
                      {c.label}
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <div className="text-xs font-medium text-zinc-400 mb-1">Voice</div>
                <VoiceList value={batchVoice} onChange={setBatchVoice}
                           defaultHint="Per-niche choice, for every reel in the batch" />
              </div>

              <div>
                <div className="text-xs font-medium text-zinc-400 mb-1">Rendering engine</div>
                <select value={batchRenderEngine} onChange={e => setBatchRenderEngine(e.target.value as RenderingEngine)}
                        className="w-full text-xs px-2 py-1.5 rounded-lg border border-white/15 bg-zinc-900 text-zinc-200">
                  {RENDERING_ENGINE_OPTIONS.map(o => (
                    <option key={o.value} value={o.value} title={o.hint}>{o.label}</option>
                  ))}
                </select>
                <div className="mt-1 text-[11px] text-zinc-500">
                  {RENDERING_ENGINE_OPTIONS.find(o => o.value === batchRenderEngine)?.hint}
                </div>
              </div>

              <div>
                <span className="text-xs font-medium text-zinc-400">Platforms</span>
                <div className="mt-1 flex flex-wrap gap-3">
                  {PLATFORMS.map(p => (
                    <label key={p.value} className="flex items-center gap-1.5 text-sm">
                      <input type="checkbox" checked={batchPlatforms.includes(p.value)}
                             onChange={e => setBatchPlatforms(e.target.checked
                               ? [...batchPlatforms, p.value]
                               : batchPlatforms.filter(x => x !== p.value))} />
                      {p.label}
                    </label>
                  ))}
                </div>
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button onClick={() => setBatchOpen(false)}
                        className="px-3 py-1.5 text-sm border border-white/15 rounded-lg hover:bg-white/5">
                  Cancel
                </button>
                <button
                  onClick={() => {
                    const n = batchNiche, c = batchCount
                    const mode = batchCaptionMode, pos = batchCaptionPosition
                    const engine = batchRenderEngine
                    setBatchOpen(false)
                    run('batch', async () => {
                      const r = await suggestionsApi.batch({
                        niche: n, count: c, platforms: batchPlatforms,
                        caption_mode: mode, caption_position: pos,
                        require_approval: requireApproval, quality,
                        writing_model: writingModel, voice: batchVoice || null,
                        mining_model: batchMiningModel,
                        rendering_engine: engine,
                      })
                      return `Batch queued: ${r.data.queued}/${r.data.requested} ${n} topics (${r.data.mined} ideas mined) — captions: ${mode}, ${pos}, engine: ${engine}`
                    }, 'Batch queued')
                  }}
                  disabled={!batchPlatforms.length}
                  className="px-3 py-1.5 text-sm bg-amber-400 text-zinc-950 font-semibold rounded-lg hover:bg-amber-300 disabled:opacity-50">
                  {busy === 'batch' ? 'Starting…' : `Generate ${batchCount} reels`}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
      {/* Queue several selected ideas at once. Every setting is chosen here and
          applies to the whole selection, which is the point: picking twenty
          ideas and then a voice for each is not how anyone actually works. */}
      {bulkOpen && selected.length > 0 && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/70">
          <div className="w-full max-w-lg bg-zinc-900 border border-white/10 rounded-2xl p-5 max-h-[90vh] overflow-y-auto">
            <div className="flex items-center justify-between mb-4">
              <div>
                <h3 className="font-display text-base font-semibold">
                  Queue {selected.length} idea{selected.length === 1 ? '' : 's'}
                </h3>
                <p className="text-xs text-zinc-500 mt-0.5">
                  These settings apply to all {selected.length}.
                </p>
              </div>
              <button onClick={() => setBulkOpen(false)}
                      className="p-1.5 rounded-lg text-zinc-400 hover:bg-white/5"
                      aria-label="Close">
                <X size={16} />
              </button>
            </div>

            <div className="space-y-4">
              <div>
                <div className="text-xs font-medium text-zinc-400 mb-1.5">
                  Video aspect
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {PLATFORMS.map(p => (
                    <button key={p.value} type="button"
                            onClick={() => setBulkPlatforms(prev =>
                              prev.includes(p.value)
                                ? prev.filter(x => x !== p.value)
                                : [...prev, p.value])}
                            className={clsx('px-2.5 py-1.5 text-xs rounded-lg border transition-colors',
                              bulkPlatforms.includes(p.value)
                                ? 'border-amber-400 bg-amber-400/15 text-amber-200'
                                : 'border-white/15 text-zinc-400 hover:bg-white/5')}>
                      {p.label}
                      <span className="ml-1.5 text-[10px] opacity-60">
                        {PLATFORM_DIM[p.value] || ''}
                      </span>
                    </button>
                  ))}
                </div>
                {bulkPlatforms.length === 0 && (
                  <p className="text-[11px] text-amber-300 mt-1">
                    Pick at least one, or there is nothing to render.
                  </p>
                )}
              </div>

              <div>
                <div className="text-xs font-medium text-zinc-400 mb-1">Script writer</div>
                <select value={bulkModel} onChange={e => setBulkModel(e.target.value)}
                        className="w-full px-2.5 py-1.5 text-sm bg-zinc-800 border border-white/15 rounded-lg">
                  {modelOptions.map(m => (
                    <option key={m.value} value={m.value}>{m.label}</option>
                  ))}
                </select>
              </div>

              <div>
                <div className="text-xs font-medium text-zinc-400 mb-1">Voice</div>
                <VoiceList value={bulkVoice} onChange={setBulkVoice}
                           defaultHint="Leave empty for the niche default" />
              </div>

              <div>
                <div className="text-xs font-medium text-zinc-400 mb-1">Closed caption style</div>
                <div className="flex flex-wrap gap-1.5 mb-2">
                  {CAPTION_MODE_OPTIONS.map(m => (
                    <button key={m.value} type="button"
                            onClick={() => setBulkCaptionMode(m.value as CaptionMode)}
                            className={clsx('px-2.5 py-1.5 text-xs rounded-lg border transition-colors',
                              bulkCaptionMode === m.value
                                ? 'border-amber-400 bg-amber-400/15 text-amber-200'
                                : 'border-white/15 text-zinc-400 hover:bg-white/5')}>
                      {m.label}
                    </button>
                  ))}
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {CAPTION_OPTIONS.map(p => (
                    <button key={p.value} type="button"
                            onClick={() => setBulkCaptionPosition(p.value)}
                            className={clsx('px-2.5 py-1.5 text-xs rounded-lg border transition-colors',
                              bulkCaptionPosition === p.value
                                ? 'border-white/30 bg-white/10 text-zinc-100'
                                : 'border-white/15 text-zinc-400 hover:bg-white/5')}>
                      {p.label}
                    </button>
                  ))}
                </div>
              </div>

              {bulkRenderEngine === 'comfyui' && (
              <div>
                <div className="text-xs font-medium text-zinc-400 mb-1">Image quality</div>
                <select value={bulkQuality} onChange={e => setBulkQuality(e.target.value as QualityTier)}
                        className="w-full px-2.5 py-1.5 text-sm bg-zinc-800 border border-white/15 rounded-lg">
                  {QUALITY_OPTIONS.map(q => (
                    <option key={q.value} value={q.value}>{q.label}</option>
                  ))}
                </select>
              </div>
            )}

              <div>
                <div className="text-xs font-medium text-zinc-400 mb-1">Rendering engine</div>
                <select value={bulkRenderEngine} onChange={e => setBulkRenderEngine(e.target.value as RenderingEngine)}
                        className="w-full px-2.5 py-1.5 text-sm bg-zinc-800 border border-white/15 rounded-lg">
                  {RENDERING_ENGINE_OPTIONS.map(o => (
                    <option key={o.value} value={o.value} title={o.hint}>{o.label}</option>
                  ))}
                </select>
                <div className="mt-1 text-[11px] text-zinc-500">
                  {RENDERING_ENGINE_OPTIONS.find(o => o.value === bulkRenderEngine)?.hint}
                </div>
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-4 mt-4 border-t border-white/10">
              <button onClick={() => setBulkOpen(false)}
                      className="px-3 py-1.5 text-sm border border-white/15 rounded-lg hover:bg-white/5">
                Cancel
              </button>
              <button onClick={queueSelected} disabled={bulkPlatforms.length === 0 || busy === 'bulk'}
                      className="px-3 py-1.5 text-sm font-medium bg-amber-400 text-zinc-950 rounded-lg hover:bg-amber-300 disabled:opacity-40">
                Queue {selected.length}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* What a batch actually did. A batch of twenty that quietly became
          fifteen is worse than one that names the five. */}
      {bulkResult && bulkResult.why.length > 0 && (
        <div className="bg-zinc-900/80 rounded-2xl border border-white/10 p-4">
          <div className="text-xs font-medium text-zinc-300 mb-1.5">
            {bulkResult.skipped + bulkResult.failed} of {bulkResult.queued + bulkResult.skipped + bulkResult.failed} were not queued
          </div>
          <ul className="space-y-1">
            {bulkResult.why.map((w, i) => (
              <li key={i} className="text-[11px] text-zinc-500">{w}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}
