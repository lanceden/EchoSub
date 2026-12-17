from __future__ import annotations

import asyncio
from collections.abc import Callable
import html
import logging
import re
from pathlib import Path
import time
from urllib.parse import parse_qs, urlparse

from services.media_tools import ffmpeg_options
from services.srt import SubtitleEntry, parse_subtitles, seconds_to_timestamp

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


def normalize_lang_code(code: str) -> str:
    """把字幕軌的語言代碼（en-US、a.en、zh-Hans…）整理成翻譯器認得的代碼。"""
    parts = code.strip().lower().removeprefix("a.").split("-")
    if parts[0] != "zh":
        return parts[0]
    if parts[1:] and parts[1] in {"hans", "cn", "sg"}:
        return "zh-CN"
    if parts[1:] and parts[1] in {"hant", "tw", "hk", "mo"}:
        return "zh-TW"
    return "zh"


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


def _fetch_transcript_sync(
    video_id: str, languages: list[str]
) -> tuple[str, list[SubtitleEntry]]:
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

    return normalize_lang_code(fetched.language_code), _merge_raw_snippets(raw)


def _fetch_ytdlp_subtitles_sync(
    url: str, languages: list[str]
) -> tuple[str, list[SubtitleEntry]]:
    """當 youtube-transcript-api 失敗時，改用 yt-dlp 補抓 YouTube 原生／自動字幕。"""
    import httpx
    import yt_dlp

    ydl_opts = {
        **ffmpeg_options(),
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "skip_download": True,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)

    if not isinstance(info, dict):
        return "", []

    def _pick_track(
        source: dict, preferred_exts: tuple[str, ...]
    ) -> tuple[str, str, str] | None:
        # 優先依語言候選順序尋找；找不到再退而求其次取第一條可用軌道
        candidate_keys = [k for k in languages if k in source]
        for k in source:
            if k not in candidate_keys:
                candidate_keys.append(k)
        for lang in candidate_keys:
            tracks = source.get(lang) or []
            for ext in preferred_exts:
                for track in tracks:
                    if track.get("ext") == ext and track.get("url"):
                        return lang, ext, str(track["url"])
        return None

    manual_subs = info.get("subtitles") or {}
    auto_subs = info.get("automatic_captions") or {}

    picked = _pick_track(manual_subs, ("vtt", "srt", "json3"))
    is_auto = False
    if picked is None:
        picked = _pick_track(auto_subs, ("json3", "vtt", "srt"))
        is_auto = True

    if picked is None:
        return "", []

    lang, ext, sub_url = picked
    lang = normalize_lang_code(lang)
    headers = info.get("http_headers") or {}
    resp = httpx.get(sub_url, headers=headers, follow_redirects=True, timeout=20.0)
    resp.raise_for_status()

    if ext == "json3":
        data = resp.json()
        raw: list[dict] = []
        for ev in data.get("events") or []:
            segs = ev.get("segs") or []
            text = "".join(str(s.get("utf8", "")) for s in segs).replace("\n", " ").strip()
            if not text:
                continue
            start_ms = float(ev.get("tStartMs") or 0.0)
            dur_ms = float(ev.get("dDurationMs") or 0.0)
            raw.append(
                {
                    "text": text,
                    "start": start_ms / 1000.0,
                    "duration": dur_ms / 1000.0,
                }
            )
        return lang, _merge_raw_snippets(raw)

    entries = parse_subtitles(resp.text)
    if is_auto and entries:
        # 自動字幕 VTT 可能含重疊滾動行，轉成 snippets 統一去重與整理
        from services.srt import timestamp_to_seconds

        raw_vtt: list[dict] = []
        seen_texts: set[tuple[int, str]] = set()
        for e in entries:
            s_sec = timestamp_to_seconds(e.start)
            e_sec = timestamp_to_seconds(e.end)
            key = (int(round(s_sec * 10)), e.text)
            if key in seen_texts:
                continue
            seen_texts.add(key)
            raw_vtt.append(
                {
                    "text": e.text,
                    "start": s_sec,
                    "duration": max(0.1, e_sec - s_sec),
                }
            )
        return lang, _merge_raw_snippets(raw_vtt)

    return lang, entries


async def fetch_youtube_subtitles(
    url: str, *, preferred_lang: str = "en"
) -> tuple[str, str, list[SubtitleEntry]]:
    """回傳 (影片 ID, 實際抓到的字幕語言, 字幕)。"""
    video_id = extract_youtube_id(url)
    if not video_id:
        raise ValueError("無法解析 YouTube 影片網址")

    lang_candidates = [preferred_lang]
    if preferred_lang != "en":
        lang_candidates.append("en")
    if preferred_lang == "en":
        lang_candidates.extend(["en-US", "en-GB"])

    try:
        lang, entries = await asyncio.to_thread(
            _fetch_transcript_sync, video_id, lang_candidates
        )
        if entries:
            return video_id, lang, entries
    except Exception as primary_exc:
        logger.info(
            "youtube-transcript-api 擷取失敗 (%s)，改用 yt-dlp 補抓原生字幕",
            primary_exc,
        )
        try:
            lang, entries = await asyncio.to_thread(
                _fetch_ytdlp_subtitles_sync, url, lang_candidates
            )
            if entries:
                return video_id, lang, entries
        except Exception as fallback_exc:
            logger.info("yt-dlp 補抓字幕失敗: %s", fallback_exc)
        raise primary_exc

    raise ValueError("此影片沒有可用的 YouTube 字幕")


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
        **ffmpeg_options(),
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
    subtitle_lang = None
    sub_sources = [info.get("subtitles") or {}, info.get("automatic_captions") or {}]
    lang_order = [preferred_lang] + (["en"] if preferred_lang != "en" else [])
    for source in sub_sources:
        for lang in lang_order:
            tracks = source.get(lang) or []
            for track in tracks:
                if track.get("ext") in {"vtt", "srt"} and track.get("url"):
                    subtitle_url = track["url"]
                    subtitle_lang = normalize_lang_code(lang)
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
        "subtitle_lang": subtitle_lang,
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
        **ffmpeg_options(),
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
        **ffmpeg_options(),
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


_OG_TITLE_PATTERNS = (
    re.compile(
        r"""<meta\b[^>]*\b(?:property|name)\s*=\s*["'](?:og:title|twitter:title|title)["'][^>]*\bcontent\s*=\s*["']([^"']+)["']""",
        re.IGNORECASE,
    ),
    re.compile(
        r"""<meta\b[^>]*\bcontent\s*=\s*["']([^"']+)["'][^>]*\b(?:property|name)\s*=\s*["'](?:og:title|twitter:title|title)["']""",
        re.IGNORECASE,
    ),
)
_HTML_TITLE_RE = re.compile(r"<title\b[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_GENERIC_TITLES = {
    "youtube",
    "ok.ru",
    "odnoklassniki",
    "just a moment...",
    "attention required! | cloudflare",
    "access denied",
    "403 forbidden",
    "404 not found",
}
_DEFAULT_TITLE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-TW,zh;q=0.9,en-US;q=0.8,en;q=0.7",
}


def _clean_page_title(raw: str | None, url: str = "") -> str | None:
    if not raw:
        return None
    title = html.unescape(str(raw))
    title = re.sub(r"\s+", " ", title).strip()
    if title.endswith(" - YouTube"):
        title = title[: -len(" - YouTube")].strip()
    if not title or title == url.strip() or title.startswith(("http://", "https://")):
        return None
    if title.lower() in _GENERIC_TITLES:
        return None
    return title


def _extract_html_title(html_text: str, url: str = "") -> str | None:
    for pattern in _OG_TITLE_PATTERNS:
        m = pattern.search(html_text)
        if m:
            cleaned = _clean_page_title(m.group(1), url)
            if cleaned:
                return cleaned
    m = _HTML_TITLE_RE.search(html_text)
    if m:
        return _clean_page_title(m.group(1), url)
    return None


def _extract_ytdlp_title_sync(url: str) -> str | None:
    import yt_dlp

    ydl_opts = {
        **ffmpeg_options(),
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "skip_download": True,
        "extract_flat": "in_playlist",
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)
    if isinstance(info, dict):
        return _clean_page_title(info.get("title"), url)
    return None


async def fetch_url_title(url: str, *, allow_ytdlp: bool = False) -> str | None:
    """嘗試取得線上影片網址的頁面標題（YouTube oEmbed -> HTML title/og:title -> 可選 yt-dlp）。"""
    import httpx

    target = url.strip()
    if not target.startswith(("http://", "https://")):
        return None

    # 1) YouTube 優先走官方 oEmbed（免 API key、極快且不受地區或語系干擾）
    if extract_youtube_id(target):
        try:
            async with httpx.AsyncClient(follow_redirects=True, timeout=6.0) as client:
                resp = await client.get(
                    "https://www.youtube.com/oembed",
                    params={"url": target, "format": "json"},
                )
                if resp.is_success:
                    data = resp.json()
                    title = _clean_page_title(data.get("title"), target)
                    if title:
                        return title
        except Exception:
            logger.debug("YouTube oEmbed 取得標題失敗: %s", target, exc_info=True)

    # 2) 輕量抓網頁前 128KB HTML 解析 og:title / <title>
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=8.0) as client:
            async with client.stream(
                "GET", target, headers=_DEFAULT_TITLE_HEADERS
            ) as resp:
                content_type = (resp.headers.get("content-type") or "").lower()
                if resp.is_success and (not content_type or "html" in content_type):
                    chunks: list[bytes] = []
                    total_bytes = 0
                    async for chunk in resp.aiter_bytes(16 * 1024):
                        chunks.append(chunk)
                        total_bytes += len(chunk)
                        if total_bytes >= 128 * 1024:
                            break
                    raw_bytes = b"".join(chunks)
                    encoding = resp.encoding or "utf-8"
                    html_text = raw_bytes.decode(encoding, errors="replace")
                    title = _extract_html_title(html_text, target)
                    if title:
                        return title
    except Exception:
        logger.debug("抓取網頁 HTML 標題失敗: %s", target, exc_info=True)

    # 3) 必要時才回退 yt-dlp 擷取 metadata
    if allow_ytdlp:
        try:
            return await asyncio.to_thread(_extract_ytdlp_title_sync, target)
        except Exception:
            logger.debug("yt-dlp 取得標題失敗: %s", target, exc_info=True)

    return None


def _extract_playlist_entries_sync(url: str) -> list[dict]:
    import yt_dlp

    ydl_opts = {
        **ffmpeg_options(),
        "quiet": True,
        "no_warnings": True,
        "noplaylist": False,
        "skip_download": True,
        "extract_flat": True,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)

    if not isinstance(info, dict):
        return []

    raw_entries = info.get("entries")
    if not raw_entries:
        video_url = info.get("webpage_url") or url
        title = _clean_page_title(info.get("title"), video_url) or video_url
        return [{"url": video_url, "title": title}]

    results: list[dict] = []
    for entry in raw_entries:
        if not isinstance(entry, dict):
            continue
        entry_url = entry.get("url") or entry.get("webpage_url")
        entry_id = entry.get("id")
        if not entry_url and entry_id:
            entry_url = f"https://www.youtube.com/watch?v={entry_id}"
        elif entry_url and not str(entry_url).startswith(("http://", "https://")) and entry_id:
            entry_url = f"https://www.youtube.com/watch?v={entry_id}"
        if not entry_url:
            continue
        title = _clean_page_title(entry.get("title"), str(entry_url)) or str(entry_url)
        results.append({"url": str(entry_url), "title": title})
    return results


async def extract_playlist_entries(url: str) -> list[dict]:
    """展開 YouTube 播放清單或單支影片網址為 [{url, title}]。"""
    return await asyncio.to_thread(_extract_playlist_entries_sync, url.strip())
