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

const KNOWN_MEDIA_OR_SUBTITLE_EXT_RE =
  /\.(mp4|webm|mkv|mov|m4v|avi|mp3|wav|m4a|flac|ogg|aac|srt|vtt|ass|ssa)$/i;

/**
 * 依據影片名稱或檔名產生安全的字幕預設檔名（保留原標題、移除不合法字元與已知副檔名）。
 */
export function buildDefaultSubtitleFilename(
  nameOrTitle: string | null | undefined,
  ext: string,
): string {
  const cleanExt = ext.replace(/^\.+/, "") || "srt";
  const raw = (nameOrTitle ?? "").trim();
  if (!raw || /^https?:\/\//i.test(raw)) {
    return `echosub-bilingual.${cleanExt}`;
  }
  const baseName = raw.split(/[\\/]/).pop() ?? raw;
  const withoutExt = baseName.replace(KNOWN_MEDIA_OR_SUBTITLE_EXT_RE, "");
  const sanitized = withoutExt
    .replace(/[<>:"/\\|?*\x00-\x1f]+/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .replace(/[. ]+$/, "")
    .slice(0, 180)
    .trim();
  return `${sanitized || "echosub-bilingual"}.${cleanExt}`;
}

export interface AssExportOptions {
  title?: string;
  displayMode?: SubtitleDisplayMode;
  fontScale?: SubtitleFontScale;
  playResX?: number;
  playResY?: number;
}

const ASS_FONT_SIZES: Record<SubtitleFontScale, { zh: number; en: number }> = {
  sm: { zh: 48, en: 34 },
  md: { zh: 58, en: 40 },
  lg: { zh: 68, en: 48 },
};

export function formatAssTimestamp(ms: number): string {
  const clamped = Math.max(0, Math.round(ms));
  const hours = Math.floor(clamped / 3_600_000);
  const minutes = Math.floor((clamped % 3_600_000) / 60_000);
  const seconds = Math.floor((clamped % 60_000) / 1000);
  const centis = Math.floor((clamped % 1000) / 10);
  return `${hours}:${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}.${String(centis).padStart(2, "0")}`;
}

function escapeAssText(text: string): string {
  return text
    .replace(/\r\n/g, "\n")
    .replace(/\r/g, "\n")
    .trim()
    .replace(/\{/g, "｛")
    .replace(/\}/g, "｝")
    .replace(/\n+/g, "\\N");
}

/**
 * 將雙語字幕匯出為 ASS（SubStation Alpha v4+）格式，保留「中上英下」雙樣式排版。
 */
export function buildAssFromCues(
  cues: SubtitleCue[],
  options: AssExportOptions = {},
): string {
  const title = (options.title || "EchoSub Bilingual Subtitles").replace(/[\r\n]+/g, " ");
  const displayMode = options.displayMode ?? "bilingual";
  const fontScale = options.fontScale ?? "md";
  const playResX = options.playResX ?? 1920;
  const playResY = options.playResY ?? 1080;
  const sizes = ASS_FONT_SIZES[fontScale];

  const header = [
    "[Script Info]",
    `Title: ${title}`,
    "ScriptType: v4.00+",
    "WrapStyle: 0",
    "ScaledBorderAndShadow: yes",
    `PlayResX: ${playResX}`,
    `PlayResY: ${playResY}`,
    "",
    "[V4+ Styles]",
    "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
    `Style: ZhTop,Microsoft JhengHei,${sizes.zh},&H00FFFFFF,&H000000FF,&H00141414,&H80000000,-1,0,0,0,100,100,0,0,1,2.6,1.2,2,48,48,44,1`,
    `Style: EnBottom,Arial,${sizes.en},&H00DCE6F0,&H000000FF,&H00141414,&H80000000,0,0,0,0,100,100,0,0,1,2.2,1.0,2,48,48,44,1`,
    "",
    "[Events]",
    "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
  ];

  const events: string[] = [];
  for (const cue of cues) {
    const zh = cue.zh ? escapeAssText(cue.zh) : "";
    const en = cue.en ? escapeAssText(cue.en) : "";

    let text = "";
    if (displayMode === "zh") {
      text = zh;
    } else if (displayMode === "en") {
      text = en ? `{\\rEnBottom}${en}` : "";
    } else {
      if (zh && en) {
        text = `${zh}\\N{\\rEnBottom}${en}`;
      } else if (zh) {
        text = zh;
      } else if (en) {
        text = `{\\rEnBottom}${en}`;
      }
    }

    if (!text) continue;
    const start = formatAssTimestamp(cue.start);
    const end = formatAssTimestamp(Math.max(cue.end, cue.start + 100));
    events.push(`Dialogue: 0,${start},${end},ZhTop,,0,0,0,,${text}`);
  }

  return [...header, ...events].join("\n");
}

export interface MarkdownChapter {
  title: string;
  start_ms: number;
  end_ms?: number;
  bullets?: string[];
}

export interface MarkdownNotesOptions {
  title?: string;
  sourceUrl?: string | null;
  summaryMd?: string;
  chapters?: MarkdownChapter[];
  cues?: SubtitleCue[];
  includeTranscript?: boolean;
}

/**
 * 將 AI 章節摘要與雙語逐字稿組合為 Markdown 筆記。
 */
export function buildMarkdownNotes(options: MarkdownNotesOptions): string {
  const sections: string[] = [];
  const heading = (options.title || "EchoSub 影片筆記").trim();
  sections.push(`# ${heading}`);

  if (options.sourceUrl) {
    sections.push(`- 來源：${options.sourceUrl}`);
  }

  if (options.summaryMd?.trim()) {
    sections.push(`## 重點摘要\n\n${options.summaryMd.trim()}`);
  }

  if (options.chapters && options.chapters.length > 0) {
    const chapterBlocks = options.chapters.map((chapter) => {
      const startLabel = formatDisplayTime(chapter.start_ms);
      const header = `### [${startLabel}] ${chapter.title.trim()}`;
      const bullets = (chapter.bullets ?? [])
        .map((b) => b.trim())
        .filter(Boolean)
        .map((b) => `- ${b}`)
        .join("\n");
      return bullets ? `${header}\n\n${bullets}` : header;
    });
    sections.push(`## 章節大綱\n\n${chapterBlocks.join("\n\n")}`);
  }

  if (options.includeTranscript && options.cues && options.cues.length > 0) {
    const lines = options.cues
      .map((cue) => {
        const ts = formatDisplayTime(cue.start);
        const body = [cue.zh?.trim(), cue.en?.trim()].filter(Boolean).join(" / ");
        return body ? `- **[${ts}]** ${body}` : "";
      })
      .filter(Boolean)
      .join("\n");
    if (lines) {
      sections.push(`## 雙語逐字稿\n\n${lines}`);
    }
  }

  return sections.join("\n\n");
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
    start: 680,
    end: 2800,
    zh: "請大家歡迎安德魯",
    en: "please welcome Andrew",
  },
  {
    id: 2,
    start: 2800,
    end: 13639,
    zh: "[掌聲]",
    en: "[Applause]",
  },
  {
    id: 3,
    start: 13639,
    end: 19039,
    zh: "謝謝，現在是開發者最好的時代，很高興回到",
    en: "in thank you it's such a good time to be a builder I'm excited to be back here at",
  },
  {
    id: 4,
    start: 19039,
    end: 25480,
    zh: "Snowflake Build，今天我想分享我認為 AI 最大的",
    en: "snowfake build what i' like to do today is share you where I think are some of ai's",
  },
  {
    id: 5,
    start: 25480,
    end: 30800,
    zh: "機會，你們可能聽過我說 AI 是新的電力",
    en: "biggest opportunities you may have heard me say that I think AI is the new electricity",
  },
  {
    id: 6,
    start: 30800,
    end: 35040,
    zh: "因為 AI 是像電力一樣的通用技術，如果我問你",
    en: "that's because a has a general purpose technology like electricity if I ask you",
  },
  {
    id: 7,
    start: 35040,
    end: 38960,
    zh: "電力有什麼用，很難回答，因為它可以用於",
    en: "what is electricity good for it's always hard to answer because it's good for so",
  },
  {
    id: 8,
    start: 38960,
    end: 45239,
    zh: "許多不同的事情，而新的 AI 技術正在創造巨大的機會，讓我們能建立以前",
    en: "many different things and new AI technology is creating a huge set of opportunities for us to build new",
  },
  {
    id: 9,
    start: 45239,
    end: 50320,
    zh: "不可能的應用，人們常問我，安德魯",
    en: "applications that weren't possible before people often ask me hey Andrew",
  },
  {
    id: 10,
    start: 50320,
    end: 56239,
    zh: "AI 最大的機會在哪裡，我認為這是 AI 技術堆疊，最底層是",
    en: "where are the biggest AI opportunities this is what I think of as the AI stack at the lowest level is the",
  },
  {
    id: 11,
    start: 56239,
    end: 60600,
    zh: "半導體，接著是雲端基礎設施，當然包括",
    en: "semiconductors and then on top of that lot of the cloud infr to including of",
  },
];
