"""實片量測：用目前的使用者設定跑一次「轉錄 → 高品質翻譯」，印出字幕指標並寫出中上英下 SRT。

任務資料寫在暫存目錄，不會動到使用者的 echosub.db。
用法：python scripts/eval-subtitles.py <影片> --out <輸出.srt> [--source-lang en]
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
import tempfile
import time
from pathlib import Path

# 模型不在快取時直接報錯，不自動下載（必須在匯入 faster-whisper 之前設定）
os.environ["HF_HUB_OFFLINE"] = "1"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "echosub-api"))

from config import get_settings  # noqa: E402
from routes.translate import _run_translation_into_job  # noqa: E402
from services.components import COMPONENTS, ComponentManager  # noqa: E402
from services.jobs import JobManager, TranslationJob  # noqa: E402
from services.srt import build_bilingual_srt, timestamp_to_seconds  # noqa: E402
from services.transcriber import WhisperTranscriber  # noqa: E402
from services.translator import create_translator  # noqa: E402


def activate_components() -> None:
    """打包版 Python 需啟用已安裝的 GPU 元件才能使用 CUDA。
    不呼叫 ComponentManager.startup()，它會清理元件資料夾，量測工具不該動到。"""
    manager = ComponentManager()
    for spec in COMPONENTS.values():
        if manager.state(spec) == "installed":
            manager._activate(spec)
            print(f"component={spec.id}")


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("video", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--source-lang", default="en")
    args = parser.parse_args()
    if not args.video.is_file():
        parser.error(f"找不到影片：{args.video}")

    activate_components()
    settings = get_settings()
    for name in (
        "translator_backend",
        "openai_base_url",
        "openai_model",
        "openai_disable_thinking",
        "whisper_model_id",
    ):
        print(f"{name}={getattr(settings, name)}")

    started = time.perf_counter()
    lang, entries = await WhisperTranscriber(settings).transcribe(
        args.video, language=args.source_lang
    )
    transcribed = time.perf_counter()

    translator = create_translator(settings)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        jobs = JobManager(db_path=Path(tmp) / "eval.db", cache_dir=Path(tmp) / "cache")
        job = TranslationJob(job_id="eval", kind="media", source_label=args.video.name)
        try:
            await _run_translation_into_job(
                job,
                entries,
                translator,
                jobs=jobs,
                source_lang=lang,
                target_lang=settings.target_lang,
                context_window=settings.context_window,
                quality_mode="high",
                batch_size=settings.high_quality_batch_size,
                auto_glossary=settings.high_quality_auto_glossary,
                asr_source=True,
            )
        finally:
            await translator.aclose()
    finished = time.perf_counter()

    # 以翻譯流程實際使用的原文輸出（人名校正後的版本）
    final = [
        type(entries[0])(
            index=c["index"], start=c["start"], end=c["end"], text=c["en"]
        )
        for c in job.cues
    ]
    args.out.write_text(
        build_bilingual_srt(final, [c["zh"] for c in job.cues]) + "\n",
        encoding="utf-8",
    )

    durations = [
        timestamp_to_seconds(e.end) - timestamp_to_seconds(e.start) for e in final
    ]
    print(f"cues={len(final)}")
    print(f"over_6s={sum(d > 6.0005 for d in durations)}")
    print(f"under_0.7s={sum(d < 0.6995 for d in durations)}")
    print(f"over_56_chars={sum(len(e.text) > 56 for e in final)}")
    print(f"over_14_words={sum(len(e.text.split()) > 14 for e in final)}")
    print(f"transcribe_seconds={transcribed - started:.0f}")
    print(f"translate_seconds={finished - transcribed:.0f}")
    print(f"total_seconds={finished - started:.0f}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    asyncio.run(main())
