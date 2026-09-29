import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { clsx } from 'clsx'
import { useTopics } from '../hooks/useTopics'
import { CAPTION_OPTIONS, QUALITY_OPTIONS, VOICE_OPTIONS, type QualityTier } from '../types'
import { api, queueApi } from '../lib/api'
import {
  Ban, CheckCircle2, ChevronLeft, ChevronRight, Copy, Layers, Plus,
  RefreshCw, RotateCcw, Search, Trash2, X,
} from 'lucide-react'

const NICHES = ['science', 'love', 'health', 'quotes']

const STATUS_META: Record<string, { label: string; chip: string }> = {
  pending:           { label: 'Pending',    chip: 'bg-gray-100 text-gray-700' },
  queued:            { label: 'Queued',     chip: 'bg-blue-100 text-blue-700' },
  scripted:          { label: 'Scripted',   chip: 'bg-indigo-100 text-indigo-700' },
  generating_images: { label: 'Images',     chip: 'bg-purple-100 text-purple-700' },
  generating_tts:    { label: 'Voice',      chip: 'bg-pink-100 text-pink-700' },
  rendering:         { label: 'Rendering',  chip: 'bg-amber-100 text-amber-700' },
  done:              { label: 'Done',       chip: 'bg-green-100 text-green-700' },
  failed:            { label: 'Failed',     chip: 'bg-red-100 text-red-700' },
  cancelled:         { label: 'Cancelled',  chip: 'bg-gray-200 text-gray-600' },
}

const LIVE = ['queued', 'scripted', 'generating_images', 'generating_tts', 'rendering']

const PLATFORM_LABEL: Record<string, string> = {
  tiktok: 'TikTok',
  youtube_shorts: 'Shorts',
  instagram_reels: 'Reels',
}

const fmtElapsed = (from?: string | null, to?: string | null) => {
  if (!from) return 'â€”'
  const start = new Date(from).getTime()
  const end = to ? new Date(to).getTime() : Date.now()
  let s = Math.max(0, Math.round((end - start) / 1000))
  if (s < 60) return `${s}s`
  const parts: string[] = []
  const d = Math.floor(s / 86400); s %= 86400
  const h = Math.floor(s / 3600); s %= 3600
  const m = Math.floor(s / 60); s %= 60
  if (d) parts.push(`${d}d`)
  if (h) parts.push(`${h}h`)
  if (m) parts.push(`${m}m`)
  if (s || !parts.length) parts.push(`${s}s`)
  return parts.join(' ')
}

const PAGE_SIZE = 25

export function Topics() {
  const [status, setStatus] = useState('')
  const [niche, setNiche] = useState('')
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(0)
  const [sort, setSort] = useState<'newest' | 'oldest' | 'slowest'>('newest')
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [stats, setStats] = useState<Record<string, number>>({})
  const [showCreate, setShowCreate] = useState(false)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState<{ tone: 'ok' | 'err'; text: string } | null>(null)

  const [draft, setDraft] = useState({
    niche: 'science', text: '', platforms: ['tiktok', 'youtube_shorts', 'instagram_reels'],
    caption_position: 'middle', voice: '', require_approval: false, quality: 'balanced' as QualityTier,
  })

  const { topics, loading, createTopic, retryTopic, deleteTopic, refetch } = useTopics(
    { status: status || undefined, niche: niche || undefined, limit: PAGE_SIZE, offset: page * PAGE_SIZE },
    8000,
  )

  const loadStats = async () => {
    try {
      const r = await api.get('/api/topics/stats')
      setStats(r.data)
    } catch { /* chips simply stay empty */ }
  }
  useEffect(() => { loadStats() }, [topics.length, status, niche])

  const visible = useMemo(() => {
    const q = search.trim().toLowerCase()
    const list = q ? topics.filter(t => t.topic_text.toLowerCase().includes(q)) : [...topics]
    if (sort === 'oldest') list.sort((a, b) => a.created_at.localeCompare(b.created_at))
    else if (sort === 'slowest') {
      list.sort((a, b) => (b.completed_at ?? b.updated_at ?? b.created_at).localeCompare(a.completed_at ?? a.updated_at ?? a.created_at))
    } else list.sort((a, b) => b.created_at.localeCompare(a.created_at))
    return list
  }, [topics, search, sort])

  const allSelected = visible.length > 0 && visible.every(t => selected.has(t.id))
  const toggle = (id: string) => setSelected(prev => {
    const next = new Set(prev)
    next.has(id) ? next.delete(id) : next.add(id)
    return next
  })
  const toggleAll = () => setSelected(prev => {
    const next = new Set(prev)
    if (allSelected) visible.forEach(t => next.delete(t.id))
    else visible.forEach(t => next.add(t.id))
    return next
  })

  const run = async (fn: () => Promise<unknown>, ok: string) => {
    setBusy(true)
    try {
      await fn()
      setNotice({ tone: 'ok', text: ok })
      setSelected(new Set())
      await refetch()
      await loadStats()
    } catch (e: any) {
      setNotice({ tone: 'err', text: e?.response?.data?.detail ?? 'Action failed' })
    } finally {
      setBusy(false)
    }
  }

  const bulkCancel = () => run(async () => {
    for (const id of selected) await queueApi.cancelTopic(id)
  }, `Cancelled ${selected.size} topic(s)`)

  const bulkRetry = () => run(async () => {
    for (const id of selected) await retryTopic(id)
  }, `Retrying ${selected.size} topic(s)`)

  const bulkDelete = () => run(async () => {
    if (!confirm(`Delete ${selected.size} topic(s)?`)) return
    for (const id of selected) await deleteTopic(id)
  }, `Deleted ${selected.size} topic(s)`)

  const submitDraft = async () => {
    const lines = draft.text.split('\n').map(s => s.trim()).filter(Boolean)
    if (!lines.length) return
    setBusy(true)
    let ok = 0
    try {
      for (const line of lines) {
        try {
          await createTopic({ ...draft, topic_text: line, voice: draft.voice || null })
          ok++
        } catch { /* keep going with the rest of the batch */ }
      }
      setNotice({ tone: 'ok', text: `Queued ${ok}/${lines.length} topic(s)` })
      setShowCreate(false)
      setDraft({ ...draft, text: '' })
      await refetch()
      await loadStats()
    } finally {
      setBusy(false)
    }
  }

  const chips = useMemo(() => {
    const keys = Object.keys(stats).filter(k => k !== 'all')
    const order = ['pending', 'queued', 'scripted', 'generating_images', 'generating_tts',
                   'rendering', 'done', 'failed', 'cancelled']
    return order.filter(k => keys.includes(k) || stats[k])
  }, [stats])

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-gray-900">Topics</h1>
          <p className="text-sm text-gray-500">Every video request and its state</p>
        </div>
        <div className="flex items-center gap-2">
          <button onClick={() => { refetch(); loadStats() }} disabled={loading || busy}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm border border-gray-300 rounded-lg hover:bg-gray-50 disabled:opacity-50">
            <RefreshCw size={15} className={loading ? 'animate-spin' : ''} /> Refresh
          </button>
          <button onClick={() => setShowCreate(true)}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm bg-blue-600 text-white rounded-lg hover:bg-blue-700">
            <Plus size={15} /> New topic
          </button>
        </div>
      </div>

      {notice && (
        <div className={clsx('flex items-center gap-2 px-3 py-2 rounded-lg border text-sm',
          notice.tone === 'ok' ? 'bg-green-50 border-green-200 text-green-800'
                               : 'bg-red-50 border-red-200 text-red-800')}>
          {notice.tone === 'ok' ? <CheckCircle2 size={15} /> : <X size={15} />}
          {notice.text}
          <button onClick={() => setNotice(null)} className="ml-auto opacity-60 hover:opacity-100">
            <X size={14} />
          </button>
        </div>
      )}

      {/* Status filter chips */}
      <div className="flex flex-wrap gap-1.5">
        <button onClick={() => { setStatus(''); setPage(0) }}
                className={clsx('px-2.5 py-1 rounded-full text-xs font-medium border',
                  !status ? 'bg-gray-900 text-white border-gray-900' : 'bg-white text-gray-600 border-gray-300 hover:bg-gray-50')}>
          All <span className="opacity-60">{stats.all ?? 0}</span>
        </button>
        {chips.map(s => (
          <button key={s} onClick={() => { setStatus(s); setPage(0) }}
                  className={clsx('px-2.5 py-1 rounded-full text-xs font-medium border',
                    status === s ? 'bg-gray-900 text-white border-gray-900'
                                  : 'bg-white text-gray-600 border-gray-300 hover:bg-gray-50')}>
            {STATUS_META[s]?.label ?? s} <span className="opacity-60">{stats[s] ?? 0}</span>
          </button>
        ))}
      </div>

      {/* Toolbar */}
      <div className="bg-white rounded-xl border border-gray-200 shadow-sm p-3 flex flex-wrap items-center gap-2">
        <div className="relative flex-1 min-w-[180px]">
          <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
          <input value={search} onChange={e => setSearch(e.target.value)}
                 placeholder="Search topicsâ€¦"
                 className="w-full pl-9 pr-3 py-1.5 text-sm border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-transparent" />
        </div>
        <select value={niche} onChange={e => { setNiche(e.target.value); setPage(0) }}
                className="px-2.5 py-1.5 text-sm border border-gray-300 rounded-lg">
          <option value="">All niches</option>
          {NICHES.map(n => <option key={n} value={n}>{n[0].toUpperCase() + n.slice(1)}</option>)}
        </select>
        <select value={sort} onChange={e => setSort(e.target.value as any)}
                className="px-2.5 py-1.5 text-sm border border-gray-300 rounded-lg">
          <option value="newest">Newest first</option>
          <option value="oldest">Oldest first</option>
          <option value="slowest">Longest running</option>
        </select>
      </div>

      {/* Bulk actions */}
      {selected.size > 0 && (
        <div className="flex flex-wrap items-center gap-2 px-3 py-2 rounded-lg bg-blue-50 border border-blue-200 text-sm">
          <span className="font-medium text-blue-900">{selected.size} selected</span>
          <button onClick={bulkCancel} disabled={busy}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-white border border-red-200 text-red-700 hover:bg-red-50 disabled:opacity-50">
            <Ban size={13} /> Cancel
          </button>
          <button onClick={bulkRetry} disabled={busy}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-white border border-gray-300 hover:bg-gray-50 disabled:opacity-50">
            <RotateCcw size={13} /> Retry
          </button>
          <button onClick={bulkDelete} disabled={busy}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-white border border-gray-300 hover:bg-gray-50 disabled:opacity-50">
            <Trash2 size={13} /> Delete
          </button>
          <button onClick={() => setSelected(new Set())} className="ml-auto text-blue-700 hover:underline">
            Clear
          </button>
        </div>
      )}

      {/* Table */}
      <div className="bg-white rounded-xl border border-gray-200 shadow-sm overflow-hidden">
        {loading && topics.length === 0 ? (
          <p className="p-10 text-center text-sm text-gray-400">Loadingâ€¦</p>
        ) : visible.length === 0 ? (
          <p className="p-10 text-center text-sm text-gray-400">No topics match these filters.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-gray-50 text-xs text-gray-500 uppercase tracking-wide">
                <tr>
                  <th className="w-9 px-3 py-2">
                    <input type="checkbox" checked={allSelected} onChange={toggleAll}
                           className="cursor-pointer" aria-label="Select all" />
                  </th>
                  <th className="text-left px-3 py-2 font-medium">Topic</th>
                  <th className="text-left px-3 py-2 font-medium">Niche</th>
                  <th className="text-left px-3 py-2 font-medium">Platforms</th>
                  <th className="text-left px-3 py-2 font-medium">Status</th>
                  <th className="text-right px-3 py-2 font-medium" title="Final total for finished topics, running time otherwise">Total time</th>
                  <th className="px-3 py-2" />
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {visible.map(t => {
                  const meta = STATUS_META[t.status] ?? { label: t.status, chip: 'bg-gray-100 text-gray-700' }
                  const live = LIVE.includes(t.status)
                  return (
                    <tr key={t.id} className={clsx('hover:bg-gray-50', selected.has(t.id) && 'bg-blue-50/40')}>
                      <td className="px-3 py-2.5">
                        <input type="checkbox" checked={selected.has(t.id)} onChange={() => toggle(t.id)}
                               className="cursor-pointer" aria-label={`Select ${t.id}`} />
                      </td>
                      <td className="px-3 py-2.5 max-w-xs">
                        <Link to={`/topics/${t.id}`} className="font-medium text-gray-900 hover:text-blue-700 line-clamp-1">
                          {t.topic_text}
                        </Link>
                        <div className="flex items-center gap-2 mt-0.5">
                          <span className="text-[10px] text-gray-400 font-mono">{t.id.slice(0, 8)}</span>
                          <button onClick={() => navigator.clipboard?.writeText(t.topic_text)}
                                  title="Copy topic text" className="text-gray-300 hover:text-gray-500">
                            <Copy size={11} />
                          </button>
                          {t.worker_id && <span className="text-[10px] text-gray-400">Â· {t.worker_id}</span>}
                        </div>
                      </td>
                      <td className="px-3 py-2.5">
                        <span className="px-2 py-0.5 rounded-full text-xs bg-gray-100 text-gray-700 capitalize">
                          {t.niche}
                        </span>
                      </td>
                      <td className="px-3 py-2.2">
                        <div className="flex flex-wrap gap-1">
                          {t.platforms.map(p => (
                            <span key={p} className="px-1.5 py-0.5 rounded text-[10px] bg-blue-50 text-blue-700">
                              {PLATFORM_LABEL[p] ?? p}
                            </span>
                          ))}
                        </div>
                      </td>
                      <td className="px-3 py-2.5">
                        <span className={clsx('px-2 py-0.5 rounded-full text-xs font-medium inline-flex items-center gap-1', meta.chip)}>
                          {live && <span className="w-1.5 h-1.5 rounded-full bg-current animate-pulse" />}
                          {meta.label}
                        </span>
                        {t.error_message && (
                          <p className="text-[10px] text-red-600 mt-0.5 max-w-[16ch] truncate" title={t.error_message}>
                            {t.error_message}
                          </p>
                        )}
                      </td>
                      <td className="px-3 py-2.5 text-right tabular-nums text-gray-500 whitespace-nowrap"
                          title={t.completed_at
                            ? `Started ${new Date(t.created_at).toLocaleString()} â€” finished ${new Date(t.completed_at).toLocaleString()}`
                            : 'Still running'}>
                        {fmtElapsed(t.created_at, t.completed_at)}
                      </td>
                      <td className="px-3 py-2.5">
                        <div className="flex items-center justify-end gap-1.5 whitespace-nowrap">
                          <Link to={`/topics/${t.id}`} className="text-xs text-blue-600 hover:text-blue-700">Open</Link>
                          {live && (
                            <button onClick={() => run(() => queueApi.cancelTopic(t.id), 'Topic cancelled')}
                                    disabled={busy} title="Cancel topic"
                                    className="text-gray-400 hover:text-red-600 disabled:opacity-50">
                              <Ban size={14} />
                            </button>
                          )}
                          {!live && (
                            <>
                              <button onClick={() => run(() => retryTopic(t.id), 'Topic re-queued')}
                                      disabled={busy} title="Retry"
                                      className="text-gray-400 hover:text-blue-600 disabled:opacity-50">
                                <RotateCcw size={14} />
                              </button>
                              <button onClick={() => run(() => deleteTopic(t.id), 'Topic deleted')}
                                      disabled={busy} title="Delete"
                                      className="text-gray-400 hover:text-red-600 disabled:opacity-50">
                                <Trash2 size={14} />
                              </button>
                            </>
                          )}
                        </div>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}

        {/* Pagination */}
        <div className="flex items-center justify-between px-4 py-2.5 border-t border-gray-100 text-xs text-gray-500">
          <span>
            {stats.all != null && status === '' && niche === ''
              ? `${visible.length} shown Â· ${stats.all} total`
              : `${visible.length} shown`}
          </span>
          <div className="flex items-center gap-1">
            <button onClick={() => setPage(p => Math.max(0, p - 1))} disabled={page === 0 || busy}
                    className="p-1 rounded border border-gray-300 hover:bg-gray-50 disabled:opacity-40">
              <ChevronLeft size={14} />
            </button>
            <span className="px-2 tabular-nums">page {page + 1}</span>
            <button onClick={() => setPage(p => p + 1)}
                    disabled={visible.length < PAGE_SIZE || busy}
                    className="p-1 rounded border border-gray-300 hover:bg-gray-50 disabled:opacity-40">
              <ChevronRight size={14} />
            </button>
          </div>
        </div>
      </div>

      {/* Create modal */}
      {showCreate && (
        <div className="fixed inset-0 bg-black/50 flex items-start justify-center z-50 p-4 overflow-y-auto">
          <div className="bg-white rounded-xl shadow-xl max-w-lg w-full my-8">
            <div className="p-5 border-b border-gray-100 flex items-center justify-between">
              <h2 className="text-lg font-semibold">New topics</h2>
              <button onClick={() => setShowCreate(false)} className="text-gray-400 hover:text-gray-600">
                <X size={18} />
              </button>
            </div>
            <div className="p-5 space-y-4">
              <div className="grid grid-cols-2 gap-3">
                <label className="block">
                  <span className="text-xs font-medium text-gray-600">Niche</span>
                  <select value={draft.niche} onChange={e => setDraft({ ...draft, niche: e.target.value })}
                          className="mt-1 w-full px-2.5 py-1.5 text-sm border border-gray-300 rounded-lg">
                    {NICHES.map(n => <option key={n} value={n}>{n[0].toUpperCase() + n.slice(1)}</option>)}
                  </select>
                </label>
                <label className="block">
                  <span className="text-xs font-medium text-gray-600">Caption position</span>
                  <select value={draft.caption_position}
                          onChange={e => setDraft({ ...draft, caption_position: e.target.value })}
                          className="mt-1 w-full px-2.5 py-1.5 text-sm border border-gray-300 rounded-lg">
                    {CAPTION_OPTIONS.map(o => (
                      <option key={o.value} value={o.value}>{o.label}</option>
                    ))}
                  </select>
                </label>
              </div>

              <label className="block">
                <span className="text-xs font-medium text-gray-600">Voice</span>
                <select value={draft.voice} onChange={e => setDraft({ ...draft, voice: e.target.value })}
                        className="mt-1 w-full px-2.5 py-1.5 text-sm border border-gray-300 rounded-lg">
                  <option value="">Auto (per niche)</option>
                  {VOICE_OPTIONS.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
                </select>
              </label>

              <label className="block">
                <span className="text-xs font-medium text-gray-600">
                  Topics <span className="text-gray-400 font-normal">â€” one per line for a batch</span>
                </span>
                <textarea value={draft.text} rows={6} required
                          onChange={e => setDraft({ ...draft, text: e.target.value })}
                          placeholder={'Why black holes do not suck things in\nWhat happens if you stop breathing\nThe truth about the 5-second myth'}
                          className="mt-1 w-full px-2.5 py-2 text-sm border border-gray-300 rounded-lg font-mono" />
              </label>

              <div>
                <span className="text-xs font-medium text-gray-600">Platforms</span>
                <div className="mt-1 flex flex-wrap gap-3">
                  {['tiktok', 'youtube_shorts', 'instagram_reels'].map(p => (
                    <label key={p} className="flex items-center gap-1.5 text-sm">
                      <input type="checkbox" checked={draft.platforms.includes(p)}
                             onChange={e => setDraft({
                               ...draft,
                               platforms: e.target.checked
                                 ? [...draft.platforms, p]
                                 : draft.platforms.filter(x => x !== p),
                             })} />
                      {PLATFORM_LABEL[p]}
                    </label>
                  ))}
                </div>
                <label className="mt-2 flex items-center gap-1.5 text-sm text-gray-700">
                  <input type="checkbox" checked={draft.require_approval}
                         onChange={e => setDraft({ ...draft, require_approval: e.target.checked })} />
                  Hold for script approval before generating
                </label>

                <div className="mt-3">
                  <div className="text-xs font-medium text-gray-600 mb-1">Image quality</div>
                  <div className="grid grid-cols-3 gap-2">
                    {QUALITY_OPTIONS.map(q => (
                      <button key={q.value} type="button" onClick={() => setDraft({ ...draft, quality: q.value })}
                              title={q.hint}
                              className={`px-2 py-1.5 text-xs rounded-lg border ${
                                draft.quality === q.value
                                  ? 'border-blue-600 bg-blue-50 text-blue-800 font-medium'
                                  : 'border-gray-300 text-gray-600 hover:bg-gray-50'}`}>
                        {q.label}
                      </button>
                    ))}
                  </div>
                  <div className="mt-1 text-[11px] text-gray-500">
                    {QUALITY_OPTIONS.find(q => q.value === draft.quality)?.hint}
                  </div>
                </div>
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button onClick={() => setShowCreate(false)}
                        className="px-3 py-1.5 text-sm border border-gray-300 rounded-lg hover:bg-gray-50">
                  Cancel
                </button>
                <button onClick={submitDraft} disabled={busy || !draft.text.trim() || !draft.platforms.length}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50">
                  {busy ? <RefreshCw size={14} className="animate-spin" /> : <Layers size={14} />}
                  Queue {draft.text.split('\n').filter(s => s.trim()).length || ''} topic(s)
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
