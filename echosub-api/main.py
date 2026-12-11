import asyncio
from contextlib import asynccontextmanager
import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from config import ENV_FILE, get_settings, is_configured
from routes.settings import router as settings_router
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
    env_file: Path = getattr(app.state, "env_file", ENV_FILE)
    app.state.env_file = env_file

    translator = create_translator(settings)
    base_dir = Path(__file__).resolve().parent
    jobs = JobManager(
        db_path=base_dir / "echosub.db",
        cache_dir=base_dir / ".jobs_cache",
    )
    app.state.translator = translator
    app.state.transcriber = WhisperTranscriber(settings)
    app.state.jobs = jobs
    app.state.warmup_task = None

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
        warmup_task = getattr(app.state, "warmup_task", None)
        if warmup_task and not warmup_task.done():
            warmup_task.cancel()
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
app.include_router(translate_router)


@app.get("/")
@app.get("/health")
def health_check():
    current_settings = get_settings()
    env_file: Path = getattr(app.state, "env_file", ENV_FILE)
    translator = getattr(app.state, "translator", None)
    return {
        "status": "ok",
        "configured": is_configured(env_file),
        "backend": translator.backend_name if translator else current_settings.translator_backend,
        "model": translator.model_name if translator else None,
        "model_status": translator.status if translator else "idle",
        "model_error": translator.load_error if translator else None,
        "whisper_model": current_settings.whisper_model_id,
    }
