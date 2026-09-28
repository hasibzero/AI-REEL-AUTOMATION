from pydantic_settings import BaseSettings
from typing import Optional


class Settings(BaseSettings):
    gemini_api_key: str = ""
    n8n_password: str = ""
    comfyui_url: str = "http://comfyui:8188"
    ollama_url: str = "http://ollama:11434"
    kokoro_model_path: str = "/models/kokoro-v0_19.onnx"
    output_dir: str = "/data/output"
    db_path: str = "/data/topics.db"
    default_niche: str = "science"
    callback_secret: str = ""
    redis_url: str = "redis://redis:6379"
    worker_concurrency: int = 1
    log_level: str = "INFO"
    music_dir: str = "/app/music"

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        case_sensitive = False


settings = Settings()