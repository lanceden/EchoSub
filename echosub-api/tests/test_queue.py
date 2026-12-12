import asyncio
import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from config import Settings
from routes import queue as queue_route
from routes.queue import router as queue_router
from services.jobs import JobManager, TranslationJob
from services.queue import QueueManager
from services.translator import TranslatorBackend


class FakeQueueTranslator(TranslatorBackend):
    def __init__(self, backend: str = "openai", *, fail_summary: bool = False) -> None:
        super().__init__(Settings(opencc_config=""))
        self._backend = backend
        self._fail_summary = fail_summary
        self.status = "ready"
        self.summary_calls: list[str] = []

    @property
    def backend_name(self) -> str:
        return self._backend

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
        self.summary_calls.append(user_prompt)
        if self._fail_summary:
            raise RuntimeError("summary failed intentionally")
        return json.dumps(
            {
                "summary_md": "自動摘要完成",
                "chapters": [{"title": "第一章", "start_ms": 0, "end_ms": 5000, "bullets": ["重點"]}],
            },
            ensure_ascii=False,
        )


def test_queue_db_crud_and_restart_recovery(tmp_path: Path):
    jobs = JobManager(db_path=tmp_path / "q_crud.db")
    db = jobs._db
    assert db is not None

    created = db.add_queue_items(
        [
            {
                "item_id": "item_1",
                "batch_id": "b1",
                "kind": "url",
                "source_value": "https://example.com/1",
                "title": "Video 1",
            },
            {
                "item_id": "item_2",
                "batch_id": "b1",
                "kind": "url",
                "source_value": "https://example.com/2",
                "title": "Video 2",
            },
        ]
    )
    assert [i["item_id"] for i in created] == ["item_1", "item_2"]

    db.update_queue_item("item_1", status="running")
    assert db.reset_running_queue_items() == 1
    assert db.get_queue_item("item_1")["status"] == "pending"

    reordered = db.reorder_pending_queue_items(["item_2", "item_1"])
    assert [i["item_id"] for i in reordered] == ["item_2", "item_1"]

    db.update_queue_item("item_2", status="done")
    assert db.clear_completed_queue_items() == 1
    assert [i["item_id"] for i in db.list_queue_items()] == ["item_1"]
    asyncio.run(jobs.shutdown())


def test_queue_interactive_first_and_sequential_execution(tmp_path: Path):
    async def scenario() -> None:
        jobs = JobManager(db_path=tmp_path / "q_sched.db")
        translator = FakeQueueTranslator()
        settings = Settings(auto_summary="off")

        started_items: list[str] = []
        interactive_gate = asyncio.Event()
        queue_item_gate = asyncio.Event()

        async def starter(item: dict) -> TranslationJob:
            started_items.append(item["item_id"])

            async def runner(job: TranslationJob) -> None:
                if item["item_id"] == "q1":
                    await queue_item_gate.wait()
                await job.add_cue({"id": 1, "start_ms": 0, "end_ms": 1000, "zh": "你好", "en": "hi"})

            return jobs.create_job(
                kind="url",
                source_label=item["source_value"],
                origin="queue",
                runner=runner,
            )

        qm = QueueManager(
            jobs=jobs,
            get_translator=lambda: translator,
            get_transcriber=lambda: object(),  # type: ignore[return-value]
            get_settings=lambda: settings,
            job_starter=starter,
        )

        # 先啟動一個互動任務，排程器不應取出 q1
        async def interactive_runner(job: TranslationJob) -> None:
            await interactive_gate.wait()
            await job.add_cue({"id": 1, "start_ms": 0, "end_ms": 1000, "zh": "互動", "en": "interactive"})

        jobs.create_job(
            kind="youtube",
            source_label="https://example.com/interactive",
            origin="interactive",
            runner=interactive_runner,
        )

        qm.startup()
        qm.enqueue_items(
            [
                {"kind": "url", "source_value": "https://example.com/q1", "title": "Q1"},
                {"kind": "url", "source_value": "https://example.com/q2", "title": "Q2"},
            ]
        )
        # 修正 item_id 讓測試好判斷順序
        items = jobs._db.list_queue_items()
        assert len(items) == 2

        await asyncio.sleep(0.05)
        assert started_items == []  # 互動任務進行中，佇列暫停取件

        # 放行互動任務，佇列應自動恢復執行
        interactive_gate.set()
        queue_item_gate.set()

        for _ in range(40):
            all_items = qm.list_items()
            if all(i["status"] == "done" for i in all_items):
                break
            await asyncio.sleep(0.05)

        all_items = qm.list_items()
        assert all(i["status"] == "done" for i in all_items)
        assert len(started_items) == 2

        await qm.shutdown()
        await jobs.shutdown()

    asyncio.run(scenario())


def test_auto_summary_modes_and_failure_isolation(tmp_path: Path):
    async def scenario() -> None:
        # 1) mode='queue' + 非 local 後端：只為佇列任務生成，互動任務不生成
        jobs = JobManager(db_path=tmp_path / "q_auto.db")
        translator = FakeQueueTranslator(backend="openai")
        settings = Settings(auto_summary="queue")

        async def starter(item: dict) -> TranslationJob:
            async def runner(job: TranslationJob) -> None:
                await job.add_cue({"id": 1, "start_ms": 0, "end_ms": 2000, "zh": "內容", "en": "content"})

            return jobs.create_job(
                kind="url",
                source_label=item["source_value"],
                origin="queue",
                runner=runner,
            )

        qm = QueueManager(
            jobs=jobs,
            get_translator=lambda: translator,
            get_transcriber=lambda: object(),  # type: ignore[return-value]
            get_settings=lambda: settings,
            job_starter=starter,
        )
        qm.startup()

        async def interactive_runner(job: TranslationJob) -> None:
            await job.add_cue({"id": 1, "start_ms": 0, "end_ms": 2000, "zh": "互動", "en": "interactive"})

        inter_job = jobs.create_job(
            kind="youtube",
            source_label="https://example.com/inter",
            origin="interactive",
            runner=interactive_runner,
        )
        await inter_job._task
        await asyncio.sleep(0.05)
        assert jobs.get_job_summary(inter_job.job_id) is None

        qm.enqueue_items([{"kind": "url", "source_value": "https://example.com/q", "title": "Q"}])
        for _ in range(40):
            items = qm.list_items()
            if items and items[0]["status"] == "done" and items[0]["summary_status"] == "done":
                break
            await asyncio.sleep(0.05)

        items = qm.list_items()
        assert items[0]["status"] == "done"
        assert items[0]["summary_status"] == "done"
        assert jobs.get_job_summary(items[0]["job_id"]) is not None

        # 2) local 後端不觸發
        translator._backend = "local"
        before_calls = len(translator.summary_calls)
        qm.enqueue_items([{"kind": "url", "source_value": "https://example.com/q2", "title": "Q2"}])
        for _ in range(40):
            items = qm.list_items()
            if len(items) == 2 and items[1]["status"] == "done":
                break
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.05)
        assert len(translator.summary_calls) == before_calls

        # 3) 摘要失敗不影響佇列項目 status == 'done'
        translator._backend = "openai"
        translator._fail_summary = True
        qm.enqueue_items([{"kind": "url", "source_value": "https://example.com/q3", "title": "Q3"}])
        for _ in range(40):
            items = qm.list_items()
            if len(items) == 3 and items[2]["status"] == "done" and items[2]["summary_status"] == "error":
                break
            await asyncio.sleep(0.05)
        items = qm.list_items()
        assert items[2]["status"] == "done"
        assert items[2]["summary_status"] == "error"

        await qm.shutdown()
        await jobs.shutdown()

    asyncio.run(scenario())


def test_playlist_route_with_mocked_extractor(tmp_path: Path, monkeypatch):
    app = FastAPI()
    jobs = JobManager(db_path=tmp_path / "q_route.db")
    translator = FakeQueueTranslator()
    qm = QueueManager(
        jobs=jobs,
        get_translator=lambda: translator,
        get_transcriber=lambda: object(),  # type: ignore[return-value]
        get_settings=lambda: Settings(auto_summary="off"),
    )
    app.state.jobs = jobs
    app.state.queue = qm
    app.include_router(queue_router)

    async def fake_extract(url: str) -> list[dict]:
        return [
            {"url": f"{url}&v=1", "title": "Ep 1"},
            {"url": f"{url}&v=2", "title": "Ep 2"},
        ]

    monkeypatch.setattr(queue_route, "extract_playlist_entries", fake_extract)

    client = TestClient(app)
    res = client.post("/queue/playlist", json={"url": "https://www.youtube.com/playlist?list=PL123"})
    assert res.status_code == 200
    data = res.json()
    assert data["added"] == 2
    assert [i["title"] for i in data["items"]] == ["Ep 1", "Ep 2"]

    list_res = client.get("/queue")
    assert list_res.status_code == 200
    assert len(list_res.json()["items"]) == 2
