import { useState, useEffect, useMemo } from 'react'
import { api } from '../lib/api'
import { fbAbsoluteUrl } from '../lib/api'
import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer } from 'recharts'
import { Loader2, Clock, XCircle, TrendingUp, TrendingDown, ChevronLeft, ChevronRight, Search, ChevronUp, ChevronDown } from 'lucide-react'
import { format } from 'date-fns'

interface VideoInsight {
  id: string
  title: string
  description: string
  created_time: string
  length: number
  permalink_url: string
  insights: {
    video_views?: number
    video_views_organic?: number
    video_views_unique?: number
    post_engagement?: number
    post_likes?: number
    post_comments?: number
    post_shares?: number
    video_avg_time_watched?: number
    video_view_time?: number
    post_impressions?: number
  }
}

interface FacebookPage {
  id: string
  name: string
  access_token: string
  category?: string
}

export function FacebookInsights() {
  const [pages, setPages] = useState<FacebookPage[]>([])
  const [selectedPageId, setSelectedPageId] = useState<string>('')
  const [videos, setVideos] = useState<VideoInsight[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [timeRange, setTimeRange] = useState(30)
  const [searchQuery, setSearchQuery] = useState('')
  const [sortBy, setSortBy] = useState<'views' | 'engagement' | 'date'>('views')
  const [sortOrder, setSortOrder] = useState<'asc' | 'desc'>('desc')
  const [currentPage, setCurrentPage] = useState(1)
  const [expandedRow, setExpandedRow] = useState<string | null>(null)

  const fetchPages = async () => {
    try {
      const r = await api.get('/api/publish/channels')
      const fbChannels = r.data.channels.filter((c: any) => c.platform === 'facebook')
      setPages(fbChannels)
      if (fbChannels.length > 0 && !selectedPageId) {
        setSelectedPageId(fbChannels[0].id)
      }
    } catch (err) {
      console.error('Failed to load Facebook pages:', err)
      setError('Failed to load Facebook pages')
    }
  }

  const fetchInsights = async (pageId: string) => {
    setLoading(true)
    setError(null)
    try {
      const r = await api.get(`/api/facebook/page-insights`, {
        params: { page_id: pageId, days: timeRange }
      })
      if (r.data.success) {
        setVideos(Array.isArray(r.data.data) ? r.data.data : [])
      } else {
        throw new Error(r.data.detail || 'Failed to fetch insights')
      }
    } catch (err: any) {
      setError(err.message || 'Failed to fetch insights')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    fetchPages()
  }, [])

  useEffect(() => {
    if (selectedPageId) {
      fetchInsights(selectedPageId)
    }
  }, [selectedPageId, timeRange])

const filteredVideos = videos
    .filter(v => !searchQuery || v.title.toLowerCase().includes(searchQuery.toLowerCase()) || (v.description || '').toLowerCase().includes(searchQuery.toLowerCase()))
    .sort((a, b) => {
      const getValue = (v: VideoInsight) => {
        if (sortBy === 'views') return v.insights?.video_views || v.insights?.video_views_organic || 0
        if (sortBy === 'engagement') return (v.insights?.post_likes || 0) + (v.insights?.post_comments || 0) + (v.insights?.post_shares || 0)
        return new Date(v.created_time).getTime()
      }
      const aVal = getValue(a)
      const bVal = getValue(b)
      return sortOrder === 'desc' ? bVal - aVal : aVal - bVal
    })

  const PAGE_SIZE = 10

  const paginatedVideos = filteredVideos.slice(
    (currentPage - 1) * PAGE_SIZE,
    currentPage * PAGE_SIZE
  )

  const totalPages = Math.ceil(filteredVideos.length / PAGE_SIZE)

  const formatNumber = (num: number) => {
    if (num >= 1000000) return (num / 1000000).toFixed(1) + 'M'
    if (num >= 1000) return (num / 1000).toFixed(1) + 'K'
    return num.toString()
  }

  const formatDate = (dateStr: string) => {
    try {
      return format(new Date(dateStr), 'MMM d, yyyy')
    } catch {
      return dateStr
    }
  }

  // Facebook returns the caption in `description`, not `title`, for Reels
  // posted through the video_reels endpoint -- so title is often empty and
  // every row reads "Untitled". The first line of the caption is the label.
  const labelOf = (video: VideoInsight) => {
    const title = (video.title || '').trim()
    if (title) return title
    const desc = (video.description || '').trim()
    if (!desc) return 'Untitled'
    const firstLine = desc.split('\n')[0].trim()
    return firstLine.length > 60 ? firstLine.slice(0, 60) + '...' : firstLine
  }

  const getEngagementRate = (video: VideoInsight) => {
    const views = video.insights?.video_views || video.insights?.video_views_organic || 0
    const engagement = (video.insights?.post_likes || 0) +
                      (video.insights?.post_comments || 0) +
                      (video.insights?.post_shares || 0)
    return views > 0 ? ((engagement / views) * 100).toFixed(1) + '%' : '0%'
  }

  // Retention needs the `read_insights` scope, which the Page token does not
  // carry -- Facebook answers 400 on /insights. A 0 here would read as
  // "nobody watched", which is a different and wrong claim, so it says so.
  const getRetentionRate = (video: VideoInsight) => {
    const watched = video.insights?.video_avg_time_watched
    if (watched === null || watched === undefined) return 'n/a'
    const length = video.length || 1
    return `${((watched / length) * 100).toFixed(1)}%`
  }

  const VideoRow = ({ video }: { video: VideoInsight }) => {
    const isExpanded = expandedRow === video.id
    
    return (
      <>
        <tr className="border-b border-white/5 hover:bg-white/5">
          <td className="font-mono text-sm max-w-[200px] truncate px-3 py-2">
            <a href={video.permalink_url} target="_blank" rel="noopener noreferrer" className="text-blue-400 hover:underline">
              {labelOf(video)}
            </a>
          </td>
          <td className="text-right font-mono text-sm px-3 py-2">
            {formatNumber(video.insights?.video_views || video.insights?.video_views_organic || 0)}
          </td>
          <td className="text-right text-sm px-3 py-2">{video.insights?.post_likes || video.insights?.post_likes || 0}</td>
          <td className="text-right text-sm px-3 py-2">{video.insights?.post_comments || video.insights?.post_comments || 0}</td>
          <td className="text-right text-sm px-3 py-2">{video.insights?.post_shares ?? 'n/a'}</td>
          <td className="text-right text-sm text-green-400 font-medium px-3 py-2">{getEngagementRate(video)}</td>
          <td className="text-right text-sm text-purple-400 px-3 py-2">{getRetentionRate(video)}</td>
          <td className="text-right text-sm px-3 py-2">{formatDate(video.created_time)}</td>
          <td className="text-center px-3 py-2">
            <button
              onClick={() => setExpandedRow(isExpanded ? null : video.id)}
              className="text-xs text-zinc-500 hover:text-zinc-300"
            >
              {isExpanded ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
            </button>
          </td>
        </tr>
        {isExpanded && (
          <tr className="bg-zinc-800/50">
            <td colSpan={9} className="px-3 py-2">
              <div className="py-2 px-4 text-sm">
                <p className="text-zinc-400 mb-2">{video.description || 'No description'}</p>
                <div className="grid grid-cols-2 gap-4 mt-3">
                  <div>
                    <span className="text-zinc-500">Video ID:</span>
                    <span className="text-zinc-300 ml-2 font-mono">{video.id}</span>
                  </div>
                  <div>
                    <span className="text-zinc-500">Length:</span>
                    <span className="text-zinc-300 ml-2">{video.length} seconds</span>
                  </div>
                  <div>
                    <span className="text-zinc-500">Permalink:</span>
                    <a href={fbAbsoluteUrl(video.permalink_url)} target="_blank" rel="noopener noreferrer" className="text-blue-400 hover:underline ml-2 text-xs">
                      View on Facebook
                    </a>
                  </div>
                </div>
              </div>
            </td>
          </tr>
        )}
      </>
    )
  }

  const StatCard = ({ label, value, icon }: { label: string; value: string | number; icon: React.ReactNode }) => (
    <div className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)] p-4">
      <div className="flex items-center justify-between">
        <div>
          <p className="text-sm text-zinc-500">{label}</p>
          <p className="font-display text-xl font-bold tracking-tight text-zinc-100 mt-1">{value}</p>
        </div>
        <div className="p-3 bg-white/5 rounded-lg">{icon}</div>
      </div>
    </div>
  )

  const totalViews = filteredVideos.reduce((sum, v) => sum + (v.insights?.video_views || v.insights?.video_views_organic || 0), 0)
  const totalEngagement = videos.reduce((sum, v) => sum + (v.insights?.post_likes || 0) + (v.insights?.post_comments || 0) + (v.insights?.post_shares || 0), 0)

  // Views by the hour the reel went up. The question this answers is "when
  // should I post", so total views per hour of day, not per date.
  const viewsByHour = useMemo(() => {
    const buckets = new Map<number, { views: number; count: number }>()
    for (let h = 0; h < 24; h++) buckets.set(h, { views: 0, count: 0 })
    for (const v of filteredVideos) {
      if (!v.created_time) continue
      const d = new Date(v.created_time)
      if (Number.isNaN(d.getTime())) continue
      const hour = d.getHours()
      const views = v.insights?.video_views || v.insights?.video_views_organic || 0
      const b = buckets.get(hour)!
      b.views += views
      b.count += 1
    }
    return Array.from(buckets.entries()).map(([hour, b]) => ({
      hour: `${String(hour).padStart(2, '0')}:00`,
      views: b.views,
      avg: b.count ? Math.round(b.views / b.count) : 0,
      count: b.count,
    }))
  }, [filteredVideos])

  const bestHour = useMemo(() => {
    const posted = viewsByHour.filter(h => h.count > 0)
    if (!posted.length) return null
    return posted.reduce((best, h) => (h.avg > best.avg ? h : best), posted[0])
  }, [viewsByHour])

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-display text-xl font-bold tracking-tight text-zinc-100">Facebook Page Insights</h1>
        <p className="text-zinc-500 mt-1">Track video performance across your Facebook Pages</p>
      </div>

      {/* Page Selector */}
      <div className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)] p-4">
        <label className="text-sm font-medium text-zinc-300 mb-2 block">Select Facebook Page</label>
        <select
          value={selectedPageId}
          onChange={(e) => setSelectedPageId(e.target.value)}
          className="w-full max-w-md px-3 py-2 bg-zinc-800 border border-white/10 rounded-lg text-zinc-100 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
        >
          <option value="">Select a Facebook Page</option>
          {pages.map(page => (
            <option key={page.id} value={page.id}>
              {page.name} {page.category ? `(${page.category})` : ''}
            </option>
          ))}
        </select>
        {selectedPageId && (
          <div className="mt-3 flex items-center gap-4 text-sm text-zinc-500">
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={timeRange === 7} onChange={() => setTimeRange(7)} />
              <span>Last 7 days</span>
            </label>
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={timeRange === 30} onChange={() => setTimeRange(30)} />
              <span>Last 30 days</span>
            </label>
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={timeRange === 90} onChange={() => setTimeRange(90)} />
              <span>Last 90 days</span>
            </label>
          </div>
        )}
      </div>

      {error && (
        <div className="bg-red-500/20 border border-red-500/30 text-red-400 px-4 py-3 rounded-xl">
          {error}
        </div>
      )}

      {selectedPageId && (
        <>
          {/* Filters and Controls */}
          <div className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)] p-4 flex flex-wrap gap-4 items-center">
            <div className="relative flex-1 min-w-[200px]">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-zinc-500 size-4" />
              <input
                type="text"
                placeholder="Search videos..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                className="w-full pl-10 pr-4 py-2 bg-zinc-800 border border-white/10 rounded-lg text-zinc-100 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
              />
            </div>
            <div className="flex items-center gap-2">
              <select
                value={sortBy}
                onChange={(e) => setSortBy(e.target.value as 'views' | 'engagement' | 'date')}
                className="px-3 py-1.5 bg-zinc-800 border border-white/10 rounded-lg text-sm text-zinc-100 focus:outline-none focus:ring-2 focus:ring-blue-500"
              >
                <option value="views">Views</option>
                <option value="engagement">Engagement</option>
                <option value="date">Date</option>
              </select>
              <button
                onClick={() => setSortOrder(sortOrder === 'asc' ? 'desc' : 'asc')}
                className="p-2 bg-zinc-800 border border-white/10 rounded-lg hover:bg-zinc-700"
                title="Toggle sort order"
              >
                {sortOrder === 'desc' ? <TrendingDown size={14} /> : <TrendingUp size={14} />}
              </button>
            </div>
          </div>

          {loading ? (
            <div className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)] p-6">
              <div className="flex items-center justify-center h-64">
                <Loader2 className="w-8 h-8 text-blue-400 animate-spin" />
                <span className="ml-3 text-zinc-400">Loading video insights...</span>
              </div>
            </div>
          ) : videos.length === 0 ? (
            <div className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)] p-12 text-center">
              <XCircle className="w-12 h-12 text-red-400 mx-auto mb-3" />
              <p className="text-zinc-400">No videos found for this page</p>
              <p className="text-xs text-zinc-600 mt-1">Try adjusting the time range or check if videos exist on this page</p>
            </div>
          ) : (
            <>
              {/* Summary Cards */}
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 mb-6">
                <StatCard
                  label="Total Views"
                  value={formatNumber(totalViews)}
                  icon={<TrendingUp className="w-6 h-6 text-blue-400" />}
                />
                <StatCard
                  label="Total Engagement"
                  value={totalEngagement.toLocaleString()}
                  icon={<TrendingUp className="w-6 h-6 text-emerald-400" />}
                />
                <StatCard
                  label="Total Videos"
                  value={filteredVideos.length}
                  icon={<Clock className="w-6 h-6 text-purple-400" />}
                />
              </div>

              {/* Views by upload hour */}
              <div className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)] p-4">
                <div className="flex items-baseline justify-between mb-1">
                  <h2 className="font-display text-base font-semibold tracking-tight text-zinc-100">
                    Views by upload hour
                  </h2>
                  {bestHour && (
                    <span className="text-xs text-zinc-500">
                      Best hour: <span className="text-emerald-400 font-medium">{bestHour.hour}</span>
                      {" "}· avg {bestHour.avg.toLocaleString()} views · {bestHour.count} reels
                    </span>
                  )}
                </div>
                <p className="text-xs text-zinc-500 mb-3">
                  Totals per hour of day. The tallest bar is the hour your uploads perform best overall.
                </p>
                <div style={{ height: 220 }}>
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={viewsByHour} margin={{ top: 4, right: 8, left: 0, bottom: 0 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#27272a" vertical={false} />
                      <XAxis
                        dataKey="hour"
                        stroke="#71717a"
                        fontSize={10}
                        interval={2}
                        tickLine={false}
                      />
                      <YAxis stroke="#71717a" fontSize={10} tickLine={false} width={44} />
                      <Tooltip
                        contentStyle={{
                          background: "#18181b",
                          border: "1px solid rgba(255,255,255,0.1)",
                          borderRadius: 12,
                          fontSize: 12,
                          color: "#e4e4e7",
                        }}
                        formatter={(value: any) => [
                          `${Number(value).toLocaleString()} views`,
                          "Views",
                        ]}
                        labelStyle={{ color: "#a1a1aa" }}
                      />
                      <Bar
                        dataKey="views"
                        fill="#3b82f6"
                        radius={[4, 4, 0, 0]}
                        maxBarSize={28}
                      />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </div>

              {/* Video Table */}
              <div className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)] overflow-hidden">
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead className="bg-zinc-800/50">
                      <tr className="text-xs text-zinc-400 uppercase tracking-wider">
                        <th className="w-[30%] text-left px-3 py-2 font-medium">Video</th>
                        <th className="text-right px-3 py-2 font-medium">Views</th>
                        <th className="text-right px-3 py-2 font-medium">Likes</th>
                        <th className="text-right px-3 py-2 font-medium">Comments</th>
                        <th className="text-right px-3 py-2 font-medium">Shares</th>
                        <th className="text-right px-3 py-2 font-medium">Engagement</th>
                        <th className="text-right px-3 py-2 font-medium">Retention</th>
                        <th className="w-24 text-right px-3 py-2 font-medium">Date</th>
                        <th className="w-12 text-center px-3 py-2"></th>
                      </tr>
                    </thead>
                    <tbody>
                      {paginatedVideos.map((video) => (
                        <VideoRow key={video.id} video={video} />
                      ))}
                      {paginatedVideos.length === 0 && (
                        <tr>
                          <td colSpan={9} className="text-center text-zinc-500 py-8">No videos found</td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                </div>

                {/* Pagination */}
                {totalPages > 1 && (
                  <div className="flex items-center justify-center gap-2 mt-4 px-4 pb-4">
                    <button
                      onClick={() => setCurrentPage(p => Math.max(1, p - 1))}
                      disabled={currentPage === 1}
                      className="px-3 py-1.5 bg-zinc-800 border border-white/10 rounded-lg text-sm text-zinc-300 hover:bg-zinc-700 disabled:opacity-50 disabled:cursor-not-allowed"
                    >
                      <ChevronLeft size={14} />
                    </button>
                    <span className="px-3 text-sm text-zinc-400">
                      Page {currentPage} of {totalPages}
                    </span>
                    <button
                      onClick={() => setCurrentPage(p => Math.min(totalPages, p + 1))}
                      disabled={currentPage === totalPages}
                      className="px-3 py-1.5 bg-zinc-800 border border-white/10 rounded-lg text-sm text-zinc-300 hover:bg-zinc-700 disabled:opacity-50 disabled:cursor-not-allowed"
                    >
                      <ChevronRight size={14} />
                    </button>
                  </div>
                )}
              </div>
            </>
          )}
        </>
      )}
    </div>
  )
}