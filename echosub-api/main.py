import asyncio
from contextlib import asynccontextmanager
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sqlite3

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from config import ENV_FILE, get_data_dir, get_settings, is_configured
from routes.components import router as components_router
from routes.queue import router as queue_router
from routes.settings import router as settings_router
from routes.translate import backfill_url_titles, router as translate_router
from services.components import ComponentManager
from services.jobs import JobManager
from services.queue import QueueManager
from services.transcriber import WhisperTranscriber
from services.translator import create_translator

logging.basicConfig(level=logging.INFO)
for _noisy in ("httpx", "httpx2", "httpcore"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)


LOG_FILE_NAME = "backend.log"


def setup_file_logging(data_dir: Path) -> Path | None:
    """把後端 log 同步寫入使用者資料目錄的 backend.log（輪替：2 MB × 3 份）。可重複呼叫。"""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return None
    log_path = data_dir / LOG_FILE_NAME
    root = logging.getLogger()
    for handler in root.handlers:
        if getattr(handler, "_echosub_file", False):
            return log_path
    try:
        handler = RotatingFileHandler(
            log_path, maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8"
        )
    except OSError:
        logging.getLogger(__name__).warning("無法建立 log 檔 %s", log_path, exc_info=True)
        return None
    handler._echosub_file = True  # type: ignore[attr-defined]
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    )
    root.addHandler(handler)
    return log_path


def _migrate_legacy_db_if_needed(legacy_db: Path, target_db: Path) -> None:
    """首次切換至使用者資料目錄時，安全將舊版 echosub-api/echosub.db 複製遷移過去。"""
    if target_db.is_file() or not legacy_db.is_file():
        return
    try:
        target_db.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(str(legacy_db)) as src, sqlite3.connect(
            str(target_db)
        ) as dst:
            src.backup(dst)
        logging.getLogger(__name__).info(
            "已自動將舊版資料庫遷移至 %s", target_db
        )
    except Exception:
        logging.getLogger(__name__).warning(
            "遷移舊版資料庫失敗（%s -> %s）", legacy_db, target_db, exc_info=True
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    env_file: Path = getattr(app.state, "env_file", ENV_FILE)
    app.state.env_file = env_file

    # 須在建立翻譯引擎前執行，讓已安裝的選用元件可被載入
    components = ComponentManager()
    components.startup()
    app.state.components = components

    translator = create_translator(settings)
    base_dir = Path(__file__).resolve().parent
    data_dir = get_data_dir()
    setup_file_logging(data_dir)
    db_path = data_dir / "echosub.db"
    _migrate_legacy_db_if_needed(base_dir / "echosub.db", db_path)

    jobs = JobManager(
        db_path=db_path,
        cache_dir=data_dir / ".jobs_cache",
    )
    if (base_dir / ".jobs_cache").is_dir() and jobs._db is not None:
        jobs._db.migrate_from_json_dir(base_dir / ".jobs_cache")
    app.state.translator = translator
    app.state.transcriber = WhisperTranscriber(settings)
    app.state.jobs = jobs
    queue = QueueManager(
        jobs=jobs,
        get_translator=lambda: app.state.translator,
        get_transcriber=lambda: app.state.transcriber,
        get_settings=get_settings,
    )
    queue.startup()
    app.state.queue = queue
    app.state.warmup_task = None
    app.state.title_backfill_task = None

    if jobs.get_jobs_needing_title():
        async def _backfill_titles() -> None:
            try:
                updated = await backfill_url_titles(jobs)
                if updated:
                    logging.getLogger(__name__).info(
                        "已自動補抓 %d 筆 URL 歷史紀錄的頁面標題", updated
                    )
            except asyncio.CancelledError:
                raise
            except Exception:
                logging.getLogger(__name__).debug(
                    "背景補抓 URL 頁面標題失敗", exc_info=True
                )

        app.state.title_backfill_task = asyncio.create_task(
            _backfill_titles(), name="url-title-backfill"
        )

    configured = is_configured(env_file)
    should_warmup = configured and (
        settings.translator_backend in ("openai", "anthropic", "gemini")
        or settings.preload_on_startup
    )

    if should_warmup:
        async def _warmup() -> None:
            try:
                await translator.load()
            except Exception:
                logging.getLogger(__name__).exception("背景預載翻譯模型失敗")

        # 僅在已完成設定且為 API 模式或明確開啟預載時，才於啟動背景初始化，避免未經確認就下載大型模型
        app.state.warmup_task = asyncio.create_task(
            _warmup(), name="translator-warmup"
        )

    try:
        yield
    finally:
        for task_attr in ("warmup_task", "title_backfill_task"):
            bg_task = getattr(app.state, task_attr, None)
            if bg_task and not bg_task.done():
                bg_task.cancel()
        await components.cancel_install()
        await queue.shutdown()
        await jobs.shutdown()
        current_translator = getattr(app.state, "translator", None)
        if current_translator is not None:
            await current_translator.aclose()


settings = get_settings()
app = FastAPI(title="EchoSub API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list + ["null"],
    allow_origin_regex=r"^(chrome|edge|moz)-extension://.*$|^https?://(localhost|127\.0\.0\.1)(:\d+)?$|^file://.*$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(settings_router)
app.include_router(components_router)
app.include_router(translate_router)
app.include_router(queue_router)


@app.get("/")
@app.get("/health")
def health_check():
    current_settings = get_settings()
    env_file: Path = getattr(app.state, "env_file", ENV_FILE)
    translator = getattr(app.state, "translator", None)
    return {
        "app": "echosub",  # 桌面版與擴充套件用來辨識後端，勿移除
        "status": "ok",
        "configured": is_configured(env_file),
        "backend": translator.backend_name if translator else current_settings.translator_backend,
        "model": translator.model_name if translator else None,
        "model_status": translator.status if translator else "idle",
        "model_error": translator.load_error if translator else None,
        "whisper_model": current_settings.whisper_model_id,
    }
