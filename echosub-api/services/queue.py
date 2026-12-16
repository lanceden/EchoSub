"""批次佇列排程器與 AUTO_SUMMARY 背景協調服務。"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import logging
from pathlib import Path
import uuid

from config import Settings
from services.jobs import JobManager, TranslationJob
from services.srt import SubtitleEntry
from services.summarizer import generate_job_summary
from services.transcriber import WhisperTranscriber
from services.translator import TranslatorBackend

logger = logging.getLogger(__name__)


class QueueManager:
    """管理背景批次翻譯佇列（單線執行、互動任務優先、SQLite 持久化）。"""

    def __init__(
        self,
        *,
        jobs: JobManager,
        get_translator: Callable[[], TranslatorBackend],
        get_transcriber: Callable[[], WhisperTranscriber],
        get_settings: Callable[[], Settings],
        job_starter: Callable[[dict], Awaitable[TranslationJob]] | None = None,
    ) -> None:
        self._jobs = jobs
        self._get_translator = get_translator
        self._get_transcriber = get_transcriber
        self._get_settings = get_settings
        self._job_starter = job_starter or self._default_start_item_job
        self._wake_event = asyncio.Event()
        self._scheduler_task: asyncio.Task[None] | None = None
        self._summary_tasks: set[asyncio.Task[None]] = set()
        self._active_item_id: str | None = None
        self._stopped = False

    def startup(self) -> None:
        self._stopped = False
        if self._jobs._db is not None:
            reset_count = self._jobs._db.reset_running_queue_items()
            if reset_count:
                logger.info("已將 %d 筆中斷的佇列項目還原為待執行", reset_count)
        self._jobs.register_finish_callback(self._on_job_finished)
        if self._scheduler_task is None or self._scheduler_task.done():
            self._scheduler_task = asyncio.create_task(
                self._run_loop(), name="echosub-queue-scheduler"
            )
        self._wake_event.set()

    async def shutdown(self) -> None:
        self._stopped = True
        self._wake_event.set()
        if self._scheduler_task and not self._scheduler_task.done():
            self._scheduler_task.cancel()
            try:
                await self._scheduler_task
            except asyncio.CancelledError:
                pass
        for task in list(self._summary_tasks):
            if not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

    def _require_db(self):
        if self._jobs._db is None:
            raise RuntimeError("佇列功能需要啟用 SQLite 資料庫")
        return self._jobs._db

    def enqueue_items(self, specs: list[dict]) -> list[dict]:
        db = self._require_db()
        batch_id = uuid.uuid4().hex[:10]
        records = [
            {
                "item_id": uuid.uuid4().hex[:12],
                "batch_id": batch_id,
                "kind": spec["kind"],
                "source_value": spec["source_value"],
                "title": spec.get("title") or "",
                "source_lang": spec.get("source_lang") or "en",
                "target_lang": spec.get("target_lang") or "zh-TW",
                "status": "pending",
            }
            for spec in specs
        ]
        created = db.add_queue_items(records)
        self._wake_event.set()
        return self.enrich_items(created)

    def list_items(self) -> list[dict]:
        db = self._require_db()
        return self.enrich_items(db.list_queue_items())

    def enrich_items(self, items: list[dict]) -> list[dict]:
        enriched: list[dict] = []
        for item in items:
            copy = dict(item)
            job_id = copy.get("job_id")
            job = self._jobs.get_job(job_id) if job_id else None
            if job is not None:
                copy["job_stage"] = job.stage
                copy["job_message"] = job.message
                copy["translated_count"] = job.cue_count
                copy["total"] = job.total
                if not copy.get("title"):
                    copy["title"] = job.display_name
                if not copy.get("summary_status") and self._jobs.get_job_summary(job.job_id):
                    copy["summary_status"] = "done"
            else:
                copy["job_stage"] = None
                copy["job_message"] = None
                copy["translated_count"] = 0
                copy["total"] = None
            enriched.append(copy)
        return enriched

    async def retry_item(self, item_id: str) -> dict | None:
        db = self._require_db()
        item = db.get_queue_item(item_id)
        if item is None:
            return None
        if item["status"] == "running":
            return self.enrich_items([item])[0]
        updated = db.update_queue_item(item_id, status="pending", error=None)
        self._wake_event.set()
        return self.enrich_items([updated])[0] if updated else None

    def reorder_pending(self, item_ids: list[str]) -> list[dict]:
        db = self._require_db()
        return self.enrich_items(db.reorder_pending_queue_items(item_ids))

    async def delete_or_cancel_item(self, item_id: str) -> bool:
        db = self._require_db()
        item = db.get_queue_item(item_id)
        if item is None:
            return False
        if item["status"] == "running" and item.get("job_id"):
            await self._jobs.cancel_job(item["job_id"])
            db.update_queue_item(item_id, status="cancelled", error=None)
            return True
        return db.delete_queue_item(item_id)

    def clear_completed(self) -> int:
        db = self._require_db()
        return db.clear_completed_queue_items()

    async def _on_job_finished(self, job: TranslationJob) -> None:
        self._wake_event.set()
        await self._maybe_trigger_auto_summary(job)

    async def _maybe_trigger_auto_summary(self, job: TranslationJob) -> None:
        if job.status != "done" or not job.cues:
            return
        settings = self._get_settings()
        mode = getattr(settings, "auto_summary", "off")
        if mode == "off":
            return
        if mode == "queue" and job.origin != "queue":
            return
        translator = self._get_translator()
        if translator.backend_name == "local":
            return
        if self._jobs.get_job_summary(job.job_id) is not None:
            return

        task = asyncio.create_task(
            self._run_auto_summary(job, translator, settings.target_lang),
            name=f"auto-summary-{job.job_id}",
        )
        self._summary_tasks.add(task)
        task.add_done_callback(self._summary_tasks.discard)

    async def _run_auto_summary(
        self,
        job: TranslationJob,
        translator: TranslatorBackend,
        default_target_lang: str,
    ) -> None:
        db = self._jobs._db
        q_item = db.get_queue_item_by_job(job.job_id) if db else None
        try:
            if translator.status != "ready":
                await translator.load()
            result = await generate_job_summary(
                translator=translator,
                cues=list(job.cues),
                title=job.display_name or "",
                target_lang=job.target_lang or default_target_lang,
            )
            self._jobs.save_job_summary(
                job_id=job.job_id,
                summary_md=result["summary_md"],
                chapters=result["chapters"],
                backend_name=result["backend_name"],
                model_name=result["model_name"],
            )
            if db and q_item:
                db.update_queue_item(q_item["item_id"], summary_status="done")
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("背景自動生成 AI 筆記失敗 (%s)", job.job_id, exc_info=True)
            if db and q_item:
                db.update_queue_item(q_item["item_id"], summary_status="error")

    async def _default_start_item_job(self, item: dict) -> TranslationJob:
        from routes.translate import (
            _resolve_job_quality_mode,
            _run_translation_into_job,
            launch_media_path_job,
            launch_url_job,
        )

        settings = self._get_settings()
        translator = self._get_translator()
        transcriber = self._get_transcriber()

        existing_job_id = item.get("job_id")
        if existing_job_id:
            existing = self._jobs.get_job(existing_job_id)
            if existing is not None and existing.can_resume:
                start_index = len(existing.cues)
                entries = [
                    SubtitleEntry(
                        index=int(entry["index"]),
                        start=str(entry["start"]),
                        end=str(entry["end"]),
                        text=str(entry["text"]),
                    )
                    for entry in existing.source_entries
                ]

                async def resume_runner(target_job: TranslationJob) -> None:
                    await _run_translation_into_job(
                        target_job,
                        entries,
                        translator,
                        jobs=self._jobs,
                        source_lang=target_job.source_lang,
                        target_lang=target_job.target_lang,
                        context_window=settings.context_window,
                        start_index=start_index,
                        quality_mode=_resolve_job_quality_mode(settings, target_job),
                        batch_size=settings.high_quality_batch_size,
                        auto_glossary=settings.high_quality_auto_glossary,
                    )

                existing.origin = "queue"
                return self._jobs.resume_job(existing, resume_runner)

        kind = item["kind"]
        if kind == "url":
            return launch_url_job(
                jobs=self._jobs,
                translator=translator,
                transcriber=transcriber,
                settings=settings,
                url=item["source_value"],
                source_lang=item.get("source_lang"),
                target_lang=item.get("target_lang"),
                origin="queue",
                initial_title=item.get("title"),
            )

        media_path = Path(item["source_value"]).expanduser().resolve()
        if not media_path.is_file():
            raise FileNotFoundError(f"找不到本機檔案：{item['source_value']}")
        return launch_media_path_job(
            jobs=self._jobs,
            translator=translator,
            transcriber=transcriber,
            settings=settings,
            media_path=media_path,
            source_lang=item.get("source_lang"),
            target_lang=item.get("target_lang"),
            origin="queue",
        )

    async def _run_loop(self) -> None:
        db = self._jobs._db
        if db is None:
            return

        while not self._stopped:
            try:
                if self._jobs.has_active_interactive_job():
                    self._wake_event.clear()
                    await self._wake_event.wait()
                    continue

                next_item = db.get_next_pending_queue_item()
                if next_item is None:
                    self._wake_event.clear()
                    await self._wake_event.wait()
                    continue

                item_id = next_item["item_id"]
                self._active_item_id = item_id
                db.update_queue_item(item_id, status="running", error=None)

                try:
                    job = await self._job_starter(next_item)
                    db.update_queue_item(item_id, job_id=job.job_id)
                    if job._task is not None:
                        try:
                            await job._task
                        except asyncio.CancelledError:
                            if self._stopped:
                                raise
                        except Exception:
                            pass

                    if job.status == "done":
                        db.update_queue_item(item_id, status="done", error=None)
                    elif job.status == "cancelled":
                        db.update_queue_item(item_id, status="cancelled", error=None)
                    else:
                        db.update_queue_item(
                            item_id,
                            status="error",
                            error=job.error or job.message or "任務執行失敗",
                        )
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    logger.exception("佇列項目執行失敗 (%s)", item_id)
                    db.update_queue_item(item_id, status="error", error=str(exc))
                finally:
                    self._active_item_id = None
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("佇列排程迴圈發生未預期錯誤")
                await asyncio.sleep(1.0)
