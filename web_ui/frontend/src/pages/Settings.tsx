import { useState, useEffect } from 'react'
import { topicsApi, healthApi } from '../lib/api'
import { Save, RefreshCw, Shield, Database, Music, Code2 } from 'lucide-react'

const niches = ['science', 'love', 'health', 'quotes']

export function Settings() {
  const [envVars, setEnvVars] = useState<Record<string, string>>({})
  const [health, setHealth] = useState<any>(null)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [message, setMessage] = useState<{ type: 'success' | 'error'; text: string } | null>(null)

  useEffect(() => {
    loadEnvVars()
    checkHealth()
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
    setLoading(false)
  }

  const checkHealth = async () => {
    try {
      const response = await healthApi.check()
      setHealth(response.data)
    } catch (err) {
      setHealth({ status: 'unhealthy', error: 'Failed to connect' })
    }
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