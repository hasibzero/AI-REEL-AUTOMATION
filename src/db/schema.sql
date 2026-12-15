-- topics table
CREATE TABLE IF NOT EXISTS topics (
  id TEXT PRIMARY KEY,
  niche TEXT NOT NULL,
  topic_text TEXT NOT NULL,
  platforms TEXT DEFAULT '["tiktok","youtube_shorts","instagram_reels"]',
  status TEXT DEFAULT 'pending',
  priority INTEGER DEFAULT 0,
  worker_id TEXT,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  completed_at TIMESTAMP,
  error_message TEXT,
  gemini_used BOOLEAN DEFAULT 0,
  gemini_tokens INTEGER DEFAULT 0,
  output_path TEXT,
  caption_position TEXT DEFAULT 'bottom',
  voice TEXT DEFAULT NULL,
  tts_engine TEXT DEFAULT 'kokoro',
  require_approval INTEGER DEFAULT 0,
  reference_images TEXT DEFAULT '[]',
  cost_usd REAL DEFAULT 0,
  quality TEXT DEFAULT 'balanced',
  caption_mode TEXT DEFAULT 'karaoke',
  script_model TEXT DEFAULT NULL,
  writing_model TEXT DEFAULT 'auto',
  uploaded_at TIMESTAMP DEFAULT NULL,
  rendering_engine TEXT DEFAULT 'remotion'
);

-- scenes table
CREATE TABLE IF NOT EXISTS scenes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  topic_id TEXT REFERENCES topics(id),
  scene_number INTEGER NOT NULL,
  scene_type TEXT DEFAULT 'fact',
  prompt TEXT NOT NULL,
  manual_style_prompt TEXT,
  negative_prompt TEXT,
  image_path TEXT,
  narration_text TEXT,
  audio_path TEXT,
  duration_seconds REAL,
  transition_type TEXT DEFAULT 'crossfade',
  caption_position TEXT DEFAULT 'center',
  word_timestamps TEXT,
  visual_spec TEXT,
  UNIQUE(topic_id, scene_number)
);

-- style_bibles table
CREATE TABLE IF NOT EXISTS style_bibles (
  niche TEXT PRIMARY KEY,
  version INTEGER DEFAULT 1,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  config_path TEXT NOT NULL
);

-- queue_jobs table
CREATE TABLE IF NOT EXISTS queue_jobs (
  id TEXT PRIMARY KEY,
  topic_id TEXT REFERENCES topics(id),
  job_type TEXT NOT NULL,
  status TEXT DEFAULT 'waiting',
  progress INTEGER DEFAULT 0,
  attempts INTEGER DEFAULT 0,
  max_attempts INTEGER DEFAULT 3,
  error_message TEXT,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  started_at TIMESTAMP,
  completed_at TIMESTAMP
);

-- cost_tracking table
CREATE TABLE IF NOT EXISTS cost_tracking (
  date TEXT PRIMARY KEY,
  gemini_tokens_total INTEGER DEFAULT 0,
  gemini_cost_usd REAL DEFAULT 0.0,
  topics_completed INTEGER DEFAULT 0,
  topics_failed INTEGER DEFAULT 0,
  avg_generation_time_seconds REAL DEFAULT 0.0
);

-- Suggestions inbox (trending-topic miner output)
CREATE TABLE IF NOT EXISTS suggestions (
  id TEXT PRIMARY KEY,
  niche TEXT NOT NULL,
  topic_text TEXT NOT NULL,
  source TEXT DEFAULT 'ai',
  status TEXT DEFAULT 'new',
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  used_at TIMESTAMP
);

-- Autopilot schedules (one row = daily quota for a niche)
CREATE TABLE IF NOT EXISTS schedules (
  id TEXT PRIMARY KEY,
  niche TEXT NOT NULL,
  platforms TEXT DEFAULT '["tiktok","youtube_shorts","instagram_reels"]',
  caption_position TEXT DEFAULT 'bottom',
  voice TEXT DEFAULT NULL,
  require_approval INTEGER DEFAULT 0,
  run_at TEXT DEFAULT '09:00',
  videos_per_day INTEGER DEFAULT 1,
  active INTEGER DEFAULT 1,
  last_run_date TEXT DEFAULT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Daily LLM quota tracking (Gemini free-tier guard)
CREATE TABLE IF NOT EXISTS daily_llm (
  date TEXT PRIMARY KEY,
  gemini_requests INTEGER DEFAULT 0,
  gemini_tokens INTEGER DEFAULT 0,
  gemini_disabled INTEGER DEFAULT 0,
  disabled_reason TEXT DEFAULT NULL,
  kilo_requests INTEGER DEFAULT 0,
  kilo_tokens INTEGER DEFAULT 0,
  kilo_disabled INTEGER DEFAULT 0,
  kilo_disabled_reason TEXT DEFAULT NULL,
  groq_requests INTEGER DEFAULT 0,
  groq_tokens INTEGER DEFAULT 0,
  groq_disabled INTEGER DEFAULT 0,
  groq_disabled_reason TEXT DEFAULT NULL
);

-- Publishing: connected platform accounts (OAuth tokens encrypted at rest)
CREATE TABLE IF NOT EXISTS channels (
  id TEXT PRIMARY KEY,
  platform TEXT NOT NULL,
  label TEXT NOT NULL,
  account_id TEXT DEFAULT NULL,
  access_token TEXT DEFAULT NULL,
  refresh_token TEXT DEFAULT NULL,
  expires_at REAL DEFAULT NULL,
  scopes TEXT DEFAULT '[]',
  active INTEGER DEFAULT 1,
  last_error TEXT DEFAULT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE(platform, label)
);

-- Publishing: one row per topic x platform post attempt
CREATE TABLE IF NOT EXISTS publications (
  id TEXT PRIMARY KEY,
  topic_id TEXT NOT NULL,
  platform TEXT NOT NULL,
  channel_id TEXT DEFAULT NULL,
  status TEXT DEFAULT 'queued',
  remote_id TEXT DEFAULT NULL,
  remote_url TEXT DEFAULT NULL,
  error TEXT DEFAULT NULL,
  attempts INTEGER DEFAULT 0,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  completed_at TIMESTAMP
);

-- Persistent app settings (UI-editable overrides for env defaults)
CREATE TABLE IF NOT EXISTS kv_settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Indexes
CREATE INDEX IF NOT EXISTS idx_topics_status ON topics(status);
CREATE INDEX IF NOT EXISTS idx_topics_niche ON topics(niche);
CREATE INDEX IF NOT EXISTS idx_scenes_topic ON scenes(topic_id);
CREATE INDEX IF NOT EXISTS idx_queue_jobs_topic ON queue_jobs(topic_id);