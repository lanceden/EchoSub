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


def test_is_fatal_translate_error_classification():
    import pytest
    from services.translator import TranslationFatalError, is_fatal_translate_error

    for code in (401, 403, 404, 409, 410):
        assert is_fatal_translate_error(_status_error(code, {"error": {"message": "fatal"}}))

    # OpenAI SDK style exception exposes status_code directly
    class _FakeStatusExc(Exception):
        status_code = 409

    assert is_fatal_translate_error(_FakeStatusExc("model unavailable"))
    assert is_fatal_translate_error(TranslationFatalError("already fatal"))
    assert not is_fatal_translate_error(_status_error(500, {"error": {"message": "server"}}))
    assert not is_fatal_translate_error(_status_error(429, {"error": {"message": "rate"}}))
    assert not is_fatal_translate_error(ValueError("bad"))


def test_safe_translate_raises_on_fatal_when_requested():
    import pytest
    from services.translator import TranslationFatalError

    translator = _FailingTranslator(Settings())
    with pytest.raises(TranslationFatalError, match="HTTP 404"):
        asyncio.run(
            translator.safe_translate(
                "Hello", source_lang="en", target_lang="zh-TW", raise_on_fatal=True
            )
        )


def _make_entries(texts: list[str]):
    from services.srt import SubtitleEntry

    return [
        SubtitleEntry(index=i + 1, start=f"00:00:{i * 2:02d},000", end=f"00:00:{i * 2 + 1:02d},000", text=t)
        for i, t in enumerate(texts)
    ]


class _ScriptedTranslator(TranslatorBackend):
    backend_name = "fake"
    model_name = "fake-model"

    def __init__(self, settings, *, translate_fn=None, generate_fn=None):
        super().__init__(settings)
        self.status = "ready"
        self.translate_calls = 0
        self.generate_calls = 0
        self._translate_fn = translate_fn
        self._generate_fn = generate_fn

    async def load(self) -> None:
        self.status = "ready"

    async def translate(self, text, **kwargs):
        self.translate_calls += 1
        return self._translate_fn(self.translate_calls, text)

    async def generate_text(self, system_prompt, user_prompt, **kwargs):
        self.generate_calls += 1
        return self._generate_fn(self.generate_calls, user_prompt)


def test_job_high_mode_aborts_immediately_on_409_without_split_or_single_fallback(tmp_path):
    import pytest
    from routes.translate import _run_translation_into_job
    from services.jobs import JobManager, TranslationJob
    from services.translator import TranslationFatalError

    def _boom(_n, _prompt):
        raise _status_error(409, {"error": {"message": "Model unavailable"}})

    jobs = JobManager(db_path=tmp_path / "t.db", cache_dir=tmp_path / "cache")
    job = TranslationJob(job_id="fatal-batch", kind="youtube", source_label="https://youtu.be/x")
    tr = _ScriptedTranslator(Settings(), generate_fn=_boom, translate_fn=_boom)
    entries = _make_entries([f"Line {i}" for i in range(40)])

    with pytest.raises(TranslationFatalError, match="HTTP 409"):
        asyncio.run(
            _run_translation_into_job(
                job, entries, tr, jobs=jobs, source_lang="en", target_lang="zh-TW",
                context_window=1, quality_mode="high", batch_size=40, auto_glossary=False,
            )
        )
    # 必須第一次批次失敗就中止，不可拆批或退回 40 次單句重試，也不得寫入錯誤字幕
    assert tr.generate_calls == 1
    assert tr.translate_calls == 0
    assert job.cues == []


def test_job_high_mode_aborts_on_409_during_auto_glossary(tmp_path):
    import pytest
    from routes.translate import _run_translation_into_job
    from services.jobs import JobManager, TranslationJob
    from services.translator import TranslationFatalError

    def _boom(_n, _prompt):
        raise _status_error(409, {"error": {"message": "Model unavailable"}})

    jobs = JobManager(db_path=tmp_path / "t.db", cache_dir=tmp_path / "cache")
    job = TranslationJob(job_id="fatal-glossary", kind="youtube", source_label="https://youtu.be/x")
    tr = _ScriptedTranslator(Settings(), generate_fn=_boom, translate_fn=_boom)
    entries = _make_entries([f"Line {i}" for i in range(10)])

    with pytest.raises(TranslationFatalError, match="HTTP 409"):
        asyncio.run(
            _run_translation_into_job(
                job, entries, tr, jobs=jobs, source_lang="en", target_lang="zh-TW",
                context_window=1, quality_mode="high", batch_size=40, auto_glossary=True,
            )
        )
    assert tr.generate_calls == 1
    assert tr.translate_calls == 0
    assert job.cues == []


def test_job_high_mode_trips_circuit_breaker_on_repeated_500(tmp_path):
    import pytest
    from routes.translate import _run_translation_into_job
    from services.jobs import JobManager, TranslationJob
    from services.translator import MAX_CONSECUTIVE_TRANSLATION_FAILURES, TranslationFatalError

    def _fail_500(_n, _arg):
        raise _status_error(500, {"error": {"message": "server down"}})

    jobs = JobManager(db_path=tmp_path / "t.db", cache_dir=tmp_path / "cache")
    job = TranslationJob(job_id="cb-batch", kind="youtube", source_label="https://youtu.be/x")
    tr = _ScriptedTranslator(Settings(), generate_fn=_fail_500, translate_fn=_fail_500)
    entries = _make_entries([f"Line {i}" for i in range(10)])

    with pytest.raises(TranslationFatalError, match="連續"):
        asyncio.run(
            _run_translation_into_job(
                job, entries, tr, jobs=jobs, source_lang="en", target_lang="zh-TW",
                context_window=1, quality_mode="high", batch_size=40, auto_glossary=False,
            )
        )
    assert tr.translate_calls == MAX_CONSECUTIVE_TRANSLATION_FAILURES
    assert job.cues == []


def test_job_fast_mode_aborts_on_fatal_and_keeps_good_cues(tmp_path):
    import pytest
    from routes.translate import _run_translation_into_job
    from services.jobs import JobManager, TranslationJob
    from services.translator import TranslationFatalError

    def _ok_then_409(n, text):
        if n == 1:
            return "第一句"
        raise _status_error(409, {"error": {"message": "Model unavailable"}})

    jobs = JobManager(db_path=tmp_path / "t.db", cache_dir=tmp_path / "cache")
    job = TranslationJob(job_id="fatal-fast", kind="youtube", source_label="https://youtu.be/x")
    tr = _ScriptedTranslator(Settings(), translate_fn=_ok_then_409)
    entries = _make_entries(["One", "Two", "Three", "Four"])

    with pytest.raises(TranslationFatalError, match="HTTP 409"):
        asyncio.run(
            _run_translation_into_job(
                job, entries, tr, jobs=jobs, source_lang="en", target_lang="zh-TW",
                context_window=1, quality_mode="fast",
            )
        )
    assert tr.translate_calls == 2
    assert [c["zh"] for c in job.cues] == ["第一句"]


def test_job_fast_mode_trips_circuit_breaker_without_writing_errors(tmp_path):
    import pytest
    from routes.translate import _run_translation_into_job
    from services.jobs import JobManager, TranslationJob
    from services.translator import TranslationFatalError

    def _ok_then_500(n, text):
        if n == 1:
            return "第一句"
        raise _status_error(500, {"error": {"message": "boom"}})

    jobs = JobManager(db_path=tmp_path / "t.db", cache_dir=tmp_path / "cache")
    job = TranslationJob(job_id="cb-fast", kind="youtube", source_label="https://youtu.be/x")
    tr = _ScriptedTranslator(Settings(), translate_fn=_ok_then_500)
    entries = _make_entries(["One", "Two", "Three", "Four", "Five", "Six"])

    with pytest.raises(TranslationFatalError, match="連續"):
        asyncio.run(
            _run_translation_into_job(
                job, entries, tr, jobs=jobs, source_lang="en", target_lang="zh-TW",
                context_window=1, quality_mode="fast",
            )
        )
    assert tr.translate_calls == 4  # 1 ok + 3 consecutive failures
    assert [c["zh"] for c in job.cues] == ["第一句"]


def test_job_fast_mode_allows_isolated_transient_error(tmp_path):
    from routes.translate import _run_translation_into_job
    from services.jobs import JobManager, TranslationJob

    def _flaky(n, text):
        if n == 2:
            raise _status_error(500, {"error": {"message": "glitch"}})
        return f"譯-{text}"

    jobs = JobManager(db_path=tmp_path / "t.db", cache_dir=tmp_path / "cache")
    job = TranslationJob(job_id="flaky-fast", kind="youtube", source_label="https://youtu.be/x")
    tr = _ScriptedTranslator(Settings(), translate_fn=_flaky)
    entries = _make_entries(["A", "B", "C"])

    asyncio.run(
        _run_translation_into_job(
            job, entries, tr, jobs=jobs, source_lang="en", target_lang="zh-TW",
            context_window=1, quality_mode="fast",
        )
    )
    assert len(job.cues) == 3
    assert job.cues[0]["zh"] == "譯-A"
    assert job.cues[1]["zh"].startswith("[翻譯錯誤：HTTP 500")
    assert job.cues[2]["zh"] == "譯-C"
