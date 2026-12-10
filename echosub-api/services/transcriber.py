from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

import numpy as np

from config import Settings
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
            try:
                import torch

                device = "cuda" if torch.cuda.is_available() else "cpu"
            except Exception:
                device = "cpu"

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
        self, audio_path: Path, language: str | None = None
    ) -> tuple[str, list[SubtitleEntry]]:
        model = self._ensure_loaded_sync()
        audio = _decode_audio_16k(audio_path)
        segments, info = model.transcribe(
            audio,
            language=language or None,
            vad_filter=True,
            beam_size=5,
        )
        entries: list[SubtitleEntry] = []
        for seg in segments:
            text = seg.text.strip()
            if not text:
                continue
            entries.append(
                SubtitleEntry(
                    index=len(entries) + 1,
                    start=seconds_to_timestamp(seg.start),
                    end=seconds_to_timestamp(seg.end),
                    text=text,
                )
            )
        detected_lang = getattr(info, "language", None) or language or "en"
        return detected_lang, entries

    async def transcribe(
        self, audio_path: Path, *, language: str | None = None
    ) -> tuple[str, list[SubtitleEntry]]:
        async with self._lock:
            return await asyncio.to_thread(
                self._transcribe_sync, audio_path, language
            )
