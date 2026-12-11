"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowDownToLine, Loader2, Search, Subtitles, X } from "lucide-react";
import {
  formatDisplayTime,
  type SubtitleCue,
  type SubtitleDisplayMode,
} from "@/lib/subtitles";

interface Props {
  cues: SubtitleCue[];
  activeCueId: number | null;
  displayMode: SubtitleDisplayMode;
  isProcessing: boolean;
  progressText: string | null;
  progressPercent: number | null;
  onSelectCue: (cue: SubtitleCue) => void;
}

export default function TranscriptSidebar({
  cues,
  activeCueId,
  displayMode,
  isProcessing,
  progressText,
  progressPercent,
  onSelectCue,
}: Props) {
  const [query, setQuery] = useState("");
  const [autoScroll, setAutoScroll] = useState(true);
  const activeItemRef = useRef<HTMLButtonElement | null>(null);

  const filteredCues = useMemo(() => {
    const trimmed = query.trim().toLowerCase();
    if (!trimmed) return cues;
    return cues.filter(
      (cue) =>
        cue.zh?.toLowerCase().includes(trimmed) ||
        cue.en?.toLowerCase().includes(trimmed),
    );
  }, [cues, query]);

  useEffect(() => {
    if (!autoScroll || !activeItemRef.current || query.trim()) return;
    activeItemRef.current.scrollIntoView({
      behavior: "smooth",
      block: "nearest",
    });
  }, [activeCueId, autoScroll, query]);

  return (
    <div className="relative h-[460px] lg:h-full">
      <aside className="flex h-full flex-col overflow-hidden rounded-2xl border border-white/10 bg-zinc-900/60 backdrop-blur-md lg:absolute lg:inset-0">
      <div className="border-b border-white/10 p-3.5 space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-sm font-medium text-zinc-100">
            <Subtitles className="h-4 w-4 text-teal-400" />
            <span>雙語逐字稿</span>
            <span className="rounded-full bg-white/8 px-2 py-0.5 text-xs text-zinc-400">
              {cues.length} 句
            </span>
          </div>

          <button
            type="button"
            onClick={() => setAutoScroll((v) => !v)}
            className={`flex items-center gap-1 rounded-md px-2 py-1 text-xs transition ${
              autoScroll
                ? "bg-teal-500/15 text-teal-300 ring-1 ring-teal-500/30"
                : "text-zinc-400 hover:bg-white/5 hover:text-zinc-200"
            }`}
            title="播放時自動捲動到目前字幕"
          >
            <ArrowDownToLine className="h-3 w-3" />
            跟隨
          </button>
        </div>

        <div className="relative">
          <Search className="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-zinc-500" />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="搜尋中文或英文關鍵字..."
            className="w-full rounded-lg border border-white/10 bg-zinc-950/70 py-1.5 pr-7 pl-8 text-xs text-zinc-100 placeholder:text-zinc-500 focus:border-teal-500/60 focus:outline-none"
          />
          {query && (
            <button
              type="button"
              onClick={() => setQuery("")}
              className="absolute top-1/2 right-2 -translate-y-1/2 text-zinc-500 hover:text-zinc-200"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
        </div>

        {(isProcessing || progressText) && (
          <div className="space-y-1.5 rounded-lg bg-zinc-950/70 px-2.5 py-2 text-xs">
            <div className="flex items-start justify-between gap-2 text-zinc-300">
              <span className="flex min-w-0 flex-1 items-start gap-1.5">
                {isProcessing && (
                  <Loader2 className="mt-0.5 h-3.5 w-3.5 shrink-0 animate-spin text-teal-400" />
                )}
                <span className="break-words leading-relaxed">
                  {progressText}
                </span>
              </span>
              {progressPercent !== null && (
                <span className="mt-0.5 shrink-0 font-mono text-[11px] text-teal-300">
                  {progressPercent}%
                </span>
              )}
            </div>
            {progressPercent !== null && (
              <div className="h-1 w-full overflow-hidden rounded-full bg-white/10">
                <div
                  className="h-full rounded-full bg-teal-400 transition-all duration-300"
                  style={{ width: `${progressPercent}%` }}
                />
              </div>
            )}
          </div>
        )}
      </div>

      <div className="flex-1 overflow-y-auto p-2 space-y-1">
        {filteredCues.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center px-6 text-center text-xs text-zinc-500 space-y-1.5">
            <p className="text-zinc-400">
              {cues.length === 0
                ? "尚無字幕內容"
                : "找不到符合關鍵字的字幕"}
            </p>
            {cues.length === 0 && (
              <p>貼上 YouTube 網址或上傳影片／字幕檔即可開始。</p>
            )}
          </div>
        ) : (
          filteredCues.map((cue) => {
            const isActive = cue.id === activeCueId;
            return (
              <button
                key={cue.id}
                ref={isActive ? activeItemRef : null}
                type="button"
                onClick={() => onSelectCue(cue)}
                className={`group flex w-full items-start gap-2.5 rounded-xl px-3 py-2.5 text-left transition ${
                  isActive
                    ? "bg-teal-500/15 ring-1 ring-teal-400/40"
                    : "hover:bg-white/[0.04]"
                }`}
              >
                <span
                  className={`mt-0.5 shrink-0 rounded px-1.5 py-0.5 font-mono text-[11px] ${
                    isActive
                      ? "bg-teal-400/20 text-teal-300"
                      : "bg-white/5 text-zinc-500 group-hover:text-zinc-300"
                  }`}
                >
                  {formatDisplayTime(cue.start)}
                </span>

                <div className="min-w-0 flex-1 space-y-0.5">
                  {(displayMode === "bilingual" || displayMode === "zh") &&
                    cue.zh && (
                      <p
                        className={`text-sm leading-snug ${
                          isActive
                            ? "font-medium text-white"
                            : "text-zinc-200"
                        }`}
                      >
                        {cue.zh}
                      </p>
                    )}
                  {(displayMode === "bilingual" || displayMode === "en") &&
                    cue.en && (
                      <p className="text-xs leading-relaxed text-zinc-400">
                        {cue.en}
                      </p>
                    )}
                </div>
              </button>
            );
          })
        )}
      </div>
      </aside>
    </div>
  );
}
