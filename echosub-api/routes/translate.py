import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
import tempfile
from typing import Literal
from urllib.parse import quote, urljoin

from fastapi import APIRouter, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
import httpx
from pydantic import BaseModel

from config import get_data_dir, get_settings
from services.jobs import JobManager, TranslationJob
from services.srt import (
    SubtitleEntry,
    build_bilingual_srt,
    format_bilingual_block,
    parse_subtitles,
    timestamp_to_seconds,
)
from services.batch_translator import (
    QualityMode,
    align_batch_end,
    clamp_batch_size,
    extract_auto_glossary,
    proofread_names,
    retranslate_in_window,
    supports_batch_translation,
    translate_batch,
)
from services.media_tools import find_ffmpeg
from services.summarizer import SummaryGenerationError, generate_job_summary
from services.transcriber import WhisperTranscriber
from services.translator import (
    MAX_CONSECUTIVE_TRANSLATION_FAILURES,
    TranslationFatalError,
    TranslatorBackend,
    is_error_translation,
)
from services.youtube import (
    download_youtube_audio,
    extract_stream_info,
    extract_youtube_id,
    fetch_url_title,
    fetch_youtube_subtitles,
)

router = APIRouter()


class YouTubeTranslateRequest(BaseModel):
    url: str
    source_lang: str | None = None
    target_lang: str | None = None
    fallback_whisper: bool = True
    force_whisper: bool = False
    quality_mode: QualityMode | None = None


class LocalMediaPathRequest(BaseModel):
    file_path: str
    source_lang: str | None = None
    target_lang: str | None = None
    quality_mode: QualityMode | None = None


class ExtractUrlRequest(BaseModel):
    url: str
    source_lang: str | None = None
    fallback_whisper: bool = True
    force_whisper: bool = False


class ExtractMediaPathRequest(BaseModel):
    file_path: str
    source_lang: str | None = None


class PlaybackPositionRequest(BaseModel):
    position_ms: int


class UpdateCueRequest(BaseModel):
    zh: str | None = None
    en: str | None = None


class RetranslateCueRequest(BaseModel):
    instruction: str | None = None


class SummaryGenerateRequest(BaseModel):
    force: bool = False


class GlossaryEntryModel(BaseModel):
    source: str
    target: str


class GlossaryUpdateRequest(BaseModel):
    entries: list[GlossaryEntryModel]


def _get_translator(request: Request) -> TranslatorBackend:
    translator: TranslatorBackend | None = getattr(
        request.app.state, "translator", None
    )
    if translator is None:
        raise HTTPException(status_code=503, detail="翻譯引擎尚未就緒")
    return translator


def _get_transcriber(request: Request) -> WhisperTranscriber:
    transcriber: WhisperTranscriber | None = getattr(
        request.app.state, "transcriber", None
    )
    if transcriber is None:
        raise HTTPException(status_code=503, detail="Whisper 模組尚未就緒")
    return transcriber


def _get_jobs(request: Request) -> JobManager:
    jobs: JobManager | None = getattr(request.app.state, "jobs", None)
    if jobs is None:
        raise HTTPException(status_code=503, detail="任務管理器尚未就緒")
    return jobs


async def _read_subtitle_file(file: UploadFile) -> list[SubtitleEntry]:
    raw = await file.read()
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(
            status_code=400, detail="字幕檔編碼必須是 UTF-8"
        ) from exc

    entries = parse_subtitles(content)
    if not entries:
        raise HTTPException(
            status_code=400, detail="找不到有效的 SRT 或 VTT 字幕內容"
        )
    return entries


def _neighbor_context(
    entries: list[SubtitleEntry], index: int, window: int
) -> tuple[str | None, str | None]:
    if window <= 0:
        return None, None
    prev_text = entries[index - 1].text if index > 0 else None
    next_text = entries[index + 1].text if index + 1 < len(entries) else None
    return prev_text, next_text


def _resolve_quality_mode(
    settings,
    *,
    source_type: Literal["online", "local", "srt"],
    override: QualityMode | None = None,
) -> QualityMode:
    if override in ("fast", "high"):
        return override
    if source_type == "online":
        return settings.online_translation_quality
    if source_type == "srt":
        return settings.srt_translation_quality
    return settings.local_translation_quality


def _resolve_job_quality_mode(
    settings,
    job: TranslationJob,
    override: QualityMode | None = None,
) -> QualityMode:
    if job.kind == "srt":
        source_type: Literal["online", "local", "srt"] = "srt"
    elif job.kind == "youtube" or job.source_label.startswith(("http://", "https://")):
        source_type = "online"
    else:
        source_type = "local"
    return _resolve_quality_mode(settings, source_type=source_type, override=override)


async def _run_translation_into_job(
    job: TranslationJob,
    entries: list[SubtitleEntry],
    translator: TranslatorBackend,
    *,
    jobs: JobManager,
    source_lang: str,
    target_lang: str,
    context_window: int,
    start_index: int = 0,
    quality_mode: QualityMode = "fast",
    batch_size: int = 40,
    auto_glossary: bool = True,
    asr_source: bool = False,
) -> None:
    total = len(entries)
    job.source_lang = source_lang
    job.target_lang = target_lang
    job.source_entries = [
        {"index": e.index, "start": e.start, "end": e.end, "text": e.text}
        for e in entries
    ]
    jobs.persist_job(job)

    if translator.status != "ready":
        await job.set_status(
            f"正在下載／載入翻譯模型（{translator.model_name}），完成後會自動開始翻譯...",
            stage="loading_model",
            total=total,
        )
        await translator.load()

    remaining = total - start_index
    use_high_quality = (
        quality_mode == "high"
        and remaining >= 4
        and supports_batch_translation(translator)
    )

    if use_high_quality:
        # 只校正剛由語音辨識產生、尚未翻譯的原文；續譯時沿用已存的版本
        if asr_source and start_index == 0:
            await job.set_status(
                "正在校正聽錯的人名...", stage="translating", total=total
            )
            entries = await proofread_names(
                translator, entries, source_lang=source_lang, target_lang=target_lang
            )
            job.source_entries = [
                {"index": e.index, "start": e.start, "end": e.end, "text": e.text}
                for e in entries
            ]
            jobs.persist_job(job)

        effective_glossary = jobs.get_glossary()
        if auto_glossary:
            await job.set_status(
                f"共 {total} 句，正在分析專有名詞與上下文（高品質模式）...",
                stage="translating",
                total=total,
            )
            effective_glossary = await extract_auto_glossary(
                translator,
                entries,
                source_lang=source_lang,
                target_lang=target_lang,
                existing_glossary=effective_glossary,
            )

        step = clamp_batch_size(batch_size)
        batch_start = start_index
        while batch_start < total:
            batch_end = align_batch_end(entries, batch_start, step)
            await job.set_status(
                f"高品質批次翻譯中（第 {batch_start + 1}–{batch_end} / {total} 句）...",
                stage="translating",
                total=total,
            )
            # 每批重新讀取使用者詞彙表並與自動術語表合併（保留使用者的即時編輯）
            latest_user_glossary = jobs.get_glossary()
            merged_glossary = effective_glossary
            if latest_user_glossary:
                seen = {
                    str(item.get("source", "")).strip().lower()
                    for item in latest_user_glossary
                    if item.get("source")
                }
                merged_glossary = [
                    *latest_user_glossary,
                    *[
                        item
                        for item in effective_glossary
                        if str(item.get("source", "")).strip().lower() not in seen
                    ],
                ]

            translations = await translate_batch(
                translator,
                entries,
                batch_start=batch_start,
                batch_end=batch_end,
                source_lang=source_lang,
                target_lang=target_lang,
                glossary=merged_glossary,
                context_window=context_window,
            )
            for offset, zh in enumerate(translations):
                i = batch_start + offset
                entry = entries[i]
                await job.add_cue(
                    {
                        "index": i + 1,
                        "total": total,
                        "start_ms": int(round(timestamp_to_seconds(entry.start) * 1000)),
                        "end_ms": int(round(timestamp_to_seconds(entry.end) * 1000)),
                        "start": entry.start,
                        "end": entry.end,
                        "zh": zh,
                        "en": entry.text,
                    }
                )
            batch_start = batch_end
        return

    await job.set_status(
        f"共 {total} 句，從第 {start_index + 1} 句開始翻譯..."
        if start_index > 0
        else f"共 {total} 句，開始即時翻譯...",
        stage="translating",
        total=total,
    )

    pending_errors: list[dict] = []
    for i in range(start_index, total):
        entry = entries[i]
        prev_text, next_text = _neighbor_context(entries, i, context_window)
        glossary = jobs.get_glossary()
        zh = await translator.safe_translate(
            entry.text,
            source_lang=source_lang,
            target_lang=target_lang,
            prev_text=prev_text,
            next_text=next_text,
            glossary=glossary,
            raise_on_fatal=True,
        )
        cue = {
            "index": i + 1,
            "total": total,
            "start_ms": int(round(timestamp_to_seconds(entry.start) * 1000)),
            "end_ms": int(round(timestamp_to_seconds(entry.end) * 1000)),
            "start": entry.start,
            "end": entry.end,
            "zh": zh,
            "en": entry.text,
        }
        if is_error_translation(zh):
            pending_errors.append(cue)
            if len(pending_errors) >= MAX_CONSECUTIVE_TRANSLATION_FAILURES:
                raise TranslationFatalError(
                    f"連續 {len(pending_errors)} 句翻譯失敗，已中止任務：{zh}"
                )
            continue
        for err_cue in pending_errors:
            await job.add_cue(err_cue)
        pending_errors.clear()
        await job.add_cue(cue)

    for err_cue in pending_errors:
        await job.add_cue(err_cue)


@router.get("/jobs")
async def list_jobs(
    request: Request,
    q: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
):
    """列出 SQLite 中所有翻譯歷史紀錄（依最近更新排序，支援關鍵字搜尋）。"""
    jobs = _get_jobs(request)
    return {"jobs": jobs.list_jobs(query=q, limit=limit)}


async def backfill_url_titles(jobs: JobManager, *, concurrency: int = 3) -> int:
    """為尚未取得頁面標題的既有 URL 任務補抓標題並寫回 SQLite。"""
    pending = jobs.get_jobs_needing_title()
    if not pending:
        return 0

    sem = asyncio.Semaphore(max(1, concurrency))
    updated = 0

    async def _one(job: TranslationJob) -> None:
        nonlocal updated
        async with sem:
            try:
                title = await fetch_url_title(job.source_label, allow_ytdlp=True)
                if title:
                    await job.set_title(title)
                    if jobs.update_job_title(job.job_id, title):
                        updated += 1
            except Exception:
                pass

    await asyncio.gather(*(_one(j) for j in pending), return_exceptions=True)
    return updated


@router.post("/jobs/refresh_titles")
async def refresh_job_titles(request: Request):
    """補抓所有尚未取得頁面標題的 URL 任務標題。"""
    jobs = _get_jobs(request)
    updated = await backfill_url_titles(jobs)
    return {"updated": updated, "jobs": jobs.list_jobs()}


@router.get("/jobs/latest")
async def get_latest_job(request: Request):
    jobs = _get_jobs(request)
    latest = jobs.get_latest_job()
    if latest is None:
        return {"job": None}
    return {"job": latest.to_summary()}


@router.get("/jobs/by_url")
async def get_job_by_url(request: Request, url: str = Query(...)):
    jobs = _get_jobs(request)
    found = jobs.find_latest_by_source(url)
    if found is None:
        return {"job": None}
    return {"job": found.to_summary()}


@router.get("/jobs/{job_id}")
async def get_job_snapshot(request: Request, job_id: str):
    jobs = _get_jobs(request)
    job = jobs.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="找不到指定的任務")
    return {**job.to_summary(), "cues": job.cues}


@router.get("/jobs/{job_id}/stream")
async def stream_job(
    request: Request,
    job_id: str,
    from_index: int = Query(default=0, ge=0),
):
    jobs = _get_jobs(request)
    job = jobs.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="找不到指定的任務")

    return StreamingResponse(
        jobs.stream_events(job, from_index=from_index),
        media_type="application/x-ndjson; charset=utf-8",
    )


async def _proxy_remote_stream(
    request: Request, target_url: str, base_headers: dict[str, str]
) -> StreamingResponse:
    req_headers = dict(base_headers)
    if range_header := request.headers.get("range"):
        req_headers["Range"] = range_header

    client = httpx.AsyncClient(follow_redirects=True, timeout=30.0)
    upstream = await client.send(
        client.build_request("GET", target_url, headers=req_headers),
        stream=True,
    )

    resp_headers: dict[str, str] = {}
    for key in (
        "content-type",
        "content-length",
        "content-range",
        "accept-ranges",
    ):
        if val := upstream.headers.get(key):
            resp_headers[key] = val

    async def body() -> AsyncIterator[bytes]:
        try:
            async for chunk in upstream.aiter_bytes(64 * 1024):
                yield chunk
        finally:
            await upstream.aclose()
            await client.aclose()

    return StreamingResponse(
        body(),
        status_code=upstream.status_code,
        headers=resp_headers,
        media_type=upstream.headers.get("content-type", "video/mp4"),
    )


def _rewrite_m3u8(content: str, base_url: str, job_id: str) -> str:
    rewritten: list[str] = []
    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            rewritten.append(line)
            continue
        abs_url = urljoin(base_url, stripped)
        rewritten.append(f"/jobs/{job_id}/hls_seg?u={quote(abs_url, safe='')}")
    return "\n".join(rewritten) + "\n"


async def _stream_ffmpeg_mp4(
    media_file: Path, start_seconds: float = 0.0
) -> StreamingResponse:
    """使用 ffmpeg 即時轉成瀏覽器通用的 H.264 + AAC 雙聲道 fMP4 串流（解決 MKV / HEVC / 5.1 無法播放）。"""
    ffmpeg_bin = find_ffmpeg()
    if not ffmpeg_bin:
        raise HTTPException(
            status_code=500, detail="找不到 ffmpeg，無法轉碼播放此影片格式"
        )

    cmd = [ffmpeg_bin, "-hide_banner", "-loglevel", "error"]
    if start_seconds > 0:
        cmd.extend(["-ss", f"{start_seconds:.3f}"])
    cmd.extend(
        [
            "-i",
            str(media_file),
            "-map",
            "0:v:0?",
            "-map",
            "0:a:0?",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-tune",
            "zerolatency",
            "-crf",
            "23",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-ac",
            "2",
            "-b:a",
            "160k",
            "-movflags",
            "frag_keyframe+empty_moov+default_base_moof",
            "-f",
            "mp4",
            "pipe:1",
        ]
    )

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )

    async def body() -> AsyncIterator[bytes]:
        try:
            assert proc.stdout is not None
            while chunk := await proc.stdout.read(64 * 1024):
                yield chunk
        finally:
            if proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                await proc.wait()

    return StreamingResponse(body(), media_type="video/mp4")


@router.get("/jobs/{job_id}/media")
async def get_job_media(
    request: Request,
    job_id: str,
    transcode: bool = Query(default=False),
    t: float = Query(default=0.0, ge=0.0),
):
    jobs = _get_jobs(request)
    job = jobs.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="找不到指定的任務")
    if job.media_path:
        media_file = Path(job.media_path)
        if media_file.is_file():
            if transcode:
                return await _stream_ffmpeg_mp4(media_file, start_seconds=t)
            return FileResponse(media_file, filename=job.source_label)
    if job.remote_stream_url:
        return await _proxy_remote_stream(
            request, job.remote_stream_url, job.remote_headers
        )
    raise HTTPException(status_code=404, detail="找不到此任務的影片串流")


@router.get("/jobs/{job_id}/hls.m3u8")
async def get_job_hls_manifest(request: Request, job_id: str):
    jobs = _get_jobs(request)
    job = jobs.get_job(job_id)
    if job is None or not job.remote_stream_url:
        raise HTTPException(status_code=404, detail="找不到 HLS 串流")

    async with httpx.AsyncClient(follow_redirects=True, timeout=20.0) as client:
        upstream = await client.get(
            job.remote_stream_url, headers=job.remote_headers
        )
        upstream.raise_for_status()
        rewritten = _rewrite_m3u8(
            upstream.text, str(upstream.url), job_id
        )
    return Response(
        content=rewritten, media_type="application/vnd.apple.mpegurl"
    )


@router.get("/jobs/{job_id}/hls_seg")
async def get_job_hls_segment(
    request: Request, job_id: str, u: str = Query(...)
):
    jobs = _get_jobs(request)
    job = jobs.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="找不到指定的任務")
    if ".m3u8" in u.lower():
        async with httpx.AsyncClient(follow_redirects=True, timeout=20.0) as client:
            upstream = await client.get(u, headers=job.remote_headers)
            upstream.raise_for_status()
            rewritten = _rewrite_m3u8(upstream.text, str(upstream.url), job_id)
        return Response(
            content=rewritten, media_type="application/vnd.apple.mpegurl"
        )
    return await _proxy_remote_stream(request, u, job.remote_headers)


@router.post("/jobs/{job_id}/resume")
async def resume_job_stream(request: Request, job_id: str):
    """從上次中斷的句數繼續翻譯，不重跑 Whisper 或前面已翻好的句子。"""
    settings = get_settings()
    jobs = _get_jobs(request)
    translator = _get_translator(request)
    job = jobs.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="找不到指定的任務")

    if job.status == "running":
        return StreamingResponse(
            jobs.stream_events(job, from_index=len(job.cues)),
            media_type="application/x-ndjson; charset=utf-8",
        )

    if not job.source_entries:
        raise HTTPException(
            status_code=400, detail="此任務缺少原始語音段落紀錄，無法續譯"
        )

    start_index = len(job.cues)
    entries = [
        SubtitleEntry(
            index=int(item["index"]),
            start=str(item["start"]),
            end=str(item["end"]),
            text=str(item["text"]),
        )
        for item in job.source_entries
    ]

    async def runner(target_job: TranslationJob) -> None:
        await _run_translation_into_job(
            target_job,
            entries,
            translator,
            jobs=jobs,
            source_lang=target_job.source_lang,
            target_lang=target_job.target_lang,
            context_window=settings.context_window,
            start_index=start_index,
            quality_mode=_resolve_job_quality_mode(settings, target_job),
            batch_size=settings.high_quality_batch_size,
            auto_glossary=settings.high_quality_auto_glossary,
        )

    jobs.resume_job(job, runner)
    return StreamingResponse(
        jobs.stream_events(job, from_index=start_index),
        media_type="application/x-ndjson; charset=utf-8",
    )


@router.post("/jobs/{job_id}/retranslate")
async def retranslate_job_stream(request: Request, job_id: str):
    """用目前的翻譯引擎與詞彙表整份重翻已完成的任務；沿用原文（不重跑 Whisper），翻完才取代舊版。"""
    settings = get_settings()
    jobs = _get_jobs(request)
    translator = _get_translator(request)
    old = jobs.get_job(job_id)
    if old is None:
        raise HTTPException(status_code=404, detail="找不到指定的任務")
    if old.status != "done":
        raise HTTPException(status_code=409, detail="任務完成後才能重新翻譯")
    if not old.source_entries:
        raise HTTPException(status_code=409, detail="此任務缺少原文紀錄，無法重新翻譯")

    source_entries = [dict(item) for item in old.source_entries]
    entries = [
        SubtitleEntry(
            index=int(item["index"]),
            start=str(item["start"]),
            end=str(item["end"]),
            text=str(item["text"]),
        )
        for item in source_entries
    ]
    if not await jobs.discard_unfinished_retranslations(job_id):
        raise HTTPException(status_code=409, detail="這個任務正在重新翻譯中")

    async def runner(job: TranslationJob) -> None:
        await _run_translation_into_job(
            job,
            entries,
            translator,
            jobs=jobs,
            source_lang=job.source_lang,
            target_lang=job.target_lang,
            context_window=settings.context_window,
            quality_mode=_resolve_job_quality_mode(settings, job),
            batch_size=settings.high_quality_batch_size,
            auto_glossary=settings.high_quality_auto_glossary,
            asr_source=job.kind == "media",
        )

    job = jobs.create_job(
        kind=old.kind,
        source_label=old.source_label,
        runner=runner,
        fields={
            "replaces_job_id": job_id,
            "file_name": old.file_name,
            "media_path": old.media_path,
            "remote_stream_url": old.remote_stream_url,
            "remote_headers": dict(old.remote_headers),
            "remote_is_hls": old.remote_is_hls,
            "source_lang": old.source_lang,
            "target_lang": old.target_lang,
            "last_position_ms": old.last_position_ms,
            "source_entries": source_entries,
        },
    )
    if old.video_url:
        # 指向後端媒體串流的網址帶有任務編號，要換成新任務的
        job.video_url = old.video_url.replace(f"/jobs/{job_id}/", f"/jobs/{job.job_id}/")
        jobs.persist_job(job)
    return StreamingResponse(
        jobs.stream_events(job),
        media_type="application/x-ndjson; charset=utf-8",
    )


@router.delete("/jobs/{job_id}")
async def cancel_job(request: Request, job_id: str):
    jobs = _get_jobs(request)
    cancelled = await jobs.cancel_job(job_id)
    return {"job_id": job_id, "cancelled": cancelled}


@router.delete("/jobs/{job_id}/record")
async def delete_job_record(request: Request, job_id: str):
    """從 SQLite 永久刪除一筆翻譯歷史紀錄。"""
    jobs = _get_jobs(request)
    deleted = await jobs.delete_job_record(job_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="找不到指定的紀錄")
    return {"job_id": job_id, "deleted": True}


@router.patch("/jobs/{job_id}/position")
async def update_job_position(
    request: Request, job_id: str, body: PlaybackPositionRequest
):
    """儲存影片上次播放進度（毫秒）至 SQLite，供下次開啟自動續播。"""
    jobs = _get_jobs(request)
    updated = jobs.update_playback_position(job_id, body.position_ms)
    if not updated:
        raise HTTPException(status_code=404, detail="找不到指定的任務")
    return {"job_id": job_id, "last_position_ms": max(0, int(body.position_ms))}


@router.patch("/jobs/{job_id}/cues/{cue_index}")
async def update_job_cue(
    request: Request, job_id: str, cue_index: int, body: UpdateCueRequest
):
    """手動編輯單句雙語字幕並立即寫回 SQLite。"""
    jobs = _get_jobs(request)
    updated = jobs.update_cue(job_id, cue_index, zh=body.zh, en=body.en)
    if updated is None:
        raise HTTPException(status_code=404, detail="找不到指定的字幕句子")
    return {"job_id": job_id, "cue": updated}


@router.post("/jobs/{job_id}/cues/{cue_index}/retranslate")
async def retranslate_job_cue(
    request: Request,
    job_id: str,
    cue_index: int,
    body: RetranslateCueRequest | None = None,
):
    """使用目前翻譯引擎、上下文與詞彙表重新翻譯單句，並更新 SQLite。"""
    settings = get_settings()
    jobs = _get_jobs(request)
    translator = _get_translator(request)
    job = jobs.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="找不到指定的任務")

    target_pos: int | None = None
    for idx, c in enumerate(job.cues):
        if int(c.get("index", 0)) == cue_index:
            target_pos = idx
            break
    if target_pos is None:
        raise HTTPException(status_code=404, detail="找不到指定的字幕句子")

    cue = job.cues[target_pos]
    source_text = str(cue.get("en") or "").strip()
    if not source_text:
        raise HTTPException(status_code=400, detail="此句缺少原文，無法重翻")

    prev_text = (
        str(job.cues[target_pos - 1].get("en") or "").strip() or None
        if target_pos > 0 and settings.context_window > 0
        else None
    )
    next_text = (
        str(job.cues[target_pos + 1].get("en") or "").strip() or None
        if target_pos + 1 < len(job.cues) and settings.context_window > 0
        else None
    )

    if translator.status != "ready":
        await translator.load()

    source_lang = job.source_lang or settings.source_lang
    target_lang = job.target_lang or settings.target_lang
    glossary = jobs.get_glossary()
    instruction = body.instruction if body else None

    zh = None
    # 不分快速／高品質模式：帶整段上下文但只輸出一句，速度接近單句翻譯
    if len(job.cues) >= 4 and supports_batch_translation(translator):
        zh = await retranslate_in_window(
            translator,
            [str(c.get("en") or "") for c in job.cues],
            target_pos,
            source_lang=source_lang,
            target_lang=target_lang,
            window_size=settings.high_quality_batch_size,
            glossary=glossary,
            instruction=instruction,
        )

    if zh is None:
        zh = await translator.safe_translate(
            source_text,
            source_lang=source_lang,
            target_lang=target_lang,
            prev_text=prev_text,
            next_text=next_text,
            glossary=glossary,
            instruction=instruction,
        )

    updated = jobs.update_cue(job_id, cue_index, zh=zh)
    if updated is None:
        raise HTTPException(status_code=404, detail="更新重翻結果失敗")
    return {"job_id": job_id, "cue": updated}


@router.get("/jobs/{job_id}/summary")
async def get_job_summary(request: Request, job_id: str):
    """取得既有任務的 AI 章節大綱與重點筆記。"""
    jobs = _get_jobs(request)
    if jobs.get_job(job_id) is None:
        raise HTTPException(status_code=404, detail="找不到指定的任務")
    return {"job_id": job_id, "summary": jobs.get_job_summary(job_id)}


@router.post("/jobs/{job_id}/summary")
async def create_job_summary(
    request: Request,
    job_id: str,
    body: SummaryGenerateRequest | None = None,
):
    """使用目前翻譯模型生成（或重新生成）AI 章節大綱與重點筆記。"""
    jobs = _get_jobs(request)
    job = jobs.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="找不到指定的任務")
    if not job.cues:
        raise HTTPException(status_code=400, detail="此任務尚無字幕內容，無法生成筆記")

    force = bool(body.force) if body else False
    if not force:
        existing = jobs.get_job_summary(job_id)
        if existing is not None:
            return {"job_id": job_id, "summary": existing}

    translator = _get_translator(request)
    if translator.status != "ready":
        await translator.load()

    settings = get_settings()
    try:
        result = await generate_job_summary(
            translator=translator,
            cues=list(job.cues),
            title=job.source_label or "",
            target_lang=job.target_lang or settings.target_lang,
        )
    except SummaryGenerationError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    saved = jobs.save_job_summary(
        job_id=job_id,
        summary_md=result["summary_md"],
        chapters=result["chapters"],
        backend_name=result["backend_name"],
        model_name=result["model_name"],
    )
    return {"job_id": job_id, "summary": saved}


@router.get("/glossary")
async def get_glossary(request: Request):
    """取得自訂專有名詞詞彙表。"""
    jobs = _get_jobs(request)
    return {"entries": jobs.get_glossary()}


@router.put("/glossary")
async def update_glossary(request: Request, body: GlossaryUpdateRequest):
    """更新自訂專有名詞詞彙表並保存至 SQLite。"""
    jobs = _get_jobs(request)
    saved = jobs.set_glossary(
        [{"source": e.source, "target": e.target} for e in body.entries]
    )
    return {"entries": saved}


def _format_clock(seconds: float) -> str:
    total = max(0, int(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"


def _make_whisper_progress(job: TranslationJob, base_message: str):
    """建立可從背景執行緒呼叫的 Whisper 進度回報（百分比變動才推送）。"""
    loop = asyncio.get_running_loop()
    last_pct = -1

    async def _apply(pct: int, position: float, duration: float) -> None:
        if job.stage != "whisper":  # 已進入翻譯階段，不要覆寫較新的狀態
            return
        await job.set_status(
            f"{base_message} {pct}%（{_format_clock(position)} / {_format_clock(duration)}）",
            stage="whisper",
            progress=pct,
        )

    def report(position: float, duration: float) -> None:
        nonlocal last_pct
        pct = min(99, int(position / duration * 100)) if duration > 0 else 0
        if pct == last_pct:
            return
        last_pct = pct
        asyncio.run_coroutine_threadsafe(_apply(pct, position, duration), loop)

    return report


async def _notify_if_waiting_for_queue_whisper(
    jobs: JobManager, job: TranslationJob
) -> None:
    if job.origin != "interactive":
        return
    active_q = jobs.get_active_queue_job()
    if active_q is not None and active_q.stage == "whisper":
        await job.set_status(
            f"背景佇列正在轉錄《{active_q.display_name}》，完成後立即開始...",
            stage="whisper",
        )


def launch_url_job(
    *,
    jobs: JobManager,
    translator: TranslatorBackend,
    transcriber: WhisperTranscriber,
    settings,
    url: str,
    source_lang: str | None = None,
    target_lang: str | None = None,
    fallback_whisper: bool = True,
    force_whisper: bool = False,
    quality_mode: QualityMode | None = None,
    origin: str = "interactive",
    initial_title: str | None = None,
) -> TranslationJob:
    src = source_lang or settings.source_lang
    tgt = target_lang or settings.target_lang
    resolved_quality = _resolve_quality_mode(
        settings, source_type="online", override=quality_mode
    )
    is_youtube = extract_youtube_id(url) is not None

    async def runner(job: TranslationJob) -> None:
        asr_source = False
        if (
            initial_title
            and initial_title.strip()
            and not initial_title.strip().startswith(("http://", "https://"))
        ):
            await job.set_title(initial_title.strip())
            jobs.update_job_title(job.job_id, initial_title.strip())

        entries: list[SubtitleEntry] = []
        detected_lang = src
        loop = asyncio.get_running_loop()

        def report_download(msg: str) -> None:
            loop.call_soon_threadsafe(
                asyncio.create_task,
                job.set_status(msg, stage="downloading"),
            )

        async def _apply_resolved_title(raw_title: str | None) -> None:
            cleaned = (raw_title or "").strip()
            if (
                cleaned
                and cleaned != url.strip()
                and not cleaned.startswith(("http://", "https://"))
            ):
                await job.set_title(cleaned)
                jobs.update_job_title(job.job_id, cleaned)

        title_task: asyncio.Task[None] | None = None
        if is_youtube:
            async def _fetch_and_apply_yt_title() -> None:
                try:
                    title = await fetch_url_title(url)
                    await _apply_resolved_title(title)
                except Exception:
                    pass

            title_task = asyncio.create_task(_fetch_and_apply_yt_title())

            if not force_whisper:
                await job.set_status("正在擷取 YouTube 字幕...", stage="fetching")
                try:
                    _, detected_lang, entries = await fetch_youtube_subtitles(
                        url, preferred_lang=src
                    )
                except Exception as exc:
                    if not fallback_whisper:
                        raise RuntimeError(f"擷取字幕失敗：{exc}") from exc
                    await job.set_status(
                        "找不到可用 YouTube 字幕，改用本地 Whisper 語音辨識中...",
                        stage="whisper",
                    )

            if not entries:
                with tempfile.TemporaryDirectory(
                    prefix="echosub_", ignore_cleanup_errors=True
                ) as tmpdir:
                    await job.set_status(
                        "正在下載音訊供 Whisper 辨識...", stage="downloading"
                    )
                    audio_path = await download_youtube_audio(
                        url, Path(tmpdir), on_progress=report_download
                    )
                    whisper_msg = f"正在使用 Whisper ({settings.whisper_model_id}) 轉錄語音..."
                    await job.set_status(whisper_msg, stage="whisper", progress=0)
                    await _notify_if_waiting_for_queue_whisper(jobs, job)
                    detected_lang, entries = await transcriber.transcribe(
                        audio_path,
                        language=source_lang,
                        on_progress=_make_whisper_progress(job, whisper_msg),
                    )
                    asr_source = True
        else:
            await job.set_status("正在解析線上影片串流網址...", stage="fetching")
            info = await extract_stream_info(url, preferred_lang=src)
            resolved_title = info.get("title")
            if (
                resolved_title
                and str(resolved_title).strip() != url.strip()
                and not str(resolved_title).strip().startswith(("http://", "https://"))
            ):
                await _apply_resolved_title(str(resolved_title))
            else:
                async def _fetch_and_apply_generic_title() -> None:
                    try:
                        title = await fetch_url_title(url)
                        await _apply_resolved_title(title)
                    except Exception:
                        pass

                title_task = asyncio.create_task(_fetch_and_apply_generic_title())

            stream_url = info.get("stream_url")
            is_hls = bool(info.get("is_hls"))
            headers = info.get("headers") or {}

            if stream_url:
                proxy_path = (
                    f"/jobs/{job.job_id}/hls.m3u8"
                    if is_hls
                    else f"/jobs/{job.job_id}/media"
                )
                await job.set_media(
                    None,
                    proxy_path,
                    remote_stream_url=stream_url,
                    remote_headers=headers,
                    is_hls=is_hls,
                )

            sub_url = info.get("subtitle_url")
            if sub_url and not force_whisper:
                try:
                    async with httpx.AsyncClient(
                        follow_redirects=True, timeout=20.0
                    ) as client:
                        sub_res = await client.get(sub_url, headers=headers)
                        if sub_res.is_success:
                            entries = parse_subtitles(sub_res.text)
                            detected_lang = info.get("subtitle_lang") or src
                except Exception:
                    entries = []

            if not entries:
                with tempfile.TemporaryDirectory(
                    prefix="echosub_", ignore_cleanup_errors=True
                ) as tmpdir:
                    await job.set_status(
                        "影片已開播，背景只下載輕量音軌供 Whisper 辨識...",
                        stage="downloading",
                    )
                    audio_path = await download_youtube_audio(
                        url, Path(tmpdir), on_progress=report_download
                    )
                    whisper_msg = f"正在使用 Whisper ({settings.whisper_model_id}) 轉錄語音..."
                    await job.set_status(whisper_msg, stage="whisper", progress=0)
                    await _notify_if_waiting_for_queue_whisper(jobs, job)
                    detected_lang, entries = await transcriber.transcribe(
                        audio_path,
                        language=source_lang,
                        on_progress=_make_whisper_progress(job, whisper_msg),
                    )
                    asr_source = True

        if not entries:
            raise RuntimeError("未能取得任何字幕內容")

        try:
            await _run_translation_into_job(
                job,
                entries,
                translator,
                jobs=jobs,
                source_lang=detected_lang,
                target_lang=tgt,
                context_window=settings.context_window,
                quality_mode=resolved_quality,
                batch_size=settings.high_quality_batch_size,
                auto_glossary=settings.high_quality_auto_glossary,
                asr_source=asr_source,
            )
        finally:
            if title_task is not None and not title_task.done():
                try:
                    await asyncio.wait_for(title_task, timeout=2.0)
                except Exception:
                    title_task.cancel()

    return jobs.create_job(
        kind="youtube" if is_youtube else "media",
        source_label=url,
        video_url=url if is_youtube else None,
        origin=origin,
        runner=runner,
    )


def launch_media_path_job(
    *,
    jobs: JobManager,
    translator: TranslatorBackend,
    transcriber: WhisperTranscriber,
    settings,
    media_path: Path,
    source_lang: str | None = None,
    target_lang: str | None = None,
    quality_mode: QualityMode | None = None,
    origin: str = "interactive",
) -> TranslationJob:
    tgt = target_lang or settings.target_lang
    resolved_quality = _resolve_quality_mode(
        settings, source_type="local", override=quality_mode
    )
    resolved_str = str(media_path)
    filename = media_path.name

    async def runner(job: TranslationJob) -> None:
        job.media_path = resolved_str
        job.video_url = f"/jobs/{job.job_id}/media"

        whisper_msg = f"正在使用 Whisper ({settings.whisper_model_id}) 辨識 {filename}..."
        await job.set_status(whisper_msg, stage="whisper", progress=0)
        await _notify_if_waiting_for_queue_whisper(jobs, job)
        detected_lang, entries = await transcriber.transcribe(
            media_path,
            language=source_lang,
            on_progress=_make_whisper_progress(job, whisper_msg),
        )

        if not entries:
            raise RuntimeError("音檔中沒有辨識到語音內容")

        await _run_translation_into_job(
            job,
            entries,
            translator,
            jobs=jobs,
            source_lang=detected_lang,
            target_lang=tgt,
            context_window=settings.context_window,
            quality_mode=resolved_quality,
            batch_size=settings.high_quality_batch_size,
            auto_glossary=settings.high_quality_auto_glossary,
            asr_source=True,
        )

    job = jobs.create_job(
        kind="media",
        source_label=resolved_str,
        origin=origin,
        runner=runner,
    )
    job.media_path = resolved_str
    job.video_url = f"/jobs/{job.job_id}/media"
    return job


@router.post("/youtube/translate_stream")
@router.post("/url/translate_stream")
async def youtube_translate_stream(
    request: Request,
    body: YouTubeTranslateRequest,
):
    settings = get_settings()
    translator = _get_translator(request)
    transcriber = _get_transcriber(request)
    jobs = _get_jobs(request)

    # 同一個網址若已有進行中／已完成／可續譯的任務，直接續接或重播，不重複下載音軌或重跑 Whisper
    existing = jobs.find_latest_by_source(body.url)
    if existing is not None:
        if existing.status in {"running", "done"}:
            return StreamingResponse(
                jobs.stream_events(existing, from_index=0),
                media_type="application/x-ndjson; charset=utf-8",
            )
        if existing.can_resume:
            start_index = len(existing.cues)
            entries = [
                SubtitleEntry(
                    index=int(item["index"]),
                    start=str(item["start"]),
                    end=str(item["end"]),
                    text=str(item["text"]),
                )
                for item in existing.source_entries
            ]

            async def resume_runner(target_job: TranslationJob) -> None:
                await _run_translation_into_job(
                    target_job,
                    entries,
                    translator,
                    jobs=jobs,
                    source_lang=target_job.source_lang,
                    target_lang=target_job.target_lang,
                    context_window=settings.context_window,
                    start_index=start_index,
                    quality_mode=_resolve_quality_mode(
                        settings, source_type="online", override=body.quality_mode
                    ),
                    batch_size=settings.high_quality_batch_size,
                    auto_glossary=settings.high_quality_auto_glossary,
                )

            jobs.resume_job(existing, resume_runner)
            return StreamingResponse(
                jobs.stream_events(existing, from_index=0),
                media_type="application/x-ndjson; charset=utf-8",
            )

    job = launch_url_job(
        jobs=jobs,
        translator=translator,
        transcriber=transcriber,
        settings=settings,
        url=body.url,
        source_lang=body.source_lang,
        target_lang=body.target_lang,
        fallback_whisper=body.fallback_whisper,
        force_whisper=body.force_whisper,
        quality_mode=body.quality_mode,
        origin="interactive",
    )
    return StreamingResponse(
        jobs.stream_events(job),
        media_type="application/x-ndjson; charset=utf-8",
    )


@router.post("/media/transcribe_stream")
async def media_transcribe_stream(
    request: Request,
    file: UploadFile = File(...),
    source_lang: str | None = Query(default=None),
    target_lang: str | None = Query(default=None),
    quality_mode: QualityMode | None = Query(default=None),
):
    """上傳本地影片或音檔，背景執行 Whisper 轉錄與翻譯，支援前端重新整理後自動續接。"""
    settings = get_settings()
    translator = _get_translator(request)
    transcriber = _get_transcriber(request)
    jobs = _get_jobs(request)
    tgt = target_lang or settings.target_lang
    resolved_quality = _resolve_quality_mode(
        settings, source_type="local", override=quality_mode
    )

    filename = file.filename or "media.mp4"
    suffix = Path(filename).suffix or ".mp4"
    cache_dir = get_data_dir() / ".jobs_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)

    # 先以串流分塊寫入暫存檔，避免 1GB+ 影片一次讀進 RAM
    staged_path = cache_dir / f"staging_{Path(tempfile.mktemp()).name}{suffix}"
    written = 0
    with staged_path.open("wb") as out:
        while chunk := await file.read(4 * 1024 * 1024):
            out.write(chunk)
            written += len(chunk)

    if written == 0:
        staged_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="上傳檔案不可為空")

    async def runner(job: TranslationJob) -> None:
        media_path = cache_dir / f"{job.job_id}{suffix}"
        staged_path.replace(media_path)
        job.media_path = str(media_path)
        job.video_url = f"/jobs/{job.job_id}/media"

        whisper_msg = f"正在使用 Whisper ({settings.whisper_model_id}) 辨識 {filename}..."
        await job.set_status(whisper_msg, stage="whisper", progress=0)
        await _notify_if_waiting_for_queue_whisper(jobs, job)
        detected_lang, entries = await transcriber.transcribe(
            media_path,
            language=source_lang,
            on_progress=_make_whisper_progress(job, whisper_msg),
        )

        if not entries:
            raise RuntimeError("音檔中沒有辨識到語音內容")

        await _run_translation_into_job(
            job,
            entries,
            translator,
            jobs=jobs,
            source_lang=detected_lang,
            target_lang=tgt,
            context_window=settings.context_window,
            quality_mode=resolved_quality,
            batch_size=settings.high_quality_batch_size,
            auto_glossary=settings.high_quality_auto_glossary,
            asr_source=True,
        )

    job = jobs.create_job(
        kind="media",
        source_label=filename,
        runner=runner,
    )
    job.video_url = f"/jobs/{job.job_id}/media"
    return StreamingResponse(
        jobs.stream_events(job),
        media_type="application/x-ndjson; charset=utf-8",
    )


@router.get("/media/local")
async def stream_local_media_file(
    path: str = Query(...),
    transcode: bool = Query(default=False),
    t: float = Query(default=0.0, ge=0.0),
):
    """供桌面端直接串流本機影音檔（支援 HTTP Range 拖拉時間軸與 FFmpeg 相容轉碼），不需上傳或複製。"""
    media_file = Path(path).expanduser()
    if not media_file.is_file():
        raise HTTPException(status_code=404, detail="找不到指定的本機檔案")
    if transcode:
        return await _stream_ffmpeg_mp4(media_file, start_seconds=t)
    return FileResponse(media_file, filename=media_file.name)


@router.post("/media/transcribe_path_stream")
async def media_transcribe_path_stream(
    request: Request,
    body: LocalMediaPathRequest,
):
    """桌面端專用：直接讀取本機檔案路徑執行 Whisper 轉錄與雙語翻譯（零上傳、零複製）。"""
    settings = get_settings()
    translator = _get_translator(request)
    transcriber = _get_transcriber(request)
    jobs = _get_jobs(request)
    tgt = body.target_lang or settings.target_lang

    media_path = Path(body.file_path).expanduser().resolve()
    if not media_path.is_file():
        raise HTTPException(status_code=404, detail=f"找不到本機檔案：{body.file_path}")

    resolved_str = str(media_path)
    filename = media_path.name

    # 同一個本機檔案（含舊版網頁上傳只記檔名的快取）若已有已完成／進行中／可續譯的任務，直接續接或重播
    existing = jobs.find_latest_media_job(resolved_str)
    if existing is not None:
        existing.media_path = resolved_str
        existing.video_url = f"/jobs/{existing.job_id}/media"
        jobs.persist_job(existing)
        if existing.status in {"running", "done"}:
            return StreamingResponse(
                jobs.stream_events(existing, from_index=0),
                media_type="application/x-ndjson; charset=utf-8",
            )
        if existing.can_resume:
            start_index = len(existing.cues)
            entries = [
                SubtitleEntry(
                    index=int(item["index"]),
                    start=str(item["start"]),
                    end=str(item["end"]),
                    text=str(item["text"]),
                )
                for item in existing.source_entries
            ]

            async def resume_runner(target_job: TranslationJob) -> None:
                await _run_translation_into_job(
                    target_job,
                    entries,
                    translator,
                    jobs=jobs,
                    source_lang=target_job.source_lang,
                    target_lang=target_job.target_lang,
                    context_window=settings.context_window,
                    start_index=start_index,
                    quality_mode=_resolve_quality_mode(
                        settings, source_type="local", override=body.quality_mode
                    ),
                    batch_size=settings.high_quality_batch_size,
                    auto_glossary=settings.high_quality_auto_glossary,
                )

            jobs.resume_job(existing, resume_runner)
            return StreamingResponse(
                jobs.stream_events(existing, from_index=0),
                media_type="application/x-ndjson; charset=utf-8",
            )

    job = launch_media_path_job(
        jobs=jobs,
        translator=translator,
        transcriber=transcriber,
        settings=settings,
        media_path=media_path,
        source_lang=body.source_lang,
        target_lang=body.target_lang,
        quality_mode=body.quality_mode,
        origin="interactive",
    )
    return StreamingResponse(
        jobs.stream_events(job),
        media_type="application/x-ndjson; charset=utf-8",
    )


@router.post("/jobs/srt")
async def srt_translate_job_stream(
    request: Request,
    file: UploadFile = File(...),
    source_lang: str | None = Query(default=None),
    target_lang: str | None = Query(default=None),
    quality_mode: QualityMode | None = Query(default=None),
):
    """上傳 SRT / VTT 檔案，背景執行翻譯並以 NDJSON 串流回傳（支援重新整理續接）。"""
    settings = get_settings()
    translator = _get_translator(request)
    jobs = _get_jobs(request)
    src = source_lang or settings.source_lang
    tgt = target_lang or settings.target_lang
    resolved_quality = _resolve_quality_mode(
        settings, source_type="srt", override=quality_mode
    )

    entries = await _read_subtitle_file(file)
    filename = file.filename or "subtitles.srt"

    async def runner(job: TranslationJob) -> None:
        await _run_translation_into_job(
            job,
            entries,
            translator,
            jobs=jobs,
            source_lang=src,
            target_lang=tgt,
            context_window=settings.context_window,
            quality_mode=resolved_quality,
            batch_size=settings.high_quality_batch_size,
            auto_glossary=settings.high_quality_auto_glossary,
        )

    job = jobs.create_job(
        kind="srt",
        source_label=filename,
        runner=runner,
    )
    return StreamingResponse(
        jobs.stream_events(job),
        media_type="application/x-ndjson; charset=utf-8",
    )


@router.post("/translate_srt")
async def translate_srt_file(
    request: Request,
    file: UploadFile = File(...),
    source_lang: str | None = Query(default=None),
    target_lang: str | None = Query(default=None),
):
    settings = get_settings()
    translator = _get_translator(request)
    src = source_lang or settings.source_lang
    tgt = target_lang or settings.target_lang

    entries = await _read_subtitle_file(file)
    translations: list[str] = []
    for i, entry in enumerate(entries):
        prev_text, next_text = _neighbor_context(entries, i, settings.context_window)
        zh = await translator.safe_translate(
            entry.text,
            source_lang=src,
            target_lang=tgt,
            prev_text=prev_text,
            next_text=next_text,
        )
        translations.append(zh)

    return {
        "translated_srt": build_bilingual_srt(entries, translations),
        "count": len(entries),
        "backend": translator.backend_name,
        "model": translator.model_name,
    }


@router.post("/translate_srt_test")
async def translate_srt_test(
    request: Request,
    file: UploadFile = File(...),
    max_seconds: float = Query(default=10.0, gt=0),
    source_lang: str | None = Query(default=None),
    target_lang: str | None = Query(default=None),
):
    settings = get_settings()
    translator = _get_translator(request)
    src = source_lang or settings.source_lang
    tgt = target_lang or settings.target_lang

    entries = await _read_subtitle_file(file)
    limited = [e for e in entries if timestamp_to_seconds(e.start) <= max_seconds]

    translations: list[str] = []
    for i, entry in enumerate(limited):
        prev_text, next_text = _neighbor_context(limited, i, settings.context_window)
        zh = await translator.safe_translate(
            entry.text,
            source_lang=src,
            target_lang=tgt,
            prev_text=prev_text,
            next_text=next_text,
        )
        translations.append(zh)

    return {
        "translated_srt": build_bilingual_srt(limited, translations),
        "count": len(limited),
        "backend": translator.backend_name,
        "model": translator.model_name,
    }


@router.post("/translate_srt_stream")
async def translate_srt_stream(
    request: Request,
    file: UploadFile = File(...),
    source_lang: str | None = Query(default=None),
    target_lang: str | None = Query(default=None),
):
    settings = get_settings()
    translator = _get_translator(request)
    src = source_lang or settings.source_lang
    tgt = target_lang or settings.target_lang

    entries = await _read_subtitle_file(file)

    async def generate() -> AsyncIterator[str]:
        for i, entry in enumerate(entries):
            if await request.is_disconnected():
                break
            prev_text, next_text = _neighbor_context(
                entries, i, settings.context_window
            )
            zh = await translator.safe_translate(
                entry.text,
                source_lang=src,
                target_lang=tgt,
                prev_text=prev_text,
                next_text=next_text,
            )
            yield format_bilingual_block(i + 1, entry, zh)

    return StreamingResponse(generate(), media_type="text/plain; charset=utf-8")


def _serialize_extracted_entries(entries: list[SubtitleEntry]) -> list[dict[str, object]]:
    return [
        {
            "index": idx + 1,
            "start": entry.start,
            "end": entry.end,
            "text": entry.text,
        }
        for idx, entry in enumerate(entries)
    ]


@router.post("/extract/url")
async def extract_url_subtitles(request: Request, body: ExtractUrlRequest):
    """僅擷取或轉錄網址原文與時間軸（不呼叫翻譯器），供代理直翻路線使用。"""
    settings = get_settings()
    transcriber = _get_transcriber(request)
    src = body.source_lang or settings.source_lang
    url = body.url.strip()
    is_youtube = extract_youtube_id(url) is not None

    entries: list[SubtitleEntry] = []
    detected_lang = src
    asr_source = False
    title: str | None = None

    if is_youtube:
        try:
            title = await fetch_url_title(url)
        except Exception:
            title = None

        if not body.force_whisper:
            try:
                _, detected_lang, entries = await fetch_youtube_subtitles(
                    url, preferred_lang=src
                )
            except Exception as exc:
                if not body.fallback_whisper:
                    raise HTTPException(
                        status_code=422, detail=f"擷取字幕失敗：{exc}"
                    ) from exc

        if not entries:
            with tempfile.TemporaryDirectory(
                prefix="echosub_", ignore_cleanup_errors=True
            ) as tmpdir:
                try:
                    audio_path = await download_youtube_audio(url, Path(tmpdir))
                    detected_lang, entries = await transcriber.transcribe(
                        audio_path,
                        language=body.source_lang,
                    )
                    asr_source = True
                except Exception as exc:
                    raise HTTPException(
                        status_code=500, detail=f"語音轉錄失敗：{exc}"
                    ) from exc
    else:
        try:
            info = await extract_stream_info(url, preferred_lang=src)
        except Exception as exc:
            raise HTTPException(
                status_code=422, detail=f"解析影片網址失敗：{exc}"
            ) from exc

        raw_title = info.get("title")
        if raw_title and not str(raw_title).strip().startswith(("http://", "https://")):
            title = str(raw_title).strip()
        else:
            try:
                title = await fetch_url_title(url)
            except Exception:
                title = None

        headers = info.get("headers") or {}
        sub_url = info.get("subtitle_url")
        if sub_url and not body.force_whisper:
            try:
                async with httpx.AsyncClient(
                    follow_redirects=True, timeout=20.0
                ) as client:
                    sub_res = await client.get(sub_url, headers=headers)
                    if sub_res.is_success:
                        entries = parse_subtitles(sub_res.text)
                        detected_lang = info.get("subtitle_lang") or src
            except Exception:
                entries = []

        if not entries:
            if not body.fallback_whisper:
                raise HTTPException(status_code=422, detail="找不到可用字幕")
            with tempfile.TemporaryDirectory(
                prefix="echosub_", ignore_cleanup_errors=True
            ) as tmpdir:
                try:
                    audio_path = await download_youtube_audio(url, Path(tmpdir))
                    detected_lang, entries = await transcriber.transcribe(
                        audio_path,
                        language=body.source_lang,
                    )
                    asr_source = True
                except Exception as exc:
                    raise HTTPException(
                        status_code=500, detail=f"語音轉錄失敗：{exc}"
                    ) from exc

    if not entries:
        raise HTTPException(status_code=422, detail="未能取得任何字幕內容")

    return {
        "title": title or url,
        "source_lang": detected_lang,
        "is_asr": asr_source,
        "count": len(entries),
        "entries": _serialize_extracted_entries(entries),
    }


@router.post("/extract/media_path")
async def extract_media_path_subtitles(
    request: Request, body: ExtractMediaPathRequest
):
    """僅對本機影音檔執行 Whisper 轉錄與斷句（不呼叫翻譯器），供代理直翻路線使用。"""
    transcriber = _get_transcriber(request)
    media_path = Path(body.file_path).expanduser().resolve()
    if not media_path.is_file():
        raise HTTPException(status_code=404, detail=f"找不到本機檔案：{body.file_path}")

    try:
        detected_lang, entries = await transcriber.transcribe(
            media_path,
            language=body.source_lang,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"語音轉錄失敗：{exc}") from exc

    if not entries:
        raise HTTPException(status_code=422, detail="音檔中沒有辨識到語音內容")

    return {
        "title": media_path.stem,
        "source_lang": detected_lang,
        "is_asr": True,
        "count": len(entries),
        "entries": _serialize_extracted_entries(entries),
    }


@router.post("/extract/srt")
async def extract_srt_subtitles(
    file: UploadFile = File(...),
    source_lang: str | None = Query(default=None),
):
    """僅解析 SRT / VTT 原文與時間軸（不呼叫翻譯器），供代理直翻路線使用。"""
    settings = get_settings()
    entries = await _read_subtitle_file(file)
    return {
        "title": Path(file.filename or "subtitles").stem,
        "source_lang": source_lang or settings.source_lang,
        "is_asr": False,
        "count": len(entries),
        "entries": _serialize_extracted_entries(entries),
    }


@router.get("/ping")
async def ping():
    return {"message": "pong"}
