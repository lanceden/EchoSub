from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from config import (
    ENV_FILE,
    Settings,
    get_settings,
    is_configured,
    load_settings,
    write_env_file,
)
from services.capabilities import (
    local_model_available,
    local_model_downloaded,
    whisper_gpu_available,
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


class ListModelsRequest(BaseModel):
    backend: Literal["openai", "anthropic", "gemini"]
    base_url: str | None = None
    api_key: str | None = None


def _get_env_file(request: Request) -> Path:
    return getattr(request.app.state, "env_file", ENV_FILE)


def _mask_api_key(key: str) -> str:
    cleaned = key.strip()
    if not cleaned:
        return ""
    if len(cleaned) <= 6:
        return "*" * len(cleaned)
    return f"{cleaned[:3]}...{cleaned[-3:]}"


async def _capabilities(local_model_id: str) -> dict:
    """選用元件的可用狀態，供設定視窗標示。"""
    return {
        "local_model_available": local_model_available(),
        "local_model_downloaded": await asyncio.to_thread(local_model_downloaded, local_model_id),
        "whisper_gpu_available": await asyncio.to_thread(whisper_gpu_available),
    }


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
    return {**_serialize_settings(settings, env_file), **await _capabilities(settings.local_model_id)}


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


def _extract_error_detail(resp: httpx.Response) -> str:
    try:
        payload = resp.json()
        if isinstance(payload, dict):
            err = payload.get("error")
            if isinstance(err, dict) and err.get("message"):
                return str(err["message"])
            if payload.get("message"):
                return str(payload["message"])
            if payload.get("detail"):
                return str(payload["detail"])
    except Exception:
        pass
    text = resp.text.strip()
    return text[:200] if text else f"HTTP {resp.status_code}"


def _parse_models_payload(payload: object, strip_models_prefix: bool = False) -> list[dict[str, str]]:
    if not isinstance(payload, dict):
        return []
    raw_items = payload.get("data")
    if not isinstance(raw_items, list):
        raw_items = payload.get("models")
    if not isinstance(raw_items, list):
        return []

    seen: set[str] = set()
    models: list[dict[str, str]] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        raw_id = str(item.get("id") or item.get("name") or "").strip()
        if not raw_id:
            continue
        model_id = (
            raw_id[len("models/") :]
            if strip_models_prefix and raw_id.startswith("models/")
            else raw_id
        )
        if not model_id or model_id in seen:
            continue
        seen.add(model_id)
        display_name = str(item.get("display_name") or item.get("displayName") or "").strip()
        label = f"{display_name} ({model_id})" if display_name and display_name != model_id else model_id
        models.append({"id": model_id, "label": label})
    return models


@router.post("/settings/models")
async def list_provider_models(request: Request, body: ListModelsRequest):
    """向 OpenAI / Ollama / Anthropic / Gemini 端點即時查詢可用模型清單。"""
    env_file = _get_env_file(request)
    current = load_settings(env_file) if env_file != ENV_FILE else get_settings()

    if body.backend == "anthropic":
        api_key = (body.api_key or "").strip() or current.anthropic_api_key.strip()
        if not api_key:
            raise HTTPException(status_code=400, detail="請先填入 Claude API Key 再查詢模型清單")
        base_url = ((body.base_url or "").strip() or current.anthropic_base_url or "https://api.anthropic.com").rstrip("/")
        url = f"{base_url}/models" if base_url.endswith("/v1") else f"{base_url}/v1/models"
        headers = {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        }
        strip_prefix = False
    elif body.backend == "gemini":
        api_key = (body.api_key or "").strip() or current.gemini_api_key.strip()
        if not api_key:
            raise HTTPException(status_code=400, detail="請先填入 Gemini API Key 再查詢模型清單")
        base_url = (
            (body.base_url or "").strip()
            or current.gemini_base_url
            or "https://generativelanguage.googleapis.com/v1beta/openai/"
        ).rstrip("/")
        url = f"{base_url}/models"
        headers = {"Authorization": f"Bearer {api_key}"}
        strip_prefix = True
    else:
        api_key = (body.api_key or "").strip() or current.openai_api_key.strip()
        base_url = (
            (body.base_url or "").strip()
            or current.openai_base_url
            or "http://localhost:11434/v1"
        ).rstrip("/")
        url = f"{base_url}/models"
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        strip_prefix = False

    client_override: httpx.AsyncClient | None = getattr(
        request.app.state, "models_http_client", None
    )
    try:
        if client_override is not None:
            resp = await client_override.get(url, headers=headers)
        else:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(url, headers=headers)
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"無法連線至模型清單端點：{exc}",
        ) from exc

    if resp.status_code >= 400:
        raise HTTPException(
            status_code=resp.status_code,
            detail=f"查詢模型清單失敗（HTTP {resp.status_code}）：{_extract_error_detail(resp)}",
        )

    try:
        payload = resp.json()
    except ValueError as exc:
        raise HTTPException(
            status_code=502,
            detail="模型清單端點回傳了非 JSON 格式的內容",
        ) from exc

    models = _parse_models_payload(payload, strip_models_prefix=strip_prefix)
    return {"models": models, "count": len(models)}
