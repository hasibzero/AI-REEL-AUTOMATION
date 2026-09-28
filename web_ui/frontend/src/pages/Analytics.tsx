import { useAnalytics } from '../hooks/useTopics'
import { LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, BarChart, Bar, PieChart, Pie, Cell } from 'recharts'
import { TrendingUp, TrendingDown, DollarSign, Clock, Loader2, CheckCircle, XCircle } from 'lucide-react'
import { clsx } from 'clsx'

const COLORS = ['#3b82f6', '#22c55e', '#ef4444', '#f59e0b', '#8b5cf6']

export function Analytics() {
  const { summary, timeseries, loading } = useAnalytics()

  if (loading) {
    return <div className="p-12 text-center text-gray-500">Loading...</div>
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-bold text-gray-900">Analytics</h1>
        <p className="text-gray-500 mt-1">Pipeline performance and metrics</p>
      </div>

      {/* Summary Cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-5 gap-4">
        <StatCard label="Total Topics" value={summary?.total || 0} icon={<Loader2 className="w-6 h-6 text-blue-600" />} />
        <StatCard label="Completed" value={summary?.done || 0} icon={<CheckCircle className="w-6 h-6 text-green-600" />} />
        <StatCard label="Processing" value={summary?.processing || 0} icon={<Loader2 className="w-6 h-6 text-yellow-600 animate-spin" />} />
        <StatCard label="Failed" value={summary?.failed || 0} icon={<XCircle className="w-6 h-6 text-red-600" />} />
        <StatCard label="Avg Time" value={`${Math.round(summary?.avg_generation_time || 0)}s`} icon={<Clock className="w-6 h-6 text-purple-600" />} />
      </div>

      {/* Charts */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Topics Over Time */}
        <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-6">
          <h2 className="text-lg font-semibold mb-4">Topics Over Time (30 days)</h2>
          <div className="h-80">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={timeseries?.dates ? timeseries.dates.map((d: string, i: number) => ({
                date: d,
                completed: timeseries.completed[i] || 0,
                failed: timeseries.failed[i] || 0,
              })) : []}>
                <CartesianGrid strokeDasharray="3 3" />
                <XAxis dataKey="date" tick={{ fontSize: 10 }} />
                <YAxis />
                <Tooltip />
                <Line type="monotone" dataKey="completed" stroke="#22c55e" strokeWidth={2} dot={false} name="Completed" />
                <Line type="monotone" dataKey="failed" stroke="#ef4444" strokeWidth={2} dot={false} name="Failed" />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>

        {/* Token Usage */}
        <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-6">
          <h2 className="text-lg font-semibold mb-4">Gemini Token Usage</h2>
          <div className="h-80">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={timeseries?.dates ? timeseries.dates.map((d: string, i: number) => ({
                date: d,
                tokens: timeseries.tokens[i] || 0,
              })) : []}>
                <CartesianGrid strokeDasharray="3 3" />
                <XAxis dataKey="date" tick={{ fontSize: 10 }} />
                <YAxis />
                <Tooltip formatter={(value: number) => [value.toLocaleString(), 'tokens']} />
                <Bar dataKey="tokens" fill="#3b82f6" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        {/* Platform Distribution */}
        <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-6">
          <h2 className="text-lg font-semibold mb-4">Platform Distribution</h2>
          <div className="h-80 flex items-center justify-center">
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie
                  data={[
                    { name: 'TikTok', value: 33 },
                    { name: 'YouTube Shorts', value: 34 },
                    { name: 'Instagram Reels', value: 33 },
                  ]}
                  cx="50%"
                  cy="50%"
                  innerRadius={60}
                  outerRadius={100}
                  paddingAngle={2}
                  dataKey="value"
                  label={({ name, percent }) => `${name} ${(percent * 100).toFixed(0)}%`}
                >
                  {COLORS.map((color, i) => <Cell key={`cell-${i}`} fill={color} />)}
                </Pie>
                <Tooltip />
              </PieChart>
            </ResponsiveContainer>
          </div>
        </div>

        {/* Cost Tracking */}
        <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-6">
          <h2 className="text-lg font-semibold mb-4">Estimated Cost (USD)</h2>
          <div className="h-80">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={timeseries?.dates ? timeseries.dates.map((d: string, i: number) => ({
                date: d,
                cost: timeseries.cost[i] || 0,
              })) : []}>
                <CartesianGrid strokeDasharray="3 3" />
                <XAxis dataKey="date" tick={{ fontSize: 10 }} />
                <YAxis tickFormatter={(value) => `$${value.toFixed(4)}`} />
                <Tooltip formatter={(value: number) => [`$${value.toFixed(4)}`, 'cost']} />
                <Line type="monotone" dataKey="cost" stroke="#f59e0b" strokeWidth={2} dot={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>
    </div>
  )
}

function StatCard({ label, value, icon }: { label: string; value: number | string; icon: React.ReactNode }) {
  return (
    <div className="bg-white rounded-xl shadow-sm border border-gray-100 p-6">
      <div className="flex items-center justify-between">
        <div>
          <p className="text-sm text-gray-500">{label}</p>
          <p className="text-3xl font-bold text-gray-900 mt-1">{value}</p>
        </div>
        <div className="p-3 bg-gray-100 rounded-lg">{icon}</div>
      </div>
    </div>
  )
}