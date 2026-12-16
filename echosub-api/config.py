from functools import lru_cache
import os
from pathlib import Path
import shutil
import sys
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

LEGACY_ENV_FILE = Path(__file__).resolve().parent / ".env"


def get_data_dir() -> Path:
    """回傳跨版本持久保存 SQLite、.env 與快取的使用者資料目錄（Windows 預設為 %APPDATA%\\EchoSub）。"""
    override = os.environ.get("ECHOSUB_DATA_DIR", "").strip()
    if override:
        data_dir = Path(override).expanduser()
    elif sys.platform == "win32":
        appdata = os.environ.get("APPDATA", "").strip()
        base = Path(appdata) if appdata else (Path.home() / "AppData" / "Roaming")
        data_dir = base / "EchoSub"
    elif sys.platform == "darwin":
        data_dir = Path.home() / "Library" / "Application Support" / "EchoSub"
    else:
        xdg = os.environ.get("XDG_DATA_HOME", "").strip()
        base = Path(xdg) if xdg else (Path.home() / ".local" / "share")
        data_dir = base / "echosub"
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir


def resolve_env_file() -> Path:
    """回傳使用者資料目錄內的 .env，若尚未存在且舊目錄有 .env 則自動單次複製遷移。"""
    target = get_data_dir() / ".env"
    if not target.is_file() and LEGACY_ENV_FILE.is_file():
        try:
            shutil.copy2(LEGACY_ENV_FILE, target)
        except OSError:
            return LEGACY_ENV_FILE
    return target


ENV_FILE = resolve_env_file()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # 翻譯後端：local（本地 Hugging Face 模型）、openai（OpenAI / Ollama）、anthropic（Claude）或 gemini（Google Gemini）
    translator_backend: Literal["local", "openai", "anthropic", "gemini"] = "local"

    # 本地翻譯模型設定（預設使用免申請權限的輕量翻譯模型）
    # 也可改成 "tencent/HY-MT1.5-7B"、"google/translategemma-4b-it"（需 HF token）或 "Qwen/Qwen3-4B"
    local_model_id: str = "tencent/HY-MT1.5-1.8B"
    local_max_new_tokens: int = 512

    # 是否於後端啟動時自動預載本地模型（預設關閉，避免未經確認就自動下載數 GB 權重）
    preload_on_startup: bool = False

    # OpenAI 相容 API 設定（預設指向本機 Ollama，也可改接 OpenAI / Gemini）
    openai_base_url: str = "http://localhost:11434/v1"
    openai_api_key: str = "ollama"
    openai_model: str = "qwen3:8b"
    # 對 Qwen3 等推理模型送出 chat_template_kwargs.enable_thinking=false，略過冗長的思考過程以大幅加速翻譯
    # （適用 vLLM / oMLX / llama.cpp 等；預設關閉，不改變送給其他端點的請求內容）
    openai_disable_thinking: bool = False

    # Anthropic Claude API 設定
    anthropic_base_url: str = "https://api.anthropic.com"
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-haiku-5-5"

    # Google Gemini API 設定（透過 Google 官方 OpenAI 相容端點）
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-4-hydrogen"

    # Whisper 本地語音辨識設定（faster-whisper，第一次用到才延遲載入）
    whisper_model_id: str = "large-v3-turbo"
    whisper_device: str = "auto"  # auto / cuda / cpu
    whisper_compute_type: str = "auto"  # auto / float16 / int8
    # 轉錄完成後立即卸載模型以釋放 VRAM／記憶體（連續轉錄多個檔案時每次需重新載入）
    whisper_unload_after_use: bool = True

    # 語言與字幕設定
    source_lang: str = "en"
    target_lang: str = "zh-TW"
    opencc_config: str = "s2twp"
    max_input_chars: int = 1500
    context_window: int = 1  # 翻譯時附帶前後幾句作為上下文
    auto_summary: Literal["off", "queue", "all"] = "off"

    # 翻譯品質模式（fast：逐句即時串流；high：批次上下文 + 索引防錯行 + 自動術語表）
    online_translation_quality: Literal["fast", "high"] = "fast"
    local_translation_quality: Literal["fast", "high"] = "high"
    srt_translation_quality: Literal["fast", "high"] = "high"
    high_quality_batch_size: int = 40
    high_quality_auto_glossary: bool = True

    # CORS 設定（逗號分隔）
    cors_origins: str = "http://localhost:3000,http://localhost:3001"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


def is_configured(env_file: Path = ENV_FILE) -> bool:
    """只要 .env 已建立（由使用者手動建立或透過設定視窗儲存），即視為已完成初始設定。"""
    return env_file.is_file()


def load_settings(env_file: Path = ENV_FILE) -> Settings:
    return Settings(_env_file=env_file)


def write_env_file(env_file: Path, updates: dict[str, str]) -> None:
    """更新或寫入 .env 檔案，保留既有的註解與其他自訂環境變數。"""
    existing_lines: list[str] = []
    if env_file.is_file():
        existing_lines = env_file.read_text(encoding="utf-8").splitlines()

    remaining = dict(updates)
    new_lines: list[str] = []
    for line in existing_lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            new_lines.append(line)
            continue
        key = stripped.split("=", 1)[0].strip()
        if key in remaining:
            new_lines.append(f"{key}={remaining.pop(key)}")
        else:
            new_lines.append(line)

    for key, val in remaining.items():
        new_lines.append(f"{key}={val}")

    env_file.parent.mkdir(parents=True, exist_ok=True)
    env_file.write_text("\n".join(new_lines).rstrip() + "\n", encoding="utf-8")


@lru_cache
def get_settings() -> Settings:
    return Settings()
