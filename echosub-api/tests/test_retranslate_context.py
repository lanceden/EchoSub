"""單句重翻：快速與高品質模式都需帶整段上下文，單句專用模型除外。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import routes.translate as translate_routes
from config import Settings
from services.db import JobDatabase
from services.jobs import JobManager
from tests.test_batch_translator import FakeBatchTranslator


def _build_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, kind: str, total: int = 60
) -> tuple[TestClient, FakeBatchTranslator, JobManager]:
    settings = Settings(
        _env_file=None,
        opencc_config="",
        local_translation_quality="high",
        online_translation_quality="fast",
        high_quality_batch_size=40,
    )
    monkeypatch.setattr(translate_routes, "get_settings", lambda: settings)

    db_path = tmp_path / "retranslate.db"
    db = JobDatabase(db_path)
    db.upsert_job(
        job_id="job-1",
        kind=kind,
        source_label="movie.mp4",
        video_url=None,
        media_path=None,
        remote_stream_url=None,
        remote_headers={},
        remote_is_hls=False,
        source_lang="en",
        target_lang="zh-TW",
        status="done",
        stage="done",
        message="完成",
        total=total,
        error=None,
        created_at=100.0,
        updated_at=101.0,
    )
    db.replace_cues(
        "job-1",
        [
            {
                "index": i,
                "start_ms": i * 1000,
                "end_ms": i * 1000 + 900,
                "start": "00:00:00,000",
                "end": "00:00:00,900",
                "zh": f"舊譯 {i}",
                "en": f"Line number {i}.",
            }
            for i in range(1, total + 1)
        ],
    )
    db.close()

    translator = FakeBatchTranslator(settings)
    jobs = JobManager(db_path=db_path)
    app = FastAPI()
    app.state.translator = translator
    app.state.jobs = jobs
    app.include_router(translate_routes.router)
    return TestClient(app), translator, jobs


@pytest.mark.parametrize(
    ("cue_index", "first_line", "last_line", "local_index"),
    [
        (30, 20, 59, 10),  # 目標句前 10 句、後 29 句
        (3, 1, 40, 2),  # 靠近開頭
        (58, 21, 60, 37),  # 靠近結尾，視窗仍維持 40 句
    ],
)
def test_retranslate_uses_surrounding_window(
    tmp_path, monkeypatch, cue_index, first_line, last_line, local_index
):
    client, translator, jobs = _build_client(tmp_path, monkeypatch, kind="upload")
    translator.batch_responses = ["整段譯文"]
    try:
        res = client.post(
            f"/jobs/job-1/cues/{cue_index}/retranslate",
            json={"instruction": "更口語"},
        )
        assert res.status_code == 200
        assert res.json()["cue"]["zh"] == "整段譯文。"
        assert translator.single_calls == []

        prompt = translator.generate_calls[0][1]
        assert f"0\tLine number {first_line}." in prompt
        assert f"39\tLine number {last_line}." in prompt
        assert f"Translate ONLY line {local_index}." in prompt
        assert f"{local_index}\tLine number {cue_index}." in prompt
        assert "Additional instruction: 更口語" in prompt

        cues = client.get("/jobs/job-1").json()["cues"]
        changed = [c["index"] for c in cues if not c["zh"].startswith("舊譯")]
        assert changed == [cue_index]
    finally:
        if jobs._db:
            jobs._db.close()


@pytest.mark.parametrize("response", ["", "第一行\n第二行"])
def test_retranslate_falls_back_on_unusable_output(tmp_path, monkeypatch, response):
    client, translator, jobs = _build_client(tmp_path, monkeypatch, kind="upload")
    translator.batch_responses = [response]
    try:
        res = client.post("/jobs/job-1/cues/30/retranslate")
        assert res.status_code == 200
        assert res.json()["cue"]["zh"] == "單句:Line number 30."
    finally:
        if jobs._db:
            jobs._db.close()


def test_fast_mode_retranslate_also_uses_window(tmp_path, monkeypatch):
    client, translator, jobs = _build_client(tmp_path, monkeypatch, kind="youtube")
    translator.batch_responses = ["10\t整段譯文"]  # 模型多帶索引時應去除
    try:
        res = client.post("/jobs/job-1/cues/30/retranslate")
        assert res.status_code == 200
        assert res.json()["cue"]["zh"] == "整段譯文。"
        assert translator.single_calls == []
    finally:
        if jobs._db:
            jobs._db.close()


def test_single_line_model_retranslate_stays_single_line(tmp_path, monkeypatch):
    client, translator, jobs = _build_client(tmp_path, monkeypatch, kind="upload")
    translator._model = "tencent/HY-MT1.5-1.8B"
    try:
        res = client.post("/jobs/job-1/cues/30/retranslate")
        assert res.status_code == 200
        assert res.json()["cue"]["zh"] == "單句:Line number 30."
        assert translator.generate_calls == []
    finally:
        if jobs._db:
            jobs._db.close()
