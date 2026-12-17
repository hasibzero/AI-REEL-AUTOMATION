from pydantic_settings import BaseSettings
from typing import List, Optional


class Settings(BaseSettings):
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"
    # Facebook page credentials, handed with each webhook so the token
    # is never stored in a third system. Read at call time from .env.
    fb_page_id: str = ""
    fb_page_access_token: str = ""
    # Used for the file transfer to rupload.facebook.com, which is a
    # different host from the Graph API and refuses a page token.
    meta_user_access_token: str = ""
    comfyui_url: str = "http://127.0.0.1:8188"
    ollama_url: str = "http://127.0.0.1:11434"
    # The default Ollama model, and every model the chain should try.
    # `ollama_chain_models` is a comma-separated list: one chain link is built
    # per entry, in order. The name is deliberately NOT `ollama_models`: that
    # is the environment variable Ollama itself uses for its models directory
    # (it is set to G:\models here), so reading it would have put a path where
    # a model name belongs. `ollama_model` stays as the first entry's value.
    ollama_chain_models: str = ("gemma4:12b,gemma-long:latest,llama3.1:8b,"
                               "qwen2.5-coder:14b,"
                               "claude-3-5-sonnet-20241022:latest,"
                               "claude-3-opus-20240229:latest")
    ollama_model: str = "gemma4:12b"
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
    # Remotion renderer (sibling project "AI REEL REMOTION"). The worker
    # builds a ProductionPackage JSON per platform and shells out to
    # `pnpm render --script=... --platform=... --output=...` there.
    remotion_dir: str = "H:/AI REEL REMOTION"
    remotion_pnpm: str = "pnpm"
    remotion_timeout_s: float = 1800.0
    gpu_usd_per_hour: float = 0.35
    gemini_usd_per_mtok: float = 0.40
    gemini_daily_request_limit: int = 20
    kilo_api_key: str = ""
    kilo_model: str = "gemini-3.8-flash"  # Changed from kilo-auto/free to avoid 90s timeout
    kilo_base_url: str = "https://api.kilo.ai/api/gateway"
    # Opencode / muse-spark: local first, then hosted. If neither is set,
    # the chain skips this link and Groq becomes first.
    opencode_model: str = ""
    # Comma-separated extra opencode models, one chain link each, tried in
    # order after `opencode_model`. The free model list rotates weekly and a
    # retired id answers 410/500 on every call, which used to take the whole
    # link down because there was only one. Naming several here means a model
    # that disappears costs one race slot instead of the script.
    opencode_chain_models: str = ""
    opencode_api_key: str = ""
    opencode_local_url: str = "http://127.0.0.1:4097"
    opencode_server_password: str = ""
    opencode_base_url: str = "https://opencode.ai/inference/openai/v1"
    opencode_timeout: float = 180.0
    # Groq: OpenAI-compatible, very fast open models. Comma-separated models
    # are tried in order so a rate-limited one rolls over to the next.
    groq_api_key: str = ""
    # Qwen is the safer default for the one-call scene package: it follows
    # the per-scene visual brief more reliably than the faster fallback.
    groq_model: str = "qwen/qwen3.8-27b"
    groq_base_url: str = "https://api.groq.com/openai"
    groq_timeout: float = 120.0
    # LocalAI / LM Studio / Jan.ai (OpenAI-compatible local inference)
    localai_base_url: str = ""
    localai_model: str = ""
    localai_api_key: str = "not-needed"
    # llama.cpp direct binding (no server needed)
    llamacpp_model_path: str = ""
    llamacpp_n_gpu_layers: int = -1
    # KoboldCPP API (GGUF, remote offloading support)
    koboldcpp_url: str = ""
    koboldcpp_model: str = ""
    # Image generation engine: "comfyui" (default), "a1111", "invoke", "fooocus"
    image_gen_engine: str = "comfyui"
    flux_model_path: str = ""
    sdxl_model_path: str = ""
    # Publishing: OAuth app credentials (fill in provider dashboards)
    google_client_id: str = ""
    google_client_secret: str = ""
    tiktok_client_key: str = ""
    tiktok_client_secret: str = ""
    meta_app_id: str = ""
    meta_app_secret: str = ""
    meta_api_version: str = "v25.0"
    meta_fb_scopes: str = "pages_show_list,pages_read_engagement,pages_manage_posts"
    meta_ig_scopes: str = ("pages_show_list,pages_read_engagement,"
                           "instagram_basic,instagram_content_publish")
    public_base_url: str = "http://localhost:8000"
    frontend_origin: str = "http://localhost:5173"
    public_media_url: str = ""
    # TTS - Advanced local models
    xtts_model_path: str = ""
    xtts_speaker_wav: str = ""
    fish_speech_model_path: str = ""
    cosyvoice_model_path: str = ""
    chattts_model_path: str = ""
    # Embeddings & RAG
    rag_enabled: bool = False
    rag_db_path: str = "data/rag_index"
    rag_embedding_model: str = "BAAI/bge-m3"
    rag_top_k: int = 5
    # Video Generation (motion)
    video_gen_engine: str = ""
    video_gen_model_path: str = ""
    # Audio Generation (music/SFX)
    music_gen_enabled: bool = False
    music_gen_model_path: str = ""
    sfx_gen_enabled: bool = False
    sfx_gen_model_path: str = ""
    # Translation & Localization
    translation_enabled: bool = False
    translation_engine: str = "seamlessm4t"
    target_languages: str = ""
    # Quality & Safety Gates
    quality_gate_enabled: bool = False
    quality_min_hook: float = 0.3
    toxicity_filter_enabled: bool = False

    @property
    def opencode_model_list(self) -> List[str]:
        """Every opencode model to build a chain link for, in order.

        Same handling as the Ollama list: blanks dropped, duplicates removed,
        and `opencode_model` always first even if it is repeated in the list.
        """
        out: List[str] = []
        for name in (self.opencode_chain_models or "").split(","):
            name = name.strip()
            if name and name not in out:
                out.append(name)
        if self.opencode_model:
            if self.opencode_model in out:
                out.remove(self.opencode_model)
            out.insert(0, self.opencode_model)
        return out

    @property
    def ollama_model_list(self) -> List[str]:
        """Every Ollama model to build a chain link for, in order.

        Blanks are dropped and duplicates removed, so a trailing comma in .env
        cannot produce a link for a model named "".
        """
        out: List[str] = []
        for name in (self.ollama_chain_models or "").split(","):
            name = name.strip()
            if name and name not in out:
                out.append(name)
        if self.ollama_model and self.ollama_model not in out:
            out.insert(0, self.ollama_model)
        return out

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        case_sensitive = False
        extra = "ignore"


settings = Settings()


def fresh_env_value(name: str, default: str = "") -> str:
    """Read one value from .env as it is NOW, not as it was at import.

    The Instagram media URL changes every time the cloudflared quick tunnel
    restarts with a new hostname. Restarting the worker to pick it up would
    abandon whatever topic is mid-render, and a topic is published long after
    the process started, so this one value is read at publish time instead.
    """
    from pathlib import Path

    env_path = Path(__file__).resolve().parents[2] / ".env"
    try:
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            if key.strip() == name:
                return value.strip().strip('"').strip("'")
    except OSError:
        pass
    return getattr(settings, name.lower(), "") or default


# The OpenCode desktop app sets a user-level OPENCODE_SERVER_PASSWORD, and
# pydantic gives process env priority over .env. Inheriting it pointed this
# pipeline at the desktop app's server password while its own server (started
# by PM2, taking the password from .env) kept answering 401 -- so link 1, the
# only working script writer, silently dropped out of every race.
# .env is the single source of truth here: ecosystem.config.js reads the same
# line to start the server. Correcting the value once at import means a
# `pm2 restart --update-env`, a shell that exports the desktop's password, or a
# user-level variable cannot break script generation again.
settings.opencode_server_password = (
    fresh_env_value("OPENCODE_SERVER_PASSWORD")
    or settings.opencode_server_password)