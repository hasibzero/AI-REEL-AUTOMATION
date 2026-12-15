import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, voicesApi } from '../lib/api'
import { Upload, Mic, Trash2, Loader2, CheckCircle2, AlertCircle, Volume2, VolumeX, Mic2 } from 'lucide-react'
import { clsx } from 'clsx'

interface VoiceClone {
  name: string
  path: string
  size: number
  modified: number
}

export function VoiceCloningPage() {
  const navigate = useNavigate()
  const [clones, setClones] = useState<VoiceClone[]>([])
  const [speakers, setSpeakers] = useState<string[]>([])
  const [loading, setLoading] = useState(true)
  const [uploading, setUploading] = useState(false)
  const [previewing, setPreviewing] = useState<string | null>(null)
  const [testing, setTesting] = useState<string | null>(null)
  const [testText, setTestText] = useState<string>("This is a test of your cloned voice. How does it sound?")
  const [audioContext, setAudioContext] = useState<HTMLAudioElement | null>(null)
  const [message, setMessage] = useState<{ type: 'success' | 'error'; text: string } | null>(null)

  useEffect(() => {
    loadData()
  }, [])

  const loadData = async () => {
    setLoading(true)
    try {
      const [clonesRes, speakersRes] = await Promise.all([
        api.get('/api/voices/clones'),
        api.get('/api/voices/coqui/speakers'),
      ])
      setClones(clonesRes.data.clones || [])
      setSpeakers(speakersRes.data.speakers || [])
    } catch (e: any) {
      setMessage({ type: 'error', text: e?.response?.data?.detail || 'Failed to load voice data' })
    } finally {
      setLoading(false)
    }
  }

  const handleUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return

    // Validate duration client-side (rough check)
    if (file.size > 10 * 1024 * 1024) {
      setMessage({ type: 'error', text: 'File too large (max 10MB)' })
      return
    }

    const name = prompt('Enter a name for this voice clone:')
    if (!name) return

    setUploading(true)
    setMessage(null)

    try {
      const formData = new FormData()
      formData.append('file', file)
      formData.append('name', name)
      formData.append('language', 'en')

      await api.post('/api/voices/clone', formData, {
        headers: { 'Content-Type': 'multipart/form-data' }
      })

      setMessage({ type: 'success', text: `Voice clone "${name}" created!` })
      loadData()
    } catch (err: any) {
      setMessage({ type: 'error', text: err?.response?.data?.detail || 'Upload failed' })
    } finally {
      setUploading(false)
    }
  }

const handleDelete = async (name: string) => {
    if (!confirm(`Delete voice clone "${name}"?`)) return

    try {
      await api.delete(`/api/voices/clones/${name}`)
      setMessage({ type: 'success', text: `Voice clone "${name}" deleted` })
      loadData()
    } catch (err: any) {
      setMessage({ type: 'error', text: err?.response?.data?.detail || 'Delete failed' })
    }
  }

  const handleTest = async (clone: VoiceClone) => {
    if (testing === clone.name) return

    setTesting(clone.name)
    setMessage(null)

    try {
      const result = await voicesApi.testClone(clone.name, testText)
      
      const audio = new Audio(result.data.test_url)
      audio.onended = () => setTesting(null)
      audio.onerror = () => {
        setMessage({ type: 'error', text: 'Failed to play test audio' })
        setTesting(null)
      }
      setAudioContext(audio)
      await audio.play()
      
      setMessage({ type: 'success', text: `Test generated for "${clone.name}"` })
    } catch (err: any) {
      setMessage({ type: 'error', text: err?.response?.data?.detail || 'Test generation failed' })
      setTesting(null)
    }
  }

  const handlePreview = async (clone: VoiceClone) => {
    if (previewing === clone.name) {
      stopPreview()
      return
    }

    stopPreview()
    setPreviewing(clone.name)

    try {
      const audio = new Audio(`/output/voice_clones/${clone.name}.wav`)
      audio.onended = () => setPreviewing(null)
      audio.onerror = () => {
        setMessage({ type: 'error', text: 'Failed to play audio' })
        setPreviewing(null)
      }
      setAudioContext(audio)
      await audio.play()
    } catch (e) {
      setMessage({ type: 'error', text: 'Failed to play audio' })
      setPreviewing(null)
    }
  }

  const stopPreview = () => {
    if (audioContext) {
      audioContext.pause()
      audioContext.currentTime = 0
      setAudioContext(null)
    }
    setPreviewing(null)
  }

  useEffect(() => {
    return () => stopPreview()
  }, [])

  const formatSize = (bytes: number) => {
    if (bytes < 1024) return `${bytes}B`
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)}KB`
    return `${(bytes / (1024 * 1024)).toFixed(1)}MB`
  }

  const formatDate = (timestamp: number) => {
    return new Date(timestamp * 1000).toLocaleDateString()
  }

  if (loading) {
    return (
      <div className="p-8 text-center">
        <Loader2 size={32} className="mx-auto animate-spin text-amber-400" />
        <p className="mt-4 text-zinc-400">Loading voice data...</p>
      </div>
    )
  }

  return (
    <div className="max-w-4xl mx-auto p-6 space-y-8">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold">Voice Cloning (Coqui XTTS v2)</h1>
          <p className="text-zinc-400 mt-1">
            Upload a 6-30 second clean audio sample to create a custom voice.
            Works best with single-speaker, noise-free recordings.
          </p>
        </div>
        <button
          onClick={() => navigate('/voices')}
          className="px-3 py-1.5 text-sm border border-white/15 rounded-lg hover:bg-white/5"
        >
          Browse All Voices →
        </button>
      </div>

      {message && (
        <div className={clsx(
          'p-3 rounded-lg text-sm flex items-center gap-2',
          message.type === 'success' ? 'bg-emerald-500/10 text-emerald-300 border border-emerald-500/20' :
          'bg-red-500/10 text-red-300 border border-red-500/20'
        )}>
          {message.type === 'success' ? <CheckCircle2 size={16} /> : <AlertCircle size={16} />}
          {message.text}
          <button onClick={() => setMessage(null)} className="ml-auto text-zinc-500 hover:text-zinc-300">×</button>
        </div>
      )}

      {/* Upload Section */}
      <div className="bg-zinc-900 rounded-2xl border border-white/10 p-6">
        <h2 className="text-lg font-semibold mb-4">Create New Voice Clone</h2>
        <div className="space-y-4">
          <div className="border-2 border-dashed border-white/10 rounded-xl p-8 text-center hover:border-amber-400/50 transition-colors">
            <input
              type="file"
              accept="audio/*"
              onChange={handleUpload}
              disabled={uploading}
              className="sr-only"
              id="voice-upload"
            />
            <label htmlFor="voice-upload" className="cursor-pointer">
              <Upload size={48} className="mx-auto text-zinc-500 mb-3" />
              <p className="text-zinc-300 mb-1">Drag & drop or click to upload audio</p>
              <p className="text-xs text-zinc-500">WAV, MP3, M4A, FLAC — 6-30 seconds recommended</p>
            </label>
          </div>

          {uploading && (
            <div className="flex items-center gap-3 text-amber-300">
              <Loader2 size={20} className="animate-spin" />
              <span>Processing voice clone...</span>
            </div>
          )}

          <div className="text-xs text-zinc-500 space-y-1">
            <p>• Use clean, single-speaker audio (no background music/noise)</p>
            <p>• 6-30 seconds is ideal — longer files work but take more GPU memory</p>
            <p>• The cloned voice will be available as <code>voice_clone:your_clone_name</code> in topic settings</p>
            <p>• Requires GPU (Coqui XTTS v2 runs on CUDA)</p>
          </div>
        </div>
      </div>

      {/* Your Clones */}
      <div className="bg-zinc-900 rounded-2xl border border-white/10 p-6">
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-lg font-semibold">Your Voice Clones ({clones.length})</h2>
          {clones.length === 0 && (
            <span className="text-xs text-zinc-500">No clones yet — upload one above</span>
          )}
        </div>

        {clones.length > 0 && (
          <div className="mb-4 p-3 bg-zinc-800/50 rounded-lg">
            <label className="block text-xs text-zinc-400 mb-2">Test text (used when clicking Test button)</label>
            <textarea
              value={testText}
              onChange={e => setTestText(e.target.value)}
              rows={2}
              className="w-full px-3 py-2 text-sm bg-zinc-700 border border-white/10 rounded-lg focus:outline-none focus:border-amber-400"
              placeholder="Enter text to synthesize with the cloned voice..."
            />
          </div>
        )}

        {clones.length === 0 ? (
          <div className="text-center py-12 text-zinc-500">
            <Mic size={48} className="mx-auto mb-3 text-zinc-700" />
            <p>No voice clones created yet</p>
          </div>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2">
            {clones.map(clone => (
              <div key={clone.name} className="bg-zinc-800/50 rounded-xl p-4 border border-white/5 flex items-center justify-between">
                <div className="flex items-center gap-3">
                  <button
                    onClick={() => handlePreview(clone)}
                    disabled={previewing === clone.name}
                    className={clsx(
                      'p-2 rounded-lg transition-colors',
                      previewing === clone.name
                        ? 'bg-amber-400/20 text-amber-300'
                        : 'bg-white/5 text-zinc-300 hover:bg-white/10'
                    )}
                  >
                    {previewing === clone.name ? <VolumeX size={20} /> : <Volume2 size={20} />}
                  </button>
                  <button
                    onClick={() => handleTest(clone)}
                    disabled={testing === clone.name}
                    className={clsx(
                      'p-2 rounded-lg transition-colors',
                      testing === clone.name
                        ? 'bg-blue-400/20 text-blue-300'
                        : 'bg-white/5 text-zinc-300 hover:bg-white/10'
                    )}
                    title={testing === clone.name ? 'Generating test...' : 'Generate test sample'}
                  >
                    {testing === clone.name ? <Loader2 size={20} className="animate-spin" /> : <Mic2 size={20} />}
                  </button>
                  <div>
                    <p className="font-medium text-zinc-100">{clone.name}</p>
                    <p className="text-xs text-zinc-500">
                      {formatSize(clone.size)} • {formatDate(clone.modified)}
                    </p>
                  </div>
                </div>
                <button
                  onClick={() => handleDelete(clone.name)}
                  className="p-2 rounded-lg text-zinc-500 hover:text-red-300 hover:bg-red-500/10 transition-colors"
                  title="Delete clone"
                >
                  <Trash2 size={18} />
                </button>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Built-in Coqui Speakers */}
      <div className="bg-zinc-900 rounded-2xl border border-white/10 p-6">
        <h2 className="text-lg font-semibold mb-4">Built-in Coqui Speakers ({speakers.length})</h2>
        <p className="text-xs text-zinc-500 mb-4">
          These are ready-to-use speakers included with XTTS v2. No upload needed — just select in topic settings.
        </p>
        <div className="flex flex-wrap gap-2">
          {speakers.map(speaker => (
            <span key={speaker} className="px-2.5 py-1 text-xs bg-white/5 text-zinc-300 rounded border border-white/10 font-mono">
              {speaker}
            </span>
          ))}
          {speakers.length === 0 && (
            <span className="text-zinc-500 text-sm">Coqui model not loaded or no speakers found</span>
          )}
        </div>
      </div>

      {/* Usage Guide */}
      <div className="bg-zinc-900/50 rounded-xl border border-white/5 p-6">
        <h3 className="font-semibold mb-3">How to Use Cloned Voices</h3>
        <ol className="space-y-2 text-sm text-zinc-300 list-decimal list-inside">
          <li>Create a clone above (or use a built-in speaker)</li>
          <li>Go to <strong>Topics → New Topic</strong> or edit an existing topic</li>
          <li>Set <strong>TTS Engine</strong> to <code>coqui</code></li>
          <li>Set <strong>Voice</strong> to <code>voice_clone:your_clone_name</code></li>
          <li>Generate the reel — the cloned voice will narrate your script</li>
        </ol>
        <div className="mt-4 p-3 bg-amber-400/10 border border-amber-400/20 rounded-lg text-xs text-amber-300">
          <strong>Note:</strong> Coqui XTTS v2 requires a GPU with 4GB+ VRAM. First generation loads the model (~30s), subsequent generations are faster.
        </div>
      </div>
    </div>
  )
}