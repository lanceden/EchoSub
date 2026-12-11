import { useEffect, useMemo, useState } from "react";
import {
  CheckCircle2,
  Clock,
  FileText,
  Film,
  Link2,
  Loader2,
  Play,
  Search,
  Trash2,
  X,
} from "lucide-react";

import { formatDisplayTime } from "@/lib/subtitles";

export interface HistoryJobSummary {
  job_id: string;
  kind: "youtube" | "media" | "srt";
  source_label: string;
  file_name: string;
  video_url?: string | null;
  media_path?: string | null;
  media_exists?: boolean;
  is_hls?: boolean;
  source_lang?: string;
  target_lang?: string;
  status: "running" | "done" | "error" | "cancelled";
  stage?: string;
  message?: string;
  total?: number | null;
  completed: number;
  can_resume?: boolean;
  last_position_ms?: number;
  created_at: number;
  updated_at: number;
}

interface Props {
  open: boolean;
  jobs: HistoryJobSummary[];
  loading: boolean;
  activeJobId: string | null;
  onClose: () => void;
  onRefresh: () => void;
  onSelectJob: (job: HistoryJobSummary) => void;
  onDeleteJob: (jobId: string) => void;
}

function formatDateTime(ts: number): string {
  if (!ts) return "";
  const d = new Date(ts * 1000);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getMonth() + 1}/${d.getDate()} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export default function HistoryDrawer({
  open,
  jobs,
  loading,
  activeJobId,
  onClose,
  onRefresh,
  onSelectJob,
  onDeleteJob,
}: Props) {
  const [query, setQuery] = useState("");
  const [onlyWithCues, setOnlyWithCues] = useState(true);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return jobs.filter((job) => {
      if (onlyWithCues && job.completed === 0 && job.status !== "running") {
        return false;
      }
      if (!q) return true;
      return (
        job.file_name.toLowerCase().includes(q) ||
        job.source_label.toLowerCase().includes(q)
      );
    });
  }, [jobs, query, onlyWithCues]);

  if (!open) return null;

  return (
    <div
      onClick={onClose}
      className="fixed inset-x-0 top-10 bottom-0 z-50 flex justify-end bg-black/55 backdrop-blur-xs"
    >
      <div
        className="flex h-full w-full max-w-md flex-col border-l border-t border-white/[0.08] bg-[#181a24]/98 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-white/[0.08] px-4 py-3.5">
          <div className="flex items-center gap-2">
            <Clock className="h-4 w-4 text-teal-400" />
            <h2 className="text-sm font-semibold text-white">
              翻譯歷史紀錄（SQLite）
            </h2>
            <span className="rounded-full bg-white/8 px-2 py-0.5 text-xs text-zinc-400">
              {filtered.length}
            </span>
          </div>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={onRefresh}
              className="rounded-lg border border-white/10 bg-white/5 px-2.5 py-1 text-xs text-zinc-300 transition hover:bg-white/10"
            >
              重新整理
            </button>
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg p-1.5 text-zinc-400 transition hover:bg-white/10 hover:text-white"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="space-y-2.5 border-b border-white/10 p-3.5">
          <div className="relative">
            <Search className="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-zinc-500" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="搜尋影片名稱或網址..."
              className="w-full rounded-lg border border-white/10 bg-zinc-900/90 py-1.5 pr-7 pl-8 text-xs text-zinc-100 placeholder:text-zinc-500 focus:border-teal-500/60 focus:outline-none"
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

          <label className="flex cursor-pointer items-center gap-2 text-xs text-zinc-400">
            <input
              type="checkbox"
              checked={onlyWithCues}
              onChange={(e) => setOnlyWithCues(e.target.checked)}
              className="accent-teal-400"
            />
            只顯示有字幕內容的紀錄（隱藏失敗／空任務）
          </label>
        </div>

        <div className="flex-1 overflow-y-auto p-3 space-y-2">
          {loading ? (
            <div className="flex h-40 items-center justify-center gap-2 text-xs text-zinc-400">
              <Loader2 className="h-4 w-4 animate-spin text-teal-400" />
              載入歷史紀錄中...
            </div>
          ) : filtered.length === 0 ? (
            <div className="flex h-40 flex-col items-center justify-center text-center text-xs text-zinc-500 space-y-1">
              <p className="text-zinc-400">目前沒有符合條件的歷史紀錄</p>
              <p>翻譯過的影片名稱與雙語字幕都會自動儲存在本機 SQLite。</p>
            </div>
          ) : (
            filtered.map((job) => {
              const isCurrent = job.job_id === activeJobId;
              const isUrl = job.source_label.startsWith("http");
              const Icon =
                job.kind === "srt"
                  ? FileText
                  : isUrl || job.kind === "youtube"
                    ? Link2
                    : Film;

              return (
                <div
                  key={job.job_id}
                  className={`group rounded-xl border p-3 transition ${
                    isCurrent
                      ? "border-teal-400/50 bg-teal-500/10"
                      : "border-white/10 bg-zinc-900/60 hover:border-white/20 hover:bg-zinc-900"
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <button
                      type="button"
                      onClick={() => onSelectJob(job)}
                      title={
                        isUrl && job.file_name !== job.source_label
                          ? `${job.file_name}\n${job.source_label}`
                          : job.file_name || job.source_label
                      }
                      className="min-w-0 flex-1 text-left space-y-1"
                    >
                      <div className="flex items-center gap-1.5">
                        <Icon className="h-3.5 w-3.5 shrink-0 text-teal-400" />
                        <span className="truncate text-xs font-medium text-zinc-100">
                          {job.file_name || job.source_label}
                        </span>
                      </div>

                      <div className="flex flex-wrap items-center gap-2 text-[11px] text-zinc-400">
                        {job.status === "done" ? (
                          <span className="inline-flex items-center gap-1 text-emerald-400">
                            <CheckCircle2 className="h-3 w-3" />
                            已完成 · {job.completed} 句
                          </span>
                        ) : job.status === "running" ? (
                          <span className="inline-flex items-center gap-1 text-teal-300">
                            <Loader2 className="h-3 w-3 animate-spin" />
                            翻譯中 · {job.completed}/{job.total ?? "?"}
                          </span>
                        ) : (
                          <span className="text-amber-300">
                            {job.can_resume ? "可續譯" : "已停止"} ·{" "}
                            {job.completed}/{job.total ?? job.completed} 句
                          </span>
                        )}
                        <span>·</span>
                        <span>{formatDateTime(job.updated_at)}</span>
                        {job.last_position_ms && job.last_position_ms > 2000 && (
                          <>
                            <span>·</span>
                            <span className="font-mono text-teal-300/90">
                              上次 {formatDisplayTime(job.last_position_ms)}
                            </span>
                          </>
                        )}
                      </div>
                    </button>

                    <div className="flex shrink-0 items-center gap-1">
                      <button
                        type="button"
                        onClick={() => onSelectJob(job)}
                        title="載入此影片與雙語字幕"
                        className="rounded-lg bg-teal-500/15 p-1.5 text-teal-300 transition hover:bg-teal-500/30"
                      >
                        <Play className="h-3.5 w-3.5 fill-current" />
                      </button>
                      <button
                        type="button"
                        onClick={() => onDeleteJob(job.job_id)}
                        title="從 SQLite 刪除此紀錄（不刪除原始影片檔）"
                        className="rounded-lg p-1.5 text-zinc-500 transition hover:bg-rose-500/15 hover:text-rose-300"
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
