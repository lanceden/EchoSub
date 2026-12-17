"""AI 章節大綱與重點筆記生成服務。"""

from __future__ import annotations

import asyncio
import json
import logging
import re

from services.translator import TranslatorBackend

logger = logging.getLogger(__name__)

_SINGLE_PASS_CHAR_LIMIT = 14_000
_CHUNK_CHAR_LIMIT = 10_000
_MAP_CONCURRENCY = 3

_SYSTEM_PROMPT = (
    "You are an expert technical video note-taker. "
    "Respond ONLY with valid JSON (no markdown fences, no extra commentary). "
    "Write all summaries, chapter titles, and bullet points in Traditional Chinese (繁體中文，台灣用語)."
)


class SummaryGenerationError(ValueError):
    """模型回應無法作為章節筆記使用（不完整或沒有內容）。"""


def _looks_like_json(raw: str) -> bool:
    text = raw.strip()
    return text.startswith(("{", "```")) or bool(
        re.search(r'"(?:summary_md|summary|chapters)"\s*:', text)
    )


def _format_mmss(ms: int) -> str:
    total_sec = max(0, int(ms // 1000))
    hours, rem = divmod(total_sec, 3600)
    minutes, seconds = divmod(rem, 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    return f"{minutes:02d}:{seconds:02d}"


def _format_cues_block(cues: list[dict]) -> str:
    lines: list[str] = []
    for cue in cues:
        start_ms = int(cue.get("start_ms") or 0)
        zh = (cue.get("zh") or "").strip()
        en = (cue.get("en") or "").strip()
        if zh and en:
            body = f"{zh} / {en}"
        else:
            body = zh or en
        if body:
            lines.append(f"[{_format_mmss(start_ms)} | {start_ms}ms] {body}")
    return "\n".join(lines)


def _extract_json_object(raw: str) -> dict | None:
    cleaned = raw.strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, re.IGNORECASE)
    if fence_match:
        cleaned = fence_match.group(1).strip()

    start_idx = cleaned.find("{")
    end_idx = cleaned.rfind("}")
    if start_idx == -1 or end_idx <= start_idx:
        return None
    candidate = cleaned[start_idx : end_idx + 1]
    try:
        parsed = json.loads(candidate)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def _normalize_chapters(
    raw_chapters: object, *, max_end_ms: int
) -> list[dict]:
    if not isinstance(raw_chapters, list):
        return []
    chapters: list[dict] = []
    for item in raw_chapters:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        try:
            start_ms = max(0, int(item.get("start_ms") or 0))
        except (TypeError, ValueError):
            start_ms = 0
        try:
            end_ms = int(item.get("end_ms") or start_ms)
        except (TypeError, ValueError):
            end_ms = start_ms
        if max_end_ms > 0:
            start_ms = min(start_ms, max_end_ms)
            end_ms = min(max(end_ms, start_ms), max_end_ms)
        else:
            end_ms = max(end_ms, start_ms)

        raw_bullets = item.get("bullets")
        if isinstance(raw_bullets, str):
            raw_bullets = [raw_bullets]
        elif not isinstance(raw_bullets, list):
            raw_bullets = []
        bullets = [
            str(b).strip()
            for b in raw_bullets
            if isinstance(b, (str, int, float)) and str(b).strip()
        ]
        chapters.append(
            {
                "title": title,
                "start_ms": start_ms,
                "end_ms": end_ms,
                "bullets": bullets,
            }
        )
    chapters.sort(key=lambda ch: ch["start_ms"])
    return chapters


def _chunk_cues(cues: list[dict], char_limit: int) -> list[list[dict]]:
    chunks: list[list[dict]] = []
    current: list[dict] = []
    current_chars = 0
    for cue in cues:
        line_len = len(cue.get("zh") or "") + len(cue.get("en") or "") + 24
        if current and current_chars + line_len > char_limit:
            chunks.append(current)
            current = []
            current_chars = 0
        current.append(cue)
        current_chars += line_len
    if current:
        chunks.append(current)
    return chunks


async def generate_job_summary(
    *,
    translator: TranslatorBackend,
    cues: list[dict],
    title: str,
    target_lang: str = "zh-TW",
) -> dict:
    """依逐字稿 cues 生成結構化章節大綱與重點筆記。"""
    if not cues:
        raise ValueError("目前沒有可用的字幕內容，無法生成筆記")

    max_end_ms = max(int(c.get("end_ms") or 0) for c in cues)
    full_block = _format_cues_block(cues)

    if len(full_block) <= _SINGLE_PASS_CHAR_LIMIT:
        user_prompt = (
            f"影片標題：{title or '未命名影片'}\n\n"
            "請根據以下帶時間戳記（含毫秒數）的逐字稿，產出：\n"
            "1. `summary_md`：整部影片的核心重點總結（2~4 句流暢的繁體中文，可使用條列）。\n"
            "2. `chapters`：依主題分段（約 3~8 個章節），每章節包含 `title`、`start_ms`、`end_ms` 與 2~4 個 `bullets` 重點。\n"
            "注意：`start_ms` 與 `end_ms` 請直接對應逐字稿標記的毫秒數字。\n\n"
            "輸出 JSON 格式：\n"
            '{"summary_md": "...", "chapters": [{"title": "...", "start_ms": 0, "end_ms": 60000, "bullets": ["..."]}]}\n\n'
            f"逐字稿：\n{full_block}"
        )
        raw = await translator.generate_text(
            _SYSTEM_PROMPT,
            user_prompt,
            max_tokens=2048,
            temperature=0.2,
            target_lang=target_lang,
        )
    else:
        chunks = _chunk_cues(cues, _CHUNK_CHAR_LIMIT)
        # 本地模型本來就由 `_lock` 串行化；若讓多個呼叫排隊，取消時會在推論執行緒
        # 還沒結束時就釋放鎖，因此維持逐段呼叫。
        concurrency = 1 if translator.backend_name == "local" else _MAP_CONCURRENCY
        semaphore = asyncio.Semaphore(concurrency)
        failed = False

        async def summarize_chunk(idx: int, chunk: list[dict]) -> str:
            nonlocal failed
            block = _format_cues_block(chunk)
            chunk_start = int(chunk[0].get("start_ms") or 0)
            chunk_end = int(chunk[-1].get("end_ms") or chunk_start)
            chunk_prompt = (
                f"影片標題：{title or '未命名影片'}（第 {idx}/{len(chunks)} 段，"
                f"時間範圍 {chunk_start}ms ~ {chunk_end}ms）\n\n"
                "請整理此片段的 1~3 個主題章節（JSON 格式）：\n"
                '{"summary": "本段重點", "chapters": [{"title": "...", "start_ms": 0, "end_ms": 60000, "bullets": ["..."]}]}\n\n'
                f"逐字稿：\n{block}"
            )
            async with semaphore:
                # 失敗的那一段釋放名額後，排隊者可能比取消更早被喚醒
                if failed:
                    return ""
                try:
                    return await translator.generate_text(
                        _SYSTEM_PROMPT,
                        chunk_prompt,
                        max_tokens=1536,
                        temperature=0.2,
                        target_lang=target_lang,
                    )
                except Exception:
                    failed = True
                    raise

        tasks = [
            asyncio.create_task(summarize_chunk(idx, chunk))
            for idx, chunk in enumerate(chunks, start=1)
        ]
        try:
            # gather 依傳入順序回傳結果，合併 prompt 因此維持原本的段落順序
            partial_notes = await asyncio.gather(*tasks)
        except BaseException:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise

        reduce_prompt = (
            f"影片標題：{title or '未命名影片'}\n\n"
            "以下是整部影片各分段的主題整理，請合併去重並整理成最終版本（約 4~10 個連貫章節）：\n"
            '{"summary_md": "整部影片核心重點總結", "chapters": [{"title": "...", "start_ms": 0, "end_ms": 60000, "bullets": ["..."]}]}\n\n'
            + "\n\n---\n\n".join(partial_notes)
        )
        raw = await translator.generate_text(
            _SYSTEM_PROMPT,
            reduce_prompt,
            max_tokens=2560,
            temperature=0.2,
            target_lang=target_lang,
        )

    parsed = _extract_json_object(raw)
    if parsed is None:
        if not raw.strip():
            raise SummaryGenerationError("模型沒有回傳任何內容，請重新生成")
        if _looks_like_json(raw):
            raise SummaryGenerationError(
                "模型回應不完整（可能超過輸出長度上限），請重新生成"
            )
        logger.warning("AI 摘要回傳非 JSON 格式，將以純文字總結降級儲存")
        return {
            "summary_md": raw.strip(),
            "chapters": [],
            "backend_name": translator.backend_name,
            "model_name": translator.model_name,
        }

    summary_md = str(parsed.get("summary_md") or parsed.get("summary") or "").strip()
    chapters = _normalize_chapters(parsed.get("chapters"), max_end_ms=max_end_ms)
    if not summary_md and chapters:
        summary_md = "\n".join(f"- {ch['title']}" for ch in chapters)
    if not summary_md:
        raise SummaryGenerationError("模型回應沒有任何總結或章節，請重新生成")

    return {
        "summary_md": summary_md,
        "chapters": chapters,
        "backend_name": translator.backend_name,
        "model_name": translator.model_name,
    }
