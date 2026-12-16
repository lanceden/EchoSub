from types import SimpleNamespace

from services.transcriber import _segments_to_entries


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
