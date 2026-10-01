import { useState } from 'react'
import { ChevronDown, ChevronRight, Copy, Check, Terminal } from 'lucide-react'

interface Props {
  /** The scene prompt the AI wrote. */
  prompt: string
  /** The composed prompt ComfyUI actually received, when it is available. */
  finalPrompt?: string
  finalNegative?: string
  sceneNumber: number
  /** Short prompts are shown open, long ones start collapsed. */
  collapseAfter?: number
}

function CopyButton({ text, label }: { text: string; label: string }) {
  const [copied, setCopied] = useState(false)
  if (!text) return null
  return (
    <button
      onClick={() => {
        navigator.clipboard?.writeText(text)
        setCopied(true)
        setTimeout(() => setCopied(false), 1500)
      }}
      className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] text-zinc-500 hover:text-zinc-300 hover:bg-white/5"
      title={label}
    >
      {copied ? <Check size={11} /> : <Copy size={11} />}
      {copied ? 'copied' : 'copy'}
    </button>
  )
}

/**
 * The image prompt used for a scene, collapsed by default.
 *
 * One label, one text: this is what ComfyUI received. It is also the model's
 * own art direction, because the style bible no longer appends its camera,
 * light and materials on top of what the AI already wrote for those -- so what
 * you read here is what was generated, and copying it copies the prompt that
 * ran.
 *
 * There used to be a toggle between "written by AI" and "sent to ComfyUI",
 * which only existed because the two differed. They no longer do, and a label
 * saying "before the style change" told the reader nothing about which text
 * they were looking at.
 */
export function ScenePromptPanel({ prompt, finalPrompt, finalNegative, sceneNumber, collapseAfter = 160 }: Props) {
  const text = finalPrompt || prompt || ''
  const [open, setOpen] = useState(text.length <= collapseAfter)

  if (!text) return null

  return (
    <div className="rounded-lg border border-white/10 bg-black/30">
      <button
        onClick={() => setOpen(o => !o)}
        className="w-full flex items-center gap-2 px-2.5 py-1.5 text-left hover:bg-white/5 rounded-t-lg"
        aria-expanded={open}
      >
        {open ? <ChevronDown size={13} className="text-zinc-500 shrink-0" />
              : <ChevronRight size={13} className="text-zinc-500 shrink-0" />}
        <Terminal size={12} className="text-zinc-500 shrink-0" />
        <span className="text-[11px] text-zinc-400">image prompt</span>
        <span className="text-[10px] text-zinc-600">
          {text.length} chars{text.length > collapseAfter ? ' · collapsed' : ''}
        </span>
        <span className="ml-auto text-[10px] text-zinc-600">scene {sceneNumber}</span>
      </button>

      {!open && (
        <p className="px-2.5 pb-2 text-[11px] text-zinc-500 truncate" title={text}>
          {text}
        </p>
      )}

      {open && (
        <div className="px-2.5 pb-2.5 space-y-2">
          <div className="flex items-center gap-2">
              <span className="text-[10px] px-1.5 py-0.5 rounded border border-emerald-500/30 text-emerald-300/90">
                sent to ComfyUI
              </span>
              <CopyButton text={text} label="Copy prompt" />
            </div>
          <p className="text-[11px] leading-relaxed text-zinc-300 whitespace-pre-wrap break-words">
            {text}
          </p>

          {finalNegative && (
            <details className="text-[10px] text-zinc-500">
              <summary className="cursor-pointer hover:text-zinc-300">negative prompt</summary>
              <p className="mt-1 text-zinc-400 whitespace-pre-wrap break-words">{finalNegative}</p>
            </details>
          )}
        </div>
      )}
    </div>
  )
}
