import asyncio
from pathlib import Path

from config import Settings
from services.transcriber import WhisperTranscriber


def _make(unload: bool) -> WhisperTranscriber:
    t = WhisperTranscriber(Settings(whisper_unload_after_use=unload))
    t._model = object()
    t._transcribe_sync = lambda path, lang=None, on_progress=None: ("en", [])  # type: ignore[method-assign]
    return t


def test_unloads_after_transcribe():
    t = _make(True)
    asyncio.run(t.transcribe(Path("x.wav")))
    assert t._model is None


def test_keeps_model_when_disabled():
    t = _make(False)
    asyncio.run(t.transcribe(Path("x.wav")))
    assert t._model is not None


def test_unloads_even_on_error():
    t = _make(True)

    def boom(path, lang=None, on_progress=None):
        raise RuntimeError("x")

    t._transcribe_sync = boom  # type: ignore[method-assign]
    try:
        asyncio.run(t.transcribe(Path("x.wav")))
    except RuntimeError:
        pass
    assert t._model is None
