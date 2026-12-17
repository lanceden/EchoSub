"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowDownToLine,
  BookA,
  Check,
  Loader2,
  Pencil,
  RefreshCw,
  Search,
  Sparkles,
  Subtitles,
  X,
} from "lucide-react";
import {
  formatDisplayTime,
  type SubtitleCue,
  type SubtitleDisplayMode,
} from "../lib/subtitles";

interface Props {
  cues: SubtitleCue[];
  activeCueId: number | null;
  displayMode: SubtitleDisplayMode;
  isProcessing: boolean;
  progressText: string | null;
  progressPercent: number | null;
  canRetranslate?: boolean;
  retranslatingCueId?: number | null;
  glossaryCount?: number;
  emptyHint?: string;
  onSelectCue: (cue: SubtitleCue) => void;
  onUpdateCue?: (
    cueId: number,
    patch: { zh?: string; en?: string },
  ) => Promise<void> | void;
  onRetranslateCue?: (
    cueId: number,
    instruction?: string,
  ) => Promise<void> | void;
  onOpenGlossary?: () => void;
  /** 整份重新翻譯；只在目前任務可重翻時傳入 */
  onRetranslateAll?: () => void;
}

export default function TranscriptSidebar({
  cues,
  activeCueId,
  displayMode,
  isProcessing,
  progressText,
  progressPercent,
  canRetranslate = false,
  retranslatingCueId = null,
  glossaryCount = 0,
  emptyHint = "貼上影片網址、選擇或直接拖進本地影片即可開始。",
  onSelectCue,
  onUpdateCue,
  onRetranslateCue,
  onOpenGlossary,
  onRetranslateAll,
}: Props) {
  const [query, setQuery] = useState("");
  const [autoScroll, setAutoScroll] = useState(true);
  // 記住正在編輯的 cue 物件本身而非編號：不同來源的句子編號會重複
  const [editingCue, setEditingCue] = useState<SubtitleCue | null>(null);
  const [draftZh, setDraftZh] = useState("");
  const [draftEn, setDraftEn] = useState("");
  const [retranslateHint, setRetranslateHint] = useState("");
  const confirmDialogRef = useRef<HTMLDialogElement | null>(null);
  const listContainerRef = useRef<HTMLDivElement | null>(null);
  const activeItemRef = useRef<HTMLDivElement | null>(null);

  // 該物件不在清單中代表字幕來源已切換（或該句已被改寫），取消編輯以免舊草稿寫進別的句子。
  // 串流新增 cue 會保留既有物件，不會打斷編輯。
  if (editingCue && !cues.includes(editingCue)) {
    setEditingCue(null);
    setRetranslateHint("");
  }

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
    const container = listContainerRef.current;
    const item = activeItemRef.current;
    if (
      !autoScroll ||
      !container ||
      !item ||
      query.trim() ||
      editingCue !== null
    ) {
      return;
    }

    const containerRect = container.getBoundingClientRect();
    const itemRect = item.getBoundingClientRect();

    if (itemRect.top < containerRect.top) {
      container.scrollTo({
        top: Math.max(
          0,
          container.scrollTop - (containerRect.top - itemRect.top) - 8,
        ),
        behavior: "smooth",
      });
    } else if (itemRect.bottom > containerRect.bottom) {
      container.scrollTo({
        top:
          container.scrollTop + (itemRect.bottom - containerRect.bottom) + 8,
        behavior: "smooth",
      });
    }
  }, [activeCueId, autoScroll, query, editingCue]);

  const startEditing = (cue: SubtitleCue) => {
    // 重翻中的句子稍後會被換掉，此時開編輯只會讓草稿遺失
    if (cue.id === retranslatingCueId) return;
    setEditingCue(cue);
    setDraftZh(cue.zh ?? "");
    setDraftEn(cue.en ?? "");
    setRetranslateHint("");
  };

  const cancelEditing = () => {
    setEditingCue(null);
    setRetranslateHint("");
  };

  const handleSaveEdit = async (cueId: number) => {
    if (!onUpdateCue) {
      cancelEditing();
      return;
    }
    const target = editingCue;
    await onUpdateCue(cueId, {
      zh: draftZh.trim(),
      en: draftEn.trim(),
    });
    // 等待期間使用者可能已改編輯別句，只關閉原本那一個
    setEditingCue((current) => (current === target ? null : current));
  };

  const handleRetranslateInsideEdit = async (cueId: number) => {
    if (!onRetranslateCue) return;
    const target = editingCue;
    await onRetranslateCue(cueId, retranslateHint.trim() || undefined);
    setEditingCue((current) => (current === target ? null : current));
  };

  return (
    <div className="relative h-[460px] lg:h-full">
      <aside className="flex h-full flex-col overflow-hidden rounded-xl border border-white/[0.06] bg-[#242736]/75 lg:absolute lg:inset-0">
        <div className="shrink-0 space-y-2.5 border-b border-white/[0.06] p-3.5">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-sm font-medium text-zinc-100">
              <Subtitles className="h-4 w-4 text-teal-400" />
              <span>雙語逐字稿</span>
              <span className="rounded-full bg-white/8 px-2 py-0.5 text-xs text-zinc-400">
                {cues.length} 句
              </span>
            </div>

            <div className="flex items-center gap-1.5">
              {onRetranslateAll && (
                <button
                  type="button"
                  onClick={() => confirmDialogRef.current?.showModal()}
                  className="flex items-center gap-1 rounded-md border border-white/10 bg-white/5 px-2 py-1 text-xs text-zinc-300 transition hover:border-teal-400/40 hover:bg-white/10 hover:text-white"
                  title="用目前的翻譯引擎整份重新翻譯，完成後取代舊翻譯"
                >
                  <RefreshCw className="h-3 w-3 text-teal-400" />
                  重新翻譯
                </button>
              )}

              {onOpenGlossary && (
                <button
                  type="button"
                  onClick={onOpenGlossary}
                  className="flex items-center gap-1 rounded-md border border-white/10 bg-white/5 px-2 py-1 text-xs text-zinc-300 transition hover:border-teal-400/40 hover:bg-white/10 hover:text-white"
                  title="設定專有名詞詞彙表（Glossary）"
                >
                  <BookA className="h-3 w-3 text-teal-400" />
                  詞彙表
                  {glossaryCount > 0 && (
                    <span className="rounded-full bg-teal-500/20 px-1.5 text-[10px] text-teal-300">
                      {glossaryCount}
                    </span>
                  )}
                </button>
              )}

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
          </div>

          <div className="relative">
            <Search className="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-zinc-500" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="搜尋中文或英文關鍵字..."
              className="w-full rounded-lg border border-white/[0.08] bg-[#161822] py-1.5 pr-7 pl-8 text-xs text-[#e4e6f0] placeholder:text-[#686d82] focus:border-teal-400/50 focus:outline-none select-text"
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
        </div>

        <div
          ref={listContainerRef}
          className="min-h-0 flex-1 space-y-1 overflow-y-auto p-2 select-text"
        >
          {filteredCues.length === 0 ? (
            <div className="flex h-full flex-col items-center justify-center px-6 text-center text-xs text-zinc-500 space-y-1.5">
              <p className="text-zinc-400">
                {cues.length === 0
                  ? "尚無字幕內容"
                  : "找不到符合關鍵字的字幕"}
              </p>
              {cues.length === 0 && <p>{emptyHint}</p>}
            </div>
          ) : (
            filteredCues.map((cue) => {
              const isActive = cue.id === activeCueId;
              const isEditing = editingCue === cue;
              const isRetranslating = retranslatingCueId === cue.id;

              if (isEditing) {
                return (
                  <div
                    key={cue.id}
                    ref={isActive ? activeItemRef : null}
                    className="rounded-xl border border-teal-400/50 bg-zinc-950/90 p-3 space-y-2.5"
                  >
                    <div className="flex items-center justify-between">
                      <span className="rounded bg-teal-400/20 px-1.5 py-0.5 font-mono text-[11px] text-teal-300">
                        {formatDisplayTime(cue.start)} · 編輯第 {cue.id} 句
                      </span>
                      <button
                        type="button"
                        onClick={cancelEditing}
                        className="rounded p-1 text-zinc-400 hover:bg-white/10 hover:text-white"
                        title="取消編輯 (Esc)"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    </div>

                    <div className="space-y-1.5">
                      <label className="block text-[11px] text-zinc-400">
                        譯文（中文）
                      </label>
                      <textarea
                        value={draftZh}
                        onChange={(e) => setDraftZh(e.target.value)}
                        rows={2}
                        autoFocus
                        onKeyDown={(e) => {
                          if (e.key === "Escape") {
                            e.preventDefault();
                            cancelEditing();
                          } else if (
                            e.key === "Enter" &&
                            (e.ctrlKey || e.metaKey)
                          ) {
                            e.preventDefault();
                            void handleSaveEdit(cue.id);
                          }
                        }}
                        className="w-full rounded-lg border border-white/15 bg-zinc-900 px-2.5 py-1.5 text-xs text-white focus:border-teal-400/60 focus:outline-none"
                      />
                    </div>

                    <div className="space-y-1.5">
                      <label className="block text-[11px] text-zinc-400">
                        原文
                      </label>
                      <input
                        type="text"
                        value={draftEn}
                        onChange={(e) => setDraftEn(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === "Escape") {
                            e.preventDefault();
                            cancelEditing();
                          }
                        }}
                        className="w-full rounded-lg border border-white/10 bg-zinc-900 px-2.5 py-1.5 text-xs text-zinc-300 focus:border-teal-400/60 focus:outline-none"
                      />
                    </div>

                    {canRetranslate && onRetranslateCue && (
                      <div className="flex items-center gap-1.5 pt-0.5">
                        <input
                          type="text"
                          value={retranslateHint}
                          onChange={(e) => setRetranslateHint(e.target.value)}
                          placeholder="選填重翻提示（如：更口語、保留專有名詞）"
                          className="min-w-0 flex-1 rounded-lg border border-white/10 bg-zinc-900 px-2 py-1 text-[11px] text-zinc-200 placeholder:text-zinc-500 focus:border-teal-400/60 focus:outline-none"
                        />
                        <button
                          type="button"
                          disabled={isRetranslating}
                          onClick={() =>
                            void handleRetranslateInsideEdit(cue.id)
                          }
                          className="flex shrink-0 items-center gap-1 rounded-lg border border-teal-400/30 bg-teal-500/15 px-2.5 py-1 text-[11px] font-medium text-teal-200 transition hover:bg-teal-500/25 disabled:opacity-50"
                        >
                          {isRetranslating ? (
                            <Loader2 className="h-3 w-3 animate-spin" />
                          ) : (
                            <Sparkles className="h-3 w-3" />
                          )}
                          AI 重翻
                        </button>
                      </div>
                    )}

                    <div className="flex items-center justify-end gap-1.5 pt-1">
                      <button
                        type="button"
                        onClick={cancelEditing}
                        className="rounded-lg border border-white/10 bg-white/5 px-2.5 py-1 text-[11px] text-zinc-300 hover:bg-white/10"
                      >
                        取消
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleSaveEdit(cue.id)}
                        className="flex items-center gap-1 rounded-lg bg-teal-500 px-2.5 py-1 text-[11px] font-semibold text-zinc-950 hover:bg-teal-400"
                      >
                        <Check className="h-3 w-3" />
                        儲存 (Ctrl+Enter)
                      </button>
                    </div>
                  </div>
                );
              }

              return (
                <div
                  key={cue.id}
                  ref={isActive ? activeItemRef : null}
                  onClick={() => onSelectCue(cue)}
                  onDoubleClick={(e) => {
                    if (!onUpdateCue) return;
                    e.stopPropagation();
                    startEditing(cue);
                  }}
                  role="button"
                  tabIndex={0}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      onSelectCue(cue);
                    }
                  }}
                  className={`group relative flex w-full cursor-pointer items-start gap-2.5 rounded-xl px-3 py-2.5 text-left transition ${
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

                  <div className="min-w-0 flex-1 space-y-0.5 pr-12">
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

                  {(onUpdateCue || (canRetranslate && onRetranslateCue)) && (
                    <div
                      className={`absolute top-2 right-2 flex items-center gap-0.5 transition ${
                        isRetranslating
                          ? "opacity-100"
                          : "opacity-0 group-hover:opacity-100"
                      }`}
                      onClick={(e) => e.stopPropagation()}
                    >
                      {onUpdateCue && (
                        <button
                          type="button"
                          onClick={() => startEditing(cue)}
                          title="編輯這一句（或雙擊此列）"
                          className="rounded-md bg-zinc-900/90 p-1 text-zinc-400 ring-1 ring-white/10 transition hover:text-white"
                        >
                          <Pencil className="h-3 w-3" />
                        </button>
                      )}
                      {canRetranslate && onRetranslateCue && (
                        <button
                          type="button"
                          disabled={isRetranslating}
                          onClick={() => void onRetranslateCue(cue.id)}
                          title="使用目前模型與詞彙表重翻這一句"
                          className="rounded-md bg-zinc-900/90 p-1 text-zinc-400 ring-1 ring-white/10 transition hover:text-teal-300 disabled:opacity-60"
                        >
                          <RefreshCw
                            className={`h-3 w-3 ${isRetranslating ? "animate-spin text-teal-400" : ""}`}
                          />
                        </button>
                      )}
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>

        {(isProcessing || progressText) && (
          <div className="shrink-0 border-t border-white/[0.06] px-3.5 py-2.5">
            <div className="space-y-1.5 rounded-lg bg-[#161822]/85 px-2.5 py-2 text-xs">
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
          </div>
        )}
      </aside>

      {onRetranslateAll && (
        // 原生 <dialog> 顯示在最上層，不受側欄的裁切影響，Esc 也能直接關閉
        <dialog
          ref={confirmDialogRef}
          aria-labelledby="retranslate-title"
          onKeyDown={(e) => e.stopPropagation()}
          onClick={(e) => {
            if (e.target === e.currentTarget) e.currentTarget.close();
          }}
          className="m-auto w-[min(24rem,calc(100vw-2rem))] rounded-2xl border border-white/10 bg-[#1a1b26] p-0 text-zinc-100 shadow-2xl backdrop:bg-black/75 backdrop:backdrop-blur-sm"
        >
          <form method="dialog" className="space-y-4 p-5">
            <div className="flex items-center gap-2">
              <RefreshCw className="h-4 w-4 text-teal-400" />
              <h2 id="retranslate-title" className="text-sm font-semibold">
                重新翻譯整份字幕？
              </h2>
            </div>
            <p className="text-xs leading-relaxed text-zinc-400">
              會用目前的翻譯引擎與詞彙表重翻，完成後取代舊翻譯。手動修改過的句子也會被取代。
            </p>
            <div className="flex justify-end gap-2">
              <button
                type="submit"
                autoFocus
                className="rounded-lg border border-white/10 bg-white/5 px-3 py-1.5 text-xs text-zinc-300 transition hover:bg-white/10"
              >
                取消
              </button>
              <button
                type="submit"
                onClick={onRetranslateAll}
                className="rounded-lg bg-teal-500 px-3.5 py-1.5 text-xs font-semibold text-zinc-950 transition hover:bg-teal-400"
              >
                重新翻譯
              </button>
            </div>
          </form>
        </dialog>
      )}
    </div>
  );
}
