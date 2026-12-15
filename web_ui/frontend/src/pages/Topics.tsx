import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { clsx } from 'clsx'
import { useTopics } from '../hooks/useTopics'
import { useVoices } from '../hooks/useVoices'
import { CAPTION_MODE_OPTIONS, CAPTION_OPTIONS, NICHES, PLATFORM_LABEL, PLATFORMS, QUALITY_OPTIONS, RENDERING_ENGINE_OPTIONS, TTS_ENGINE_OPTIONS, nicheLabel, type CaptionMode, type QualityTier, type Topic, type RenderingEngine, type TTSEngine } from '../types'
import { useModelOptions } from '../components/ModelPicker'
import { api, queueApi, videosApi } from '../lib/api'
import {
  Ban, Check, CheckCircle2, ChevronLeft, ChevronRight, Copy, Layers, Loader2, Plus,
  RefreshCw, RotateCcw, Search, Trash2, X, Zap,
} from 'lucide-react'

const STATUS_META: Record<string, { label: string; chip: string }> = {
  pending:           { label: 'Pending',    chip: 'bg-white/5 text-zinc-300' },
  queued:            { label: 'Queued',     chip: 'bg-sky-500/10 text-sky-300' },
  scripted:          { label: 'Scripted',   chip: 'bg-indigo-500/10 text-indigo-300' },
  generating_images: { label: 'Images',     chip: 'bg-violet-500/10 text-violet-300' },
  generating_tts:    { label: 'Voice',      chip: 'bg-pink-500/10 text-pink-300' },
  rendering:         { label: 'Rendering',  chip: 'bg-amber-500/10 text-amber-300' },
  done:              { label: 'Done',       chip: 'bg-emerald-500/10 text-emerald-300' },
  failed:            { label: 'Failed',     chip: 'bg-red-500/10 text-red-300' },
  cancelled:         { label: 'Cancelled',  chip: 'bg-white/10 text-zinc-400' },
}

const LIVE = ['queued', 'scripted', 'generating_images', 'generating_tts', 'rendering']


const fmtElapsed = (from?: string | null, to?: string | null) => {
  if (!from) return '—'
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

// How the "not uploaded" filter decides which rows qualify: a reel still
// rendering has nothing to post yet, so it is neither pending nor posted.
const POSTABLE = new Set(['done'])

type UploadFilter = 'all' | 'pending' | 'uploaded'

function isUploadable(t: Topic) {
  return POSTABLE.has(t.status)
}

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
  // 'pending' shows finished reels nobody has ticked yet; 'uploaded' shows the
  // posted ones. Filtering happens on the page, not the API, so toggling is
  // instant and does not lose the other filters.
  const [uploadFilter, setUploadFilter] = useState<UploadFilter>('all')
  // The row being ticked, so only it shows a spinner.
  const [ticking, setTicking] = useState<string | null>(null)

  const [draft, setDraft] = useState({
    niche: 'science', text: '', platforms: ['tiktok', 'youtube_shorts', 'instagram_reels'],
    caption_position: 'bottom', voice: '', tts_engine: 'kokoro' as TTSEngine, require_approval: false, quality: 'balanced' as QualityTier,
    caption_mode: 'karaoke' as CaptionMode, writing_model: 'auto',
    rendering_engine: 'comfyui' as RenderingEngine,
  })
  const modelOptions = useModelOptions()
  const { voices } = useVoices()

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
    let list = q ? topics.filter(t => t.topic_text.toLowerCase().includes(q)) : [...topics]
    if (uploadFilter !== 'all') {
      list = list.filter(t => uploadFilter === 'uploaded' ? !!t.uploaded_at : isUploadable(t))
    }
    if (sort === 'oldest') list.sort((a, b) => a.created_at.localeCompare(b.created_at))
    else if (sort === 'slowest') {
      list.sort((a, b) => (b.completed_at ?? b.updated_at ?? b.created_at).localeCompare(a.completed_at ?? a.updated_at ?? a.created_at))
    } else list.sort((a, b) => b.created_at.localeCompare(a.created_at))
    return list
  }, [topics, search, sort, uploadFilter])

  const uploadCounts = useMemo(() => {
    const done = topics.filter(isUploadable)
    return {
      pending: done.filter(t => !t.uploaded_at).length,
      uploaded: done.filter(t => !!t.uploaded_at).length,
    }
  }, [topics])

  // Tick straight from the list. Applied optimistically, because it records
  // something the user just did, and reloaded from the server on failure so a
  // tick can never appear saved when it is not.
  const tickUpload = async (t: Topic, next: boolean) => {
    setTicking(t.id)
    setNotice(null)
    try {
      await videosApi.markUploaded(t.id, next)
      await refetch()
      setNotice({ tone: 'ok', text: next ? 'Marked as uploaded' : 'Upload mark removed' })
    } catch (e: any) {
      const detail = e?.response?.data?.detail
      setNotice({ tone: 'err', text: detail || 'Could not save that tick' })
      await refetch()
    } finally {
      setTicking(null)
    }
  }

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

  const [dupeCheck, setDupeCheck] = useState<{
    loading: boolean
    data: { summary: { suggestion_dupes: number; topic_dupes: number; queued_vs_done: number } }
  } | null>(null)

  const runDupeCheck = async () => {
    setDupeCheck({ loading: true, data: { summary: { suggestion_dupes: 0, topic_dupes: 0, queued_vs_done: 0 } } })
    try {
      const res = await api.post('/topics/check-duplicates', {}, { timeout: 30000 })
      setDupeCheck({ loading: false, data: res.data })
      if (res.data.summary.suggestion_dupes || res.data.summary.topic_dupes) {
        setNotice({ tone: 'ok', text: `Found ${res.data.summary.suggestion_dupes} suggestion dupe(s) and ${res.data.summary.topic_dupes} topic dupe(s)` })
      } else {
        setNotice({ tone: 'ok', text: 'No duplicates found ✓' })
      }
    } catch (e: any) {
      console.error('Duplicate check error:', e)
      setDupeCheck(null)
      setNotice({ tone: 'err', text: e.response?.data?.detail || e.message || 'Duplicate check failed' })
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="font-display text-xl font-bold tracking-tight text-zinc-100">Topics</h1>
          <p className="text-sm text-zinc-500">Every video request and its state</p>
        </div>
        <div className="flex items-center gap-2">
          <button onClick={runDupeCheck} disabled={loading || busy || dupeCheck?.loading}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm border border-white/15 rounded-lg hover:bg-white/5 disabled:opacity-50">
            <Zap size={15} /> Check Duplicates
          </button>
          <button onClick={() => { refetch(); loadStats() }} disabled={loading || busy}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm border border-white/15 rounded-lg hover:bg-white/5 disabled:opacity-50">
            <RefreshCw size={15} className={loading ? 'animate-spin' : ''} /> Refresh
          </button>
          <button onClick={() => setShowCreate(true)}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm bg-amber-400 text-zinc-950 font-semibold rounded-lg hover:bg-amber-300">
            <Plus size={15} /> New topic
          </button>
        </div>
      </div>

      {notice && (
        <div className={clsx('flex items-center gap-2 px-3 py-2 rounded-lg border text-sm',
          notice.tone === 'ok' ? 'bg-emerald-500/10 border-green-200 text-green-800'
                               : 'bg-red-500/10 border-red-500/30 text-red-800')}>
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
                  !status ? 'bg-amber-400 text-zinc-950 border-amber-400' : 'bg-white/5 text-zinc-400 border-white/15 hover:bg-white/5')}>
          All <span className="opacity-60">{stats.all ?? 0}</span>
        </button>
        {chips.map(s => (
          <button key={s} onClick={() => { setStatus(s); setPage(0) }}
                  className={clsx('px-2.5 py-1 rounded-full text-xs font-medium border',
                    status === s ? 'bg-amber-400 text-zinc-950 border-amber-400'
                                  : 'bg-white/5 text-zinc-400 border-white/15 hover:bg-white/5')}>
            {STATUS_META[s]?.label ?? s} <span className="opacity-60">{stats[s] ?? 0}</span>
          </button>
        ))}
      </div>

      {/* Duplicate check results */}
      {dupeCheck && (
        <div className={clsx('flex flex-wrap items-center gap-3 px-3 py-2 rounded-lg border text-sm',
          dupeCheck.loading ? 'bg-blue-500/10 border-blue-500/30 text-blue-800 animate-pulse'
                              : 'bg-emerald-500/10 border-green-200 text-green-800')}>
          {dupeCheck.loading ? (
            <>
              <Loader2 size={15} className="animate-spin" />
              Checking for duplicates…
            </>
          ) : (
            <>
              <CheckCircle2 size={15} />
              Found {dupeCheck.data.summary.suggestion_dupes} suggestion dupe(s), {dupeCheck.data.summary.topic_dupes} topic dupe(s), {dupeCheck.data.summary.queued_vs_done} queued-vs-done dupe(s)
              <button onClick={runDupeCheck} className="ml-auto inline-flex items-center gap-1.5 px-2 py-1 text-xs border border-white/15 rounded hover:bg-white/5">
                <Zap size={12} /> Check again
              </button>
              <button onClick={() => setDupeCheck(null)} className="ml-2 opacity-60 hover:opacity-100">
                <X size={14} />
              </button>
            </>
          )}
        </div>
      )}

      {/* Toolbar */}
      <div className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)] p-3 flex flex-wrap items-center gap-2">
        <div className="relative flex-1 min-w-[180px]">
          <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-zinc-500" />
          <input value={search} onChange={e => setSearch(e.target.value)}
                 placeholder="Search topics…"
                 className="w-full pl-9 pr-3 py-1.5 text-sm border border-white/15 rounded-lg focus:ring-2 focus:ring-amber-400/40 focus:border-transparent" />
        </div>
        <select value={niche} onChange={e => { setNiche(e.target.value); setPage(0) }}
                className="px-2.5 py-1.5 text-sm border border-white/15 rounded-lg">
          <option value="">All niches</option>
          {NICHES.map(n => <option key={n} value={n}>{nicheLabel(n)}</option>)}
        </select>
        {/* Posting state, beside the other selectors because it is a way of
            narrowing the list the same way they are. "To upload" is the one
            worth defaulting to here too: a finished reel that has not been
            posted is the work still outstanding. */}
        <select value={uploadFilter} onChange={e => { setUploadFilter(e.target.value as UploadFilter); setPage(0) }}
                title="Show only reels that have, or have not, been posted to their social accounts"
                className="px-2.5 py-1.5 text-sm border border-white/15 rounded-lg">
          <option value="all">Any upload state</option>
          <option value="pending">
            Not uploaded{uploadCounts.pending > 0 ? ` (${uploadCounts.pending})` : ''}
          </option>
          <option value="uploaded">
            Uploaded{uploadCounts.uploaded > 0 ? ` (${uploadCounts.uploaded})` : ''}
          </option>
        </select>
        <select value={sort} onChange={e => setSort(e.target.value as any)}
                className="px-2.5 py-1.5 text-sm border border-white/15 rounded-lg">
          <option value="newest">Newest first</option>
          <option value="oldest">Oldest first</option>
          <option value="slowest">Longest running</option>
        </select>
      </div>

      {/* Bulk actions */}
      {selected.size > 0 && (
        <div className="flex flex-wrap items-center gap-2 px-3 py-2 rounded-lg bg-sky-500/10 border border-amber-400/30 text-sm">
          <span className="font-medium text-amber-200">{selected.size} selected</span>
          <button onClick={bulkCancel} disabled={busy}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-white/5 border border-red-500/30 text-red-300 hover:bg-red-500/10 disabled:opacity-50">
            <Ban size={13} /> Cancel
          </button>
          <button onClick={bulkRetry} disabled={busy}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-white/5 border border-white/15 hover:bg-white/5 disabled:opacity-50">
            <RotateCcw size={13} /> Retry
          </button>
          <button onClick={bulkDelete} disabled={busy}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-white/5 border border-white/15 hover:bg-white/5 disabled:opacity-50">
            <Trash2 size={13} /> Delete
          </button>
          <button onClick={() => setSelected(new Set())} className="ml-auto text-sky-300 hover:underline">
            Clear
          </button>
        </div>
      )}

      {/* Table */}
      <div className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)] overflow-hidden">
        {loading && topics.length === 0 ? (
          <p className="p-10 text-center text-sm text-zinc-500">Loading…</p>
        ) : visible.length === 0 ? (
          <p className="p-10 text-center text-sm text-zinc-500">
            {uploadFilter === 'pending' && topics.length > 0
              ? 'Every finished reel has been ticked as uploaded.'
              : uploadFilter === 'uploaded'
              ? 'Nothing ticked as uploaded yet.'
              : 'No topics match these filters.'}
          </p>
        ) : (
          <>
          {/* Phones get cards, not the table. Eight columns inside a 390px
              viewport leaves ~40px each, so even a scrollable table puts the
              topic text and the actions off screen -- which is the whole
              point of this page. The card keeps every column; it only changes
              the shape they take. */}
          <div className="md:hidden divide-y divide-white/10">
            {visible.map(t => {
              const meta = STATUS_META[t.status] ?? { label: t.status, chip: 'bg-white/5 text-zinc-300' }
              const live = LIVE.includes(t.status)
              const pickable = selected.has(t.id)
              return (
                <div key={t.id}
                     className={clsx('p-3.5 flex gap-3',
                                    pickable && 'bg-sky-500/10',
                                    t.uploaded_at && 'bg-emerald-500/[0.04]')}>
                  <div className="flex flex-col items-center gap-2 pt-0.5 shrink-0">
                    {isUploadable(t) && (
                      <button onClick={() => tickUpload(t, !t.uploaded_at)}
                              disabled={ticking === t.id}
                              title={t.uploaded_at ? 'Undo uploaded mark' : 'Mark as uploaded'}
                              aria-label={t.uploaded_at ? 'Undo uploaded mark' : 'Mark as uploaded'}
                              className={clsx(
                                'w-5 h-5 rounded border inline-flex items-center justify-center transition-colors disabled:opacity-60',
                                t.uploaded_at
                                  ? 'bg-emerald-500 border-emerald-500'
                                  : 'border-zinc-600 hover:border-emerald-400')}>
                        {ticking === t.id
                          ? <Loader2 size={12} className="animate-spin text-zinc-900" />
                          : t.uploaded_at && <Check size={13} strokeWidth={3.5} className="text-zinc-950" />}
                      </button>
                    )}
                    <input type="checkbox" checked={pickable} onChange={() => toggle(t.id)}
                           className="cursor-pointer" aria-label={`Select ${t.id}`} />
                  </div>

                  <div className="flex-1 min-w-0">
                    <Link to={`/topics/${t.id}`}
                          className="font-medium text-sm text-zinc-100 hover:text-sky-300 block break-words">
                      {t.topic_text}
                    </Link>
                    <div className="flex flex-wrap items-center gap-1 mt-1.5">
                      {t.platforms.map(p => (
                        <span key={p} className="px-1.5 py-0.5 rounded text-[10px] bg-sky-500/10 text-sky-300">
                          {PLATFORM_LABEL[p] ?? p}
                        </span>
                      ))}
                    </div>
                    <div className="flex flex-wrap items-center gap-x-2 gap-y-1 mt-1.5">
                      <span className="text-[10px] text-zinc-500 font-mono">{t.id.slice(0, 8)}</span>
                      <span className="px-1.5 py-0.5 rounded-full text-[10px] bg-white/5 text-zinc-300">
                        {nicheLabel(t.niche)}
                      </span>
                      <span className={clsx('px-2 py-0.5 rounded-full text-[10px] font-medium inline-flex items-center gap-1', meta.chip)}>
                        {live && <span className="w-1.5 h-1.5 rounded-full bg-current animate-pulse" />}
                        {meta.label}
                      </span>
                      <span className="text-[10px] text-zinc-500 tabular-nums">
                        {fmtElapsed(t.created_at, t.completed_at)}
                      </span>
                    </div>
                    {t.error_message && t.status !== 'done' && (
                      <p className="text-[10px] text-red-400 mt-1 break-words">{t.error_message}</p>
                    )}
                    {t.uploaded_at && (
                      <p className="text-[10px] text-emerald-400 mt-0.5">
                        posted {new Date(t.uploaded_at).toLocaleDateString()}
                      </p>
                    )}
                  </div>

                  <div className="flex flex-col items-end gap-1.5 shrink-0">
                    <Link to={`/topics/${t.id}`}
                          className="text-xs text-amber-300 hover:text-amber-200">Open</Link>
                    <button onClick={() => retryTopic(t.id)} title="Retry"
                            aria-label="Retry" className="text-zinc-500 hover:text-zinc-300">
                      <RotateCcw size={13} />
                    </button>
                    <button onClick={() => deleteTopic(t.id)} title="Delete"
                            aria-label="Delete" className="text-zinc-500 hover:text-red-400">
                      <Trash2 size={13} />
                    </button>
                  </div>
                </div>
              )
            })}
          </div>

          <div className="hidden md:block overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-white/5 text-xs text-zinc-500 uppercase tracking-wide">
                <tr>
                  {/* Leftmost: the tick the list is scanned for. It sits ahead
                      of the bulk-select checkbox because it answers "what is
                      still to post", which is what this page is read for;
                      selecting rows is the occasional action. */}
                  <th className="w-9 px-3 py-2" title="Ticked once the reel has been posted to its social accounts">
                    <span className="sr-only">Uploaded</span>
                  </th>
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
              <tbody className="divide-y divide-white/10">
                {visible.map(t => {
                  const meta = STATUS_META[t.status] ?? { label: t.status, chip: 'bg-white/5 text-zinc-300' }
                  const live = LIVE.includes(t.status)
                  return (
                    <tr key={t.id} className={clsx('hover:bg-white/5', selected.has(t.id) && 'bg-sky-500/10')}>
                      {/* Only a finished reel can be posted, so only a
                          finished reel offers the tick. */}
                      <td className="px-3 py-2.5">
                        {isUploadable(t) && (
                          <button onClick={() => tickUpload(t, !t.uploaded_at)}
                                  disabled={ticking === t.id}
                                  title={t.uploaded_at
                                    ? `Uploaded ${new Date(t.uploaded_at).toLocaleString()} — click to undo`
                                    : 'Mark as uploaded to social media'}
                                  aria-label={t.uploaded_at ? `Undo uploaded mark for ${t.id.slice(0, 8)}` : `Mark ${t.id.slice(0, 8)} as uploaded`}
                                  className={clsx(
                                    'w-4 h-4 rounded border inline-flex items-center justify-center shrink-0 transition-colors disabled:opacity-60',
                                    t.uploaded_at
                                      ? 'bg-emerald-500 border-emerald-500 hover:bg-emerald-400'
                                      : 'border-zinc-600 hover:border-emerald-400 hover:bg-emerald-500/10')}>
                            {ticking === t.id
                              ? <Loader2 size={11} className="animate-spin text-zinc-900" />
                              : t.uploaded_at && <Check size={12} strokeWidth={3.5} className="text-zinc-950" />}
                          </button>
                        )}
                      </td>
                      <td className="px-3 py-2.5">
                        <input type="checkbox" checked={selected.has(t.id)} onChange={() => toggle(t.id)}
                               className="cursor-pointer" aria-label={`Select ${t.id}`} />
                      </td>
                      <td className="px-3 py-2.5 max-w-xs">
                        <Link to={`/topics/${t.id}`} className="font-medium text-zinc-100 hover:text-sky-300 line-clamp-1">
                          {t.topic_text}
                        </Link>
                        <div className="flex items-center gap-2 mt-0.5">
                          <span className="text-[10px] text-zinc-500 font-mono">{t.id.slice(0, 8)}</span>
                          <button onClick={() => navigator.clipboard?.writeText(t.topic_text)}
                                  title="Copy topic text" className="text-zinc-600 hover:text-zinc-500">
                            <Copy size={11} />
                          </button>
                          {t.worker_id && <span className="text-[10px] text-zinc-500">· {t.worker_id}</span>}
                        </div>
                      </td>
                      <td className="px-3 py-2.5">
                        <span className="px-2 py-0.5 rounded-full text-xs bg-white/5 text-zinc-300">
                          {nicheLabel(t.niche)}
                        </span>
                      </td>
                      <td className="px-3 py-2.2">
                        <div className="flex flex-wrap gap-1">
                          {t.platforms.map(p => (
                            <span key={p} className="px-1.5 py-0.5 rounded text-[10px] bg-sky-500/10 text-sky-300">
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
                        {t.error_message && t.status !== 'done' && (
                          <p className="text-[10px] text-red-400 mt-0.5 max-w-[16ch] truncate" title={t.error_message}>
                            {t.error_message}
                          </p>
                        )}
                        {t.uploaded_at && (
                          <p className="text-[10px] text-emerald-400 mt-0.5 whitespace-nowrap"
                             title={`Uploaded ${new Date(t.uploaded_at).toLocaleString()}`}>
                            posted {new Date(t.uploaded_at).toLocaleDateString()}
                          </p>
                        )}
                      </td>
                      <td className="px-3 py-2.5 text-right tabular-nums text-zinc-500 whitespace-nowrap"
                          title={t.completed_at
                            ? `Started ${new Date(t.created_at).toLocaleString()} — finished ${new Date(t.completed_at).toLocaleString()}`
                            : 'Still running'}>
                        {fmtElapsed(t.created_at, t.completed_at)}
                      </td>
                      <td className="px-3 py-2.5">
                        <div className="flex items-center justify-end gap-1.5 whitespace-nowrap">
                          <Link to={`/topics/${t.id}`} className="text-xs text-amber-300 hover:text-amber-200">Open</Link>
                          {live && (
                            <button onClick={() => run(() => queueApi.cancelTopic(t.id), 'Topic cancelled')}
                                    disabled={busy} title="Cancel topic"
                                    className="text-zinc-500 hover:text-red-400 disabled:opacity-50">
                              <Ban size={14} />
                            </button>
                          )}
                          {!live && (
                            <>
                              <button onClick={() => run(() => retryTopic(t.id), 'Topic re-queued')}
                                      disabled={busy} title="Retry"
                                      className="text-zinc-500 hover:text-amber-300 disabled:opacity-50">
                                <RotateCcw size={14} />
                              </button>
                              <button onClick={() => run(() => deleteTopic(t.id), 'Topic deleted')}
                                      disabled={busy} title="Delete"
                                      className="text-zinc-500 hover:text-red-400 disabled:opacity-50">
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
          </>
        )}

        {/* Pagination */}
        <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 border-t border-white/10 text-xs text-zinc-500">
          <span>
            {stats.all != null && status === '' && niche === ''
              ? `${visible.length} shown · ${stats.all} total`
              : `${visible.length} shown`}
          </span>
          <div className="flex items-center gap-1">
            <button onClick={() => setPage(p => Math.max(0, p - 1))} disabled={page === 0 || busy}
                    className="p-1 rounded border border-white/15 hover:bg-white/5 disabled:opacity-40">
              <ChevronLeft size={14} />
            </button>
            <span className="px-2 tabular-nums">page {page + 1}</span>
            <button onClick={() => setPage(p => p + 1)}
                    disabled={visible.length < PAGE_SIZE || busy}
                    className="p-1 rounded border border-white/15 hover:bg-white/5 disabled:opacity-40">
              <ChevronRight size={14} />
            </button>
          </div>
        </div>
      </div>

      {/* Create modal */}
      {showCreate && (
        <div className="fixed inset-0 bg-black/70 backdrop-blur-sm flex items-start justify-center z-50 p-4 overflow-y-auto">
          <div className="bg-zinc-900 rounded-2xl border border-white/10 shadow-2xl max-w-lg w-full my-8">
            <div className="p-5 border-b border-white/10 flex flex-wrap items-center justify-between gap-3">
              <h2 className="font-display text-base font-semibold">New topics</h2>
              <button onClick={() => setShowCreate(false)} className="text-zinc-500 hover:text-zinc-400">
                <X size={18} />
              </button>
            </div>
            <div className="p-5 space-y-4">
              <div className="grid grid-cols-2 gap-3">
                <label className="block">
                  <span className="text-xs font-medium text-zinc-400">Niche</span>
                  <select value={draft.niche} onChange={e => setDraft({ ...draft, niche: e.target.value })}
                          className="mt-1 w-full px-2.5 py-1.5 text-sm border border-white/15 rounded-lg">
                    {NICHES.map(n => <option key={n} value={n}>{nicheLabel(n)}</option>)}
                  </select>
                </label>
                <label className="block">
                  <span className="text-xs font-medium text-zinc-400">Caption position</span>
                  <select value={draft.caption_position}
                          onChange={e => setDraft({ ...draft, caption_position: e.target.value })}
                          className="mt-1 w-full px-2.5 py-1.5 text-sm border border-white/15 rounded-lg">
                    {CAPTION_OPTIONS.map(o => (
                      <option key={o.value} value={o.value}>{o.label}</option>
                    ))}
                  </select>
                </label>
              </div>

              <label className="block">
                <span className="text-xs font-medium text-zinc-400">Voice</span>
                <select value={draft.voice} onChange={e => setDraft({ ...draft, voice: e.target.value })}
                        className="mt-1 w-full px-2.5 py-1.5 text-sm border border-white/15 rounded-lg">
                  <option value="">Auto (per niche)</option>
                  {voices.map(v => (
                    <option key={v.id} value={v.id}>{v.label} — {v.language}, {v.gender}</option>
                  ))}
                </select>
                <Link to="/voices" className="mt-1 inline-block text-[11px] text-amber-300 hover:text-amber-200">
                  Hear the voices →
                </Link>
              </label>

              <label className="block">
                <span className="text-xs font-medium text-zinc-400">TTS Engine</span>
                <select value={draft.tts_engine}
                        onChange={e => setDraft({ ...draft, tts_engine: e.target.value as TTSEngine })}
                        className="mt-1 w-full px-2.5 py-1.5 text-sm border border-white/15 rounded-lg">
                  {TTS_ENGINE_OPTIONS.map(o => (
                    <option key={o.value} value={o.value}>{o.label}</option>
                  ))}
                </select>
                <div className="mt-1 text-[11px] text-zinc-500">
                  {TTS_ENGINE_OPTIONS.find(o => o.value === draft.tts_engine)?.hint}
                </div>
              </label>

              <label className="block">
                <span className="text-xs font-medium text-zinc-400">
                  Topics <span className="text-zinc-500 font-normal">— one per line for a batch</span>
                </span>
                <textarea value={draft.text} rows={6} required
                          onChange={e => setDraft({ ...draft, text: e.target.value })}
                          placeholder={'Why black holes do not suck things in\nWhat happens if you stop breathing\nThe truth about the 5-second myth'}
                          className="mt-1 w-full px-2.5 py-2 text-sm border border-white/15 rounded-lg font-mono" />
              </label>

              <div>
                <span className="text-xs font-medium text-zinc-400">Platforms</span>
                <div className="mt-1 flex flex-wrap gap-3">
                  {PLATFORMS.map(p => (
                    <label key={p.value} className="flex items-center gap-1.5 text-sm">
                      <input type="checkbox" checked={draft.platforms.includes(p.value)}
                             onChange={e => setDraft({
                               ...draft,
                               platforms: e.target.checked
                                 ? [...draft.platforms, p.value]
                                 : draft.platforms.filter(x => x !== p.value),
                             })} />
                      {p.label}
                      <span className="text-[10px] text-zinc-600 tabular-nums">
                        {p.w}×{p.h}
                      </span>
                    </label>
                  ))}
                </div>
                <label className="mt-2 flex items-center gap-1.5 text-sm text-zinc-300">
                  <input type="checkbox" checked={draft.require_approval}
                         onChange={e => setDraft({ ...draft, require_approval: e.target.checked })} />
                  Hold for script approval before generating
                </label>

{draft.rendering_engine === 'comfyui' && (
                <div className="mt-3">
                  <div className="text-xs font-medium text-zinc-400 mb-1">Image quality</div>
                  <div className="grid grid-cols-3 gap-2">
                    {QUALITY_OPTIONS.map(q => (
                      <button key={q.value} type="button" onClick={() => setDraft({ ...draft, quality: q.value })}
                              title={q.hint}
                              className={`px-2 py-1.5 text-xs rounded-lg border ${
                                draft.quality === q.value
                                  ? 'border-amber-400 bg-amber-400/10 text-amber-200 font-medium'
                                  : 'border-white/15 text-zinc-400 hover:bg-white/5'}`}>
                        {q.label}
                      </button>
                    ))}
                  </div>
                  <div className="mt-1 text-[11px] text-zinc-500">
                    {QUALITY_OPTIONS.find(q => q.value === draft.quality)?.hint}
                  </div>
                </div>
              )}

                <div className="mt-3">
                  <div className="text-xs font-medium text-zinc-400 mb-1">Captions</div>
                  <div className="grid grid-cols-3 gap-2">
                    {CAPTION_MODE_OPTIONS.map(m => (
                      <button key={m.value} type="button" onClick={() => setDraft({ ...draft, caption_mode: m.value })}
                              title={m.hint}
                              className={`px-2 py-1.5 text-xs rounded-lg border ${
                                draft.caption_mode === m.value
                                  ? 'border-amber-400 bg-amber-400/10 text-amber-200 font-medium'
                                  : 'border-white/15 text-zinc-400 hover:bg-white/5'}`}>
                        {m.label}
                      </button>
                    ))}
                  </div>
                  <div className="mt-1 text-[11px] text-zinc-500">
                    {CAPTION_MODE_OPTIONS.find(m => m.value === draft.caption_mode)?.hint}
                  </div>
                </div>

                <div className="mt-3">
                  <div className="text-xs font-medium text-gray-600 mb-1">Writing model</div>
                  <select value={draft.writing_model}
                          onChange={e => setDraft({ ...draft, writing_model: e.target.value })}
                          className="w-full text-xs px-2 py-1.5 rounded-lg border border-gray-300 bg-white">
                    <option value="auto">auto (chain order)</option>
                    {modelOptions.map(o => (
                      <option key={o.value} value={o.value}>{o.label}</option>
                    ))}
                  </select>
                  <div className="mt-1 text-[11px] text-gray-500">
                    One call writes the script and the image prompts together, so one
                    model does both. Pin it when the default is too weak.
                  </div>
                </div>

                <div className="mt-3">
                  <div className="text-xs font-medium text-zinc-400 mb-1">Rendering engine</div>
                  <select value={draft.rendering_engine}
                          onChange={e => setDraft({ ...draft, rendering_engine: e.target.value as RenderingEngine })}
                          className="w-full text-xs px-2 py-1.5 rounded-lg border border-white/15 bg-zinc-800">
                    {RENDERING_ENGINE_OPTIONS.map(o => (
                      <option key={o.value} value={o.value}>{o.label}</option>
                    ))}
                  </select>
                  <div className="mt-1 text-[11px] text-zinc-500">
                    {RENDERING_ENGINE_OPTIONS.find(o => o.value === draft.rendering_engine)?.hint}
                  </div>
                </div>
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button onClick={() => setShowCreate(false)}
                        className="px-3 py-1.5 text-sm border border-white/15 rounded-lg hover:bg-white/5">
                  Cancel
                </button>
                <button onClick={submitDraft} disabled={busy || !draft.text.trim() || !draft.platforms.length}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm bg-amber-400 text-zinc-950 font-semibold rounded-lg hover:bg-amber-300 disabled:opacity-50">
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
