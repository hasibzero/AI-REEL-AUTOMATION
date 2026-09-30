import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Lightbulb, Plus, RefreshCw, Sparkles, Trash2, X, Zap } from 'lucide-react'
import { suggestionsApi } from '../lib/api'
import { useModelOptions } from '../components/ModelPicker'
import { CAPTION_MODE_OPTIONS, CAPTION_OPTIONS, NICHES, QUALITY_OPTIONS, nicheLabel, type CaptionMode, type QualityTier, type Suggestion } from '../types'

const PLATFORMS = [
  { value: 'tiktok', label: 'TikTok' },
  { value: 'youtube_shorts', label: 'Shorts' },
  { value: 'instagram_reels', label: 'Reels' },
]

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
  const [batchOpen, setBatchOpen] = useState(false)
  const [batchNiche, setBatchNiche] = useState('science')
  const [batchCount, setBatchCount] = useState(10)
  const [batchPlatforms, setBatchPlatforms] = useState<string[]>(['tiktok', 'youtube_shorts', 'instagram_reels'])
  const [batchCaptionMode, setBatchCaptionMode] = useState<CaptionMode>('karaoke')
  const [batchCaptionPosition, setBatchCaptionPosition] = useState('bottom')
  const BATCH_COUNTS = [5, 10, 20, 30, 40, 50]
  const modelOptions = useModelOptions()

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

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="font-display text-xl font-bold tracking-tight text-zinc-100 flex items-center gap-2">
            <Lightbulb size={22} /> Topic ideas
          </h1>
          <p className="text-sm text-zinc-500">AI-mined trending angles per niche â€” one click to queue</p>
        </div>
        <div className="flex items-center gap-2">
          <select value={niche} onChange={e => setNiche(e.target.value)}
                  className="px-2.5 py-1.5 text-sm border border-white/15 rounded-lg">
            {NICHES.map(n => <option key={n} value={n}>{nicheLabel(n)}</option>)}
          </select>
          <button onClick={() => run('gen', () => suggestionsApi.generate(niche, 10), 'Mining fresh ideasâ€¦')}
                  disabled={busy !== null}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm bg-amber-400 text-zinc-950 font-semibold rounded-lg hover:bg-amber-300 disabled:opacity-50">
            {busy === 'gen' ? <RefreshCw size={15} className="animate-spin" /> : <Sparkles size={15} />}
            Mine ideas
          </button>
          <button onClick={() => { setBatchNiche(niche); setBatchCount(10); setBatchPlatforms(['tiktok', 'youtube_shorts', 'instagram_reels']); setBatchCaptionMode('karaoke'); setBatchCaptionPosition('bottom'); setBatchOpen(true) }}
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
        {loading ? (
          <p className="p-8 text-center text-sm text-zinc-500">Loadingâ€¦</p>
        ) : items.length === 0 ? (
          <p className="p-8 text-center text-sm text-zinc-500">
            No fresh ideas for {niche}. Hit <b>Mine ideas</b> to generate some.
          </p>
        ) : items.map(s => (
          <div key={s.id} className="px-4 py-3 flex items-center gap-3">
            <p className="flex-1 text-sm text-zinc-200">{s.topic_text}</p>
            <span className="text-[11px] text-zinc-500">{new Date(s.created_at).toLocaleDateString()}</span>
            <button onClick={() => {
                      setQueueFor(s)
                      setPlatforms(['tiktok', 'youtube_shorts', 'instagram_reels'])
                      setRequireApproval(false)
                      setQuality('balanced')
                      setWritingModel('auto')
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

      <Link to="/topics" className="text-sm text-amber-300 hover:text-amber-200">â†’ Go to Topics</Link>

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
                      writing_model: writingModel,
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
                    setBatchOpen(false)
                    run('batch', async () => {
                      const r = await suggestionsApi.batch({
                        niche: n, count: c, platforms: batchPlatforms,
                        caption_mode: mode, caption_position: pos,
                        require_approval: requireApproval, quality,
                        writing_model: writingModel,
                      })
                      return `Batch queued: ${r.data.queued}/${r.data.requested} ${n} topics (${r.data.mined} ideas mined) — captions: ${mode}, ${pos}`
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
    </div>
  )
}
