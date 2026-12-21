"""高品質批次字幕翻譯引擎（批次上下文 + TSV 索引防錯行 + 自動術語表抽取）。"""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from difflib import SequenceMatcher
import logging
import re
from typing import Literal

from services.srt import SubtitleEntry, timestamp_to_seconds
from services.translator import (
    MAX_CONSECUTIVE_TRANSLATION_FAILURES,
    TranslationFatalError,
    TranslatorBackend,
    _is_hymt_model,
    _lang_label,
    _match_glossary,
    describe_translate_error,
    is_error_translation,
    is_fatal_translate_error,
)

logger = logging.getLogger(__name__)

QualityMode = Literal["fast", "high"]

MIN_BATCH_SIZE = 10
MAX_BATCH_SIZE = 120
DEFAULT_BATCH_SIZE = 40
_PREV_CONTEXT_LINES = 3

_CODE_FENCE_RE = re.compile(r"^```[a-zA-Z0-9_-]*\s*|\s*```$", re.MULTILINE)
_TSV_LINE_RE = re.compile(r"^\s*(\d+)\t(.*)$")
_FALLBACK_SPACE_LINE_RE = re.compile(r"^\s*(\d+)\s{2,}(.+)$")


def clamp_batch_size(value: int | None) -> int:
    if value is None:
        return DEFAULT_BATCH_SIZE
    return max(MIN_BATCH_SIZE, min(MAX_BATCH_SIZE, int(value)))


def supports_batch_translation(translator: TranslatorBackend) -> bool:
    """判斷目前翻譯引擎是否支援高品質批次上下文翻譯。

    HY-MT 與 TranslateGemma 屬於單句專用翻譯模型，不適合批次 TSV 格式。
    """
    model_lower = (translator.model_name or "").lower()
    if _is_hymt_model(model_lower) or "translategemma" in model_lower:
        return False
    # 確認子類別已覆寫 generate_text
    return type(translator).generate_text is not TranslatorBackend.generate_text


def _merge_glossaries(
    user_glossary: list[dict[str, str]] | None,
    auto_glossary: list[dict[str, str]] | None,
) -> list[dict[str, str]]:
    """合併使用者詞彙表與自動抽取詞彙表（使用者既有詞條優先）。"""
    merged: list[dict[str, str]] = []
    seen: set[str] = set()
    for source_list in (user_glossary or [], auto_glossary or []):
        for item in source_list:
            src = str(item.get("source", "")).strip()
            tgt = str(item.get("target", "")).strip()
            if not src or not tgt:
                continue
            key = src.lower()
            if key in seen:
                continue
            seen.add(key)
            merged.append({"source": src, "target": tgt})
    return merged


def _strip_code_fences(raw: str) -> str:
    cleaned = raw.strip()
    if "</think>" in cleaned:
        cleaned = cleaned.split("</think>", 1)[1].strip()
    if cleaned.startswith("```"):
        cleaned = _CODE_FENCE_RE.sub("", cleaned).strip()
    return cleaned


def parse_tsv_translations(raw: str, expected_count: int) -> dict[int, str]:
    """解析模型輸出的 `index<TAB>translation` TSV，只收錄合法範圍內且不重複的索引。"""
    cleaned = _strip_code_fences(raw)
    if not cleaned:
        return {}

    parsed: dict[int, str] = {}
    duplicates: set[int] = set()

    for line in cleaned.splitlines():
        if not line.strip():
            continue
        match = _TSV_LINE_RE.match(line)
        if not match:
            match = _FALLBACK_SPACE_LINE_RE.match(line)
        if not match:
            continue
        idx = int(match.group(1))
        text = match.group(2).strip()
        if idx < 0 or idx >= expected_count:
            continue
        if idx in parsed:
            duplicates.add(idx)
            continue
        if text:
            parsed[idx] = text

    for dup in duplicates:
        parsed.pop(dup, None)
    return parsed


def _parse_glossary_tsv(raw: str, *, max_items: int = 35) -> list[dict[str, str]]:
    cleaned = _strip_code_fences(raw)
    if not cleaned:
        return []

    results: list[dict[str, str]] = []
    seen: set[str] = set()
    for line in cleaned.splitlines():
        if not line.strip():
            continue
        if "\t" in line:
            parts = line.split("\t", 1)
        elif "=>" in line:
            parts = line.split("=>", 1)
        elif "->" in line:
            parts = line.split("->", 1)
        else:
            continue
        src = parts[0].strip().lstrip("-•* ").strip()
        tgt = parts[1].strip()
        if not src or not tgt or len(src) > 60 or len(tgt) > 60:
            continue
        if src.lower() in {"source", "term", "original", "原文"}:
            continue
        key = src.lower()
        if key in seen:
            continue
        seen.add(key)
        results.append({"source": src, "target": tgt})
        if len(results) >= max_items:
            break
    return results


async def extract_auto_glossary(
    translator: TranslatorBackend,
    entries: list[SubtitleEntry],
    *,
    source_lang: str,
    target_lang: str,
    existing_glossary: list[dict[str, str]] | None = None,
) -> list[dict[str, str]]:
    """從字幕中抽取主要人名、地名與專有名詞對照，維持整部影片譯名一致。"""
    if not entries or not supports_batch_translation(translator):
        return list(existing_glossary or [])

    # 挑選代表性樣本（前 80 句 + 中後段均勻抽樣），控制輸入長度約 5000 字元內
    sample_indices: list[int] = list(range(min(80, len(entries))))
    if len(entries) > 80:
        step = max(1, (len(entries) - 80) // 60)
        sample_indices.extend(range(80, len(entries), step))

    sample_lines: list[str] = []
    total_chars = 0
    for idx in sample_indices:
        line = " ".join(entries[idx].text.split())
        if not line:
            continue
        if total_chars + len(line) > 5000:
            break
        sample_lines.append(line)
        total_chars += len(line) + 1

    if not sample_lines:
        return list(existing_glossary or [])

    src_label = _lang_label(source_lang)
    tgt_label = _lang_label(target_lang)
    system_prompt = (
        "You are a professional subtitle localization editor. "
        "Extract recurring proper nouns (character names, places, organizations, "
        "titles, domain terms) that need consistent translation across an episode."
    )
    user_prompt = (
        f"Source language: {src_label}\n"
        f"Target language: {tgt_label}\n\n"
        "Output AT MOST 35 key proper nouns in TSV format: `source<TAB>target`, one per line.\n"
        "Rules:\n"
        "- Only include names/terms that actually appear in the dialogue and need consistent translation.\n"
        "- For multi-word character names (e.g. `Marie Colbert`), ALSO output the standalone first name "
        "(e.g. `Marie`) on its own line with the matching translation so short mentions stay consistent.\n"
        "- Skip common everyday words.\n"
        "- Output ONLY the TSV lines with no header, numbering, or explanation.\n"
        "- If there are no notable proper nouns, output nothing.\n\n"
        "Dialogue sample:\n"
        + "\n".join(sample_lines)
    )

    try:
        raw = await translator.generate_text(
            system_prompt,
            user_prompt,
            max_tokens=768,
            temperature=0.1,
            target_lang=target_lang,
        )
        extracted = _parse_glossary_tsv(raw)
        if extracted:
            logger.info("自動抽取 %d 筆專有名詞詞條", len(extracted))
        return _merge_glossaries(existing_glossary, extracted)
    except Exception as exc:
        if is_fatal_translate_error(exc):
            raise TranslationFatalError(
                f"翻譯服務錯誤（{describe_translate_error(exc)}），已中止任務"
            ) from exc
        logger.warning("自動抽取術語表失敗，略過並繼續翻譯", exc_info=True)
        return list(existing_glossary or [])


_SENTENCE_END_CHARS = (".", "!", "?", "…", "。", "！", "？")
_CONTINUATION_GAP_SECONDS = 1.0


def is_continuation(entry: SubtitleEntry, next_entry: SubtitleEntry) -> bool:
    """下一條是否接續同一句話：本條沒有句尾標點，且兩條幾乎相連。"""
    if entry.text.rstrip().endswith(_SENTENCE_END_CHARS):
        return False
    gap = timestamp_to_seconds(next_entry.start) - timestamp_to_seconds(entry.end)
    return gap < _CONTINUATION_GAP_SECONDS


def align_batch_end(
    entries: list[SubtitleEntry], batch_start: int, step: int, *, max_shift: int = 5
) -> int:
    """把批次邊界移到最近的句子結尾（先往後、再往前找），避免同一句被分到兩批。"""
    total = len(entries)
    target = min(total, batch_start + step)
    if target >= total:
        return total
    candidates = [
        *range(target, min(total, target + max_shift) + 1),
        *range(target - 1, max(batch_start, target - max_shift - 1), -1),
    ]
    for end in candidates:
        if end == total or not is_continuation(entries[end - 1], entries[end]):
            return end
    return target


def _build_batch_prompts(
    batch_texts: list[str],
    *,
    source_lang: str,
    target_lang: str,
    prev_context: list[str] | None = None,
    glossary: list[dict[str, str]] | None = None,
    continuations: set[int] | None = None,
) -> tuple[str, str]:
    src_label = _lang_label(source_lang)
    tgt_label = _lang_label(target_lang)

    joined_batch = "\n".join(batch_texts)
    matched_terms = _match_glossary(joined_batch, glossary)

    system_prompt = (
        f"You are an expert subtitle translator translating from {src_label} into natural, "
        f"idiomatic {tgt_label}. Preserve conversational tone, pronouns, and speaker nuance. "
        "Strictly follow the index-keyed TSV output format."
    )

    blocks: list[str] = []
    if matched_terms:
        terms_lines = "\n".join(f"- {s} => {t}" for s, t in matched_terms)
        blocks.append(f"Glossary (use these exact translations):\n{terms_lines}")

    if prev_context:
        ctx_lines = "\n".join(prev_context[-_PREV_CONTEXT_LINES:])
        blocks.append(f"Previous dialogue (context only, do NOT translate):\n{ctx_lines}")

    if continuations:
        indices = ", ".join(str(i) for i in sorted(continuations))
        blocks.append(
            f"Lines {indices} continue on the next line; translate them so the pieces "
            "read as one sentence, without repeating words."
        )

    tsv_input = "\n".join(
        f"{idx}\t{' '.join(text.splitlines()).strip()}"
        for idx, text in enumerate(batch_texts)
    )
    blocks.append(
        f"Translate ALL {len(batch_texts)} lines below (indices 0 to {len(batch_texts) - 1}).\n"
        "Output format rules:\n"
        "- Output EXACTLY one line per input entry: `<index><TAB><translation>`.\n"
        "- Keep every index from 0 to "
        f"{len(batch_texts) - 1} in order. Never merge two lines or split one line.\n"
        "- Do NOT wrap in markdown code fences, and do NOT add any commentary.\n\n"
        f"{tsv_input}"
    )

    return system_prompt, "\n\n".join(blocks)


async def _translate_single_batch_raw(
    translator: TranslatorBackend,
    batch_texts: list[str],
    *,
    source_lang: str,
    target_lang: str,
    prev_context: list[str] | None = None,
    glossary: list[dict[str, str]] | None = None,
    continuations: set[int] | None = None,
) -> dict[int, str]:
    system_prompt, user_prompt = _build_batch_prompts(
        batch_texts,
        source_lang=source_lang,
        target_lang=target_lang,
        prev_context=prev_context,
        glossary=glossary,
        continuations=continuations,
    )
    # 估算足夠的輸出 token 上限（每句約 64–96 tokens，上限 8192）
    max_tokens = min(8192, max(1024, len(batch_texts) * 96))
    raw = await translator.generate_text(
        system_prompt,
        user_prompt,
        max_tokens=max_tokens,
        temperature=0.2,
        target_lang=target_lang,
    )
    parsed = parse_tsv_translations(raw, len(batch_texts))
    return {
        idx: translator.postprocess(text, target_lang)
        for idx, text in parsed.items()
        if translator.postprocess(text, target_lang).strip()
    }


MIN_NAME_OCCURRENCES = 3
MIN_NAME_SIMILARITY = 0.6
MAX_NAME_LENGTH_DIFF = 2
PROOFREAD_CHUNK_LINES = 200
_POSSESSIVE_RE = re.compile(r"['’]s$", re.IGNORECASE)
_LATIN_RE = re.compile(r"[A-Za-z\u00c0-\u024f]")


def _whole_word(term: str) -> str:
    return rf"(?<!\w){re.escape(term)}(?!\w)"


def _is_mid_sentence(full_text: str, position: int) -> bool:
    before = full_text[:position].rsplit("\n", 1)[-1].rstrip()
    return bool(before) and not before.endswith(_SENTENCE_END_CHARS)


def _is_established_name(term: str, full_text: str) -> bool:
    """出現夠多次，且至少一次在句中以此寫法出現（排除只因位在句首而大寫的詞）。"""
    matches = list(re.finditer(_whole_word(term), full_text))
    return len(matches) >= MIN_NAME_OCCURRENCES and any(
        _is_mid_sentence(full_text, m.start()) for m in matches
    )


def _is_safe_correction(line: str, full_text: str, heard: str, correct: str) -> bool:
    """只接受「該行確實有的詞」換成「全片多次出現的專有名詞」，避免模型任意改寫原文。"""
    if not heard or not correct or heard == correct:
        return False
    if _LATIN_RE.search(correct) and not correct[0].isupper():
        return False
    # 聽錯的詞與正確的詞發音、拼法會相近；差很多代表模型在換角色，不是訂正
    heard_key, correct_key = heard.casefold(), correct.casefold()
    if heard_key == correct_key:
        return False
    # 長度差太多代表會吃掉原文（例如把 Cropsymaniac 換成 Cropsey）
    if abs(len(heard_key) - len(correct_key)) > MAX_NAME_LENGTH_DIFF:
        return False
    if SequenceMatcher(None, heard_key, correct_key).ratio() < MIN_NAME_SIMILARITY:
        return False
    if not re.search(_whole_word(heard), line, re.IGNORECASE):
        return False
    return _is_established_name(correct, full_text)


def _frequent_names(full_text: str, *, limit: int = 40) -> list[str]:
    """全文中多次出現、且幾乎都以大寫開頭的詞，視為片中人名或地名。"""
    capitalized = Counter(re.findall(r"\b[A-Z][a-z]+\b", full_text))
    lowercase = Counter(re.findall(r"\b[a-z]+\b", full_text))
    return [
        word
        for word, count in capitalized.most_common()
        if count > lowercase[word.lower()] * 3 and _is_established_name(word, full_text)
    ][:limit]


async def proofread_names(
    translator: TranslatorBackend,
    entries: list[SubtitleEntry],
    *,
    source_lang: str,
    target_lang: str,
) -> list[SubtitleEntry]:
    """對照整份逐字稿，修正語音辨識聽錯的專有名詞；任何失敗都保留原文。"""
    if not supports_batch_translation(translator):
        return entries

    texts = [" ".join(e.text.splitlines()).strip() for e in entries]
    full_text = "\n".join(texts)
    result = list(entries)
    applied = 0
    system_prompt = (
        f"You proofread a {_lang_label(source_lang)} transcript produced by speech recognition. "
        "Report only proper nouns (names of people or places) that were clearly misheard, "
        "judging by the names used elsewhere in the transcript. Never rephrase anything else."
    )
    names = _frequent_names(full_text)
    if names:
        system_prompt += (
            f" Frequent names in this transcript: {', '.join(names)}. Speech recognition often "
            "turns one of these names into a similar sounding ordinary word. Report every such line."
        )
    for chunk_start in range(0, len(texts), PROOFREAD_CHUNK_LINES):
        chunk = texts[chunk_start : chunk_start + PROOFREAD_CHUNK_LINES]
        lines = "\n".join(f"{i}\t{text}" for i, text in enumerate(chunk))
        user_prompt = (
            "Output one line per correction: `<index><TAB><heard word><TAB><correct name>`.\n"
            "Output nothing if there is nothing to correct.\n\n"
            f"{lines}"
        )
        try:
            raw = await translator.generate_text(
                system_prompt,
                user_prompt,
                max_tokens=1024,
                temperature=0.1,
                target_lang=target_lang,
            )
        except Exception:
            logger.warning("人名校正失敗（第 %d 句起），保留原文", chunk_start + 1, exc_info=True)
            continue

        for row in _strip_code_fences(raw).splitlines():
            parts = [part.strip() for part in row.split("\t")]
            if len(parts) != 3 or not parts[0].isdecimal() or int(parts[0]) >= len(chunk):
                continue
            index = chunk_start + int(parts[0])
            # 所有格只比對與替換詞幹，保留原本的 's
            heard = _POSSESSIVE_RE.sub("", parts[1])
            correct = _POSSESSIVE_RE.sub("", parts[2])
            line = result[index].text
            if not _is_safe_correction(line, full_text, heard, correct):
                continue
            fixed = re.sub(
                _whole_word(heard), lambda _: correct, line, flags=re.IGNORECASE
            )
            result[index] = replace(result[index], text=fixed)
            applied += 1
            logger.info("人名校正（第 %d 句）：%s → %s", index + 1, heard, correct)

    logger.info("人名校正完成，共修正 %d 處", applied)
    return result


def _match_end_punctuation(source: str, result: str, target_lang: str) -> str:
    """只翻一句時模型常省略句尾標點，中日文依原文補上，與整批翻譯的字幕一致。"""
    if not result or not target_lang.lower().startswith(("zh", "ja")):
        return result
    mark = {".": "。", "?": "？", "!": "！"}.get(source.strip()[-1:])
    if not mark or result[-1] in "。？！…」』）.?!—～":
        return result
    return result + mark


async def retranslate_in_window(
    translator: TranslatorBackend,
    texts: list[str],
    position: int,
    *,
    source_lang: str,
    target_lang: str,
    window_size: int | None = None,
    glossary: list[dict[str, str]] | None = None,
    instruction: str | None = None,
) -> str | None:
    """單句重翻用：把 texts[position] 附近的一整段當上下文，只請模型輸出目標句。

    只看前後各一句時，模型常缺少劇情線索而誤解多義詞，且後文比前文更重要，
    因此視窗取目標句前 1/4、後 3/4。失敗或輸出格式不符時回傳 None，由呼叫端改走單句翻譯。
    """
    size = clamp_batch_size(window_size)
    start = max(0, min(position - size // 4, len(texts) - size))
    local_idx = position - start
    window = texts[start : start + size]

    system_prompt = (
        f"You are an expert subtitle translator translating from {_lang_label(source_lang)} "
        f"into natural, idiomatic {_lang_label(target_lang)}. "
        "Preserve conversational tone, pronouns, and speaker nuance."
    )
    blocks: list[str] = []
    matched_terms = _match_glossary(texts[position], glossary)
    if matched_terms:
        terms_lines = "\n".join(f"- {s} => {t}" for s, t in matched_terms)
        blocks.append(f"Glossary (use these exact translations):\n{terms_lines}")
    dialogue = "\n".join(
        f"{idx}\t{' '.join(text.split())}" for idx, text in enumerate(window)
    )
    blocks.append(f"Dialogue (read all of it to understand the scene):\n{dialogue}")
    note = " ".join((instruction or "").split())
    if note:
        blocks.append(f"Additional instruction: {note}")
    blocks.append(
        f"Translate ONLY line {local_idx}. Output only its translation, "
        "with no index, explanation or quotes."
    )

    try:
        raw = await translator.generate_text(
            system_prompt,
            "\n\n".join(blocks),
            max_tokens=1024,
            temperature=0.2,
            target_lang=target_lang,
        )
    except Exception:
        logger.warning("帶上下文重翻失敗（第 %d 句），改用單句翻譯", position + 1, exc_info=True)
        return None

    lines = [line for line in _strip_code_fences(raw).splitlines() if line.strip()]
    if len(lines) != 1:
        return None
    text = re.sub(rf"^\s*{local_idx}(?:\t|[.:：]\s)", "", lines[0])
    result = translator.postprocess(text, target_lang).strip()
    return _match_end_punctuation(texts[position], result, target_lang) or None


async def translate_batch(
    translator: TranslatorBackend,
    entries: list[SubtitleEntry],
    *,
    batch_start: int,
    batch_end: int,
    source_lang: str,
    target_lang: str,
    glossary: list[dict[str, str]] | None = None,
    context_window: int = 1,
    _allow_split: bool = True,
) -> list[str]:
    """翻譯 entries[batch_start:batch_end]，保證回傳長度與順序完全一致。

    先以 TSV 批次翻譯；若缺漏少數句子則單句補翻；若大量缺漏且批次夠大則拆半重試，
    最終由 safe_translate 兜底，確保絕不靜默錯行。
    """
    slice_entries = entries[batch_start:batch_end]
    count = len(slice_entries)
    if count == 0:
        return []

    batch_texts = [e.text for e in slice_entries]
    prev_context = [
        entries[i].text
        for i in range(max(0, batch_start - _PREV_CONTEXT_LINES), batch_start)
    ]

    continuations = {
        i
        for i in range(count - 1)
        if is_continuation(slice_entries[i], slice_entries[i + 1])
    }

    results: dict[int, str] = {}
    try:
        results = await _translate_single_batch_raw(
            translator,
            batch_texts,
            source_lang=source_lang,
            target_lang=target_lang,
            prev_context=prev_context,
            glossary=glossary,
            continuations=continuations,
        )
    except Exception as exc:
        if is_fatal_translate_error(exc):
            raise TranslationFatalError(
                f"翻譯服務錯誤（{describe_translate_error(exc)}），已中止任務"
            ) from exc
        logger.warning(
            "批次翻譯失敗（%d–%d），改以拆批或單句模式重試",
            batch_start + 1,
            batch_end,
            exc_info=True,
        )
        results = {}

    missing = [i for i in range(count) if i not in results]

    # 若缺失比例過高（> 25%）且批次夠大，拆成兩半各重試一次
    if missing and _allow_split and count >= 12 and len(missing) > max(3, count // 4):
        mid = batch_start + count // 2
        logger.info(
            "批次 %d–%d 缺漏 %d/%d 句，拆半重試",
            batch_start + 1,
            batch_end,
            len(missing),
            count,
        )
        first_half = await translate_batch(
            translator,
            entries,
            batch_start=batch_start,
            batch_end=mid,
            source_lang=source_lang,
            target_lang=target_lang,
            glossary=glossary,
            context_window=context_window,
            _allow_split=False,
        )
        second_half = await translate_batch(
            translator,
            entries,
            batch_start=mid,
            batch_end=batch_end,
            source_lang=source_lang,
            target_lang=target_lang,
            glossary=glossary,
            context_window=context_window,
            _allow_split=False,
        )
        return first_half + second_half

    # 針對缺漏句逐句補翻；遇致命錯誤或連續失敗達上限時立即中止，避免狂打失效端點
    consecutive_failures = 0
    for local_idx in missing:
        global_idx = batch_start + local_idx
        prev_text = (
            entries[global_idx - 1].text
            if context_window > 0 and global_idx > 0
            else None
        )
        next_text = (
            entries[global_idx + 1].text
            if context_window > 0 and global_idx + 1 < len(entries)
            else None
        )
        res = await translator.safe_translate(
            slice_entries[local_idx].text,
            source_lang=source_lang,
            target_lang=target_lang,
            prev_text=prev_text,
            next_text=next_text,
            glossary=glossary,
            raise_on_fatal=True,
        )
        results[local_idx] = res
        if is_error_translation(res):
            consecutive_failures += 1
            if consecutive_failures >= MAX_CONSECUTIVE_TRANSLATION_FAILURES:
                raise TranslationFatalError(
                    f"連續 {consecutive_failures} 句翻譯失敗，已中止任務：{res}"
                )
        else:
            consecutive_failures = 0

    return [results[i] for i in range(count)]
