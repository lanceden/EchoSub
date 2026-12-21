from __future__ import annotations

import asyncio
import logging
from abc import ABC, abstractmethod
from typing import Any, Literal

from opencc import OpenCC

from config import Settings
from services.capabilities import LOCAL_MODEL_UNAVAILABLE_MESSAGE, local_model_available

logger = logging.getLogger(__name__)

_LANG_LABELS: dict[str, str] = {
    "en": "English",
    "zh-TW": "Traditional Chinese (Taiwan)",
    "zh-Hant": "Traditional Chinese",
    "zh-CN": "Simplified Chinese",
    "zh": "Chinese",
    "ja": "Japanese",
    "ko": "Korean",
}


def _lang_label(code: str) -> str:
    return _LANG_LABELS.get(code, code)


def _should_convert_tw(target_lang: str) -> bool:
    return target_lang.lower() in {"zh-tw", "zh-hant", "zh_tw", "zh_hant"}


# OpenCC s2twp 對「已經是台灣用字」的文字會重複轉換，轉完後的已知壞詞在此還原
_OPENCC_ARTIFACTS: tuple[tuple[str, str], ...] = (
    ("演演算法", "演算法"),
    ("運演算法則", "運算法則"),
    ("程式程式碼", "程式碼"),
    ("程式式碼", "程式碼"),
    ("程序式碼", "程式碼"),
)
# 繁體輸出中本來就正確、但 s2twp 會誤轉的詞（例如「文件」＝document，會被轉成「檔案」）
_TW_PROTECTED_TERMS: tuple[str, ...] = ("文件",)


def convert_to_tw(text: str, cc: Any, s2t: Any) -> str:
    """簡轉繁（台灣用語）。已是繁體的輸出不會被 OpenCC 破壞原本正確的用詞。"""
    if not text:
        return text
    has_simplified = s2t.convert(text) != text
    protected: dict[str, str] = {}
    if not has_simplified:
        for i, term in enumerate(_TW_PROTECTED_TERMS):
            if term in text:
                mark = chr(0xE000 + i)
                protected[mark] = term
                text = text.replace(term, mark)
    converted = cc.convert(text)
    for mark, term in protected.items():
        converted = converted.replace(mark, term)
    for bad, good in _OPENCC_ARTIFACTS:
        converted = converted.replace(bad, good)
    return converted


def _match_glossary(
    text: str, glossary: list[dict[str, str]] | None
) -> list[tuple[str, str]]:
    if not glossary or not text:
        return []
    text_lower = text.lower()
    matched: list[tuple[str, str]] = []
    for item in glossary:
        src = str(item.get("source", "")).strip()
        tgt = str(item.get("target", "")).strip()
        if src and tgt and src.lower() in text_lower:
            matched.append((src, tgt))
    return matched


def _is_hymt_model(model_id: str) -> bool:
    """HY-MT 系列（含 Ollama 社群版，如 ali6parmak/hy-mt1.5:1.8b）。"""
    lowered = model_id.lower()
    return "hy-mt" in lowered or "hymt" in lowered


def _build_hymt_prompt(
    text: str,
    *,
    target_lang: str,
    glossary: list[dict[str, str]] | None = None,
) -> str:
    """HY-MT 是專用翻譯模型，必須使用官方純淨單句格式（不可附帶前後句與 system 指令，
    否則會把上下文標籤一起翻出或翻錯句）；命中詞彙表時以官方詞彙格式附帶。"""
    tgt_name = (
        "Chinese" if target_lang.lower().startswith("zh") else _lang_label(target_lang)
    )
    matched_terms = _match_glossary(text, glossary)
    prefix = ""
    if matched_terms:
        term_notes = "; ".join(f"{s} -> {t}" for s, t in matched_terms)
        prefix = f"Refer to the glossary ({term_notes}). "
    return (
        f"{prefix}Translate the following segment into {tgt_name}, "
        f"without additional explanation.\n\n{text}"
    )


def _is_ollama_url(base_url: str | None) -> bool:
    """Ollama 預設埠 11434，或網址中含 ollama 字樣。"""
    if not base_url:
        return False
    lowered = base_url.lower()
    return ":11434" in lowered or "ollama" in lowered


def _build_subtitle_prompt(
    text: str,
    *,
    source_lang: str,
    target_lang: str,
    prev_text: str | None = None,
    next_text: str | None = None,
    glossary: list[dict[str, str]] | None = None,
    instruction: str | None = None,
) -> str:
    src = _lang_label(source_lang)
    tgt = _lang_label(target_lang)

    extra_blocks: list[str] = []
    matched_terms = _match_glossary(text, glossary)
    if matched_terms:
        terms_lines = "\n".join(f"- {s} => {t}" for s, t in matched_terms)
        extra_blocks.append(f"Glossary (use these exact translations):\n{terms_lines}")

    if instruction and instruction.strip():
        extra_blocks.append(f"Additional instruction: {instruction.strip()}")

    context_parts: list[str] = []
    if prev_text:
        context_parts.append(f"Previous line: {prev_text}")
    if next_text:
        context_parts.append(f"Next line: {next_text}")
    if context_parts:
        extra_blocks.append("\n".join(context_parts))

    if extra_blocks:
        extra_text = "\n\n".join(extra_blocks)
        return (
            f"Translate the target subtitle line from {src} into natural {tgt}. "
            "Use surrounding lines only for context and follow any glossary or instructions. "
            "Output ONLY the translation of the target line with no explanation or quotes.\n\n"
            f"{extra_text}\n\n"
            f"Target line: {text}"
        )

    return (
        f"Translate the following subtitle line from {src} into natural {tgt}. "
        "Output ONLY the translation with no explanation or quotes.\n\n"
        f"{text}"
    )


FATAL_HTTP_STATUS_CODES: frozenset[int] = frozenset({401, 403, 404, 409, 410})
MAX_CONSECUTIVE_TRANSLATION_FAILURES = 3
_ERROR_TRANSLATION_PREFIX = "[翻譯錯誤："


class TranslationFatalError(RuntimeError):
    """翻譯後端發生無法靠重試恢復的錯誤（如認證失敗、模型不可用、連續失敗熔斷），須立即中止任務。"""


def _extract_http_status(exc: Exception) -> int | None:
    status = getattr(exc, "status_code", None)
    if isinstance(status, int):
        return status
    response = getattr(exc, "response", None)
    resp_status = getattr(response, "status_code", None)
    if isinstance(resp_status, int):
        return resp_status
    return None


def is_fatal_translate_error(exc: Exception) -> bool:
    if isinstance(exc, TranslationFatalError):
        return True
    status = _extract_http_status(exc)
    return status in FATAL_HTTP_STATUS_CODES


def is_error_translation(text: str) -> bool:
    return text.startswith(_ERROR_TRANSLATION_PREFIX)


def describe_translate_error(exc: Exception) -> str:
    """把翻譯例外整理成一行簡短原因（HTTP 狀態碼與 API 回傳訊息），供字幕與 log 顯示。"""
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    if status is not None:
        detail = ""
        try:
            data = response.json()
            err = data.get("error") if isinstance(data, dict) else None
            if isinstance(err, dict):
                detail = str(err.get("message") or "")
            elif err:
                detail = str(err)
        except Exception:
            detail = (getattr(response, "text", "") or "")[:120]
        detail = " ".join(detail.split())[:160]
        return f"HTTP {status}: {detail}" if detail else f"HTTP {status}"
    message = " ".join(str(exc).split())[:160]
    return f"{type(exc).__name__}: {message}" if message else type(exc).__name__


class TranslatorBackend(ABC):
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._cc = OpenCC(settings.opencc_config) if settings.opencc_config else None
        self._s2t = OpenCC("s2t")
        self.status: Literal["idle", "loading", "ready", "error"] = "idle"
        self.load_error: str | None = None

    @property
    @abstractmethod
    def backend_name(self) -> str:
        ...

    @property
    @abstractmethod
    def model_name(self) -> str:
        ...

    async def load(self) -> None:
        """在 FastAPI lifespan 啟動時載入模型或初始化連線。"""

    async def aclose(self) -> None:
        """在 FastAPI lifespan 結束時釋放資源。"""

    @abstractmethod
    async def translate(
        self,
        text: str,
        *,
        source_lang: str,
        target_lang: str,
        prev_text: str | None = None,
        next_text: str | None = None,
        glossary: list[dict[str, str]] | None = None,
        instruction: str | None = None,
    ) -> str:
        ...

    def clean_output(
        self, text: str, target_lang: str, *, strip_quotes: bool = True
    ) -> str:
        cleaned = text.strip()
        if strip_quotes:
            cleaned = cleaned.strip('"').strip("'")
        # 移除部分推理模型可能輸出的 <think>...</think> 標籤
        if "</think>" in cleaned:
            cleaned = cleaned.split("</think>", 1)[1].strip()
        if self._cc and _should_convert_tw(target_lang):
            cleaned = convert_to_tw(cleaned, self._cc, self._s2t)
        return cleaned

    def postprocess(self, text: str, target_lang: str) -> str:
        return self.clean_output(text, target_lang, strip_quotes=True)

    async def generate_text(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        max_tokens: int = 2048,
        temperature: float = 0.2,
        target_lang: str = "zh-TW",
    ) -> str:
        """通用長文／摘要生成介面，供章節大綱與筆記使用。"""
        raise NotImplementedError(
            f"Backend '{self.backend_name}' does not support generate_text"
        )

    async def safe_translate(
        self,
        text: str,
        *,
        source_lang: str,
        target_lang: str,
        prev_text: str | None = None,
        next_text: str | None = None,
        glossary: list[dict[str, str]] | None = None,
        instruction: str | None = None,
        raise_on_fatal: bool = False,
    ) -> str:
        if not text.strip():
            return ""
        if len(text) > self.settings.max_input_chars:
            return "[內容過長略過]"
        try:
            kwargs: dict[str, Any] = {
                "source_lang": source_lang,
                "target_lang": target_lang,
                "prev_text": prev_text,
                "next_text": next_text,
            }
            if glossary:
                kwargs["glossary"] = glossary
            if instruction:
                kwargs["instruction"] = instruction
            for attempt in range(3):
                result = await self.translate(text, **kwargs)
                cleaned = self.postprocess(result, target_lang)
                if cleaned.strip():
                    return cleaned
                logger.warning("模型回傳空白譯文（第 %d 次），重試: %s", attempt + 1, text[:80])
            return f"[翻譯錯誤：模型回傳空白] {text}"
        except Exception as exc:
            if raise_on_fatal and is_fatal_translate_error(exc):
                raise TranslationFatalError(
                    f"翻譯服務錯誤（{describe_translate_error(exc)}），已中止任務"
                ) from exc
            logger.exception("翻譯失敗: %s", text[:80])
            return f"[翻譯錯誤：{describe_translate_error(exc)}] {text}"


class LocalTransformersTranslator(TranslatorBackend):
    """使用新版 Transformers (AutoModelForCausalLM + apply_chat_template) 跑本地翻譯模型。"""

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self._model: Any = None
        self._tokenizer_or_processor: Any = None
        model_lower = settings.local_model_id.lower()
        self._is_translategemma = "translategemma" in model_lower
        self._is_hymt = _is_hymt_model(model_lower)
        self._lock = asyncio.Lock()
        self._load_lock = asyncio.Lock()
        self._loaded = False

    @property
    def backend_name(self) -> str:
        return "local"

    @property
    def model_name(self) -> str:
        return self.settings.local_model_id

    def _load_sync(self) -> None:
        if not local_model_available():
            raise RuntimeError(LOCAL_MODEL_UNAVAILABLE_MESSAGE)
        import torch
        from transformers import AutoModelForCausalLM, AutoProcessor, AutoTokenizer

        model_id = self.settings.local_model_id
        dtype = torch.bfloat16 if torch.cuda.is_available() else torch.float32

        logger.info("載入本地翻譯模型: %s (dtype=%s)", model_id, dtype)
        if self._is_translategemma:
            self._tokenizer_or_processor = AutoProcessor.from_pretrained(model_id)
        else:
            self._tokenizer_or_processor = AutoTokenizer.from_pretrained(model_id)

        self._model = AutoModelForCausalLM.from_pretrained(
            model_id,
            dtype=dtype,
            device_map="auto",
            use_kernels=False,
        )
        self._model.eval()

    async def load(self) -> None:
        if self._loaded:
            return
        async with self._load_lock:
            if self._loaded:
                return
            self.status = "loading"
            self.load_error = None
            try:
                await asyncio.to_thread(self._load_sync)
            except Exception as exc:
                self.status = "error"
                self.load_error = str(exc)
                raise
            self._loaded = True
            self.status = "ready"

    def _generate_sync(
        self,
        text: str,
        *,
        source_lang: str,
        target_lang: str,
        prev_text: str | None = None,
        next_text: str | None = None,
        glossary: list[dict[str, str]] | None = None,
        instruction: str | None = None,
    ) -> str:
        import torch

        if self._model is None or self._tokenizer_or_processor is None:
            raise RuntimeError("模型尚未載入完成")

        if self._is_translategemma:
            # TranslateGemma 使用結構化訊息格式
            messages = [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "source_lang_code": source_lang,
                            "target_lang_code": target_lang,
                            "text": text,
                        }
                    ],
                }
            ]
        elif self._is_hymt:
            prompt = _build_hymt_prompt(text, target_lang=target_lang, glossary=glossary)
            messages = [{"role": "user", "content": prompt}]
        else:
            prompt = _build_subtitle_prompt(
                text,
                source_lang=source_lang,
                target_lang=target_lang,
                prev_text=prev_text,
                next_text=next_text,
                glossary=glossary,
                instruction=instruction,
            )
            messages = [{"role": "user", "content": prompt}]

        return self._run_local_messages_sync(
            messages, max_new_tokens=self.settings.local_max_new_tokens
        )

    def _run_local_messages_sync(
        self, messages: list[dict[str, str]], *, max_new_tokens: int
    ) -> str:
        import torch

        encoded = self._tokenizer_or_processor.apply_chat_template(
            messages,
            tokenize=True,
            add_generation_prompt=True,
            return_dict=True,
            return_tensors="pt",
        )

        if hasattr(encoded, "to"):
            model_inputs = encoded.to(self._model.device)
        else:
            model_inputs = {"input_ids": encoded.to(self._model.device)}

        input_len = model_inputs["input_ids"].shape[1]

        with torch.inference_mode():
            outputs = self._model.generate(
                **model_inputs,
                max_new_tokens=max_new_tokens,
                do_sample=False,
            )

        generated_ids = outputs[0][input_len:]
        return self._tokenizer_or_processor.decode(
            generated_ids, skip_special_tokens=True
        )

    async def generate_text(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        max_tokens: int = 2048,
        temperature: float = 0.2,
        target_lang: str = "zh-TW",
    ) -> str:
        del temperature  # 本地模型固定使用貪婪解碼
        await self.load()
        messages = [
            {"role": "user", "content": f"{system_prompt}\n\n{user_prompt}".strip()}
        ]
        async with self._lock:
            raw = await asyncio.to_thread(
                self._run_local_messages_sync,
                messages,
                max_new_tokens=max(
                    self.settings.local_max_new_tokens, min(max_tokens, 2048)
                ),
            )
        return self.clean_output(raw, target_lang, strip_quotes=False)

    async def translate(
        self,
        text: str,
        *,
        source_lang: str,
        target_lang: str,
        prev_text: str | None = None,
        next_text: str | None = None,
        glossary: list[dict[str, str]] | None = None,
        instruction: str | None = None,
    ) -> str:
        await self.load()
        async with self._lock:
            return await asyncio.to_thread(
                self._generate_sync,
                text,
                source_lang=source_lang,
                target_lang=target_lang,
                prev_text=prev_text,
                next_text=next_text,
                glossary=glossary,
                instruction=instruction,
            )


class OpenAICompatibleTranslator(TranslatorBackend):
    """透過 OpenAI 相容 API 翻譯（支援 Ollama / LM Studio / OpenAI / Gemini 等）。"""

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self._client: Any = None
        self._is_hymt = _is_hymt_model(settings.openai_model)

    @property
    def backend_name(self) -> str:
        return "openai"

    def _extra_request_kwargs(self) -> dict[str, Any]:
        """依設定附加請求參數以關閉推理模型的思考過程。

        - Ollama 會忽略 chat_template_kwargs，需改送 reasoning_effort="none"。
        - vLLM / llama.cpp / LM Studio 等則吃 chat_template_kwargs.enable_thinking=false。
        """
        if not self.settings.openai_disable_thinking:
            return {}
        if _is_ollama_url(self.settings.openai_base_url):
            return {"reasoning_effort": "none"}
        return {"extra_body": {"chat_template_kwargs": {"enable_thinking": False}}}

    @property
    def model_name(self) -> str:
        return self.settings.openai_model

    async def load(self) -> None:
        self.status = "loading"
        self.load_error = None
        try:
            from openai import AsyncOpenAI

            self._client = AsyncOpenAI(
                base_url=self.settings.openai_base_url,
                api_key=self.settings.openai_api_key,
            )
            logger.info(
                "初始化 OpenAI 相容翻譯端點: %s (model=%s)",
                self.settings.openai_base_url,
                self.settings.openai_model,
            )
            self.status = "ready"
        except Exception as exc:
            self.status = "error"
            self.load_error = str(exc)
            raise

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.close()
            self._client = None

    async def translate(
        self,
        text: str,
        *,
        source_lang: str,
        target_lang: str,
        prev_text: str | None = None,
        next_text: str | None = None,
        glossary: list[dict[str, str]] | None = None,
        instruction: str | None = None,
    ) -> str:
        if self._client is None:
            await self.load()

        if self._is_hymt:
            messages = [
                {
                    "role": "user",
                    "content": _build_hymt_prompt(
                        text, target_lang=target_lang, glossary=glossary
                    ),
                }
            ]
        else:
            prompt = _build_subtitle_prompt(
                text,
                source_lang=source_lang,
                target_lang=target_lang,
                prev_text=prev_text,
                next_text=next_text,
                glossary=glossary,
                instruction=instruction,
            )
            messages = [
                {
                    "role": "system",
                    "content": "You are a concise, accurate subtitle translator.",
                },
                {"role": "user", "content": prompt},
            ]

        response = await self._client.chat.completions.create(
            model=self.settings.openai_model,
            temperature=0.2,
            messages=messages,
            **self._extra_request_kwargs(),
        )
        return response.choices[0].message.content or ""

    async def generate_text(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        max_tokens: int = 2048,
        temperature: float = 0.2,
        target_lang: str = "zh-TW",
    ) -> str:
        if self._client is None:
            await self.load()

        response = await self._client.chat.completions.create(
            model=self.settings.openai_model,
            temperature=temperature,
            max_tokens=max_tokens,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],            **self._extra_request_kwargs(),
        )
        raw = response.choices[0].message.content or ""
        return self.clean_output(raw, target_lang, strip_quotes=False)


class AnthropicTranslator(TranslatorBackend):
    """透過 Anthropic Claude Messages API 翻譯。"""

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self._client: Any = None

    @property
    def backend_name(self) -> str:
        return "anthropic"

    @property
    def model_name(self) -> str:
        return self.settings.anthropic_model

    async def load(self) -> None:
        self.status = "loading"
        self.load_error = None
        try:
            import httpx

            base_url = self.settings.anthropic_base_url.rstrip("/") or "https://api.anthropic.com"
            self._client = httpx.AsyncClient(
                base_url=base_url,
                timeout=60.0,
                headers={
                    "x-api-key": self.settings.anthropic_api_key,
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json",
                },
            )
            logger.info(
                "初始化 Anthropic Claude 翻譯端點: %s (model=%s)",
                base_url,
                self.settings.anthropic_model,
            )
            self.status = "ready"
        except Exception as exc:
            self.status = "error"
            self.load_error = str(exc)
            raise

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _post_messages(self, payload: dict[str, Any]) -> dict[str, Any]:
        """呼叫 Messages API；新版模型（如 Haiku 5.x）已棄用 temperature，遇 400 時自動移除後重試。"""
        response = await self._client.post("/v1/messages", json=payload)
        if response.status_code == 400 and "temperature" in payload and "temperature" in response.text:
            payload = {k: v for k, v in payload.items() if k != "temperature"}
            response = await self._client.post("/v1/messages", json=payload)
        response.raise_for_status()
        return response.json()

    async def translate(
        self,
        text: str,
        *,
        source_lang: str,
        target_lang: str,
        prev_text: str | None = None,
        next_text: str | None = None,
        glossary: list[dict[str, str]] | None = None,
        instruction: str | None = None,
    ) -> str:
        if self._client is None:
            await self.load()

        prompt = _build_subtitle_prompt(
            text,
            source_lang=source_lang,
            target_lang=target_lang,
            prev_text=prev_text,
            next_text=next_text,
            glossary=glossary,
            instruction=instruction,
        )

        data = await self._post_messages(
            {
                "model": self.settings.anthropic_model,
                "max_tokens": 512,
                "temperature": 0.2,
                "system": "You are a concise, accurate subtitle translator.",
                "messages": [{"role": "user", "content": prompt}],
            }
        )
        blocks = data.get("content", [])
        return "".join(
            block.get("text", "")
            for block in blocks
            if isinstance(block, dict) and block.get("type") == "text"
        )

    async def generate_text(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        max_tokens: int = 2048,
        temperature: float = 0.2,
        target_lang: str = "zh-TW",
    ) -> str:
        if self._client is None:
            await self.load()

        data = await self._post_messages(
            {
                "model": self.settings.anthropic_model,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "system": system_prompt,
                "messages": [{"role": "user", "content": user_prompt}],
            }
        )
        blocks = data.get("content", [])
        raw = "".join(
            block.get("text", "")
            for block in blocks
            if isinstance(block, dict) and block.get("type") == "text"
        )
        return self.clean_output(raw, target_lang, strip_quotes=False)


class GeminiTranslator(TranslatorBackend):
    """透過 Google Gemini OpenAI 相容端點翻譯。"""

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self._client: Any = None

    @property
    def backend_name(self) -> str:
        return "gemini"

    @property
    def model_name(self) -> str:
        return self.settings.gemini_model

    async def load(self) -> None:
        self.status = "loading"
        self.load_error = None
        try:
            from openai import AsyncOpenAI

            base_url = (
                self.settings.gemini_base_url.strip()
                or "https://generativelanguage.googleapis.com/v1beta/openai/"
            )
            self._client = AsyncOpenAI(
                base_url=base_url,
                api_key=self.settings.gemini_api_key,
            )
            logger.info(
                "初始化 Google Gemini 翻譯端點: %s (model=%s)",
                base_url,
                self.settings.gemini_model,
            )
            self.status = "ready"
        except Exception as exc:
            self.status = "error"
            self.load_error = str(exc)
            raise

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.close()
            self._client = None

    async def translate(
        self,
        text: str,
        *,
        source_lang: str,
        target_lang: str,
        prev_text: str | None = None,
        next_text: str | None = None,
        glossary: list[dict[str, str]] | None = None,
        instruction: str | None = None,
    ) -> str:
        if self._client is None:
            await self.load()

        prompt = _build_subtitle_prompt(
            text,
            source_lang=source_lang,
            target_lang=target_lang,
            prev_text=prev_text,
            next_text=next_text,
            glossary=glossary,
            instruction=instruction,
        )

        response = await self._client.chat.completions.create(
            model=self.settings.gemini_model,
            temperature=0.2,
            messages=[
                {
                    "role": "system",
                    "content": "You are a concise, accurate subtitle translator.",
                },
                {"role": "user", "content": prompt},
            ],
        )
        return response.choices[0].message.content or ""

    async def generate_text(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        max_tokens: int = 2048,
        temperature: float = 0.2,
        target_lang: str = "zh-TW",
    ) -> str:
        if self._client is None:
            await self.load()

        response = await self._client.chat.completions.create(
            model=self.settings.gemini_model,
            temperature=temperature,
            max_tokens=max_tokens,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        )
        raw = response.choices[0].message.content or ""
        return self.clean_output(raw, target_lang, strip_quotes=False)


def create_translator(settings: Settings) -> TranslatorBackend:
    if settings.translator_backend == "openai":
        return OpenAICompatibleTranslator(settings)
    if settings.translator_backend == "anthropic":
        return AnthropicTranslator(settings)
    if settings.translator_backend == "gemini":
        return GeminiTranslator(settings)
    return LocalTransformersTranslator(settings)
