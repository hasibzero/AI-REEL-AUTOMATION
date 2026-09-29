import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Lightbulb, Plus, RefreshCw, Sparkles, Trash2, X } from 'lucide-react'
import { suggestionsApi } from '../lib/api'
import { QUALITY_OPTIONS, type QualityTier, type Suggestion } from '../types'

const NICHES = ['science', 'love', 'health', 'quotes']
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
      await fn()
      setNotice({ tone: 'ok', text: ok })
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
          <h1 className="text-2xl font-bold text-gray-900 flex items-center gap-2">
            <Lightbulb size={22} /> Topic ideas
          </h1>
          <p className="text-sm text-gray-500">AI-mined trending angles per niche — one click to queue</p>
        </div>
        <div className="flex items-center gap-2">
          <select value={niche} onChange={e => setNiche(e.target.value)}
                  className="px-2.5 py-1.5 text-sm border border-gray-300 rounded-lg">
            {NICHES.map(n => <option key={n} value={n}>{n[0].toUpperCase() + n.slice(1)}</option>)}
          </select>
          <button onClick={() => run('gen', () => suggestionsApi.generate(niche, 10), 'Mining fresh ideas…')}
                  disabled={busy !== null}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50">
            {busy === 'gen' ? <RefreshCw size={15} className="animate-spin" /> : <Sparkles size={15} />}
            Mine ideas
          </button>
        </div>
      </div>

      {notice && (
        <div className={notice.tone === 'ok'
          ? 'px-4 py-2.5 rounded-lg border border-green-200 bg-green-50 text-sm text-green-800'
          : 'px-4 py-2.5 rounded-lg border border-red-200 bg-red-50 text-sm text-red-800'}>
          {notice.text}
        </div>
      )}

      <div className="bg-white rounded-xl border border-gray-200 shadow-sm divide-y divide-gray-100">
        {loading ? (
          <p className="p-8 text-center text-sm text-gray-500">Loading…</p>
        ) : items.length === 0 ? (
          <p className="p-8 text-center text-sm text-gray-500">
            No fresh ideas for {niche}. Hit <b>Mine ideas</b> to generate some.
          </p>
        ) : items.map(s => (
          <div key={s.id} className="px-4 py-3 flex items-center gap-3">
            <p className="flex-1 text-sm text-gray-800">{s.topic_text}</p>
            <span className="text-[11px] text-gray-400">{new Date(s.created_at).toLocaleDateString()}</span>
            <button onClick={() => {
                      setQueueFor(s)
                      setPlatforms(['tiktok', 'youtube_shorts', 'instagram_reels'])
                      setRequireApproval(false)
                      setQuality('balanced')
                    }}
                    disabled={busy !== null}
                    className="inline-flex items-center gap-1 px-2.5 py-1 text-xs bg-gray-900 text-white rounded-lg hover:bg-black disabled:opacity-50">
              <Plus size={13} /> Queue
            </button>
            <button onClick={() => run(`del-${s.id}`, () => suggestionsApi.dismiss(s.id), 'Dismissed')}
                    disabled={busy !== null}
                    className="p-1 text-gray-400 hover:text-red-600 disabled:opacity-50">
              <Trash2 size={15} />
            </button>
          </div>
        ))}
      </div>

      <Link to="/topics" className="text-sm text-blue-600 hover:text-blue-700">→ Go to Topics</Link>

      {/* Queue options */}
      {queueFor && (
        <div className="fixed inset-0 bg-black/50 flex items-start justify-center z-50 p-4 overflow-y-auto">
          <div className="bg-white rounded-xl shadow-xl max-w-md w-full my-8">
            <div className="p-5 border-b border-gray-100 flex items-center justify-between gap-3">
              <div className="min-w-0">
                <h2 className="text-lg font-semibold">Queue idea</h2>
                <p className="text-sm text-gray-500 truncate">{queueFor.topic_text}</p>
              </div>
              <button onClick={() => setQueueFor(null)} className="text-gray-400 hover:text-gray-600 shrink-0">
                <X size={18} />
              </button>
            </div>
            <div className="p-5 space-y-4">
              <div>
                <span className="text-xs font-medium text-gray-600">Platforms</span>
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
                <label className="mt-2 flex items-center gap-1.5 text-sm text-gray-700">
                  <input type="checkbox" checked={requireApproval}
                         onChange={e => setRequireApproval(e.target.checked)} />
                  Hold for script approval before generating
                </label>
              </div>

              <div>
                <div className="text-xs font-medium text-gray-600 mb-1">Image quality</div>
                <div className="grid grid-cols-3 gap-2">
                  {QUALITY_OPTIONS.map(q => (
                    <button key={q.value} type="button" onClick={() => setQuality(q.value)}
                            title={q.hint}
                            className={`px-2 py-1.5 text-xs rounded-lg border ${
                              quality === q.value
                                ? 'border-blue-600 bg-blue-50 text-blue-800 font-medium'
                                : 'border-gray-300 text-gray-600 hover:bg-gray-50'}`}>
                      {q.label}
                    </button>
                  ))}
                </div>
                <div className="mt-1 text-[11px] text-gray-500">
                  {QUALITY_OPTIONS.find(q => q.value === quality)?.hint}
                </div>
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button onClick={() => setQueueFor(null)}
                        className="px-3 py-1.5 text-sm border border-gray-300 rounded-lg hover:bg-gray-50">
                  Cancel
                </button>
                <button
                  onClick={() => {
                    const id = queueFor.id
                    setQueueFor(null)
                    run(`use-${id}`, () => suggestionsApi.use(id, {
                      platforms, require_approval: requireApproval, quality,
                    }), 'Topic queued')
                  }}
                  disabled={!platforms.length}
                  className="px-3 py-1.5 text-sm bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50">
                  Queue topic
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
