import { useEffect, useState } from 'react'
import { llmApi } from '../lib/api'
import type { LlmLink } from '../types'

/** Flatten the worker's published chain into picker options. */
function toOptions(links: LlmLink[]): { value: string; label: string }[] {
  const out: { value: string; label: string }[] = []
  for (const link of links) {
    for (const model of link.models) {
      out.push({ value: model, label: `${link.kind}: ${model}` })
    }
  }
  return out
}

let cached: { value: string; label: string }[] | null = null

/**
 * Model picker for the two writing stages.
 *
 * "auto" walks the chain in order and is the default. Pinning a model matters
 * most for image prompts: the small local model answers them with a generic
 * motif, and a topic that says so should not be able to.
 */
export function ModelPicker({
  value,
  onChange,
  label,
  disabled,
  id,
}: {
  value: string
  onChange: (value: string) => void
  label: string
  disabled?: boolean
  id?: string
}) {
  const [options, setOptions] = useState(cached ?? [])

  useEffect(() => {
    if (cached) return
    llmApi.models()
      .then(r => {
        cached = toOptions(r.data?.models ?? [])
        setOptions(cached)
      })
      .catch(() => setOptions([]))
  }, [])

  return (
    <label className="flex items-center gap-1.5 px-2.5 py-1.5 text-xs rounded-lg border border-gray-300 bg-white">
      <span className="text-gray-500">{label}</span>
      <select
        id={id}
        value={value || 'auto'}
        disabled={disabled}
        onChange={e => onChange(e.target.value)}
        className="bg-transparent font-medium text-gray-800 outline-none max-w-[15rem] truncate"
      >
        <option value="auto">auto (chain order)</option>
        {options.map(o => (
          <option key={o.value} value={o.value}>{o.label}</option>
        ))}
      </select>
    </label>
  )
}

/** Every option the picker offers, for the create-topic modal. */
export function useModelOptions() {
  const [options, setOptions] = useState(cached ?? [])
  useEffect(() => {
    if (cached) { setOptions(cached); return }
    llmApi.models()
      .then(r => {
        cached = toOptions(r.data?.models ?? [])
        setOptions(cached)
      })
      .catch(() => setOptions([]))
  }, [])
  return options
}
