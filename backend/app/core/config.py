from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BASE_DIR.parent


class Settings(BaseSettings):
    """Application settings loaded from environment variables with safe local defaults."""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Application
    APP_NAME: str = "clipgemini"
    APP_ENV: str = "development"
    API_V1_PREFIX: str = "/api/v1"
    DEBUG: bool = True
    SECRET_KEY: str = "dev-only-change-in-production"
    FRONTEND_URL: str = "http://localhost:3000"

    # AI Services (optional during initialization)
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-2.5-flash"
    GEMINI_REQUEST_TIMEOUT_SECONDS: int = 60

    # Video analysis & cost controls
    ANALYSIS_MAX_FRAMES: int = 12
    AUTO_REEL_MAX_FRAMES: int = 36
    ANALYSIS_FRAME_WIDTH: int = 768
    ANALYSIS_SCENE_THRESHOLD: float = 0.3
    ANALYSIS_MIN_SCENE_SECONDS: float = 1.0

    ELEVENLABS_API_KEY: str = ""
    ELEVENLABS_STT_MODEL: str = "scribe_v3"
    ELEVENLABS_SCRIBE_MODEL: str = ""
    ELEVENLABS_TTS_MODEL_ID: str = "eleven_multilingual_v2"
    ELEVENLABS_TTS_VOICE_ID: str = ""
    ELEVENLABS_TIMEOUT_SECONDS: int = 120
    TRANSCRIPTION_DIARIZE_DEFAULT: bool = False
    TRANSCRIPTION_TAG_AUDIO_EVENTS_DEFAULT: bool = True

    @property
    def elevenlabs_stt_model(self) -> str:
        return (self.ELEVENLABS_STT_MODEL or self.ELEVENLABS_SCRIBE_MODEL or "scribe_v3").strip()

    # Database (SQLite local default; Supabase PostgreSQL in production)
    DATABASE_URL: str = f"sqlite:///{(BASE_DIR / 'clipgemini.db').as_posix()}"
    SUPABASE_URL: str = ""
    SUPABASE_SECRET_KEY: str = ""

    # Storage
    STORAGE_BACKEND: str = "local"
    LOCAL_STORAGE_PATH: str = str(PROJECT_ROOT / "storage")
    SUPABASE_BUCKET_ORIGINALS: str = "clipgemini-originals"
    SUPABASE_BUCKET_DERIVED: str = "clipgemini-derived"
    SUPABASE_BUCKET_EXPORTS: str = "clipgemini-exports"
    SUPABASE_SIGNED_URL_TTL: int = 3600

    # Cloudflare R2 / S3-compatible
    R2_ACCOUNT_ID: str = ""
    R2_ACCESS_KEY_ID: str = ""
    R2_SECRET_ACCESS_KEY: str = ""
    R2_BUCKET_NAME: str = ""
    R2_ENDPOINT_URL: str = ""

    # Background processing
    REDIS_URL: str = ""

    # Stock media discovery (official APIs)
    PIXABAY_API_KEY: str = ""
    PEXELS_API_KEY: str = ""
    WIKIMEDIA_USER_AGENT: str = "ClipGemini/1.0 (https://github.com/sarfrazcodes/clipgemini)"
    STOCK_SEARCH_CACHE_TTL_SECONDS: int = 900

    # Upload limits
    MAX_CLIPS_PER_PROJECT: int = 15
    MAX_VIDEOS_PER_PROJECT: int = 20
    MAX_IMAGES_PER_PROJECT: int = 100
    MAX_AUDIO_PER_PROJECT: int = 10
    MAX_SINGLE_FILE_MB: int = 50
    MAX_VIDEO_SIZE_MB: int = 200
    MAX_PROJECT_STORAGE_MB: int = 500
    MAX_TOTAL_APP_STORAGE_MB: int = 950
    UPLOAD_CHUNK_SIZE_BYTES: int = 1024 * 1024  # 1 MB chunks
    ALLOWED_VIDEO_EXTENSIONS: tuple[str, ...] = (".mp4", ".mov", ".webm", ".mkv")
    ALLOWED_IMAGE_EXTENSIONS: tuple[str, ...] = (".jpg", ".jpeg", ".png", ".webp")
    ALLOWED_AUDIO_EXTENSIONS: tuple[str, ...] = (".mp3", ".wav", ".aac", ".m4a")

    # Media processing & rendering timeouts / quality
    FFPROBE_TIMEOUT_SECONDS: int = 30
    FFMPEG_TIMEOUT_SECONDS: int = 60
    RENDER_CLIP_TIMEOUT_SECONDS: int = 300
    RENDER_CONCAT_TIMEOUT_SECONDS: int = 300
    RENDER_FFMPEG_THREADS: int = 2
    RENDER_VIDEO_CRF: int = 23
    RENDER_VIDEO_PRESET: str = "veryfast"
    RENDER_MIN_FREE_DISK_MB: int = 500
    RENDER_STALE_JOB_MINUTES: int = 30

    # HyperFrames motion-graphics composition adapter (Apache-2.0, feature-flagged)
    ENABLE_HYPERFRAMES_RENDER: bool = False
    HYPERFRAMES_CLI_VERSION: str = "0.10.32"
    HYPERFRAMES_BROWSER_PATH: str = "/usr/bin/google-chrome"

    @property
    def max_video_size_bytes(self) -> int:
        if self.STORAGE_BACKEND.lower() == "supabase":
            return min(self.MAX_VIDEO_SIZE_MB, self.MAX_SINGLE_FILE_MB, 50) * 1024 * 1024
        return self.MAX_VIDEO_SIZE_MB * 1024 * 1024

    @property
    def max_single_file_bytes(self) -> int:
        return self.MAX_SINGLE_FILE_MB * 1024 * 1024

    @property
    def max_project_storage_bytes(self) -> int:
        return self.MAX_PROJECT_STORAGE_MB * 1024 * 1024

    @property
    def cors_origins(self) -> list[str]:
        origins = [self.FRONTEND_URL.rstrip("/")]
        if self.APP_ENV == "development":
            for local_origin in ("http://localhost:3000", "http://127.0.0.1:3000"):
                if local_origin not in origins:
                    origins.append(local_origin)
        return origins


@lru_cache
def get_settings() -> Settings:
    return Settings()
