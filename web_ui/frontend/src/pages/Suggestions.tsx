import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Lightbulb, Plus, RefreshCw, Sparkles, Trash2 } from 'lucide-react'
import { suggestionsApi } from '../lib/api'
import type { Suggestion } from '../types'

const NICHES = ['science', 'love', 'health', 'quotes']

export function Suggestions() {
  const [niche, setNiche] = useState('science')
  const [items, setItems] = useState<Suggestion[]>([])
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState<string | null>(null)
  const [notice, setNotice] = useState<{ tone: 'ok' | 'err'; text: string } | null>(null)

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
            <button onClick={() => run(`use-${s.id}`, () => suggestionsApi.use(s.id), 'Topic queued')}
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
    </div>
  )
}
