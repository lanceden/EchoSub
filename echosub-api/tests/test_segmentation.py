from types import SimpleNamespace

from services.transcriber import _segments_to_entries, _tidy_cues


def _words(*items):
    return [SimpleNamespace(word=w, start=s, end=e) for w, s, e in items]


def _run(*items):
    return _segments_to_entries([SimpleNamespace(words=_words(*items))])


def _even(tokens, step=1.0):
    return [(f" {t}", i * step, i * step + step) for i, t in enumerate(tokens)]


def test_split_prefers_sentence_end():
    out = _run(*_even(["one", "two", "three.", "four", "five", "six", "seven", "eight"]))
    assert [e.text for e in out] == ["one two three.", "four five six seven eight"]
    assert (out[0].end, out[1].start) == ("00:00:03,000", "00:00:03,000")


def test_split_uses_longest_pause_when_no_sentence_end():
    out = _run(
        (" a", 0.0, 1.0), (" b", 1.0, 2.0), (" c", 2.0, 3.0),
        (" d", 3.8, 4.8), (" e", 4.8, 5.8), (" f", 5.8, 6.8),
    )
    assert [e.text for e in out] == ["a b c", "d e f"]


def test_split_uses_comma_when_no_pause():
    out = _run(*_even(["one", "two,", "three", "four", "five", "six", "seven", "eight"]))
    assert out[0].text == "one two,"


def test_split_hard_cut_at_limit():
    out = _run(*_even([f"w{i}" for i in range(8)]))
    assert [e.text for e in out] == ["w0 w1 w2 w3 w4 w5", "w6 w7"]


def test_split_by_word_and_char_limits():
    out = _run(*_even([f"w{i}" for i in range(30)], step=0.2))
    assert all(len(e.text.split()) <= 14 for e in out)
    out = _run(*_even([f"abcdefgh{i:02d}" for i in range(12)], step=0.4))
    assert all(len(e.text) <= 56 for e in out)


def test_split_cjk_without_spaces():
    out = _run(*[("字" * 4, i * 0.5, i * 0.5 + 0.5) for i in range(10)])
    assert all(len(e.text) <= 28 and " " not in e.text for e in out)
    assert "".join(e.text for e in out) == "字" * 40


def test_single_overlong_word_is_clamped():
    out = _run((" Alfred!", 10.0, 25.0))
    assert [(e.start, e.end, e.text) for e in out] == [
        ("00:00:10,000", "00:00:16,000", "Alfred!")
    ]


def test_tidy_merges_consecutive_duplicates():
    cues = [(16.48, 16.90, "Todd, go!"), (17.72, 18.22, "todd go"), (18.70, 19.26, "Todd, go!")]
    assert _tidy_cues(cues) == [(16.48, 19.26, "Todd, go!")]


def test_tidy_keeps_duplicates_that_are_far_apart_or_too_long():
    far = [(0.0, 1.0, "Quiet."), (3.0, 4.0, "Quiet.")]
    assert _tidy_cues(far) == far
    long = [(0.0, 3.5, "No!"), (4.0, 7.5, "No!")]
    assert _tidy_cues(long) == long


def test_tidy_extends_short_cue_without_moving_start_or_overlapping():
    assert _tidy_cues([(1.0, 1.1, "Hi."), (5.0, 6.0, "Bye.")])[0] == (1.0, 1.7, "Hi.")
    assert _tidy_cues([(1.0, 1.1, "Hi."), (1.4, 3.0, "a" * 56)])[0] == (1.0, 1.4, "Hi.")


def test_tidy_never_shortens_when_next_starts_early():
    out = _tidy_cues([(1.0, 1.5, "Hi."), (1.2, 3.0, "a" * 56)])
    assert out[0] == (1.0, 1.5, "Hi.")


def test_tidy_merges_fragment_into_closer_neighbor():
    out = _tidy_cues([(0.0, 2.0, "I think"), (2.1, 2.3, "so."), (2.35, 4.0, "Let's go.")])
    assert out == [(0.0, 2.35, "I think so."), (2.35, 4.0, "Let's go.")]


def test_tidy_merges_fragment_into_nearer_neighbor_after_full_sentence():
    out = _tidy_cues([(0.0, 2.0, "Stop."), (2.25, 2.3, "Now"), (2.35, 4.0, "we go.")])
    assert out == [(0.0, 2.0, "Stop."), (2.25, 4.0, "Now we go.")]


def test_split_never_cuts_inside_a_hyphenated_word():
    # Whisper 會把 three-day 拆成 " three" 與 "-day" 兩個詞
    words = [(f" w{i}", i * 1.0, i + 1.0) for i in range(5)]
    words += [(" three", 5.0, 6.0), ("-day", 6.0, 6.5), (" trip", 6.5, 7.0)]
    assert [e.text for e in _run(*words)] == ["w0 w1 w2 w3 w4", "three-day trip"]


def test_tidy_keeps_space_when_merging_korean():
    out = _tidy_cues([(0.0, 2.0, "안녕하세요"), (2.1, 2.3, "반갑습니다"), (2.35, 4.0, "끝.")])
    assert [text for _, _, text in out] == ["안녕하세요 반갑습니다", "끝."]


def test_split_never_cuts_inside_a_korean_word():
    words = [(f" 가{i}", i * 1.0, i + 1.0) for i in range(5)]
    words += [(" 저는", 5.0, 6.0), ("니다", 6.0, 6.5), (" 끝", 6.5, 7.0)]
    assert [e.text for e in _run(*words)] == ["가0 가1 가2 가3 가4", "저는니다 끝"]


def test_split_thai_tokens_without_spaces():
    out = _run(*[("ไทย", i * 1.0, i + 1.0) for i in range(9)])
    assert len(out) == 2
    assert out[-1].end == "00:00:09,000"
