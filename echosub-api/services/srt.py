from dataclasses import dataclass
import re


@dataclass(slots=True)
class SubtitleEntry:
    index: int
    start: str
    end: str
    text: str


_TIME_PATTERN = re.compile(
    r"^\s*(?P<start>(?:\d{1,2}:)?\d{2}:\d{2}[.,]\d{3})\s*-->\s*(?P<end>(?:\d{1,2}:)?\d{2}:\d{2}[.,]\d{3})"
)
_HTML_TAG_PATTERN = re.compile(r"<[^>]+>")


def _normalize_timestamp(ts: str) -> str:
    ts = ts.strip().replace(".", ",")
    if ts.count(":") == 1:
        ts = f"00:{ts}"
    parts = ts.split(":")
    parts[0] = parts[0].zfill(2)
    return ":".join(parts)


def timestamp_to_seconds(ts: str) -> float:
    normalized = _normalize_timestamp(ts)
    hms, ms = normalized.split(",")
    hours, minutes, seconds = (int(p) for p in hms.split(":"))
    return hours * 3600 + minutes * 60 + seconds + int(ms) / 1000.0


def seconds_to_timestamp(total_seconds: float) -> str:
    clamped = max(0.0, total_seconds)
    total_ms = int(round(clamped * 1000))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    seconds, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{ms:03d}"


def parse_subtitles(content: str) -> list[SubtitleEntry]:
    """解析 SRT 或 WebVTT 字幕內容，統一回傳標準化的時間軸與純文字。"""
    cleaned = content.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not cleaned:
        return []

    blocks = re.split(r"\n{2,}", cleaned)
    entries: list[SubtitleEntry] = []

    for block in blocks:
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if not lines:
            continue

        # 跳過 WebVTT 檔頭與註解區塊
        if lines[0].startswith(("WEBVTT", "NOTE", "STYLE", "REGION")):
            continue

        time_line_idx = next(
            (idx for idx, line in enumerate(lines) if "-->" in line),
            None,
        )
        if time_line_idx is None:
            continue

        match = _TIME_PATTERN.match(lines[time_line_idx])
        if not match:
            continue

        text_lines = lines[time_line_idx + 1 :]
        raw_text = " ".join(text_lines)
        text = _HTML_TAG_PATTERN.sub("", raw_text).strip()
        if not text:
            continue

        entries.append(
            SubtitleEntry(
                index=len(entries) + 1,
                start=_normalize_timestamp(match.group("start")),
                end=_normalize_timestamp(match.group("end")),
                text=text,
            )
        )

    return entries


def format_bilingual_block(index: int, entry: SubtitleEntry, translated: str) -> str:
    return f"{index}\n{entry.start} --> {entry.end}\n{translated}\n{entry.text}\n\n"


def build_bilingual_srt(entries: list[SubtitleEntry], translations: list[str]) -> str:
    blocks = [
        format_bilingual_block(i, entry, zh)
        for i, (entry, zh) in enumerate(zip(entries, translations), start=1)
    ]
    return "".join(blocks).strip()
