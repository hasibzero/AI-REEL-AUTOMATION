import { useTopics, useAnalytics } from '../hooks/useTopics'
import { useWebSocket } from '../hooks/useWebSocket'
import { Clock, CheckCircle, XCircle, Loader2, TrendingUp, TrendingDown, Minus } from 'lucide-react'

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

export function Dashboard() {
  const { topics, loading, total, refetch } = useTopics({ limit: 10 })
  const { summary, loading: analyticsLoading } = useAnalytics()

  useWebSocket((data) => {
    if (data.topic_id && data.status) {
      refetch()
    }
  })

  const stats = [
    { label: 'Total', value: summary?.total || total, icon: Loader2, color: 'text-blue-600' },
    { label: 'Done', value: summary?.done || 0, icon: CheckCircle, color: 'text-green-600' },
    { label: 'Processing', value: summary?.processing || 0, icon: Loader2, color: 'text-yellow-600' },
    { label: 'Failed', value: summary?.failed || 0, icon: XCircle, color: 'text-red-600' },
  ]

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-3xl font-bold text-gray-900">Dashboard</h1>
          <p className="text-gray-500 mt-1">Overview of your shorts pipeline</p>
        </div>
        <button
          onClick={refetch}
          disabled={loading}
          className="px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50 flex items-center gap-2"
        >
          <Loader2 className={loading ? 'animate-spin' : ''} size={16} />
          Refresh
        </button>
      </div>

      {/* Stats Cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
        {stats.map((stat) => (
          <div key={stat.label} className="bg-white rounded-xl p-6 shadow-sm border border-gray-100">
            <div className="flex items-center justify-between">
              <div>
                <p className="text-sm text-gray-500">{stat.label}</p>
                <p className="text-3xl font-bold text-gray-900 mt-1">{stat.value}</p>
              </div>
              <div className={clsx('p-3 rounded-lg', stat.color + ' bg-opacity-10')}>
                <stat.icon size={24} />
              </div>
            </div>
          </div>
        ))}
      </div>

      {/* Recent Topics */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-100 overflow-hidden">
        <div className="px-6 py-4 border-b border-gray-100 flex items-center justify-between">
          <h2 className="text-lg font-semibold text-gray-900">Recent Topics</h2>
          <a href="/topics" className="text-sm text-blue-600 hover:text-blue-700">View all</a>
        </div>
        
        {loading ? (
          <div className="p-6 text-center text-gray-500">Loading...</div>
        ) : topics.length === 0 ? (
          <div className="p-12 text-center text-gray-500">
            <p>No topics yet. Create your first topic to get started!</p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead className="bg-gray-50">
                <tr>
                  <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">Topic</th>
                  <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">Niche</th>
                  <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">Status</th>
                  <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">Created</th>
                  <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {topics.map((topic) => (
                  <tr key={topic.id} className="hover:bg-gray-50">
                    <td className="px-6 py-4">
                      <div className="text-sm font-medium text-gray-900 truncate max-w-xs">{topic.topic_text}</div>
                      <div className="text-sm text-gray-500">{topic.platforms.join(', ')}</div>
                    </td>
                    <td className="px-6 py-4">
                      <span className="px-2 py-1 text-xs font-medium rounded-full bg-gray-100 text-gray-700 capitalize">
                        {topic.niche}
                      </span>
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
                      <a href={`/topics/${topic.id}`} className="text-sm text-blue-600 hover:text-blue-700">View</a>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}