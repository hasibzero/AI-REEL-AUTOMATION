import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Check, Download, Loader2, RefreshCw } from 'lucide-react'
import { clsx } from 'clsx'
import { videosApi } from '../lib/api'
import { PLATFORM_LABEL, nicheLabel } from '../types'

interface VideoFile {
  platform: string
  ready: boolean
  url?: string | null
  size_mb?: number | null
}

interface VideoRow {
  topic_id: string
  topic_text: string
  niche: string
  status: string
  platforms: string[]
  created_at: string
  completed_at: string | null
  error_message: string | null
  videos: VideoFile[]
  images_done: number
  audio_done: number
  scene_count: number
  ready_count: number
  uploaded_at: string | null
}

const TERMINAL = new Set(['done', 'failed', 'cancelled', 'deleted'])


// Which videos are still to be posted, for the "not yet uploaded" filter.
type UploadFilter = 'all' | 'pending' | 'uploaded'

function fmtDur(sec: number | null | undefined) {
  if (sec === null || sec === undefined) return '—'
  if (sec < 60) return `${Math.round(sec)}s`
  return `${Math.floor(sec / 60)}m ${Math.round(sec % 60)}s`
}

function fmtDay(value: string | null) {
  if (!value) return null
  const d = new Date(value.includes('T') ? value : value.replace(' ', 'T'))
  if (Number.isNaN(d.getTime())) return null
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

export function Downloads() {
  const [rows, setRows] = useState<VideoRow[]>([])
  const [loading, setLoading] = useState(true)
  // Bumped every poll so elapsed timers re-render even when rows are identical.
  const [, setTick] = useState(0)
  const [filter, setFilter] = useState<UploadFilter>('pending')
  // The topic being ticked, so only that row shows a spinner and an
  // optimistic tick cannot be applied twice by a fast double-click.
  const [saving, setSaving] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      const r = await videosApi.list()
      setRows(r.data.videos)
    } catch {
      /* keep last rows; next poll retries */
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])

  // Real-time feed: poll fast while anything is in flight, slow otherwise.
  const live = rows.some(r => !TERMINAL.has(r.status))
  useEffect(() => {
    const id = setInterval(() => {
      load()
      setTick(t => t + 1)
    }, live ? 3000 : 15000)
    return () => clearInterval(id)
  }, [load, live])

  const toggle = useCallback(async (topicId: string, next: boolean) => {
    setSaving(topicId)
    setNotice(null)
    // Apply immediately: the tick is the user's own record of what they just
    // did, and waiting for a round trip makes it feel like the click was lost.
    setRows(prev => prev.map(r =>
      r.topic_id === topicId
        ? { ...r, uploaded_at: next ? new Date().toISOString() : null }
        : r))
    try {
      await videosApi.markUploaded(topicId, next)
    } catch (e: any) {
      // `load()` restores the server's truth rather than guessing what the
      // previous value was, so a failed tick never leaves a stale one on
      // screen.
      const detail = e?.response?.data?.detail
      setNotice(detail || 'Could not save that tick. Check the API is running.')
      load()
    } finally {
      setSaving(null)
    }
  }, [load])

  const readyAll = rows.filter(r => r.ready_count > 0)
  const uploaded = readyAll.filter(r => !!r.uploaded_at)
  const pending = readyAll.filter(r => !r.uploaded_at)
  const busy = rows.filter(r => r.ready_count === 0)

  const shown = filter === 'uploaded' ? uploaded : filter === 'pending' ? pending : readyAll

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="font-display text-xl font-bold tracking-tight text-zinc-100">Downloads</h1>
          <p className="text-sm text-zinc-500 mt-1">
            Finished videos, plus everything still rendering
            {live && <span className="ml-2 inline-flex items-center gap-1.5 text-xs text-emerald-400">
              <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-pulse" /> live
            </span>}
          </p>
        </div>
        <button onClick={() => { load(); setTick(t => t + 1) }}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm border border-white/15 rounded-lg hover:bg-white/5 text-zinc-300">
          <RefreshCw size={15} /> Refresh
        </button>
      </div>

      {loading ? (
        <div className="p-16 text-center text-zinc-500">Loading…</div>
      ) : (
        <>
          {/* What matters here is how many reels are still to post, so that
              is the headline: the download itself is the easy part. */}
          <section className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)] p-5">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div>
                <h2 className="font-display text-sm font-semibold text-zinc-200">
                  Uploading
                </h2>
                <p className="text-xs text-zinc-500 mt-1 tabular-nums">
                  {uploaded.length} of {readyAll.length} posted
                  {pending.length > 0
                    ? <span className="text-amber-300"> · {pending.length} to go</span>
                    : readyAll.length > 0 && <span className="text-emerald-400"> · all done</span>}
                </p>
                {/* Every finished video is also staged, under its own name, in
                    one flat folder -- so selecting them all at once for a
                    bulk upload does not mean hunting through
                    output/<niche>/<topic-id>/ for each platform. */}
                <p className="text-[11px] text-zinc-600 mt-1.5">
                  All videos are also in one folder:{' '}
                  <span className="font-mono text-zinc-500">H:\AI REEL\ready-to-upload</span>
                </p>
              </div>
              <div className="inline-flex rounded-lg border border-white/15 overflow-hidden text-xs">
                {([['pending', 'To upload'],
                   ['uploaded', 'Posted'],
                   ['all', 'All']] as [UploadFilter, string][]).map(([key, label]) => (
                  <button key={key} onClick={() => setFilter(key)}
                          className={clsx('px-3 py-1.5 transition-colors',
                            filter === key
                              ? 'bg-amber-500/20 text-amber-200 font-semibold'
                              : 'text-zinc-400 hover:bg-white/5')}>
                    {label}
                    {key === 'pending' && pending.length > 0 &&
                      <span className="ml-1.5 text-zinc-500 tabular-nums">{pending.length}</span>}
                  </button>
                ))}
              </div>
            </div>
            {readyAll.length > 0 && (
              <div className="mt-4 h-2 rounded-full bg-white/5 overflow-hidden">
                <div className="h-full bg-gradient-to-r from-emerald-400 to-teal-500 rounded-full transition-all"
                     style={{ width: `${Math.round((uploaded.length / readyAll.length) * 100)}%` }} />
              </div>
            )}
            {notice && (
              <p className="mt-3 text-xs text-red-400" role="alert">{notice}</p>
            )}
          </section>

          <section className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)]">
            <header className="px-5 py-3 border-b border-white/10">
              <h2 className="font-display text-sm font-semibold text-zinc-200">
                {filter === 'uploaded' ? 'Posted' : filter === 'pending' ? 'Ready to upload' : 'All videos'}
                {' '}({shown.reduce((n, r) => n + r.ready_count, 0)})
              </h2>
            </header>
            {shown.length === 0 ? (
              <p className="p-10 text-center text-sm text-zinc-500">
                {filter === 'uploaded'
                  ? 'Nothing ticked yet. Tick a reel once you have posted it.'
                  : filter === 'pending'
                  ? 'Everything is posted.'
                  : 'No finished videos yet.'}
              </p>
            ) : (
              <div className="divide-y divide-white/10">
                {shown.map(r => {
                  const done = !!r.uploaded_at
                  return (
                    <div key={r.topic_id}
                         className={clsx('p-4 flex flex-col sm:flex-row gap-4',
                                         done && 'bg-emerald-500/[0.04]')}>
                      {(r.videos.find(v => v.ready && v.url) != null) && (
                        <video
                          src={r.videos.find(v => v.ready && v.url)!.url!}
                          controls preload="metadata"
                          className="w-full sm:w-32 shrink-0 aspect-[9/16] rounded-lg bg-black object-cover"
                        />
                      )}
                      <div className="flex-1 min-w-0">
                        <Link to={`/topics/${r.topic_id}`}
                              className="text-sm font-medium text-zinc-100 hover:text-amber-200 break-words">
                          {r.topic_text}
                        </Link>
                        <p className="text-xs text-zinc-500 mt-0.5">
                          {nicheLabel(r.niche)} · {r.status}
                          {done && fmtDay(r.uploaded_at) && (
                            <span className="text-emerald-400"> · posted {fmtDay(r.uploaded_at)}</span>
                          )}
                        </p>
                        <div className="flex flex-wrap items-center gap-2 mt-2">
                          {r.videos.filter(v => v.ready).map(v => (
                            <a key={v.platform} href={v.url!} download
                               className="inline-flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-lg bg-emerald-500 text-zinc-950 font-semibold hover:bg-emerald-400">
                              <Download size={13} />
                              {PLATFORM_LABEL[v.platform] ?? v.platform}
                              {v.size_mb ? ` · ${v.size_mb}MB` : ''}
                            </a>
                          ))}
                          <button
                            onClick={() => toggle(r.topic_id, !done)}
                            disabled={saving === r.topic_id}
                            aria-pressed={done}
                            title={done ? 'Posted — click to undo' : 'Mark as posted to social media'}
                            className={clsx(
                              'inline-flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-lg font-semibold border transition-colors disabled:opacity-60',
                              done
                                ? 'bg-emerald-500/15 border-emerald-500/40 text-emerald-300 hover:bg-emerald-500/25'
                                : 'bg-white/5 border-white/15 text-zinc-300 hover:bg-white/10')}>
                            {saving === r.topic_id
                              ? <Loader2 size={13} className="animate-spin" />
                              : <span className={clsx(
                                  'w-3.5 h-3.5 rounded-[4px] border flex items-center justify-center',
                                  done ? 'bg-emerald-500 border-emerald-500'
                                       : 'border-zinc-500')}>
                                  {done && <Check size={11} strokeWidth={3.5} className="text-zinc-950" />}
                                </span>}
                            {done ? 'Posted' : 'Mark posted'}
                          </button>
                        </div>
                      </div>
                    </div>
                  )
                })}
              </div>
            )}
          </section>

          <section className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)]">
            <header className="px-4 sm:px-5 py-3 border-b border-white/10 flex flex-wrap items-center justify-between gap-3">
              <h2 className="font-display text-sm font-semibold text-zinc-200">
                In progress ({busy.length})
              </h2>
              {live && <span className="text-xs text-zinc-500 tabular-nums">updating…</span>}
            </header>
            {busy.length === 0 ? (
              <p className="p-10 text-center text-sm text-zinc-500">Queue is empty.</p>
            ) : (
              <div className="divide-y divide-white/10">
                {busy.map(r => (
                  <div key={r.topic_id} className="p-4 flex flex-col sm:flex-row sm:items-center gap-3">
                    <div className="flex-1 min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <Link to={`/topics/${r.topic_id}`}
                              className="text-sm font-medium text-zinc-100 hover:text-amber-200 break-words">
                          {r.topic_text}
                        </Link>
                        <span className={clsx(
                          'px-2 py-0.5 rounded-full text-xs font-medium inline-flex items-center gap-1.5',
                          'bg-amber-500/10 text-amber-300')}>
                          {r.status === 'rendering' || r.status === 'generating_images' || r.status === 'generating_tts'
                            ? <Loader2 size={12} className="animate-spin" /> : null}
                          {r.status}
                        </span>
                      </div>
                      <p className="text-xs text-zinc-500 mt-1 tabular-nums">
                        {nicheLabel(r.niche)} · images {r.images_done}/{r.scene_count} · voice {r.audio_done}/{r.scene_count}
                        {r.error_message && <span className="text-red-400"> · {r.error_message.slice(0, 100)}</span>}
                      </p>
                      {(r.scene_count > 0) && (
                        <div className="mt-2 h-1.5 rounded-full bg-white/5 overflow-hidden max-w-md">
                          <div className="h-full bg-gradient-to-r from-amber-400 to-violet-500 rounded-full transition-all"
                               style={{ width: `${Math.round(((r.images_done + r.audio_done) / Math.max(1, r.scene_count * 2)) * 100)}%` }} />
                        </div>
                      )}
                    </div>
                    <span className="text-xs text-zinc-600 tabular-nums shrink-0">
                      {fmtDur((Date.now() - new Date(r.created_at).getTime()) / 1000)} elapsed
                    </span>
                  </div>
                ))}
              </div>
            )}
          </section>
        </>
      )}
    </div>
  )
}
