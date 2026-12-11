import asyncio
from contextlib import asynccontextmanager
import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from config import get_settings
from routes.translate import router as translate_router
from services.jobs import JobManager
from services.transcriber import WhisperTranscriber
from services.translator import create_translator

logging.basicConfig(level=logging.INFO)
for _noisy in ("httpx", "httpx2", "httpcore"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    translator = create_translator(settings)
    base_dir = Path(__file__).resolve().parent
    jobs = JobManager(
        db_path=base_dir / "echosub.db",
        cache_dir=base_dir / ".jobs_cache",
    )
    app.state.translator = translator
    app.state.transcriber = WhisperTranscriber(settings)
    app.state.jobs = jobs

    async def _warmup() -> None:
        try:
            await translator.load()
        except Exception:
            logging.getLogger(__name__).exception("背景預載翻譯模型失敗")

    # 背景預載模型，讓 HTTP 服務立即就緒，避免重載或啟動期間前端收到 Failed to fetch
    warmup_task = asyncio.create_task(_warmup(), name="translator-warmup")
    try:
        yield
    finally:
        if not warmup_task.done():
            warmup_task.cancel()
        await jobs.shutdown()
        await translator.aclose()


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
app.include_router(translate_router)


@app.get("/")
@app.get("/health")
def health_check():
    translator = getattr(app.state, "translator", None)
    return {
        "status": "ok",
        "backend": translator.backend_name if translator else settings.translator_backend,
        "model": translator.model_name if translator else None,
        "model_status": translator.status if translator else "idle",
        "model_error": translator.load_error if translator else None,
        "whisper_model": settings.whisper_model_id,
    }
