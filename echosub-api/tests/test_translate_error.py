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


def _tw(text: str) -> str:
    from opencc import OpenCC

    from services.translator import convert_to_tw

    return convert_to_tw(text, OpenCC("s2twp"), OpenCC("s2t"))


def test_opencc_double_conversion_artifacts_are_fixed():
    assert _tw("我們用 Lean 來證明某些演算法。") == "我們用 Lean 來證明某些演算法。"
    assert _tw("把它寫在程式代碼裡") == "把它寫在程式碼裡"
    assert _tw("寫程序式碼裡") == "寫程式碼裡"
    assert _tw("運算法則") == "運算法則"


def test_opencc_keeps_tw_document_but_converts_simplified():
    # 繁體輸出中的「文件」（document）不可被誤轉成「檔案」
    assert _tw("文件、程式碼註解") == "文件、程式碼註解"
    # 簡體輸出仍照常轉成台灣用語（文件 = file → 檔案、软件 → 軟體）
    simplified = "这个软件的文件和算法"
    assert _tw(simplified) == "這個軟體的檔案和演算法"


class _EmptyThenOkTranslator(TranslatorBackend):
    backend_name = "fake"
    model_name = "fake"

    def __init__(self, settings, replies):
        super().__init__(settings)
        self.replies = list(replies)
        self.calls = 0

    async def load(self) -> None:
        pass

    async def translate(self, text, **kwargs):
        self.calls += 1
        return self.replies.pop(0)


def test_safe_translate_retries_empty_result():
    tr = _EmptyThenOkTranslator(Settings(), ["", "  ", "好的"])
    out = asyncio.run(tr.safe_translate("okay", source_lang="en", target_lang="zh-TW"))
    assert out == "好的" and tr.calls == 3


def test_safe_translate_marks_persistently_empty_result():
    tr = _EmptyThenOkTranslator(Settings(), ["", "", ""])
    out = asyncio.run(tr.safe_translate("like Brett Taylor", source_lang="en", target_lang="zh-TW"))
    assert out == "[翻譯錯誤：模型回傳空白] like Brett Taylor" and tr.calls == 3
