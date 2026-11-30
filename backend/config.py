"""Application settings for SehatCall v2.0 backend."""

from pathlib import Path
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"

    groq_api_key: str = ""
    groq_stt_model: str = "whisper-large-v3-turbo"
    groq_llm_model: str = "openai/gpt-oss-120b"

    sarvam_api_key: str = ""
    sarvam_stt_model: str = "saaras:v2.5"
    sarvam_tts_model: str = "bulbul:v2"

    local_whisper_enabled: bool = False
    local_whisper_model: str = "small"

    database_path: str = str(BASE_DIR / "data" / "sehatcall.db")
    patients_seed_path: str = str(BASE_DIR / "data" / "patients.json")
    demo_reference_now_ist: str = "2026-11-29T10:30:00+05:30"
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000,http://localhost:5173,http://127.0.0.1:5173"

    @field_validator("gemini_api_key", "groq_api_key", "sarvam_api_key", mode="before")
    @classmethod
    def _strip_placeholder_keys(cls, value: object) -> str:
        text = str(value or "").strip()
        lowered = text.lower()
        if not text or lowered.startswith(("your_", "your-", "<", "placeholder", "changeme", "replace_")):
            return ""
        return text

    default_playback_speed: float = 0.9
    slow_playback_speed: float = 0.75
    max_words_per_turn: int = 28
    silence_handoff_seconds: float = 8.0
    max_consecutive_unclear: int = 2

    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    def provider_status(self) -> dict[str, dict[str, object]]:
        return {
            "stt": {
                "sarvam": bool(self.sarvam_api_key),
                "groq_whisper": bool(self.groq_api_key),
                "local_faster_whisper": self.local_whisper_enabled,
            },
            "llm": {
                "gemini": bool(self.gemini_api_key),
                "groq": bool(self.groq_api_key),
                "deterministic_fallback": True,
            },
            "tts": {
                "sarvam_bulbul": bool(self.sarvam_api_key),
                "edge_tts": True,
            },
            "vision": {
                "gemini_vision": bool(self.gemini_api_key),
                "sample_parser_fallback": True,
            },
        }


settings = Settings()
