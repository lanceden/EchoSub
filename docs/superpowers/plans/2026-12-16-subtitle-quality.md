# 轉錄字幕品質提升 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Whisper 轉錄出的字幕有長度上限、較少一閃而過，聽錯的人名能還原，整部片仍在 8 分鐘內完成。

**Architecture:** 斷句與規則整理是 `services/transcriber.py` 內的確定性函式。人名校正與批次邊界對齊放在 `services/batch_translator.py`，由 `routes/translate.py` 的 `_run_translation_into_job()` 呼叫。NDJSON 事件格式不變。

**Tech Stack:** Python 3.11+、FastAPI、faster-whisper、pytest。

**Spec:** [docs/superpowers/specs/2026-12-16-subtitle-quality-design.md](../specs/2026-12-16-subtitle-quality-design.md)

本計畫涵蓋規格的階段 1、2。階段 3（譯文複查）與重聽依規格在實測後另行決定。

## Global Constraints

- 每條字幕上限 6 秒、56 字元、14 詞；中日韓文只套秒數與 28 字元。
- 最短顯示 0.7 秒；重複併條間隔 < 1 秒；碎片併入間隔 < 0.3 秒。
- 人名校正：正確名字在整份原文出現至少 3 次。
- 時間只來自詞級時間戳與固定規則，模型不得改時間。
- 匯入的 SRT／VTT 與 YouTube 現成字幕：原文與時間不動。
- 不更動 NDJSON 事件格式、不新增依賴、不新增環境變數、不下載模型。
- 測試不得下載模型或連網；註解與訊息用繁體中文（台灣用語），識別字用英文。
- 不直接 commit 到 `main`；階段 1 分支 `feat/subtitle-segmentation`，階段 2 分支 `feat/name-proofread`；Conventional Commits 英文訊息；push／PR／merge 依 `AGENTS.md`，由使用者要求時才做。
- 不要把未追蹤的 `docs/superpowers/specs/2026-12-15-v1.0-release-design.md` 加進任何 commit。
- 實測設定：OpenAI 相容端點 `<翻譯端點>/v1`、模型 `Qwen3.8-Flash-Next-UD-Q4_K_XL`、關閉模型思考、Whisper `large-v3-turbo`、`en` → `zh-TW`。API Key 只由程式讀 `.env`，任何指令與輸出都不得顯示。

## Review Focus

1. 中日韓文原文沒有空格：仍要切開，且併回時不插入空格（Task 2）。
2. 整段小寫、沒有標點：批次邊界對齊必須會停，不能一直往後延（Task 4）。
3. 詞時間戳重疊或下一條起點早於本條結束：延長規則不得把字幕縮短（Task 3）。
4. 單一詞時間戳超過 6 秒：截短，不得丟字（Task 2）。
5. 人名校正時模型回垃圾或丟例外：原文一字不改，翻譯照常完成（Task 5）。

## File Structure

| 檔案 | 職責 |
|---|---|
| `scripts/eval-subtitles.py`（新增） | 實片量測。放在根目錄 `scripts/`，不會被打包進桌面版 |
| `echosub-api/services/transcriber.py`（修改） | 斷句、規則整理 |
| `echosub-api/services/batch_translator.py`（修改） | 半句判斷、批次邊界、人名校正 |
| `echosub-api/routes/translate.py`（修改） | 串接批次邊界與 `asr_source` 旗標 |
| `echosub-api/tests/test_segmentation.py`（新增） | 斷句與規則整理測試 |
| `echosub-api/tests/test_batch_translator.py`（修改） | 批次邊界與人名校正測試 |

---

## 階段 1：分支 `feat/subtitle-segmentation`

### Task 1: 實片量測腳本與基準值

**Files:**
- Create: `scripts/eval-subtitles.py`

**Interfaces:**
- Consumes: `get_settings()`、`WhisperTranscriber(settings).transcribe(path, language="en")`、`create_translator(settings)`、`JobManager(db_path=..., cache_dir=...)`、`_run_translation_into_job(...)`
- Produces: `python scripts/eval-subtitles.py <video> --out <srt>`，印出量測值並寫出中上英下 SRT

- [ ] **Step 1: 開分支並提交文件**

```bash
git fetch origin
git switch -c feat/subtitle-segmentation origin/main
git add docs/superpowers/specs/2026-12-16-subtitle-quality-design.md docs/superpowers/plans/2026-12-16-subtitle-quality.md
git commit -m "docs: add subtitle quality spec and plan"
```

- [ ] **Step 2: 寫腳本**

要求：
- 把 `echosub-api/` 加進 `sys.path`；設定一律用 `get_settings()`（讀使用者的 `.env`）。
- `JobManager` 的 `db_path` 與 `cache_dir` 放在 `tempfile.TemporaryDirectory()`，不得寫進使用者的 `echosub.db`。
- 以 `quality_mode="high"`、`batch_size=settings.high_quality_batch_size`、`auto_glossary=settings.high_quality_auto_glossary` 執行。
- 在匯入 faster-whisper 之前設 `HF_HUB_OFFLINE=1`：模型不在快取時直接報錯，不下載。
- 開始前印出 `translator_backend`、`openai_base_url`、`openai_model`、`openai_disable_thinking`、`whisper_model_id`，不印任何 Key。
- 參數 `--source-lang`（預設 `en`）傳給 `transcribe` 與翻譯流程。
- 結束後印出：`cues`、`over_6s`、`under_0.7s`、`over_56_chars`、`over_14_words`、`transcribe_seconds`、`translate_seconds`、`total_seconds`。

- [ ] **Step 3: 在未修改的程式上跑基準值**

Run: `python scripts/eval-subtitles.py "<英語測試片>.mp4" --out "<輸出目錄>/eval-baseline.srt"`
Expected: 印出的設定與 Global Constraints 的實測設定一致（不一致就停下來回報，不要改使用者的 `.env`）；`cues` 約 860、`over_6s` 約 7、`under_0.7s` 約 166、`total_seconds` 約 200。把完整數字記進 PR 描述。

- [ ] **Step 4: Commit**

```bash
git add scripts/eval-subtitles.py
git commit -m "chore: add subtitle evaluation script"
```

### Task 2: 依上限斷句

**Files:**
- Modify: `echosub-api/services/transcriber.py`（`_segments_to_entries`，約 97–179 行）
- Create: `echosub-api/tests/test_segmentation.py`

**Interfaces:**
- Produces:
  - 常數 `MAX_CUE_SECONDS = 6.0`、`MAX_CUE_CHARS = 56`、`MAX_CUE_CHARS_CJK = 28`、`MAX_CUE_WORDS = 14`、`PAUSE_SPLIT_SECONDS = 0.3`
  - `_is_cjk(text: str) -> bool`
  - `_fits_limits(text: str, duration: float, word_count: int) -> bool`
  - `_split_words(words: list[Any]) -> list[list[Any]]`

- [ ] **Step 1: 寫失敗測試**

```python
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
```

- [ ] **Step 2: 確認失敗**

Run: `cd echosub-api; pytest tests/test_segmentation.py -v`
Expected: 7 個測試 FAIL（目前不切）

- [ ] **Step 3: 實作**

`_split_words` 遞迴切分。候選切點 `k`（前段 `words[:k]`）必須讓前段符合 `_fits_limits`，依序取第一個有結果的規則：
1. 最後一個使 `words[k-1]` 以 `_SENTENCE_END_CHARS` 結尾的 `k`
2. 停頓 `words[k].start - words[k-1].end >= PAUSE_SPLIT_SECONDS` 中停頓最長的 `k`
3. 最後一個使 `words[k-1]` 以 `,`、`，`、`、` 結尾的 `k`
4. 最大的 `k`

連第一個詞都超限時 `k = 1`。詞數上限不套用於中日韓文。

`_segments_to_entries` 的順序改為：停頓分組 → 孤詞併回 → `_split_words` → 產生條目。孤詞併回改在**詞清單**上做，保留詞級資訊：併入下一組時，孤詞的時間改為 `(adjusted_start, next_start)`，`adjusted_start` 算法同現在。單一詞的條目結束時間取 `min(end, start + MAX_CUE_SECONDS)`。

- [ ] **Step 4: 確認通過**

Run: `cd echosub-api; pytest tests/test_segmentation.py tests/test_srt.py tests/test_batch_translator.py -v`
Expected: 全部 PASS（含既有的停頓分組與孤詞併回測試）

- [ ] **Step 5: Commit**

```bash
git add echosub-api/services/transcriber.py echosub-api/tests/test_segmentation.py
git commit -m "feat(api): cap subtitle length when segmenting whisper output"
```

### Task 3: 規則整理

**Files:**
- Modify: `echosub-api/services/transcriber.py`
- Test: `echosub-api/tests/test_segmentation.py`

**Interfaces:**
- Consumes: Task 2 的 `_fits_limits`、`_is_cjk`
- Produces: `_tidy_cues(cues: list[tuple[float, float, str]]) -> list[tuple[float, float, str]]`；常數 `MIN_CUE_SECONDS = 0.7`、`DUPLICATE_GAP_SECONDS = 1.0`、`FRAGMENT_GAP_SECONDS = 0.3`。`_segments_to_entries` 對**所有 segment 的結果合在一起**呼叫一次，之後才編號。

- [ ] **Step 1: 寫失敗測試**

```python
from services.transcriber import _tidy_cues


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
```

- [ ] **Step 2: 確認失敗**

Run: `cd echosub-api; pytest tests/test_segmentation.py -v`
Expected: FAIL，`cannot import name '_tidy_cues'`

- [ ] **Step 3: 實作 `_tidy_cues`**

依序三個步驟，各掃一遍：
1. 併重複：文字 `casefold()` 後只留字母數字做比較（比較結果為空字串者不併）；間隔 `< DUPLICATE_GAP_SECONDS` 且聯集 `<= MAX_CUE_SECONDS`；保留第一條的文字。
2. 延長：`end = max(end, min(start + MIN_CUE_SECONDS, next_start))`，最後一條用 `start + MIN_CUE_SECONDS`。
3. 併碎片：仍 `< MIN_CUE_SECONDS` 者，候選鄰居須間隔 `< FRAGMENT_GAP_SECONDS`（用步驟 2 **之前**的結束時間算）且合併後通過 `_fits_limits`。前一條是候選且沒有句尾標點時併入前一條；否則併入間隔較小者。中日韓文直接相接，其他以空格相接。

- [ ] **Step 4: 確認通過**

Run: `cd echosub-api; pytest -q`
Expected: 全部 PASS。`test_segments_to_entries_merges_orphan_lead_fragment` 的 `"Okay."` 結束時間會由 160.6 延到 160.7，該測試沒有斷言它。

- [ ] **Step 5: Commit**

```bash
git add echosub-api/services/transcriber.py echosub-api/tests/test_segmentation.py
git commit -m "feat(api): merge repeated and flash subtitle cues"
```

### Task 4: 半句放在同一批

**Files:**
- Modify: `echosub-api/services/batch_translator.py`（`_build_batch_prompts`、`translate_batch`）
- Modify: `echosub-api/routes/translate.py:222-257`（批次迴圈）
- Modify: `docs/USER_GUIDE.md:76-91`
- Test: `echosub-api/tests/test_batch_translator.py`

**Interfaces:**
- Produces:
  - `is_continuation(entry: SubtitleEntry, next_entry: SubtitleEntry) -> bool`：`entry.text` 不以句尾標點結尾，且兩條間隔 `< 1.0` 秒
  - `align_batch_end(entries: list[SubtitleEntry], batch_start: int, step: int, *, max_shift: int = 5) -> int`
  - `_build_batch_prompts(..., continuations: set[int] | None = None)`，索引是批內索引

- [ ] **Step 1: 寫失敗測試**

`_make_entries` 產生的條目首尾相接，所以只有標點決定是否延續。測試檔需匯入 `align_batch_end`（Task 5 起另需 `pytest` 與 `proofread_names`）。

```python
def test_align_batch_end_moves_to_sentence_boundary():
    entries = _make_entries(["a.", "b", "c", "d.", "e.", "f."])
    assert align_batch_end(entries, 0, 2) == 4


def test_align_batch_end_falls_back_to_earlier_boundary():
    entries = _make_entries(["a."] * 3 + ["x"] * 10)
    assert align_batch_end(entries, 0, 5) == 3


def test_align_batch_end_terminates_without_punctuation():
    entries = _make_entries(["x"] * 30)
    assert align_batch_end(entries, 0, 10) == 10
    assert align_batch_end(entries, 25, 10) == 30


def test_batch_prompt_marks_continuation_lines():
    translator = FakeBatchTranslator(Settings())
    translator.batch_responses = ["0\t甲\n1\t乙\n2\t丙"]
    entries = _make_entries(["You know,", "I saw him.", "Run."])
    asyncio.run(
        translate_batch(
            translator, entries, batch_start=0, batch_end=3,
            source_lang="en", target_lang="zh-TW",
        )
    )
    user_prompt = translator.generate_calls[0][1]
    assert "Lines 0 continue on the next line" in user_prompt
```

- [ ] **Step 2: 確認失敗**

Run: `cd echosub-api; pytest tests/test_batch_translator.py -v`
Expected: 新測試 FAIL

- [ ] **Step 3: 實作**

- `align_batch_end`：`target = min(len(entries), batch_start + step)`；已到結尾直接回傳。邊界 `end` 合格的條件是 `not is_continuation(entries[end-1], entries[end])`。依序找 `[target, target+max_shift]`、`[target-max_shift, target)`（且 `> batch_start`），都沒有回傳 `target`。兩個範圍都取最接近 `target` 的合格邊界。
- 延續行由 `translate_batch` 自己用 `is_continuation` 計算後傳給 `_build_batch_prompts`；批內最後一行不標。
- 提示詞固定句子：`Lines {逗號分隔的索引} continue on the next line; translate them so the pieces read as one sentence, without repeating words.`，沒有延續行時不加。
- `translate.py` 的 `for batch_start in range(...)` 改為 `while` 迴圈，用 `align_batch_end` 決定 `batch_end`。
- `USER_GUIDE.md`：補一段說明 Whisper 轉錄字幕的長度上限與合併規則。

- [ ] **Step 4: 確認通過**

Run: `pnpm verify:api; pnpm verify:hygiene`
Expected: 全部 PASS

- [ ] **Step 5: 實片量測**

Run: `python scripts/eval-subtitles.py "<英語測試片>.mp4" --out "<輸出目錄>/eval-phase1.srt"`
Expected:
- `over_6s=0`、`over_56_chars=0`、`over_14_words=0`、`under_0.7s<=66`、`total_seconds<=480`
- 開 `eval-phase1.srt`：71:16–71:23 沒有連續多條相同喊叫；起點在 10:48.7、80:06.6、88:00.9 前後 1.5 秒內各有字幕
- 抽查 20 組被切開的句子：前後兩半中文各自讀得通、順序正確、沒有貼錯

任一項不過就回報實際數字，不要調整門檻。

- [ ] **Step 6: Commit**

```bash
git add echosub-api/services/batch_translator.py echosub-api/routes/translate.py echosub-api/tests/test_batch_translator.py docs/USER_GUIDE.md
git commit -m "feat(translate): keep split sentences in the same batch"
```

---

## 階段 2：分支 `feat/name-proofread`

從含階段 1 的最新基底開分支（階段 1 已 merge 就從 `origin/main`，否則從 `feat/subtitle-segmentation`）。

### Task 5: 人名校正函式

**Files:**
- Modify: `echosub-api/services/batch_translator.py`
- Test: `echosub-api/tests/test_batch_translator.py`

**Interfaces:**
- Produces: `async proofread_names(translator: TranslatorBackend, entries: list[SubtitleEntry], *, source_lang: str, target_lang: str) -> list[SubtitleEntry]`（回傳新清單，只有 `text` 可能不同）；常數 `MIN_NAME_OCCURRENCES = 3`、`PROOFREAD_CHUNK_LINES = 200`

- [ ] **Step 1: 寫失敗測試**

```python
def _proofread(translator, texts):
    out = asyncio.run(
        proofread_names(
            translator, _make_entries(texts), source_lang="en", target_lang="zh-TW"
        )
    )
    return [e.text for e in out]


_NAMES = ["Glazer!", "Hey, Glazer.", "Glazer is here.", "Laser's dead.", "the the the end"]


def test_proofread_replaces_only_the_misheard_word():
    t = FakeBatchTranslator(Settings())
    t.batch_responses = ["3\tLaser\tGlazer"]
    assert _proofread(t, _NAMES) == _NAMES[:3] + ["Glazer's dead.", "the the the end"]


@pytest.mark.parametrize(
    "response",
    [
        "3\tBlazer\tGlazer",        # 原詞不在該行
        "3\tLaser\tCropsy",         # 正確詞出現不到 3 次
        "3\tdead\tthe",             # 正確詞不是大寫開頭
        "3\tLas\tGlazer",           # 不是完整的詞
        "99\tLaser\tGlazer",        # 行號越界
        "Laser should be Glazer",   # 格式錯誤
        "",
    ],
)
def test_proofread_rejects_unsafe_corrections(response):
    t = FakeBatchTranslator(Settings())
    t.batch_responses = [response]
    assert _proofread(t, _NAMES) == _NAMES


def test_proofread_keeps_text_when_model_fails():
    class Failing(FakeBatchTranslator):
        async def generate_text(self, *args, **kwargs):
            raise RuntimeError("boom")

    assert _proofread(Failing(Settings()), _NAMES) == _NAMES
```

- [ ] **Step 2: 確認失敗**

Run: `cd echosub-api; pytest tests/test_batch_translator.py -v`
Expected: FAIL，`cannot import name 'proofread_names'`

- [ ] **Step 3: 實作**

- 不支援批次的引擎（`supports_batch_translation` 為假）直接回傳原清單。
- 每 `PROOFREAD_CHUNK_LINES` 行呼叫一次 `generate_text`（`max_tokens=1024`、`temperature=0.1`），輸入為 `批內行號<TAB>原文`。提示詞要求只回報疑似語音辨識聽錯的專有名詞，格式 `index<TAB>heard<TAB>correct`，沒有就不輸出。先用 `_strip_code_fences`。
- 套用條件：行號在範圍內；`heard != correct`；`heard` 以完整詞邊界（忽略大小寫）出現在該行；`correct` 以完整詞邊界在**原始**全文出現 `>= MIN_NAME_OCCURRENCES` 次；`correct` 含拉丁字母時首字母須大寫。只用 `re.sub` 換掉該詞。
- 單一段呼叫失敗就略過該段並記 warning。結束時記 info：校正了幾處。

- [ ] **Step 4: 確認通過**

Run: `cd echosub-api; pytest tests/test_batch_translator.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add echosub-api/services/batch_translator.py echosub-api/tests/test_batch_translator.py
git commit -m "feat(translate): correct misheard names against the full transcript"
```

### Task 6: 串接 `asr_source`

**Files:**
- Modify: `echosub-api/routes/translate.py`（`_run_translation_into_job` 約 168–221 行；`launch_url_job` 約 939–1042 行；`launch_media_path_job` 約 1094 行；`media_transcribe_stream` 約 1244 行）
- Modify: `scripts/eval-subtitles.py`（傳 `asr_source=True`）
- Modify: `docs/USER_GUIDE.md`
- Test: `echosub-api/tests/test_batch_translator.py`

**Interfaces:**
- Consumes: `proofread_names`
- Produces: `_run_translation_into_job(..., asr_source: bool = False)`

- [ ] **Step 1: 寫失敗測試**

```python
@pytest.mark.parametrize(
    "asr_source, start_index, expected",
    [(True, 0, "Glazer's dead."), (False, 0, "Laser's dead."), (True, 1, "Laser's dead.")],
)
def test_job_proofreads_only_fresh_asr_text(tmp_path: Path, asr_source, start_index, expected):
    jobs = JobManager(db_path=tmp_path / "t.db", cache_dir=tmp_path / "cache")
    translator = FakeBatchTranslator(Settings())
    proofreads = asr_source and start_index == 0
    lines = 5 - start_index
    translator.batch_responses = (["3\tLaser\tGlazer"] if proofreads else []) + [
        "\n".join(f"{i}\t譯{i}" for i in range(lines))
    ]
    job = TranslationJob(job_id="p-1", kind="media", source_label="a.mp4")
    asyncio.run(
        _run_translation_into_job(
            job, _make_entries(_NAMES), translator, jobs=jobs,
            source_lang="en", target_lang="zh-TW", context_window=1,
            start_index=start_index, quality_mode="high",
            auto_glossary=False, asr_source=asr_source,
        )
    )
    assert job.source_entries[3]["text"] == expected
    assert next(c for c in job.cues if c["index"] == 4)["en"] == expected
    stored, _ = jobs._db.load_job_content("p-1")
    assert stored[3]["text"] == expected
```

- [ ] **Step 2: 確認失敗**

Run: `cd echosub-api; pytest tests/test_batch_translator.py -k proofreads -v`
Expected: FAIL，`unexpected keyword argument 'asr_source'`

- [ ] **Step 3: 實作**

- 在 `use_high_quality` 判斷之後：`use_high_quality and asr_source and start_index == 0` 時，`set_status("正在校正聽錯的人名...", stage="translating", total=total)`，呼叫 `proofread_names`，用結果取代 `entries`，重建 `job.source_entries` 並再呼叫一次 `jobs.persist_job(job)`。原本載入模型前的那次儲存保留。
- `launch_url_job`：只有走到 `transcriber.transcribe`（兩處）才把旗標設為 `True`。
- `launch_media_path_job`、`media_transcribe_stream`：傳 `True`。
- 續譯與 SRT 路徑不傳（預設 `False`）。
- `USER_GUIDE.md`：高品質模式段落補上人名校正。

- [ ] **Step 4: 確認通過**

Run: `pnpm verify:api; pnpm verify:hygiene`
Expected: 全部 PASS

- [ ] **Step 5: 實片驗收**

Run: `python scripts/eval-subtitles.py "<英語測試片>.mp4" --out "<輸出目錄>/eval-phase2.srt"`
Expected:
- Task 4 Step 5 的條件仍全部通過
- 39:18、67:33 的人名譯法與片中其他 `Glazer` 一致
- 後端記錄的校正清單逐筆看過，沒有把正確的詞改錯
- `total_seconds<=480`

- [ ] **Step 6: 非英語片回歸**

Run: `python scripts/eval-subtitles.py "<義大利語測試片>.mp4" --source-lang it --out "<輸出目錄>/eval-phase2.srt"`
Expected: 正常完成、`over_6s=0`、抽查 3 段各 2 分鐘沒有明顯退步。此步需要 Task 1 的腳本支援 `--source-lang`（預設 `en`）。

- [ ] **Step 7: Commit**

```bash
git add echosub-api/routes/translate.py echosub-api/tests/test_batch_translator.py scripts/eval-subtitles.py docs/USER_GUIDE.md
git commit -m "feat(api): proofread names for whisper transcripts"
```

- [ ] **Step 8: 回報階段 3 建議**

用 `eval-phase2.srt` 列出仍存在的錯譯與聽錯段落及數量，讓使用者決定要不要做譯文複查與重聽。
