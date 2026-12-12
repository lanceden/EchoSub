import asyncio
from pathlib import Path

from services.db import JobDatabase
from services.jobs import JobManager, TranslationJob


def test_job_database_crud_and_search(tmp_path: Path):
    db = JobDatabase(tmp_path / "test.db")
    try:
        db.upsert_job(
            job_id="job-1",
            kind="media",
            source_label="/videos/lecture_01.mkv",
            video_url="/jobs/job-1/media",
            media_path="/videos/lecture_01.mkv",
            remote_stream_url=None,
            remote_headers={},
            remote_is_hls=False,
            source_lang="en",
            target_lang="zh-TW",
            status="cancelled",
            stage="cancelled",
            message="已停止",
            total=2,
            error=None,
            created_at=100.0,
            updated_at=105.0,
            source_entries=[
                {"index": 1, "start": "00:00:01,000", "end": "00:00:02,000", "text": "One"},
                {"index": 2, "start": "00:00:02,500", "end": "00:00:04,000", "text": "Two"},
            ],
        )
        db.upsert_cue(
            "job-1",
            {
                "index": 1,
                "start_ms": 1000,
                "end_ms": 2000,
                "start": "00:00:01,000",
                "end": "00:00:02,000",
                "zh": "一",
                "en": "One",
            },
            106.0,
        )

        summaries = db.list_job_summaries(query="lecture_01")
        assert len(summaries) == 1
        assert summaries[0]["job_id"] == "job-1"
        assert summaries[0]["completed"] == 1
        assert summaries[0]["total"] == 2
        assert summaries[0]["can_resume"] is True

        assert db.list_job_summaries(query="nonexistent") == []
        assert db.delete_job("job-1") is True
        assert db.has_job("job-1") is False
    finally:
        db.close()


def test_job_manager_restart_recovery_and_resume(tmp_path: Path):
    db_path = tmp_path / "echosub.db"

    async def scenario():
        # 1) 模擬任務執行一半時後端中斷（DB 中仍為 running，僅完成第 1 句）
        db = JobDatabase(db_path)
        db.upsert_job(
            job_id="abc123",
            kind="youtube",
            source_label="https://youtu.be/KrRD7r7y7NY",
            video_url="https://youtu.be/KrRD7r7y7NY",
            media_path=None,
            remote_stream_url=None,
            remote_headers={},
            remote_is_hls=False,
            source_lang="en",
            target_lang="zh-TW",
            status="running",
            stage="translating",
            message="即時翻譯中 (1/3)",
            total=3,
            error=None,
            created_at=100.0,
            updated_at=101.0,
            source_entries=[
                {"index": 1, "start": "00:00:01,000", "end": "00:00:02,000", "text": "Line 1"},
                {"index": 2, "start": "00:00:02,500", "end": "00:00:03,500", "text": "Line 2"},
                {"index": 3, "start": "00:00:04,000", "end": "00:00:05,000", "text": "Line 3"},
            ],
        )
        db.upsert_cue(
            "abc123",
            {
                "index": 1,
                "start_ms": 1000,
                "end_ms": 2000,
                "start": "00:00:01,000",
                "end": "00:00:02,000",
                "zh": "第 1 句",
                "en": "Line 1",
            },
            101.0,
        )
        db.close()

        # 2) 重啟 JobManager：running 應自動還原為 cancelled 且 can_resume=True
        manager = JobManager(db_path=db_path)
        try:
            job = manager.get_job("abc123")
            assert job is not None
            assert job.status == "cancelled"
            assert job.can_resume is True
            assert len(job.cues) == 1

            # 3) 執行 resume，只翻譯剩餘的第 2、3 句
            translated_indices: list[int] = []

            async def resume_runner(target: TranslationJob) -> None:
                for idx in range(len(target.cues), len(target.source_entries)):
                    src = target.source_entries[idx]
                    translated_indices.append(src["index"])
                    await target.add_cue(
                        {
                            "index": src["index"],
                            "total": len(target.source_entries),
                            "start_ms": idx * 1000,
                            "end_ms": (idx + 1) * 1000,
                            "start": src["start"],
                            "end": src["end"],
                            "zh": f"第 {src['index']} 句",
                            "en": src["text"],
                        }
                    )

            manager.resume_job(job, resume_runner)
            assert job._task is not None
            await job._task

            assert translated_indices == [2, 3]
            assert job.status == "done"
            assert job.can_resume is False
            assert len(job.cues) == 3
        finally:
            await manager.shutdown()

    asyncio.run(scenario())


def test_url_title_extraction_and_persistence(tmp_path: Path):
    from services.youtube import _clean_page_title, _extract_html_title

    assert (
        _extract_html_title(
            '<html><head><meta property="og:title" content="My &amp; Video"><title>Fallback - YouTube</title></head></html>',
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        )
        == "My & Video"
    )
    assert (
        _extract_html_title(
            "<html><head><title>  Demo Talk - YouTube </title></head></html>",
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        )
        == "Demo Talk"
    )
    assert _clean_page_title("YouTube", "https://www.youtube.com/watch?v=abc") is None
    assert _clean_page_title("https://ok.ru/video/123", "https://ok.ru/video/123") is None

    db_path = tmp_path / "titles.db"
    db = JobDatabase(db_path)
    db.upsert_job(
        job_id="url-1",
        kind="youtube",
        source_label="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        video_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        media_path=None,
        remote_stream_url=None,
        remote_headers={},
        remote_is_hls=False,
        source_lang="en",
        target_lang="zh-TW",
        status="done",
        stage="done",
        message="done",
        total=1,
        error=None,
        created_at=100.0,
        updated_at=200.0,
    )
    db.close()

    manager = JobManager(db_path=db_path)
    try:
        pending = manager.get_jobs_needing_title()
        assert [j.job_id for j in pending] == ["url-1"]

        assert manager.update_job_title("url-1", "Never Gonna Give You Up") is True
        assert manager.get_jobs_needing_title() == []

        summaries = manager.list_jobs()
        assert summaries[0]["file_name"] == "Never Gonna Give You Up"
        assert summaries[0]["source_label"] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        assert summaries[0]["updated_at"] == 200.0
    finally:
        asyncio.run(manager.shutdown())

    # 重新啟動後標題仍應保存在 SQLite 並正確載入
    reloaded = JobManager(db_path=db_path)
    try:
        job = reloaded.get_job("url-1")
        assert job is not None
        assert job.display_name == "Never Gonna Give You Up"
        assert reloaded.get_jobs_needing_title() == []
    finally:
        asyncio.run(reloaded.shutdown())


def test_cancelled_event_total_falls_back_to_source_entries(tmp_path: Path):
    """total 未寫入（NULL）時，cancelled 事件的總句數應取原文句數，前端才算得出剩餘句數。"""

    async def scenario():
        job = TranslationJob(
            job_id="no-total",
            kind="youtube",
            source_label="https://youtu.be/x",
            status="cancelled",
            source_entries=[
                {"index": i, "start": "00:00:01,000", "end": "00:00:02,000", "text": f"L{i}"}
                for i in range(1, 4)
            ],
            cues=[{"index": 1, "zh": "一", "en": "L1"}],
        )
        assert job.total is None
        assert job.effective_total == 3
        assert job.can_resume is True
        assert job.to_summary()["total"] == 3

        manager = JobManager(db_path=None)
        events = [e async for e in manager.stream_events(job, from_index=0)]
        cancelled = [e for e in events if '"cancelled"' in e][0]
        assert '"total": 3' in cancelled and '"completed": 1' in cancelled

    asyncio.run(scenario())


def test_persisted_jobs_load_content_lazily(tmp_path: Path):
    """啟動只載入 metadata 與句數；第一次存取 cues／source_entries 才讀取內容。"""
    db_path = tmp_path / "lazy.db"
    db = JobDatabase(db_path)
    db.upsert_job(
        job_id="lazy-1",
        kind="youtube",
        source_label="https://youtu.be/lazy",
        video_url="https://youtu.be/lazy",
        media_path=None,
        remote_stream_url=None,
        remote_headers={},
        remote_is_hls=False,
        source_lang="en",
        target_lang="zh-TW",
        status="cancelled",
        stage="cancelled",
        message="stopped",
        total=3,
        error=None,
        created_at=100.0,
        updated_at=101.0,
        source_entries=[
            {"index": i, "start": "00:00:01,000", "end": "00:00:02,000", "text": f"L{i}"}
            for i in range(1, 4)
        ],
    )
    db.upsert_cue(
        "lazy-1",
        {"index": 1, "start_ms": 1000, "end_ms": 2000, "start": "00:00:01,000",
         "end": "00:00:02,000", "zh": "一", "en": "L1"},
        101.0,
    )
    db.close()

    manager = JobManager(db_path=db_path)
    try:
        job = manager.get_job("lazy-1")
        assert job is not None
        # 只讀句數相關屬性、摘要與查找，不應觸發載入
        assert job.content_loaded is False
        assert job.cue_count == 1 and job.source_count == 3
        assert job.can_resume is True
        assert job.to_summary()["completed"] == 1
        assert manager.find_latest_by_source("https://youtu.be/lazy") is job
        assert job.content_loaded is False

        # 第一次存取內容才載入，且 total 會帶進 cue
        assert [c["en"] for c in job.cues] == ["L1"]
        assert job.cues[0]["total"] == 3
        assert len(job.source_entries) == 3
        assert job.content_loaded is True
        assert job.cue_count == 1
    finally:
        asyncio.run(manager.shutdown())

