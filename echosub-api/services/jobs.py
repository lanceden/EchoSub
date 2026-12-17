from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import InitVar, dataclass, field
import json
import logging
from pathlib import Path
import time
import uuid

from services.db import JobDatabase, _extract_file_name

logger = logging.getLogger(__name__)


@dataclass
class TranslationJob:
    job_id: str
    kind: str  # "youtube" | "media" | "srt"
    source_label: str
    file_name: str | None = None
    video_url: str | None = None
    media_path: str | None = None
    remote_stream_url: str | None = None
    remote_headers: dict[str, str] = field(default_factory=dict)
    remote_is_hls: bool = False
    source_lang: str = "en"
    target_lang: str = "zh-TW"
    source_entries: InitVar[list[dict] | None] = None
    status: str = "running"  # "running" | "done" | "error" | "cancelled"
    stage: str = "queued"
    message: str = "任務已建立..."
    total: int | None = None
    progress: int | None = None  # 0–100；僅 Whisper 辨識階段會填入
    cues: InitVar[list[dict] | None] = None
    error: str | None = None
    last_position_ms: int = 0
    origin: str = "interactive"  # "interactive" | "queue"
    replaces_job_id: str | None = None  # 重新翻譯：本任務完成後要刪除的舊任務
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    # 歷史任務啟動時只載入 metadata 與句數；字幕內容在第一次存取 cues／source_entries 時才由 loader 讀取。
    cue_count_hint: int = field(default=0, repr=False)
    source_count_hint: int = field(default=0, repr=False)
    content_loader: Callable[[TranslationJob], tuple[list[dict], list[dict]]] | None = field(
        default=None, repr=False
    )
    _cond: asyncio.Condition = field(default_factory=asyncio.Condition, repr=False)
    _task: asyncio.Task | None = field(default=None, repr=False)

    def __post_init__(
        self,
        source_entries: list[dict] | None,
        cues: list[dict] | None,
    ) -> None:
        # 參數順序必須與 InitVar 欄位宣告順序一致（source_entries 在前、cues 在後）
        lazy = self.content_loader is not None
        self._cues: list[dict] | None = cues if cues is not None else (None if lazy else [])
        self._source_entries: list[dict] | None = (
            source_entries if source_entries is not None else (None if lazy else [])
        )

    @property
    def content_loaded(self) -> bool:
        return self._cues is not None and self._source_entries is not None

    def _ensure_content(self) -> None:
        if self._cues is not None and self._source_entries is not None:
            return
        loader = self.content_loader
        src: list[dict] = []
        cues: list[dict] = []
        if loader is not None:
            src, cues = loader(self)
        if self._source_entries is None:
            self._source_entries = src
        if self._cues is None:
            self._cues = cues
        self.content_loader = None

    @property
    def cue_count(self) -> int:
        """已完成句數；未載入內容時直接用啟動時查得的計數，不觸發載入。"""
        if self._cues is not None:
            return len(self._cues)
        return self.cue_count_hint

    @property
    def source_count(self) -> int:
        if self._source_entries is not None:
            return len(self._source_entries)
        return self.source_count_hint

    @property
    def effective_total(self) -> int:
        """總句數：優先用已記錄的 total，缺漏（如中斷時尚未寫入）則以原文句數、最後才以已完成句數推算。"""
        return self.total or self.source_count or self.cue_count

    @property
    def can_resume(self) -> bool:
        return (
            self.source_count > 0
            and self.cue_count < self.source_count
            and self.status in {"cancelled", "error"}
        )

    @property
    def display_name(self) -> str:
        if self.file_name and self.file_name.strip():
            return self.file_name.strip()
        return _extract_file_name(self.kind, self.source_label, self.media_path)

    def to_summary(self) -> dict:
        return {
            "job_id": self.job_id,
            "kind": self.kind,
            "source_label": self.source_label,
            "file_name": self.display_name,
            "video_url": self.video_url,
            "is_hls": self.remote_is_hls,
            "status": self.status,
            "stage": self.stage,
            "message": self.message,
            "total": self.effective_total if self.total is None and self.source_count else self.total,
            "completed": self.cue_count,
            "can_resume": self.can_resume,
            "error": self.error,
            "last_position_ms": self.last_position_ms,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    async def set_title(self, title: str) -> None:
        cleaned = title.strip()
        if not cleaned:
            return
        async with self._cond:
            if self.file_name == cleaned:
                return
            self.file_name = cleaned
            self._cond.notify_all()

    async def set_media(
        self,
        media_path: str | None,
        video_url: str,
        *,
        remote_stream_url: str | None = None,
        remote_headers: dict[str, str] | None = None,
        is_hls: bool = False,
    ) -> None:
        async with self._cond:
            self.media_path = media_path
            self.video_url = video_url
            self.remote_stream_url = remote_stream_url
            if remote_headers is not None:
                self.remote_headers = remote_headers
            self.remote_is_hls = is_hls
            self.updated_at = time.time()
            self._cond.notify_all()

    async def set_status(
        self,
        message: str,
        *,
        stage: str | None = None,
        total: int | None = None,
        progress: int | None = None,
    ) -> None:
        async with self._cond:
            self.message = message
            self.progress = progress
            if stage is not None:
                self.stage = stage
            if total is not None:
                self.total = total
            self.updated_at = time.time()
            self._cond.notify_all()

    async def add_cue(self, cue: dict) -> None:
        async with self._cond:
            self.cues.append(cue)
            if self.total:
                self.message = f"即時翻譯中 ({len(self.cues)}/{self.total})"
            self.updated_at = time.time()
            self._cond.notify_all()

    async def mark_done(self) -> None:
        async with self._cond:
            self.status = "done"
            self.stage = "done"
            self.total = len(self.cues)
            self.message = f"翻譯完成，共 {len(self.cues)} 句雙語字幕"
            self.updated_at = time.time()
            self._cond.notify_all()

    async def mark_error(self, error_msg: str) -> None:
        async with self._cond:
            self.status = "error"
            self.stage = "error"
            self.error = error_msg
            self.message = error_msg
            self.updated_at = time.time()
            self._cond.notify_all()

    async def mark_cancelled(self) -> None:
        async with self._cond:
            self.status = "cancelled"
            self.stage = "cancelled"
            self.message = f"已手動停止（保留已翻譯的 {len(self.cues)} 句）"
            self.updated_at = time.time()
            self._cond.notify_all()


def _cues_getter(self: TranslationJob) -> list[dict]:
    self._ensure_content()
    assert self._cues is not None
    return self._cues


def _cues_setter(self: TranslationJob, value: list[dict]) -> None:
    self._cues = value


def _source_entries_getter(self: TranslationJob) -> list[dict]:
    self._ensure_content()
    assert self._source_entries is not None
    return self._source_entries


def _source_entries_setter(self: TranslationJob, value: list[dict]) -> None:
    self._source_entries = value


# dataclass 的 InitVar 同名屬性不能在類別內直接定義 property，改在類別建立後掛上。
TranslationJob.cues = property(_cues_getter, _cues_setter)  # type: ignore[assignment,misc]
TranslationJob.source_entries = property(  # type: ignore[assignment,misc]
    _source_entries_getter, _source_entries_setter
)


class JobManager:
    """管理背景語音辨識與翻譯任務，透過 SQLite 永久保存歷史紀錄與雙語字幕。"""

    def __init__(
        self,
        *,
        db_path: Path | None = None,
        cache_dir: Path | None = None,
    ) -> None:
        self._jobs: dict[str, TranslationJob] = {}
        self._glossary_mem: list[dict[str, str]] = []
        self._summaries_mem: dict[str, dict] = {}
        self._finish_callbacks: list[Callable[[TranslationJob], Awaitable[None] | None]] = []
        self._cache_dir = cache_dir
        resolved_db = db_path or (
            (cache_dir.parent / "echosub.db") if cache_dir else None
        )
        self._db: JobDatabase | None = JobDatabase(resolved_db) if resolved_db else None
        if self._db and self._cache_dir:
            self._db.migrate_from_json_dir(self._cache_dir)
        if self._db:
            # 舊資料遷移：既有已完成任務的逐句字幕整包封存為 JSON（可重複執行）
            try:
                self._db.archive_done_jobs()
            except Exception:
                logger.exception("封存已完成任務失敗")
            # 封存刪掉逐句列後檔案不會自動縮小；空閒空間夠多時在啟動階段（尚無任務寫入）壓縮一次
            try:
                self._db.compact_if_needed()
            except Exception:
                logger.warning("壓縮資料庫失敗", exc_info=True)
            # 上次關閉多半是強制終止，WAL 可能殘留未寫回主檔的資料；啟動時寫回並清空
            try:
                self._db.checkpoint()
            except Exception:
                logger.warning("WAL checkpoint 失敗", exc_info=True)
        self._load_persisted_jobs()

    def create_job(
        self,
        *,
        kind: str,
        source_label: str,
        video_url: str | None = None,
        origin: str = "interactive",
        runner: Callable[[TranslationJob], Awaitable[None]],
        fields: dict | None = None,
    ) -> TranslationJob:
        job_id = uuid.uuid4().hex[:12]
        job = TranslationJob(
            job_id=job_id,
            kind=kind,
            source_label=source_label,
            video_url=video_url,
            origin=origin,
        )
        for name, value in (fields or {}).items():
            setattr(job, name, value)
        self._jobs[job_id] = job
        self._persist_job(job)

        self._start_task(job, runner)
        return job

    def register_finish_callback(
        self, callback: Callable[[TranslationJob], Awaitable[None] | None]
    ) -> None:
        self._finish_callbacks.append(callback)

    def has_active_interactive_job(self) -> bool:
        return any(
            j.status == "running" and j.origin == "interactive"
            for j in self._jobs.values()
        )

    def get_active_queue_job(self) -> TranslationJob | None:
        for j in self._jobs.values():
            if j.status == "running" and j.origin == "queue":
                return j
        return None

    def resume_job(
        self,
        job: TranslationJob,
        runner: Callable[[TranslationJob], Awaitable[None]],
    ) -> TranslationJob:
        job.status = "running"
        job.stage = "translating"
        job.error = None
        job.message = f"從第 {len(job.cues) + 1} 句繼續翻譯..."
        job.updated_at = time.time()
        self._persist_job(job)
        self._start_task(job, runner)
        return job

    def _start_task(
        self,
        job: TranslationJob,
        runner: Callable[[TranslationJob], Awaitable[None]],
    ) -> None:
        if not getattr(job, "_persist_wrapped", False):
            orig_add_cue = job.add_cue

            async def _persisting_add_cue(cue: dict) -> None:
                await orig_add_cue(cue)
                if self._db:
                    try:
                        self._db.upsert_cue(job.job_id, cue, job.updated_at)
                    except Exception:
                        logger.debug("寫入單句字幕至 SQLite 失敗", exc_info=True)

            job.add_cue = _persisting_add_cue  # type: ignore[method-assign]
            job._persist_wrapped = True  # type: ignore[attr-defined]

        async def _wrapped() -> None:
            try:
                await runner(job)
                if job.status == "running":
                    await job.mark_done()
            except asyncio.CancelledError:
                await job.mark_cancelled()
                raise
            except Exception as exc:
                logger.exception("背景任務失敗 (%s)", job.job_id)
                await job.mark_error(str(exc))
            finally:
                self._persist_job(job)
                if job.status == "done":
                    # 此處到刪除完成之間不讓出事件迴圈，前端收到 done 時舊紀錄已移除
                    await self._remove_replaced(job)
                for cb in list(self._finish_callbacks):
                    try:
                        res = cb(job)
                        if asyncio.iscoroutine(res):
                            await res
                    except Exception:
                        logger.debug("任務完成回呼執行失敗 (%s)", job.job_id, exc_info=True)

        job._task = asyncio.create_task(
            _wrapped(), name=f"echosub-job-{job.job_id}"
        )

    def get_job(self, job_id: str) -> TranslationJob | None:
        return self._jobs.get(job_id)

    def get_latest_job(self) -> TranslationJob | None:
        if not self._jobs:
            return None
        return max(self._jobs.values(), key=lambda j: j.created_at)

    async def discard_unfinished_retranslations(self, job_id: str) -> bool:
        """清掉同一任務先前沒翻完的重翻半成品；已有一個正在進行時回傳 False。"""
        attempts = [j for j in self._jobs.values() if j.replaces_job_id == job_id]
        if any(j.status == "running" for j in attempts):
            return False
        for attempt in attempts:
            await self.delete_job_record(attempt.job_id)
        return True

    async def _remove_replaced(self, job: TranslationJob) -> None:
        if job.replaces_job_id:
            await self.delete_job_record(job.replaces_job_id)

    def _is_pending_replacement(self, job: TranslationJob) -> bool:
        """尚未完成、舊版仍在的重翻任務：找既有結果時要略過，讓舊版繼續可用。"""
        return (
            job.status in {"cancelled", "error"}
            and job.replaces_job_id in self._jobs
        )

    def find_latest_by_source(self, source_label: str) -> TranslationJob | None:
        target = source_label.strip()
        matches = [
            j
            for j in self._jobs.values()
            if j.source_label.strip() == target
            and not self._is_pending_replacement(j)
            and (
                j.status == "running"
                or (j.status == "done" and j.cue_count > 0)
                or j.can_resume
            )
        ]
        if not matches:
            return None
        # 優先回傳正在執行中的，其次是最新建立的
        matches.sort(
            key=lambda j: (1 if j.status == "running" else 0, j.created_at),
            reverse=True,
        )
        return matches[0]

    def find_latest_media_job(self, file_path: str) -> TranslationJob | None:
        """依完整路徑或純檔名查找既有本地影音任務（相容舊版網頁上傳只存檔名的快取）。"""
        target_path = file_path.strip().lower()
        target_name = Path(file_path.strip()).name.lower()

        matches: list[TranslationJob] = []
        for j in self._jobs.values():
            if j.kind != "media" or self._is_pending_replacement(j):
                continue
            if not (
                j.status == "running"
                or (j.status == "done" and j.cue_count > 0)
                or j.can_resume
            ):
                continue

            label = j.source_label.strip()
            media_p = (j.media_path or "").strip()
            label_name = Path(label).name.lower() if label else ""

            if (
                label.lower() == target_path
                or (media_p and media_p.lower() == target_path)
                or (target_name and label_name == target_name)
            ):
                matches.append(j)

        if not matches:
            return None

        # 優先順序：已完成（有字幕）> 正在執行中 > 已翻譯句數最多 > 最新建立
        matches.sort(
            key=lambda j: (
                2 if (j.status == "done" and j.cue_count > 0) else (1 if j.status == "running" else 0),
                j.cue_count,
                j.created_at,
            ),
            reverse=True,
        )
        return matches[0]

    async def cancel_job(self, job_id: str) -> bool:
        job = self._jobs.get(job_id)
        if not job or not job._task or job._task.done():
            return False
        job._task.cancel()
        try:
            await job._task
        except asyncio.CancelledError:
            pass
        return True

    def list_jobs(self, *, query: str | None = None, limit: int = 100) -> list[dict]:
        if self._db:
            return self._db.list_job_summaries(query=query, limit=limit)
        items = sorted(self._jobs.values(), key=lambda j: j.updated_at, reverse=True)
        if query and query.strip():
            q = query.strip().lower()
            items = [
                j
                for j in items
                if q in j.source_label.lower() or q in j.display_name.lower()
            ]
        return [j.to_summary() for j in items[:limit]]

    def update_job_title(self, job_id: str, title: str) -> bool:
        cleaned = title.strip()
        if not cleaned:
            return False
        job = self._jobs.get(job_id)
        if job is not None:
            job.file_name = cleaned
        updated_db = self._db.update_file_name(job_id, cleaned) if self._db else False
        return (job is not None) or updated_db

    def get_jobs_needing_title(self) -> list[TranslationJob]:
        result: list[TranslationJob] = []
        for job in self._jobs.values():
            src = job.source_label.strip()
            if not src.startswith(("http://", "https://")):
                continue
            current = (job.file_name or "").strip()
            if not current or current == src or current.startswith(("http://", "https://")):
                result.append(job)
        return result

    async def delete_job_record(self, job_id: str) -> bool:
        """取消運行中的任務並從 SQLite 永久刪除紀錄（不刪除使用者原始影片檔）。"""
        await self.cancel_job(job_id)
        removed_mem = self._jobs.pop(job_id, None) is not None
        removed_db = self._db.delete_job(job_id) if self._db else False
        return removed_mem or removed_db

    def update_playback_position(self, job_id: str, position_ms: int) -> bool:
        pos = max(0, int(position_ms))
        job = self._jobs.get(job_id)
        if job is not None:
            job.last_position_ms = pos
        updated_db = (
            self._db.update_playback_position(job_id, pos) if self._db else False
        )
        return (job is not None) or updated_db

    def update_cue(
        self,
        job_id: str,
        cue_index: int,
        *,
        zh: str | None = None,
        en: str | None = None,
    ) -> dict | None:
        job = self._jobs.get(job_id)
        if job is None:
            return None

        target_cue: dict | None = None
        for cue in job.cues:
            if int(cue.get("index", 0)) == cue_index:
                if zh is not None:
                    cue["zh"] = zh
                if en is not None:
                    cue["en"] = en
                target_cue = dict(cue)
                break

        if target_cue is None:
            return None

        now = time.time()
        job.updated_at = now
        if self._db:
            try:
                self._db.update_cue(
                    job_id,
                    cue_index,
                    zh=target_cue.get("zh"),
                    en=target_cue.get("en"),
                    updated_at=now,
                )
            except Exception:
                logger.debug("更新單句字幕至 SQLite 失敗", exc_info=True)
        return target_cue

    def get_glossary(self) -> list[dict[str, str]]:
        if self._db:
            return self._db.list_glossary()
        return list(self._glossary_mem)

    def get_job_summary(self, job_id: str) -> dict | None:
        if self._db:
            return self._db.get_job_summary(job_id)
        return self._summaries_mem.get(job_id)

    def save_job_summary(
        self,
        *,
        job_id: str,
        summary_md: str,
        chapters: list[dict],
        backend_name: str,
        model_name: str,
    ) -> dict:
        if self._db:
            return self._db.upsert_job_summary(
                job_id=job_id,
                summary_md=summary_md,
                chapters=chapters,
                backend_name=backend_name,
                model_name=model_name,
            )
        now = time.time()
        existing = self._summaries_mem.get(job_id)
        record = {
            "job_id": job_id,
            "summary_md": summary_md,
            "chapters": chapters,
            "backend_name": backend_name,
            "model_name": model_name,
            "created_at": existing["created_at"] if existing else now,
            "updated_at": now,
        }
        self._summaries_mem[job_id] = record
        return record

    def set_glossary(self, entries: list[dict[str, str]]) -> list[dict[str, str]]:
        now = time.time()
        if self._db:
            return self._db.replace_glossary(entries, updated_at=now)
        cleaned: list[dict[str, str]] = []
        seen: set[str] = set()
        for item in entries:
            src = str(item.get("source", "")).strip()
            tgt = str(item.get("target", "")).strip()
            if not src or not tgt or src.lower() in seen:
                continue
            seen.add(src.lower())
            cleaned.append({"source": src, "target": tgt})
        self._glossary_mem = cleaned
        return list(self._glossary_mem)

    async def shutdown(self) -> None:
        tasks = [
            job._task
            for job in self._jobs.values()
            if job._task and not job._task.done()
        ]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        if self._db:
            self._db.close()

    async def stream_events(
        self, job: TranslationJob, *, from_index: int = 0
    ) -> AsyncIterator[str]:
        """先補送 from_index 之後已完成的字幕，再即時串流後續進度，直到任務結束。"""
        cursor = max(0, from_index)
        last_message: str | None = None
        last_video_url: str | None = job.video_url
        last_file_name: str = job.display_name

        yield self._ndjson(
            {
                "type": "job",
                **job.to_summary(),
            }
        )

        while True:
            async with job._cond:
                pending_cues = job.cues[cursor:]
                cursor += len(pending_cues)
                status = job.status
                message = job.message
                stage = job.stage
                total = job.total
                progress = job.progress
                error = job.error
                video_url = job.video_url
                file_name = job.display_name

            if file_name and file_name != last_file_name:
                last_file_name = file_name
                yield self._ndjson(
                    {
                        "type": "meta",
                        "job_id": job.job_id,
                        "file_name": file_name,
                    }
                )

            if video_url and video_url != last_video_url:
                last_video_url = video_url
                yield self._ndjson(
                    {
                        "type": "media",
                        "video_url": video_url,
                        "is_hls": job.remote_is_hls,
                    }
                )

            if message != last_message and status == "running":
                last_message = message
                yield self._ndjson(
                    {
                        "type": "status",
                        "stage": stage,
                        "message": message,
                        "total": total,
                        "progress": progress,
                    }
                )

            for cue in pending_cues:
                yield self._ndjson({"type": "cue", **cue})

            if status == "done":
                yield self._ndjson({"type": "done", "total": len(job.cues)})
                return
            if status == "cancelled":
                yield self._ndjson(
                    {
                        "type": "cancelled",
                        "job_id": job.job_id,
                        "message": message,
                        "total": job.effective_total,
                        "completed": len(job.cues),
                        "can_resume": job.can_resume,
                    }
                )
                return
            if status == "error":
                yield self._ndjson(
                    {
                        "type": "error",
                        "job_id": job.job_id,
                        "message": error or "後端處理失敗",
                        "total": job.effective_total,
                        "completed": len(job.cues),
                        "can_resume": job.can_resume,
                    }
                )
                return

            async with job._cond:
                if (
                    len(job.cues) == cursor
                    and job.status == "running"
                    and job.message == last_message
                    and job.video_url == last_video_url
                    and job.display_name == last_file_name
                ):
                    await job._cond.wait()

    def _load_job_content(self, job: TranslationJob) -> tuple[list[dict], list[dict]]:
        """延遲載入：第一次存取歷史任務的字幕時才從 SQLite 讀取原文與雙語字幕。"""
        if not self._db:
            return [], []
        try:
            return self._db.load_job_content(job.job_id, total=job.total)
        except Exception:
            logger.exception("從 SQLite 載入任務字幕失敗 (%s)", job.job_id)
            return [], []

    def _load_persisted_jobs(self) -> None:
        if not self._db:
            return
        try:
            records = self._db.load_job_index()
        except Exception:
            logger.exception("從 SQLite 載入歷史任務失敗")
            return

        for data in records:
            job_id = data["job_id"]
            status = data["status"]
            message = data["message"]
            needs_update = False
            if status == "running":
                status = "cancelled"
                message = f"後端曾重啟，已還原先前翻譯的 {data['cue_count']} 句"
                needs_update = True

            job = TranslationJob(
                job_id=job_id,
                kind=data["kind"],
                source_label=data["source_label"],
                file_name=data.get("file_name") or None,
                video_url=data["video_url"],
                media_path=data["media_path"],
                remote_stream_url=data["remote_stream_url"],
                remote_headers=data["remote_headers"],
                remote_is_hls=data["remote_is_hls"],
                source_lang=data["source_lang"],
                target_lang=data["target_lang"],
                status=status,
                stage=data["stage"],
                message=message,
                total=data["total"],
                error=data["error"],
                last_position_ms=int(data.get("last_position_ms", 0) or 0),
                created_at=data["created_at"],
                updated_at=data["updated_at"],
                cue_count_hint=data["cue_count"],
                source_count_hint=data["source_count"],
                content_loader=self._load_job_content,
                replaces_job_id=data.get("replaces_job_id"),
            )
            self._jobs[job_id] = job
            if needs_update:
                self._persist_job(job)

        # 上次在「新版已存檔、舊版未刪」之間中斷時，啟動時補刪
        for job in list(self._jobs.values()):
            if job.status == "done" and job.replaces_job_id in self._jobs:
                self._jobs.pop(job.replaces_job_id)
                self._db.delete_job(job.replaces_job_id)

    def persist_job(self, job: TranslationJob) -> None:
        self._persist_job(job)

    def _persist_job(self, job: TranslationJob) -> None:
        if not self._db:
            return
        try:
            self._db.upsert_job(
                job_id=job.job_id,
                kind=job.kind,
                source_label=job.source_label,
                file_name=job.file_name,
                video_url=job.video_url,
                media_path=job.media_path,
                remote_stream_url=job.remote_stream_url,
                remote_headers=job.remote_headers,
                remote_is_hls=job.remote_is_hls,
                source_lang=job.source_lang,
                target_lang=job.target_lang,
                status=job.status,
                stage=job.stage,
                message=job.message,
                total=job.total,
                error=job.error,
                last_position_ms=job.last_position_ms,
                created_at=job.created_at,
                updated_at=job.updated_at,
                # 尚未載入內容的歷史任務不需重寫原文（資料庫內已有），避免觸發整批載入
                source_entries=job._source_entries,
                replaces_job_id=job.replaces_job_id,
            )
        except Exception:
            logger.debug("寫入任務至 SQLite 失敗", exc_info=True)
            return
        if job.status == "done":
            # 翻譯完成：逐句資料整包壓成 JSON 並刪除逐句列（已封存時不做事）
            try:
                self._db.archive_job(job.job_id)
            except Exception:
                logger.warning("封存已完成任務失敗 (%s)", job.job_id, exc_info=True)

    @staticmethod
    def _ndjson(payload: dict) -> str:
        return json.dumps(payload, ensure_ascii=False) + "\n"
