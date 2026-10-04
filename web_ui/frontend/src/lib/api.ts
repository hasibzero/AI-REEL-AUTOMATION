import axios from 'axios'

// Same-origin by default: the dev server proxies /api to the backend, so the
// browser only ever talks to the host it loaded the page from.
//
// This used to fall back to 'http://localhost:8000', which is correct on this
// machine and wrong everywhere else. VITE_API_URL was set to localhost in the
// PM2 config, so opening the site from a phone or a second laptop sent every
// request to that device's own port 8000, where nothing was listening -- the
// page loaded and then failed every call. A relative base works on the
// machine that serves it and on every other one, which is what makes the site
// reachable across the network at all.
//
// An absolute VITE_API_URL is still honoured, for running the UI separately
// from the API.
export const API_BASE = import.meta.env.VITE_API_URL || ''

export const api = axios.create({
  baseURL: API_BASE,
  headers: {
    'Content-Type': 'application/json',
  },
})

// Videos library (downloads + live progress)
export const videosApi = {
  list: (limit = 100) => api.get('/api/videos', { params: { limit } }),
  // Ticked by hand: the pipeline renders the file, posting it is done by a
  // person in the platform's own app, so the record is set from here.
  markUploaded: (topicId: string, uploaded: boolean) =>
    api.patch(`/api/videos/${topicId}/uploaded`, { uploaded }),
}

// Topics
export const topicsApi = {
  list: (params?: { status?: string; niche?: string; limit?: number; offset?: number }) =>
    api.get('/api/topics', { params }),
  
  create: (data: { niche: string; topic_text: string; platforms?: string[]; caption_position?: string; voice?: string | null; require_approval?: boolean; quality?: string; caption_mode?: string; writing_model?: string }) =>
    api.post('/api/topics', data),
  
  get: (id: string) =>
    api.get(`/api/topics/${id}`),

  jobs: (id: string) =>
    api.get(`/api/topics/${id}/jobs`),

  outputs: (id: string) =>
    api.get(`/api/topics/${id}/outputs`),

  retry: (id: string) =>
    api.post(`/api/topics/${id}/retry`),
  
  updateSettings: (id: string, data: { caption_position?: string; voice?: string | null; quality?: string; caption_mode?: string; writing_model?: string }) =>
    api.put(`/api/topics/${id}/settings`, data),

  updateSceneCaption: (id: string, sceneNumber: number, caption_position: string) =>
    api.put(`/api/topics/${id}/scenes/${sceneNumber}/caption`, { caption_position }),

  deleteScene: (id: string, sceneNumber: number) =>
    api.delete(`/api/topics/${id}/scenes/${sceneNumber}`),
  
  delete: (id: string) =>
    api.delete(`/api/topics/${id}`),

  approve: (id: string) =>
    api.post(`/api/topics/${id}/approve`),

  retryStage: (id: string, stage: string, force = false) =>
    api.post(`/api/topics/${id}/retry-stage/${stage}`, null, { params: { force } }),

  regenerateSceneImage: (id: string, sceneNumber: number) =>
    api.post(`/api/topics/${id}/scenes/${sceneNumber}/regenerate-image`),

  cost: (id: string) =>
    api.get(`/api/topics/${id}/cost`),

  thumbnail: (id: string, data: { text?: string; scene_number?: number; position?: string; style?: string }) =>
    api.post(`/api/topics/${id}/thumbnail`, data),

  exportUrl: (id: string) => `${API_BASE}/api/topics/${id}/export`,

  uploadReference: (id: string, file: File) => {
    const form = new FormData()
    form.append('file', file)
    return api.post(`/api/topics/${id}/reference`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },
}

// Suggestions inbox
export const suggestionsApi = {
  list: (params?: { niche?: string; status?: string }) =>
    api.get('/api/suggestions', { params }),
  generate: (niche: string, count = 10) =>
    api.post('/api/suggestions/generate', { niche, count }),
  use: (id: string, data?: { platforms?: string[]; caption_position?: string; voice?: string | null; require_approval?: boolean; quality?: string; caption_mode?: string; writing_model?: string }) =>
    api.post(`/api/suggestions/${id}/use`, data ?? {}),
  // One call for a whole selection, not one per idea: a batch of twenty is a
  // single round trip, and the settings apply to all of them.
  bulkUse: (suggestionIds: string[], data: { platforms?: string[]; caption_position?: string; voice?: string | null; require_approval?: boolean; quality?: string; caption_mode?: string; writing_model?: string }) =>
    api.post('/api/suggestions/bulk-use', { suggestion_ids: suggestionIds, ...data }),
  dismiss: (id: string) =>
    api.post(`/api/suggestions/${id}/dismiss`),
  batch: (data: { niche: string; count: number; platforms?: string[]; caption_position?: string; caption_mode?: string; voice?: string | null; require_approval?: boolean; quality?: string; writing_model?: string }) =>
    api.post('/api/autopilot/run', data),
}

// Autopilot schedules
export const schedulesApi = {
  list: () => api.get('/api/schedules'),
  create: (data: { niche: string; platforms?: string[]; caption_position?: string; voice?: string | null; require_approval?: boolean; run_at?: string; videos_per_day?: number; active?: boolean }) =>
    api.post('/api/schedules', data),
  update: (id: string, data: Record<string, unknown>) =>
    api.put(`/api/schedules/${id}`, data),
  remove: (id: string) =>
    api.delete(`/api/schedules/${id}`),
}

// Style Bibles
export const styleBiblesApi = {
  get: (niche: string) =>
    api.get(`/api/style-bibles/${niche}`),
  
  update: (niche: string, config: any) =>
    api.put(`/api/style-bibles/${niche}`, { config }),
}

// Voices
//
// The sample URL is an <audio src>, not a fetch: the endpoint synthesizes on
// first request and serves a wav from then on, so streaming it straight into a
// player is both simpler and the cached path.
export const voicesApi = {
  list: () => api.get('/api/voices'),
  sampleUrl: (voiceId: string, sample = 0) =>
    `${API_BASE}/api/voices/${encodeURIComponent(voiceId)}/sample?sample=${sample}`,
}

// Dashboard
export const dashboardApi = {
  all: () => api.get('/api/dashboard'),
  queue: () => api.get('/api/dashboard/queue'),
  health: () => api.get('/api/dashboard/health'),
  processes: () => api.get('/api/dashboard/processes'),
}

// Queue control
export const queueApi = {
  cancellable: () => api.get('/api/queue/cancellable'),
  cancelJob: (jobId: string) => api.post(`/api/queue/jobs/${jobId}/cancel`),
  clear: (jobType?: string) => api.post('/api/queue/clear', null, { params: { job_type: jobType } }),
  reclaim: () => api.post('/api/queue/reclaim'),
  cancelTopic: (topicId: string) => api.post(`/api/topics/${topicId}/cancel`),
}

// Analytics
export const analyticsApi = {
  summary: () =>
    api.get('/api/analytics/summary'),
  
  timeseries: (days?: number) =>
    api.get('/api/analytics/timeseries', { params: { days } }),
}

// LLM quota guard
export const llmApi = {
  quota: () => api.get('/api/llm/quota'),
  models: () => api.get('/api/llm/models'),
  update: (data: { daily_limit?: number; enabled?: boolean; kilo_enabled?: boolean; groq_enabled?: boolean }) =>
    api.put('/api/llm/quota', data),
  reset: () => api.post('/api/llm/quota/reset'),
}

// Publishing
export const publishApi = {
  channels: () => api.get('/api/publish/channels'),
  removeChannel: (id: string) => api.delete(`/api/publish/channels/${id}`),
  toggleChannel: (id: string, active: boolean) =>
    api.post(`/api/publish/channels/${id}/toggle`, null, { params: { active } }),
  oauthUrl: (platform: string) => api.get(`/api/publish/oauth/${platform}/url`),
  publications: (topicId: string) => api.get(`/api/topics/${topicId}/publications`),
  publish: (topicId: string, platform: string, data?: { channel_id?: string; title?: string; description?: string; privacy?: string }) =>
    api.post(`/api/topics/${topicId}/publish/${platform}`, data ?? {}),
}

// Service control (PM2)
export const systemApi = {
  processes: () => api.get('/api/system/processes'),
  action: (action: 'start' | 'stop' | 'restart') => api.post(`/api/system/${action}`),
}

// Health
export const healthApi = {
  check: () =>
    api.get('/health'),
}

// WebSocket, built from whichever host served the page.
//
// API_BASE is usually empty (same-origin), so it cannot be used here: an empty
// string turned into a relative WebSocket URL, which the browser rejects. The
// page's own location is the right source, and it is what makes live progress
// work from a second device instead of trying to open a socket to that device's
// own machine.
export const createWebSocket = (): WebSocket => {
  const base = API_BASE || `${window.location.protocol}//${window.location.host}`
  const wsUrl = base.replace(/^http/, 'ws') + '/ws/topics'
  return new WebSocket(wsUrl)
}