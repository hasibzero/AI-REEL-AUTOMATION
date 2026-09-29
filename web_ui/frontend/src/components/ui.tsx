import { clsx } from 'clsx'
import type { ReactNode } from 'react'

/** Shared studio primitives. Everything lives on zinc-950 with an
 *  amber primary action and violet AI accents. */

export function Card({ title, action, children, className }: {
  title?: ReactNode
  action?: ReactNode
  children: ReactNode
  className?: string
}) {
  return (
    <section className={clsx(
      'bg-zinc-900/80 rounded-2xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.35)]',
      className,
    )}>
      {title && (
        <header className="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5 border-b border-white/10">
          <h2 className="font-display text-sm font-semibold tracking-wide text-zinc-100">{title}</h2>
          {action}
        </header>
      )}
      <div className="p-5">{children}</div>
    </section>
  )
}

type Tone = 'slate' | 'green' | 'red' | 'amber' | 'blue' | 'violet'

const tones: Record<Tone, string> = {
  slate: 'text-zinc-400 bg-white/5',
  green: 'text-emerald-300 bg-emerald-500/10',
  red: 'text-red-300 bg-red-500/10',
  amber: 'text-amber-300 bg-amber-500/10',
  blue: 'text-sky-300 bg-sky-500/10',
  violet: 'text-violet-300 bg-violet-500/10',
}

export function Chip({ children, tone = 'slate', className }: {
  children: ReactNode
  tone?: Tone
  className?: string
}) {
  return (
    <span className={clsx(
      'inline-flex items-center gap-1.5 px-2.5 py-1 text-xs font-medium rounded-full border border-white/5',
      tones[tone], className,
    )}>
      {children}
    </span>
  )
}

export function Dot({ up }: { up: boolean }) {
  return (
    <span className={clsx(
      'inline-block w-2 h-2 rounded-full',
      up ? 'bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.8)]' : 'bg-red-400',
    )} />
  )
}

type BtnVariant = 'primary' | 'ghost' | 'danger' | 'dark'

const btnStyles: Record<BtnVariant, string> = {
  primary: 'bg-amber-400 text-zinc-950 hover:bg-amber-300 font-semibold',
  ghost: 'border border-white/10 text-zinc-200 hover:bg-white/5',
  danger: 'border border-red-500/30 text-red-300 hover:bg-red-500/10',
  dark: 'bg-zinc-800 text-zinc-100 hover:bg-zinc-700 border border-white/10',
}

export function Btn({ variant = 'ghost', className, ...props }: {
  variant?: BtnVariant
  className?: string
} & React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      className={clsx(
        'inline-flex items-center gap-1.5 px-3 py-1.5 text-sm rounded-lg transition-colors disabled:opacity-50',
        btnStyles[variant], className,
      )}
      {...props}
    />
  )
}

export function Field({ label, children }: { label: ReactNode; children: ReactNode }) {
  return (
    <label className="block">
      <span className="text-xs font-medium text-zinc-400">{label}</span>
      <div className="mt-1">{children}</div>
    </label>
  )
}

export const inputCls =
  'w-full px-3 py-1.5 text-sm bg-zinc-950 border border-white/10 rounded-lg text-zinc-100 placeholder:text-zinc-600 focus:outline-none focus:ring-2 focus:ring-amber-400/40 focus:border-amber-400/40'

export function Empty({ children }: { children: ReactNode }) {
  return <p className="p-10 text-center text-sm text-zinc-500">{children}</p>
}
