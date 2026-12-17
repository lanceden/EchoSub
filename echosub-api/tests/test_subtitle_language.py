"""字幕語言判斷：翻譯模型要拿到「實際抓到的字幕語言」，而不是使用者設定的來源語言。"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import routes.translate as translate_routes
from config import Settings
from services import youtube
from services.srt import SubtitleEntry
from tests.test_api_routes import _build_test_app

VIDEO_URL = "https://www.youtube.com/watch?v=KrRD7r7y7NY"


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("ja", "ja"),
        ("en-US", "en"),
        ("en-orig", "en"),
        ("a.en", "en"),
        ("zh-Hans", "zh-CN"),
        ("zh-Hant", "zh-TW"),
        ("zh-HK", "zh-TW"),
        ("zh-CN", "zh-CN"),
    ],
)
def test_normalize_lang_code(code: str, expected: str):
    assert youtube.normalize_lang_code(code) == expected


class _Transcript:
    """仿 youtube-transcript-api：可迭代出片段，並帶有 language_code。"""

    def __init__(self, language_code: str, text: str) -> None:
        self.language_code = language_code
        self._snippets = [SimpleNamespace(text=text, start=0.0, duration=2.0)]

    def __iter__(self):
        return iter(self._snippets)

    def fetch(self):
        return self


def _install_transcript_api(monkeypatch: pytest.MonkeyPatch, available: _Transcript):
    class _Api:
        def fetch(self, video_id, languages):
            if available.language_code not in languages:
                raise LookupError("no transcript")
            return available

        def list(self, video_id):
            return [available]

    monkeypatch.setitem(
        sys.modules,
        "youtube_transcript_api",
        SimpleNamespace(YouTubeTranscriptApi=_Api),
    )


def test_youtube_reports_language_of_first_available_track(monkeypatch):
    _install_transcript_api(monkeypatch, _Transcript("ja", "こんにちは。"))

    _, lang, entries = asyncio.run(
        youtube.fetch_youtube_subtitles(VIDEO_URL, preferred_lang="en")
    )

    assert lang == "ja"
    assert entries[0].text == "こんにちは。"


def _install_ytdlp(monkeypatch: pytest.MonkeyPatch, info: dict):
    class _Ydl:
        def __init__(self, opts) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return None

        def extract_info(self, url, download=False):
            return info

    monkeypatch.setitem(sys.modules, "yt_dlp", SimpleNamespace(YoutubeDL=_Ydl))


def test_ytdlp_fallback_reports_picked_language(monkeypatch):
    _install_ytdlp(
        monkeypatch,
        {"subtitles": {"ko": [{"ext": "vtt", "url": "https://sub.invalid/ko.vtt"}]}},
    )
    vtt = "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\n안녕하세요\n"
    monkeypatch.setitem(
        sys.modules,
        "httpx",
        SimpleNamespace(
            get=lambda *a, **k: SimpleNamespace(text=vtt, raise_for_status=lambda: None)
        ),
    )

    lang, entries = youtube._fetch_ytdlp_subtitles_sync(VIDEO_URL, ["en"])

    assert lang == "ko"
    assert len(entries) == 1


def test_stream_info_reports_subtitle_language(monkeypatch):
    _install_ytdlp(
        monkeypatch,
        {
            "title": "t",
            "subtitles": {"en": [{"ext": "vtt", "url": "https://sub.invalid/en.vtt"}]},
        },
    )

    info = youtube._extract_stream_info_sync("https://example.com/v", "ja")

    assert info["subtitle_lang"] == "en"


def test_url_job_translates_from_detected_language(tmp_path: Path, monkeypatch):
    settings = Settings(_env_file=None, opencc_config="", online_translation_quality="fast")
    monkeypatch.setattr(translate_routes, "get_settings", lambda: settings)

    async def fake_fetch(url, *, preferred_lang="en"):
        entry = SubtitleEntry(
            index=1, start="00:00:00,000", end="00:00:02,000", text="こんにちは。"
        )
        return "KrRD7r7y7NY", "ja", [entry]

    async def fake_title(url):
        return "t"

    monkeypatch.setattr(translate_routes, "fetch_youtube_subtitles", fake_fetch)
    monkeypatch.setattr(translate_routes, "fetch_url_title", fake_title)

    app, translator, jobs = _build_test_app(tmp_path)
    seen: list[str] = []
    original = translator.translate

    async def spy(text, *, source_lang, **kwargs):
        seen.append(source_lang)
        return await original(text, source_lang=source_lang, **kwargs)

    translator.translate = spy
    try:
        with TestClient(app) as client:
            resp = client.post("/url/translate_stream", json={"url": VIDEO_URL})
            assert resp.status_code == 200
            assert '"done"' in resp.text
        assert seen == ["ja"]
        assert jobs.find_latest_by_source(VIDEO_URL).source_lang == "ja"
    finally:
        if jobs._db:
            jobs._db.close()
