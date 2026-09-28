import { useState, useEffect } from 'react'
import { useParams, Link } from 'react-router-dom'
import { topicsApi, api } from '../lib/api'
import { Topic, Scene } from '../hooks/useTopics'
import { Play, Download, ChevronLeft, ChevronRight, X, Edit2, Save, Loader2 } from 'lucide-react'

const platformLabels = {
  tiktok: 'TikTok',
  youtube_shorts: 'YouTube Shorts',
  instagram_reels: 'Instagram Reels',
}

export function TopicDetail() {
  const { id } = useParams<{ id: string }>()
  const [topic, setTopic] = useState<Topic | null>(null)
  const [scenes, setScenes] = useState<Scene[]>([])
  const [loading, setLoading] = useState(true)
  const [activePlatform, setActivePlatform] = useState<string>('tiktok')
  const [showVideoPlayer, setShowVideoPlayer] = useState(false)
  const [editingPrompt, setEditingPrompt] = useState<{ sceneNumber: number; prompt: string } | null>(null)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    if (id) {
      fetchTopic()
    }
  }, [id])

  const fetchTopic = async () => {
    try {
      const response = await topicsApi.get(id!)
      setTopic(response.data.topic)
      setScenes(response.data.scenes)
      setActivePlatform(response.data.topic.platforms[0] || 'tiktok')
    } catch (err) {
      console.error('Failed to fetch topic:', err)
    } finally {
      setLoading(false)
    }
  }

  const handleSaveManualPrompt = async (sceneNumber: number, prompt: string) => {
    setSaving(true)
    try {
      await api.put(`/api/topics/${id}/scenes/${sceneNumber}/manual-prompt`, {
        manual_style_prompt: prompt || null
      })
      setScenes(prev => prev.map(s => 
        s.scene_number === sceneNumber ? { ...s, manual_style_prompt: prompt || null } : s
      ))
      setEditingPrompt(null)
    } catch (err) {
      console.error('Failed to save manual prompt:', err)
      alert('Failed to save')
    } finally {
      setSaving(false)
    }
  }

  if (loading) {
    return <div className="p-12 text-center text-gray-500">Loading...</div>
  }

  if (!topic) {
    return <div className="p-12 text-center text-gray-500">Topic not found</div>
  }

  const videoPath = `/output/${topic.id}/final_${activePlatform}.mp4`

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-4">
          <Link to="/topics" className="text-gray-400 hover:text-gray-600">
            <ChevronLeft size={24} />
          </Link>
          <div>
            <h1 className="text-2xl font-bold text-gray-900">{topic.topic_text}</h1>
            <div className="flex items-center gap-3 mt-1">
              <span className="px-2 py-1 text-xs font-medium rounded-full bg-gray-100 text-gray-700 capitalize">
                {topic.niche}
              </span>
              <span className={clsx('px-2 py-1 text-xs font-medium rounded-full', statusColors[topic.status as keyof typeof statusColors] || 'bg-gray-100 text-gray-700')}>
                {statusLabels[topic.status] || topic.status}
              </span>
            </div>
          </div>
        </div>
      </div>

      {/* Video Player */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-6">
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-lg font-semibold">Video Preview</h2>
          <div className="flex gap-2">
            {topic.platforms.map(p => (
              <button
                key={p}
                onClick={() => { setActivePlatform(p); setShowVideoPlayer(true) }}
                className={clsx(
                  'px-3 py-1 text-sm font-medium rounded-lg transition-colors',
                  activePlatform === p
                    ? 'bg-blue-600 text-white'
                    : 'bg-gray-100 text-gray-700 hover:bg-gray-200'
                )}
              >
                {platformLabels[p as keyof typeof platformLabels]}
              </button>
            ))}
          </div>
        </div>

        <div className="aspect-video bg-gray-900 rounded-lg relative overflow-hidden">
          <video
            src={videoPath}
            controls
            className="w-full h-full"
            poster=""
          >
            Your browser does not support the video tag.
          </video>
        </div>

        <div className="flex gap-2 mt-4">
          {topic.platforms.map(p => (
            <a
              key={p}
              href={`/output/${topic.id}/final_${p}.mp4`}
              download
              className="px-4 py-2 bg-green-600 text-white rounded-lg hover:bg-green-700 flex items-center gap-2"
            >
              <Download size={18} />
              Download {platformLabels[p as keyof typeof platformLabels]}
            </a>
          ))}
        </div>
      </div>

      {/* Scenes Timeline */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-100">
        <div className="px-6 py-4 border-b border-gray-100">
          <h2 className="text-lg font-semibold">Scenes ({scenes.length})</h2>
        </div>
        <div className="divide-y divide-gray-100">
          {scenes.map((scene) => (
            <div key={scene.scene_number} className="p-4 flex gap-4 hover:bg-gray-50">
              <div className="w-24 h-24 flex-shrink-0 rounded-lg bg-gray-100 relative overflow-hidden">
                {scene.image_path && (
                  <img 
                    src={`/output/${topic.id}/images/${scene.image_path.split('/').pop()}`} 
                    alt={`Scene ${scene.scene_number}`}
                    className="w-full h-full object-cover"
                  />
                )}
                <div className="absolute bottom-0 left-0 right-0 bg-black/60 text-white text-xs p-1">
                  Scene {scene.scene_number}
                </div>
              </div>
              <div className="flex-1 min-w-0">
                <div className="flex items-center gap-2 mb-2">
                  <span className="px-2 py-0.5 text-xs font-medium rounded-full bg-blue-50 text-blue-700">
                    {scene.type}
                  </span>
                  <span className="px-2 py-0.5 text-xs font-medium rounded-full bg-gray-100 text-gray-700">
                    {scene.transition_type}
                  </span>
                  <span className="px-2 py-0.5 text-xs font-medium rounded-full bg-gray-100 text-gray-700">
                    {scene.duration_seconds}s
                  </span>
                </div>
                <p className="text-sm text-gray-700 line-clamp-2">{scene.narration_text}</p>
                <p className="text-xs text-gray-500 mt-1">{scene.prompt}</p>
                
                {/* Manual Style Prompt */}
                <div className="mt-3">
                  {editingPrompt?.sceneNumber === scene.scene_number ? (
                    <div className="space-y-2">
                      <textarea
                        value={editingPrompt.prompt}
                        onChange={(e) => setEditingPrompt({ ...editingPrompt!, prompt: e.target.value })}
                        rows={3}
                        className="w-full px-3 py-2 text-sm border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-transparent font-mono"
                        placeholder="Enter custom artistic direction for this scene (overrides auto-generation)..."
                      />
                      <div className="flex gap-2">
                        <button
                          onClick={() => handleSaveManualPrompt(scene.scene_number, editingPrompt.prompt)}
                          disabled={saving}
                          className="px-3 py-1 text-sm bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50 flex items-center gap-1"
                        >
                          {saving ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />} Save
                        </button>
                        <button
                          onClick={() => setEditingPrompt(null)}
                          className="px-3 py-1 text-sm border border-gray-300 rounded-lg hover:bg-gray-50"
                        >
                          <X size={14} /> Cancel
                        </button>
                      </div>
                    </div>
                  ) : (
                    <div className="flex items-center justify-between">
                      {scene.manual_style_prompt ? (
                        <>
                          <p className="text-xs text-gray-600 font-mono bg-gray-50 px-2 py-1 rounded max-w-md truncate" title={scene.manual_style_prompt}>
                            Manual: {scene.manual_style_prompt}
                          </p>
                          <button
                            onClick={() => setEditingPrompt({ sceneNumber: scene.scene_number, prompt: scene.manual_style_prompt || '' })}
                            className="text-xs text-blue-600 hover:text-blue-700"
                          >
                            Edit
                          </button>
                        </>
                      ) : (
                        <button
                          onClick={() => setEditingPrompt({ sceneNumber: scene.scene_number, prompt: '' })}
                          className="text-xs text-blue-600 hover:text-blue-700 flex items-center gap-1"
                        >
                          <Edit2 size={12} /> Add Manual Style Prompt
                        </button>
                      )}
                    </div>
                  )}
                </div>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Raw JSON */}
      <details className="bg-white rounded-xl shadow-sm border border-gray-100">
        <summary className="p-4 cursor-pointer font-medium text-gray-700">Raw JSON Data</summary>
        <pre className="p-4 bg-gray-50 overflow-x-auto text-xs">
          {JSON.stringify({ topic, scenes }, null, 2)}
        </pre>
      </details>
    </div>
  )
}

const statusColors = {
  pending: 'bg-gray-100 text-gray-700',
  queued: 'bg-blue-100 text-blue-700',
  scripting: 'bg-yellow-100 text-yellow-700',
  generating_images: 'bg-purple-100 text-purple-700',
  generating_tts: 'bg-pink-100 text-pink-700',
  rendering: 'bg-indigo-100 text-indigo-700',
  done: 'bg-green-100 text-green-700',
  failed: 'bg-red-100 text-red-700',
}

const statusLabels: Record<string, string> = {
  pending: 'Pending',
  queued: 'Queued',
  scripting: 'Scripting',
  generating_images: 'Generating Images',
  generating_tts: 'Generating TTS',
  rendering: 'Rendering',
  done: 'Done',
  failed: 'Failed',
}