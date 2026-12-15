import { useCallback, useEffect, useState } from 'react'
import { clsx } from 'clsx'
import { useParams, Link } from 'react-router-dom'
import {
  AlertTriangle, Ban, CheckCircle2, ChevronLeft, Clock, DollarSign, Download, Film,
  ImageOff, Loader2, Megaphone, Music4, PlayCircle, RefreshCw, RotateCcw, Trash2, Upload, XCircle,
} from 'lucide-react'
import { topicsApi, queueApi, publishApi } from '../lib/api'
import type {
  Topic, Scene, TopicJob, StageSummary, TopicOutputs, StageState, TopicCost, Publication, ActiveJob,
} from '../types'
import { CAPTION_MODE_OPTIONS, CAPTION_OPTIONS, PLATFORM_LABEL, QUALITY_OPTIONS, RENDERING_ENGINE_OPTIONS, TTS_ENGINE_OPTIONS, scriptModelLabel } from '../types'
import { ScenePromptPanel } from '../components/ScenePromptPanel'
import { ModelPicker, useModelOptions } from '../components/ModelPicker'

const STAGE_LABEL: Record<string, string> = {
  script: 'Script',
  generate_images: 'Images',
  generate_tts: 'Voice',
  render_video: 'Render',
}
const JOB_LABEL = STAGE_LABEL


const PUBLISH_PLATFORMS = [
  { key: 'youtube', label: 'YouTube Shorts' },
  { key: 'tiktok', label: 'TikTok' },
  { key: 'instagram', label: 'Instagram Reels' },
  { key: 'facebook', label: 'Facebook Reels' },
]

const fmtDur = (s?: number | null) => {
  if (s === null || s === undefined) return '\u2014'
  if (s < 60) return `${Math.round(s)}s`
  return `${Math.floor(s / 60)}m ${Math.round(s % 60)}s`
}

const TOPIC_TONE: Record<string, string> = {
  pending: 'bg-white/5 text-zinc-300',
  queued: 'bg-sky-500/10 text-sky-300',
  scripted: 'bg-indigo-500/10 text-indigo-300',
  generating_images: 'bg-violet-500/10 text-violet-300',
  generating_tts: 'bg-pink-500/10 text-pink-300',
  rendering: 'bg-amber-500/10 text-amber-300',
  awaiting_approval: 'bg-yellow-100 text-yellow-800',
  done: 'bg-emerald-500/10 text-emerald-300',
  failed: 'bg-red-500/10 text-red-300',
  cancelled: 'bg-white/10 text-zinc-400',
}

const RETRY_STAGES = [
  { key: 'script', label: 'Script' },
  { key: 'images', label: 'Images' },
  { key: 'tts', label: 'Voice' },
  { key: 'render', label: 'Render' },
]

const STAGE_TONE: Record<StageState, { bar: string; text: string; label: string }> = {
  pending:  { bar: 'bg-white/10', text: 'text-zinc-500', label: 'Pending' },
  queued:   { bar: 'bg-sky-400',  text: 'text-amber-300', label: 'Queued' },
  running:  { bar: 'bg-amber-400', text: 'text-amber-600', label: 'Running' },
  done:     { bar: 'bg-emerald-500', text: 'text-emerald-400', label: 'Done' },
  partial:  { bar: 'bg-yellow-400', text: 'text-yellow-600', label: 'Partial' },
  failed:   { bar: 'bg-red-500',   text: 'text-red-400', label: 'Failed' },
}

function ThumbnailCard({ topicId, hookDefault, scenesWithImages, current, onDone }: {
  topicId: string
  hookDefault: string
  scenesWithImages: number[]
  current: { url: string } | null
  onDone: () => void
}) {
  const [text, setText] = useState(hookDefault)
  const [scene, setScene] = useState<number | ''>('')
  const [position, setPosition] = useState('top')
  const [style, setStyle] = useState('classic')
  const [working, setWorking] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [preview, setPreview] = useState<string | null>(current?.url ?? null)

  // Refresh the default hook + preview when the topic loads.
  useEffect(() => {
    setText(hookDefault)
    setPreview(current?.url ?? null)
  }, [topicId]) // eslint-disable-line react-hooks/exhaustive-deps

  const generate = async () => {
    if (!text.trim() || working) return
    setWorking(true)
    setError(null)
    try {
      const r = await topicsApi.thumbnail(topicId, {
        text: text.trim(),
        position,
        style,
        ...(scene === '' ? {} : { scene_number: scene }),
      })
      setPreview(r.data.url)
      onDone()
    } catch (e: any) {
      setError(e?.response?.data?.detail ?? 'Thumbnail failed')
    } finally {
      setWorking(false)
    }
  }

  return (
    <section className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)]">
      <header className="px-5 py-3 border-b border-white/10 flex items-center justify-between">
        <h2 className="text-sm font-semibold text-zinc-200">Thumbnail cover</h2>
        <span className="text-xs text-zinc-500">on demand only</span>
      </header>
      <div className="p-5 flex flex-col sm:flex-row gap-4">
        <div className="w-full h-56 sm:w-28 sm:h-48 shrink-0 rounded-lg bg-white/5 overflow-hidden">
          {preview ? (
            <img src={preview} alt="Thumbnail cover" className="w-full h-full object-cover" />
          ) : (
            <div className="w-full h-full flex flex-col items-center justify-center text-zinc-600 gap-1">
              <ImageOff size={20} />
              <span className="text-[10px]">not generated</span>
            </div>
          )}
        </div>
        <div className="flex-1 min-w-0 space-y-2">
          <label className="block">
            <span className="text-xs font-medium text-zinc-400">
              Hook text <span className="text-zinc-500 font-normal">— short hits hardest, aim under 30 characters</span>
            </span>
            <input value={text} onChange={e => setText(e.target.value)} maxLength={60}
                   placeholder="e.g. Your brain is LYING to you"
                   className="mt-1 w-full px-2.5 py-1.5 text-sm border border-white/15 rounded-lg" />
            <div className="mt-0.5 text-[11px] text-zinc-500 text-right tabular-nums">{text.length}/60</div>
          </label>
          <div className="flex flex-wrap items-center gap-2">
            <label className="text-xs text-zinc-500 flex items-center gap-1.5">
              Artwork
              <select value={scene} onChange={e => setScene(e.target.value === '' ? '' : Number(e.target.value))}
                      className="px-2 py-1 text-xs border border-white/15 rounded-lg">
                <option value="">First scene</option>
                {scenesWithImages.map(n => <option key={n} value={n}>Scene {n}</option>)}
              </select>
            </label>
            <label className="text-xs text-zinc-500 flex items-center gap-1.5">
              Position
              <select value={position} onChange={e => setPosition(e.target.value)}
                      className="px-2 py-1 text-xs border border-white/15 rounded-lg">
                <option value="top">Top</option>
                <option value="middle">Middle</option>
                <option value="bottom">Bottom</option>
              </select>
            </label>
            <label className="text-xs text-zinc-500 flex items-center gap-1.5">
              Style
              <select value={style} onChange={e => setStyle(e.target.value)}
                      className="px-2 py-1 text-xs border border-white/15 rounded-lg">
                <option value="classic">Classic white</option>
                <option value="punch">Punch yellow</option>
                <option value="outline">Outline</option>
              </select>
            </label>
            <button onClick={generate} disabled={working || !text.trim() || !scenesWithImages.length}
                    className="inline-flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-lg bg-black text-white hover:bg-black disabled:opacity-50">
              {working ? <Loader2 size={13} className="animate-spin" /> : null}
              Generate thumbnail
            </button>
            {preview && (
              <a href={preview} download
                 className="inline-flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-lg border border-white/15 hover:bg-white/5">
                <Download size={13} /> Download
              </a>
            )}
          </div>
          {!scenesWithImages.length && (
            <p className="text-xs text-zinc-500">Needs at least one generated scene image.</p>
          )}
          {error && <p className="text-xs text-red-400">{error}</p>}
        </div>
      </div>
    </section>
  )
}

export function TopicDetail() {
  const { id } = useParams<{ id: string }>()
  const [topic, setTopic] = useState<Topic | null>(null)
  const [scenes, setScenes] = useState<Scene[]>([])
  const [stages, setStages] = useState<StageSummary[]>([])
  const [jobs, setJobs] = useState<TopicJob[]>([])
  const [active, setActive] = useState<ActiveJob | null>(null)
  const [outputs, setOutputs] = useState<TopicOutputs | null>(null)
  const [cost, setCost] = useState<TopicCost | null>(null)
  const [pubs, setPubs] = useState<Publication[]>([])
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [retryScriptModel, setRetryScriptModel] = useState('auto')
  const modelOptions = useModelOptions()

  const load = useCallback(async () => {
    if (!id) return
    try {
      const [t, j, o, c, p] = await Promise.all([
        topicsApi.get(id), topicsApi.jobs(id), topicsApi.outputs(id),
        topicsApi.cost(id).catch(() => ({ data: null })),
        publishApi.publications(id).catch(() => ({ data: { publications: [] } })),
      ])
      setTopic(t.data.topic)
      setScenes(t.data.scenes)
      setStages(j.data.stages)
      setJobs(j.data.jobs)
      setActive(j.data.active ?? null)
      setOutputs(o.data)
      setCost(c.data)
      setPubs(p.data.publications ?? [])
      setError(null)
    } catch {
      setError('Could not load topic')
    } finally {
      setLoading(false)
    }
  }, [id])

  useEffect(() => { load() }, [load])

  // Keep the operations view fresh while work is in flight. A script sits on
  // one status for several model calls, so poll faster while a job is running
  // to keep the progress line moving, and drop back when it is only queued.
  useEffect(() => {
    if (!topic || ['done', 'failed', 'cancelled', 'awaiting_approval'].includes(topic.status)) return
    const t = setInterval(load, active ? 1500 : 4000)
    return () => clearInterval(t)
  }, [topic, active, load])

  const act = async (key: string, fn: () => Promise<unknown>) => {
    setBusy(key)
    try {
      await fn()
      await load()
    } catch (e: any) {
      setError(e?.response?.data?.detail ?? 'Action failed')
    } finally {
      setBusy(null)
    }
  }

  if (loading) return <div className="p-16 text-center text-zinc-500">Loading…</div>
  if (error && !topic) return <div className="p-16 text-center text-red-400">{error}</div>
  if (!topic) return null

  const isLive = !['done', 'failed', 'cancelled', 'awaiting_approval'].includes(topic.status)
  const canChangeEngine = !['cancelled', 'awaiting_approval'].includes(topic.status)
  const created = new Date(topic.created_at)
  const finished = topic.completed_at ? new Date(topic.completed_at) : null
  const wall = finished ? (finished.getTime() - created.getTime()) / 1000 : null
  const readyVideos = outputs?.videos.filter(v => v.ready) ?? []
  const imagesDone = outputs?.scenes.filter(s => s.image).length ?? 0
  const audioDone = outputs?.scenes.filter(s => s.audio).length ?? 0

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex items-start gap-3 min-w-0">
          <Link to="/topics" className="mt-1 text-zinc-500 hover:text-zinc-400 shrink-0">
            <ChevronLeft size={22} />
          </Link>
          <div className="min-w-0">
            <h1 className="text-xl font-bold text-zinc-100 break-words">{topic.topic_text}</h1>
            <div className="flex flex-wrap items-center gap-2 mt-2 text-xs">
              <span className="px-2 py-0.5 rounded-full bg-white/5 text-zinc-300 capitalize">{topic.niche}</span>
              <span className={clsx('px-2 py-0.5 rounded-full font-medium',
                TOPIC_TONE[topic.status] ?? 'bg-white/5 text-zinc-300')}>
                {topic.status}
              </span>
              {topic.platforms.map(p => (
                <span key={p} className="px-2 py-0.5 rounded-full bg-sky-500/10 text-sky-300">
                  {PLATFORM_LABEL[p] ?? p}
                </span>
              ))}
              {scriptModelLabel(topic.script_model) && (
                <span className="px-2 py-0.5 rounded-full bg-violet-500/10 text-violet-300"
                      title={`Script written by ${topic.script_model}`}>
                  {scriptModelLabel(topic.script_model)}
                </span>
              )}
              <span className="text-zinc-500">started {created.toLocaleString()}</span>
              {wall !== null && <span className="text-zinc-500">took {fmtDur(wall)}</span>}
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          {isLive && (
            <label className="flex items-center gap-1.5 px-2.5 py-1.5 text-xs rounded-lg border border-white/15 bg-white/5">
              <span className="text-zinc-500">Quality</span>
              <select
                value={topic.quality ?? 'balanced'}
                disabled={busy === 'quality'}
                onChange={e => {
                  const quality = e.target.value
                  setTopic({ ...topic, quality } as typeof topic)
                  act('quality', () => topicsApi.updateSettings(topic.id, { quality }))
                }}
                className="bg-transparent font-medium text-zinc-200 outline-none"
              >
                {QUALITY_OPTIONS.map(q => (
                  <option key={q.value} value={q.value}>{q.label}</option>
                ))}
              </select>
            </label>
          )}
          {isLive && (
            <label className="flex items-center gap-1.5 px-2.5 py-1.5 text-xs rounded-lg border border-white/15 bg-white/5">
              <span className="text-zinc-500">Captions</span>
              <select
                value={topic.caption_mode ?? 'karaoke'}
                disabled={busy === 'caption_mode'}
                onChange={e => {
                  const caption_mode = e.target.value
                  setTopic({ ...topic, caption_mode } as typeof topic)
                  act('caption_mode', () => topicsApi.updateSettings(topic.id, { caption_mode }))
                }}
                className="bg-transparent font-medium text-zinc-200 outline-none"
              >
                {CAPTION_MODE_OPTIONS.map(m => (
                  <option key={m.value} value={m.value} title={m.hint}>{m.label}</option>
                ))}
              </select>
            </label>
          )}
          {canChangeEngine && (
            <label className="flex items-center gap-1.5 px-2.5 py-1.5 text-xs rounded-lg border border-white/15 bg-white/5">
              <span className="text-zinc-500">Position</span>
              <select
                value={topic.caption_position ?? 'bottom'}
                disabled={busy === 'caption_position'}
                onChange={e => {
                  const caption_position = e.target.value
                  setTopic({ ...topic, caption_position } as typeof topic)
                  act('caption_position', () => topicsApi.updateSettings(topic.id, { caption_position }))
                }}
                className="bg-transparent font-medium text-zinc-200 outline-none"
              >
                {CAPTION_OPTIONS.map(o => (
                  <option key={o.value} value={o.value}>{o.label}</option>
                ))}
              </select>
            </label>
          )}
          {isLive && (
            <ModelPicker
              label="Writing model"
              value={topic.writing_model ?? 'auto'}
              onChange={v => {
                setTopic({ ...topic, writing_model: v } as typeof topic)
                act('writing_model', () => topicsApi.updateSettings(topic.id, { writing_model: v }))
              }}
              disabled={busy === 'writing_model'}
            />
          )}
          {canChangeEngine && (
            <label className="flex items-center gap-1.5 px-2.5 py-1.5 text-xs rounded-lg border border-white/15 bg-white/5">
              <span className="text-zinc-500">Render engine</span>
              <select
                value={topic.rendering_engine ?? 'comfyui'}
                disabled={busy === 'rendering_engine'}
                onChange={e => {
                  const rendering_engine = e.target.value
                  setTopic({ ...topic, rendering_engine } as typeof topic)
                  act('rendering_engine', () => topicsApi.updateSettings(topic.id, { rendering_engine }))
                }}
                className="bg-transparent font-medium text-zinc-200 outline-none"
              >
                {RENDERING_ENGINE_OPTIONS.map(m => (
                  <option key={m.value} value={m.value} title={m.hint}>{m.label}</option>
                ))}
              </select>
            </label>
          )}
          {isLive && (
            <label className="flex items-center gap-1.5 px-2.5 py-1.5 text-xs rounded-lg border border-white/15 bg-white/5">
              <span className="text-zinc-500">TTS engine</span>
              <select
                value={topic.tts_engine ?? 'kokoro'}
                disabled={busy === 'tts_engine'}
                onChange={e => {
                  const tts_engine = e.target.value
                  setTopic({ ...topic, tts_engine } as typeof topic)
                  act('tts_engine', () => topicsApi.updateSettings(topic.id, { tts_engine }))
                }}
                className="bg-transparent font-medium text-zinc-200 outline-none"
              >
                {TTS_ENGINE_OPTIONS.map(m => (
                  <option key={m.value} value={m.value} title={m.hint}>{m.label}</option>
                ))}
              </select>
            </label>
          )}
          {isLive && (
            <button
              onClick={() => act('cancel', () => queueApi.cancelTopic(topic.id))}
              disabled={busy === 'cancel'}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm rounded-lg border border-red-500/30 text-red-300 hover:bg-red-500/10 disabled:opacity-50"
            >
              {busy === 'cancel' ? <Loader2 size={15} className="animate-spin" /> : <Ban size={15} />}
              Cancel topic
            </button>
          )}
          {!isLive && (
            <button
              onClick={() => act('retry', () => topicsApi.retry(topic.id))}
              disabled={busy === 'retry'}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm rounded-lg bg-black text-white hover:bg-black disabled:opacity-50"
            >
              {busy === 'retry' ? <Loader2 size={15} className="animate-spin" /> : <RotateCcw size={15} />}
              Retry
            </button>
          )}
          {topic.status === 'done' && (
            <button
              onClick={() => act('rerender', async () => {
                // Re-render with current settings (including potentially changed engine)
                await topicsApi.retryStage(topic.id, 'render')
              })}
              disabled={busy === 'rerender'}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm rounded-lg bg-violet-500/10 text-violet-300 border border-violet-500/30 hover:bg-violet-500/20 disabled:opacity-50"
            >
              {busy === 'rerender' ? <Loader2 size={15} className="animate-spin" /> : <Film size={15} />}
              Re-render
            </button>
          )}
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 px-4 py-2.5 rounded-lg border border-red-500/30 bg-red-500/10 text-sm text-red-800">
          <AlertTriangle size={16} /> {error}
        </div>
      )}

      {topic.status === 'awaiting_approval' && (
        <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 rounded-xl border border-amber-400/30 bg-amber-400/10">
          <p className="text-sm text-amber-200">
            <b>Script ready for review.</b> {scenes.length} scenes drafted — approve to start image + voice generation.
          </p>
          <button
            onClick={() => act('approve', () => topicsApi.approve(topic.id))}
            disabled={busy === 'approve'}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm rounded-lg bg-amber-400 text-zinc-950 font-semibold hover:bg-amber-300 disabled:opacity-50"
          >
            {busy === 'approve' ? <Loader2 size={15} className="animate-spin" /> : <CheckCircle2 size={15} />}
            Approve & generate
          </button>
        </div>
      )}

      {/* Asset progress */}
      <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-5 gap-3">
        <Stat label="Images ready" value={`${imagesDone}/${outputs?.scenes.length ?? 0}`}
              icon={imagesDone ? CheckCircle2 : ImageOff} tone={imagesDone ? 'green' : 'slate'} />
        <Stat label="Voice clips" value={`${audioDone}/${outputs?.scenes.length ?? 0}`}
              icon={Music4} tone={audioDone ? 'green' : 'slate'} />
        <Stat label="Videos ready" value={`${readyVideos.length}/${topic.platforms.length}`}
              icon={Film} tone={readyVideos.length ? 'green' : 'slate'} />
        <Stat label="Open jobs" value={jobs.filter(j => ['waiting', 'active'].includes(j.status)).length}
              icon={Loader2} tone="blue" />
        <Stat label="Cost so far" value={cost ? `$${cost.total_usd.toFixed(4)}` : '\u2026'}
              icon={DollarSign} tone="slate" />
      </div>

      {/* Stage stepper */}
      <section className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)] p-5">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
          <h2 className="text-sm font-semibold text-zinc-200">Pipeline stages</h2>
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-xs text-zinc-500 mr-1">Retry stage:</span>
            <select
              value={retryScriptModel}
              onChange={e => setRetryScriptModel(e.target.value)}
              title="Model for script retries"
              className="px-1.5 py-1 text-xs border border-white/15 rounded-lg bg-zinc-900 text-zinc-300 max-w-[9rem]">
              <option value="auto">script: auto</option>
              {modelOptions.map(o => (
                <option key={o.value} value={o.value}>script: {o.label}</option>
              ))}
            </select>
            {RETRY_STAGES.map(s => (
              <button key={s.key}
                onClick={() => act(`retry-${s.key}`, async () => {
                  if (s.key === 'script' && retryScriptModel !== 'auto') {
                    await topicsApi.updateSettings(topic.id, { writing_model: retryScriptModel })
                    setTopic(t => t ? { ...t, writing_model: retryScriptModel } as typeof t : t)
                  }
                  await topicsApi.retryStage(topic.id, s.key)
                })}
                disabled={busy !== null}
                className="px-2 py-1 text-xs border border-white/15 rounded-lg hover:bg-white/5 disabled:opacity-50">
                {busy === `retry-${s.key}` ? '…' : s.label}
              </button>
            ))}
          </div>
        </div>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          {stages.map(s => {
            const tone = STAGE_TONE[s.state]
            return (
              <div key={s.stage} className="rounded-lg border border-white/10 p-3">
                <div className={clsx('h-1.5 rounded-full mb-2', tone.bar)} />
                <p className="text-sm font-medium text-zinc-200">{STAGE_LABEL[s.stage] ?? s.stage}</p>
                <p className={clsx('text-xs mt-0.5', tone.text)}>{tone.label}</p>
                {s.total > 0 && (
                  <p className="text-xs text-zinc-500 mt-1 tabular-nums">
                    {s.completed}/{s.total} done
                    {s.failed > 0 && <span className="text-red-500"> · {s.failed} failed</span>}
                    {s.active > 0 && <span className="text-amber-600"> · {s.active} running</span>}
                  </p>
                )}
                {(s.running_sec ?? 0) > 0 ? (
                  <p className="text-xs text-amber-300 mt-1 tabular-nums">
                    running {fmtDur(s.running_sec)}
                  </p>
                ) : (s.seconds ?? 0) > 0 ? (
                  <p className="text-xs text-zinc-500 mt-1 tabular-nums">
                    total {fmtDur(s.seconds)}
                  </p>
                ) : null}
              </div>
            )
          })}
        </div>

        {active && (
          <div className="mt-3 rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-3">
            <div className="flex items-center gap-2 text-sm text-amber-200">
              <span className="relative flex h-2 w-2">
                <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-amber-400 opacity-75" />
                <span className="relative inline-flex rounded-full h-2 w-2 bg-amber-400" />
              </span>
              <span className="font-medium">
                {JOB_LABEL[active.job_type] ?? active.job_type} in progress
              </span>
              <span className="tabular-nums text-amber-300/80">
                {Math.round(active.running_sec)}s
              </span>
            </div>
            <p className="mt-1.5 text-xs text-amber-100/80">
              {active.progress_step ?? 'working'}
              {active.progress_note ? ` · ${active.progress_note}` : ''}
            </p>
            {active.progress_pct !== null && (
              <div className="mt-2 h-1.5 rounded-full bg-amber-500/15 overflow-hidden">
                <div
                  className="h-full bg-amber-400 transition-[width] duration-500 ease-out"
                  style={{ width: `${active.progress_pct}%` }}
                />
              </div>
            )}
          </div>
        )}
      </section>
      <section className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)]">
        <header className="px-5 py-3 border-b border-white/10 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-zinc-200 flex items-center gap-2">
            <PlayCircle size={15} className="text-zinc-500" /> Final video outputs
          </h2>
          <div className="flex items-center gap-2">
            <a href={topicsApi.exportUrl(topic.id)}
               className="inline-flex items-center gap-1.5 text-xs px-2.5 py-1.5 rounded-lg border border-white/15 hover:bg-white/5">
              <Download size={13} /> Export bundle
            </a>
            <label className="inline-flex items-center gap-1.5 text-xs px-2.5 py-1.5 rounded-lg border border-white/15 hover:bg-white/5 cursor-pointer">
              <Upload size={13} /> Reference image
              <input type="file" accept="image/png,image/jpeg,image/webp" className="hidden"
                onChange={e => {
                  const f = e.target.files?.[0]
                  if (f) act('ref', () => topicsApi.uploadReference(topic.id, f))
                  e.target.value = ''
                }} />
            </label>
          </div>
        </header>
        <div className="p-5 grid grid-cols-1 md:grid-cols-3 gap-4">
          {outputs?.videos.map(v => (
            <div key={v.platform} className="rounded-lg border border-white/10 overflow-hidden">
              <div className="px-3 py-2 bg-white/5 border-b border-white/10 flex items-center justify-between">
                <span className="text-sm font-medium">{PLATFORM_LABEL[v.platform] ?? v.platform}</span>
                {v.ready ? (
                  <span className="text-xs text-emerald-400">{v.file?.size_mb} MB</span>
                ) : (
                  <span className="text-xs text-zinc-500">not ready</span>
                )}
              </div>
              {v.ready ? (
                <>
                  <video src={v.file!.url} controls className="w-full bg-black" style={{ aspectRatio: '9 / 16' }} />
                  <div className="p-2">
                    <a href={v.file!.url} download
                       className="inline-flex items-center gap-1.5 text-xs px-2.5 py-1.5 rounded-lg bg-emerald-500 text-white hover:bg-emerald-400">
                      <Download size={13} /> Download
                    </a>
                  </div>
                </>
              ) : (
                <div className="flex flex-col items-center justify-center text-zinc-600 gap-1" style={{ aspectRatio: '9 / 16' }}>
                  <Film size={26} />
                  <span className="text-xs">renders after all scenes finish</span>
                </div>
              )}
            </div>
          ))}
        </div>
      </section>

      {/* Thumbnail (on demand) */}
      <ThumbnailCard
        topicId={topic.id}
        hookDefault={scenes[0]?.narration_text ?? topic.topic_text}
        scenesWithImages={(outputs?.scenes ?? []).filter(s => s.image).map(s => s.scene_number)}
        current={outputs?.thumbnail ?? null}
        onDone={load}
      />

      {/* Publish */}
      <section className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)]">
        <header className="px-5 py-3 border-b border-white/10 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-zinc-200 flex items-center gap-2">
            <Megaphone size={15} className="text-zinc-500" /> Publish
          </h2>
          <Link to="/channels" className="text-xs text-amber-300 hover:text-amber-200">Manage channels</Link>
        </header>
        <div className="p-5 grid grid-cols-1 sm:grid-cols-2 gap-3">
          {PUBLISH_PLATFORMS.map(p => {
            const mine = pubs.filter(x => x.platform === p.key)
            const latest = mine[mine.length - 1]
            return (
              <div key={p.key} className="rounded-lg border border-white/10 p-3">
                <div className="flex items-center justify-between">
                  <span className="text-sm font-medium text-zinc-200">{p.label}</span>
                  {latest?.status === 'posted' && latest.remote_url ? (
                    <a href={latest.remote_url} target="_blank" rel="noreferrer"
                       className="text-xs text-emerald-400 hover:text-emerald-300">View post →</a>
                  ) : latest ? (
                    <span className={clsx('text-xs',
                      latest.status === 'failed' ? 'text-red-400' : 'text-amber-600')}>
                      {latest.status}{latest.status === 'uploading' ? '…' : ''}
                    </span>
                  ) : (
                    <span className="text-xs text-zinc-500">not posted</span>
                  )}
                </div>
                {latest?.error && (
                  <p className="text-xs text-red-400 mt-1 break-words" title={latest.error}>
                    {latest.error.slice(0, 160)}
                  </p>
                )}
                <button
                  onClick={() => act(`pub-${p.key}`, () => publishApi.publish(topic.id, p.key))}
                  disabled={busy !== null || !readyVideos.length}
                  title={readyVideos.length ? `Post to ${p.label}` : 'Render a video first'}
                  className="mt-2 inline-flex items-center gap-1.5 text-xs px-2.5 py-1.5 rounded-lg bg-black text-white hover:bg-black disabled:opacity-50">
                  {busy === `pub-${p.key}` ? <Loader2 size={13} className="animate-spin" /> : <Upload size={13} />}
                  Post to {p.label}
                </button>
              </div>
            )
          })}
        </div>
      </section>

      {/* Scenes */}
      <section className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)]">
        <header className="px-5 py-3 border-b border-white/10 flex items-center justify-between">
          <h2 className="text-sm font-semibold text-zinc-200">Scenes &amp; assets</h2>
          <span className="text-xs text-zinc-500">{scenes.length} scenes</span>
        </header>
        {outputs && outputs.scenes.length > 0 ? (
          <div className="divide-y divide-white/10">
            {outputs.scenes.map(s => (
              <div key={s.scene_number} className="p-4 flex flex-col sm:flex-row gap-4">
                <div className="w-full h-56 sm:w-28 sm:h-48 shrink-0 rounded-lg bg-white/5 overflow-hidden relative">
                  {s.image ? (
                    <img src={s.image.url} alt={`Scene ${s.scene_number}`} className="w-full h-full object-cover" />
                  ) : (
                    <div className="w-full h-full flex flex-col items-center justify-center text-zinc-600 gap-1">
                      <ImageOff size={20} />
                      <span className="text-[10px]">no image</span>
                    </div>
                  )}
                  <span className="absolute top-1 left-1 px-1.5 py-0.5 rounded bg-black/60 text-white text-[10px]">
                    #{s.scene_number}
                  </span>
                </div>

                <div className="flex-1 min-w-0 space-y-2">
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <span className="px-2 py-0.5 rounded bg-white/5 text-zinc-400">{s.transition}</span>
                    <span className="px-2 py-0.5 rounded bg-white/5 text-zinc-400">caption: {s.caption_position}</span>
                    {s.duration !== null && (
                      <span className="px-2 py-0.5 rounded bg-white/5 text-zinc-400 flex items-center gap-1">
                        <Clock size={11} /> {fmtDur(s.duration)}
                      </span>
                    )}
                    <span className="flex-1" />
                    {topic.status !== 'rendering' && (
                      <button
                        onClick={() => {
                          if (!confirm(`Regenerate scene ${s.scene_number}'s image with a fresh seed? The old file is replaced.`)) return
                          act(`regen-${s.scene_number}`, () => topicsApi.regenerateSceneImage(topic.id, s.scene_number))
                        }}
                        disabled={busy !== null}
                        title="Regenerate image with a fresh seed"
                        className="p-1 text-zinc-600 hover:text-amber-300 disabled:opacity-50">
                        <RefreshCw size={14} />
                      </button>
                    )}
                    {topic.status !== 'rendering' && (
                      <button
                        onClick={() => {
                          if (!confirm(`Delete scene ${s.scene_number}? It will be excluded from the video.`)) return
                          act(`del-scene-${s.scene_number}`, () => topicsApi.deleteScene(topic.id, s.scene_number))
                        }}
                        disabled={busy !== null}
                        title="Delete scene (excluded from render)"
                        className="p-1 text-zinc-600 hover:text-red-400 disabled:opacity-50">
                        <Trash2 size={14} />
                      </button>
                    )}
                  </div>
                  <p className="text-sm text-zinc-200">{s.narration}</p>
                  <ScenePromptPanel
                    prompt={s.prompt}
                    finalPrompt={s.final_prompt}
                    finalNegative={s.final_negative}
                    sceneNumber={s.scene_number}
                  />
                  {s.audio ? (
                    <audio controls src={s.audio.url} className="w-full max-w-sm h-9" />
                  ) : (
                    <p className="text-xs text-zinc-500">no voice clip yet</p>
                  )}
                </div>
              </div>
            ))}
          </div>
        ) : (
          <p className="p-10 text-center text-sm text-zinc-500">
            No scenes yet — they appear once the script stage completes.
          </p>
        )}
      </section>

      {/* Jobs */}
      <section className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)]">
        <header className="px-5 py-3 border-b border-white/10 flex items-center justify-between">
          <h2 className="text-sm font-semibold text-zinc-200">All jobs ({jobs.length})</h2>
          <span className="text-xs text-zinc-500">newest last</span>
        </header>
        {jobs.length === 0 ? (
          <p className="p-10 text-center text-sm text-zinc-500">No jobs queued.</p>
        ) : (
          <div className="overflow-x-auto -mx-4 px-4 sm:mx-0 sm:px-0">
            <table className="w-full text-sm">
              <thead className="bg-white/5 text-xs text-zinc-500 uppercase tracking-wide">
                <tr>
                  <th className="text-left px-4 py-2 font-medium">Stage</th>
                  <th className="text-left px-4 py-2 font-medium">Status</th>
                  <th className="text-right px-4 py-2 font-medium">Tries</th>
                  <th className="text-right px-4 py-2 font-medium">Duration</th>
                  <th className="text-left px-4 py-2 font-medium">Error</th>
                  <th className="px-4 py-2" />
                </tr>
              </thead>
              <tbody className="divide-y divide-white/10">
                {jobs.map(j => {
                  const cancellable = ['waiting', 'active'].includes(j.status) && !j.cancel_requested
                  return (
                    <tr key={j.id} className="hover:bg-white/5">
                      <td className="px-4 py-2.5 font-medium">{JOB_LABEL[j.job_type] ?? j.job_type}</td>
                      <td className="px-4 py-2.5">
                        <span className={clsx('px-2 py-0.5 rounded-full text-xs font-medium',
                          j.status === 'completed' ? 'bg-emerald-500/10 text-emerald-300'
                          : j.status === 'failed' ? 'bg-red-500/10 text-red-300'
                          : j.status === 'active' ? 'bg-amber-500/10 text-amber-300'
                          : j.status === 'cancelled' ? 'bg-white/10 text-zinc-400'
                          : 'bg-sky-500/10 text-sky-300')}>
                          {j.status}{j.cancel_requested ? ' · cancelling' : ''}
                        </span>
                        {j.status === 'active' && j.progress_step && (
                          <div className="mt-1 space-y-1">
                            <div className="text-[11px] text-amber-300/90 truncate max-w-[22rem]">
                              {j.progress_step}
                              {j.progress_note ? ` · ${j.progress_note}` : ''}
                            </div>
                            {j.progress_pct !== null && (
                              <div className="h-1 w-40 rounded-full bg-amber-500/15 overflow-hidden">
                                <div className="h-full bg-amber-400 transition-[width] duration-500 ease-out"
                                     style={{ width: `${j.progress_pct}%` }} />
                              </div>
                            )}
                          </div>
                        )}
                      </td>
                      <td className="px-4 py-2.5 text-right tabular-nums text-zinc-500">
                        {j.attempts}/{j.max_attempts}
                      </td>
                      <td className="px-4 py-2.5 text-right tabular-nums text-zinc-500">
                        {j.status === 'active' ? fmtDur(j.running_sec) : fmtDur(j.duration_sec)}
                      </td>
                      <td className="px-4 py-2.5 text-xs text-red-400 max-w-xs truncate">
                        {j.error ?? ''}
                      </td>
                      <td className="px-4 py-2.5 text-right">
                        {cancellable && (
                          <button
                            onClick={() => act(j.id, () => queueApi.cancelJob(j.id))}
                            disabled={busy === j.id}
                            className="inline-flex items-center gap-1 text-xs text-red-400 hover:text-red-300 disabled:opacity-50"
                          >
                            {busy === j.id ? <Loader2 size={12} className="animate-spin" /> : <XCircle size={12} />}
                            Cancel
                          </button>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  )
}

function Stat({ label, value, icon: Icon, tone }: {
  label: string; value: React.ReactNode; icon: React.ElementType
  tone: 'green' | 'slate' | 'blue'
}) {
  const tones = {
    green: 'text-emerald-300 bg-emerald-500/10',
    slate: 'text-zinc-500 bg-white/5',
    blue: 'text-sky-300 bg-sky-500/10',
  }
  return (
    <div className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)] p-4 flex items-start justify-between">
      <div>
        <p className="text-xs font-medium text-zinc-500 uppercase tracking-wide">{label}</p>
        <p className="mt-1 text-xl font-bold text-zinc-100 tabular-nums">{value}</p>
      </div>
      <span className={clsx('p-2 rounded-lg', tones[tone])}><Icon size={16} /></span>
    </div>
  )
}
