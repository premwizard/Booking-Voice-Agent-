"""All settings, read once from the environment (.env)."""

import os
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, "").strip() or default


@dataclass(frozen=True)
class Settings:
    database_url: str = field(
        default_factory=lambda: _env("DATABASE_URL", "postgresql://localhost:5432/tee_time_agent")
    )

    # The course (fictional)
    course_name: str = field(default_factory=lambda: _env("COURSE_NAME", "Fairway Golf Club"))
    assistant_name: str = field(default_factory=lambda: _env("ASSISTANT_NAME", "Riley"))
    tz: ZoneInfo = field(default_factory=lambda: ZoneInfo(_env("COURSE_TZ", "Asia/Kolkata")))
    currency: str = field(default_factory=lambda: _env("COURSE_CURRENCY", "dollars"))

    # The model chain, tried left to right. See golf/llm.py.
    llm_models: str = field(
        default_factory=lambda: _env(
            "LLM_MODELS",
            "groq:openai/gpt-oss-120b,groq:openai/gpt-oss-20b,groq:qwen/qwen3.8-27b",
        )
    )

    # Local speech models
    stt_model: str = field(
        default_factory=lambda: _env("STT_MODEL", "mlx-community/whisper-small.en-mlx")
    )
    tts_voice: str = field(default_factory=lambda: _env("TTS_VOICE", "en_US-amy-medium"))

    # Phone
    telnyx_public_key: str = field(default_factory=lambda: _env("TELNYX_PUBLIC_KEY"))
    public_host: str = field(default_factory=lambda: _env("PUBLIC_HOST"))
    port: int = field(default_factory=lambda: int(_env("PORT", "8000")))
    web_port: int = field(default_factory=lambda: int(_env("WEB_PORT", "8080")))
    max_calls: int = field(default_factory=lambda: int(_env("MAX_CALLS", "2")))
    max_call_secs: int = field(default_factory=lambda: int(_env("MAX_CALL_SECS", "600")))


settings = Settings()
