from pydantic_settings import BaseSettings
from typing import Optional


class Settings(BaseSettings):
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"
    n8n_password: str = ""
    # n8n handover. These have to be declared here or pydantic-settings drops
    # them: it only exposes fields the model defines, so a key in .env that is
    # not a field reads as absent no matter what it says. The webhook was
    # configured and could still never fire.
    n8n_webhook_url: str = ""
    n8n_enabled: str = "true"
    # opencode Zen, a fallback LLM link over its OpenAI-compatible endpoint.
    # A token is optional: the free chat models answer without one. The link is
    # only used when a model or a key is set, so an unset key is not a
    # misconfiguration -- it just means the link stays out of the chain.
    # The local opencode server is tried first: opencode's free models answer
    # only from inside opencode, and the hosted endpoint refuses them. The
    # password must match Start-opencode.bat, which sets it so both agree.
    opencode_local_url: str = "http://127.0.0.1:4097"
    opencode_server_password: str = "ai-reel-local"
    opencode_model: str = ""
    # The hosted OpenAI-compatible endpoint, for a paid model once the account
    # has funds. Free models are refused there, so this is a second route and
    # not the first.
    opencode_api_key: str = ""
    opencode_base_url: str = ""
    opencode_timeout: float = 180.0
    # Facebook page credentials, handed to n8n with each webhook so the token
    # is never stored in n8n's database. Declared for the same reason as the
    # n8n keys above: pydantic-settings drops a .env key the model does not
    # define, so these read as empty however they are written.
    fb_page_id: str = ""
    fb_page_access_token: str = ""
    # Used for the file transfer to rupload.facebook.com, which is a
    # different host from the Graph API and refuses a page token.
    meta_user_access_token: str = ""
    comfyui_url: str = "http://127.0.0.1:8188"
    ollama_url: str = "http://127.0.0.1:11434"
    kokoro_model_path: str = "models/kokoro-v0_19.onnx"
    kokoro_voices_path: str = "models/voices.json"
    fonts_dir: str = "fonts"
    output_dir: str = "H:/AI REEL/output"
    # One flat folder holding every finished video, named as the video is. Bulk
    # uploading means selecting everything in one place, rather than finding a
    # file inside output/<niche>/<topic-id>/ for each platform of each topic.
    # These are hard links to the originals, so it costs no extra disk.
    upload_dir: str = "H:/AI REEL/ready-to-upload"
    # The same idea for the artwork, which otherwise has to be found per topic
    # per scene. Kept apart from upload_dir so a folder of finished reels is
    # never mixed in with the stills being picked over for thumbnails and
    # cross-posts.
    image_upload_dir: str = "H:/AI REEL/ready-to-upload-images"
    db_path: str = "H:/AI REEL/data/topics.db"
    default_niche: str = "science"
    callback_secret: str = ""
    redis_url: str = "redis://127.0.0.1:6379"
    worker_concurrency: int = 1
    log_level: str = "INFO"
    music_dir: str = "H:/AI REEL/music"
    ffmpeg_dir: str = "H:/ffmpeg/bin"
    gpu_usd_per_hour: float = 0.35
    gemini_usd_per_mtok: float = 0.40
    gemini_daily_request_limit: int = 20
    kilo_api_key: str = ""
    kilo_model: str = ""
    kilo_base_url: str = "https://api.kilo.ai/api/gateway"
    # Groq: OpenAI-compatible, very fast open models. Comma-separated models
    # are tried in order so a rate-limited one rolls over to the next.
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b,qwen/qwen3.8-27b"
    groq_base_url: str = "https://api.groq.com/openai"
    groq_timeout: float = 120.0
    # Publishing: OAuth app credentials (fill in provider dashboards)
    google_client_id: str = ""
    google_client_secret: str = ""
    tiktok_client_key: str = ""
    tiktok_client_secret: str = ""
    meta_app_id: str = ""
    meta_app_secret: str = ""
    meta_api_version: str = "v25.0"
    meta_fb_scopes: str = "pages_show_list,pages_read_engagement,pages_manage_posts"
    meta_ig_scopes: str = ("pages_show_list,instagram_basic,"
                           "instagram_content_publish")
    public_base_url: str = "http://localhost:8000"
    public_media_url: str = ""

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        case_sensitive = False
        extra = "ignore"


settings = Settings()