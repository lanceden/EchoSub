from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel

from config import (
    ENV_FILE,
    Settings,
    get_settings,
    is_configured,
    load_settings,
    write_env_file,
)
from services.transcriber import WhisperTranscriber
from services.translator import TranslatorBackend, create_translator

logger = logging.getLogger(__name__)
router = APIRouter()


class SettingsUpdateRequest(BaseModel):
    translator_backend: Literal["local", "openai", "anthropic", "gemini"]
    local_model_id: str | None = None
    openai_base_url: str | None = None
    openai_api_key: str | None = None
    openai_model: str | None = None
    openai_disable_thinking: bool | None = None
    anthropic_base_url: str | None = None
    anthropic_api_key: str | None = None
    anthropic_model: str | None = None
    gemini_base_url: str | None = None
    gemini_api_key: str | None = None
    gemini_model: str | None = None
    whisper_model_id: str | None = None
    whisper_device: str | None = None
    source_lang: str | None = None
    target_lang: str | None = None
    preload_on_startup: bool | None = None
    auto_summary: Literal["off", "queue", "all"] | None = None
    load_now: bool = False


def _get_env_file(request: Request) -> Path:
    return getattr(request.app.state, "env_file", ENV_FILE)


def _mask_api_key(key: str) -> str:
    cleaned = key.strip()
    if not cleaned:
        return ""
    if len(cleaned) <= 6:
        return "*" * len(cleaned)
    return f"{cleaned[:3]}...{cleaned[-3:]}"


def _serialize_settings(settings: Settings, env_file: Path) -> dict:
    return {
        "configured": is_configured(env_file),
        "translator_backend": settings.translator_backend,
        "local_model_id": settings.local_model_id,
        "openai_base_url": settings.openai_base_url,
        "openai_api_key_set": bool(settings.openai_api_key.strip()),
        "openai_api_key_preview": _mask_api_key(settings.openai_api_key),
        "openai_model": settings.openai_model,
        "openai_disable_thinking": settings.openai_disable_thinking,
        "anthropic_base_url": settings.anthropic_base_url,
        "anthropic_api_key_set": bool(settings.anthropic_api_key.strip()),
        "anthropic_api_key_preview": _mask_api_key(settings.anthropic_api_key),
        "anthropic_model": settings.anthropic_model,
        "gemini_base_url": settings.gemini_base_url,
        "gemini_api_key_set": bool(settings.gemini_api_key.strip()),
        "gemini_api_key_preview": _mask_api_key(settings.gemini_api_key),
        "gemini_model": settings.gemini_model,
        "whisper_model_id": settings.whisper_model_id,
        "whisper_device": settings.whisper_device,
        "source_lang": settings.source_lang,
        "target_lang": settings.target_lang,
        "preload_on_startup": settings.preload_on_startup,
        "auto_summary": settings.auto_summary,
    }


@router.get("/settings")
async def get_app_settings(request: Request):
    env_file = _get_env_file(request)
    settings = load_settings(env_file) if env_file != ENV_FILE else get_settings()
    return _serialize_settings(settings, env_file)


@router.post("/settings")
async def update_app_settings(request: Request, body: SettingsUpdateRequest):
    """儲存設定至 .env 並即時熱切換翻譯引擎與 Whisper 設定，免重啟後端。"""
    env_file = _get_env_file(request)
    current = load_settings(env_file) if env_file != ENV_FILE else get_settings()

    local_model_id = (body.local_model_id or current.local_model_id).strip()
    openai_base_url = (body.openai_base_url or current.openai_base_url).strip()
    openai_model = (body.openai_model or current.openai_model).strip()
    anthropic_base_url = (body.anthropic_base_url or current.anthropic_base_url).strip()
    anthropic_model = (body.anthropic_model or current.anthropic_model).strip()
    gemini_base_url = (body.gemini_base_url or current.gemini_base_url).strip()
    gemini_model = (body.gemini_model or current.gemini_model).strip()
    whisper_model_id = (body.whisper_model_id or current.whisper_model_id).strip()
    whisper_device = (body.whisper_device or current.whisper_device).strip()
    source_lang = (body.source_lang or current.source_lang).strip()
    target_lang = (body.target_lang or current.target_lang).strip()
    preload_on_startup = (
        body.preload_on_startup
        if body.preload_on_startup is not None
        else current.preload_on_startup
    )
    openai_disable_thinking = (
        body.openai_disable_thinking
        if body.openai_disable_thinking is not None
        else current.openai_disable_thinking
    )
    auto_summary = (
        body.auto_summary
        if body.auto_summary is not None
        else current.auto_summary
    )

    # 若未傳入新 API Key，保留既有設定值（避免編輯其他欄位時意外清空金鑰）
    if body.openai_api_key is not None and body.openai_api_key.strip():
        openai_api_key = body.openai_api_key.strip()
    else:
        openai_api_key = current.openai_api_key

    if body.anthropic_api_key is not None and body.anthropic_api_key.strip():
        anthropic_api_key = body.anthropic_api_key.strip()
    else:
        anthropic_api_key = current.anthropic_api_key

    if body.gemini_api_key is not None and body.gemini_api_key.strip():
        gemini_api_key = body.gemini_api_key.strip()
    else:
        gemini_api_key = current.gemini_api_key

    updates = {
        "TRANSLATOR_BACKEND": body.translator_backend,
        "LOCAL_MODEL_ID": local_model_id,
        "PRELOAD_ON_STARTUP": "true" if preload_on_startup else "false",
        "OPENAI_BASE_URL": openai_base_url,
        "OPENAI_API_KEY": openai_api_key,
        "OPENAI_MODEL": openai_model,
        "OPENAI_DISABLE_THINKING": "true" if openai_disable_thinking else "false",
        "ANTHROPIC_BASE_URL": anthropic_base_url,
        "ANTHROPIC_API_KEY": anthropic_api_key,
        "ANTHROPIC_MODEL": anthropic_model,
        "GEMINI_BASE_URL": gemini_base_url,
        "GEMINI_API_KEY": gemini_api_key,
        "GEMINI_MODEL": gemini_model,
        "WHISPER_MODEL_ID": whisper_model_id,
        "WHISPER_DEVICE": whisper_device,
        "SOURCE_LANG": source_lang,
        "TARGET_LANG": target_lang,
        "AUTO_SUMMARY": auto_summary,
    }
    write_env_file(env_file, updates)

    if env_file == ENV_FILE:
        get_settings.cache_clear()
        new_settings = get_settings()
    else:
        new_settings = load_settings(env_file)

    # 取消前一次可能還在跑的預載任務
    prev_warmup: asyncio.Task | None = getattr(request.app.state, "warmup_task", None)
    if prev_warmup and not prev_warmup.done():
        prev_warmup.cancel()

    old_translator: TranslatorBackend | None = getattr(
        request.app.state, "translator", None
    )
    if old_translator is not None:
        try:
            await old_translator.aclose()
        except Exception:
            logger.debug("關閉舊翻譯引擎時發生例外", exc_info=True)

    translator_factory = getattr(
        request.app.state, "translator_factory", create_translator
    )
    new_translator: TranslatorBackend = translator_factory(new_settings)
    request.app.state.translator = new_translator
    request.app.state.transcriber = WhisperTranscriber(new_settings)

    # 雲端／相容 API 端點初始化無需下載模型，直接初始化為 ready；
    # 本地模型僅在 load_now=True 時才背景下載／載入
    if body.translator_backend in ("openai", "anthropic", "gemini"):
        await new_translator.load()
    elif body.load_now:
        async def _load_bg() -> None:
            try:
                await new_translator.load()
            except Exception:
                logger.exception("背景載入翻譯模型失敗")

        request.app.state.warmup_task = asyncio.create_task(
            _load_bg(), name="translator-settings-load"
        )

    return {
        "settings": _serialize_settings(new_settings, env_file),
        "health": {
            "status": "ok",
            "configured": is_configured(env_file),
            "backend": new_translator.backend_name,
            "model": new_translator.model_name,
            "model_status": new_translator.status,
            "model_error": new_translator.load_error,
            "whisper_model": new_settings.whisper_model_id,
        },
    }
