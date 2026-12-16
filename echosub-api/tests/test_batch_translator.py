from __future__ import annotations

from pathlib import Path
import asyncio

import pytest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from config import Settings
from routes.settings import router as settings_router
from routes.translate import _run_translation_into_job, launch_media_path_job
from services.batch_translator import (
    align_batch_end,
    extract_auto_glossary,
    parse_tsv_translations,
    proofread_names,
    supports_batch_translation,
    translate_batch,
)
from services.jobs import JobManager, TranslationJob
from services.srt import SubtitleEntry
from services.translator import TranslatorBackend


class FakeBatchTranslator(TranslatorBackend):
    def __init__(self, settings: Settings, *, model: str = "gpt-4.1-mini") -> None:
        super().__init__(settings)
        self._model = model
        self.status = "ready"
        self.generate_calls: list[tuple[str, str]] = []
        self.single_calls: list[str] = []
        self.batch_responses: list[str] = []

    @property
    def backend_name(self) -> str:
        return "openai"

    @property
    def model_name(self) -> str:
        return self._model

    async def translate(
        self,
        text: str,
        *,
        source_lang: str,
        target_lang: str,
        prev_text: str | None = None,
        next_text: str | None = None,
        glossary: list[dict[str, str]] | None = None,
        instruction: str | None = None,
    ) -> str:
        self.single_calls.append(text)
        return f"單句:{text}"

    async def generate_text(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        max_tokens: int = 2048,
        temperature: float = 0.2,
        target_lang: str = "zh-TW",
    ) -> str:
        self.generate_calls.append((system_prompt, user_prompt))
        if self.batch_responses:
            return self.batch_responses.pop(0)
        return ""


def _make_entries(texts: list[str]) -> list[SubtitleEntry]:
    return [
        SubtitleEntry(
            index=i + 1,
            start=f"00:00:{i:02d},000",
            end=f"00:00:{i + 1:02d},000",
            text=t,
        )
        for i, t in enumerate(texts)
    ]


def test_parse_tsv_translations_handles_fences_and_duplicates():
    raw = """<think>thinking...</think>
```tsv
0\t你好
1\t世界
1\t重複行
5\t越界行
2\t再見
```"""
    parsed = parse_tsv_translations(raw, expected_count=3)
    assert parsed == {0: "你好", 2: "再見"}


def test_supports_batch_translation_filters_hymt_and_translategemma():
    settings = Settings()
    assert supports_batch_translation(FakeBatchTranslator(settings, model="gpt-4.1-mini")) is True
    assert supports_batch_translation(FakeBatchTranslator(settings, model="tencent/HY-MT1.5-1.8B")) is False
    assert supports_batch_translation(FakeBatchTranslator(settings, model="ali6parmak/hy-mt1.5:1.8b")) is False
    assert supports_batch_translation(FakeBatchTranslator(settings, model="google/translategemma-4b-it")) is False


def test_extract_auto_glossary_preserves_user_entries():
    settings = Settings()
    translator = FakeBatchTranslator(settings)
    translator.batch_responses = ["Sunnyside\t陽光鎮\nMarcus\t馬可斯"]
    entries = _make_entries(["Welcome to Sunnyside, Marcus.", "Let's go."])

    merged = asyncio.run(
        extract_auto_glossary(
            translator,
            entries,
            source_lang="en",
            target_lang="zh-TW",
            existing_glossary=[{"source": "Marcus", "target": "馬庫斯"}],
        )
    )
    assert merged == [
        {"source": "Marcus", "target": "馬庫斯"},
        {"source": "Sunnyside", "target": "陽光鎮"},
    ]


def test_translate_batch_fills_missing_lines_via_single_fallback():
    settings = Settings()
    translator = FakeBatchTranslator(settings)
    # 故意漏掉 index 2
    translator.batch_responses = ["0\t第一句\n1\t第二句\n3\t第四句"]
    entries = _make_entries(["Line 0", "Line 1", "Line 2", "Line 3"])

    out = asyncio.run(
        translate_batch(
            translator,
            entries,
            batch_start=0,
            batch_end=4,
            source_lang="en",
            target_lang="zh-TW",
        )
    )
    assert out == ["第一句", "第二句", "單句:Line 2", "第四句"]
    assert translator.single_calls == ["Line 2"]


def test_run_translation_into_job_high_vs_fast_mode(tmp_path: Path):
    settings = Settings()
    jobs = JobManager(db_path=tmp_path / "test.db", cache_dir=tmp_path / "cache")
    entries = _make_entries(["Hello Alice", "How are you?", "I am fine", "See you soon"])

    # High quality mode: uses auto glossary + batch TSV
    high_translator = FakeBatchTranslator(settings)
    high_translator.batch_responses = [
        "Alice\t愛麗絲",
        "0\t嗨愛麗絲\n1\t你好嗎？\n2\t我很好\n3\t回頭見",
    ]
    high_job = TranslationJob(job_id="high-1", kind="media", source_label="ep01.mp4")
    asyncio.run(
        _run_translation_into_job(
            high_job,
            entries,
            high_translator,
            jobs=jobs,
            source_lang="en",
            target_lang="zh-TW",
            context_window=1,
            quality_mode="high",
            batch_size=40,
            auto_glossary=True,
        )
    )
    assert [c["zh"] for c in high_job.cues] == ["嗨愛麗絲", "你好嗎？", "我很好", "回頭見"]
    assert high_translator.single_calls == []
    assert len(high_translator.generate_calls) == 2

    # Fast mode: uses per-line translate
    fast_translator = FakeBatchTranslator(settings)
    fast_job = TranslationJob(
        job_id="fast-1", kind="youtube", source_label="https://youtu.be/abc"
    )
    asyncio.run(
        _run_translation_into_job(
            fast_job,
            entries,
            fast_translator,
            jobs=jobs,
            source_lang="en",
            target_lang="zh-TW",
            context_window=1,
            quality_mode="fast",
        )
    )
    assert len(fast_translator.single_calls) == 4
    assert fast_translator.generate_calls == []


def test_patch_quality_settings_without_recreating_translator(tmp_path: Path):
    env_file = tmp_path / ".env"
    app = FastAPI()
    app.state.env_file = env_file
    initial_translator = FakeBatchTranslator(Settings(_env_file=env_file))
    app.state.translator = initial_translator
    app.include_router(settings_router)

    with TestClient(app) as client:
        res = client.patch(
            "/settings/quality",
            json={
                "online_translation_quality": "high",
                "local_translation_quality": "fast",
                "high_quality_batch_size": 60,
                "high_quality_auto_glossary": False,
            },
        )
        assert res.status_code == 200
        body = res.json()
        assert body["settings"]["online_translation_quality"] == "high"
        assert body["settings"]["local_translation_quality"] == "fast"
        assert body["settings"]["srt_translation_quality"] == "high"
        assert body["settings"]["high_quality_batch_size"] == 60
        assert body["settings"]["high_quality_auto_glossary"] is False
        assert body["supports_high_quality_batch"] is True
        # 確認沒有重建 translator 實例
        assert app.state.translator is initial_translator

        # GET /settings 應回傳更新後的值
        get_res = client.get("/settings")
        assert get_res.status_code == 200
        assert get_res.json()["online_translation_quality"] == "high"
        assert get_res.json()["local_translation_quality"] == "fast"


def test_segments_to_entries_merges_orphan_lead_fragment():
    from types import SimpleNamespace
    from services.transcriber import _segments_to_entries

    # 模擬 Whisper 將 "Do" 錯標在 25 秒靜音前，後面接著 "you think I like it?"
    seg1 = SimpleNamespace(
        words=[
            SimpleNamespace(word=" Do", start=126.92, end=127.16),
            SimpleNamespace(word=" you", start=151.92, end=152.20),
            SimpleNamespace(word=" think", start=152.21, end=152.60),
            SimpleNamespace(word=" so?", start=152.61, end=153.10),
        ]
    )
    # 正常兩句（有句尾標點 + 大寫開頭）不應被合併
    seg2 = SimpleNamespace(
        words=[
            SimpleNamespace(word=" Okay.", start=160.0, end=160.6),
            SimpleNamespace(word=" Let's", start=165.0, end=165.4),
            SimpleNamespace(word=" go.", start=165.45, end=165.9),
        ]
    )

    entries = _segments_to_entries([seg1, seg2])
    assert len(entries) == 3
    assert entries[0].text == "Do you think so?"
    # 起始時間應貼近 151.92（減 0.15 = 151.77 -> 00:02:31,770），而非飄移的 00:02:06,920
    assert entries[0].start == "00:02:31,770"
    assert entries[0].end == "00:02:33,100"
    assert entries[1].text == "Okay."
    assert entries[2].text == "Let's go."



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


def test_media_path_job_marks_whisper_text_for_proofreading(tmp_path: Path):
    class FakeTranscriber:
        async def transcribe(self, path, *, language=None, on_progress=None):
            return "en", _make_entries(_NAMES)

    settings = Settings(high_quality_auto_glossary=False, local_translation_quality="high")
    jobs = JobManager(db_path=tmp_path / "t.db", cache_dir=tmp_path / "cache")
    translator = FakeBatchTranslator(settings)
    translator.batch_responses = [
        "3\tLaser\tGlazer",
        "\n".join(f"{i}\t譯{i}" for i in range(5)),
    ]

    async def run():
        job = launch_media_path_job(
            jobs=jobs,
            translator=translator,
            transcriber=FakeTranscriber(),
            settings=settings,
            media_path=tmp_path / "a.mp4",
        )
        async for _ in jobs.stream_events(job):
            pass
        return job

    job = asyncio.run(run())
    assert job.cues[3]["en"] == "Glazer's dead."


@pytest.mark.parametrize(
    "response",
    [
        "0\tGlazer\tAlfred",   # 兩個都是真名，拼法不相近
        "6\tAlfred's\tAlfred",  # 只是去掉所有格
        "7\tH\tFish",
    ],
)
def test_proofread_rejects_swapping_unrelated_names(response):
    texts = ["Glazer!", "Glazer is here.", "Glazer?", "Alfred!", "Alfred?", "Fish, Alfred, Fish!",
             "Alfred's here.", "H Fish"]
    t = FakeBatchTranslator(Settings())
    t.batch_responses = [response]
    assert _proofread(t, texts) == texts


def test_proofread_prompt_lists_frequent_names_only():
    texts = ["Glazer!", "Hey, Glazer.", "Glazer is here.", "No, Glazer.", "you little hey glazer",
             "The end.", "The door.", "The dog.", "see the sea, the sun, the sky"]
    t = FakeBatchTranslator(Settings())
    _proofread(t, texts)
    system_prompt = t.generate_calls[0][0]
    assert "Frequent names in this transcript: Glazer." in system_prompt


@pytest.mark.parametrize("index", ["²", "①"])
def test_proofread_survives_non_decimal_line_numbers(index):
    t = FakeBatchTranslator(Settings())
    t.batch_responses = [f"{index}\tLaser\tGlazer"]
    assert _proofread(t, _NAMES) == _NAMES


def test_proofread_does_not_treat_sentence_openers_as_names():
    texts = ["Well, no.", "Well then.", "Well?", "Well!", "I will go now."]
    t = FakeBatchTranslator(Settings())
    t.batch_responses = ["4\twill\tWell"]
    assert _proofread(t, texts) == texts
    assert "Frequent names" not in t.generate_calls[0][0]


@pytest.mark.parametrize("response", ["3\tLaser's\tGlazer", "3\tLaser's\tGlazer's", "3\tLaser\tGlazer"])
def test_proofread_keeps_possessive_suffix(response):
    t = FakeBatchTranslator(Settings())
    t.batch_responses = [response]
    assert _proofread(t, _NAMES)[3] == "Glazer's dead."


def test_proofread_does_not_swallow_part_of_a_compound_word():
    texts = ["Glazer!", "Hey, Cropsey.", "Oh, Cropsey.", "See Cropsey.", "A Cropsymaniac."]
    t = FakeBatchTranslator(Settings())
    t.batch_responses = ["4\tCropsymaniac\tCropsey"]
    assert _proofread(t, texts) == texts
