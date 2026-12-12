import asyncio

import httpx

from config import Settings
from services.translator import TranslatorBackend, describe_translate_error


def _status_error(status: int, body: dict) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    response = httpx.Response(status, json=body, request=request)
    return httpx.HTTPStatusError("boom", request=request, response=response)


def test_describe_http_error_with_api_message():
    exc = _status_error(401, {"error": {"type": "authentication_error", "message": "invalid x-api-key"}})
    assert describe_translate_error(exc) == "HTTP 401: invalid x-api-key"


def test_describe_http_error_without_body():
    request = httpx.Request("POST", "https://x")
    response = httpx.Response(500, content=b"", request=request)
    exc = httpx.HTTPStatusError("boom", request=request, response=response)
    assert describe_translate_error(exc) == "HTTP 500"


def test_describe_generic_error():
    assert describe_translate_error(ValueError("bad value")) == "ValueError: bad value"


class _FailingTranslator(TranslatorBackend):
    backend_name = "fake"
    model_name = "fake"

    async def load(self) -> None:
        pass

    async def translate(self, text, **kwargs):
        raise _status_error(404, {"error": {"message": "model: claude-x"}})


def test_safe_translate_shows_reason():
    translator = _FailingTranslator(Settings())
    result = asyncio.run(translator.safe_translate("Hello", source_lang="en", target_lang="zh-TW"))
    assert result == "[翻譯錯誤：HTTP 404: model: claude-x] Hello"


def test_openai_disable_thinking_sends_extra_body():
    from services.translator import OpenAICompatibleTranslator

    off = OpenAICompatibleTranslator(Settings(openai_disable_thinking=False))
    on = OpenAICompatibleTranslator(Settings(openai_disable_thinking=True))
    assert off._extra_request_kwargs() == {}
    assert on._extra_request_kwargs() == {
        "extra_body": {"chat_template_kwargs": {"enable_thinking": False}}
    }
