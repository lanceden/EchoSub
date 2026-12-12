export interface SubtitleCue {
  id: number;
  start: number; // milliseconds
  end: number; // milliseconds
  zh?: string;
  en?: string;
}

export type SubtitleDisplayMode = "bilingual" | "zh" | "en";
export type SubtitleFontScale = "sm" | "md" | "lg";

const TIME_LINE_RE =
  /^\s*((?:\d{1,2}:)?\d{2}:\d{2}[.,]\d{3})\s*-->\s*((?:\d{1,2}:)?\d{2}:\d{2}[.,]\d{3})/;
const HTML_TAG_RE = /<[^>]+>/g;

function parseTimestampMs(raw: string): number {
  const normalized = raw.trim().replace(",", ".");
  const parts = normalized.split(":");
  let hours = 0;
  let minutes = 0;
  let secPart = "0";

  if (parts.length === 3) {
    hours = Number(parts[0]);
    minutes = Number(parts[1]);
    secPart = parts[2];
  } else if (parts.length === 2) {
    minutes = Number(parts[0]);
    secPart = parts[1];
  }

  const [secondsStr, msStr = "0"] = secPart.split(".");
  const seconds = Number(secondsStr);
  const ms = Number(msStr.padEnd(3, "0").slice(0, 3));

  return ((hours * 60 + minutes) * 60 + seconds) * 1000 + ms;
}

export function formatDisplayTime(ms: number): string {
  const totalSec = Math.max(0, Math.floor(ms / 1000));
  const hours = Math.floor(totalSec / 3600);
  const minutes = Math.floor((totalSec % 3600) / 60);
  const seconds = totalSec % 60;
  const mm = String(minutes).padStart(2, "0");
  const ss = String(seconds).padStart(2, "0");
  return hours > 0 ? `${hours}:${mm}:${ss}` : `${mm}:${ss}`;
}

export function formatSrtTimestamp(ms: number): string {
  const clamped = Math.max(0, Math.round(ms));
  const hours = Math.floor(clamped / 3_600_000);
  const minutes = Math.floor((clamped % 3_600_000) / 60_000);
  const seconds = Math.floor((clamped % 60_000) / 1000);
  const millis = clamped % 1000;
  return `${String(hours).padStart(2, "0")}:${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")},${String(millis).padStart(3, "0")}`;
}

export function buildSrtFromCues(cues: SubtitleCue[]): string {
  return cues
    .map((cue, idx) => {
      const lines = [cue.zh, cue.en].filter(Boolean).join("\n");
      return `${idx + 1}\n${formatSrtTimestamp(cue.start)} --> ${formatSrtTimestamp(cue.end)}\n${lines}`;
    })
    .join("\n\n");
}

/**
 * 解析 SRT / WebVTT 字幕文字。
 * - 若有兩行以上，預設第一行為中文字幕、其餘合併為原文。
 * - 若只有一行，視為單語字幕顯示在主行。
 */
export function parseSubtitleText(content: string): SubtitleCue[] {
  const cleaned = content
    .replace(/^\uFEFF/, "")
    .replace(/\r\n/g, "\n")
    .replace(/\r/g, "\n")
    .trim();

  if (!cleaned) return [];

  const blocks = cleaned.split(/\n{2,}/);
  const cues: SubtitleCue[] = [];

  for (const block of blocks) {
    const lines = block
      .split("\n")
      .map((line) => line.trim())
      .filter(Boolean);

    if (lines.length === 0) continue;
    if (/^(WEBVTT|NOTE|STYLE|REGION)\b/.test(lines[0])) continue;

    const timeIdx = lines.findIndex((line) => line.includes("-->"));
    if (timeIdx === -1) continue;

    const match = TIME_LINE_RE.exec(lines[timeIdx]);
    if (!match) continue;

    const textLines = lines
      .slice(timeIdx + 1)
      .map((line) => line.replace(HTML_TAG_RE, "").trim())
      .filter(Boolean);

    if (textLines.length === 0) continue;

    const start = parseTimestampMs(match[1]);
    const end = parseTimestampMs(match[2]);

    if (textLines.length >= 2) {
      cues.push({
        id: cues.length + 1,
        start,
        end,
        zh: textLines[0],
        en: textLines.slice(1).join(" "),
      });
    } else {
      cues.push({
        id: cues.length + 1,
        start,
        end,
        zh: textLines[0],
      });
    }
  }

  return cues;
}

export const DEMO_VIDEO_URL = "https://www.youtube.com/watch?v=KrRD7r7y7NY";

export const DEMO_SUBTITLES: SubtitleCue[] = [
  {
    id: 1,
    start: 0,
    end: 5200,
    zh: "今天我們要聊的是：AI 代理工作流程如何在實際應用中大幅提升模型表現。",
    en: "Today I want to talk about how agentic workflows can dramatically improve AI performance in practice.",
  },
  {
    id: 2,
    start: 5200,
    end: 11000,
    zh: "過去大家習慣一次把提示詞丟給模型，直接要求它從頭到尾輸出最終答案。",
    en: "Most people are used to prompting a model once and asking it to generate the final answer from start to finish.",
  },
  {
    id: 3,
    start: 11000,
    end: 17500,
    zh: "這就像叫一個人寫文章時不能打草稿、也不能按退格鍵修改一樣困難。",
    en: "That is a bit like asking a human to write an essay from start to finish without ever using the backspace key.",
  },
  {
    id: 4,
    start: 17500,
    end: 24200,
    zh: "但如果改成反覆迭代的流程：先列大綱、查資料、寫初稿，再請模型自我檢查並修正。",
    en: "Instead, with an iterative workflow, we outline, search for information, draft, critique, and revise.",
  },
  {
    id: 5,
    start: 24200,
    end: 31000,
    zh: "結果往往能讓較輕量的模型，在許多任務上追平甚至超越更大規模的單次生成。",
    en: "This often lets a smaller model match or even outperform a much larger model used in a single pass.",
  },
  {
    id: 6,
    start: 31000,
    end: 38000,
    zh: "在 EchoSub 裡，你可以點擊右側任意一句直接跳轉時間軸，或拖曳這個雙語字幕框到喜歡的位置。",
    en: "In EchoSub, click any line in the transcript to jump straight to that timestamp, or drag this overlay anywhere.",
  },
];
