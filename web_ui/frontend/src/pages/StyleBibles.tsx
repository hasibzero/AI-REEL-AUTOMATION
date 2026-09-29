import { useState, useEffect } from 'react'
import { clsx } from 'clsx'
import { styleBiblesApi } from '../lib/api'
import { Editor } from '@monaco-editor/react'
import { Save, Eye, X } from 'lucide-react'
import { NICHES as niches, nicheLabel } from '../types'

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
    return <div className="p-12 text-center text-zinc-500">Loading...</div>
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="font-display font-display text-xl font-bold tracking-tight tracking-tight text-zinc-100">Style Bibles</h1>
          <p className="text-zinc-500 mt-1">Configure visual identity per niche</p>
        </div>
      </div>

      {message && (
        <div className={clsx(
          'p-4 rounded-lg flex items-center gap-2',
          message.type === 'success' ? 'bg-emerald-500/10 text-emerald-300' : 'bg-red-500/10 text-red-300'
        )}>
          {message.type === 'success' ? <Eye size={18} /> : <X size={18} />}
          {message.text}
        </div>
      )}

      <div className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)]">
        {/* Niche Tabs */}
        <div className="border-b border-white/10">
          <nav className="flex gap-4 px-6" aria-label="Niche tabs">
            {niches.map(niche => (
              <button
                key={niche}
                onClick={() => setActiveNiche(niche)}
                className={clsx(
                  'py-4 px-1 border-b-2 font-medium text-sm transition-colors',
                  activeNiche === niche
                    ? 'border-amber-400 text-amber-300'
                    : 'border-transparent text-zinc-500 hover:text-zinc-300'
                )}
              >
                {nicheLabel(niche)}
              </button>
            ))}
          </nav>
        </div>

        {/* Editor */}
        <div className="p-6 h-[70vh] flex flex-col">
          <div className="flex items-center justify-between mb-4">
            <h2 className="font-display text-base font-semibold">{nicheLabel(activeNiche)} Configuration</h2>
            <div className="flex items-center gap-2">
              <button
                onClick={() => setPreviewMode(!previewMode)}
                className="px-3 py-1 text-sm border border-white/15 rounded-lg hover:bg-white/5 flex items-center gap-1"
              >
                <Eye size={16} />
                {previewMode ? 'Hide Preview' : 'Show Preview'}
              </button>
              <button
                onClick={handleSave}
                disabled={saving || !hasChanges}
                className="px-4 py-1 text-sm bg-amber-400 text-zinc-950 font-semibold rounded-lg hover:bg-amber-300 disabled:opacity-50 flex items-center gap-1"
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
              <div className="w-1/2 border-l border-white/10 p-6 overflow-y-auto">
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
      <h3 className="font-display text-base font-semibold">Live Preview</h3>
      
      <div>
        <h4 className="text-sm font-medium text-zinc-500 mb-2">Color Palette</h4>
        <div className="flex gap-2 flex-wrap">
          {v.palette.primary.map((c: string, i: number) => (
            <div key={i} className="w-12 h-12 rounded-lg border" style={{ backgroundColor: c }} title={c} />
          ))}
          {v.palette.accent.map((c: string, i: number) => (
            <div key={`a-${i}`} className="w-12 h-12 rounded-lg border" style={{ backgroundColor: c }} title={c} />
          ))}
        </div>
        <div className="mt-2 text-xs text-zinc-500">Background: {v.palette.background}</div>
      </div>

      <div>
        <h4 className="text-sm font-medium text-zinc-500 mb-2">Typography</h4>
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
        <div className="mt-2 flex gap-4 text-xs text-zinc-500">
          <span>Primary: {t.colors.primary}</span>
          <span>Accent: {t.colors.accent}</span>
        </div>
      </div>

      <div>
        <h4 className="text-sm font-medium text-zinc-500 mb-2">Transitions</h4>
        <div className="text-sm">
          <p>Default: {config.transitions.default}</p>
          <p>Per scene: {JSON.stringify(config.transitions.scene_types)}</p>
        </div>
      </div>

      <div>
        <h4 className="text-sm font-medium text-zinc-500 mb-2">Platform Safe Zones</h4>
        <div className="grid grid-cols-2 gap-2 text-xs">
          {Object.entries(config.platform_adjustments).map(([platform, adj]: [string, any]) => (
            <div key={platform} className="p-2 bg-white/5 rounded">
              <p className="font-medium capitalize">{platform.replace('_', ' ')}</p>
              <p>T:{adj.safe_zone.top} B:{adj.safe_zone.bottom} L:{adj.safe_zone.left} R:{adj.safe_zone.right}</p>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}