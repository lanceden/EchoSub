import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from config import Settings
from routes.translate import router as translate_router
from services.jobs import JobManager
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
