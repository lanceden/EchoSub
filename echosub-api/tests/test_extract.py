from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from routes import translate as translate_routes
from services.srt import SubtitleEntry


class FakeTranscriber:
    def __init__(self, entries: list[SubtitleEntry], lang: str = "en") -> None:
        self.entries = entries
        self.lang = lang
        self.calls: list[tuple[Path, str | None]] = []

    async def transcribe(self, audio_path: Path, *, language: str | None = None, on_progress=None):
        self.calls.append((audio_path, language))
        return self.lang, list(self.entries)


def _build_extract_app(transcriber: FakeTranscriber) -> FastAPI:
    app = FastAPI()
    app.state.transcriber = transcriber
    app.include_router(translate_routes.router)
    return app


def test_extract_url_youtube_subtitles(monkeypatch):
    entries = [
        SubtitleEntry(index=1, start="00:00:01,000", end="00:00:03,000", text="Hello world"),
        SubtitleEntry(index=2, start="00:00:03,500", end="00:00:05,000", text="Second line"),
    ]

    async def fake_title(url: str) -> str:
        return "Demo Talk"

    async def fake_fetch(url: str, preferred_lang: str = "en"):
        return "dQw4w9WgXcQ", "en", entries

    monkeypatch.setattr(translate_routes, "fetch_url_title", fake_title)
    monkeypatch.setattr(translate_routes, "fetch_youtube_subtitles", fake_fetch)

    transcriber = FakeTranscriber([])
    client = TestClient(_build_extract_app(transcriber))
    res = client.post(
        "/extract/url",
        json={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["title"] == "Demo Talk"
    assert data["source_lang"] == "en"
    assert data["is_asr"] is False
    assert data["count"] == 2
    assert data["entries"][0] == {
        "index": 1,
        "start": "00:00:01,000",
        "end": "00:00:03,000",
        "text": "Hello world",
    }
    assert transcriber.calls == []


def test_extract_url_youtube_whisper_fallback(monkeypatch):
    whisper_entries = [
        SubtitleEntry(index=1, start="00:00:00,000", end="00:00:02,000", text="Spoken text"),
    ]

    async def fake_title(url: str) -> str:
        return "No Sub Video"

    async def fake_fetch_fail(url: str, preferred_lang: str = "en"):
        raise RuntimeError("no subtitles")

    async def fake_download(url: str, dest: Path, on_progress=None) -> Path:
        out = dest / "audio.mp3"
        out.write_bytes(b"fake-audio")
        return out

    monkeypatch.setattr(translate_routes, "fetch_url_title", fake_title)
    monkeypatch.setattr(translate_routes, "fetch_youtube_subtitles", fake_fetch_fail)
    monkeypatch.setattr(translate_routes, "download_youtube_audio", fake_download)

    transcriber = FakeTranscriber(whisper_entries, lang="ja")
    client = TestClient(_build_extract_app(transcriber))
    res = client.post(
        "/extract/url",
        json={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "source_lang": "ja"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["is_asr"] is True
    assert data["source_lang"] == "ja"
    assert data["count"] == 1
    assert len(transcriber.calls) == 1


def test_extract_media_path_success_and_missing(tmp_path: Path):
    video = tmp_path / "lecture.mp4"
    video.write_bytes(b"fake-video")
    whisper_entries = [
        SubtitleEntry(index=1, start="00:00:00,500", end="00:00:02,500", text="Welcome"),
    ]
    transcriber = FakeTranscriber(whisper_entries, lang="en")
    client = TestClient(_build_extract_app(transcriber))

    res = client.post("/extract/media_path", json={"file_path": str(video)})
    assert res.status_code == 200
    data = res.json()
    assert data["title"] == "lecture"
    assert data["is_asr"] is True
    assert data["count"] == 1
    assert data["entries"][0]["text"] == "Welcome"

    missing = client.post(
        "/extract/media_path", json={"file_path": str(tmp_path / "nope.mp4")}
    )
    assert missing.status_code == 404


def test_extract_srt_upload():
    transcriber = FakeTranscriber([])
    client = TestClient(_build_extract_app(transcriber))
    srt_content = (
        "1\n00:00:01,000 --> 00:00:02,500\nFirst line\n\n"
        "2\n00:00:03,000 --> 00:00:04,500\nSecond line\n"
    )
    res = client.post(
        "/extract/srt",
        files={"file": ("sample.srt", srt_content.encode("utf-8"), "text/plain")},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["title"] == "sample"
    assert data["is_asr"] is False
    assert data["count"] == 2
    assert data["entries"][1]["text"] == "Second line"
