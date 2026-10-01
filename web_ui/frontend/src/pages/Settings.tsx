import { useState, useEffect } from 'react'
import { clsx } from 'clsx'
import { healthApi, schedulesApi, systemApi } from '../lib/api'
import { RefreshCw, Shield, Database, Music, Code2, CalendarClock, Plus, Trash2, Power, RotateCcw, Play } from 'lucide-react'
import type { Schedule } from '../types'
import { NICHES as niches, nicheLabel } from '../types'

interface ProcState {
  name: string
  status: string
  uptime_ms: number
  restarts: number
  cpu: number | null
  memory_mb: number | null
}

export function Settings() {
  const [envVars, setEnvVars] = useState<Record<string, string>>({})
  const [health, setHealth] = useState<any>(null)
  const [procs, setProcs] = useState<ProcState[]>([])
  const [pm2Managed, setPm2Managed] = useState(true)
  const [sysBusy, setSysBusy] = useState<string | null>(null)
  const [sysMsg, setSysMsg] = useState<string | null>(null)
  const [schedules, setSchedules] = useState<Schedule[]>([])
  const [schedBusy, setSchedBusy] = useState(false)
  const [newSched, setNewSched] = useState({ niche: 'science', run_at: '09:00', videos_per_day: 1 })

  useEffect(() => {
    loadEnvVars()
    checkHealth()
    loadSchedules()
    loadProcs()
  }, [])

  const loadEnvVars = () => {
    // In a real app, this would come from the backend
    // For now, show common env vars that would be configured
    const vars = {
      GEMINI_API_KEY: import.meta.env.VITE_GEMINI_API_KEY || '',
      N8N_PASSWORD: import.meta.env.VITE_N8N_PASSWORD || '',
      COMFYUI_URL: import.meta.env.VITE_COMFYUI_URL || 'http://localhost:8188',
      OLLAMA_URL: import.meta.env.VITE_OLLAMA_URL || 'http://localhost:11434',
      KOKORO_MODEL_PATH: import.meta.env.VITE_KOKORO_MODEL_PATH || '/models/kokoro-v0_19.onnx',
      OUTPUT_DIR: import.meta.env.VITE_OUTPUT_DIR || '/data/output',
      DB_PATH: import.meta.env.VITE_DB_PATH || '/data/topics.db',
      DEFAULT_NICHE: import.meta.env.VITE_DEFAULT_NICHE || 'science',
      CALLBACK_SECRET: import.meta.env.VITE_CALLBACK_SECRET || '',
      REDIS_URL: import.meta.env.VITE_REDIS_URL || 'redis://redis:6379',
      WORKER_CONCURRENCY: import.meta.env.VITE_WORKER_CONCURRENCY || '1',
      LOG_LEVEL: import.meta.env.VITE_LOG_LEVEL || 'INFO',
    }
    setEnvVars(vars)
  }

  const checkHealth = async () => {
    try {
      const response = await healthApi.check()
      setHealth(response.data)
    } catch (err) {
      setHealth({ status: 'unhealthy', error: 'Failed to connect' })
    }
  }

  const loadProcs = async () => {
    try {
      const r = await systemApi.processes()
      setPm2Managed(r.data.managed)
      setProcs(r.data.processes)
    } catch {
      setPm2Managed(false)
      setProcs([])
    }
  }

  const sysAction = async (action: 'start' | 'stop' | 'restart') => {
    if (action !== 'start' && !confirm(
      action === 'stop'
        ? 'Shut down ALL AI Reel services? The web UI will go offline until you start them again.'
        : 'Restart ALL AI Reel services? In-flight jobs keep their queue slots and resume.')) return
    setSysBusy(action)
    setSysMsg(null)
    try {
      await systemApi.action(action)
      setSysMsg(action === 'stop' ? 'Shutdown requested — services are stopping.' : `Services ${action}ed. Refreshing…`)
    } catch {
      // Stopping kills this API too, so a failed response is expected:
      // verify by reloading the process list.
      setSysMsg(action === 'stop'
        ? 'Shutdown requested. If this page stops responding, the API went down with the rest.'
        : 'Action sent — check the list below.')
    } finally {
      setTimeout(loadProcs, action === 'stop' ? 4000 : 8000)
      setSysBusy(null)
    }
  }

  const loadSchedules = async () => {
    try {
      const r = await schedulesApi.list()
      setSchedules(r.data.schedules)
    } catch { /* section stays empty */ }
  }

  const addSchedule = async () => {
    setSchedBusy(true)
    try {
      await schedulesApi.create(newSched)
      await loadSchedules()
    } finally {
      setSchedBusy(false)
    }
  }

  const toggleSchedule = async (s: Schedule) => {
    await schedulesApi.update(s.id, { active: !s.active })
    await loadSchedules()
  }

  const removeSchedule = async (id: string) => {
    if (!confirm('Delete this schedule?')) return
    await schedulesApi.remove(id)
    await loadSchedules()
  }

  const maskValue = (value: string) => {
    if (!value) return ''
    if (value.length <= 8) return '••••••••'
    return value.slice(0, 4) + '••••••••' + value.slice(-4)
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-display font-display text-xl font-bold tracking-tight tracking-tight text-zinc-100">Settings</h1>
        <p className="text-zinc-500 mt-1">Configure your pipeline</p>
      </div>

      {/* System Health */}
      <div className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)] p-6">
        <div className="flex items-center justify-between mb-4">
          <h2 className="font-display text-base font-semibold">System Health</h2>
          <button onClick={checkHealth} className="px-3 py-1 text-sm border border-white/15 rounded-lg hover:bg-white/5">
            <RefreshCw size={16} className="mr-1" /> Refresh
          </button>
        </div>
        <div className="flex items-center gap-4">
          <div className={clsx('w-3 h-3 rounded-full', health?.status === 'healthy' ? 'bg-emerald-500' : 'bg-red-500')} />
          <span className="font-medium">{health?.status === 'healthy' ? 'Healthy' : 'Unhealthy'}</span>
          {health?.timestamp && <span className="text-sm text-zinc-500">Last checked: {new Date(health.timestamp).toLocaleTimeString()}</span>}
        </div>
      </div>

      {/* Services */}
      <div className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)] p-6">
        <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
          <h2 className="font-display text-base font-semibold">Services</h2>
          <div className="flex items-center gap-2">
            <button onClick={() => loadProcs()}
                    className="px-3 py-1 text-sm border border-white/15 rounded-lg hover:bg-white/5 inline-flex items-center gap-1">
              <RefreshCw size={14} /> Refresh
            </button>
            <button onClick={() => sysAction('restart')} disabled={sysBusy !== null}
                    className="px-3 py-1 text-sm border border-white/15 rounded-lg hover:bg-white/5 disabled:opacity-50 inline-flex items-center gap-1">
              <RotateCcw size={14} /> Restart all
            </button>
            <button onClick={() => sysAction('start')} disabled={sysBusy !== null}
                    className="px-3 py-1 text-sm border border-white/15 rounded-lg hover:bg-white/5 disabled:opacity-50 inline-flex items-center gap-1">
              <Play size={14} /> Start all
            </button>
            <button onClick={() => sysAction('stop')} disabled={sysBusy !== null}
                    className="px-3 py-1 text-sm border border-red-500/30 text-red-300 rounded-lg hover:bg-red-500/10 disabled:opacity-50 inline-flex items-center gap-1">
              <Power size={14} /> Shut down
            </button>
          </div>
        </div>
        {sysMsg && <p className="text-sm text-zinc-400 mb-3">{sysMsg}</p>}
        {!pm2Managed ? (
          <p className="text-sm text-zinc-500">
            Services are not PM2-managed (or PM2 is unreachable). Use <code className="bg-white/5 px-1 rounded">ai-reel.ps1</code> in a terminal instead.
          </p>
        ) : procs.length === 0 ? (
          <p className="text-sm text-zinc-500">No services registered.</p>
        ) : (
          <div className="divide-y divide-white/10">
            {procs.map(p => (
              <div key={p.name} className="flex items-center gap-3 py-2 text-sm">
                <span className={clsx('w-2.5 h-2.5 rounded-full',
                  p.status === 'online' ? 'bg-emerald-500' : p.status === 'stopped' ? 'bg-gray-300' : 'bg-red-500')} />
                <span className="font-medium w-24">{p.name}</span>
                <span className="text-zinc-500 capitalize">{p.status}</span>
                <span className="text-zinc-500 text-xs tabular-nums">
                  {p.cpu !== null && p.cpu !== undefined ? `${p.cpu}% cpu · ` : ''}{p.memory_mb ?? '?'} MB · {p.restarts} restarts
                </span>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Environment Variables */}
      <div className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)]">
        <div className="px-6 py-4 border-b border-white/10 flex items-center justify-between">
          <h2 className="font-display text-base font-semibold">Environment Variables</h2>
          <span className="text-sm text-zinc-500">Configure in .env file</span>
        </div>
        <div className="p-6">
          <div className="space-y-4 max-h-96 overflow-y-auto">
            {Object.entries(envVars).map(([key, value]) => (
              <div key={key} className="flex items-center justify-between py-2 border-b border-white/10 last:border-0">
                <div>
                  <p className="font-mono text-sm text-zinc-300">{key}</p>
                  <p className="text-xs text-zinc-500">Configure in .env file on the server</p>
                </div>
                <span className="font-mono text-sm text-zinc-500 bg-white/5 px-2 py-1 rounded">{maskValue(value)}</span>
              </div>
            ))}
          </div>
          <p className="text-sm text-zinc-500 mt-4">
            Environment variables are configured in the <code className="bg-white/5 px-1 py-0.5 rounded">.env</code> file on the server. 
            Changes require a container restart.
          </p>
        </div>
      </div>

      {/* Autopilot schedules */}
      <div className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)]">
        <div className="px-6 py-4 border-b border-white/10">
          <h2 className="font-display text-base font-semibold flex items-center gap-2">
            <CalendarClock size={18} /> Autopilot schedules
          </h2>
          <p className="text-sm text-zinc-500 mt-1">
            Daily quotas per niche. At the scheduled time the API pulls that many fresh ideas
            from the inbox and queues them as topics.
          </p>
        </div>
        <div className="p-6 space-y-3">
          {schedules.map(s => (
            <div key={s.id} className="flex flex-wrap items-center gap-3 py-2 border-b border-white/10 last:border-0">
              <span className={clsx('w-2.5 h-2.5 rounded-full', s.active ? 'bg-emerald-500' : 'bg-gray-300')} />
              <span className="font-medium capitalize text-sm">{s.niche}</span>
              <span className="text-sm text-zinc-500">{s.videos_per_day}/day at {s.run_at}</span>
              <span className="text-xs text-zinc-500">{s.platforms.join(', ')}</span>
              {s.last_run_date && <span className="text-xs text-zinc-500">last run {s.last_run_date}</span>}
              <span className="flex-1" />
              <button onClick={() => toggleSchedule(s)}
                      className="px-2.5 py-1 text-xs border border-white/15 rounded-lg hover:bg-white/5">
                {s.active ? 'Pause' : 'Resume'}
              </button>
              <button onClick={() => removeSchedule(s.id)} className="p-1 text-zinc-500 hover:text-red-400">
                <Trash2 size={15} />
              </button>
            </div>
          ))}
          {schedules.length === 0 && (
            <p className="text-sm text-zinc-500">No schedules yet. Add one below.</p>
          )}
          <div className="flex flex-wrap items-end gap-2 pt-2">
            <label className="block">
              <span className="text-xs font-medium text-zinc-400">Niche</span>
              <select value={newSched.niche} onChange={e => setNewSched({ ...newSched, niche: e.target.value })}
                      className="mt-1 px-2.5 py-1.5 text-sm border border-white/15 rounded-lg">
                {niches.map(n => <option key={n} value={n}>{nicheLabel(n)}</option>)}
              </select>
            </label>
            <label className="block">
              <span className="text-xs font-medium text-zinc-400">Time</span>
              <input type="time" value={newSched.run_at}
                     onChange={e => setNewSched({ ...newSched, run_at: e.target.value })}
                     className="mt-1 px-2.5 py-1.5 text-sm border border-white/15 rounded-lg" />
            </label>
            <label className="block">
              <span className="text-xs font-medium text-zinc-400">Videos/day</span>
              <input type="number" min={1} max={10} value={newSched.videos_per_day}
                     onChange={e => setNewSched({ ...newSched, videos_per_day: Number(e.target.value) || 1 })}
                     className="mt-1 w-20 px-2.5 py-1.5 text-sm border border-white/15 rounded-lg" />
            </label>
            <button onClick={addSchedule} disabled={schedBusy}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm bg-amber-400 text-zinc-950 font-semibold rounded-lg hover:bg-amber-300 disabled:opacity-50">
              <Plus size={15} /> Add schedule
            </button>
          </div>
        </div>
      </div>

      {/* Niche Management */}
      <div className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)]">
        <div className="px-6 py-4 border-b border-white/10">
          <h2 className="font-display text-base font-semibold">Niche Management</h2>
        </div>
        <div className="p-6">
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
            {niches.map(niche => (
              <div key={niche} className="p-4 border border-white/10 rounded-lg">
                <h3 className="font-medium mb-2">{nicheLabel(niche)}</h3>
                <div className="space-y-2 text-sm">
                  <a href={`/style-bibles?niche=${niche}`} className="text-amber-300 hover:text-amber-200 flex items-center gap-1">
                    <Code2 size={14} /> Edit Style Bible
                  </a>
                  <a href={`/topics?niche=${niche}`} className="text-amber-300 hover:text-amber-200 flex items-center gap-1">
                    <Database size={14} /> View Topics
                  </a>
                  <a href={`/music/${niche}`} className="text-amber-300 hover:text-amber-200 flex items-center gap-1">
                    <Music size={14} /> Manage Music
                  </a>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Quick Links */}
      <div className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)]">
        <div className="px-6 py-4 border-b border-white/10">
          <h2 className="font-display text-base font-semibold">Quick Links</h2>
        </div>
        <div className="p-6">
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <a href="http://localhost:5678" target="_blank" rel="noopener noreferrer" className="p-4 border border-white/10 rounded-lg hover:border-amber-400/60 hover:bg-sky-500/10 transition-colors">
              <Shield className="w-6 h-6 text-zinc-500 mb-2" />
              <h3 className="font-medium">n8n Dashboard</h3>
              <p className="text-sm text-zinc-500 mt-1">Workflow orchestration</p>
            </a>
            <a href="http://localhost:8188" target="_blank" rel="noopener noreferrer" className="p-4 border border-white/10 rounded-lg hover:border-amber-400/60 hover:bg-sky-500/10 transition-colors">
              <Code2 className="w-6 h-6 text-zinc-500 mb-2" />
              <h3 className="font-medium">ComfyUI</h3>
              <p className="text-sm text-zinc-500 mt-1">Image generation UI</p>
            </a>
            <a href={`${window.location.protocol}//${window.location.hostname}:8000/docs`} target="_blank" rel="noopener noreferrer" className="p-4 border border-white/10 rounded-lg hover:border-amber-400/60 hover:bg-sky-500/10 transition-colors">
              <Database className="w-6 h-6 text-zinc-500 mb-2" />
              <h3 className="font-medium">API Docs</h3>
              <p className="text-sm text-zinc-500 mt-1">FastAPI Swagger UI</p>
            </a>
          </div>
        </div>
      </div>
    </div>
  )
}