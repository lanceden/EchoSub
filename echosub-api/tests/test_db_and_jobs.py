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


def _seed_job(db: JobDatabase, job_id: str, *, status: str, n_src: int, n_cues: int) -> None:
    db.upsert_job(
        job_id=job_id,
        kind="youtube",
        source_label=f"https://youtu.be/{job_id}",
        video_url=f"https://youtu.be/{job_id}",
        media_path=None,
        remote_stream_url=None,
        remote_headers={},
        remote_is_hls=False,
        source_lang="en",
        target_lang="zh-TW",
        status=status,
        stage=status,
        message="",
        total=n_src,
        error=None,
        created_at=100.0,
        updated_at=101.0,
        source_entries=[
            {"index": i, "start": "00:00:01,000", "end": "00:00:02,000", "text": f"L{i}"}
            for i in range(1, n_src + 1)
        ],
    )
    for i in range(1, n_cues + 1):
        db.upsert_cue(
            job_id,
            {"index": i, "start_ms": i * 1000, "end_ms": i * 1000 + 500,
             "start": "00:00:01,000", "end": "00:00:02,000", "zh": f"中{i}", "en": f"L{i}"},
            101.0,
        )


def _row_counts(db: JobDatabase, job_id: str) -> tuple[int, int]:
    conn = db._conn
    cues = conn.execute("SELECT COUNT(*) FROM cues WHERE job_id = ?", (job_id,)).fetchone()[0]
    src = conn.execute(
        "SELECT COUNT(*) FROM source_entries WHERE job_id = ?", (job_id,)
    ).fetchone()[0]
    return cues, src


def test_archive_done_job_packs_rows_into_json(tmp_path: Path):
    db = JobDatabase(tmp_path / "archive.db")
    try:
        _seed_job(db, "done-1", status="done", n_src=3, n_cues=3)
        _seed_job(db, "stop-1", status="cancelled", n_src=3, n_cues=1)

        assert db.archive_job("done-1") is True
        # 未完成任務需保留逐句資料以便續譯，不可封存
        assert db.archive_job("stop-1") is False
        # 重複執行不做事
        assert db.archive_job("done-1") is False

        assert db.is_archived("done-1") and not db.is_archived("stop-1")
        assert _row_counts(db, "done-1") == (0, 0)
        assert _row_counts(db, "stop-1") == (1, 3)

        src, cues = db.load_job_content("done-1", total=3)
        assert [c["zh"] for c in cues] == ["中1", "中2", "中3"]
        assert all(c["total"] == 3 for c in cues)
        assert cues[1]["start_ms"] == 2000
        assert [s["text"] for s in src] == ["L1", "L2", "L3"]

        # 歷史列表與啟動索引的句數改由封存提供
        summary = {s["job_id"]: s for s in db.list_job_summaries()}
        assert summary["done-1"]["completed"] == 3 and summary["done-1"]["total"] == 3
        assert summary["stop-1"]["completed"] == 1 and summary["stop-1"]["can_resume"] is True
        index = {d["job_id"]: d for d in db.load_job_index()}
        assert index["done-1"]["cue_count"] == 3 and index["done-1"]["source_count"] == 3

        # 已封存任務的單句編輯：讀整包、改一句、寫回整包
        updated = db.update_cue("done-1", 2, zh="改過", updated_at=200.0)
        assert updated is not None and updated["zh"] == "改過" and updated["en"] == "L2"
        assert db.update_cue("done-1", 99, zh="x") is None
        assert [c["zh"] for c in db.load_job_content("done-1")[1]] == ["中1", "改過", "中3"]
        assert _row_counts(db, "done-1") == (0, 0)

        # 完成任務重寫 metadata（含原文）時不應展開封存
        db.upsert_job(
            job_id="done-1", kind="youtube", source_label="https://youtu.be/done-1",
            video_url=None, media_path=None, remote_stream_url=None, remote_headers={},
            remote_is_hls=False, source_lang="en", target_lang="zh-TW", status="done",
            stage="done", message="", total=3, error=None, created_at=100.0, updated_at=300.0,
            source_entries=src,
        )
        assert db.is_archived("done-1") and _row_counts(db, "done-1") == (0, 0)

        # 再寫入逐句字幕時先展開封存回逐句列，資料不遺失
        db.upsert_cue(
            "done-1",
            {"index": 4, "start_ms": 4000, "end_ms": 4500, "zh": "中4", "en": "L4"},
            400.0,
        )
        assert not db.is_archived("done-1")
        assert _row_counts(db, "done-1") == (4, 3)
        assert [c["zh"] for c in db.load_job_content("done-1")[1]] == ["中1", "改過", "中3", "中4"]

        # 刪除任務連同封存一起刪除
        assert db.archive_job("done-1") is True
        assert db.delete_job("done-1") is True
        assert db.is_archived("done-1") is False
    finally:
        db.close()


def test_job_manager_archives_on_done_and_migrates_existing(tmp_path: Path):
    db_path = tmp_path / "migrate.db"
    db = JobDatabase(db_path)
    _seed_job(db, "old-done", status="done", n_src=2, n_cues=2)
    _seed_job(db, "old-stop", status="cancelled", n_src=2, n_cues=1)
    db.close()

    async def scenario():
        # 啟動時把既有已完成任務遷移為封存；未完成的保持逐句
        manager = JobManager(db_path=db_path)
        try:
            assert manager._db is not None
            assert manager._db.is_archived("old-done")
            assert not manager._db.is_archived("old-stop")
            old = manager.get_job("old-done")
            assert old is not None and old.cue_count == 2 and old.content_loaded is False
            assert [c["zh"] for c in old.cues] == ["中1", "中2"]

            # 已封存任務透過 JobManager 編輯單句，重啟後仍保留
            assert manager.update_cue("old-done", 1, zh="新譯") is not None

            # 新任務翻譯完成後自動封存
            async def runner(job: TranslationJob) -> None:
                for i in range(1, 3):
                    await job.add_cue(
                        {"index": i, "total": 2, "start_ms": i, "end_ms": i + 1,
                         "start": "a", "end": "b", "zh": f"新{i}", "en": f"N{i}"}
                    )

            job = manager.create_job(kind="srt", source_label="new.srt", runner=runner)
            assert job._task is not None
            await job._task
            assert job.status == "done"
            assert manager._db.is_archived(job.job_id)
            assert _row_counts(manager._db, job.job_id) == (0, 0)
            new_id = job.job_id
        finally:
            await manager.shutdown()

        manager = JobManager(db_path=db_path)
        try:
            reloaded = manager.get_job(new_id)
            assert reloaded is not None and reloaded.cue_count == 2
            assert [c["zh"] for c in reloaded.cues] == ["新1", "新2"]
            assert manager.get_job("old-done").cues[0]["zh"] == "新譯"
            summaries = {s["job_id"]: s for s in manager.list_jobs()}
            assert summaries[new_id]["completed"] == 2
        finally:
            await manager.shutdown()

    asyncio.run(scenario())


def test_compact_if_needed_reclaims_space_after_archive(tmp_path: Path):
    db_path = tmp_path / "compact.db"
    db = JobDatabase(db_path)
    try:
        long_text = "x" * 400
        db.upsert_job(
            job_id="big", kind="srt", source_label="big.srt", video_url=None, media_path=None,
            remote_stream_url=None, remote_headers={}, remote_is_hls=False, source_lang="en",
            target_lang="zh-TW", status="done", stage="done", message="", total=3000,
            error=None, created_at=1.0, updated_at=1.0,
            source_entries=[
                {"index": i, "start": "a", "end": "b", "text": f"{long_text}{i}"}
                for i in range(1, 3001)
            ],
        )
        # 空閒空間太少時不壓縮
        assert db.compact_if_needed() is False

        assert db.archive_job("big") is True
        free_before = db._conn.execute("PRAGMA freelist_count").fetchone()[0]
        assert free_before >= 256
        assert db.compact_if_needed() is True
        assert db._conn.execute("PRAGMA freelist_count").fetchone()[0] == 0
        # 壓縮後內容完整
        assert len(db.load_job_content("big")[0]) == 3000
        # 已壓縮過，再呼叫不重做
        assert db.compact_if_needed() is False
    finally:
        db.close()


def test_startup_checkpoint_flushes_wal_into_main_file(tmp_path: Path):
    db_path = tmp_path / "wal.db"
    db = JobDatabase(db_path)
    _seed_job(db, "w1", status="cancelled", n_src=50, n_cues=10)
    wal = db_path.with_name(db_path.name + "-wal")
    assert wal.exists() and wal.stat().st_size > 0
    db.checkpoint()
    assert wal.stat().st_size == 0

    # 連線仍開著（模擬後端執行中）時只複製主檔、不帶 -wal，也是完整資料
    import shutil
    copy_path = tmp_path / "copy.db"
    shutil.copy(db_path, copy_path)
    db.close()
    copy = JobDatabase(copy_path)
    try:
        src, cues = copy.load_job_content("w1")
        assert len(src) == 50 and len(cues) == 10
    finally:
        copy.close()
