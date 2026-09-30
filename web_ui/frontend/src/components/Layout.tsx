import { Outlet, NavLink } from 'react-router-dom'
import { Clapperboard, LayoutDashboard, ListVideo, Lightbulb, Megaphone, Download, Palette, BarChart3, Settings } from 'lucide-react'
import { clsx } from 'clsx'

const navItems = [
  { path: '/', label: 'Dashboard', icon: LayoutDashboard },
  { path: '/topics', label: 'Topics', icon: ListVideo },
  { path: '/downloads', label: 'Downloads', icon: Download },
  { path: '/suggestions', label: 'Ideas', icon: Lightbulb },
  { path: '/channels', label: 'Channels', icon: Megaphone },
  { path: '/style-bibles', label: 'Style Bibles', icon: Palette },
  { path: '/analytics', label: 'Analytics', icon: BarChart3 },
  { path: '/settings', label: 'Settings', icon: Settings },
]

export function Layout() {
  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-100">
      <aside className="fixed inset-y-0 left-0 w-60 bg-zinc-900/60 backdrop-blur border-r border-white/10 flex flex-col">
        <div className="px-5 pt-6 pb-5 border-b border-white/10">
          <div className="flex items-center gap-2.5">
            <span className="flex items-center justify-center w-9 h-9 rounded-xl bg-amber-400 text-zinc-950">
              <Clapperboard size={18} />
            </span>
            <div>
              <h1 className="font-display text-lg font-bold leading-none tracking-tight">AI Reel</h1>
              <p className="text-[11px] text-zinc-500 mt-1 tracking-widest uppercase">Shorts Studio</p>
            </div>
          </div>
        </div>

        <nav className="flex-1 p-3 space-y-0.5 overflow-y-auto">
          <p className="px-3 pt-2 pb-1.5 text-[10px] font-semibold uppercase tracking-[0.15em] text-zinc-600">
            Produce
          </p>
          {navItems.slice(0, 5).map((item) => (
            <NavLink
              key={item.path}
              to={item.path}
              className={({ isActive }) => clsx(
                'group flex items-center gap-3 px-3 py-2 rounded-lg text-sm transition-colors',
                isActive
                  ? 'bg-amber-400/10 text-amber-300 font-medium'
                  : 'text-zinc-400 hover:bg-white/5 hover:text-zinc-100'
              )}
            >
              <item.icon className="w-[18px] h-[18px] opacity-80" />
              {item.label}
            </NavLink>
          ))}
          <p className="px-3 pt-4 pb-1.5 text-[10px] font-semibold uppercase tracking-[0.15em] text-zinc-600">
            Configure
          </p>
          {navItems.slice(5).map((item) => (
            <NavLink
              key={item.path}
              to={item.path}
              className={({ isActive }) => clsx(
                'group flex items-center gap-3 px-3 py-2 rounded-lg text-sm transition-colors',
                isActive
                  ? 'bg-amber-400/10 text-amber-300 font-medium'
                  : 'text-zinc-400 hover:bg-white/5 hover:text-zinc-100'
              )}
            >
              <item.icon className="w-[18px] h-[18px] opacity-80" />
              {item.label}
            </NavLink>
          ))}
        </nav>

        <div className="p-4 border-t border-white/10">
          <div className="rounded-xl bg-gradient-to-br from-violet-500/15 to-amber-400/10 border border-white/10 p-3">
            <p className="text-[11px] text-zinc-400 leading-snug">
              GPU renders, captions &amp; publishing run locally on this machine.
            </p>
          </div>
        </div>
      </aside>

      <main className="ml-60 min-h-screen">
        <div className="px-6 py-6 max-w-6xl mx-auto">
          <Outlet />
        </div>
      </main>
    </div>
  )
}
