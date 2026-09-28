import { useState, useEffect } from 'react'
import { clsx } from 'clsx'
import { styleBiblesApi } from '../lib/api'
import { Editor } from '@monaco-editor/react'
import { Save, Eye, X } from 'lucide-react'

const niches = ['science', 'love', 'health', 'quotes']

export function StyleBibles() {
  const [activeNiche, setActiveNiche] = useState<string>('science')
  const [config, setConfig] = useState<any>(null)
  const [originalConfig, setOriginalConfig] = useState<any>(null)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [previewMode, setPreviewMode] = useState(false)
  const [message, setMessage] = useState<{ type: 'success' | 'error'; text: string } | null>(null)

  useEffect(() => {
    loadStyleBible()
  }, [activeNiche])

  const loadStyleBible = async () => {
    try {
      setLoading(true)
      const response = await styleBiblesApi.get(activeNiche)
      setConfig(response.data)
      setOriginalConfig(JSON.parse(JSON.stringify(response.data)))
    } catch (err) {
      console.error('Failed to load style bible:', err)
      setMessage({ type: 'error', text: 'Failed to load style bible' })
    } finally {
      setLoading(false)
    }
  }

  const handleSave = async () => {
    try {
      setSaving(true)
      await styleBiblesApi.update(activeNiche, config)
      setOriginalConfig(JSON.parse(JSON.stringify(config)))
      setMessage({ type: 'success', text: 'Style bible saved successfully' })
    } catch (err) {
      console.error('Failed to save style bible:', err)
      setMessage({ type: 'error', text: 'Failed to save style bible' })
    } finally {
      setSaving(false)
    }
  }

  const handleChange = (newConfig: any) => {
    setConfig(newConfig)
  }

  const hasChanges = JSON.stringify(config) !== JSON.stringify(originalConfig)

  if (loading) {
    return <div className="p-12 text-center text-gray-500">Loading...</div>
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-3xl font-bold text-gray-900">Style Bibles</h1>
          <p className="text-gray-500 mt-1">Configure visual identity per niche</p>
        </div>
      </div>

      {message && (
        <div className={clsx(
          'p-4 rounded-lg flex items-center gap-2',
          message.type === 'success' ? 'bg-green-50 text-green-700' : 'bg-red-50 text-red-700'
        )}>
          {message.type === 'success' ? <Eye size={18} /> : <X size={18} />}
          {message.text}
        </div>
      )}

      <div className="bg-white rounded-xl shadow-sm border border-gray-100">
        {/* Niche Tabs */}
        <div className="border-b border-gray-100">
          <nav className="flex gap-4 px-6" aria-label="Niche tabs">
            {niches.map(niche => (
              <button
                key={niche}
                onClick={() => setActiveNiche(niche)}
                className={clsx(
                  'py-4 px-1 border-b-2 font-medium text-sm transition-colors',
                  activeNiche === niche
                    ? 'border-blue-600 text-blue-600'
                    : 'border-transparent text-gray-500 hover:text-gray-700'
                )}
              >
                {niche.charAt(0).toUpperCase() + niche.slice(1)}
              </button>
            ))}
          </nav>
        </div>

        {/* Editor */}
        <div className="p-6 h-[70vh] flex flex-col">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-lg font-semibold">{activeNiche.charAt(0).toUpperCase() + activeNiche.slice(1)} Configuration</h2>
            <div className="flex items-center gap-2">
              <button
                onClick={() => setPreviewMode(!previewMode)}
                className="px-3 py-1 text-sm border border-gray-300 rounded-lg hover:bg-gray-50 flex items-center gap-1"
              >
                <Eye size={16} />
                {previewMode ? 'Hide Preview' : 'Show Preview'}
              </button>
              <button
                onClick={handleSave}
                disabled={saving || !hasChanges}
                className="px-4 py-1 text-sm bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50 flex items-center gap-1"
              >
                <Save size={16} />
                Save
              </button>
            </div>
          </div>

          <div className={clsx('flex-1 flex', previewMode ? 'flex-row' : 'flex-col')}>
            <div className={clsx('flex-1', previewMode ? 'w-1/2' : '')}>
              <Editor
                height="100%"
                language="yaml"
                theme="vs-dark"
                value={JSON.stringify(config, null, 2)}
                onChange={handleChange}
                options={{
                  minimap: { enabled: false },
                  wordWrap: 'on',
                  tabSize: 2,
                }}
              />
            </div>

            {previewMode && config && (
              <div className="w-1/2 border-l border-gray-200 p-6 overflow-y-auto">
                <StyleBiblePreview config={config} />
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}

function StyleBiblePreview({ config }: { config: any }) {
  const v = config.visual_identity
  const t = config.typography

  return (
    <div className="space-y-6">
      <h3 className="text-lg font-semibold">Live Preview</h3>
      
      <div>
        <h4 className="text-sm font-medium text-gray-500 mb-2">Color Palette</h4>
        <div className="flex gap-2 flex-wrap">
          {v.palette.primary.map((c: string, i: number) => (
            <div key={i} className="w-12 h-12 rounded-lg border" style={{ backgroundColor: c }} title={c} />
          ))}
          {v.palette.accent.map((c: string, i: number) => (
            <div key={`a-${i}`} className="w-12 h-12 rounded-lg border" style={{ backgroundColor: c }} title={c} />
          ))}
        </div>
        <div className="mt-2 text-xs text-gray-500">Background: {v.palette.background}</div>
      </div>

      <div>
        <h4 className="text-sm font-medium text-gray-500 mb-2">Typography</h4>
        <div className="space-y-2">
          <div className="font-mono text-sm" style={{ fontFamily: t.fonts.primary }}>
            Primary: {t.fonts.primary}
          </div>
          <div className="font-mono text-sm" style={{ fontFamily: t.fonts.secondary }}>
            Secondary: {t.fonts.secondary}
          </div>
          <div className="font-mono text-sm" style={{ fontFamily: t.fonts.accent }}>
            Accent: {t.fonts.accent}
          </div>
        </div>
        <div className="mt-2 flex gap-4 text-xs text-gray-500">
          <span>Primary: {t.colors.primary}</span>
          <span>Accent: {t.colors.accent}</span>
        </div>
      </div>

      <div>
        <h4 className="text-sm font-medium text-gray-500 mb-2">Transitions</h4>
        <div className="text-sm">
          <p>Default: {config.transitions.default}</p>
          <p>Per scene: {JSON.stringify(config.transitions.scene_types)}</p>
        </div>
      </div>

      <div>
        <h4 className="text-sm font-medium text-gray-500 mb-2">Platform Safe Zones</h4>
        <div className="grid grid-cols-2 gap-2 text-xs">
          {Object.entries(config.platform_adjustments).map(([platform, adj]: [string, any]) => (
            <div key={platform} className="p-2 bg-gray-50 rounded">
              <p className="font-medium capitalize">{platform.replace('_', ' ')}</p>
              <p>T:{adj.safe_zone.top} B:{adj.safe_zone.bottom} L:{adj.safe_zone.left} R:{adj.safe_zone.right}</p>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}