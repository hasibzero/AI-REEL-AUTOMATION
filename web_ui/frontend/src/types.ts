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
  tts_engine: TTSEngine
  require_approval: boolean
  reference_images: string[]
  cost_usd: number
  quality: QualityTier
  caption_mode: CaptionMode
  script_model: string | null
  writing_model: string
  rendering_engine: RenderingEngine
  // Ticked by hand once the reel has been posted. Null until then, which is
  // different from status='done' (the file exists) and from a publication
  // row (the publish job ran).
  uploaded_at: string | null
}

// Short display label for a script model id:
// "kilo:nvidia/nemotron-3-ultra-550b-a55b:free" -> "Kilo Nemotron 3",
// "gemini-3.8-flash" -> "Gemini 3.8", "llama3.1:8b" -> "Ollama".
export function scriptModelLabel(model: string | null): string | null {
  if (!model) return null
  if (model.startsWith('kilo:')) {
    const id = model.slice(5).split('/').pop() || model.slice(5)
    const m = id.match(/([a-z]+)[-_ ]?(\d+)/i)
    return m ? `Kilo ${m[1][0].toUpperCase() + m[1].slice(1)} ${m[2]}` : `Kilo ${id}`
  }
  if (model.startsWith('gemini-')) return 'Gemini ' + model.slice(7).split('-')[0]
  if (model.startsWith('llama')) return 'Ollama'
  return model
}

export type QualityTier = 'fast' | 'balanced' | 'high_detail' | 'ultra' | 'negative'

export const QUALITY_OPTIONS: { value: QualityTier; label: string; hint: string }[] = [
  { value: 'fast', label: 'Fast', hint: '704x1232, 20 steps — about 27s per image' },
  { value: 'balanced', label: 'Balanced', hint: '704x1232, 25 steps — about 34s per image (default)' },
  { value: 'high_detail', label: 'High detail', hint: '896x1568, 25 steps — about 55s per image' },
  { value: 'ultra', label: 'Ultra', hint: '1024x1792, 25 steps — about 78s per image' },
  { value: 'negative', label: 'With negative prompt', hint: '896x1568, 25 steps, cfg 4 — about 98s, and Qwen barely obeys the negative anyway' },
]

export type CaptionMode = 'word' | 'sentence' | 'karaoke'

/** A model the worker can actually serve, published on worker start. */
export interface LlmLink {
  link: string
  kind: string
  models: string[]
}

export const CAPTION_MODE_OPTIONS: { value: CaptionMode; label: string; hint: string }[] = [
  { value: 'karaoke', label: 'Highlighted', hint: 'Whole line, the word being spoken lights up (default)' },
  { value: 'word', label: 'Word by word', hint: 'One word at a time, big and bold' },
  { value: 'sentence', label: 'Full sentence', hint: 'The whole line held for the scene' },
]

export type TTSEngine = 'kokoro' | 'piper' | 'coqui'

export const TTS_ENGINE_OPTIONS: { value: TTSEngine; label: string; hint: string }[] = [
  { value: 'kokoro', label: 'Kokoro (ONNX)', hint: 'Fast, 54 voices, CPU/GPU, good quality (default)' },
  { value: 'piper', label: 'Piper TTS', hint: 'Fast, CPU-friendly, natural voices, no cloning' },
  { value: 'coqui', label: 'Coqui XTTS v2', hint: 'High quality, voice cloning (6s sample), GPU recommended' },
]

export type RenderingEngine = 'comfyui' | 'comfyui_remotion' | 'remotion' | 'remotion_pure' | 'pillow' | 'moviepy'

export const RENDERING_ENGINE_OPTIONS: { value: RenderingEngine; label: string; hint: string }[] = [
  { value: 'comfyui', label: 'ComfyUI (AI images)', hint: 'Generate images with ComfyUI, render with FFmpeg' },
  { value: 'comfyui_remotion', label: 'ComfyUI + Remotion', hint: 'AI images from ComfyUI, video/captions via Remotion (recommended)' },
  { value: 'remotion', label: 'Remotion (React)', hint: 'Programmatic video composition with React/TypeScript (ComfyUI fallback)' },
  { value: 'remotion_pure', label: 'Remotion Pure (React)', hint: 'Fully programmatic - no ComfyUI, generates scenes in React/TypeScript' },
  { value: 'pillow', label: 'Pillow (Python)', hint: 'Procedural visuals with PIL/Pillow + FFmpeg' },
  { value: 'moviepy', label: 'MoviePy (Python)', hint: 'Video composition with MoviePy + FFmpeg' },
]

export interface Suggestion {
  id: string
  niche: string
  topic_text: string
  source: string
  status: string
  created_at: string
  used_at: string | null
}

export interface Schedule {
  id: string
  niche: string
  platforms: string[]
  caption_position: string
  voice: string | null
  require_approval: boolean
  run_at: string
  videos_per_day: number
  active: boolean
  last_run_date: string | null
  created_at: string
}

export interface QuotaLink {
  requests: number
  tokens: number
  enabled: boolean
  disabled_reason: string | null
}

export interface QuotaKilo extends QuotaLink {}
export interface QuotaGroq extends QuotaLink {}

export interface QuotaOllama {
  reachable: boolean
  models: string[]
  error?: string | null
}

export interface QuotaInfo {
  date: string
  gemini_requests: number
  gemini_tokens: number
  daily_limit: number
  gemini_enabled: boolean
  disabled_reason: string | null
  fallback: string
  kilo: QuotaKilo
  groq?: QuotaGroq
  ollama?: QuotaOllama
}

export interface Channel {
  id: string
  platform: string
  label: string
  account_id: string | null
  scopes: string[]
  active: boolean
  connected: boolean
  last_error: string | null
  expires_at: number | null
}

export interface Publication {
  id: string
  topic_id: string
  platform: string
  channel_id: string | null
  status: string
  remote_id: string | null
  remote_url: string | null
  error: string | null
  attempts: number
  created_at: string
  completed_at: string | null
}

export interface TopicCost {  topic_id: string
  stages: Record<string, { seconds: number; jobs: number }>
  gemini_tokens: number
  gpu_hours: number
  gpu_usd: number
  llm_usd: number
  total_usd: number
  stored_usd: number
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

export const NICHES = [
  'science',
  'health',
  'quotes',
  'personal_finance',
  'legal_drama',
  'family',
  'love',
  'life',
  'serious_funny',
]

export const NICHE_LABELS: Record<string, string> = {
  science: 'Science',
  // Family, love and life share one voice -- a first-person memory told
  // quietly -- but mine, write and publish separately, so each keeps its own
  // people: parents and home, a lover, or nobody but the narrator and the day.
  family: 'Family',
  love: 'Love',
  life: 'Life',
  health: 'Health',
  quotes: 'Quotes',
  personal_finance: 'Personal Finance',
  legal_drama: 'Legal & Court Drama',
  serious_funny: 'Serious → Funny',
}

export const nicheLabel = (n: string) => NICHE_LABELS[n] ?? n

export const CAPTION_OPTIONS = [
  { value: 'bottom', label: 'Bottom (default)' },
  { value: 'top', label: 'Top' },
  { value: 'middle', label: 'Middle' },
  { value: 'mixed', label: 'AI-varied' },
]

// Render targets and their output shapes, defined once. Four pages each kept
// their own copy of this list, which is how they drift apart.
export const PLATFORMS = [
  { value: 'tiktok', label: 'TikTok', w: 1080, h: 1920 },
  { value: 'youtube_shorts', label: 'Shorts', w: 1080, h: 1920 },
  { value: 'instagram_reels', label: 'Reels', w: 1080, h: 1920 },
  // Non-reel feed posts. Instagram and Facebook take 4:5 and 1:1, and those
  // are rendered at their own shape rather than cropped from a 9:16 one.
  { value: 'instagram_feed_4x5', label: 'Feed 4:5', w: 1080, h: 1350 },
  { value: 'instagram_square', label: 'Square 1:1', w: 1080, h: 1080 },
]

export const PLATFORM_LABEL: Record<string, string> = Object.fromEntries(
  PLATFORMS.map(p => [p.value, p.label]))

// ---------- voices ----------
//
// The list of voices is not hardcoded here. It used to be a VOICE_OPTIONS array
// of ten names while the installed voice pack holds 54, so 44 voices could be
// used from the API and not chosen here. `/api/voices` reports what is really
// installed, and src/tts/voices.py is where the labels come from.

export interface VoiceInfo {
  id: string
  label: string
  gender: string
  language: string
  /** Only set where the project actually measured something about the voice. */
  character: string
  pitch_hz: number | null
  tags: string[]
  is_british: boolean
}

export interface VoiceCatalog {
  voices: VoiceInfo[]
  /** Ready-made lines every voice reads, so two voices can be compared. */
  samples: string[]
  niche_defaults: Record<string, string>
  installed: number
  model_present: boolean
}

// ---------- Dashboard ----------

export interface DashboardOverview {
  topics: { total: number; done: number; failed: number; in_flight: number; pending: number }
  success_rate: number | null
  duration: { avg: number | null; median: number | null; p95: number | null; samples: number }
  queue: { waiting: number; active: number; failed: number; stuck: number; orphaned?: number }
  cost: { tokens: number; usd: number }
}

export interface FunnelStage {
  stage: string
  label: string
  topics: number
}

export interface StageTiming {
  stage: string
  count: number
  avg: number
  median: number | null
  p95: number | null
}

export interface FailureGroup {
  stage: string
  error: string
  count: number
}

export interface NicheStat {
  niche: string
  total: number
  done: number
  failed: number
  avg_duration: number | null
}

export interface ThroughputPoint {
  date: string
  created: number
  completed: number
}

export interface QueueJob {
  id: string
  job_type: string
  topic_id: string
  attempts: number
  age_sec: number | null
  started_at?: number | null
  created_at?: number | null
  /** A live worker reports this job as its current one. */
  claimed?: boolean
  /** 'active' but no live worker owns it: the owning worker died. */
  orphaned?: boolean
}

export interface QueueSnapshot {
  active: QueueJob[]
  waiting: QueueJob[]
}

export interface ActivityEntry {
  job_type: string
  topic_id: string
  status: string
  attempts: number
  error: string | null
  ts: number
}

export interface WorkerStatus {
  worker_id: string
  current_job: string | null
  last_seen: number
  online: boolean
  age_sec: number
}

export interface ServiceStatus {
  name: string
  up: boolean
  status?: number
  error?: string
}

export interface HealthResponse {
  services: ServiceStatus[]
  workers: WorkerStatus[]
  worker_online: boolean
}

export interface DashboardPayload {
  overview: DashboardOverview
  funnel: FunnelStage[]
  stage_timings: StageTiming[]
  failures: FailureGroup[]
  niches: NicheStat[]
  throughput: ThroughputPoint[]
  queue: QueueSnapshot
  activity: ActivityEntry[]
  workers: WorkerStatus[]
}

// ---------- Processes & cancellation ----------

export interface ProcessInfo {
  service: string
  label: string
  pid: number
  name: string
  cpu_percent: number
  memory_mb: number
  uptime_sec: number
  threads: number
  instances: number
}

export interface GpuInfo {
  index: number
  name: string
  util_percent: number
  mem_total_mb: number
  mem_used_mb: number
  temp_c: number
}

export interface SystemInfo {
  cpu_percent: number
  ram_percent: number
  ram_used_gb: number
  ram_total_gb: number
  gpu?: GpuInfo[]
}

export interface ProcessInventory {
  available: boolean
  processes: ProcessInfo[]
  system: SystemInfo
}

export interface CancellableJob {
  id: string
  job_type: string
  topic_id: string
  status: string
  attempts: number
  cancel_requested: number
}

// ---------- Topic operations view ----------

export type StageState = 'pending' | 'queued' | 'running' | 'done' | 'failed' | 'partial'

export interface StageSummary {
  stage: string
  total: number
  state: StageState
  completed: number
  failed: number
  active: number
  waiting: number
  cancelled: number
  seconds: number
  running_sec: number | null
}

export interface TopicJob {
  id: string
  job_type: string
  status: string
  attempts: number
  max_attempts: number
  error: string | null
  created_at: number
  started_at: number | null
  completed_at: number | null
  cancel_requested: number
  duration_sec: number | null
  running_sec: number | null
  /** Live progress for the long model calls, so a script is not a black box. */
  progress_done: number
  progress_total: number
  progress_step: string | null
  progress_note: string | null
  progress_at: number | null
  progress_pct: number | null
}

/** What the worker is doing right now on this topic. */
export interface ActiveJob {
  id: string
  job_type: string
  status: string
  started_at: number
  running_sec: number
  progress_done: number
  progress_total: number
  progress_step: string | null
  progress_note: string | null
  progress_pct: number | null
}

export interface MediaFile {
  name: string
  size_mb: number
  modified: number
  url: string
}

export interface TopicVideo {
  platform: string
  ready: boolean
  file: MediaFile | null
}

export interface TopicSceneAsset {
  scene_number: number
  narration: string
  duration: number | null
  transition: string
  caption_position: string
  prompt: string
  /** What ComfyUI actually received, after the style bible was applied. */
  final_prompt?: string
  final_negative?: string
  image: MediaFile | null
  audio: MediaFile | null
}

export interface TopicOutputs {
  topic_dir: string
  videos: TopicVideo[]
  scenes: TopicSceneAsset[]
  thumbnail: MediaFile | null
}
