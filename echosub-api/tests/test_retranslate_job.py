"""整份重新翻譯：沿用已辨識的原文，翻完才取代舊版。"""

from pathlib import Path

from fastapi.testclient import TestClient

from services.db import JobDatabase
from tests.test_api_routes import _build_test_app

URL = "https://youtu.be/KrRD7r7y7NY"


def _seed(tmp_path: Path, *, status: str = "done", zh: str = "舊譯") -> None:
    db = JobDatabase(tmp_path / "api_test.db")
    db.upsert_job(
        job_id="old",
        kind="media",
        source_label="movie.mp4",
        video_url="/jobs/old/media",
        media_path=str(tmp_path / "movie.mp4"),
        remote_stream_url=None,
        remote_headers={},
        remote_is_hls=False,
        source_lang="en",
        target_lang="zh-TW",
        status=status,
        stage=status,
        message="",
        total=2,
        error=None,
        last_position_ms=4000,
        created_at=100.0,
        updated_at=101.0,
        source_entries=[
            {"index": 1, "start": "00:00:01,000", "end": "00:00:02,000", "text": "First"},
            {"index": 2, "start": "00:00:03,000", "end": "00:00:04,000", "text": "Second"},
        ],
    )
    for index, text in ((1, "First"), (2, "Second")):
        db.upsert_cue(
            "old",
            {"index": index, "start_ms": index * 1000, "end_ms": index * 1000 + 500, "zh": zh, "en": text},
            101.0,
        )
    if status == "done":
        db.archive_job("old")
    db.close()


def _history(client: TestClient) -> list[dict]:
    return client.get("/jobs").json()["jobs"]


def _break_translator(translator) -> None:
    async def _fail() -> None:
        raise RuntimeError("模型載入失敗")

    translator.status = "idle"
    translator.load = _fail


def test_retranslate_replaces_old_job_when_done(tmp_path: Path):
    _seed(tmp_path)
    app, translator, jobs = _build_test_app(tmp_path)
    try:
        with TestClient(app) as client:
            # transcriber 是空物件：只要有人呼叫 Whisper，任務就會失敗
            res = client.post("/jobs/old/retranslate")
            assert res.status_code == 200
            assert translator.calls == ["First", "Second"]

            items = _history(client)
            assert len(items) == 1
            new_id = items[0]["job_id"]
            assert new_id != "old"
            assert items[0]["file_name"] == "movie.mp4"
            assert items[0]["last_position_ms"] == 4000
            assert items[0]["video_url"] == f"/jobs/{new_id}/media"

            snap = client.get(f"/jobs/{new_id}").json()
            assert snap["status"] == "done"
            assert [c["zh"] for c in snap["cues"]] == ["ZH:First", "ZH:Second"]
            assert client.get("/jobs/old").status_code == 404
    finally:
        jobs._db.close()


def test_failed_retranslate_keeps_old_until_resumed(tmp_path: Path):
    _seed(tmp_path)
    app, translator, jobs = _build_test_app(tmp_path)
    try:
        _break_translator(translator)
        with TestClient(app) as client:
            client.post("/jobs/old/retranslate")
            # 再按一次：上次沒翻完的半成品要先清掉
            client.post("/jobs/old/retranslate")
            items = _history(client)
            assert len(items) == 2
            new_id = next(i["job_id"] for i in items if i["job_id"] != "old")
            assert client.get("/jobs/old").json()["cues"][0]["zh"] == "舊譯"
            # 重送同一來源時仍回舊版，不續跑半成品
            assert jobs.find_latest_by_source("movie.mp4").job_id == "old"
            assert jobs.find_latest_media_job("movie.mp4").job_id == "old"
    finally:
        jobs._db.close()

    # 重啟後續譯完成，仍要取代舊版
    app, translator, jobs = _build_test_app(tmp_path)
    try:
        with TestClient(app) as client:
            assert client.post(f"/jobs/{new_id}/resume").status_code == 200
            assert [i["job_id"] for i in _history(client)] == [new_id]
    finally:
        jobs._db.close()


def test_startup_removes_replaced_job(tmp_path: Path):
    _seed(tmp_path)
    db = JobDatabase(tmp_path / "api_test.db")
    db.upsert_job(
        job_id="new", kind="media", source_label="movie.mp4", video_url=None,
        media_path=None, remote_stream_url=None, remote_headers={}, remote_is_hls=False,
        source_lang="en", target_lang="zh-TW", status="done", stage="done", message="",
        total=0, error=None, created_at=200.0, updated_at=201.0, replaces_job_id="old",
    )
    db.close()

    _, _, jobs = _build_test_app(tmp_path)
    try:
        assert jobs.get_job("old") is None
        assert jobs.get_job("new") is not None
    finally:
        jobs._db.close()


def test_retranslate_rejects_invalid_jobs(tmp_path: Path):
    _seed(tmp_path, status="cancelled")
    app, _, jobs = _build_test_app(tmp_path)
    try:
        with TestClient(app) as client:
            assert client.post("/jobs/nope/retranslate").status_code == 404
            assert client.post("/jobs/old/retranslate").status_code == 409

            job = jobs.get_job("old")
            job.status = "done"
            job.source_entries = []
            assert client.post("/jobs/old/retranslate").status_code == 409

            # 已有一個重翻正在進行
            job.source_entries = [
                {"index": 1, "start": "00:00:01,000", "end": "00:00:02,000", "text": "First"}
            ]
            running = jobs.get_job("old")
            fake = type(running)(job_id="busy", kind="media", source_label="movie.mp4")
            fake.replaces_job_id = "old"
            jobs._jobs["busy"] = fake
            assert client.post("/jobs/old/retranslate").status_code == 409
            del jobs._jobs["busy"]
    finally:
        jobs._db.close()
