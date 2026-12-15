import { useEffect, useState } from 'react'
import { Outlet, NavLink, useLocation } from 'react-router-dom'
import {
  Clapperboard, LayoutDashboard, ListVideo, Lightbulb, Megaphone, Download,
  Palette, BarChart3, Settings, Menu, X, AudioLines, Mic2,
} from 'lucide-react'
import { clsx } from 'clsx'

const navItems = [
  { path: '/', label: 'Dashboard', icon: LayoutDashboard },
  { path: '/topics', label: 'Topics', icon: ListVideo },
  { path: '/downloads', label: 'Downloads', icon: Download },
  { path: '/suggestions', label: 'Ideas', icon: Lightbulb },
  { path: '/voices', label: 'Voices', icon: AudioLines },
  { path: '/voice-cloning', label: 'Voice Cloning', icon: Mic2 },
  { path: '/channels', label: 'Channels', icon: Megaphone },
  { path: '/facebook-insights', label: 'FB Insights', icon: BarChart3 },
  { path: '/style-bibles', label: 'Style Bibles', icon: Palette },
  { path: '/analytics', label: 'Analytics', icon: BarChart3 },
  { path: '/settings', label: 'Settings', icon: Settings },
]

function Nav({ onNavigate }: { onNavigate?: () => void }) {
  const link = ({ isActive }: { isActive: boolean }) => clsx(
    'group flex items-center gap-3 px-3 py-2 rounded-lg text-sm transition-colors',
    isActive
      ? 'bg-amber-400/10 text-amber-300 font-medium'
      : 'text-zinc-400 hover:bg-white/5 hover:text-zinc-100',
  )
  return (
    <nav className="flex-1 p-3 space-y-0.5 overflow-y-auto">
      <p className="px-3 pt-2 pb-1.5 text-[10px] font-semibold uppercase tracking-[0.15em] text-zinc-600">
        Produce
      </p>
      {navItems.slice(0, 6).map((item) => (
        <NavLink key={item.path} to={item.path} className={link} onClick={onNavigate}>
          <item.icon className="w-[18px] h-[18px] opacity-80 shrink-0" />
          {item.label}
        </NavLink>
      ))}
      <p className="px-3 pt-4 pb-1.5 text-[10px] font-semibold uppercase tracking-[0.15em] text-zinc-600">
        Configure
      </p>
      {navItems.slice(6).map((item) => (
        <NavLink key={item.path} to={item.path} className={link} onClick={onNavigate}>
          <item.icon className="w-[18px] h-[18px] opacity-80 shrink-0" />
          {item.label}
        </NavLink>
      ))}
    </nav>
  )
}

function Brand() {
  return (
    <div className="flex items-center gap-2.5">
      <span className="flex items-center justify-center w-9 h-9 rounded-xl bg-amber-400 text-zinc-950 shrink-0">
        <Clapperboard size={18} />
      </span>
      <div>
        <h1 className="font-display text-lg font-bold leading-none tracking-tight">AI Reel</h1>
        <p className="text-[11px] text-zinc-500 mt-1 tracking-widest uppercase">Shorts Studio</p>
      </div>
    </div>
  )
}

const FOOTNOTE =
  'GPU renders, captions & publishing run locally on this machine.'

/**
 * The sidebar is a permanent 240px column from `lg` up, and a slide-in drawer
 * below it. A fixed column was there before and it cost a phone almost the
 * whole screen: 240px of navigation beside a 390px viewport leaves 150px of
 * content, so every table below had to be unusable rather than merely narrow.
 */
export function Layout() {
  const [open, setOpen] = useState(false)
  const { pathname } = useLocation()

  // Close the drawer on navigation. Without this it stays open over the page
  // you just asked for, which on a phone covers the thing you tapped.
  useEffect(() => { setOpen(false) }, [pathname])

  // Lock the page behind the drawer so the content cannot scroll out from
  // under it.
  useEffect(() => {
    document.body.style.overflow = open ? 'hidden' : ''
    return () => { document.body.style.overflow = '' }
  }, [open])

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false) }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open])

  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-100">
      {/* Phone bar. lg:hidden, so it costs the desktop nothing. */}
      <header className="lg:hidden sticky top-0 z-40 flex items-center gap-3 px-4 h-14 bg-zinc-950/90 backdrop-blur border-b border-white/10">
        <button
          onClick={() => setOpen(true)}
          className="p-2 -ml-2 rounded-lg text-zinc-300 hover:bg-white/5"
          aria-label="Open navigation"
          aria-expanded={open}
        >
          <Menu size={20} />
        </button>
        <div className="flex items-center gap-2.5">
          <span className="flex items-center justify-center w-7 h-7 rounded-lg bg-amber-400 text-zinc-950">
            <Clapperboard size={15} />
          </span>
          <span className="font-display font-bold tracking-tight">AI Reel</span>
        </div>
      </header>

      {/* Scrim. Tapping it closes, which is the expected way out on a phone. */}
      {open && (
        <div
          className="lg:hidden fixed inset-0 z-40 bg-black/60 backdrop-blur-sm"
          onClick={() => setOpen(false)}
          aria-hidden="true"
        />
      )}

      <aside
        className={clsx(
          'fixed z-50 inset-y-0 left-0 w-60 bg-zinc-900/60 backdrop-blur border-r border-white/10 flex flex-col',
          'transition-transform duration-200 ease-out',
          open ? 'translate-x-0' : '-translate-x-full lg:translate-x-0',
        )}
      >
        <div className="px-5 pt-6 pb-5 border-b border-white/10 flex items-center justify-between">
          <Brand />
          <button
            onClick={() => setOpen(false)}
            className="lg:hidden p-1.5 -mr-1.5 rounded-lg text-zinc-400 hover:bg-white/5"
            aria-label="Close navigation"
          >
            <X size={18} />
          </button>
        </div>

        <Nav onNavigate={() => setOpen(false)} />

        <div className="p-4 border-t border-white/10">
          <div className="rounded-xl bg-gradient-to-br from-violet-500/15 to-amber-400/10 border border-white/10 p-3">
            <p className="text-[11px] text-zinc-400 leading-snug">{FOOTNOTE}</p>
          </div>
        </div>
      </aside>

      {/* No left margin below lg: the drawer floats over the content instead,
          so a phone gets the full width. */}
      <main className="lg:ml-60 min-h-screen">
        <div className="px-4 sm:px-6 py-4 sm:py-6 max-w-6xl mx-auto">
          <Outlet />
        </div>
      </main>
    </div>
  )
}
