import asyncio
import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from config import Settings
from routes.translate import router as translate_router
from services.jobs import JobManager
from services.summarizer import generate_job_summary
from services.translator import TranslatorBackend


class FakeSummaryTranslator(TranslatorBackend):
    def __init__(self, responses) -> None:
        super().__init__(Settings(opencc_config="s2twp"))
        self.status = "ready"
        self.responses = responses if callable(responses) else list(responses)
        self.generate_calls: list[tuple[str, str]] = []

    @property
    def backend_name(self) -> str:
        return "openai"

    @property
    def model_name(self) -> str:
        return "gpt-4o-mini"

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
        return text

    async def generate_text(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        max_tokens: int = 2048,
        temperature: float = 0.2,
        target_lang: str = "zh-TW",
    ) -> str:
        self.generate_calls.append((system_prompt, user_prompt))
        if callable(self.responses):
            raw = self.responses(user_prompt)
        else:
            raw = self.responses.pop(0) if self.responses else "{}"
        return self.clean_output(raw, target_lang, strip_quotes=False)


def _create_app_with_job(
    tmp_path: Path,
    responses,
    cues: list[dict] | None = None,
) -> tuple[TestClient, FakeSummaryTranslator, str]:
    app = FastAPI()
    translator = FakeSummaryTranslator(responses)
    jobs = JobManager(db_path=tmp_path / "summary_test.db")
    app.state.translator = translator
    app.state.transcriber = object()
    app.state.jobs = jobs
    app.include_router(translate_router)

    default_cues = cues if cues is not None else [
        {"id": 1, "start_ms": 0, "end_ms": 5000, "zh": "介紹代理工作流程", "en": "Intro to agentic workflows"},
        {"id": 2, "start_ms": 5000, "end_ms": 12000, "zh": "迭代修改提升品質", "en": "Iterative refinement improves quality"},
    ]
    jobs._db.upsert_job(
        job_id="job_sum_1",
        kind="youtube",
        source_label="Agentic Workflows",
        video_url="https://www.youtube.com/watch?v=test",
        media_path=None,
        remote_stream_url=None,
        remote_headers={},
        remote_is_hls=False,
        source_lang="en",
        target_lang="zh-TW",
        status="done",
        stage="done",
        message="翻譯完成",
        total=len(default_cues),
        error=None,
        created_at=1000.0,
        updated_at=1000.0,
    )
    jobs._db.replace_cues("job_sum_1", default_cues)
    jobs._load_persisted_jobs()

    return TestClient(app), translator, "job_sum_1"


class SlowSummaryTranslator(FakeSummaryTranslator):
    """map 階段會 sleep 的替身，愈前面的段落愈晚完成。"""

    def __init__(self, *, backend: str = "openai", fail_chunk: int | None = None) -> None:
        super().__init__([])
        self.backend = backend
        self.fail_chunk = fail_chunk
        self.in_flight = 0
        self.max_in_flight = 0
        self.started: list[int] = []
        self.cancelled: list[int] = []
        self.reduce_prompts: list[str] = []

    @property
    def backend_name(self) -> str:
        return self.backend

    async def generate_text(self, system_prompt: str, user_prompt: str, **_) -> str:
        if "合併去重" in user_prompt:
            self.reduce_prompts.append(user_prompt)
            return json.dumps({"summary_md": "總結", "chapters": []}, ensure_ascii=False)
        idx = int(user_prompt.split("第 ", 1)[1].split("/", 1)[0])
        self.started.append(idx)
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            if idx == self.fail_chunk:
                await asyncio.sleep(0.01)
                raise RuntimeError(f"chunk {idx} failed")
            await asyncio.sleep(0.02 * (7 - idx))
            return f"NOTE-{idx}"
        except asyncio.CancelledError:
            self.cancelled.append(idx)
            raise
        finally:
            self.in_flight -= 1


def _summarize_six_chunks(translator: SlowSummaryTranslator) -> dict:
    cues = [
        {"id": i + 1, "start_ms": i * 1000, "end_ms": (i + 1) * 1000, "zh": "字" * 6000}
        for i in range(6)
    ]
    return asyncio.run(
        generate_job_summary(translator=translator, cues=cues, title="長片")
    )


def test_summary_map_runs_concurrently_with_limit_and_keeps_order():
    translator = SlowSummaryTranslator()

    _summarize_six_chunks(translator)

    assert translator.max_in_flight == 3
    prompt = translator.reduce_prompts[0]
    positions = [prompt.index(f"NOTE-{i}") for i in range(1, 7)]
    assert positions == sorted(positions)


def test_summary_map_failure_cancels_remaining_calls():
    translator = SlowSummaryTranslator(fail_chunk=2)

    async def run() -> list[int]:
        cues = [
            {"id": i + 1, "start_ms": i * 1000, "end_ms": (i + 1) * 1000, "zh": "字" * 6000}
            for i in range(6)
        ]
        with pytest.raises(RuntimeError, match="chunk 2 failed"):
            await generate_job_summary(translator=translator, cues=cues, title="長片")
        # 在事件迴圈關閉前取快照，避免把 asyncio.run 的收尾取消算進來
        await asyncio.sleep(0.2)
        return list(translator.cancelled)

    cancelled = asyncio.run(run())

    assert sorted(cancelled) == [1, 3]
    assert translator.started == [1, 2, 3]
    assert translator.reduce_prompts == []


def test_summary_map_stays_sequential_for_local_backend():
    translator = SlowSummaryTranslator(backend="local")

    _summarize_six_chunks(translator)

    assert translator.max_in_flight == 1
    assert translator.started == [1, 2, 3, 4, 5, 6]


def test_get_and_create_summary_caches_in_sqlite(tmp_path: Path):
    payload = json.dumps(
        {
            "summary_md": "本片介绍代理工作流程的核心概念。",
            "chapters": [
                {
                    "title": "核心概念",
                    "start_ms": 0,
                    "end_ms": 999999,  # 應被 clamp 到 max_end_ms (12000)
                    "bullets": ["代理工作流程", "迭代修正"],
                }
            ],
        },
        ensure_ascii=False,
    )
    client, translator, job_id = _create_app_with_job(tmp_path, [f"```json\n{payload}\n```"])

    missing_res = client.get("/jobs/nonexistent/summary")
    assert missing_res.status_code == 404

    empty_res = client.get(f"/jobs/{job_id}/summary")
    assert empty_res.status_code == 200
    assert empty_res.json()["summary"] is None

    create_res = client.post(f"/jobs/{job_id}/summary", json={"force": False})
    assert create_res.status_code == 200
    summary = create_res.json()["summary"]
    assert "介紹" in summary["summary_md"]  # OpenCC s2twp 已轉繁體
    assert len(summary["chapters"]) == 1
    assert summary["chapters"][0]["end_ms"] == 12000
    assert len(translator.generate_calls) == 1

    # 第二次不帶 force=True 應直接回傳快取，不再呼叫模型
    cached_res = client.post(f"/jobs/{job_id}/summary", json={"force": False})
    assert cached_res.status_code == 200
    assert len(translator.generate_calls) == 1

    # force=True 應重新呼叫模型
    translator.responses.append(payload)
    regen_res = client.post(f"/jobs/{job_id}/summary", json={"force": True})
    assert regen_res.status_code == 200
    assert len(translator.generate_calls) == 2


def test_summary_non_json_fallback(tmp_path: Path):
    client, _, job_id = _create_app_with_job(tmp_path, ["這是一段純文字摘要"])
    res = client.post(f"/jobs/{job_id}/summary", json={"force": True})
    assert res.status_code == 200
    summary = res.json()["summary"]
    assert summary["summary_md"] == "這是一段純文字摘要"
    assert summary["chapters"] == []


def test_summary_long_transcript_uses_map_reduce(tmp_path: Path):
    long_cues = [
        {
            "id": i + 1,
            "start_ms": i * 1000,
            "end_ms": (i + 1) * 1000,
            "zh": f"第 {i + 1} 句：" + ("這是一段較長的中文逐字稿內容。" * 6),
            "en": f"Line {i + 1}: " + ("Long transcript content segment. " * 6),
        }
        for i in range(60)
    ]
    reduce_payload = json.dumps(
        {
            "summary_md": "長影片總結",
            "chapters": [
                {"title": "第一部分", "start_ms": 0, "end_ms": 30000, "bullets": ["重點一"]},
                {"title": "第二部分", "start_ms": 30000, "end_ms": 60000, "bullets": ["重點二"]},
            ],
        },
        ensure_ascii=False,
    )
    def respond(user_prompt: str) -> str:
        if "合併去重" in user_prompt:
            return reduce_payload
        return json.dumps({"summary": "seg", "chapters": []}, ensure_ascii=False)

    client, translator, job_id = _create_app_with_job(tmp_path, respond, cues=long_cues)
    res = client.post(f"/jobs/{job_id}/summary", json={"force": True})
    assert res.status_code == 200
    assert len(translator.generate_calls) >= 3  # 至少 2 次 map + 1 次 reduce
    assert len(res.json()["summary"]["chapters"]) == 2


@pytest.mark.parametrize(
    "raw",
    [
        '{"summary_md": "總結", "chapters": [{"title": "開場", "start_ms": 0',
        '```json\n{"summary_md": "總結", "chapters": [{"title": "開場"}',
        '以下是整理結果：{"summary_md": "總結", "chapters": [',
        "",
        "{}",
        '{"summary_md": "", "chapters": []}',
    ],
)
def test_summary_rejects_broken_or_empty_output(tmp_path: Path, raw: str):
    good = json.dumps({"summary_md": "原本的總結", "chapters": []}, ensure_ascii=False)
    client, _, job_id = _create_app_with_job(tmp_path, [good, raw])
    assert client.post(f"/jobs/{job_id}/summary", json={"force": False}).status_code == 200

    res = client.post(f"/jobs/{job_id}/summary", json={"force": True})

    assert res.status_code == 502
    assert "重新生成" in res.json()["detail"]
    # 失敗時不可覆蓋已儲存的結果
    saved = client.get(f"/jobs/{job_id}/summary").json()["summary"]
    assert saved["summary_md"] == "原本的總結"


@pytest.mark.parametrize(
    ("bullets", "expected"),
    [("單一重點", ["單一重點"]), (5, []), ({"a": "b"}, []), (["甲", None, "乙"], ["甲", "乙"])],
)
def test_summary_tolerates_wrong_bullets_type(tmp_path: Path, bullets, expected):
    payload = json.dumps(
        {"summary_md": "總結", "chapters": [{"title": "章節", "start_ms": 0, "bullets": bullets}]},
        ensure_ascii=False,
    )
    client, _, job_id = _create_app_with_job(tmp_path, [payload])

    res = client.post(f"/jobs/{job_id}/summary", json={"force": True})

    assert res.status_code == 200
    assert res.json()["summary"]["chapters"][0]["bullets"] == expected
