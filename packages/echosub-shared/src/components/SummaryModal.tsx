"use client";

import { useEffect, useState } from "react";
import {
  AlertTriangle,
  Check,
  Copy,
  Download,
  FileText,
  Loader2,
  RefreshCw,
  Sparkles,
  X,
} from "lucide-react";
import {
  buildMarkdownNotes,
  formatDisplayTime,
  type MarkdownChapter,
  type SubtitleCue,
} from "../lib/subtitles";

export interface JobSummaryData {
  job_id: string;
  summary_md: string;
  chapters: MarkdownChapter[];
  backend_name: string;
  model_name: string;
  created_at: number;
  updated_at: number;
}

interface Props {
  open: boolean;
  onClose: () => void;
  apiBaseUrl: string;
  jobId: string | null;
  jobTitle: string;
  sourceUrl?: string | null;
  cues: SubtitleCue[];
  backendType?: string;
  modelName?: string | null;
  onSeek: (seconds: number) => void;
  onExportMarkdown?: (
    content: string,
    defaultFilename: string,
  ) => Promise<void> | void;
}

export default function SummaryModal({
  open,
  onClose,
  apiBaseUrl,
  jobId,
  jobTitle,
  sourceUrl,
  cues,
  backendType,
  modelName,
  onSeek,
  onExportMarkdown,
}: Props) {
  const [summary, setSummary] = useState<JobSummaryData | null>(null);
  const [loading, setLoading] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [includeTranscript, setIncludeTranscript] = useState(true);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  useEffect(() => {
    if (!open || !jobId) {
      setSummary(null);
      setError(null);
      return;
    }

    let cancelled = false;
    async function loadSummary() {
      setLoading(true);
      setError(null);
      try {
        const res = await fetch(`${apiBaseUrl}/jobs/${jobId}/summary`, {
          cache: "no-store",
        });
        if (!res.ok) {
          throw new Error(`HTTP ${res.status}`);
        }
        const data = (await res.json()) as { summary?: JobSummaryData | null };
        if (cancelled) return;
        setSummary(data.summary ?? null);
      } catch (err) {
        if (cancelled) return;
        setError(
          `讀取章節筆記失敗：${err instanceof Error ? err.message : "無法連線後端"}`,
        );
      } finally {
        if (!cancelled) setLoading(false);
      }
    }

    void loadSummary();
    return () => {
      cancelled = true;
    };
  }, [open, jobId, apiBaseUrl]);

  if (!open) return null;

  const handleGenerate = async (force: boolean) => {
    if (!jobId || cues.length === 0) return;
    setGenerating(true);
    setError(null);
    try {
      const res = await fetch(`${apiBaseUrl}/jobs/${jobId}/summary`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ force }),
      });
      if (!res.ok) {
        const errBody = await res.json().catch(() => ({}));
        throw new Error(errBody.detail || `HTTP ${res.status}`);
      }
      const data = (await res.json()) as { summary: JobSummaryData };
      setSummary(data.summary);
    } catch (err) {
      setError(
        `生成 AI 章節筆記失敗：${err instanceof Error ? err.message : "未知錯誤"}`,
      );
    } finally {
      setGenerating(false);
    }
  };

  const buildCurrentMarkdown = () =>
    buildMarkdownNotes({
      title: jobTitle || "EchoSub 影片筆記",
      sourceUrl,
      summaryMd: summary?.summary_md,
      chapters: summary?.chapters ?? [],
      cues,
      includeTranscript,
    });

  const handleCopyMarkdown = async () => {
    const md = buildCurrentMarkdown();
    try {
      await navigator.clipboard.writeText(md);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      setError("無法寫入剪貼簿，請改用「匯出 .md」下載檔案。");
    }
  };

  const handleExport = async () => {
    const md = buildCurrentMarkdown();
    const safeName = (jobTitle || "echosub-notes")
      .replace(/[\\/:*?"<>|]+/g, "_")
      .slice(0, 60);
    const filename = `${safeName || "echosub-notes"}.md`;

    if (onExportMarkdown) {
      await onExportMarkdown(md, filename);
      return;
    }

    const blob = new Blob([md], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    a.click();
    URL.revokeObjectURL(url);
  };

  const isLocalBackend = backendType === "local";

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="flex max-h-[86vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-white/10 bg-[#121520] text-[#e6e9f2] shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-white/[0.08] px-5 py-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-500/20 text-indigo-300">
              <FileText className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-sm font-semibold text-white">
                AI 章節大綱與筆記
              </h2>
              <p className="max-w-md truncate text-xs text-[#8d94ad]">
                {jobTitle || "目前影片"}
                {modelName ? ` · ${modelName}` : ""}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-[#8d94ad] transition hover:bg-white/[0.08] hover:text-white"
            aria-label="關閉"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 space-y-4 overflow-y-auto px-5 py-4">
          {isLocalBackend && (
            <div className="flex items-start gap-2.5 rounded-xl border border-amber-400/25 bg-amber-500/10 px-3.5 py-2.5 text-xs text-amber-200">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-300" />
              <span>
                目前為本地翻譯模型，摘要品質可能不佳，建議切換至雲端或 Ollama 等通用模型。
              </span>
            </div>
          )}

          {!jobId && (
            <div className="rounded-xl border border-white/[0.08] bg-white/[0.03] p-5 text-center text-xs text-[#9aa1b8]">
              目前為範例或離線預覽模式，無法呼叫後端生成 AI 章節。仍可直接匯出下方逐字稿為 Markdown 筆記。
            </div>
          )}

          {error && (
            <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-3.5 py-2.5 text-xs text-rose-200">
              {error}
            </div>
          )}

          {loading ? (
            <div className="flex items-center justify-center gap-2 py-12 text-xs text-[#9aa1b8]">
              <Loader2 className="h-4 w-4 animate-spin text-indigo-400" />
              讀取已保存的章節筆記中…
            </div>
          ) : summary ? (
            <div className="space-y-4">
              {summary.summary_md && (
                <div className="rounded-xl border border-white/[0.08] bg-white/[0.03] p-4">
                  <div className="mb-1.5 flex items-center justify-between">
                    <span className="text-xs font-semibold text-indigo-300">
                      核心重點摘要
                    </span>
                    <span className="text-[11px] text-[#7f869e]">
                      {summary.backend_name} / {summary.model_name}
                    </span>
                  </div>
                  <p className="whitespace-pre-line text-sm leading-relaxed text-[#dbe0f0]">
                    {summary.summary_md}
                  </p>
                </div>
              )}

              {summary.chapters.length > 0 && (
                <div className="space-y-2.5">
                  <div className="text-xs font-semibold text-[#b8bfd6]">
                    章節大綱（點擊時間戳記可跳轉播放）
                  </div>
                  {summary.chapters.map((chapter, idx) => (
                    <div
                      key={`${chapter.start_ms}-${idx}`}
                      className="rounded-xl border border-white/[0.08] bg-white/[0.02] p-3.5 transition hover:border-indigo-400/30 hover:bg-white/[0.04]"
                    >
                      <button
                        type="button"
                        onClick={() => onSeek(chapter.start_ms / 1000)}
                        className="flex w-full items-center gap-2.5 text-left"
                      >
                        <span className="rounded-md border border-indigo-400/30 bg-indigo-500/15 px-2 py-0.5 font-mono text-[11px] font-medium text-indigo-300">
                          {formatDisplayTime(chapter.start_ms)}
                        </span>
                        <span className="text-sm font-semibold text-white hover:text-indigo-200">
                          {chapter.title}
                        </span>
                      </button>
                      {chapter.bullets && chapter.bullets.length > 0 && (
                        <ul className="mt-2 list-disc space-y-1 pl-5 text-xs leading-relaxed text-[#b8bfd6]">
                          {chapter.bullets.map((b, bIdx) => (
                            <li key={bIdx}>{b}</li>
                          ))}
                        </ul>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          ) : jobId ? (
            <div className="flex flex-col items-center justify-center gap-3 rounded-xl border border-dashed border-white/[0.12] bg-white/[0.02] py-10 text-center">
              <Sparkles className="h-7 w-7 text-indigo-400" />
              <div className="space-y-1">
                <p className="text-sm font-medium text-white">
                  尚未生成此影片的 AI 章節大綱
                </p>
                <p className="text-xs text-[#8d94ad]">
                  將使用目前設定的模型整理重點摘要與可點擊時間戳記章節。
                </p>
              </div>
              <button
                type="button"
                disabled={generating || cues.length === 0}
                onClick={() => void handleGenerate(false)}
                className="flex items-center gap-2 rounded-xl bg-indigo-500 px-4 py-2 text-xs font-semibold text-white transition hover:bg-indigo-400 disabled:opacity-50"
              >
                {generating ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Sparkles className="h-3.5 w-3.5" />
                )}
                {generating ? "正在整理章節與筆記…" : "生成 AI 章節與筆記"}
              </button>
            </div>
          ) : null}
        </div>

        {/* Footer */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-white/[0.08] px-5 py-3.5">
          <label className="flex cursor-pointer items-center gap-2 text-xs text-[#9aa1b8]">
            <input
              type="checkbox"
              checked={includeTranscript}
              onChange={(e) => setIncludeTranscript(e.target.checked)}
              className="rounded border-white/20 bg-white/5 text-indigo-500"
            />
            匯出／複製時附上完整雙語逐字稿
          </label>

          <div className="flex items-center gap-2">
            {jobId && summary && (
              <button
                type="button"
                disabled={generating || cues.length === 0}
                onClick={() => void handleGenerate(true)}
                className="flex items-center gap-1.5 rounded-lg border border-white/10 bg-white/[0.04] px-3 py-1.5 text-xs text-[#c8cce0] transition hover:bg-white/[0.08] disabled:opacity-40"
              >
                {generating ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <RefreshCw className="h-3.5 w-3.5" />
                )}
                重新生成
              </button>
            )}
            <button
              type="button"
              disabled={cues.length === 0 && !summary}
              onClick={() => void handleCopyMarkdown()}
              className="flex items-center gap-1.5 rounded-lg border border-white/10 bg-white/[0.04] px-3 py-1.5 text-xs text-[#c8cce0] transition hover:bg-white/[0.08] disabled:opacity-40"
            >
              {copied ? (
                <Check className="h-3.5 w-3.5 text-emerald-400" />
              ) : (
                <Copy className="h-3.5 w-3.5" />
              )}
              {copied ? "已複製" : "複製 Markdown"}
            </button>
            <button
              type="button"
              disabled={cues.length === 0 && !summary}
              onClick={() => void handleExport()}
              className="flex items-center gap-1.5 rounded-lg border border-indigo-400/30 bg-indigo-500/15 px-3 py-1.5 text-xs font-medium text-indigo-300 transition hover:bg-indigo-500/25 disabled:opacity-40"
            >
              <Download className="h-3.5 w-3.5" />
              匯出 .md 筆記
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
