import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Download, Loader2, RefreshCw } from 'lucide-react'
import { clsx } from 'clsx'
import { videosApi } from '../lib/api'
import { nicheLabel } from '../types'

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
}

const TERMINAL = new Set(['done', 'failed', 'cancelled', 'deleted'])

const PLATFORM_LABEL: Record<string, string> = {
  tiktok: 'TikTok',
  youtube_shorts: 'Shorts',
  instagram_reels: 'Reels',
}

function fmtDur(sec: number | null | undefined) {
  if (sec === null || sec === undefined) return '—'
  if (sec < 60) return `${Math.round(sec)}s`
  return `${Math.floor(sec / 60)}m ${Math.round(sec % 60)}s`
}

export function Downloads() {
  const [rows, setRows] = useState<VideoRow[]>([])
  const [loading, setLoading] = useState(true)
  // Bumped every poll so elapsed timers re-render even when rows are identical.
  const [, setTick] = useState(0)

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

  const ready = rows.filter(r => r.ready_count > 0)
  const busy = rows.filter(r => r.ready_count === 0)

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
          <section className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)]">
            <header className="px-5 py-3 border-b border-white/10">
              <h2 className="font-display text-sm font-semibold text-zinc-200">
                Ready to download ({ready.reduce((n, r) => n + r.ready_count, 0)})
              </h2>
            </header>
            {ready.length === 0 ? (
              <p className="p-10 text-center text-sm text-zinc-500">No finished videos yet.</p>
            ) : (
              <div className="divide-y divide-white/10">
                {ready.map(r => (
                  <div key={r.topic_id} className="p-4 flex flex-col sm:flex-row gap-4">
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
                      </p>
                      <div className="flex flex-wrap gap-2 mt-2">
                        {r.videos.filter(v => v.ready).map(v => (
                          <a key={v.platform} href={v.url!} download
                             className="inline-flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-lg bg-emerald-500 text-zinc-950 font-semibold hover:bg-emerald-400">
                            <Download size={13} />
                            {PLATFORM_LABEL[v.platform] ?? v.platform}
                            {v.size_mb ? ` · ${v.size_mb}MB` : ''}
                          </a>
                        ))}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>

          <section className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)]">
            <header className="px-5 py-3 border-b border-white/10 flex items-center justify-between">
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
