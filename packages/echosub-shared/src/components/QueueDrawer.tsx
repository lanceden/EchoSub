"use client";

import { useCallback, useEffect, useState } from "react";
import {
  CheckCircle2,
  Clock,
  FileText,
  FolderPlus,
  ListVideo,
  Loader2,
  Play,
  Plus,
  RotateCcw,
  Trash2,
  X,
  XCircle,
} from "lucide-react";

export interface QueueItemData {
  item_id: string;
  batch_id: string;
  position: number;
  kind: "url" | "media_path" | "media_upload";
  source_value: string;
  title: string;
  source_lang: string;
  target_lang: string;
  status: "pending" | "running" | "done" | "error" | "cancelled";
  job_id: string | null;
  error: string | null;
  summary_status: "" | "done" | "error";
  job_stage?: string | null;
  job_message?: string | null;
  translated_count?: number;
  total?: number | null;
  created_at: number;
  updated_at: number;
}

interface Props {
  open: boolean;
  onClose: () => void;
  apiBaseUrl: string;
  activeJobId: string | null;
  onSelectJob: (jobId: string, title: string) => void;
  onEnqueueLocalFiles?: () => Promise<void> | void;
  localFilesLabel?: string;
}

export default function QueueDrawer({
  open,
  onClose,
  apiBaseUrl,
  activeJobId,
  onSelectJob,
  onEnqueueLocalFiles,
  localFilesLabel = "加入多個本地檔案",
}: Props) {
  const [items, setItems] = useState<QueueItemData[]>([]);
  const [loading, setLoading] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [playlistUrl, setPlaylistUrl] = useState("");
  const [error, setError] = useState<string | null>(null);

  const fetchQueue = useCallback(async () => {
    try {
      const res = await fetch(`${apiBaseUrl}/queue`, { cache: "no-store" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = (await res.json()) as { items?: QueueItemData[] };
      setItems(data.items ?? []);
    } catch (err) {
      setError(
        `讀取佇列失敗：${err instanceof Error ? err.message : "無法連線後端"}`,
      );
    }
  }, [apiBaseUrl]);

  useEffect(() => {
    if (!open) return;
    setLoading(true);
    setError(null);
    void fetchQueue().finally(() => setLoading(false));

    const timer = window.setInterval(() => {
      void fetchQueue();
    }, 2500);

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);

    return () => {
      window.clearInterval(timer);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [open, fetchQueue, onClose]);

  if (!open) return null;

  const handleEnqueuePlaylist = async (e: React.FormEvent) => {
    e.preventDefault();
    const url = playlistUrl.trim();
    if (!url) return;
    setSubmitting(true);
    setError(null);
    try {
      const res = await fetch(`${apiBaseUrl}/queue/playlist`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || `HTTP ${res.status}`);
      }
      setPlaylistUrl("");
      await fetchQueue();
    } catch (err) {
      setError(
        `加入播放清單失敗：${err instanceof Error ? err.message : "未知錯誤"}`,
      );
    } finally {
      setSubmitting(false);
    }
  };

  const handleRetry = async (itemId: string) => {
    setError(null);
    try {
      const res = await fetch(`${apiBaseUrl}/queue/${itemId}/retry`, {
        method: "POST",
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      await fetchQueue();
    } catch (err) {
      setError(
        `重試失敗：${err instanceof Error ? err.message : "未知錯誤"}`,
      );
    }
  };

  const handleDelete = async (itemId: string) => {
    setError(null);
    try {
      const res = await fetch(`${apiBaseUrl}/queue/${itemId}`, {
        method: "DELETE",
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      await fetchQueue();
    } catch (err) {
      setError(
        `移除項目失敗：${err instanceof Error ? err.message : "未知錯誤"}`,
      );
    }
  };

  const handleClearCompleted = async () => {
    setError(null);
    try {
      const res = await fetch(`${apiBaseUrl}/queue/completed`, {
        method: "DELETE",
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      await fetchQueue();
    } catch (err) {
      setError(
        `清除已完成項目失敗：${err instanceof Error ? err.message : "未知錯誤"}`,
      );
    }
  };

  const doneCount = items.filter((i) => i.status === "done").length;

  return (
    <div
      className="fixed inset-x-0 bottom-0 z-50 flex justify-end bg-black/60 backdrop-blur-sm"
      // 避開桌面版的視窗控制列（titleBarOverlay）；網頁版沒有此變數，退回 0
      style={{ top: "env(titlebar-area-height, 0px)" }}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="flex h-full w-full max-w-md flex-col border-l border-white/10 bg-[#111420] text-[#e6e9f2] shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-white/[0.08] px-5 py-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-teal-500/20 text-teal-300">
              <ListVideo className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-sm font-semibold text-white">批次翻譯佇列</h2>
              <p className="text-xs text-[#8d94ad]">
                已完成 {doneCount} / {items.length} 項（互動任務優先執行）
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-[#8d94ad] transition hover:bg-white/[0.08] hover:text-white"
            aria-label="關閉佇列"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Add Controls */}
        <div className="space-y-2.5 border-b border-white/[0.08] px-5 py-3.5">
          <form onSubmit={handleEnqueuePlaylist} className="flex gap-2">
            <input
              type="url"
              value={playlistUrl}
              onChange={(e) => setPlaylistUrl(e.target.value)}
              placeholder="貼上 YouTube 播放清單或影片網址..."
              className="flex-1 rounded-lg border border-white/10 bg-[#0c0e17] px-3 py-1.5 text-xs text-white placeholder-[#68708a] outline-none focus:border-teal-400/60"
            />
            <button
              type="submit"
              disabled={submitting || !playlistUrl.trim()}
              className="flex items-center gap-1 rounded-lg bg-teal-500 px-3 py-1.5 text-xs font-semibold text-slate-950 transition hover:bg-teal-400 disabled:opacity-50"
            >
              {submitting ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Plus className="h-3.5 w-3.5" />
              )}
              加入
            </button>
          </form>

          <div className="flex items-center justify-between gap-2">
            {onEnqueueLocalFiles ? (
              <button
                type="button"
                onClick={() => void onEnqueueLocalFiles()}
                className="flex items-center gap-1.5 rounded-lg border border-white/10 bg-white/[0.04] px-3 py-1.5 text-xs text-[#c8cce0] transition hover:bg-white/[0.08]"
              >
                <FolderPlus className="h-3.5 w-3.5 text-teal-300" />
                {localFilesLabel}
              </button>
            ) : (
              <span />
            )}
            {items.some((i) =>
              ["done", "error", "cancelled"].includes(i.status),
            ) && (
              <button
                type="button"
                onClick={() => void handleClearCompleted()}
                className="text-xs text-[#8d94ad] transition hover:text-white"
              >
                清除已結束項目
              </button>
            )}
          </div>
        </div>

        {/* List */}
        <div className="flex-1 space-y-2.5 overflow-y-auto px-5 py-4">
          {error && (
            <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-200">
              {error}
            </div>
          )}

          {loading ? (
            <div className="flex items-center justify-center gap-2 py-12 text-xs text-[#8d94ad]">
              <Loader2 className="h-4 w-4 animate-spin text-teal-400" />
              載入佇列中…
            </div>
          ) : items.length === 0 ? (
            <div className="rounded-xl border border-dashed border-white/[0.1] bg-white/[0.02] p-6 text-center text-xs text-[#8d94ad]">
              目前佇列是空的。貼上 YouTube 播放清單網址或選擇多個本地影片即可在背景依序翻譯。
            </div>
          ) : (
            items.map((item) => {
              const isActive = Boolean(item.job_id && item.job_id === activeJobId);
              return (
                <div
                  key={item.item_id}
                  className={`rounded-xl border p-3 transition ${
                    isActive
                      ? "border-teal-400/40 bg-teal-500/10"
                      : "border-white/[0.08] bg-white/[0.02]"
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-1.5">
                        {item.status === "running" && (
                          <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-teal-400" />
                        )}
                        {item.status === "done" && (
                          <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
                        )}
                        {item.status === "pending" && (
                          <Clock className="h-3.5 w-3.5 shrink-0 text-[#8d94ad]" />
                        )}
                        {(item.status === "error" ||
                          item.status === "cancelled") && (
                          <XCircle className="h-3.5 w-3.5 shrink-0 text-rose-400" />
                        )}
                        <span className="truncate text-xs font-medium text-white">
                          {item.title || item.source_value}
                        </span>
                      </div>

                      <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-[#8d94ad]">
                        <span>
                          {item.status === "running"
                            ? item.job_message ||
                              `處理中 (${item.translated_count ?? 0}/${item.total ?? "?"})`
                            : item.status === "done"
                              ? `已完成 (${item.translated_count ?? 0} 句)`
                              : item.status === "pending"
                                ? "排隊中"
                                : item.status === "cancelled"
                                  ? "已取消"
                                  : item.error || "失敗"}
                        </span>

                        {item.summary_status === "done" && (
                          <span className="inline-flex items-center gap-1 rounded bg-purple-500/15 px-1.5 py-0.5 text-[10px] text-purple-300">
                            <FileText className="h-2.5 w-2.5" />
                            筆記就緒
                          </span>
                        )}
                        {item.summary_status === "error" && (
                          <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] text-amber-300">
                            筆記失敗
                          </span>
                        )}
                      </div>
                    </div>

                    <div className="flex shrink-0 items-center gap-1">
                      {item.job_id && (
                        <button
                          type="button"
                          onClick={() => {
                            onSelectJob(
                              item.job_id!,
                              item.title || item.source_value,
                            );
                            onClose();
                          }}
                          title="載入播放器觀看"
                          className="rounded-md p-1 text-teal-300 transition hover:bg-teal-500/20"
                        >
                          <Play className="h-3.5 w-3.5" />
                        </button>
                      )}
                      {(item.status === "error" ||
                        item.status === "cancelled") && (
                        <button
                          type="button"
                          onClick={() => void handleRetry(item.item_id)}
                          title="重試（支援斷點續譯）"
                          className="rounded-md p-1 text-[#c8cce0] transition hover:bg-white/10"
                        >
                          <RotateCcw className="h-3.5 w-3.5" />
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => void handleDelete(item.item_id)}
                        title={
                          item.status === "running" ? "停止任務" : "從佇列移除"
                        }
                        className="rounded-md p-1 text-[#8d94ad] transition hover:bg-rose-500/20 hover:text-rose-300"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                </div>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
}
