import { useCallback, useEffect, useState } from 'react'
import { Megaphone, Plug, RefreshCw, Trash2, ExternalLink, KeyRound, ShieldCheck, CheckCircle2, ChevronRight, AlertTriangle } from 'lucide-react'
import { publishApi } from '../lib/api'
import type { Channel } from '../types'

interface PlatformMeta {
  label: string
  notes: string[]
}

const ORDER = ['youtube', 'tiktok', 'instagram', 'facebook']

// One row of the Facebook connect wizard.
type Step = 'intro' | 'token' | 'pages' | 'pagetoken' | 'yt-token' | 'ytpagetoken' | 'done'

interface FbPage {
  id: string
  name: string
  category: string
  token: string
}

const GRAPH_EXPLORER = 'https://developers.facebook.com/tools/explorer/'
const APP_DASHBOARD = 'https://developers.facebook.com/apps/'
const REEL_DOCS = 'https://developers.facebook.com/docs/video-api/guides/reels-publishing'
const GOOGLE_CLOUD_CONSOLE = 'https://console.cloud.google.com/'
const GOOGLE_OAUTH_CONSENT = 'https://console.cloud.google.com/apis/credentials/consent'

// A dead refresh token cannot be retried into life: Google answers
// invalid_grant and the only fix is a fresh authorization. The stored error
// text says which of those this is, so the row can offer the right action.
function needsReconnect(c: Channel): boolean {
  const e = (c.last_error || '').toLowerCase()
  return e.includes('reconnect') || e.includes('invalid_grant')
    || e.includes('expired') || e.includes('revoked')
    || e.includes('401') || e.includes('unauthori')
}

export function Channels() {
  const [channels, setChannels] = useState<Channel[]>([])
  const [platforms, setPlatforms] = useState<Record<string, PlatformMeta>>({
    youtube: { label: 'YouTube', notes: ['OAuth via Google Cloud', 'Uploads to YouTube Shorts'] },
    tiktok: { label: 'TikTok', notes: ['OAuth via TikTok', 'Uploads to TikTok'] },
    instagram: { label: 'Instagram', notes: ['OAuth via Instagram', 'Uploads to Reels'] },
    facebook: { label: 'Facebook', notes: ['OAuth via Meta', 'Uploads to Reels'] },
  })
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState<string | null>(null)
  const [notice, setNotice] = useState<{ tone: 'ok' | 'err'; text: string } | null>(null)

  // Facebook connect wizard state. Kept here rather than in a modal so the
  // steps remain on screen while the user switches to Graph Explorer and back.
  const [wizard, setWizard] = useState(false)
  const [step, setStep] = useState<Step>('intro')
  const [userToken, setUserToken] = useState('')
  const [appId, setAppId] = useState('')
  const [appSecret, setAppSecret] = useState('')
  const [pages, setPages] = useState<FbPage[]>([])
  const [chosen, setChosen] = useState<string>('')
  const [label, setLabel] = useState('')

  // YouTube connect wizard state
  const [ytToken, setYtToken] = useState('')
  const [ytAppId, setYtAppId] = useState('')
  const [ytAppSecret, setYtAppSecret] = useState('')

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
    const q = new URLSearchParams(window.location.search)
    if (q.get('connected')) {
      const requeued = Number(q.get('requeued') || 0)
      setNotice({
        tone: 'ok',
        text: requeued > 0
          ? `Channel connected — ${requeued} upload${requeued === 1 ? '' : 's'} that failed while the token was dead ${requeued === 1 ? 'is' : 'are'} queued again`
          : 'Channel connected',
      })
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

  // ---- Facebook connect wizard -------------------------------------------

  const openWizard = () => {
    setWizard(true); setStep('intro')
    setUserToken(''); setAppId(''); setAppSecret('')
    setPages([]); setChosen(''); setLabel(''); setNotice(null)
  }

  const findPages = async () => {
    if (!userToken.trim()) { setNotice({ tone: 'err', text: 'Paste a user access token first' }); return }
    setBusy('fb-find')
    try {
      const r = await publishApi.facebookPrepare(userToken.trim(), appId.trim(), appSecret.trim())
      setPages(r.data.pages)
      setChosen(r.data.pages[0]?.id ?? '')
      setStep('pages')
      setNotice({ tone: 'ok', text: r.data.long_lived
        ? 'Token exchanged for a long-lived one (about 60 days)'
        : `Found ${r.data.pages.length} Page${r.data.pages.length === 1 ? '' : 's'}` })
    } catch (e: any) {
      setNotice({ tone: 'err', text: e?.response?.data?.detail ?? 'Could not list Pages' })
    } finally { setBusy(null) }
  }

  const savePage = async () => {
    const page = pages.find(p => p.id === chosen)
    if (!page) return
    setBusy('fb-save')
    try {
      await publishApi.connectManual({
        platform: 'facebook',
        label: label.trim() || page.name,
        access_token: page.token,
        account_id: page.id,
        app_id: appId.trim() || undefined,
        app_secret: appSecret.trim() || undefined,
      })
      setWizard(false)
      setNotice({ tone: 'ok', text: `Connected ${page.name}` })
      load()
    } catch (e: any) {
      setNotice({ tone: 'err', text: e?.response?.data?.detail ?? 'Save failed' })
    } finally { setBusy(null) }
  }

  const saveYtToken = async () => {
    if (!ytToken.trim()) {
      setNotice({ tone: 'err', text: 'Paste the YouTube user access token' })
      return
    }
    setBusy('yt-save')
    try {
      await publishApi.connectManual({
        platform: 'youtube',
        label: 'YouTube Channel',
        access_token: ytToken.trim(),
        account_id: 'auto', // Backend will resolve channel ID from token
        app_id: ytAppId.trim() || undefined,
        app_secret: ytAppSecret.trim() || undefined,
      })
      setWizard(false)
      setNotice({ tone: 'ok', text: 'YouTube channel connected — videos will upload automatically' })
      load()
    } catch (e: any) {
      setNotice({ tone: 'err', text: e?.response?.data?.detail ?? 'Save failed' })
    } finally { setBusy(null) }
  }

  const verify = async (id: string) => {
    setBusy(id)
    try {
      const r = await publishApi.verifyChannel(id)
      setNotice({ tone: 'ok', text: `Verified: ${r.data.name}` })
      load()
    } catch (e: any) {
      setNotice({ tone: 'err', text: e?.response?.data?.detail ?? 'Verification failed' })
    } finally { setBusy(null) }
  }

  return (
    <div className="space-y-4">
      <div className="flex items-start justify-between">
        <div>
          <h1 className="font-display text-xl font-bold tracking-tight text-zinc-100 flex items-center gap-2">
            <Megaphone size={22} /> Channels
          </h1>
          <p className="text-sm text-zinc-500">Connect accounts once — every finished video then posts automatically</p>
        </div>
        <button onClick={openWizard} disabled={busy !== null}
          className="inline-flex items-center gap-1.5 px-3.5 py-2 text-sm bg-black text-white rounded-lg hover:bg-black disabled:opacity-50">
          <Plug size={15} /> Connect Facebook Page
        </button>
      </div>

      {notice && (
        <div className={notice.tone === 'ok'
          ? 'px-4 py-2.5 rounded-lg border border-green-200 bg-emerald-500/10 text-sm text-green-800'
          : 'px-4 py-2.5 rounded-lg border border-red-500/30 bg-red-500/10 text-sm text-red-800'}>
          {notice.text}
        </div>
      )}

      {/* ---- Connect wizard ---- */}
      {wizard && (
        <div className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)] p-5 space-y-4">
          <h2 className="text-sm font-semibold text-zinc-200">Connect a Facebook Page</h2>

          {step === 'intro' && (
            <div className="space-y-3 text-sm text-zinc-400">
              <ol className="list-decimal ml-5 space-y-1.5">
                <li>Create a Facebook app at <a className="text-black" href={APP_DASHBOARD} target="_blank" rel="noreferrer">developers.facebook.com/apps</a> — type <b>Business</b> or <b>None</b>.</li>
                <li>In that app add the <b>Facebook Login</b> product.</li>
                <li>Generate a token in <a className="text-black" href={GRAPH_EXPLORER} target="_blank" rel="noreferrer">Graph API Explorer</a> with the permissions
                  <code className="bg-white/5 px-1 rounded mx-1">pages_manage_posts</code>,
                  <code className="bg-white/5 px-1 rounded mx-1">pages_read_engagement</code> and
                  <code className="bg-white/5 px-1 rounded mx-1">pages_show_list</code>.</li>
                <li>Paste that token below. The app id and secret are optional — they are only used to trade the 1-hour token for a ~60-day one.</li>
              </ol>
              <p className="text-xs text-zinc-500">The Page must be a <b>Page</b>, not a personal profile. <a className="text-black" href={REEL_DOCS} target="_blank" rel="noreferrer">Reels publishing docs</a></p>
              <div className="flex gap-2 flex-wrap">
                <button onClick={() => setStep('token')}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 text-sm bg-black text-white rounded-lg hover:bg-black">
                  I have a user token <ChevronRight size={14} />
                </button>
                <button onClick={() => setStep('pagetoken')}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 text-sm border border-white/15 rounded-lg hover:bg-white/5">
                  I have a Page Access Token
                </button>
              </div>
              <p className="text-xs text-zinc-600">
                The Page-token route needs the Pages use case added to your app. If Graph API
                Explorer does not offer <code className="bg-white/5 px-1 rounded">pages_manage_posts</code>,
                use the Page-token route instead — it posts straight from the token you already hold.
              </p>
            </div>
          )}

          {step === 'token' && (
            <div className="space-y-3">
              <label className="block">
                <span className="text-xs font-medium text-zinc-400">User access token</span>
                <textarea value={userToken} onChange={e => setUserToken(e.target.value)} rows={3}
                  placeholder="EAAB…"
                  className="mt-1 w-full px-2.5 py-2 text-sm bg-zinc-800 border border-white/15 rounded-lg font-mono" />
              </label>
              <div className="grid grid-cols-2 gap-3">
                <label className="block">
                  <span className="text-xs font-medium text-zinc-400">App ID <span className="text-zinc-600">(optional)</span></span>
                  <input value={appId} onChange={e => setAppId(e.target.value)}
                    className="mt-1 w-full px-2.5 py-1.5 text-sm bg-zinc-800 border border-white/15 rounded-lg" />
                </label>
                <label className="block">
                  <span className="text-xs font-medium text-zinc-400">App secret <span className="text-zinc-600">(optional)</span></span>
                  <input type="password" value={appSecret} onChange={e => setAppSecret(e.target.value)}
                    className="mt-1 w-full px-2.5 py-1.5 text-sm bg-zinc-800 border border-white/15 rounded-lg" />
                </label>
              </div>
              <div className="flex gap-2">
                <button onClick={findPages} disabled={busy !== null}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 text-sm bg-black text-white rounded-lg hover:bg-black disabled:opacity-50">
                  {busy === 'fb-find' ? <RefreshCw size={14} className="animate-spin" /> : <ShieldCheck size={14} />}
                  Find my Pages
                </button>
                <button onClick={() => setStep('intro')} className="px-3 py-2 text-sm border border-white/15 rounded-lg">Back</button>
              </div>
            </div>
          )}

          {step === 'pages' && (
            <div className="space-y-3">
              <label className="block">
                <span className="text-xs font-medium text-zinc-400">Page</span>
                <select value={chosen} onChange={e => setChosen(e.target.value)}
                  className="mt-1 w-full px-2.5 py-1.5 text-sm bg-zinc-800 border border-white/15 rounded-lg">
                  {pages.map(p => (
                    <option key={p.id} value={p.id}>{p.name}{p.category ? ` (${p.category})` : ''} — {p.id}</option>
                  ))}
                </select>
              </label>
              <label className="block">
                <span className="text-xs font-medium text-zinc-400">Label <span className="text-zinc-600">(optional — defaults to the Page name)</span></span>
                <input value={label} onChange={e => setLabel(e.target.value)}
                  className="mt-1 w-full px-2.5 py-1.5 text-sm bg-zinc-800 border border-white/15 rounded-lg" />
              </label>
              <div className="flex gap-2">
                <button onClick={savePage} disabled={busy !== null}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 text-sm bg-black text-white rounded-lg hover:bg-black disabled:opacity-50">
                  {busy === 'fb-save' ? <RefreshCw size={14} className="animate-spin" /> : <KeyRound size={14} />}
                  Connect this Page
                </button>
                <button onClick={() => setStep('token')} className="px-3 py-2 text-sm border border-white/15 rounded-lg">Back</button>
              </div>
            </div>
          )}

          {step === 'yt-token' && (
            <div className="space-y-3">
              <label className="block">
                <span className="text-xs font-medium text-zinc-400">User access token</span>
                <textarea value={ytToken} onChange={e => setYtToken(e.target.value)} rows={3}
                  placeholder="ya29.a0AfH6SMC..."
                  className="mt-1 w-full px-2.5 py-2 text-sm bg-zinc-800 border border-white/15 rounded-lg font-mono" />
              </label>
              <div className="grid grid-cols-2 gap-3">
                <label className="block">
                  <span className="text-xs font-medium text-zinc-400">Client ID <span className="text-zinc-600">(optional)</span></span>
                  <input value={ytAppId} onChange={e => setYtAppId(e.target.value)}
                    className="mt-1 w-full px-2.5 py-1.5 text-sm bg-zinc-800 border border-white/15 rounded-lg" />
                </label>
                <label className="block">
                  <span className="text-xs font-medium text-zinc-400">Client secret <span className="text-zinc-600">(optional)</span></span>
                  <input type="password" value={ytAppSecret} onChange={e => setYtAppSecret(e.target.value)}
                    className="mt-1 w-full px-2.5 py-1.5 text-sm bg-zinc-800 border border-white/15 rounded-lg" />
                </label>
              </div>
              <div className="flex gap-2">
                <button onClick={saveYtToken} disabled={busy !== null}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 text-sm bg-black text-white rounded-lg hover:bg-black disabled:opacity-50">
                  {busy === 'yt-save' ? <RefreshCw size={14} className="animate-spin" /> : <KeyRound size={14} />}
                  Connect YouTube Channel
                </button>
                <button onClick={() => setStep('intro')} className="px-3 py-2 text-sm border border-white/15 rounded-lg">Back</button>
              </div>
            </div>
          )}

          <p className="text-xs text-zinc-500 flex items-center gap-1">
            <AlertTriangle size={12} /> Tokens are stored encrypted in the local database and are never sent anywhere except Facebook.
          </p>
        </div>
      )}

      {/* ---- YouTube connect info (static) ---- */}
      <div className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)] p-5 space-y-4">
        <h2 className="text-sm font-semibold text-zinc-200">Connect a YouTube Channel</h2>
        <div className="space-y-3 text-sm text-zinc-400">
          <ol className="list-decimal ml-5 space-y-1.5">
            <li>Create a Google Cloud project at <a className="text-black" href={GOOGLE_CLOUD_CONSOLE} target="_blank" rel="noreferrer">Google Cloud Console</a> — type <b>YouTube Data API v3</b> in the API library and enable it.</li>
            <li>In that app add the <b>OAuth 2.0 Client ID</b> (Web application). Set authorized redirect URI to <code className="bg-white/5 px-1 rounded">{window.location.origin}/api/publish/oauth2callback/google</code>.</li>
            <li>Generate a token in <a className="text-black" href="https://developers.google.com/oauthplayground/" target="_blank" rel="noreferrer">OAuth 2.0 Playground</a> with the scopes:
              <code className="bg-white/5 px-1 rounded mx-1">https://www.googleapis.com/auth/youtube.upload</code>,
              <code className="bg-white/5 px-1 rounded mx-1">https://www.googleapis.com/auth/youtube.readonly</code>.
            </li>
            <li>Paste that token below. The app id and secret are optional — they are only used to trade the 1-hour token for a ~60-day one.</li>
          </ol>
          <p className="text-xs text-zinc-600">The YouTube channel must be a <b>Brand Account</b>, not a personal account. <a className="text-black" href="https://support.google.com/youtube/answer/1646861" target="_blank" rel="noreferrer">Brand Account help</a></p>
          <div className="rounded-lg border border-amber-500/25 bg-amber-500/10 px-3 py-2 text-xs text-amber-200/90 space-y-1">
            <p className="font-medium text-amber-200">Why YouTube connections stop after a while</p>
            <p>
              If the Google OAuth consent screen is still in <b>Testing</b>, Google expires the
              refresh token after <b>7 days</b>, and every upload then fails with
              <code className="bg-black/30 px-1 rounded">invalid_grant</code>. Publish the app once at
              <a className="underline ml-1" href={GOOGLE_OAUTH_CONSENT} target="_blank" rel="noreferrer">OAuth consent screen → Publish app</a>
              so the connection keeps working; you may still see an “unverified app” warning, which is fine for your own channel.
            </p>
          </div>
        </div>
      </div>

      {/* ---- Platform cards (OAuth still available) ---- */}
      {loading ? (
        <p className="p-8 text-center text-sm text-zinc-500">Loading…</p>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {ORDER.filter(p => platforms[p]).map(p => {
            const meta = platforms[p]
            const mine = channels.filter(c => c.platform === p)
            return (
              <div key={p} className="bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)] p-5">
                <div className="flex items-center justify-between mb-2">
                  <h2 className="text-sm font-semibold text-zinc-200">{meta.label}</h2>
                  <button onClick={() => connect(p)} disabled={busy !== null}
                          className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs bg-black text-white rounded-lg hover:bg-black disabled:opacity-50">
                    {busy === p ? <RefreshCw size={13} className="animate-spin" /> : <Plug size={13} />}
                    Connect by OAuth
                  </button>
                </div>
                <ul className="text-xs text-zinc-500 list-disc ml-4 mb-3 space-y-0.5">
                  {meta.notes.map((n, i) => <li key={i}>{n}</li>)}
                </ul>
                {mine.length === 0 ? (
                  <p className="text-xs text-zinc-500">No accounts connected.</p>
                ) : mine.map(c => (
                  <div key={c.id} className="flex items-center gap-2 py-1.5 border-t border-white/10 text-sm">
                    <span className={`w-2 h-2 rounded-full ${c.active && c.connected ? 'bg-emerald-500' : 'bg-gray-300'}`} />
                    <span className="font-medium text-zinc-200">{c.label}</span>
                    {c.connected
                      ? <CheckCircle2 size={13} className="text-emerald-500" />
                      : <span className="text-xs text-amber-400">(incomplete)</span>}
                    {c.last_error && <span className="text-xs text-red-400 truncate max-w-xs" title={c.last_error}>{c.last_error}</span>}
                    <span className="flex-1" />
                    {needsReconnect(c) && (
                      <button onClick={() => connect(c.platform)} disabled={busy !== null}
                              title="Authorize this account again — the saved token was revoked or expired"
                              className="inline-flex items-center gap-1 px-2 py-0.5 text-xs rounded-md border border-amber-500/40 text-amber-300 bg-amber-500/10 hover:bg-amber-500/20 disabled:opacity-50">
                        <Plug size={11} /> Reconnect
                      </button>
                    )}
                    <button onClick={() => verify(c.id)} disabled={busy === c.id}
                            title="Check the token still works"
                            className="text-xs text-zinc-500 hover:text-zinc-200 disabled:opacity-50">
                      {busy === c.id ? '…' : 'Verify'}
                    </button>
                    <button onClick={async () => {
                      await publishApi.toggleChannel(c.id, !c.active); load()
                    }} className="text-xs text-zinc-500 hover:text-zinc-200">
                      {c.active ? 'Pause' : 'Resume'}
                    </button>
                    <button onClick={async () => {
                      if (confirm(`Disconnect ${c.label}?`)) { await publishApi.removeChannel(c.id); load() }
                    }} className="p-1 text-zinc-500 hover:text-red-400">
                      <Trash2 size={14} />
                    </button>
                  </div>
                ))}
              </div>
            )
          })}
        </div>
      )}

      <p className="text-xs text-zinc-500 flex items-center gap-1">
        <ExternalLink size={12} />
        Facebook Pages can be connected from the button above without any <code className="bg-white/5 px-1 rounded">.env</code> keys.
        OAuth is still available for the other platforms.
      </p>
    </div>
  )
}
