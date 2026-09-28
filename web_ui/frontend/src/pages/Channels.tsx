import { useCallback, useEffect, useState } from 'react'
import { Megaphone, Plug, RefreshCw, Trash2, ExternalLink } from 'lucide-react'
import { publishApi } from '../lib/api'
import type { Channel } from '../types'

interface PlatformMeta {
  label: string
  notes: string[]
}

const ORDER = ['youtube', 'tiktok', 'instagram', 'facebook']

export function Channels() {
  const [channels, setChannels] = useState<Channel[]>([])
  const [platforms, setPlatforms] = useState<Record<string, PlatformMeta>>({})
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState<string | null>(null)
  const [notice, setNotice] = useState<{ tone: 'ok' | 'err'; text: string } | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const r = await publishApi.channels()
      setChannels(r.data.channels)
      setPlatforms(r.data.platforms)
    } catch {
      setNotice({ tone: 'err', text: 'Could not load channels' })
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])
  useEffect(() => {
    const q = new URLSearchParams(window.location.search).get('connected')
    if (q) {
      setNotice({ tone: 'ok', text: 'Channel connected' })
      window.history.replaceState({}, '', '/channels')
      load()
    }
  }, [load])

  const connect = async (platform: string) => {
    setBusy(platform)
    try {
      const r = await publishApi.oauthUrl(platform)
      window.location.href = r.data.url
    } catch (e: any) {
      setNotice({ tone: 'err', text: e?.response?.data?.detail ?? 'Connect failed' })
      setBusy(null)
    }
  }

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-bold text-gray-900 flex items-center gap-2">
          <Megaphone size={22} /> Channels
        </h1>
        <p className="text-sm text-gray-500">Connect platform accounts once — every video can then post in one click</p>
      </div>

      {notice && (
        <div className={notice.tone === 'ok'
          ? 'px-4 py-2.5 rounded-lg border border-green-200 bg-green-50 text-sm text-green-800'
          : 'px-4 py-2.5 rounded-lg border border-red-200 bg-red-50 text-sm text-red-800'}>
          {notice.text}
        </div>
      )}

      {loading ? (
        <p className="p-8 text-center text-sm text-gray-500">Loading…</p>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {ORDER.filter(p => platforms[p]).map(p => {
            const meta = platforms[p]
            const mine = channels.filter(c => c.platform === p)
            return (
              <div key={p} className="bg-white rounded-xl border border-gray-200 shadow-sm p-5">
                <div className="flex items-center justify-between mb-2">
                  <h2 className="text-sm font-semibold text-gray-800">{meta.label}</h2>
                  <button onClick={() => connect(p)} disabled={busy !== null}
                          className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs bg-gray-900 text-white rounded-lg hover:bg-black disabled:opacity-50">
                    {busy === p ? <RefreshCw size={13} className="animate-spin" /> : <Plug size={13} />}
                    Connect account
                  </button>
                </div>
                <ul className="text-xs text-gray-500 list-disc ml-4 mb-3 space-y-0.5">
                  {meta.notes.map((n, i) => <li key={i}>{n}</li>)}
                </ul>
                {mine.length === 0 ? (
                  <p className="text-xs text-gray-400">No accounts connected.</p>
                ) : mine.map(c => (
                  <div key={c.id} className="flex items-center gap-2 py-1.5 border-t border-gray-100 text-sm">
                    <span className={`w-2 h-2 rounded-full ${c.active && c.connected ? 'bg-green-500' : 'bg-gray-300'}`} />
                    <span className="font-medium text-gray-800">{c.label}</span>
                    {!c.connected && <span className="text-xs text-amber-600">(incomplete)</span>}
                    {c.last_error && <span className="text-xs text-red-600 truncate max-w-xs" title={c.last_error}>{c.last_error}</span>}
                    <span className="flex-1" />
                    <button onClick={async () => {
                      await publishApi.toggleChannel(c.id, !c.active); load()
                    }} className="text-xs text-gray-500 hover:text-gray-800">
                      {c.active ? 'Pause' : 'Resume'}
                    </button>
                    <button onClick={async () => {
                      if (confirm(`Disconnect ${c.label}?`)) { await publishApi.removeChannel(c.id); load() }
                    }} className="p-1 text-gray-400 hover:text-red-600">
                      <Trash2 size={14} />
                    </button>
                  </div>
                ))}
              </div>
            )
          })}
        </div>
      )}

      <p className="text-xs text-gray-400 flex items-center gap-1">
        <ExternalLink size={12} />
        Posting needs each provider's app approval/keys in <code className="bg-gray-100 px-1 rounded">.env</code> —
        see the setup checklist for links.
      </p>
    </div>
  )
}
