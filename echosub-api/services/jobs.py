from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
import json
import logging
from pathlib import Path
import time
import uuid

logger = logging.getLogger(__name__)


@dataclass
class TranslationJob:
    job_id: str
    kind: str  # "youtube" | "media" | "srt"
    source_label: str
    video_url: str | None = None
    media_path: str | None = None
    remote_stream_url: str | None = None
    remote_headers: dict[str, str] = field(default_factory=dict)
    remote_is_hls: bool = False
    source_lang: str = "en"
    target_lang: str = "zh-TW"
    source_entries: list[dict] = field(default_factory=list)
    status: str = "running"  # "running" | "done" | "error" | "cancelled"
    stage: str = "queued"
    message: str = "任務已建立..."
    total: int | None = None
    cues: list[dict] = field(default_factory=list)
    error: str | None = None
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    _cond: asyncio.Condition = field(default_factory=asyncio.Condition, repr=False)
    _task: asyncio.Task | None = field(default=None, repr=False)

    @property
    def can_resume(self) -> bool:
        return (
            bool(self.source_entries)
            and len(self.cues) < len(self.source_entries)
            and self.status in {"cancelled", "error"}
        )

    def to_summary(self) -> dict:
        return {
            "job_id": self.job_id,
            "kind": self.kind,
            "source_label": self.source_label,
            "video_url": self.video_url,
            "is_hls": self.remote_is_hls,
            "status": self.status,
            "stage": self.stage,
            "message": self.message,
            "total": self.total,
            "completed": len(self.cues),
            "can_resume": self.can_resume,
            "error": self.error,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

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
    ) -> None:
        async with self._cond:
            self.message = message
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


class JobManager:
    """管理背景語音辨識與翻譯任務，支援前端重新整理後無縫續接串流。"""

    def __init__(self, cache_dir: Path | None = None, max_jobs: int = 20) -> None:
        self._jobs: dict[str, TranslationJob] = {}
        self._max_jobs = max_jobs
        self._cache_dir = cache_dir
        self._load_persisted_jobs()

    def create_job(
        self,
        *,
        kind: str,
        source_label: str,
        video_url: str | None = None,
        runner: Callable[[TranslationJob], Awaitable[None]],
    ) -> TranslationJob:
        self._evict_old_jobs()

        job_id = uuid.uuid4().hex[:12]
        job = TranslationJob(
            job_id=job_id,
            kind=kind,
            source_label=source_label,
            video_url=video_url,
        )
        self._jobs[job_id] = job

        self._start_task(job, runner)
        return job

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
                if len(job.cues) == 1 or len(job.cues) % 10 == 0:
                    self._persist_job(job)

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

        job._task = asyncio.create_task(
            _wrapped(), name=f"echosub-job-{job.job_id}"
        )

    def get_job(self, job_id: str) -> TranslationJob | None:
        return self._jobs.get(job_id)

    def get_latest_job(self) -> TranslationJob | None:
        if not self._jobs:
            return None
        return max(self._jobs.values(), key=lambda j: j.created_at)

    def find_latest_by_source(self, source_label: str) -> TranslationJob | None:
        target = source_label.strip()
        matches = [
            j
            for j in self._jobs.values()
            if j.source_label.strip() == target
            and (
                j.status == "running"
                or (j.status == "done" and len(j.cues) > 0)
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

    async def stream_events(
        self, job: TranslationJob, *, from_index: int = 0
    ) -> AsyncIterator[str]:
        """先補送 from_index 之後已完成的字幕，再即時串流後續進度，直到任務結束。"""
        cursor = max(0, from_index)
        last_message: str | None = None
        last_video_url: str | None = job.video_url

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
                error = job.error
                video_url = job.video_url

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
                        "total": job.total or len(job.cues),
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
                        "total": job.total or len(job.cues),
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
                ):
                    await job._cond.wait()

    def _evict_old_jobs(self) -> None:
        if len(self._jobs) < self._max_jobs:
            return
        finished = sorted(
            (j for j in self._jobs.values() if j.status != "running"),
            key=lambda j: j.created_at,
        )
        for job in finished[: len(self._jobs) - self._max_jobs + 1]:
            if job.media_path:
                try:
                    Path(job.media_path).unlink(missing_ok=True)
                except OSError:
                    pass
            self._jobs.pop(job.job_id, None)

    def _load_persisted_jobs(self) -> None:
        if not self._cache_dir or not self._cache_dir.is_dir():
            return
        for path in sorted(
            self._cache_dir.glob("*.json"),
            key=lambda p: p.stat().st_mtime,
        )[-self._max_jobs :]:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                job_id = data.get("job_id")
                if not job_id:
                    continue
                status = data.get("status", "done")
                cues = data.get("cues", [])
                # 若先前是在執行中被重啟中斷，標記為已保留部分字幕
                if status == "running":
                    status = "cancelled"
                    message = f"後端曾重啟，已還原先前翻譯的 {len(cues)} 句"
                else:
                    message = data.get("message", "")
                media_path = data.get("media_path")
                if not media_path:
                    for candidate in self._cache_dir.glob(f"{job_id}.*"):
                        if candidate.suffix != ".json":
                            media_path = str(candidate)
                            break
                self._jobs[job_id] = TranslationJob(
                    job_id=job_id,
                    kind=data.get("kind", "srt"),
                    source_label=data.get("source_label", ""),
                    video_url=data.get("video_url"),
                    media_path=media_path,
                    source_lang=data.get("source_lang", "en"),
                    target_lang=data.get("target_lang", "zh-TW"),
                    source_entries=data.get("source_entries", []),
                    status=status,
                    stage=data.get("stage", status),
                    message=message,
                    total=data.get("total"),
                    cues=cues,
                    error=data.get("error"),
                    created_at=data.get("created_at", path.stat().st_mtime),
                    updated_at=data.get("updated_at", path.stat().st_mtime),
                )
            except Exception:
                logger.debug("讀取任務快取失敗: %s", path, exc_info=True)

    def persist_job(self, job: TranslationJob) -> None:
        self._persist_job(job)

    def _persist_job(self, job: TranslationJob) -> None:
        if not self._cache_dir:
            return
        try:
            self._cache_dir.mkdir(parents=True, exist_ok=True)
            out_path = self._cache_dir / f"{job.job_id}.json"
            out_path.write_text(
                json.dumps(
                    {
                        **job.to_summary(),
                        "media_path": job.media_path,
                        "source_lang": job.source_lang,
                        "target_lang": job.target_lang,
                        "source_entries": job.source_entries,
                        "cues": job.cues,
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
        except Exception:
            logger.debug("寫入任務快取失敗", exc_info=True)

    @staticmethod
    def _ndjson(payload: dict) -> str:
        return json.dumps(payload, ensure_ascii=False) + "\n"
