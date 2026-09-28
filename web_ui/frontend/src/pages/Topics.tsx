import { useState } from 'react'
import { clsx } from 'clsx'
import { useTopics } from '../hooks/useTopics'
import { CAPTION_OPTIONS, VOICE_OPTIONS } from '../types'
import { Plus, Search, RefreshCw } from 'lucide-react'

const niches = ['science', 'love', 'health', 'quotes']
const statuses = ['pending', 'queued', 'scripting', 'generating_images', 'generating_tts', 'rendering', 'done', 'failed']

export function Topics() {
  const [nicheFilter, setNicheFilter] = useState<string>('')
  const [statusFilter, setStatusFilter] = useState<string>('')
  const [searchQuery, setSearchQuery] = useState('')
  const [showCreateModal, setShowCreateModal] = useState(false)
  const [newTopic, setNewTopic] = useState({ niche: 'science', topic_text: '', platforms: ['tiktok', 'youtube_shorts', 'instagram_reels'], caption_position: 'mixed', voice: '' })
  
  const { topics, loading, createTopic, retryTopic, deleteTopic, refetch } = useTopics({
    niche: nicheFilter || undefined,
    status: statusFilter || undefined,
  })

  const filteredTopics = topics.filter(t => 
    t.topic_text.toLowerCase().includes(searchQuery.toLowerCase())
  )

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault()
    try {
      await createTopic({ ...newTopic, voice: newTopic.voice || null })
      setShowCreateModal(false)
      setNewTopic({ niche: 'science', topic_text: '', platforms: ['tiktok', 'youtube_shorts', 'instagram_reels'], caption_position: 'mixed', voice: '' })
    } catch (err) {
      alert('Failed to create topic')
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between flex-wrap gap-4">
        <div>
          <h1 className="text-3xl font-bold text-gray-900">Topics</h1>
          <p className="text-gray-500 mt-1">Manage your video topics</p>
        </div>
        <button
          onClick={() => setShowCreateModal(true)}
          className="px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 flex items-center gap-2"
        >
          <Plus size={18} /> Create Topic
        </button>
      </div>

      {/* Filters */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-4">
        <div className="flex flex-wrap gap-4">
          <div className="relative flex-1 min-w-[200px]">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" size={18} />
            <input
              type="text"
              placeholder="Search topics..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="w-full pl-10 pr-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-transparent"
            />
          </div>
          <select
            value={nicheFilter}
            onChange={(e) => setNicheFilter(e.target.value)}
            className="px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-transparent"
          >
            <option value="">All Niches</option>
            {niches.map(n => <option key={n} value={n}>{n.charAt(0).toUpperCase() + n.slice(1)}</option>)}
          </select>
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-transparent"
          >
            <option value="">All Statuses</option>
            {statuses.map(s => <option key={s} value={s}>{s.replace('_', ' ')}</option>)}
          </select>
          <button
            onClick={refetch}
            disabled={loading}
            className="px-4 py-2 border border-gray-300 rounded-lg hover:bg-gray-50 flex items-center gap-2"
          >
            <RefreshCw className={loading ? 'animate-spin' : ''} size={18} />
            Refresh
          </button>
        </div>
      </div>

      {/* Topics Table */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-100 overflow-hidden">
        {loading ? (
          <div className="p-12 text-center text-gray-500">Loading...</div>
        ) : filteredTopics.length === 0 ? (
          <div className="p-12 text-center text-gray-500">
            <p>No topics found matching your criteria.</p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead className="bg-gray-50">
                <tr>
                  <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">Topic</th>
                  <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">Niche</th>
                  <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">Platforms</th>
                  <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">Status</th>
                  <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">Created</th>
                  <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {filteredTopics.map((topic) => (
                  <tr key={topic.id} className="hover:bg-gray-50">
                    <td className="px-6 py-4">
                      <div className="text-sm font-medium text-gray-900 truncate max-w-xs">{topic.topic_text}</div>
                    </td>
                    <td className="px-6 py-4">
                      <span className="px-2 py-1 text-xs font-medium rounded-full bg-gray-100 text-gray-700 capitalize">
                        {topic.niche}
                      </span>
                    </td>
                    <td className="px-6 py-4">
                      <div className="flex flex-wrap gap-1">
                        {topic.platforms.map(p => (
                          <span key={p} className="px-2 py-0.5 text-xs bg-blue-50 text-blue-700 rounded">
                            {p}
                          </span>
                        ))}
                      </div>
                    </td>
                    <td className="px-6 py-4">
                      <span className={clsx('px-2 py-1 text-xs font-medium rounded-full', statusColors[topic.status as keyof typeof statusColors] || 'bg-gray-100 text-gray-700')}>
                        {statusLabels[topic.status] || topic.status}
                      </span>
                    </td>
                    <td className="px-6 py-4 text-sm text-gray-500">
                      {new Date(topic.created_at).toLocaleDateString()}
                    </td>
                    <td className="px-6 py-4">
                      <div className="flex items-center gap-2">
                        <a href={`/topics/${topic.id}`} className="text-sm text-blue-600 hover:text-blue-700">View</a>
                        {topic.status === 'failed' && (
                          <button
                            onClick={() => retryTopic(topic.id)}
                            className="text-sm text-green-600 hover:text-green-700"
                          >
                            Retry
                          </button>
                        )}
                        <button
                          onClick={() => { if (confirm('Delete this topic?')) deleteTopic(topic.id) }}
                          className="text-sm text-red-600 hover:text-red-700"
                        >
                          Delete
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Create Modal */}
      {showCreateModal && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 p-4">
          <div className="bg-white rounded-xl shadow-xl max-w-md w-full max-h-[90vh] overflow-y-auto">
            <div className="p-6 border-b border-gray-100 flex items-center justify-between">
              <h2 className="text-xl font-semibold">Create New Topic</h2>
              <button onClick={() => setShowCreateModal(false)} className="text-gray-400 hover:text-gray-600">×</button>
            </div>
            <form onSubmit={handleCreate} className="p-6 space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">Niche</label>
                <select
                  value={newTopic.niche}
                  onChange={(e) => setNewTopic({ ...newTopic, niche: e.target.value })}
                  className="w-full px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500"
                >
                  {niches.map(n => <option key={n} value={n}>{n.charAt(0).toUpperCase() + n.slice(1)}</option>)}
                </select>
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">Topic</label>
                <textarea
                  value={newTopic.topic_text}
                  onChange={(e) => setNewTopic({ ...newTopic, topic_text: e.target.value })}
                  rows={3}
                  placeholder="Enter your topic (e.g., 'Why black holes don't actually suck things in')"
                  className="w-full px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500"
                  required
                />
              </div>
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-1">Caption position</label>
                  <select
                    value={newTopic.caption_position}
                    onChange={(e) => setNewTopic({ ...newTopic, caption_position: e.target.value })}
                    className="w-full px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500"
                  >
                    {CAPTION_OPTIONS.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
                  </select>
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-1">Voice</label>
                  <select
                    value={newTopic.voice}
                    onChange={(e) => setNewTopic({ ...newTopic, voice: e.target.value })}
                    className="w-full px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500"
                  >
                    {VOICE_OPTIONS.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
                  </select>
                </div>
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">Platforms</label>
                <div className="flex gap-4">
                  {['tiktok', 'youtube_shorts', 'instagram_reels'].map(p => (
                    <label key={p} className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={newTopic.platforms.includes(p)}
                        onChange={(e) => setNewTopic({
                          ...newTopic,
                          platforms: e.target.checked
                            ? [...newTopic.platforms, p]
                            : newTopic.platforms.filter(x => x !== p)
                        })}
                      />
                      <span className="capitalize">{p.replace('_', ' ')}</span>
                    </label>
                  ))}
                </div>
              </div>
              <div className="flex justify-end gap-3 pt-4">
                <button
                  type="button"
                  onClick={() => setShowCreateModal(false)}
                  className="px-4 py-2 border border-gray-300 rounded-lg hover:bg-gray-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={!newTopic.topic_text.trim()}
                  className="px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50"
                >
                  Create Topic
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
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