export interface Topic {
  id: string
  niche: string
  topic_text: string
  platforms: string[]
  status: string
  priority: number
  worker_id: string | null
  created_at: string
  updated_at: string
  completed_at: string | null
  error_message: string | null
  gemini_used: boolean
  gemini_tokens: number
  output_path: string | null
  caption_position: string
  voice: string | null
}

export interface Scene {
  id: number
  topic_id: string
  scene_number: number
  scene_type: string
  prompt: string
  manual_style_prompt: string | null
  negative_prompt: string
  image_path: string | null
  narration_text: string
  audio_path: string | null
  duration_seconds: number | null
  transition_type: string
  caption_position: string
  word_timestamps: Array<{ word: string; start: number; end: number }>
}

export interface StyleBible {
  niche: string
  visual_identity: {
    palette: {
      primary: string[]
      accent: string[]
      background: string
    }
    materials: string[]
    lighting: string
    composition: string
    camera: string
  }
  character: {
    style: string
    consistency: string
    reference_images: string[]
  }
  typography: {
    fonts: {
      primary: string
      secondary: string
      accent: string
    }
    weights: number[]
    colors: {
      primary: string
      secondary: string
      accent: string
    }
    stroke: { width: number; color: string }
    placement_options: string[]
    animation: string
  }
  transitions: {
    default: string
    scene_types: Record<string, string>
  }
  audio: {
    music_style: string
    sfx: string[]
    volume: { music: number; sfx: number; voice: number }
  }
  platform_adjustments: Record<string, {
    safe_zone: { top: number; bottom: number; left: number; right: number }
    caption_style: string
  }>
}

export const CAPTION_OPTIONS = [
  { value: 'mixed', label: 'AI-varied (recommended)' },
  { value: 'top', label: 'Top' },
  { value: 'middle', label: 'Middle' },
  { value: 'bottom', label: 'Bottom' },
]

export const VOICE_OPTIONS = [
  { value: '', label: 'Niche default' },
  { value: 'af_bella', label: 'Bella (female)' },
  { value: 'af_heart', label: 'Heart (female)' },
  { value: 'af_nicole', label: 'Nicole (female)' },
  { value: 'af_sarah', label: 'Sarah (female)' },
  { value: 'am_michael', label: 'Michael (male)' },
  { value: 'am_adam', label: 'Adam (male)' },
  { value: 'bf_emma', label: 'Emma (female, British)' },
  { value: 'bf_isabella', label: 'Isabella (female, British)' },
  { value: 'bm_george', label: 'George (male, British)' },
  { value: 'bm_lewis', label: 'Lewis (male, British)' },
]
