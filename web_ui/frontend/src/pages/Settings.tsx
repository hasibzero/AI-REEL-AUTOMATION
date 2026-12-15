import { useState, useEffect } from 'react'
import { clsx } from 'clsx'
import { healthApi, schedulesApi, systemApi, settingsApi, aiApi } from '../lib/api'
import { RefreshCw, Shield, Database, Music, Code2, CalendarClock, Plus, Trash2, Power, RotateCcw, Play, KeyRound, Save, Eraser } from 'lucide-react'
import type { Schedule } from '../types'
import { NICHES as niches, nicheLabel, RENDERING_ENGINE_OPTIONS, type RenderingEngine } from '../types'

interface ProcState {
  name: string
  status: string
  uptime_ms: number
  restarts: number
  cpu: number | null
  memory_mb: number | null
}

interface AIProvider {
  id: string
  label: string
  use: string
  key_field: string
  model_field: string
  model: string
  configured: boolean
  hint: string
  requires_key: boolean
}

export function Settings() {
  const [aiProviders, setAiProviders] = useState<AIProvider[]>([])
  const [aiChainModels, setAiChainModels] = useState('')
  const [aiUrls, setAiUrls] = useState({ comfyui_url: '', ollama_url: '' })
  const [keyDrafts, setKeyDrafts] = useState<Record<string, string>>({})
  const [modelDrafts, setModelDrafts] = useState<Record<string, string>>({})
  const [aiBusy, setAiBusy] = useState(false)
  const [aiMsg, setAiMsg] = useState<string | null>(null)
  const [restartNeeded, setRestartNeeded] = useState(false)
  const [health, setHealth] = useState<any>(null)
  const [procs, setProcs] = useState<ProcState[]>([])
  const [pm2Managed, setPm2Managed] = useState(true)
  const [sysBusy, setSysBusy] = useState<string | null>(null)
  const [sysMsg, setSysMsg] = useState<string | null>(null)
  const [schedules, setSchedules] = useState<Schedule[]>([])
  const [schedBusy, setSchedBusy] = useState(false)
  const [newSched, setNewSched] = useState({ niche: 'science', run_at: '09:00', videos_per_day: 1 })
  const [defaultEngine, setDefaultEngine] = useState<RenderingEngine>('comfyui')
  const [engineBusy, setEngineBusy] = useState(false)

  useEffect(() => {
    loadAIProviders()
    checkHealth()
    loadSchedules()
    loadProcs()
    loadDefaultEngine()
  }, [])

  // The API returns masked hints only; the editable model values come from
  // the live settings object so the page shows what is actually in force.
  const loadAIProviders = async () => {
    try {
      const r = await aiApi.providers()
      const providers: AIProvider[] = r.data.providers || []
      setAiProviders(providers)
      setAiChainModels(r.data.opencode_chain_models || '')
      setAiUrls({
        comfyui_url: r.data.comfyui_url || '',
        ollama_url: r.data.ollama_url || '',
      })
      setModelDrafts(Object.fromEntries(
        providers.map(p => [p.model_field, p.model]),
      ))
    } catch {
      setAiMsg('Could not load AI provider settings.')
    }
  }

  const saveAISettings = async (clear: string[] = []) => {
    setAiBusy(true)
    setAiMsg(null)
    try {
      const payload: Record<string, unknown> = {
        ...aiUrls,
        opencode_chain_models: aiChainModels,
      }
      for (const p of aiProviders) {
        const key = (keyDrafts[p.key_field] || '').trim()
        // Blank means "keep the saved key": the input is never prefilled.
        if (key) payload[p.key_field] = key
        const model = (modelDrafts[p.model_field] ?? '').trim()
        if (model) payload[p.model_field] = model
      }
      if (clear.length) payload.clear = clear
      const r = await aiApi.save(payload)
      setAiProviders(r.data.providers || [])
      setKeyDrafts({})
      setRestartNeeded(Boolean(r.data.restart_required))
      setAiMsg('Saved to .env.')
    } catch (e: any) {
      setAiMsg(e?.response?.data?.detail || 'Save failed — check the values and try again.')
    } finally {
      setAiBusy(false)
    }
  }

  const clearAIKey = async (field: string) => {
    if (!confirm('Remove this API key? The provider will stop being used.')) return
    await saveAISettings([field])
  }

  const restartWorker = async () => {
    setAiBusy(true)
    try {
      await aiApi.restartWorker()
      setRestartNeeded(false)
      setAiMsg('Worker restarting — it will use the new keys when it is back up.')
    } catch {
      setAiMsg('Worker restart failed. Use Services → Restart all.')
    } finally {
      setAiBusy(false)
    }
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

  const loadDefaultEngine = async () => {
    try {
      const r = await settingsApi.get('default_rendering_engine')
      if (r.data?.value) setDefaultEngine(r.data.value as RenderingEngine)
    } catch { /* stays at default */ }
  }

  const saveDefaultEngine = async (engine: RenderingEngine) => {
    setEngineBusy(true)
    try {
      await settingsApi.set('default_rendering_engine', engine)
      setDefaultEngine(engine)
    } catch (e: any) {
      console.error('Failed to save default engine:', e)
    } finally {
      setEngineBusy(false)
    }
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

      {/* AI providers */}
      <div className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)]">
        <div className="px-6 py-4 border-b border-white/10 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="font-display text-base font-semibold flex items-center gap-2">
              <KeyRound size={18} /> AI Providers
            </h2>
            <p className="text-sm text-zinc-500 mt-1">
              Keys and models used for scripts, image prompts and analysis. Saved to the
              server's <code className="bg-white/5 px-1 py-0.5 rounded">.env</code>.
            </p>
          </div>
          <button onClick={() => saveAISettings()} disabled={aiBusy}
                  className="px-3 py-1.5 text-sm rounded-lg bg-emerald-500/15 text-emerald-300 border border-emerald-500/25 hover:bg-emerald-500/25 disabled:opacity-50 inline-flex items-center gap-1.5">
            <Save size={14} /> {aiBusy ? 'Saving…' : 'Save keys'}
          </button>
        </div>

        <div className="p-6 space-y-5">
          {aiMsg && (
            <div className="text-sm rounded-lg border border-white/10 bg-white/5 px-3 py-2 text-zinc-300">
              {aiMsg}
            </div>
          )}

          {restartNeeded && (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-500/25 bg-amber-500/10 px-3 py-2">
              <span className="text-sm text-amber-200">
                Keys saved. Restart the worker so the job queue picks them up.
              </span>
              <button onClick={restartWorker} disabled={aiBusy}
                      className="px-3 py-1 text-sm rounded-lg border border-amber-500/30 text-amber-200 hover:bg-amber-500/15 disabled:opacity-50 inline-flex items-center gap-1">
                <RefreshCw size={14} /> Restart worker
              </button>
            </div>
          )}

          <div className="space-y-4">
            {aiProviders.map(p => (
              <div key={p.id} className="rounded-xl border border-white/10 bg-white/[0.02] p-4">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <p className="font-medium text-zinc-200 flex items-center gap-2">
                      {p.label}
                      <span className={clsx('text-[10px] uppercase tracking-wide px-1.5 py-0.5 rounded border',
                        p.configured
                          ? 'text-emerald-300 border-emerald-500/30 bg-emerald-500/10'
                          : 'text-zinc-400 border-white/15 bg-white/5')}>
                        {p.configured ? 'configured' : 'not set'}
                      </span>
                    </p>
                    <p className="text-xs text-zinc-500 mt-0.5">{p.use}</p>
                  </div>
                  {p.configured && (
                    <button onClick={() => clearAIKey(p.key_field)} disabled={aiBusy}
                            className="text-xs text-red-300/80 hover:text-red-300 inline-flex items-center gap-1 disabled:opacity-50">
                      <Eraser size={12} /> Remove key
                    </button>
                  )}
                </div>

                <div className="grid sm:grid-cols-2 gap-3 mt-3">
                  <label className="block">
                    <span className="text-xs text-zinc-500 uppercase tracking-wide">API key</span>
                    <input
                      type="password"
                      autoComplete="off"
                      value={keyDrafts[p.key_field] || ''}
                      placeholder={p.configured ? `saved ${p.hint}` : p.requires_key ? 'paste key' : 'no key needed (free models)'}
                      onChange={e => setKeyDrafts({ ...keyDrafts, [p.key_field]: e.target.value })}
                      className="mt-1 w-full px-3 py-2 text-sm font-mono border border-white/15 rounded-lg bg-zinc-800 focus:border-emerald-500/50 outline-none"
                    />
                  </label>
                  <label className="block">
                    <span className="text-xs text-zinc-500 uppercase tracking-wide">Model</span>
                    <input
                      type="text"
                      autoComplete="off"
                      value={modelDrafts[p.model_field] ?? ''}
                      placeholder={p.model_field === 'opencode_model' ? 'provider/model' : 'default'}
                      onChange={e => setModelDrafts({ ...modelDrafts, [p.model_field]: e.target.value })}
                      className="mt-1 w-full px-3 py-2 text-sm font-mono border border-white/15 rounded-lg bg-zinc-800 focus:border-emerald-500/50 outline-none"
                    />
                  </label>
                </div>
              </div>
            ))}
          </div>

          <div className="grid sm:grid-cols-2 gap-3">
            <label className="block sm:col-span-2">
              <span className="text-xs text-zinc-500 uppercase tracking-wide">opencode fallback chain</span>
              <input
                type="text"
                autoComplete="off"
                value={aiChainModels}
                placeholder="comma-separated models tried after the main one"
                onChange={e => setAiChainModels(e.target.value)}
                className="mt-1 w-full px-3 py-2 text-sm font-mono border border-white/15 rounded-lg bg-zinc-800 focus:border-emerald-500/50 outline-none"
              />
            </label>
            <label className="block">
              <span className="text-xs text-zinc-500 uppercase tracking-wide">ComfyUI URL</span>
              <input
                type="text"
                autoComplete="off"
                value={aiUrls.comfyui_url}
                placeholder="http://127.0.0.1:8188"
                onChange={e => setAiUrls({ ...aiUrls, comfyui_url: e.target.value })}
                className="mt-1 w-full px-3 py-2 text-sm font-mono border border-white/15 rounded-lg bg-zinc-800 focus:border-emerald-500/50 outline-none"
              />
            </label>
            <label className="block">
              <span className="text-xs text-zinc-500 uppercase tracking-wide">Ollama URL</span>
              <input
                type="text"
                autoComplete="off"
                value={aiUrls.ollama_url}
                placeholder="http://127.0.0.1:11434"
                onChange={e => setAiUrls({ ...aiUrls, ollama_url: e.target.value })}
                className="mt-1 w-full px-3 py-2 text-sm font-mono border border-white/15 rounded-lg bg-zinc-800 focus:border-emerald-500/50 outline-none"
              />
            </label>
          </div>

          <p className="text-xs text-zinc-500">
            Keys are stored on the server and never shown again — the hint above is the
            only preview. Leave a key field blank to keep the saved value.
          </p>
        </div>
      </div>

      {/* Default Rendering Engine */}
      <div className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)]">
        <div className="px-6 py-4 border-b border-white/10">
          <h2 className="font-display text-base font-semibold">Default Rendering Engine</h2>
          <p className="text-sm text-zinc-500 mt-1">
            Choose the default rendering engine for new topics. Can be overridden per topic.
          </p>
        </div>
        <div className="p-6">
          <select value={defaultEngine}
                  onChange={e => saveDefaultEngine(e.target.value as RenderingEngine)}
                  disabled={engineBusy}
                  className="w-full max-w-md px-3 py-2 text-sm border border-white/15 rounded-lg bg-zinc-800 disabled:opacity-50">
            {RENDERING_ENGINE_OPTIONS.map(o => (
              <option key={o.value} value={o.value}>{o.label}</option>
            ))}
          </select>
          <p className="text-sm text-zinc-500 mt-2">
            {RENDERING_ENGINE_OPTIONS.find(o => o.value === defaultEngine)?.hint}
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