import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from config import Settings
from routes.translate import router as translate_router
from services.db import JobDatabase
from services.jobs import JobManager
from services.translator import TranslatorBackend


class FakeTranslator(TranslatorBackend):
    def __init__(self) -> None:
        super().__init__(Settings(opencc_config=""))
        self.status = "ready"
        self.calls: list[str] = []

    @property
    def backend_name(self) -> str:
        return "fake"

    @property
    def model_name(self) -> str:
        return "fake-model"

    async def translate(
        self,
        text: str,
        *,
        source_lang: str,
        target_lang: str,
        prev_text: str | None = None,
        next_text: str | None = None,
    ) -> str:
        self.calls.append(text)
        return f"ZH:{text}"


def _build_test_app(tmp_path: Path) -> tuple[FastAPI, FakeTranslator, JobManager]:
    app = FastAPI()
    translator = FakeTranslator()
    jobs = JobManager(db_path=tmp_path / "api_test.db")
    app.state.translator = translator
    app.state.transcriber = object()
    app.state.jobs = jobs
    app.include_router(translate_router)

    @app.get("/health")
    def health():
        return {
            "status": "ok",
            "backend": translator.backend_name,
            "model": translator.model_name,
            "model_status": translator.status,
        }

    return app, translator, jobs


def test_health_and_translate_srt(tmp_path: Path):
    app, translator, jobs = _build_test_app(tmp_path)
    try:
        with TestClient(app) as client:
            health = client.get("/health")
            assert health.status_code == 200
            assert health.json()["model"] == "fake-model"

            srt = (
                "1\n00:00:01,000 --> 00:00:03,000\nHello world\n\n"
                "2\n00:00:15,000 --> 00:00:18,000\nLater sentence\n"
            )
            resp = client.post(
                "/translate_srt",
                files={"file": ("sample.srt", srt.encode("utf-8"), "text/plain")},
            )
            assert resp.status_code == 200
            data = resp.json()
            assert data["count"] == 2
            assert "ZH:Hello world" in data["translated_srt"]
            assert "ZH:Later sentence" in data["translated_srt"]

            # /translate_srt_test 預設只翻譯前 10 秒（第 1 句）
            resp_test = client.post(
                "/translate_srt_test",
                params={"max_seconds": 10},
                files={"file": ("sample.srt", srt.encode("utf-8"), "text/plain")},
            )
            assert resp_test.status_code == 200
            assert resp_test.json()["count"] == 1
            assert len(translator.calls) == 3
    finally:
        if jobs._db:
            jobs._db.close()


def test_jobs_resume_and_delete_record_api(tmp_path: Path):
    db_path = tmp_path / "api_test.db"
    db = JobDatabase(db_path)
    db.upsert_job(
        job_id="resume-job-1",
        kind="youtube",
        source_label="https://youtu.be/KrRD7r7y7NY",
        video_url="https://youtu.be/KrRD7r7y7NY",
        media_path=None,
        remote_stream_url=None,
        remote_headers={},
        remote_is_hls=False,
        source_lang="en",
        target_lang="zh-TW",
        status="cancelled",
        stage="cancelled",
        message="已手動停止",
        total=3,
        error=None,
        created_at=100.0,
        updated_at=101.0,
        source_entries=[
            {"index": 1, "start": "00:00:01,000", "end": "00:00:02,000", "text": "First"},
            {"index": 2, "start": "00:00:03,000", "end": "00:00:04,000", "text": "Second"},
            {"index": 3, "start": "00:00:05,000", "end": "00:00:06,000", "text": "Third"},
        ],
    )
    db.upsert_cue(
        "resume-job-1",
        {
            "index": 1,
            "start_ms": 1000,
            "end_ms": 2000,
            "start": "00:00:01,000",
            "end": "00:00:02,000",
            "zh": "ZH:First",
            "en": "First",
        },
        101.0,
    )
    db.close()

    app, translator, jobs = _build_test_app(tmp_path)
    try:
        with TestClient(app) as client:
            # 1) GET /jobs 應回傳可續譯狀態
            listing = client.get("/jobs")
            assert listing.status_code == 200
            items = listing.json()["jobs"]
            assert len(items) == 1
            assert items[0]["job_id"] == "resume-job-1"
            assert items[0]["can_resume"] is True

            # 2) POST /jobs/{job_id}/resume 應只補翻第 2、3 句，不重翻第 1 句
            res = client.post("/jobs/resume-job-1/resume")
            assert res.status_code == 200
            events = [json.loads(line) for line in res.text.splitlines() if line.strip()]
            cue_events = [e for e in events if e["type"] == "cue"]
            assert [c["index"] for c in cue_events] == [2, 3]
            assert translator.calls == ["Second", "Third"]
            assert any(e["type"] == "done" and e["total"] == 3 for e in events)

            # 3) 快照應包含完整 3 句且不再需要續譯
            snap = client.get("/jobs/resume-job-1")
            assert snap.status_code == 200
            assert snap.json()["status"] == "done"
            assert snap.json()["can_resume"] is False
            assert len(snap.json()["cues"]) == 3

            # 4) DELETE /jobs/{job_id}/record 刪除紀錄
            deleted = client.delete("/jobs/resume-job-1/record")
            assert deleted.status_code == 200
            assert deleted.json() == {"job_id": "resume-job-1", "deleted": True}
            assert client.get("/jobs/resume-job-1").status_code == 404
    finally:
        if jobs._db:
            jobs._db.close()
