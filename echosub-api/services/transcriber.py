from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterator
import logging
from pathlib import Path
import re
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


def _segments_to_entries(
    segments: Any,
    *,
    max_word_gap: float = 2.0,
) -> list[SubtitleEntry]:
    """將 faster-whisper 輸出轉為字幕條目，優先採用詞級時間戳並切開跨靜音段的異常長句。"""
    entries: list[SubtitleEntry] = []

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

            # 整理各組文字與起訖時間，並將 Whisper 錯標在長靜音前的孤詞併回後續主句
            normalized: list[tuple[float, float, str]] = []
            for group in groups:
                text = _group_text(group)
                if not text:
                    continue
                start = max(0.0, float(group[0].start))
                end = max(float(group[-1].end), start + 0.1)
                normalized.append((start, end, text))

            merged: list[tuple[float, float, str]] = []
            i = 0
            while i < len(normalized):
                cur_start, cur_end, cur_text = normalized[i]
                if i + 1 < len(normalized):
                    next_start, next_end, next_text = normalized[i + 1]
                    if _is_orphan_lead_fragment(cur_text, next_text):
                        prev_end_floor = merged[-1][1] if merged else 0.0
                        # 改採主句真實起點（略往前預留 0.15s 給併入的前導詞），丟棄飄移的舊時間戳
                        adjusted_start = max(prev_end_floor, next_start - 0.15)
                        normalized[i + 1] = (
                            adjusted_start,
                            max(next_end, adjusted_start + 0.1),
                            f"{cur_text} {next_text}",
                        )
                        i += 1
                        continue
                merged.append((cur_start, cur_end, cur_text))
                i += 1

            for start, end, text in merged:
                entries.append(
                    SubtitleEntry(
                        index=len(entries) + 1,
                        start=seconds_to_timestamp(start),
                        end=seconds_to_timestamp(end),
                        text=text,
                    )
                )
            continue

        text = str(getattr(seg, "text", "") or "").strip()
        if not text:
            continue
        start = max(0.0, float(getattr(seg, "start", 0.0)))
        end = max(float(getattr(seg, "end", start)), start + 0.1)
        entries.append(
            SubtitleEntry(
                index=len(entries) + 1,
                start=seconds_to_timestamp(start),
                end=seconds_to_timestamp(end),
                text=text,
            )
        )

    return entries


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
        entries = _segments_to_entries(segments)
        detected_lang = getattr(info, "language", None) or language or "en"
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
