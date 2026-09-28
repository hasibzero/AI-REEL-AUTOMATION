import { useState, useEffect } from 'react'
import { clsx } from 'clsx'
import { healthApi, schedulesApi } from '../lib/api'
import { RefreshCw, Shield, Database, Music, Code2, CalendarClock, Plus, Trash2 } from 'lucide-react'
import type { Schedule } from '../types'

const niches = ['science', 'love', 'health', 'quotes']

export function Settings() {
  const [envVars, setEnvVars] = useState<Record<string, string>>({})
  const [health, setHealth] = useState<any>(null)
  const [schedules, setSchedules] = useState<Schedule[]>([])
  const [schedBusy, setSchedBusy] = useState(false)
  const [newSched, setNewSched] = useState({ niche: 'science', run_at: '09:00', videos_per_day: 1 })

  useEffect(() => {
    loadEnvVars()
    checkHealth()
    loadSchedules()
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
        <h1 className="text-3xl font-bold text-gray-900">Settings</h1>
        <p className="text-gray-500 mt-1">Configure your pipeline</p>
      </div>

      {/* System Health */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-6">
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-lg font-semibold">System Health</h2>
          <button onClick={checkHealth} className="px-3 py-1 text-sm border border-gray-300 rounded-lg hover:bg-gray-50">
            <RefreshCw size={16} className="mr-1" /> Refresh
          </button>
        </div>
        <div className="flex items-center gap-4">
          <div className={clsx('w-3 h-3 rounded-full', health?.status === 'healthy' ? 'bg-green-500' : 'bg-red-500')} />
          <span className="font-medium">{health?.status === 'healthy' ? 'Healthy' : 'Unhealthy'}</span>
          {health?.timestamp && <span className="text-sm text-gray-500">Last checked: {new Date(health.timestamp).toLocaleTimeString()}</span>}
        </div>
      </div>

      {/* Environment Variables */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-100">
        <div className="px-6 py-4 border-b border-gray-100 flex items-center justify-between">
          <h2 className="text-lg font-semibold">Environment Variables</h2>
          <span className="text-sm text-gray-500">Configure in .env file</span>
        </div>
        <div className="p-6">
          <div className="space-y-4 max-h-96 overflow-y-auto">
            {Object.entries(envVars).map(([key, value]) => (
              <div key={key} className="flex items-center justify-between py-2 border-b border-gray-100 last:border-0">
                <div>
                  <p className="font-mono text-sm text-gray-700">{key}</p>
                  <p className="text-xs text-gray-500">Configure in .env file on the server</p>
                </div>
                <span className="font-mono text-sm text-gray-500 bg-gray-100 px-2 py-1 rounded">{maskValue(value)}</span>
              </div>
            ))}
          </div>
          <p className="text-sm text-gray-500 mt-4">
            Environment variables are configured in the <code className="bg-gray-100 px-1 py-0.5 rounded">.env</code> file on the server. 
            Changes require a container restart.
          </p>
        </div>
      </div>

      {/* Autopilot schedules */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-100">
        <div className="px-6 py-4 border-b border-gray-100">
          <h2 className="text-lg font-semibold flex items-center gap-2">
            <CalendarClock size={18} /> Autopilot schedules
          </h2>
          <p className="text-sm text-gray-500 mt-1">
            Daily quotas per niche. At the scheduled time the API pulls that many fresh ideas
            from the inbox and queues them as topics.
          </p>
        </div>
        <div className="p-6 space-y-3">
          {schedules.map(s => (
            <div key={s.id} className="flex flex-wrap items-center gap-3 py-2 border-b border-gray-100 last:border-0">
              <span className={clsx('w-2.5 h-2.5 rounded-full', s.active ? 'bg-green-500' : 'bg-gray-300')} />
              <span className="font-medium capitalize text-sm">{s.niche}</span>
              <span className="text-sm text-gray-500">{s.videos_per_day}/day at {s.run_at}</span>
              <span className="text-xs text-gray-400">{s.platforms.join(', ')}</span>
              {s.last_run_date && <span className="text-xs text-gray-400">last run {s.last_run_date}</span>}
              <span className="flex-1" />
              <button onClick={() => toggleSchedule(s)}
                      className="px-2.5 py-1 text-xs border border-gray-300 rounded-lg hover:bg-gray-50">
                {s.active ? 'Pause' : 'Resume'}
              </button>
              <button onClick={() => removeSchedule(s.id)} className="p-1 text-gray-400 hover:text-red-600">
                <Trash2 size={15} />
              </button>
            </div>
          ))}
          {schedules.length === 0 && (
            <p className="text-sm text-gray-500">No schedules yet. Add one below.</p>
          )}
          <div className="flex flex-wrap items-end gap-2 pt-2">
            <label className="block">
              <span className="text-xs font-medium text-gray-600">Niche</span>
              <select value={newSched.niche} onChange={e => setNewSched({ ...newSched, niche: e.target.value })}
                      className="mt-1 px-2.5 py-1.5 text-sm border border-gray-300 rounded-lg">
                {niches.map(n => <option key={n} value={n}>{n[0].toUpperCase() + n.slice(1)}</option>)}
              </select>
            </label>
            <label className="block">
              <span className="text-xs font-medium text-gray-600">Time</span>
              <input type="time" value={newSched.run_at}
                     onChange={e => setNewSched({ ...newSched, run_at: e.target.value })}
                     className="mt-1 px-2.5 py-1.5 text-sm border border-gray-300 rounded-lg" />
            </label>
            <label className="block">
              <span className="text-xs font-medium text-gray-600">Videos/day</span>
              <input type="number" min={1} max={10} value={newSched.videos_per_day}
                     onChange={e => setNewSched({ ...newSched, videos_per_day: Number(e.target.value) || 1 })}
                     className="mt-1 w-20 px-2.5 py-1.5 text-sm border border-gray-300 rounded-lg" />
            </label>
            <button onClick={addSchedule} disabled={schedBusy}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50">
              <Plus size={15} /> Add schedule
            </button>
          </div>
        </div>
      </div>

      {/* Niche Management */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-100">
        <div className="px-6 py-4 border-b border-gray-100">
          <h2 className="text-lg font-semibold">Niche Management</h2>
        </div>
        <div className="p-6">
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
            {niches.map(niche => (
              <div key={niche} className="p-4 border border-gray-200 rounded-lg">
                <h3 className="font-medium capitalize mb-2">{niche}</h3>
                <div className="space-y-2 text-sm">
                  <a href={`/style-bibles?niche=${niche}`} className="text-blue-600 hover:text-blue-700 flex items-center gap-1">
                    <Code2 size={14} /> Edit Style Bible
                  </a>
                  <a href={`/topics?niche=${niche}`} className="text-blue-600 hover:text-blue-700 flex items-center gap-1">
                    <Database size={14} /> View Topics
                  </a>
                  <a href={`/music/${niche}`} className="text-blue-600 hover:text-blue-700 flex items-center gap-1">
                    <Music size={14} /> Manage Music
                  </a>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Quick Links */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-100">
        <div className="px-6 py-4 border-b border-gray-100">
          <h2 className="text-lg font-semibold">Quick Links</h2>
        </div>
        <div className="p-6">
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <a href="http://localhost:5678" target="_blank" rel="noopener noreferrer" className="p-4 border border-gray-200 rounded-lg hover:border-blue-500 hover:bg-blue-50 transition-colors">
              <Shield className="w-6 h-6 text-gray-400 mb-2" />
              <h3 className="font-medium">n8n Dashboard</h3>
              <p className="text-sm text-gray-500 mt-1">Workflow orchestration</p>
            </a>
            <a href="http://localhost:8188" target="_blank" rel="noopener noreferrer" className="p-4 border border-gray-200 rounded-lg hover:border-blue-500 hover:bg-blue-50 transition-colors">
              <Code2 className="w-6 h-6 text-gray-400 mb-2" />
              <h3 className="font-medium">ComfyUI</h3>
              <p className="text-sm text-gray-500 mt-1">Image generation UI</p>
            </a>
            <a href="http://localhost:8000/docs" target="_blank" rel="noopener noreferrer" className="p-4 border border-gray-200 rounded-lg hover:border-blue-500 hover:bg-blue-50 transition-colors">
              <Database className="w-6 h-6 text-gray-400 mb-2" />
              <h3 className="font-medium">API Docs</h3>
              <p className="text-sm text-gray-500 mt-1">FastAPI Swagger UI</p>
            </a>
          </div>
        </div>
      </div>
    </div>
  )
}