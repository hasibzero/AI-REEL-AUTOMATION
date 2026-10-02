import { clsx } from 'clsx'
import { useState } from 'react'
import {
  Activity, AlertTriangle, CheckCircle2, Clock, Cpu, DollarSign,
  Gauge, Layers, ListOrdered, Loader2, RefreshCw, RotateCcw, Server, TrendingUp, XCircle, Zap,
} from 'lucide-react'
import {
  Area, AreaChart, Bar, BarChart, CartesianGrid, ResponsiveContainer,
  Tooltip, XAxis, YAxis,
} from 'recharts'
import { Link } from 'react-router-dom'
import { useDashboard } from '../hooks/useDashboard'
import { useProcesses } from '../hooks/useProcesses'
import { useQuota } from '../hooks/useQuota'
import { queueApi } from '../lib/api'
import type { StageTiming } from '../types'

const STAGE_LABEL: Record<string, string> = {
  script: 'Script',
  generate_images: 'Images',
  generate_tts: 'Voice',
  render_video: 'Render',
}

const JOB_LABEL: Record<string, string> = {
  script: 'Script',
  generate_images: 'Images',
  generate_tts: 'Voice',
  render_video: 'Render',
}

const fmtDur = (s?: number | null) => {
  if (s === null || s === undefined) return '—'
  if (s < 60) return `${Math.round(s)}s`
  const m = Math.floor(s / 60)
  return `${m}m ${Math.round(s % 60)}s`
}

const fmtAge = (s?: number | null) => {
  if (s === null || s === undefined) return '—'
  if (s < 60) return `${Math.round(s)}s ago`
  if (s < 3600) return `${Math.round(s / 60)}m ago`
  return `${(s / 3600).toFixed(1)}h ago`
}

const fmtNum = (n?: number | null) => (n === null || n === undefined ? '—' : n.toLocaleString())

function Card({ title, action, children, className }: {
  title?: string; action?: React.ReactNode; children: React.ReactNode; className?: string
}) {
  return (
    <section className={clsx('bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)]', className)}>
      {title && (
        <header className="flex flex-wrap items-center justify-between gap-3 px-4 sm:px-5 py-3 border-b border-white/10">
          <h2 className="text-sm font-semibold text-zinc-200">{title}</h2>
          {action}
        </header>
      )}
      <div className="p-5">{children}</div>
    </section>
  )
}

function Kpi({ label, value, sub, icon: Icon, tone = 'slate' }: {
  label: string; value: React.ReactNode; sub?: React.ReactNode
  icon: React.ElementType; tone?: 'slate' | 'green' | 'red' | 'amber' | 'blue' | 'violet'
}) {
  const tones = {
    slate: 'text-zinc-300 bg-white/5',
    green: 'text-emerald-300 bg-emerald-500/10',
    red: 'text-red-300 bg-red-500/10',
    amber: 'text-amber-700 bg-amber-50',
    blue: 'text-sky-300 bg-sky-500/10',
    violet: 'text-violet-700 bg-violet-50',
  }
  return (
    <div className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)] p-4">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="text-xs font-medium text-zinc-500 uppercase tracking-wide">{label}</p>
          <p className="mt-1 font-display text-xl font-bold tracking-tight text-zinc-100 tabular-nums truncate">{value}</p>
          {sub && <p className="mt-0.5 text-xs text-zinc-500 truncate">{sub}</p>}
        </div>
        <span className={clsx('p-2 rounded-lg shrink-0', tones[tone])}>
          <Icon size={18} />
        </span>
      </div>
    </div>
  )
}

function Dot({ up }: { up: boolean }) {
  return (
    <span className={clsx('inline-block w-2 h-2 rounded-full', up ? 'bg-emerald-500' : 'bg-red-500')} />
  )
}

export function Dashboard() {
  const { data, health, loading, error, connected, refetch } = useDashboard()
  const { data: procs } = useProcesses(3000)
  const { quota, save: saveQuota, reset: resetQuota } = useQuota()
  const [busy, setBusy] = useState<string | null>(null)
  const [quotaLimit, setQuotaLimit] = useState<string | null>(null)
  const [quotaError, setQuotaError] = useState<string | null>(null)

  const saveQuotaGuarded = async (data: { daily_limit?: number; enabled?: boolean; kilo_enabled?: boolean; groq_enabled?: boolean }) => {
    setQuotaError(null)
    try {
      await saveQuota(data)
    } catch (e: any) {
      setQuotaError(e?.response?.data?.detail ?? 'Could not save — is the API up to date?')
    }
  }

  const cancelJob = async (jobId: string) => {
    setBusy(jobId)
    try {
      await queueApi.cancelJob(jobId)
      await refetch()
    } catch {
      /* surfaced by the next refresh */
    } finally {
      setBusy(null)
    }
  }

  if (loading) {
    return <div className="p-16 text-center text-zinc-500">Loading dashboard…</div>
  }
  if (error || !data) {
    return (
      <div className="p-16 text-center">
        <p className="text-red-400 font-medium">{error ?? 'No data'}</p>
        <button onClick={refetch} className="mt-3 px-4 py-2 bg-black text-white rounded-lg">
          Retry
        </button>
      </div>
    )
  }

  const { overview, funnel, stage_timings, failures, niches, throughput, queue, activity, workers } = data
  const runningJobs = queue.active.filter(j => !j.orphaned)
  const orphanedJobs = queue.active.filter(j => j.orphaned)
  const services = health?.services ?? []
  const workerOnline = health?.worker_online ?? false
  const slowStage = stage_timings.length ? stage_timings.reduce((a, b) => (a.avg > b.avg ? a : b)) : null
  const funnelMax = Math.max(1, ...funnel.map(f => f.topics))
  const orphanCount = overview.queue.orphaned ?? orphanedJobs.length
  const hasAlerts = orphanCount > 0 || !workerOnline || overview.queue.failed > 0

  const reclaim = async () => {
    setBusy('reclaim')
    try {
      await queueApi.reclaim()
      await refetch()
    } catch {
      /* surfaced on next refresh */
    } finally {
      setBusy(null)
    }
  }

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="font-display text-xl font-bold tracking-tight text-zinc-100">Pipeline Control</h1>
          <p className="text-sm text-zinc-500">Live throughput, cost and failure analysis</p>
        </div>
        <div className="flex items-center gap-2">
          <span className={clsx(
            'inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium border',
            connected ? 'bg-emerald-500/10 text-emerald-300 border-green-200'
                    : 'bg-white/5 text-zinc-400 border-white/10',
          )}>
            <span className={clsx('w-1.5 h-1.5 rounded-full', connected ? 'bg-emerald-500 animate-pulse' : 'bg-gray-400')} />
            {connected ? 'Live' : 'Polling'}
          </span>
          <button
            onClick={refetch}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm border border-white/15 rounded-lg hover:bg-white/5"
          >
            <RefreshCw size={15} /> Refresh
          </button>
        </div>
      </div>

      {/* Alerts */}
      {hasAlerts && (
        <div className="space-y-2">
          {orphanCount > 0 && (
            <Alert tone="amber">
              {orphanCount} job(s) marked <b>active</b> but no live worker owns them — the worker died
              mid-job. Requeue them with the button in Live queue, or wait for the worker's
              automatic sweep.
            </Alert>
          )}
          {!workerOnline && (
            <Alert tone="red">
              No worker heartbeat in the last 60s — the pipeline is idle. Start it with{' '}
              <code className="px-1 bg-red-100 rounded">venv\Scripts\python.exe -m src.queue.worker worker-1</code>.
            </Alert>
          )}
          {overview.queue.failed > 0 && (
            <Alert tone="amber">
              {overview.queue.failed} job(s) failed. See the failure breakdown below for the top causes.
            </Alert>
          )}
        </div>
      )}

      {/* Dependency health */}
      <Card>
        <div className="flex flex-wrap items-center gap-x-8 gap-y-3">
          <div className="flex items-center gap-2">
            <Server size={16} className="text-zinc-500" />
            <span className="text-sm font-medium text-zinc-300">Dependencies</span>
          </div>
          {services.map(s => (
            <div key={s.name} className="flex items-center gap-2">
              <Dot up={s.up} />
              <span className="text-sm text-zinc-300 capitalize">{s.name}</span>
              <span className="text-xs text-zinc-500">{s.up ? s.status : s.error}</span>
            </div>
          ))}
          <div className="flex items-center gap-2">
            <Cpu size={16} className="text-zinc-500" />
            <Dot up={workerOnline} />
            <span className="text-sm text-zinc-300">Worker</span>
            <span className="text-xs text-zinc-500">
              {workers.filter(w => w.online).length}/{workers.length || 0} online
            </span>
          </div>
          <div className="ml-auto flex flex-wrap gap-2">
            {workers.filter(w => w.online).map(w => (
              <span key={w.worker_id} className="text-xs bg-white/5 text-zinc-300 px-2 py-1 rounded">
                {w.worker_id}
                {w.current_job ? ` → ${w.current_job}` : ' → idle'}
              </span>
            ))}
          </div>
        </div>
      </Card>

      {/* Gemini quota guard */}
      {quota && (
        <Card title="LLM quota" action={
          <span className="text-xs text-zinc-500">
            gemini {quota.gemini_requests}/{quota.daily_limit} today · kilo {quota.kilo.requests} req
            {quota.groq ? ` · groq ${quota.groq.requests} req` : ''} · fallback: {quota.fallback}
          </span>
        }>
          <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
            <div className="flex items-center gap-2">
              <Dot up={quota.gemini_enabled} />
              <span className="text-sm text-zinc-300">
                {quota.gemini_enabled ? 'Gemini active' : 'Ollama fallback active'}
              </span>
              {!quota.gemini_enabled && quota.disabled_reason && (
                <span className="text-xs text-zinc-500">({quota.disabled_reason})</span>
              )}
            </div>
            <div className="flex items-center gap-2">
              <Dot up={quota.kilo.enabled} />
              <span className="text-sm text-zinc-300">
                Kilo {quota.kilo.enabled ? 'active' : 'off'}
              </span>
              <span className="text-xs text-zinc-500 tabular-nums">
                {quota.kilo.requests} req · {quota.kilo.tokens.toLocaleString()} tokens
              </span>
              {!quota.kilo.enabled && quota.kilo.disabled_reason && (
                <span className="text-xs text-zinc-500">({quota.kilo.disabled_reason})</span>
              )}
            </div>
            {quota.groq && (
              <div className="flex items-center gap-2">
                <Dot up={quota.groq.enabled} />
                <span className="text-sm text-zinc-300">
                  Groq {quota.groq.enabled ? 'active' : 'off'}
                </span>
                <span className="text-xs text-zinc-500 tabular-nums">
                  {quota.groq.requests} req · {quota.groq.tokens.toLocaleString()} tokens
                </span>
                {!quota.groq.enabled && quota.groq.disabled_reason && (
                  <span className="text-xs text-zinc-500">({quota.groq.disabled_reason})</span>
                )}
              </div>
            )}
            {quota.ollama && (
              <div className="flex items-center gap-2" title={quota.ollama.reachable
                ? `Models: ${(quota.ollama.models || []).join(', ') || 'none pulled'}`
                : (quota.ollama.error || 'not reachable')}>
                <Dot up={quota.ollama.reachable} />
                <span className="text-sm text-zinc-300">
                  Ollama {quota.ollama.reachable ? 'up' : 'down'}
                </span>
                {quota.ollama.reachable && (
                  <span className="text-xs text-zinc-500 tabular-nums">
                    {(quota.ollama.models || []).length} model(s)
                  </span>
                )}
              </div>
            )}
            <div className="h-1.5 w-40 bg-white/5 rounded-full overflow-hidden">
              <div className={clsx('h-full rounded-full transition-all',
                    quota.gemini_requests >= quota.daily_limit ? 'bg-red-500' : 'bg-violet-500')}
                   style={{ width: `${Math.min(100, (quota.gemini_requests / Math.max(1, quota.daily_limit)) * 100)}%` }} />
            </div>
            <span className="text-xs text-zinc-500 tabular-nums">{quota.gemini_tokens.toLocaleString()} tokens</span>
            <div className="ml-auto flex flex-wrap items-center gap-2">
              <label className="text-xs text-zinc-500 flex items-center gap-1.5">
                Limit
                <input
                  type="number" min={1} max={10000}
                  value={quotaLimit ?? quota.daily_limit}
                  onChange={e => setQuotaLimit(e.target.value)}
                  onBlur={async () => {
                    if (quotaLimit === null) return
                    const v = Number(quotaLimit)
                    setQuotaLimit(null)
                    if (Number.isFinite(v) && v >= 1 && v <= 10000 && v !== quota.daily_limit) {
                      await saveQuotaGuarded({ daily_limit: v })
                    }
                  }}
                  onKeyDown={e => { if (e.key === 'Enter') (e.target as HTMLInputElement).blur() }}
                  className="w-16 px-1.5 py-1 text-xs border border-white/15 rounded-lg tabular-nums"
                />
                /day
              </label>
              <button
                onClick={() => saveQuotaGuarded({ enabled: !quota.gemini_enabled })}
                className="px-2.5 py-1 text-xs border border-white/15 rounded-lg hover:bg-white/5">
                {quota.gemini_enabled ? 'Force fallback' : 'Re-enable'}
              </button>
              <button
                onClick={() => saveQuotaGuarded({ kilo_enabled: !quota.kilo.enabled })}
                className="px-2.5 py-1 text-xs border border-white/15 rounded-lg hover:bg-white/5">
                {quota.kilo.enabled ? 'Kilo off' : 'Kilo on'}
              </button>
              {quota.groq && (
                <button
                  onClick={() => saveQuotaGuarded({ groq_enabled: !quota.groq!.enabled })}
                  className="px-2.5 py-1 text-xs border border-white/15 rounded-lg hover:bg-white/5">
                  {quota.groq.enabled ? 'Groq off' : 'Groq on'}
                </button>
              )}
              <button
                onClick={async () => {
                  setQuotaError(null)
                  try {
                    await resetQuota()
                  } catch {
                    setQuotaError('Could not reset — is the API up to date?')
                  }
                }}
                className="px-2.5 py-1 text-xs border border-white/15 rounded-lg hover:bg-white/5">
                Reset
              </button>
            </div>
          </div>
          {quotaError && (
            <p className="mt-2 text-xs text-red-400">{quotaError}</p>
          )}
        </Card>
      )}

      {/* Runtime processes */}
      {procs?.available && (        <Card title="Runtime processes" action={
          <span className="text-xs text-zinc-500">
            cpu {procs.system.cpu_percent}% · ram {procs.system.ram_percent}%
            ({procs.system.ram_used_gb}/{procs.system.ram_total_gb} GB)
            {(procs.system.gpu ?? []).map(g => (
              <span key={g.index} className="ml-2 inline-flex items-center gap-1">
                <Zap size={12} className="text-zinc-500" />
                {g.name.replace('NVIDIA GeForce ', '')} {g.util_percent}% ·{' '}
                {(g.mem_used_mb / 1024).toFixed(1)}/{(g.mem_total_mb / 1024).toFixed(1)} GB · {g.temp_c}°C
              </span>
            ))}
          </span>
        }>
          {procs.system.ram_percent >= 90 && (
            <p className="mb-3 text-xs text-red-300 bg-red-500/10 border border-red-100 rounded px-2.5 py-1.5">
              Memory is at {procs.system.ram_percent}%. Rendering is the usual cause — close ComfyUI
              or wait for the queue to drain.
            </p>
          )}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
            {procs.processes.map(p => (
              <div key={p.service} className="rounded-lg border border-white/10 px-3 py-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-medium text-zinc-200 truncate">{p.label}</span>
                  <span className="text-[10px] text-zinc-500 font-mono shrink-0">pid {p.pid}</span>
                </div>
                <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-zinc-500 tabular-nums">
                  <span>cpu {p.cpu_percent}%</span>
                  <span>mem {p.memory_mb} MB</span>
                  <span>up {fmtDur(p.uptime_sec)}</span>
                </div>
                <div className="mt-1.5 h-1 bg-white/5 rounded-full overflow-hidden">
                  <div className="h-full bg-sky-500 rounded-full transition-all"
                       style={{ width: `${Math.min(100, p.memory_mb / 20)}%` }} />
                </div>
              </div>
            ))}
          </div>
        </Card>
      )}

      {/* KPIs */}
      <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3">
        <Kpi label="Topics" value={fmtNum(overview.topics.total)}
            sub={`${overview.topics.pending} pending`} icon={Layers} tone="blue" />
        <Kpi label="Completed" value={fmtNum(overview.topics.done)} icon={CheckCircle2} tone="green" />
        <Kpi label="In flight" value={fmtNum(overview.topics.in_flight)} icon={Zap} tone="amber" />
        <Kpi label="Success rate"
            value={overview.success_rate === null ? '—' : `${overview.success_rate}%`}
            sub={`${overview.topics.failed} failed`} icon={TrendingUp}
            tone={overview.success_rate !== null && overview.success_rate < 80 ? 'red' : 'green'} />
        <Kpi label="Avg duration" value={fmtDur(overview.duration.avg)}
            sub={`p95 ${fmtDur(overview.duration.p95)}`} icon={Clock} />
        <Kpi label="Est. LLM cost" value={`$${overview.cost.usd.toFixed(4)}`}
            sub={`${fmtNum(overview.cost.tokens)} tokens`} icon={DollarSign} tone="violet" />
      </div>

      {/* Queue strip */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        <Kpi label="Queue waiting" value={fmtNum(overview.queue.waiting)} icon={ListOrdered} tone="blue" />
        <Kpi label="Queue active" value={fmtNum(overview.queue.active)} icon={Gauge} tone="amber" />
        <Kpi label="Stuck jobs" value={fmtNum(overview.queue.stuck)} icon={AlertTriangle}
            tone={overview.queue.stuck > 0 ? 'red' : 'slate'} />
        <Kpi label="Orphaned" value={fmtNum(orphanCount)} icon={AlertTriangle}
            tone={orphanCount > 0 ? 'red' : 'slate'}
            sub={orphanCount > 0 ? 'no live worker' : undefined} />
        <Kpi label="Failed jobs" value={fmtNum(overview.queue.failed)} icon={XCircle}
            tone={overview.queue.failed > 0 ? 'red' : 'slate'} />
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-5">
        {/* Funnel */}
        <Card title="Pipeline funnel" action={
          <span className="text-xs text-zinc-500">topics reaching each stage</span>
        }>
          <div className="space-y-3">
            {funnel.map(f => {
              const pct = (f.topics / funnelMax) * 100
              const dropped = funnelMax - f.topics
              return (
                <div key={f.stage}>
<div className="flex justify-between gap-2 text-xs mb-1">
                  <span className="font-medium text-zinc-300 truncate">{f.label}</span>
                  <span className="text-zinc-500 tabular-nums shrink-0">
                      {f.topics} topic{f.topics === 1 ? '' : 's'}
                      {dropped > 0 && <span className="text-red-500"> (−{dropped})</span>}
                    </span>
                  </div>
                  <div className="h-2.5 bg-white/5 rounded-full overflow-hidden">
                    <div
                      className="h-full bg-gradient-to-r from-amber-400 to-violet-500 rounded-full transition-all"
                      style={{ width: `${pct}%` }}
                    />
                  </div>
                </div>
              )
            })}
          </div>
          {slowStage && (
            <p className="mt-4 text-xs text-zinc-500 border-t border-white/10 pt-3">
              Bottleneck: <b className="text-zinc-300">{STAGE_LABEL[slowStage.stage] ?? slowStage.stage}</b>{' '}
              averages {fmtDur(slowStage.avg)} per job over {slowStage.count} run(s).
            </p>
          )}
        </Card>

        {/* Throughput */}
        <Card title="Throughput" action={<span className="text-xs text-zinc-500">last 14 days</span>}>
          {throughput.length === 0 ? (
            <p className="text-sm text-zinc-500 py-8 text-center">No activity yet</p>
          ) : (
            <div className="h-52">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={throughput}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#27272a" />
                  <XAxis dataKey="date" tick={{ fontSize: 10 }} tickFormatter={d => d.slice(5)} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 10 }} width={24} />
                  <Tooltip />
                  <Area type="monotone" dataKey="created" name="Created" stroke="#38bdf8" fill="#38bdf8" fillOpacity={0.15} />
                  <Area type="monotone" dataKey="completed" name="Completed" stroke="#34d399" fill="#34d399" fillOpacity={0.15} />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          )}
        </Card>

        {/* Stage timings */}
        <Card title="Stage duration" action={<span className="text-xs text-zinc-500">avg seconds</span>}>
          {stage_timings.length === 0 ? (
            <p className="text-sm text-zinc-500 py-8 text-center">No completed stages yet</p>
          ) : (
            <>
              <div className="h-52">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart
                    data={stage_timings.map((s: StageTiming) => ({
                      name: STAGE_LABEL[s.stage] ?? s.stage,
                      avg: s.avg,
                      p95: s.p95 ?? 0,
                    }))}
                    layout="vertical"
                    margin={{ left: 8, right: 16 }}
                  >
                    <CartesianGrid strokeDasharray="3 3" stroke="#27272a" />
                    <XAxis type="number" tick={{ fontSize: 10 }} />
                    <YAxis type="category" dataKey="name" tick={{ fontSize: 11 }} width={58} />
                    <Tooltip />
                    <Bar dataKey="avg" name="Avg" fill="#a78bfa" radius={[0, 4, 4, 0]} />
                    <Bar dataKey="p95" name="p95" fill="#52525b" radius={[0, 4, 4, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
              <div className="mt-3 text-xs text-zinc-500 space-y-1">
                {stage_timings.map(s => (
<div key={s.stage} className="flex justify-between gap-2">
                   <span className="truncate">{STAGE_LABEL[s.stage] ?? s.stage} median</span>
                   <span className="tabular-nums shrink-0">{fmtDur(s.median)} · n={s.count}</span>
                  </div>
                ))}
              </div>
            </>
          )}
        </Card>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-2 gap-5">
        {/* Live queue */}
        <Card title="Live queue" action={
          <span className="text-xs text-zinc-500">
            {runningJobs.length} running · {orphanedJobs.length} orphaned · {queue.waiting.length} waiting
          </span>
        }>
          {queue.active.length === 0 && queue.waiting.length === 0 ? (
            <p className="text-sm text-zinc-500 py-8 text-center">Queue is empty</p>
          ) : (
            <div className="space-y-4 max-h-80 overflow-y-auto">
              {orphanedJobs.length > 0 && (
                <div className="rounded-lg border border-amber-200 bg-amber-50 p-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2 mb-1.5">
                    <p className="text-xs font-semibold text-amber-800">
                      Orphaned — no live worker is running these
                    </p>
                    <button
                      onClick={reclaim}
                      disabled={busy === 'reclaim'}
                      className="inline-flex items-center gap-1 text-xs px-2 py-0.5 rounded bg-amber-600 text-white hover:bg-amber-700 disabled:opacity-50"
                    >
                      {busy === 'reclaim' ? <Loader2 size={11} className="animate-spin" /> : <RotateCcw size={11} />}
                      Requeue
                    </button>
                  </div>
                  <ul className="space-y-1">
                    {orphanedJobs.map(j => (
                      <li key={j.id} className="flex items-center gap-2 text-sm px-2 py-1 rounded bg-white/70">
                        <span className="font-medium text-zinc-300 w-16 shrink-0">
                          {JOB_LABEL[j.job_type] ?? j.job_type}
                        </span>
                        <Link to={`/topics/${j.topic_id}`}
                              className="text-zinc-500 font-mono text-xs truncate flex-1 hover:text-amber-300">
                          {j.topic_id.slice(0, 8)}
                        </Link>
                        <span className="text-xs text-amber-700 shrink-0 tabular-nums">
                          {fmtDur(j.age_sec)}
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              <QueueTable title="Running" rows={runningJobs} onCancel={cancelJob} busy={busy} />
              <QueueTable title="Waiting" rows={queue.waiting} onCancel={cancelJob} busy={busy} />
            </div>
          )}
        </Card>

        {/* Failures */}
        <Card title="Failure breakdown" action={
          <span className="text-xs text-zinc-500">grouped by cause</span>
        }>
          {failures.length === 0 ? (
            <p className="text-sm text-emerald-400 py-8 text-center">No failures recorded</p>
          ) : (
            <div className="space-y-2 max-h-80 overflow-y-auto">
              {failures.map((f, i) => (
                <div key={i} className="flex items-start gap-3 p-2.5 rounded-lg bg-red-500/10 border border-red-500/30">
                  <span className="shrink-0 text-xs font-semibold text-red-300 bg-white/10 rounded px-1.5 py-0.5">
                    ×{f.count}
                  </span>
                  <div className="min-w-0">
                    <p className="text-xs font-medium text-red-900">
                      {STAGE_LABEL[f.stage] ?? f.stage}
                    </p>
                    <p className="text-xs text-red-300 font-mono break-words">{f.error}</p>
                  </div>
                </div>
              ))}
            </div>
          )}
        </Card>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-2 gap-5">
        {/* Niches */}
        <Card title="Performance by niche">
          {niches.length === 0 ? (
            <p className="text-sm text-zinc-500 py-8 text-center">No topics yet</p>
          ) : (
            <div className="overflow-x-auto -mx-4 px-4 sm:mx-0 sm:px-0">
              <table className="w-full text-sm min-w-[420px]">
                <thead>
                  <tr className="text-xs text-zinc-500 uppercase tracking-wide border-b border-white/10">
                    <th className="text-left py-2 font-medium">Niche</th>
                    <th className="text-right py-2 font-medium">Total</th>
                    <th className="text-right py-2 font-medium">Done</th>
                    <th className="text-right py-2 font-medium">Failed</th>
                    <th className="text-right py-2 font-medium">Avg time</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/10">
                  {niches.map(n => (
                    <tr key={n.niche}>
                      <td className="py-2 font-medium capitalize">{n.niche}</td>
                      <td className="py-2 text-right tabular-nums">{n.total}</td>
                      <td className="py-2 text-right tabular-nums text-emerald-400">{n.done}</td>
                      <td className="py-2 text-right tabular-nums text-red-400">{n.failed}</td>
                      <td className="py-2 text-right tabular-nums text-zinc-400">{fmtDur(n.avg_duration)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>

        {/* Activity */}
        <Card title="Recent activity" action={<Activity size={14} className="text-zinc-500" />}>
          {activity.length === 0 ? (
            <p className="text-sm text-zinc-500 py-8 text-center">Nothing yet</p>
          ) : (
            <ul className="space-y-1.5 max-h-80 overflow-y-auto">
              {activity.map((a, i) => (
                <li key={i} className="flex items-center gap-3 text-sm">
                  <Dot up={a.status === 'completed'} />
                  <span className="font-medium text-zinc-300 w-16 shrink-0">
                    {JOB_LABEL[a.job_type] ?? a.job_type}
                  </span>
                  <span className="text-zinc-500 font-mono text-xs truncate flex-1">
                    {a.topic_id.slice(0, 8)}
                  </span>
                  {a.attempts > 1 && (
                    <span className="text-xs text-amber-600 shrink-0">{a.attempts} tries</span>
                  )}
                  <span className="text-xs text-zinc-500 shrink-0">{fmtAge(a.ts ? Math.floor(Date.now() / 1000) - a.ts : null)}</span>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </div>
  )
}

function Alert({ tone, children }: { tone: 'red' | 'amber'; children: React.ReactNode }) {
  const styles = tone === 'red'
    ? 'bg-red-500/10 border-red-500/30 text-red-800'
    : 'bg-amber-50 border-amber-200 text-amber-800'
  return (
    <div className={clsx('flex items-start gap-2.5 px-4 py-2.5 rounded-lg border text-sm', styles)}>
      <AlertTriangle size={16} className="shrink-0 mt-0.5" />
      <div>{children}</div>
    </div>
  )
}

function QueueTable({ title, rows, onCancel, busy }: {
  title: string
  rows: Array<{ id: string; job_type: string; topic_id: string; attempts: number; age_sec: number | null }>
  onCancel: (id: string) => void
  busy: string | null
}) {
  if (rows.length === 0) return null
  return (
    <div>
      <p className="text-xs font-semibold text-zinc-500 uppercase tracking-wide mb-1.5">{title}</p>
      <ul className="space-y-1">
        {rows.map(r => (
          <li key={r.id} className="flex items-center gap-2 text-sm px-2 py-1.5 rounded bg-white/5">
            <span className="font-medium text-zinc-300 w-16 shrink-0">
              {JOB_LABEL[r.job_type] ?? r.job_type}
            </span>
            <Link to={`/topics/${r.topic_id}`} className="text-zinc-500 font-mono text-xs truncate flex-1 hover:text-amber-300">
              {r.topic_id.slice(0, 8)}
            </Link>
            {r.attempts > 1 && (
              <span className="text-xs text-amber-600 shrink-0">{r.attempts}×</span>
            )}
            <span className="text-xs text-zinc-500 shrink-0 tabular-nums">{fmtDur(r.age_sec)}</span>
            <button
              onClick={() => onCancel(r.id)}
              disabled={busy === r.id}
              title="Cancel job"
              className="shrink-0 text-zinc-500 hover:text-red-400 disabled:opacity-50"
            >
              {busy === r.id
                ? <Loader2 size={14} className="animate-spin" />
                : <XCircle size={14} />}
            </button>
          </li>
        ))}
      </ul>
    </div>
  )
}
