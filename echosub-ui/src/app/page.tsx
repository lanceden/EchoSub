"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  BookOpen,
  Download,
  FileText,
  Film,
  Languages,
  Link2,
  Loader2,
  Play,
  RotateCcw,
  Settings,
  Sparkles,
  Square,
  Upload,
} from "lucide-react";
import EchoSubPlayer from "@/components/EchoSubPlayer";
import ManualModal from "@/components/ManualModal";
import SettingsModal, {
  type SavedHealthSnapshot,
} from "@/components/SettingsModal";
import TranscriptSidebar from "@/components/TranscriptSidebar";
import {
  buildSrtFromCues,
  DEMO_SUBTITLES,
  DEMO_VIDEO_URL,
  parseSubtitleText,
  type SubtitleCue,
  type SubtitleDisplayMode,
  type SubtitleFontScale,
} from "@/lib/subtitles";

const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const STORAGE_KEY = "echosub.activeJob.v1";

type SourceTab = "youtube" | "media" | "srt";

interface BackendHealth {
  online: boolean;
  configured?: boolean;
  status?: string;
  backend?: string;
  model?: string | null;
  model_status?: "idle" | "loading" | "ready" | "error";
  model_error?: string | null;
  whisper_model?: string;
}

interface StoredSession {
  jobId: string;
  kind: SourceTab;
  sourceLabel: string;
  videoUrl?: string | null;
}

interface StreamEvent {
  type: "job" | "media" | "status" | "cue" | "done" | "cancelled" | "error";
  job_id?: string;
  kind?: SourceTab;
  source_label?: string;
  video_url?: string | null;
  is_hls?: boolean;
  can_resume?: boolean;
  completed?: number;
  message?: string;
  index?: number;
  total?: number;
  start_ms?: number;
  end_ms?: number;
  zh?: string;
  en?: string;
}

function saveSession(session: StoredSession | null) {
  try {
    if (!session) {
      window.localStorage.removeItem(STORAGE_KEY);
    } else {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(session));
    }
  } catch {
    // ignore storage quota errors
  }
}

function loadSession(): StoredSession | null {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    return raw ? (JSON.parse(raw) as StoredSession) : null;
  } catch {
    return null;
  }
}

export default function Page() {
  const [sourceTab, setSourceTab] = useState<SourceTab>("youtube");
  const [inputUrl, setInputUrl] = useState(DEMO_VIDEO_URL);
  const [activeUrl, setActiveUrl] = useState(DEMO_VIDEO_URL);
  const [isLocalMedia, setIsLocalMedia] = useState(false);

  const [cues, setCues] = useState<SubtitleCue[]>(DEMO_SUBTITLES);
  const [currentTimeMs, setCurrentTimeMs] = useState(1000);
  const [seekRequest, setSeekRequest] = useState<{
    seconds: number;
    seq: number;
  } | null>(null);

  const [displayMode, setDisplayMode] =
    useState<SubtitleDisplayMode>("bilingual");
  const [fontScale, setFontScale] = useState<SubtitleFontScale>("md");
  const [bgOpacity, setBgOpacity] = useState(0.78);
  const [resetSignal, setResetSignal] = useState(0);

  const [health, setHealth] = useState<BackendHealth | null>(null);
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [resumableJob, setResumableJob] = useState<{
    jobId: string;
    remaining: number;
  } | null>(null);
  const [isProcessing, setIsProcessing] = useState(false);
  const [progressText, setProgressText] = useState<string | null>(
    "已載入互動範例，點擊右側字幕可直接跳轉播放",
  );
  const [progressPercent, setProgressPercent] = useState<number | null>(null);
  const [selectedSrtFile, setSelectedSrtFile] = useState<File | null>(null);
  const [selectedMediaName, setSelectedMediaName] = useState<string | null>(
    null,
  );
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [manualOpen, setManualOpen] = useState(false);

  const localObjectUrlRef = useRef<string | null>(null);
  const abortControllerRef = useRef<AbortController | null>(null);

  const readNdjsonStream = useCallback(async (res: Response) => {
    if (!res.ok || !res.body) {
      const detail = await res.text();
      throw new Error(detail || `HTTP ${res.status}`);
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop() ?? "";

      for (const line of lines) {
        const trimmed = line.trim();
        if (!trimmed) continue;
        const event = JSON.parse(trimmed) as StreamEvent;

        if (event.type === "job" && event.job_id) {
          setActiveJobId(event.job_id);
          const kind = event.kind ?? "youtube";
          saveSession({
            jobId: event.job_id,
            kind,
            sourceLabel: event.source_label ?? "",
            videoUrl: event.video_url ?? null,
          });
          if (event.kind === "youtube" && event.video_url) {
            setSourceTab("youtube");
            setInputUrl(event.video_url);
            setActiveUrl(event.video_url);
            setIsLocalMedia(false);
          } else if (event.kind === "media") {
            setSourceTab("media");
            if (event.source_label) {
              setSelectedMediaName(event.source_label);
            }
            if (!localObjectUrlRef.current && event.video_url) {
              const resolvedUrl = event.video_url.startsWith("http")
                ? event.video_url
                : `${API_BASE_URL}${event.video_url}`;
              setIsLocalMedia(!event.is_hls);
              setActiveUrl(resolvedUrl);
            }
          }
        } else if (event.type === "media" && event.video_url) {
          const resolvedUrl = event.video_url.startsWith("http")
            ? event.video_url
            : `${API_BASE_URL}${event.video_url}`;
          setIsLocalMedia(!event.is_hls);
          setActiveUrl(resolvedUrl);
        } else if (event.type === "status") {
          setProgressText(event.message ?? "處理中...");
        } else if (event.type === "cue") {
          const nextCue: SubtitleCue = {
            id: event.index ?? 0,
            start: event.start_ms ?? 0,
            end: event.end_ms ?? 0,
            zh: event.zh,
            en: event.en,
          };
          setCues((prev) => {
            if (prev.some((c) => c.id === nextCue.id)) return prev;
            return [...prev, nextCue];
          });
          if (event.index && event.total) {
            setProgressPercent(Math.round((event.index / event.total) * 100));
            setProgressText(`即時翻譯中 (${event.index}/${event.total})`);
          }
        } else if (event.type === "done") {
          setProgressPercent(100);
          setProgressText(`翻譯完成，共 ${event.total ?? 0} 句雙語字幕`);
          setActiveJobId(null);
          setResumableJob(null);
        } else if (event.type === "cancelled") {
          setProgressPercent(null);
          setProgressText(
            event.message ?? `已停止（保留 ${event.completed ?? 0} 句）`,
          );
          if (event.can_resume && event.job_id) {
            const remaining = Math.max(
              0,
              (event.total ?? 0) - (event.completed ?? 0),
            );
            setResumableJob({ jobId: event.job_id, remaining });
          } else {
            setResumableJob(null);
          }
          setActiveJobId(null);
        } else if (event.type === "error") {
          if (event.can_resume && event.job_id) {
            const remaining = Math.max(
              0,
              (event.total ?? 0) - (event.completed ?? 0),
            );
            setResumableJob({ jobId: event.job_id, remaining });
          }
          setActiveJobId(null);
          throw new Error(event.message ?? "後端處理失敗");
        }
      }
    }
  }, []);

  const attachToJobStream = useCallback(
    async (jobId: string, label?: string) => {
      abortControllerRef.current?.abort();
      const controller = new AbortController();
      abortControllerRef.current = controller;

      setIsProcessing(true);
      setCues([]);
      setProgressPercent(null);
      setProgressText(
        label ? `已自動續接任務：${label}` : "正在續接背景翻譯進度...",
      );

      try {
        const res = await fetch(
          `${API_BASE_URL}/jobs/${jobId}/stream?from_index=0`,
          { signal: controller.signal },
        );
        if (res.status === 404) {
          saveSession(null);
          setActiveJobId(null);
          setCues(DEMO_SUBTITLES);
          setProgressText("先前的背景任務已過期，已載入互動範例");
          return;
        }
        await readNdjsonStream(res);
      } catch (err) {
        if ((err as Error).name !== "AbortError") {
          setProgressText(
            `續接失敗：${err instanceof Error ? err.message : "無法連線後端"}`,
          );
          setProgressPercent(null);
        }
      } finally {
        setIsProcessing(false);
      }
    },
    [readNdjsonStream],
  );

  const refreshHealth = useCallback(async () => {
    try {
      const res = await fetch("/api/health");
      const data: BackendHealth | null = res.ok ? await res.json() : null;
      const next = data?.online ? data : null;
      setHealth(next);
      return next;
    } catch {
      return null;
    }
  }, []);

  // 初始化：檢查後端狀態，若有進行中或剛完成的背景任務就自動續接（重新整理不重來）
  useEffect(() => {
    let cancelled = false;

    async function init() {
      try {
        const data = await refreshHealth();
        if (cancelled || !data) return;

        const stored = loadSession();
        if (stored?.jobId) {
          await attachToJobStream(stored.jobId, stored.sourceLabel);
          return;
        }

        // 若沒紀錄，檢查後端目前是否有正在跑的任務
        const latestRes = await fetch(`${API_BASE_URL}/jobs/latest`);
        if (cancelled) return;
        if (latestRes.ok) {
          const latestJson = await latestRes.json();
          const job = latestJson?.job;
          if (!cancelled && job?.job_id && job.status === "running") {
            await attachToJobStream(job.job_id, job.source_label);
          }
        }
      } catch {
        // ignore offline error
      }
    }

    void init();

    return () => {
      cancelled = true;
      abortControllerRef.current?.abort();
      if (localObjectUrlRef.current) {
        URL.revokeObjectURL(localObjectUrlRef.current);
      }
    };
  }, [attachToJobStream, refreshHealth]);

  // 若後端未連線或翻譯模型仍在下載／載入中，每 3 秒自動重檢一次直到就緒
  useEffect(() => {
    const needsPoll =
      !health ||
      health.model_status === "loading" ||
      health.model_status === "idle";
    if (!needsPoll) return;
    const timer = window.setInterval(() => {
      void refreshHealth();
    }, 3000);
    return () => window.clearInterval(timer);
  }, [health, refreshHealth]);

  const activeCue = useMemo(() => {
    for (let i = cues.length - 1; i >= 0; i -= 1) {
      const cue = cues[i];
      if (currentTimeMs >= cue.start && currentTimeMs <= cue.end) {
        return cue;
      }
    }
    return null;
  }, [cues, currentTimeMs]);

  const handleResumeJob = async () => {
    if (!resumableJob) return;
    const { jobId } = resumableJob;

    abortControllerRef.current?.abort();
    const controller = new AbortController();
    abortControllerRef.current = controller;

    setResumableJob(null);
    setIsProcessing(true);
    setProgressText("正在從中斷處繼續翻譯...");

    try {
      const res = await fetch(`${API_BASE_URL}/jobs/${jobId}/resume`, {
        method: "POST",
        signal: controller.signal,
      });
      await readNdjsonStream(res);
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        setProgressText(
          `續譯失敗：${err instanceof Error ? err.message : "無法連線後端"}`,
        );
        setProgressPercent(null);
      }
    } finally {
      setIsProcessing(false);
    }
  };

  const handleCancelJob = async () => {
    const jobId = activeJobId;
    abortControllerRef.current?.abort();
    setIsProcessing(false);
    setActiveJobId(null);

    if (jobId) {
      try {
        await fetch(`${API_BASE_URL}/jobs/${jobId}`, { method: "DELETE" });
        const snap = await fetch(`${API_BASE_URL}/jobs/${jobId}`);
        if (snap.ok) {
          const data = await snap.json();
          if (data.can_resume) {
            setResumableJob({
              jobId,
              remaining: Math.max(0, (data.total ?? 0) - (data.completed ?? 0)),
            });
          }
        }
      } catch {
        // ignore
      }
    }
    setProgressPercent(null);
    setProgressText(`已停止任務（保留已完成的 ${cues.length} 句）`);
  };

  const handleYouTubeSubmit = async (
    e: React.FormEvent,
    autoTranslate: boolean,
  ) => {
    e.preventDefault();
    const url = inputUrl.trim();
    if (!url) return;

    setIsLocalMedia(false);
    setActiveUrl(url);

    if (!autoTranslate) {
      setProgressText("已切換影片");
      setProgressPercent(null);
      return;
    }

    abortControllerRef.current?.abort();
    const controller = new AbortController();
    abortControllerRef.current = controller;

    setIsProcessing(true);
    setCues([]);
    setProgressPercent(0);
    setProgressText("連線後端擷取 YouTube 字幕...");

    try {
      const res = await fetch(`${API_BASE_URL}/youtube/translate_stream`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url, fallback_whisper: true }),
        signal: controller.signal,
      });
      await readNdjsonStream(res);
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        setProgressText(
          `失敗：${err instanceof Error ? err.message : "無法連線後端"}`,
        );
        setProgressPercent(null);
      }
    } finally {
      setIsProcessing(false);
    }
  };

  const handleLocalMediaOnly = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;

    if (localObjectUrlRef.current) {
      URL.revokeObjectURL(localObjectUrlRef.current);
    }
    const blobUrl = URL.createObjectURL(file);
    localObjectUrlRef.current = blobUrl;

    setSelectedMediaName(file.name);
    setIsLocalMedia(true);
    setActiveUrl(blobUrl);
    e.target.value = "";
  };

  const handleLocalMediaUpload = async (
    e: React.ChangeEvent<HTMLInputElement>,
  ) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;

    if (localObjectUrlRef.current) {
      URL.revokeObjectURL(localObjectUrlRef.current);
    }
    const blobUrl = URL.createObjectURL(file);
    localObjectUrlRef.current = blobUrl;

    setSelectedMediaName(file.name);
    setIsLocalMedia(true);
    setActiveUrl(blobUrl);

    abortControllerRef.current?.abort();
    const controller = new AbortController();
    abortControllerRef.current = controller;

    setIsProcessing(true);
    setCues([]);
    setProgressPercent(0);
    setProgressText(`上傳 ${file.name} 並啟動本地 Whisper 辨識...`);

    try {
      const formData = new FormData();
      formData.append("file", file);

      const res = await fetch(`${API_BASE_URL}/media/transcribe_stream`, {
        method: "POST",
        body: formData,
        signal: controller.signal,
      });
      await readNdjsonStream(res);
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        setProgressText(
          `辨識失敗：${err instanceof Error ? err.message : "無法連線後端"}`,
        );
        setProgressPercent(null);
      }
    } finally {
      setIsProcessing(false);
    }
  };

  const handleSrtUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setSelectedSrtFile(file);
    const text = await file.text();
    const parsed = parseSubtitleText(text);
    setCues(parsed);
    setProgressPercent(null);
    setProgressText(`已載入 ${file.name}（${parsed.length} 句）`);
  };

  const handleTranslateSrt = async () => {
    if (!selectedSrtFile) return;

    abortControllerRef.current?.abort();
    const controller = new AbortController();
    abortControllerRef.current = controller;

    setIsProcessing(true);
    setCues([]);
    setProgressPercent(0);
    setProgressText(`正在串流翻譯 ${selectedSrtFile.name}...`);

    try {
      const formData = new FormData();
      formData.append("file", selectedSrtFile);

      const res = await fetch(`${API_BASE_URL}/jobs/srt`, {
        method: "POST",
        body: formData,
        signal: controller.signal,
      });
      await readNdjsonStream(res);
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        setProgressText(
          `翻譯失敗：${err instanceof Error ? err.message : "未知錯誤"}`,
        );
        setProgressPercent(null);
      }
    } finally {
      setIsProcessing(false);
    }
  };

  const handleLoadDemo = () => {
    abortControllerRef.current?.abort();
    saveSession(null);
    setActiveJobId(null);
    setResumableJob(null);
    setIsProcessing(false);
    setIsLocalMedia(false);
    setSourceTab("youtube");
    setInputUrl(DEMO_VIDEO_URL);
    setActiveUrl(DEMO_VIDEO_URL);
    setCues(DEMO_SUBTITLES);
    setCurrentTimeMs(1000);
    setProgressPercent(null);
    setProgressText("已載入互動範例，點擊右側字幕可直接跳轉播放");
  };

  const handleDownloadSrt = () => {
    if (cues.length === 0) return;
    const srt = buildSrtFromCues(cues);
    const blob = new Blob([srt], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "echosub-bilingual.srt";
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleSelectCue = (cue: SubtitleCue) => {
    setCurrentTimeMs(cue.start + 50);
    setSeekRequest((prev) => ({
      seconds: cue.start / 1000,
      seq: (prev?.seq ?? 0) + 1,
    }));
  };

  return (
    <div className="min-h-screen bg-[radial-gradient(ellipse_at_top,_rgba(20,184,166,0.12),_transparent_55%)]">
      {/* Top Bar */}
      <header className="border-b border-white/10 bg-zinc-950/70 backdrop-blur-md">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3.5 sm:px-6">
          <div className="flex items-center gap-3">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src="/icon.png"
              alt="EchoSub"
              className="h-9 w-9 rounded-xl shadow-sm ring-1 ring-white/10"
            />
            <div>
              <div className="flex items-center gap-2">
                <h1 className="text-base font-semibold tracking-tight text-white">
                  EchoSub
                </h1>
                <span className="rounded-md bg-white/8 px-1.5 py-0.5 text-[11px] text-zinc-400">
                  Local AI Cinema
                </span>
              </div>
              <p className="text-xs text-zinc-400">
                貼上 YouTube 或本地影片，用本地翻譯模型與 Whisper 即時生成雙語字幕
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setSettingsOpen(true)}
              title="點擊開啟翻譯引擎與 API 設定"
              className="flex items-center gap-2 rounded-full border border-white/10 bg-zinc-900/80 px-3 py-1 text-xs transition hover:border-teal-400/40 hover:bg-zinc-900"
            >
              {!health ? (
                <>
                  <span className="h-2 w-2 rounded-full bg-amber-400" />
                  <span className="text-zinc-300">Demo 模式（後端未連線）</span>
                </>
              ) : health.configured === false ? (
                <>
                  <span className="h-2 w-2 rounded-full bg-amber-400" />
                  <span className="text-amber-200">尚未設定引擎（點此設定）</span>
                </>
              ) : health.model_status === "ready" ? (
                <>
                  <span className="h-2 w-2 rounded-full bg-emerald-400" />
                  <span className="text-zinc-300">
                    {health.backend} · {health.model ?? "ready"}
                  </span>
                </>
              ) : health.model_status === "loading" ? (
                <>
                  <Loader2 className="h-3 w-3 animate-spin text-amber-400" />
                  <span className="text-amber-200">
                    模型下載／載入中 · {health.model ?? "..."}
                  </span>
                </>
              ) : health.model_status === "error" ? (
                <>
                  <span className="h-2 w-2 rounded-full bg-rose-400" />
                  <span className="text-rose-300">模型載入失敗</span>
                </>
              ) : (
                <>
                  <span className="h-2 w-2 rounded-full bg-sky-400" />
                  <span className="text-zinc-300">
                    {health.backend} · 待命（{health.model ?? "尚未載入"}）
                  </span>
                </>
              )}
            </button>

            <button
              type="button"
              onClick={() => setSettingsOpen(true)}
              className="flex items-center gap-1.5 rounded-lg border border-white/10 bg-white/5 px-2.5 py-1.5 text-xs font-medium text-zinc-200 transition hover:bg-white/10"
            >
              <Settings className="h-3.5 w-3.5 text-teal-400" />
              設定
            </button>

            <button
              type="button"
              onClick={() => setManualOpen(true)}
              className="flex items-center gap-1.5 rounded-lg border border-white/10 bg-white/5 px-2.5 py-1.5 text-xs font-medium text-zinc-200 transition hover:bg-white/10"
            >
              <BookOpen className="h-3.5 w-3.5 text-teal-400" />
              操作手冊
            </button>

            {isProcessing && (
              <button
                type="button"
                onClick={handleCancelJob}
                className="flex items-center gap-1.5 rounded-lg border border-rose-500/30 bg-rose-500/15 px-3 py-1.5 text-xs font-medium text-rose-300 transition hover:bg-rose-500/25"
              >
                <Square className="h-3 w-3 fill-current" />
                停止任務
              </button>
            )}

            {!isProcessing && resumableJob && (
              <button
                type="button"
                onClick={handleResumeJob}
                className="flex items-center gap-1.5 rounded-lg border border-teal-400/40 bg-teal-500/20 px-3 py-1.5 text-xs font-medium text-teal-200 transition hover:bg-teal-500/30"
              >
                <Play className="h-3 w-3 fill-current" />
                繼續翻譯（剩 {resumableJob.remaining} 句）
              </button>
            )}

            <button
              type="button"
              onClick={handleLoadDemo}
              className="flex items-center gap-1.5 rounded-lg border border-white/10 bg-white/5 px-3 py-1.5 text-xs font-medium text-zinc-200 transition hover:bg-white/10"
            >
              <Sparkles className="h-3.5 w-3.5 text-teal-400" />
              載入範例
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-4 py-5 sm:px-6 space-y-5">
        {health?.model_status === "error" && (
          <div className="flex items-start gap-3 rounded-2xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-xs text-rose-200">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
            <div className="space-y-1">
              <p className="font-medium text-rose-100">
                翻譯模型載入失敗：{health.model_error || "請檢查後端終端機訊息"}
              </p>
              <p className="text-rose-200/80">
                若電腦沒有獨立顯卡、磁碟空間不足，或使用了需授權的模型（如 TranslateGemma 需設定{" "}
                <code className="rounded bg-black/30 px-1 py-0.5">HF_TOKEN</code>
                ），可在{" "}
                <code className="rounded bg-black/30 px-1 py-0.5">echosub-api/.env</code>{" "}
                改設{" "}
                <code className="rounded bg-black/30 px-1 py-0.5">
                  TRANSLATOR_BACKEND=openai
                </code>{" "}
                改接本機 Ollama 或雲端 API。
              </p>
            </div>
          </div>
        )}

        {/* Source Bar */}
        <section className="rounded-2xl border border-white/10 bg-zinc-900/50 p-3.5 backdrop-blur-md space-y-3">
          <div className="flex flex-wrap items-center gap-1.5">
            {(
              [
                { id: "youtube", label: "線上影片網址", icon: Link2 },
                { id: "media", label: "本地影片 / 音檔 (Whisper)", icon: Film },
                { id: "srt", label: "上傳 SRT / VTT", icon: FileText },
              ] as const
            ).map(({ id, label, icon: Icon }) => (
              <button
                key={id}
                type="button"
                onClick={() => setSourceTab(id)}
                className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                  sourceTab === id
                    ? "bg-teal-500/20 text-teal-300 ring-1 ring-teal-400/40"
                    : "text-zinc-400 hover:bg-white/5 hover:text-zinc-200"
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                {label}
              </button>
            ))}
          </div>

          {sourceTab === "youtube" && (
            <form
              onSubmit={(e) => handleYouTubeSubmit(e, true)}
              className="flex flex-col gap-2 sm:flex-row"
            >
              <input
                type="url"
                value={inputUrl}
                onChange={(e) => setInputUrl(e.target.value)}
                placeholder="貼上 YouTube / ok.ru / Bilibili / Vimeo 等影片網址（沒字幕會自動跑 Whisper）"
                className="flex-1 rounded-xl border border-white/10 bg-zinc-950/80 px-3.5 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 focus:border-teal-500/60 focus:outline-none"
              />
              <div className="flex gap-2">
                <button
                  type="submit"
                  disabled={isProcessing}
                  className="flex flex-1 items-center justify-center gap-1.5 rounded-xl bg-teal-500 px-4 py-2 text-sm font-medium text-zinc-950 transition hover:bg-teal-400 disabled:opacity-50 sm:flex-none"
                >
                  {isProcessing ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Sparkles className="h-4 w-4" />
                  )}
                  抓字幕並翻譯
                </button>
                <button
                  type="button"
                  onClick={(e) => handleYouTubeSubmit(e, false)}
                  className="flex items-center gap-1.5 rounded-xl border border-white/10 bg-white/5 px-3.5 py-2 text-sm text-zinc-200 transition hover:bg-white/10"
                >
                  <Play className="h-3.5 w-3.5" />
                  僅播放
                </button>
              </div>
            </form>
          )}

          {sourceTab === "media" && (
            <div className="flex flex-wrap items-center gap-2.5">
              <label className="flex cursor-pointer items-center gap-2 rounded-xl bg-teal-500 px-4 py-2 text-sm font-medium text-zinc-950 transition hover:bg-teal-400">
                <Upload className="h-4 w-4" />
                上傳並用 Whisper 產生字幕
                <input
                  type="file"
                  accept="video/*,audio/*"
                  onChange={handleLocalMediaUpload}
                  className="hidden"
                />
              </label>
              <label className="flex cursor-pointer items-center gap-1.5 rounded-xl border border-white/15 bg-white/5 px-3.5 py-2 text-xs font-medium text-zinc-200 transition hover:bg-white/10">
                <Play className="h-3.5 w-3.5" />
                僅載入影片（保留目前字幕）
                <input
                  type="file"
                  accept="video/*,audio/*"
                  onChange={handleLocalMediaOnly}
                  className="hidden"
                />
              </label>
              <span className="text-xs text-zinc-400">
                {selectedMediaName
                  ? `目前檔案：${selectedMediaName}`
                  : "支援 .mp4 / .mkv / .webm / .mp3 / .wav，重整後會自動還原影片與翻譯進度"}
              </span>
            </div>
          )}

          {sourceTab === "srt" && (
            <div className="flex flex-wrap items-center gap-2.5">
              <label className="flex cursor-pointer items-center gap-1.5 rounded-xl border border-white/15 bg-zinc-950/70 px-3.5 py-2 text-xs font-medium text-zinc-200 transition hover:border-teal-400/50">
                <Upload className="h-3.5 w-3.5" />
                選擇 .srt / .vtt 檔
                <input
                  type="file"
                  accept=".srt,.vtt"
                  onChange={handleSrtUpload}
                  className="hidden"
                />
              </label>
              <button
                type="button"
                disabled={!selectedSrtFile || isProcessing}
                onClick={handleTranslateSrt}
                className="flex items-center gap-1.5 rounded-xl bg-teal-500 px-4 py-2 text-xs font-medium text-zinc-950 transition hover:bg-teal-400 disabled:opacity-40"
              >
                {isProcessing ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Languages className="h-3.5 w-3.5" />
                )}
                串流翻譯成雙語
              </button>
              {selectedSrtFile && (
                <span className="text-xs text-zinc-400">
                  {selectedSrtFile.name}
                </span>
              )}
            </div>
          )}
        </section>

        {/* Main Cinema Workspace */}
        <section className="grid grid-cols-1 items-stretch gap-5 lg:grid-cols-[minmax(0,1fr)_380px]">
          {/* Left: Video + Subtitle Control Bar */}
          <div className="space-y-3">
            <EchoSubPlayer
              videoUrl={activeUrl}
              isLocalMedia={isLocalMedia}
              activeCue={activeCue}
              displayMode={displayMode}
              fontScale={fontScale}
              bgOpacity={bgOpacity}
              resetSignal={resetSignal}
              seekRequest={seekRequest}
              onTimeUpdateMs={setCurrentTimeMs}
            />

            {/* Subtitle Toolbar */}
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-white/10 bg-zinc-900/50 px-4 py-3 text-xs backdrop-blur-md">
              <div className="flex flex-wrap items-center gap-3">
                {/* Display mode */}
                <div className="flex items-center rounded-lg bg-zinc-950/80 p-0.5 ring-1 ring-white/10">
                  {(
                    [
                      { id: "bilingual", label: "中英雙語" },
                      { id: "zh", label: "僅中文" },
                      { id: "en", label: "僅原文" },
                    ] as const
                  ).map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => setDisplayMode(item.id)}
                      className={`rounded-md px-2.5 py-1 transition ${
                        displayMode === item.id
                          ? "bg-teal-500/20 font-medium text-teal-300"
                          : "text-zinc-400 hover:text-zinc-200"
                      }`}
                    >
                      {item.label}
                    </button>
                  ))}
                </div>

                {/* Font size */}
                <div className="flex items-center gap-1 rounded-lg bg-zinc-950/80 p-0.5 ring-1 ring-white/10">
                  {(["sm", "md", "lg"] as const).map((size) => (
                    <button
                      key={size}
                      type="button"
                      onClick={() => setFontScale(size)}
                      className={`rounded-md px-2 py-1 uppercase transition ${
                        fontScale === size
                          ? "bg-white/15 font-medium text-white"
                          : "text-zinc-400 hover:text-zinc-200"
                      }`}
                    >
                      {size}
                    </button>
                  ))}
                </div>

                {/* Background opacity */}
                <label className="flex items-center gap-2 text-zinc-400">
                  <span>底色</span>
                  <input
                    type="range"
                    min={0.2}
                    max={0.95}
                    step={0.05}
                    value={bgOpacity}
                    onChange={(e) => setBgOpacity(Number(e.target.value))}
                    className="h-1.5 w-16 accent-teal-400"
                  />
                </label>
              </div>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setResetSignal((n) => n + 1)}
                  className="flex items-center gap-1 rounded-lg border border-white/10 bg-white/5 px-2.5 py-1.5 text-zinc-300 transition hover:bg-white/10"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                  重設位置
                </button>
                <button
                  type="button"
                  disabled={cues.length === 0}
                  onClick={handleDownloadSrt}
                  className="flex items-center gap-1.5 rounded-lg border border-teal-400/30 bg-teal-500/15 px-3 py-1.5 font-medium text-teal-300 transition hover:bg-teal-500/25 disabled:opacity-40"
                >
                  <Download className="h-3.5 w-3.5" />
                  匯出 SRT
                </button>
              </div>
            </div>
          </div>

          {/* Right: Interactive Bilingual Transcript */}
          <TranscriptSidebar
            cues={cues}
            activeCueId={activeCue?.id ?? null}
            displayMode={displayMode}
            isProcessing={isProcessing}
            progressText={progressText}
            progressPercent={progressPercent}
            onSelectCue={handleSelectCue}
          />
        </section>
      </main>

      <SettingsModal
        open={settingsOpen}
        apiBaseUrl={API_BASE_URL}
        isFirstRun={health?.configured === false}
        onClose={() => setSettingsOpen(false)}
        onSaved={(savedHealth: SavedHealthSnapshot) => {
          setHealth((prev) => ({
            ...(prev ?? { online: true }),
            ...savedHealth,
            online: true,
          }));
          void refreshHealth();
        }}
      />

      <ManualModal open={manualOpen} onClose={() => setManualOpen(false)} />
    </div>
  );
}
