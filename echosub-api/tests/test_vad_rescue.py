"""VAD 誤濾台詞的補辨識。"""

from types import SimpleNamespace

import numpy as np
import pytest

from services.transcriber import (
    _find_gaps,
    _keep_rescued,
    _rescue_gaps,
    _segments_to_entries,
)

SR = 16000


def word(text: str, start: float, end: float) -> SimpleNamespace:
    return SimpleNamespace(word=text, start=start, end=end)


def segment(text: str, start: float, end: float, *, logprob: float = -0.4, ratio: float = 1.0):
    return SimpleNamespace(
        text=text,
        start=start,
        end=end,
        words=[word(f" {text}", start, end)],
        avg_logprob=logprob,
        compression_ratio=ratio,
    )


def test_find_gaps_uses_word_times_not_segment_span():
    # VAD 會把缺口兩側接成同一段，segment 起訖橫跨缺口，只有詞級時間看得出來
    joined = SimpleNamespace(
        start=10.0, end=90.0, words=[word(" her", 10.0, 11.0), word(" pulse", 89.0, 90.0)]
    )
    assert _find_gaps([joined], 100.0) == [(11.0, 89.0)]


def test_find_gaps_includes_head_and_tail():
    assert _find_gaps([segment("hi", 40.0, 41.0)], 100.0) == [(0.0, 40.0), (41.0, 100.0)]


def test_find_gaps_ignores_short_gaps():
    segs = [segment("a", 0.0, 5.0), segment("b", 20.0, 25.0)]
    assert _find_gaps(segs, 30.0) == []


@pytest.mark.parametrize(
    "seg",
    [
        segment("Thank you.", 0, 1),
        segment("I don't know.", 0, 1),
        segment("Oh, my God.", 0, 1),
        segment("maybe something", 0, 1, logprob=-1.4),
        segment("no no no no no no", 0, 1, ratio=2.8),
        segment("...", 0, 1),
        segment("La, la, la,", 0, 1),
        segment("la la la la la la.", 0, 1),
    ],
)
def test_keep_rescued_drops_hallucinations(seg):
    assert not _keep_rescued(seg)


@pytest.mark.parametrize(
    "seg",
    [
        segment("Open the door!", 0, 1),
        segment("Help me.", 0, 1, logprob=-0.9),
        segment("Julia!", 0, 1, ratio=2.3),
        segment("No, no, no.", 0, 1),
        segment("Oh, Sam.", 0, 1),
        segment("Thank you very much, officer.", 0, 1),
    ],
)
def test_keep_rescued_keeps_dialogue(seg):
    assert _keep_rescued(seg)


class FakeModel:
    def __init__(self, segments):
        self.segments = segments
        self.calls: list[tuple[int, dict]] = []

    def transcribe(self, audio, **kwargs):
        self.calls.append((len(audio), kwargs))
        return iter(self.segments), None


def test_rescue_gaps_offsets_times_and_disables_vad():
    audio = np.full(60 * SR, 0.1, dtype=np.float32)
    model = FakeModel([segment("Open the door!", 2.0, 3.0), segment("Thank you.", 5.0, 6.0)])

    rescued = _rescue_gaps(model, audio, [(10.0, 50.0)], language="en")

    assert [(s.text, s.start, s.end) for s in rescued] == [("Open the door!", 12.5, 13.5)]
    assert [(w.start, w.end) for w in rescued[0].words] == [(12.5, 13.5)]
    length, kwargs = model.calls[0]
    assert length == 39 * SR  # 前後各內縮 0.5 秒
    assert kwargs["vad_filter"] is False
    assert kwargs["language"] == "en"


def test_rescue_gaps_skips_silence():
    model = FakeModel([segment("Open the door!", 2.0, 3.0)])
    silent = np.zeros(60 * SR, dtype=np.float32)

    assert _rescue_gaps(model, silent, [(10.0, 50.0)], language="en") == []
    assert model.calls == []


def test_rescued_lines_sort_inside_a_vad_joined_segment():
    joined = SimpleNamespace(
        start=10.0, end=90.0, words=[word(" Before.", 10.0, 11.0), word(" After.", 89.0, 90.0)]
    )
    entries = _segments_to_entries([joined, segment("Between.", 50.0, 51.0)])

    assert [e.text for e in entries] == ["Before.", "Between.", "After."]
