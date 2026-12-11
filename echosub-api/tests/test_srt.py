from services.srt import (
    SubtitleEntry,
    build_bilingual_srt,
    format_bilingual_block,
    parse_subtitles,
    seconds_to_timestamp,
    timestamp_to_seconds,
)
from services.youtube import extract_youtube_id


def test_timestamp_roundtrip():
    assert timestamp_to_seconds("00:01:02,500") == 62.5
    assert timestamp_to_seconds("01:02.500") == 62.5
    assert seconds_to_timestamp(62.5) == "00:01:02,500"
    assert seconds_to_timestamp(-5.0) == "00:00:00,000"


def test_parse_srt_and_strip_html():
    srt = (
        "\ufeff1\r\n"
        "00:00:01,000 --> 00:00:03,500\r\n"
        "<i>Hello</i>\r\n"
        "world!\r\n\r\n"
        "2\r\n"
        "00:00:04,000 --> 00:00:06,250\r\n"
        "Second line.\r\n"
    )
    entries = parse_subtitles(srt)
    assert len(entries) == 2
    assert entries[0] == SubtitleEntry(
        index=1, start="00:00:01,000", end="00:00:03,500", text="Hello world!"
    )
    assert entries[1].text == "Second line."


def test_parse_webvtt_skips_headers_and_notes():
    vtt = (
        "WEBVTT\n\n"
        "NOTE this is a comment\n\n"
        "00:01.000 --> 00:03.200\n"
        "First cue\n\n"
        "00:04.000 --> 00:06.000\n"
        "<b>Second</b> cue\n"
    )
    entries = parse_subtitles(vtt)
    assert len(entries) == 2
    assert entries[0].start == "00:00:01,000"
    assert entries[0].end == "00:00:03,200"
    assert entries[1].text == "Second cue"


def test_build_bilingual_srt():
    entries = [
        SubtitleEntry(1, "00:00:01,000", "00:00:02,000", "Hello"),
        SubtitleEntry(2, "00:00:02,500", "00:00:04,000", "World"),
    ]
    out = build_bilingual_srt(entries, ["你好", "世界"])
    assert out == (
        "1\n00:00:01,000 --> 00:00:02,000\n你好\nHello\n\n"
        "2\n00:00:02,500 --> 00:00:04,000\n世界\nWorld"
    )
    assert format_bilingual_block(1, entries[0], "你好").endswith("\n\n")


def test_extract_youtube_id_variants():
    assert extract_youtube_id("https://www.youtube.com/watch?v=KrRD7r7y7NY") == "KrRD7r7y7NY"
    assert extract_youtube_id("https://youtu.be/KrRD7r7y7NY?t=42") == "KrRD7r7y7NY"
    assert extract_youtube_id("https://www.youtube.com/shorts/KrRD7r7y7NY") == "KrRD7r7y7NY"
    assert extract_youtube_id("KrRD7r7y7NY") == "KrRD7r7y7NY"
    assert extract_youtube_id("https://example.com/video.mp4") is None
