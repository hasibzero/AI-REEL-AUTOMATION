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
 * The image prompts used for a scene, collapsed by default.
 *
 * The composed prompt runs past a hundred words once the style bible is
 * applied, so the panel shows a single clipped line until it is opened, and
 * the two versions are kept apart: `prompt` is what the model wrote,
 * `finalPrompt` is what ComfyUI actually received.
 */
export function ScenePromptPanel({ prompt, finalPrompt, finalNegative, sceneNumber, collapseAfter = 160 }: Props) {
  const longest = Math.max(prompt?.length ?? 0, finalPrompt?.length ?? 0)
  const [open, setOpen] = useState(longest <= collapseAfter)
  const [showFinal, setShowFinal] = useState(true)

  if (!prompt && !finalPrompt) return null

  const hasFinal = Boolean(finalPrompt && finalPrompt !== prompt)
  const visible = showFinal && finalPrompt ? finalPrompt : prompt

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
          {longest} chars{longest > collapseAfter ? ' · collapsed' : ''}
        </span>
        <span className="ml-auto text-[10px] text-zinc-600">scene {sceneNumber}</span>
      </button>

      {!open && (
        <p className="px-2.5 pb-2 text-[11px] text-zinc-500 truncate" title={visible}>
          {visible}
        </p>
      )}

      {open && (
        <div className="px-2.5 pb-2.5 space-y-2">
          {hasFinal && (
            <div className="flex items-center gap-2">
              <button
                onClick={() => setShowFinal(f => !f)}
                className="text-[10px] px-1.5 py-0.5 rounded border border-white/10 text-zinc-400 hover:bg-white/5"
              >
                {showFinal ? 'showing: sent to ComfyUI' : 'showing: written by AI'}
              </button>
              <CopyButton text={visible} label="Copy prompt" />
            </div>
          )}
          <p className="text-[11px] leading-relaxed text-zinc-300 whitespace-pre-wrap break-words">
            {visible}
          </p>

          {showFinal && hasFinal && prompt && (
            <details className="text-[10px] text-zinc-500">
              <summary className="cursor-pointer hover:text-zinc-300">written by AI (before style)</summary>
              <p className="mt-1 text-zinc-400 whitespace-pre-wrap break-words">{prompt}</p>
            </details>
          )}

          {showFinal && finalNegative && (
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
