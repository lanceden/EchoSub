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


def test_whisper_segments_use_word_timestamps_and_split_long_gaps():
    from types import SimpleNamespace
    from services.transcriber import _segments_to_entries

    # 模擬 VAD 造成 segment.start 被拉長到 44s，但實際語音詞在 93s–97s，
    # 且同一 segment 內夾著一段 15s 的音樂空檔
    seg = SimpleNamespace(
        start=44.08,
        end=114.31,
        text=" Nothing will survive. Whoever did this",
        words=[
            SimpleNamespace(word=" Nothing", start=93.2, end=93.8),
            SimpleNamespace(word=" will", start=93.8, end=94.1),
            SimpleNamespace(word=" survive.", start=94.1, end=95.0),
            SimpleNamespace(word=" Whoever", start=113.0, end=113.5),
            SimpleNamespace(word=" did", start=113.5, end=113.8),
            SimpleNamespace(word=" this", start=113.8, end=114.3),
        ],
    )
    entries = _segments_to_entries([seg])
    assert len(entries) == 2
    assert entries[0] == SubtitleEntry(
        index=1,
        start="00:01:33,200",
        end="00:01:35,000",
        text="Nothing will survive.",
    )
    assert entries[1] == SubtitleEntry(
        index=2,
        start="00:01:53,000",
        end="00:01:54,300",
        text="Whoever did this",
    )
