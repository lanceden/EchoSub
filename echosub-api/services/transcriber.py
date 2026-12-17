from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterator
import logging
from pathlib import Path
import re
from types import SimpleNamespace
from typing import Any

import numpy as np

from config import Settings
from services.capabilities import whisper_gpu_available
from services.srt import SubtitleEntry, seconds_to_timestamp

logger = logging.getLogger(__name__)


def _decode_audio_16k(audio_path: Path, sample_rate: int = 16000) -> np.ndarray:
    """使用 PyAV 將音訊／影片解碼為 16kHz mono float32 numpy array。

    繞過 faster-whisper 舊版 decode_audio 傳入 metadata_errors 在 PyAV 19+ 報錯的問題。
    """
    import av

    resampler = av.AudioResampler(format="fltp", layout="mono", rate=sample_rate)
    chunks: list[np.ndarray] = []

    with av.open(str(audio_path), mode="r") as container:
        audio_streams = [s for s in container.streams if s.type == "audio"]
        if not audio_streams:
            raise ValueError("檔案中找不到音訊軌")
        stream = audio_streams[0]

        for frame in container.decode(stream):
            for resampled in resampler.resample(frame):
                arr = resampled.to_ndarray()
                if arr.ndim > 1:
                    arr = arr.reshape(-1)
                chunks.append(arr.astype(np.float32, copy=False))

        for resampled in resampler.resample(None):
            arr = resampled.to_ndarray()
            if arr.ndim > 1:
                arr = arr.reshape(-1)
            chunks.append(arr.astype(np.float32, copy=False))

    if not chunks:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(chunks)


_WHITESPACE_RE = re.compile(r"\s+")
_SENTENCE_END_CHARS = (".", "!", "?", "…", "。", "！", "？")

_COMMA_CHARS = (",", "，", "、")
_CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\uf900-\ufaff]")
# 詞與詞之間不加空格的文字（韓文有空格，不在此列）
_NO_SPACE_RE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff]")
# 以空格分詞的文字（拉丁、希臘、西里爾、韓文與數字）
_SPACED_SCRIPT_RE = re.compile(r"[0-9A-Za-z\u00c0-\u052f\uac00-\ud7af]")

# 單條字幕上限（中日韓文只套秒數與字元數）
MAX_CUE_SECONDS = 6.0
MAX_CUE_CHARS = 56
MAX_CUE_CHARS_CJK = 28
MAX_CUE_WORDS = 14
PAUSE_SPLIT_SECONDS = 0.3

# 規則整理
MIN_CUE_SECONDS = 0.7
DUPLICATE_GAP_SECONDS = 1.0
FRAGMENT_GAP_SECONDS = 0.3

# VAD 補辨識：配樂蓋過的喊叫常被 VAD 當成非語音整段丟掉
SAMPLE_RATE = 16000
RESCUE_MIN_GAP_SECONDS = 20.0
RESCUE_PADDING_SECONDS = 0.5
# 缺口內最大聲的一秒仍低於此音量（dBFS）視為靜音
RESCUE_SILENCE_DBFS = -45.0
RESCUE_MIN_LOGPROB = -1.0
RESCUE_MAX_COMPRESSION_RATIO = 2.4
# 關掉 VAD 後，Whisper 在沒人講話處常憑空生成的套話（只比對整段，已去掉空白與標點）
_HALLUCINATION_PHRASES = frozenset(
    {
        "bye",
        "hahaha",
        "idontknow",
        "oh",
        "ohmygod",
        "thankyou",
        "thankyouforwatching",
        "thanksforwatching",
        "you",
        "ご視聴ありがとうございました",
        "謝謝觀看",
        "谢谢观看",
    }
)

# (已辨識到的秒數, 音訊總秒數)
ProgressCallback = Callable[[float, float], None]


def _group_text(group: list[Any]) -> str:
    return _WHITESPACE_RE.sub(" ", "".join(str(w.word) for w in group)).strip()


def _starts_with_lowercase_letter(text: str) -> bool:
    for ch in text:
        if ch.isalpha():
            return ch.islower()
    return False


def _is_orphan_lead_fragment(prev_text: str, next_text: str) -> bool:
    """判斷前組是否為 Whisper 標錯時間的孤詞碎片（如 `Do` + 25s 靜音 + `you think...`）。"""
    if not prev_text or not next_text:
        return False
    if prev_text.endswith(_SENTENCE_END_CHARS):
        return False
    if len(prev_text.split()) > 2:
        return False
    return _starts_with_lowercase_letter(next_text)


def _is_cjk(text: str) -> bool:
    return _CJK_RE.search(text) is not None


def _fits_limits(text: str, duration: float, word_count: int) -> bool:
    if duration > MAX_CUE_SECONDS + 1e-6:
        return False
    if _is_cjk(text):
        return len(text) <= MAX_CUE_CHARS_CJK
    return len(text) <= MAX_CUE_CHARS and word_count <= MAX_CUE_WORDS


def _glue_subwords(words: list[Any]) -> list[Any]:
    """Whisper 會把 three-day 拆成 " three"、"-day"；沒有前導空格的詞併回前一個詞，避免從中切開。
    中日文、泰文等詞本來就不帶空格，維持原樣。"""
    glued: list[Any] = []
    for w in words:
        text = str(w.word)
        joined = f"{glued[-1].word}{text}" if glued else text
        if (
            glued
            and not text[:1].isspace()
            and _SPACED_SCRIPT_RE.search(joined)
            and not _NO_SPACE_RE.search(joined)
        ):
            prev = glued[-1]
            glued[-1] = SimpleNamespace(word=f"{prev.word}{text}", start=prev.start, end=w.end)
        else:
            glued.append(w)
    return glued


def _split_words(words: list[Any]) -> list[list[Any]]:
    """把超過上限的詞清單切開，依序優先在句尾標點、最長停頓、逗號處，最後才硬切。"""
    parts: list[list[Any]] = []
    rest = _glue_subwords(words)
    while rest:
        start = float(rest[0].start)
        candidates = [
            k
            for k in range(1, len(rest) + 1)
            if _fits_limits(_group_text(rest[:k]), float(rest[k - 1].end) - start, k)
        ]
        if len(rest) in candidates:
            parts.append(rest)
            break
        size = _choose_split(rest, candidates)
        parts.append(rest[:size])
        rest = rest[size:]
    return parts


def _choose_split(words: list[Any], candidates: list[int]) -> int:
    """回傳前段的詞數；candidates 是前段仍在上限內的詞數。"""
    if not candidates:
        return 1

    def last_word_ends_with(k: int, chars: tuple[str, ...]) -> bool:
        return str(words[k - 1].word).strip().endswith(chars)

    def pause_after(k: int) -> float:
        return float(words[k].start) - float(words[k - 1].end)

    sentence_ends = [k for k in candidates if last_word_ends_with(k, _SENTENCE_END_CHARS)]
    if sentence_ends:
        return sentence_ends[-1]
    pauses = [k for k in candidates if pause_after(k) >= PAUSE_SPLIT_SECONDS - 1e-6]
    if pauses:
        return max(pauses, key=pause_after)
    commas = [k for k in candidates if last_word_ends_with(k, _COMMA_CHARS)]
    if commas:
        return commas[-1]
    return candidates[-1]


def _merge_orphan_groups(groups: list[list[Any]]) -> list[list[Any]]:
    """將 Whisper 錯標在長靜音前的孤詞併回後續主句（保留詞級資訊供後續斷句）。"""
    merged: list[list[Any]] = []
    for i, group in enumerate(groups):
        if i + 1 < len(groups) and _is_orphan_lead_fragment(
            _group_text(group), _group_text(groups[i + 1])
        ):
            next_start = float(groups[i + 1][0].start)
            floor = float(merged[-1][-1].end) if merged else 0.0
            # 改採主句真實起點（略往前預留 0.15s 給併入的前導詞），丟棄飄移的舊時間戳
            start = max(floor, next_start - 0.15)
            end = max(start, next_start)
            moved = [SimpleNamespace(word=w.word, start=start, end=end) for w in group]
            groups[i + 1] = moved + groups[i + 1]
            continue
        merged.append(group)
    return merged


def _merge_duplicates(
    cues: list[tuple[float, float, str]],
) -> list[tuple[float, float, str]]:
    """併掉相鄰的相同原文（忽略大小寫與標點），例如連喊好幾次的同一句。"""
    out: list[tuple[float, float, str]] = []
    previous_key = ""
    for start, end, text in cues:
        key = "".join(ch for ch in text.casefold() if ch.isalnum())
        if out and key and key == previous_key:
            last_start, last_end, last_text = out[-1]
            union_end = max(last_end, end)
            if (
                start - last_end < DUPLICATE_GAP_SECONDS
                and union_end - last_start <= MAX_CUE_SECONDS + 1e-6
            ):
                out[-1] = (last_start, union_end, last_text)
                continue
        out.append((start, end, text))
        previous_key = key
    return out


def _join_cues(left: str, right: str) -> str:
    return f"{left}{right}" if _NO_SPACE_RE.search(left + right) else f"{left} {right}"


def _tidy_cues(cues: list[tuple[float, float, str]]) -> list[tuple[float, float, str]]:
    """併掉連續重複、延長過短字幕，仍過短的碎片併入鄰居。起點一律不提前。"""
    cues = _merge_duplicates(cues)

    # [起點, 延長後終點, 原始終點, 文字]
    items: list[list[Any]] = []
    for i, (start, end, text) in enumerate(cues):
        limit = start + MIN_CUE_SECONDS
        if i + 1 < len(cues):
            limit = min(limit, cues[i + 1][0])
        items.append([start, max(end, limit), end, text])

    def joined(left: list[Any], right: list[Any]) -> list[Any] | None:
        if right[0] - left[2] >= FRAGMENT_GAP_SECONDS - 1e-6:
            return None
        start = min(left[0], right[0])
        end = max(left[1], right[1])
        text = _join_cues(left[3], right[3])
        if not _fits_limits(text, end - start, len(text.split())):
            return None
        return [start, end, max(left[2], right[2]), text]

    i = 0
    while i < len(items):
        start, end = items[i][0], items[i][1]
        if end - start >= MIN_CUE_SECONDS - 1e-6:
            i += 1
            continue
        back = joined(items[i - 1], items[i]) if i > 0 else None
        forward = joined(items[i], items[i + 1]) if i + 1 < len(items) else None
        if back and forward:
            # 前一句還沒講完時，碎片是在接續它；否則併入間隔較小的一條
            unfinished = not items[i - 1][3].endswith(_SENTENCE_END_CHARS)
            gap_back = start - items[i - 1][2]
            gap_forward = items[i + 1][0] - items[i][2]
            if unfinished or gap_back <= gap_forward:
                forward = None
            else:
                back = None
        if back:
            items[i - 1 : i + 1] = [back]
        elif forward:
            items[i : i + 2] = [forward]
        else:
            i += 1
    return [(item[0], item[1], item[3]) for item in items]


def _report_segment_progress(
    segments: Any, duration: float, on_progress: ProgressCallback
) -> Iterator[Any]:
    """逐段透傳 faster-whisper 的 segments，並回報已辨識到的音訊位置。"""
    if duration <= 0:
        yield from segments
        return
    for seg in segments:
        yield seg
        try:
            on_progress(min(float(getattr(seg, "end", 0.0)), duration), duration)
        except Exception:
            logger.debug("辨識進度回報失敗", exc_info=True)


def _find_gaps(segments: list[Any], duration: float) -> list[tuple[float, float]]:
    """找出長時間沒有任何詞的區間。

    必須看詞級時間：VAD 會把缺口兩側接成同一段，segment 的起訖會橫跨缺口。
    """
    spans = sorted(
        (float(item.start), float(item.end))
        for seg in segments
        for item in (getattr(seg, "words", None) or [seg])
    )
    gaps: list[tuple[float, float]] = []
    covered = 0.0
    for start, end in [*spans, (duration, duration)]:
        if start - covered > RESCUE_MIN_GAP_SECONDS:
            gaps.append((covered, start))
        covered = max(covered, end)
    return gaps


# 配樂哼唱：整段只由這些音節組成（不含 no，"No, no, no" 是台詞）
_VOCABLE_RE = re.compile(r"(?:(?:la|na|da|ha|ah|oh|mm)(?![a-z])[\W_]*)+")


def _keep_rescued(seg: Any) -> bool:
    """補辨識沒有 VAD 把關，丟掉信心過低、跳針與套話。"""
    key = "".join(ch for ch in str(seg.text).casefold() if ch.isalnum())
    return (
        bool(key)
        and key not in _HALLUCINATION_PHRASES
        and not _VOCABLE_RE.fullmatch(str(seg.text).casefold().strip(" \t.,!?…-♪"))
        and seg.avg_logprob >= RESCUE_MIN_LOGPROB
        and seg.compression_ratio <= RESCUE_MAX_COMPRESSION_RATIO
    )


def _is_silent(clip: np.ndarray) -> bool:
    peak = max(
        float(np.sqrt(np.mean(np.square(clip[i : i + SAMPLE_RATE]))))
        for i in range(0, len(clip), SAMPLE_RATE)
    )
    return peak < 10 ** (RESCUE_SILENCE_DBFS / 20)


def _rescue_gaps(
    model: Any, audio: np.ndarray, gaps: list[tuple[float, float]], *, language: str | None
) -> list[Any]:
    """對缺口關掉 VAD 再辨識一次，回傳時間已換算回原音訊的段落。"""
    rescued: list[Any] = []
    for begin, end in gaps:
        offset = begin + RESCUE_PADDING_SECONDS
        clip = audio[int(offset * SAMPLE_RATE) : int((end - RESCUE_PADDING_SECONDS) * SAMPLE_RATE)]
        if len(clip) == 0 or _is_silent(clip):
            continue
        segments, _ = model.transcribe(
            clip,
            language=language,
            vad_filter=False,
            word_timestamps=True,
            condition_on_previous_text=False,
            beam_size=5,
        )
        for seg in segments:
            if not _keep_rescued(seg):
                continue
            words = [
                SimpleNamespace(word=w.word, start=w.start + offset, end=w.end + offset)
                for w in seg.words or []
            ]
            rescued.append(
                SimpleNamespace(
                    text=seg.text, start=seg.start + offset, end=seg.end + offset, words=words
                )
            )
    return rescued


def _segments_to_entries(
    segments: Any,
    *,
    max_word_gap: float = 2.0,
) -> list[SubtitleEntry]:
    """將 faster-whisper 輸出轉為字幕條目，優先採用詞級時間戳並切開跨靜音段的異常長句。"""
    cues: list[tuple[float, float, str]] = []

    for seg in segments:
        words = getattr(seg, "words", None) or []
        valid_words = [
            w
            for w in words
            if getattr(w, "word", None)
            and getattr(w, "start", None) is not None
            and getattr(w, "end", None) is not None
        ]

        if valid_words:
            groups: list[list[Any]] = [[valid_words[0]]]
            for w in valid_words[1:]:
                prev = groups[-1][-1]
                if float(w.start) - float(prev.end) > max_word_gap:
                    groups.append([w])
                else:
                    groups[-1].append(w)

            for group in _merge_orphan_groups(groups):
                for part in _split_words(group):
                    text = _group_text(part)
                    if not text:
                        continue
                    start = max(0.0, float(part[0].start))
                    end = max(float(part[-1].end), start + 0.1)
                    if len(part) == 1:
                        end = min(end, start + MAX_CUE_SECONDS)
                    cues.append((start, end, text))
            continue

        text = str(getattr(seg, "text", "") or "").strip()
        if not text:
            continue
        start = max(0.0, float(getattr(seg, "start", 0.0)))
        end = max(float(getattr(seg, "end", start)), start + 0.1)
        cues.append((start, end, text))

    # 補辨識的段落可能落在某個被 VAD 接起來的段落中間
    cues.sort(key=lambda cue: cue[0])

    return [
        SubtitleEntry(
            index=i,
            start=seconds_to_timestamp(start),
            end=seconds_to_timestamp(end),
            text=text,
        )
        for i, (start, end, text) in enumerate(_tidy_cues(cues), start=1)
    ]


class WhisperTranscriber:
    """使用 faster-whisper 進行本地語音辨識（首次使用時延遲載入模型）。"""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._model: Any = None
        self._lock = asyncio.Lock()

    def _ensure_loaded_sync(self) -> Any:
        if self._model is not None:
            return self._model

        from faster_whisper import WhisperModel

        device = self.settings.whisper_device
        compute_type = self.settings.whisper_compute_type

        if device == "auto":
            device = "cuda" if whisper_gpu_available() else "cpu"
        elif device == "cuda" and not whisper_gpu_available():
            # 例如改用不含 CUDA 函式庫的桌面版：退回 CPU，而不是轉錄到一半才失敗
            logger.warning("WHISPER_DEVICE=cuda，但找不到可用的 GPU 或 CUDA 函式庫，改用 CPU")
            device = "cpu"
            if compute_type in ("float16", "int8_float16"):
                compute_type = "int8"

        if compute_type == "auto":
            compute_type = "float16" if device == "cuda" else "int8"

        logger.info(
            "載入 Whisper 模型: %s (device=%s, compute_type=%s)",
            self.settings.whisper_model_id,
            device,
            compute_type,
        )
        self._model = WhisperModel(
            self.settings.whisper_model_id,
            device=device,
            compute_type=compute_type,
        )
        return self._model

    def _transcribe_sync(
        self,
        audio_path: Path,
        language: str | None = None,
        on_progress: ProgressCallback | None = None,
    ) -> tuple[str, list[SubtitleEntry]]:
        model = self._ensure_loaded_sync()
        audio = _decode_audio_16k(audio_path)
        segments, info = model.transcribe(
            audio,
            language=language or None,
            vad_filter=True,
            vad_parameters={
                # 電影預告／重配樂影片容易把低聲或短台詞濾掉，放寬門檻與靜音切分
                "threshold": 0.25,
                "min_speech_duration_ms": 150,
                "min_silence_duration_ms": 500,
                "speech_pad_ms": 400,
            },
            word_timestamps=True,
            condition_on_previous_text=False,
            beam_size=5,
        )
        if on_progress is not None:
            segments = _report_segment_progress(
                segments, float(getattr(info, "duration", 0.0) or 0.0), on_progress
            )
        segments = list(segments)
        detected_lang = getattr(info, "language", None) or language or "en"
        gaps = _find_gaps(segments, len(audio) / SAMPLE_RATE)
        rescued = _rescue_gaps(model, audio, gaps, language=detected_lang)
        if gaps:
            logger.info("補辨識 %d 段長空檔，找回 %d 段語音", len(gaps), len(rescued))
        entries = _segments_to_entries(segments + rescued)
        return detected_lang, entries

    def unload(self) -> None:
        """釋放 Whisper 模型，讓 VRAM／記憶體還給系統（下次轉錄會重新載入）。"""
        if self._model is None:
            return
        self._model = None
        import gc

        gc.collect()
        try:
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass
        logger.info("已卸載 Whisper 模型")

    async def transcribe(
        self,
        audio_path: Path,
        *,
        language: str | None = None,
        on_progress: ProgressCallback | None = None,
    ) -> tuple[str, list[SubtitleEntry]]:
        """轉錄音檔。on_progress(已處理秒數, 總秒數) 會在背景執行緒中被呼叫。"""
        async with self._lock:
            try:
                return await asyncio.to_thread(
                    self._transcribe_sync, audio_path, language, on_progress
                )
            finally:
                if self.settings.whisper_unload_after_use:
                    self.unload()
