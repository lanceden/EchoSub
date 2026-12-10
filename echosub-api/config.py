from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # 翻譯後端：local（本地 Hugging Face 模型）或 openai（OpenAI 相容 API，如 Ollama / Gemini / OpenAI）
    translator_backend: Literal["local", "openai"] = "local"

    # 本地翻譯模型設定（預設使用免申請權限的輕量翻譯模型）
    # 也可改成 "tencent/HY-MT1.5-7B"、"google/translategemma-4b-it"（需 HF token）或 "Qwen/Qwen3-4B"
    local_model_id: str = "tencent/HY-MT1.5-1.8B"
    local_max_new_tokens: int = 512

    # OpenAI 相容 API 設定（預設指向本機 Ollama）
    openai_base_url: str = "http://localhost:11434/v1"
    openai_api_key: str = "ollama"
    openai_model: str = "qwen3:8b"

    # Whisper 本地語音辨識設定（faster-whisper，第一次用到才延遲載入）
    whisper_model_id: str = "large-v3-turbo"
    whisper_device: str = "auto"  # auto / cuda / cpu
    whisper_compute_type: str = "auto"  # auto / float16 / int8

    # 語言與字幕設定
    source_lang: str = "en"
    target_lang: str = "zh-TW"
    opencc_config: str = "s2twp"
    max_input_chars: int = 1500
    context_window: int = 1  # 翻譯時附帶前後幾句作為上下文

    # CORS 設定（逗號分隔）
    cors_origins: str = "http://localhost:3000,http://localhost:3001"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
