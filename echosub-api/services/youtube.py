from __future__ import annotations

import asyncio
from collections.abc import Callable
import logging
import re
from pathlib import Path
import time
from urllib.parse import parse_qs, urlparse

from services.srt import SubtitleEntry, seconds_to_timestamp

logger = logging.getLogger(__name__)

_YOUTUBE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_SENTENCE_END_RE = re.compile(r"[.!?。！？]$")


def extract_youtube_id(url: str) -> str | None:
    """從常見 YouTube 網址格式萃取出 11 碼影片 ID。"""
    candidate = url.strip()
    if _YOUTUBE_ID_RE.match(candidate):
        return candidate

    parsed = urlparse(candidate)
    host = parsed.netloc.lower().removeprefix("www.").removeprefix("m.")

    if host == "youtu.be":
        vid = parsed.path.lstrip("/").split("/")[0]
        return vid if _YOUTUBE_ID_RE.match(vid) else None

    if host in {"youtube.com", "youtube-nocookie.com"}:
        if parsed.path == "/watch":
            vid = parse_qs(parsed.query).get("v", [None])[0]
            return vid if vid and _YOUTUBE_ID_RE.match(vid) else None
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) >= 2 and parts[0] in {"embed", "shorts", "live", "v"}:
            vid = parts[1]
            return vid if _YOUTUBE_ID_RE.match(vid) else None

    return None


def _merge_raw_snippets(
    snippets: list[dict],
    *,
    max_chars: int = 110,
    max_duration: float = 6.5,
) -> list[SubtitleEntry]:
    """將 YouTube 零碎的自動字幕合併成自然完整的句子片段，並修正滾動字幕時間重疊。"""
    normalized: list[tuple[float, float, str]] = []
    for item in snippets:
        text = str(item.get("text", "")).replace("\n", " ").strip()
        if not text:
            continue
        start = max(0.0, float(item.get("start", 0.0)))
        duration = max(0.0, float(item.get("duration", 0.0)))
        end = start + max(duration, 0.4)
        normalized.append((start, end, text))

    # YouTube 自動字幕的 duration 往往包含下一行滾動停留時間，先將每段 end 截斷在下一段 start 之前
    clamped: list[tuple[float, float, str]] = []
    for idx, (start, end, text) in enumerate(normalized):
        if idx + 1 < len(normalized):
            next_start = normalized[idx + 1][0]
            if next_start > start and end > next_start:
                end = next_start
        clamped.append((start, max(end, start + 0.1), text))

    merged_raw: list[tuple[float, float, str]] = []
    buf_texts: list[str] = []
    buf_start: float | None = None
    buf_end: float = 0.0

    def flush() -> None:
        nonlocal buf_texts, buf_start, buf_end
        if not buf_texts or buf_start is None:
            return
        merged = re.sub(r"\s+", " ", " ".join(buf_texts)).strip()
        if merged:
            merged_raw.append((buf_start, max(buf_end, buf_start + 0.2), merged))
        buf_texts = []
        buf_start = None
        buf_end = 0.0

    for start, end, text in clamped:
        if buf_start is None:
            buf_start = start

        projected_len = len(" ".join([*buf_texts, text]))
        projected_dur = end - buf_start
        gap = start - buf_end if buf_texts else 0.0

        if buf_texts and (
            gap > 1.2 or projected_len > max_chars or projected_dur > max_duration
        ):
            flush()
            buf_start = start

        buf_texts.append(text)
        buf_end = end

        if _SENTENCE_END_RE.search(text) and len(" ".join(buf_texts)) >= 28:
            flush()

    flush()

    # 最後再確認合併後的時間軸絕不重疊
    entries: list[SubtitleEntry] = []
    for idx, (start, end, text) in enumerate(merged_raw):
        if idx + 1 < len(merged_raw):
            next_start = merged_raw[idx + 1][0]
            if next_start > start and end > next_start:
                end = next_start
        entries.append(
            SubtitleEntry(
                index=idx + 1,
                start=seconds_to_timestamp(start),
                end=seconds_to_timestamp(max(end, start + 0.1)),
                text=text,
            )
        )
    return entries


def _fetch_transcript_sync(video_id: str, languages: list[str]) -> list[SubtitleEntry]:
    from youtube_transcript_api import YouTubeTranscriptApi

    api = YouTubeTranscriptApi()
    try:
        fetched = api.fetch(video_id, languages=languages)
        raw = [
            {
                "text": s.text,
                "start": s.start,
                "duration": s.duration,
            }
            for s in fetched
        ]
    except Exception:
        # 找不到指定語言時，嘗試抓取第一條可用字幕
        transcript_list = api.list(video_id)
        first = next(iter(transcript_list), None)
        if first is None:
            raise ValueError("此影片沒有可用的 YouTube 字幕")
        fetched = first.fetch()
        raw = [
            {
                "text": s.text,
                "start": s.start,
                "duration": s.duration,
            }
            for s in fetched
        ]

    return _merge_raw_snippets(raw)


async def fetch_youtube_subtitles(
    url: str, *, preferred_lang: str = "en"
) -> tuple[str, list[SubtitleEntry]]:
    video_id = extract_youtube_id(url)
    if not video_id:
        raise ValueError("無法解析 YouTube 影片網址")

    lang_candidates = [preferred_lang]
    if preferred_lang != "en":
        lang_candidates.append("en")
    if preferred_lang == "en":
        lang_candidates.extend(["en-US", "en-GB"])

    entries = await asyncio.to_thread(
        _fetch_transcript_sync, video_id, lang_candidates
    )
    return video_id, entries


_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def _clean_ansi(val: str | None) -> str:
    return _ANSI_RE.sub("", val or "").strip()


def _make_progress_hook(
    on_progress: Callable[[str], None] | None, label: str
) -> list[Callable[[dict], None]]:
    if on_progress is None:
        return []
    last_emit = 0.0

    def _hook(d: dict) -> None:
        nonlocal last_emit
        status = d.get("status")
        if status == "downloading":
            now = time.monotonic()
            if now - last_emit < 1.0:
                return
            last_emit = now
            pct = _clean_ansi(d.get("_percent_str"))
            speed = _clean_ansi(d.get("_speed_str"))
            eta = _clean_ansi(d.get("_eta_str"))
            parts = [p for p in (pct, speed, f"剩餘 {eta}" if eta else "") if p]
            detail = " · ".join(parts)
            on_progress(f"{label} {detail}".strip())
        elif status == "finished":
            on_progress(f"{label}完成，整理檔案中...")

    return [_hook]


def _extract_stream_info_sync(url: str, preferred_lang: str) -> dict:
    """只解析線上影片串流網址與可用字幕連結，不下載影片到硬碟。"""
    import yt_dlp

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "skip_download": True,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)

    formats = info.get("formats") or []
    # 優先挑瀏覽器可直接播的 progressive mp4（同時含影音）
    progressive_mp4 = [
        f
        for f in formats
        if f.get("url")
        and f.get("vcodec") not in (None, "none")
        and f.get("acodec") not in (None, "none")
        and f.get("ext") == "mp4"
        and "m3u8" not in (f.get("protocol") or "")
    ]
    chosen = None
    if progressive_mp4:
        progressive_mp4.sort(key=lambda f: (f.get("height") or 0, f.get("tbr") or 0))
        chosen = progressive_mp4[-1]
    else:
        # 退而求其次找 HLS (.m3u8) 或任意可用串流
        hls_formats = [
            f
            for f in formats
            if f.get("url")
            and ("m3u8" in (f.get("protocol") or "") or ".m3u8" in f.get("url", ""))
            and f.get("vcodec") not in (None, "none")
        ]
        if hls_formats:
            hls_formats.sort(key=lambda f: (f.get("height") or 0, f.get("tbr") or 0))
            chosen = hls_formats[-1]
        elif info.get("url"):
            chosen = info

    stream_url = chosen.get("url") if chosen else None
    protocol = (chosen.get("protocol") or "") if chosen else ""
    is_hls = bool(
        stream_url and ("m3u8" in protocol or ".m3u8" in stream_url.lower())
    )
    headers = (chosen.get("http_headers") if chosen else None) or info.get(
        "http_headers"
    ) or {}

    # 檢查網站本身是否有現成字幕
    subtitle_url = None
    sub_sources = [info.get("subtitles") or {}, info.get("automatic_captions") or {}]
    lang_order = [preferred_lang] + (["en"] if preferred_lang != "en" else [])
    for source in sub_sources:
        for lang in lang_order:
            tracks = source.get(lang) or []
            for track in tracks:
                if track.get("ext") in {"vtt", "srt"} and track.get("url"):
                    subtitle_url = track["url"]
                    break
            if subtitle_url:
                break
        if subtitle_url:
            break

    return {
        "title": info.get("title") or url,
        "stream_url": stream_url,
        "is_hls": is_hls,
        "headers": headers,
        "subtitle_url": subtitle_url,
    }


async def extract_stream_info(url: str, *, preferred_lang: str = "en") -> dict:
    return await asyncio.to_thread(_extract_stream_info_sync, url, preferred_lang)


def _download_audio_sync(
    url: str,
    output_dir: Path,
    on_progress: Callable[[str], None] | None = None,
) -> Path:
    import yt_dlp

    output_template = str(output_dir / "%(id)s.%(ext)s")
    ydl_opts = {
        "format": "bestaudio/best",
        "outtmpl": output_template,
        "concurrent_fragment_downloads": 8,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": True,
        "progress_hooks": _make_progress_hook(on_progress, "下載音訊中"),
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
        filename = ydl.prepare_filename(info)
        return Path(filename)


async def download_youtube_audio(
    url: str,
    output_dir: Path,
    *,
    on_progress: Callable[[str], None] | None = None,
) -> Path:
    return await asyncio.to_thread(_download_audio_sync, url, output_dir, on_progress)


def _download_media_sync(
    url: str,
    output_dir: Path,
    stem: str,
    preferred_lang: str,
    on_progress: Callable[[str], None] | None = None,
) -> tuple[Path, Path | None]:
    import yt_dlp

    output_dir.mkdir(parents=True, exist_ok=True)
    output_template = str(output_dir / f"{stem}.%(ext)s")
    sub_langs = [preferred_lang]
    if preferred_lang != "en":
        sub_langs.append("en")

    ydl_opts = {
        "format": "best[ext=mp4]/bestvideo[ext=mp4]+bestaudio[ext=m4a]/best",
        "merge_output_format": "mp4",
        "outtmpl": output_template,
        "concurrent_fragment_downloads": 8,
        "writesubtitles": True,
        "writeautomaticsub": True,
        "subtitleslangs": sub_langs,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": True,
        "progress_hooks": _make_progress_hook(on_progress, "下載影片中"),
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
        requested = info.get("requested_downloads") or []
        if requested and requested[0].get("filepath"):
            media_path = Path(requested[0]["filepath"])
        else:
            media_path = Path(ydl.prepare_filename(info))
            if not media_path.exists():
                mp4_candidate = output_dir / f"{stem}.mp4"
                if mp4_candidate.exists():
                    media_path = mp4_candidate

    subtitle_path = next(
        (
            p
            for p in output_dir.glob(f"{stem}.*")
            if p.suffix.lower() in {".srt", ".vtt"}
        ),
        None,
    )
    return media_path, subtitle_path


async def download_media_from_url(
    url: str,
    output_dir: Path,
    *,
    stem: str,
    preferred_lang: str = "en",
    on_progress: Callable[[str], None] | None = None,
) -> tuple[Path, Path | None]:
    """用 yt-dlp 下載通用網站影片（如 ok.ru / Bilibili / Vimeo / X）與可用字幕。"""
    return await asyncio.to_thread(
        _download_media_sync, url, output_dir, stem, preferred_lang, on_progress
    )
