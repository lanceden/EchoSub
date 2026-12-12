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

    # 明確指定非 Ollama 端點（vLLM / llama.cpp 等），避免受本機 .env 或預設值影響
    url = "http://127.0.0.1:8080/v1"
    off = OpenAICompatibleTranslator(
        Settings(openai_disable_thinking=False, openai_base_url=url)
    )
    on = OpenAICompatibleTranslator(
        Settings(openai_disable_thinking=True, openai_base_url=url)
    )
    assert off._extra_request_kwargs() == {}
    assert on._extra_request_kwargs() == {
        "extra_body": {"chat_template_kwargs": {"enable_thinking": False}}
    }


def test_openai_disable_thinking_uses_reasoning_effort_for_ollama():
    # Ollama 會忽略 chat_template_kwargs，需改送 reasoning_effort="none" 才能關閉思考
    from services.translator import OpenAICompatibleTranslator

    for url in ("http://127.0.0.1:11434/v1", "http://my-ollama-box/v1"):
        on = OpenAICompatibleTranslator(
            Settings(openai_disable_thinking=True, openai_base_url=url)
        )
        assert on._extra_request_kwargs() == {"reasoning_effort": "none"}
    off = OpenAICompatibleTranslator(
        Settings(openai_disable_thinking=False, openai_base_url="http://127.0.0.1:11434/v1")
    )
    assert off._extra_request_kwargs() == {}


class _FakeCompletions:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def create(self, **kwargs):
        from types import SimpleNamespace

        self.calls.append(kwargs)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="譯文"))]
        )


def _openai_with_fake_client(model: str):
    from types import SimpleNamespace

    from services.translator import OpenAICompatibleTranslator

    translator = OpenAICompatibleTranslator(Settings(openai_model=model))
    completions = _FakeCompletions()
    translator._client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    return translator, completions


def test_openai_hymt_uses_official_single_segment_prompt():
    # HY-MT 收到前後句上下文時會把「上一行：」等標籤一起翻出，必須用官方單句格式
    translator, completions = _openai_with_fake_client("ali6parmak/hy-mt1.5:1.8b")
    asyncio.run(
        translator.translate(
            "Leave him alone.",
            source_lang="en",
            target_lang="zh-TW",
            prev_text="Then I'm going to stop you.",
            next_text="So, this is your true nature.",
            glossary=[{"source": "him", "target": "他"}],
        )
    )
    messages = completions.calls[0]["messages"]
    assert len(messages) == 1 and messages[0]["role"] == "user"
    content = messages[0]["content"]
    assert content == (
        "Refer to the glossary (him -> 他). Translate the following segment into "
        "Chinese, without additional explanation.\n\nLeave him alone."
    )
    assert "stop you" not in content and "true nature" not in content


def test_openai_generic_model_keeps_context_prompt():
    translator, completions = _openai_with_fake_client("qwen3:8b")
    asyncio.run(
        translator.translate(
            "Leave him alone.",
            source_lang="en",
            target_lang="zh-TW",
            prev_text="Then I'm going to stop you.",
        )
    )
    messages = completions.calls[0]["messages"]
    assert messages[0]["role"] == "system"
    assert "Previous line: Then I'm going to stop you." in messages[1]["content"]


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
