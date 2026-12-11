import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  BookOpen,
  Download,
  FileText,
  Film,
  FolderOpen,
  History,
  Languages,
  Link2,
  Loader2,
  Play,
  RefreshCw,
  RotateCcw,
  Settings,
  Sparkles,
  Square,
  Upload,
} from "lucide-react";
import EchoSubPlayer from "@/components/EchoSubPlayer";
import HistoryDrawer, {
  type HistoryJobSummary,
} from "@/components/HistoryDrawer";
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
import type { OpenMediaResult, SiblingSrtInfo } from "@/types/electron";

const API_BASE_URL =
  window.echosubDesktop?.apiUrl ?? "http://127.0.0.1:8000";
const STORAGE_KEY = "echosub.desktop.activeJob.v1";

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
    // ignore storage errors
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

function getBaseName(filePath: string): string {
  const parts = filePath.split(/[\\/]/);
  return parts[parts.length - 1] || filePath;
}

function buildDefaultSrtPath(mediaPath: string | null): string {
  if (!mediaPath) return "echosub-bilingual.srt";
  const replaced = mediaPath.replace(/\.[^.\\/]+$/, ".srt");
  return replaced === mediaPath ? `${mediaPath}.srt` : replaced;
}

function isMediaFileName(name: string): boolean {
  return /\.(mp4|webm|mkv|mov|m4v|avi|mp3|wav|m4a|flac|ogg|aac)$/i.test(name);
}

function isSrtFileName(name: string): boolean {
  return /\.(srt|vtt)$/i.test(name);
}

export default function App() {
  const desktop = window.echosubDesktop;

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
    "貼上影片網址、選擇本地影片，或直接把影片拖進視窗即可開始",
  );
  const [progressPercent, setProgressPercent] = useState<number | null>(null);

  const [selectedMediaPath, setSelectedMediaPath] = useState<string | null>(
    null,
  );
  const [selectedMediaName, setSelectedMediaName] = useState<string | null>(
    null,
  );
  const [siblingSrtOffer, setSiblingSrtOffer] =
    useState<SiblingSrtInfo | null>(null);
  const [selectedSrtFile, setSelectedSrtFile] = useState<File | null>(null);
  const [isDraggingFile, setIsDraggingFile] = useState(false);
  const [isRestartingBackend, setIsRestartingBackend] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [historyJobs, setHistoryJobs] = useState<HistoryJobSummary[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [manualOpen, setManualOpen] = useState(false);

  const abortControllerRef = useRef<AbortController | null>(null);
  const dragDepthRef = useRef(0);
  const hasRestoredSessionRef = useRef(false);
  const hasPromptedSetupRef = useRef(false);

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
              setSelectedMediaName(getBaseName(event.source_label));
              if (/[\\/]/.test(event.source_label)) {
                setSelectedMediaPath(event.source_label);
              }
            }
            if (event.video_url) {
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
            setResumableJob(
              remaining > 0 ? { jobId: event.job_id, remaining } : null,
            );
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
            setResumableJob(
              remaining > 0 ? { jobId: event.job_id, remaining } : null,
            );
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
      setResumableJob(null);
      setCues([]);
      setProgressPercent(null);
      setProgressText(
        label
          ? `已自動續接任務：${getBaseName(label)}`
          : "正在續接背景翻譯進度...",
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

  const refreshHealth = useCallback(async (): Promise<BackendHealth | null> => {
    try {
      const controller = new AbortController();
      const timer = window.setTimeout(() => controller.abort(), 2000);
      const res = await fetch(`${API_BASE_URL}/health`, {
        signal: controller.signal,
        cache: "no-store",
      });
      window.clearTimeout(timer);
      if (!res.ok) {
        setHealth(null);
        return null;
      }
      const data = (await res.json()) as Omit<BackendHealth, "online">;
      const next: BackendHealth = { online: true, ...data };
      setHealth(next);
      return next;
    } catch {
      setHealth(null);
      return null;
    }
  }, []);

  const refreshHistory = useCallback(async () => {
    setHistoryLoading(true);
    try {
      const res = await fetch(`${API_BASE_URL}/jobs?limit=200`, {
        cache: "no-store",
      });
      if (!res.ok) return;
      const data = (await res.json()) as { jobs?: HistoryJobSummary[] };
      setHistoryJobs(data.jobs ?? []);
    } catch {
      // ignore offline error
    } finally {
      setHistoryLoading(false);
    }
  }, []);

  const startLocalPathTranscribe = useCallback(
    async (filePath: string, fileName: string, siblingSrt: SiblingSrtInfo | null) => {
      setSourceTab("media");
      setSelectedMediaPath(filePath);
      setSelectedMediaName(fileName);
      setIsLocalMedia(true);
      setActiveUrl(`${API_BASE_URL}/media/local?path=${encodeURIComponent(filePath)}`);
      setSiblingSrtOffer(siblingSrt);
      setResumableJob(null);

      abortControllerRef.current?.abort();
      const controller = new AbortController();
      abortControllerRef.current = controller;

      setIsProcessing(true);
      setResumableJob(null);
      setCues([]);
      setProgressPercent(0);
      setProgressText(`已直連本地檔案 ${fileName}（零上傳），啟動 Whisper 辨識...`);

      try {
        const res = await fetch(`${API_BASE_URL}/media/transcribe_path_stream`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ file_path: filePath }),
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
    },
    [readNdjsonStream],
  );

  const loadLocalPathOnly = useCallback(
    (filePath: string, fileName: string, siblingSrt: SiblingSrtInfo | null) => {
      setSourceTab("media");
      setSelectedMediaPath(filePath);
      setSelectedMediaName(fileName);
      setIsLocalMedia(true);
      setActiveUrl(`${API_BASE_URL}/media/local?path=${encodeURIComponent(filePath)}`);

      if (siblingSrt) {
        const parsed = parseSubtitleText(siblingSrt.content);
        if (parsed.length > 0) {
          setCues(parsed);
          setSiblingSrtOffer(null);
          setProgressPercent(null);
          setProgressText(
            `已載入 ${fileName}，並自動套用同目錄字幕 ${siblingSrt.fileName}（${parsed.length} 句）`,
          );
          return;
        }
      }

      setSiblingSrtOffer(null);
      setProgressPercent(null);
      setProgressText(`已載入本地影片：${fileName}`);
    },
    [],
  );

  // 初次檢查後端狀態
  useEffect(() => {
    void refreshHealth();
    return () => {
      abortControllerRef.current?.abort();
    };
  }, [refreshHealth]);

  // 一旦後端上線（包含剛點開 exe 等待 2-3 秒後端啟動完成），自動還原上次影片與歷史清單
  useEffect(() => {
    if (!health?.online || hasRestoredSessionRef.current) return;
    hasRestoredSessionRef.current = true;

    let cancelled = false;

    async function restoreOnBackendReady() {
      void refreshHistory();

      const stored = loadSession();
      if (stored?.jobId) {
        await attachToJobStream(stored.jobId, stored.sourceLabel);
        return;
      }

      try {
        const latestRes = await fetch(`${API_BASE_URL}/jobs/latest`);
        if (cancelled || !latestRes.ok) return;
        const latestJson = await latestRes.json();
        const job = latestJson?.job;
        if (!cancelled && job?.job_id && job.status === "running") {
          await attachToJobStream(job.job_id, job.source_label);
        }
      } catch {
        // ignore
      }
    }

    void restoreOnBackendReady();
    return () => {
      cancelled = true;
    };
  }, [health?.online, attachToJobStream, refreshHistory]);

  // 監聽從外部雙擊／拖到捷徑開啟的影片
  useEffect(() => {
    if (!desktop?.onOpenMediaFile) return;
    return desktop.onOpenMediaFile((payload: OpenMediaResult) => {
      if (payload.siblingSrt) {
        loadLocalPathOnly(payload.filePath, payload.fileName, payload.siblingSrt);
      } else {
        void startLocalPathTranscribe(
          payload.filePath,
          payload.fileName,
          payload.siblingSrt,
        );
      }
    });
  }, [desktop, loadLocalPathOnly, startLocalPathTranscribe]);

  // 首次啟動且後端尚未設定時，自動跳出翻譯引擎設定視窗（不自動下載模型）
  useEffect(() => {
    if (
      health?.online &&
      health.configured === false &&
      !hasPromptedSetupRef.current
    ) {
      hasPromptedSetupRef.current = true;
      setSettingsOpen(true);
    }
  }, [health?.online, health?.configured]);

  // 後端尚未就緒或模型載入中時每 2 秒輪詢
  useEffect(() => {
    const needsPoll = !health || health.model_status === "loading";
    if (!needsPoll) return;
    const timer = window.setInterval(() => {
      void refreshHealth();
    }, 2000);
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
            const remaining = Math.max(
              0,
              (data.total ?? 0) - (data.completed ?? 0),
            );
            if (remaining > 0) {
              setResumableJob({ jobId, remaining });
            }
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

    setSiblingSrtOffer(null);
    setSelectedMediaPath(null);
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
    setProgressText("連線後端擷取影片字幕...");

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

  const handlePickLocalMedia = async (autoTranscribe: boolean) => {
    if (!desktop) return;
    const picked = await desktop.openMediaDialog();
    if (!picked) return;

    if (autoTranscribe) {
      await startLocalPathTranscribe(
        picked.filePath,
        picked.fileName,
        picked.siblingSrt,
      );
    } else {
      loadLocalPathOnly(picked.filePath, picked.fileName, picked.siblingSrt);
    }
  };

  const handleApplySiblingSrt = async () => {
    if (!siblingSrtOffer) return;
    if (isProcessing) {
      await handleCancelJob();
    }
    const parsed = parseSubtitleText(siblingSrtOffer.content);
    setCues(parsed);
    setProgressPercent(null);
    setProgressText(
      `已套用同目錄字幕 ${siblingSrtOffer.fileName}（${parsed.length} 句）`,
    );
    setSiblingSrtOffer(null);
  };

  const handlePickSrtDialog = async () => {
    if (!desktop) return;
    const picked = await desktop.openSrtDialog();
    if (!picked) return;

    const file = new File([picked.content], picked.fileName, {
      type: "text/plain;charset=utf-8",
    });
    setSelectedSrtFile(file);
    const parsed = parseSubtitleText(picked.content);
    setCues(parsed);
    setProgressPercent(null);
    setProgressText(`已載入 ${picked.fileName}（${parsed.length} 句）`);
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
    setSiblingSrtOffer(null);
    setSelectedMediaPath(null);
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

  const handleDownloadSrt = async () => {
    if (cues.length === 0) return;
    const srt = buildSrtFromCues(cues);

    if (desktop?.saveSrtDialog) {
      const defaultPath = buildDefaultSrtPath(selectedMediaPath);
      const res = await desktop.saveSrtDialog(defaultPath, srt);
      if (res.saved && res.filePath) {
        setProgressText(`已儲存字幕至：${res.filePath}`);
      }
      return;
    }

    const blob = new Blob([srt], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "echosub-bilingual.srt";
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleOpenHistory = () => {
    setHistoryOpen(true);
    void refreshHistory();
  };

  const handleSelectHistoryJob = async (job: HistoryJobSummary) => {
    setHistoryOpen(false);
    setSiblingSrtOffer(null);
    if (job.media_path) {
      setSelectedMediaPath(job.media_path);
      setSelectedMediaName(job.file_name);
    }
    await attachToJobStream(job.job_id, job.file_name);
  };

  const handleDeleteHistoryJob = async (jobId: string) => {
    try {
      const res = await fetch(`${API_BASE_URL}/jobs/${jobId}/record`, {
        method: "DELETE",
      });
      if (res.ok) {
        setHistoryJobs((prev) => prev.filter((item) => item.job_id !== jobId));
      }
    } catch {
      // ignore
    }
  };

  const handleRestartBackend = async () => {
    if (!desktop?.restartBackend) return;
    setIsRestartingBackend(true);
    setHealth(null);
    try {
      await desktop.restartBackend();
      setProgressText("正在重新啟動本地後端服務...");
    } finally {
      window.setTimeout(() => {
        setIsRestartingBackend(false);
        void refreshHealth();
      }, 1500);
    }
  };

  const handleSelectCue = (cue: SubtitleCue) => {
    setCurrentTimeMs(cue.start + 50);
    setSeekRequest((prev) => ({
      seconds: cue.start / 1000,
      seq: (prev?.seq ?? 0) + 1,
    }));
  };

  // 全視窗拖放本地影片或字幕檔
  const handleDragEnter = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    dragDepthRef.current += 1;
    if (e.dataTransfer.types.includes("Files")) {
      setIsDraggingFile(true);
    }
  };

  const handleDragOver = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
  };

  const handleDragLeave = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    dragDepthRef.current = Math.max(0, dragDepthRef.current - 1);
    if (dragDepthRef.current === 0) {
      setIsDraggingFile(false);
    }
  };

  const handleDrop = async (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    dragDepthRef.current = 0;
    setIsDraggingFile(false);

    const file = e.dataTransfer.files?.[0];
    if (!file) return;

    if (isSrtFileName(file.name)) {
      const text = await file.text();
      setSelectedSrtFile(file);
      const parsed = parseSubtitleText(text);
      setCues(parsed);
      setSourceTab("srt");
      setProgressPercent(null);
      setProgressText(`已拖入字幕檔 ${file.name}（${parsed.length} 句）`);
      return;
    }

    if (isMediaFileName(file.name) && desktop) {
      const filePath = desktop.getPathForFile(file);
      if (filePath) {
        const siblingSrt = await desktop.readSiblingSrt(filePath);
        await startLocalPathTranscribe(filePath, file.name, siblingSrt);
      }
    }
  };

  return (
    <div
      onDragEnter={handleDragEnter}
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
      className="relative min-h-screen bg-[radial-gradient(ellipse_at_top,_rgba(20,184,166,0.12),_transparent_55%)]"
    >
      {isDraggingFile && (
        <div className="pointer-events-none fixed inset-0 z-50 flex items-center justify-center bg-zinc-950/80 backdrop-blur-sm">
          <div className="rounded-3xl border-2 border-dashed border-teal-400/70 bg-zinc-900/90 px-10 py-8 text-center shadow-2xl space-y-2">
            <Film className="mx-auto h-10 w-10 text-teal-400" />
            <p className="text-base font-semibold text-white">
              放開即可直接開啟本地影片或字幕檔
            </p>
            <p className="text-xs text-zinc-400">
              桌面版直連磁碟路徑，免上傳、支援 .mp4 / .webm / .mkv / .mp3 / .wav / .srt
            </p>
          </div>
        </div>
      )}

      {/* Top Bar */}
      <header className="border-b border-white/10 bg-zinc-950/70 backdrop-blur-md">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-3">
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
                <span className="rounded-md bg-teal-500/15 px-1.5 py-0.5 text-[11px] font-medium text-teal-300 ring-1 ring-teal-400/30">
                  Desktop
                </span>
              </div>
              <p className="text-xs text-zinc-400">
                貼上影片網址或直接拖進本地影片，本機即時生成雙語字幕
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setSettingsOpen(true)}
              title="點擊開啟翻譯引擎與模型設定"
              className="flex items-center gap-2 rounded-full border border-white/10 bg-zinc-900/80 px-3 py-1 text-xs transition hover:border-teal-400/40 hover:bg-zinc-900"
            >
              {!health ? (
                <>
                  <Loader2 className="h-3 w-3 animate-spin text-amber-400" />
                  <span className="text-zinc-300">正在連線本地後端...</span>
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
                  <span className="text-rose-300">模型載入失敗（點此檢查）</span>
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

            {desktop && (
              <button
                type="button"
                disabled={isRestartingBackend}
                onClick={handleRestartBackend}
                title="重新啟動本地翻譯後端（修改 .env 後可用）"
                className="flex items-center gap-1 rounded-lg border border-white/10 bg-white/5 px-2.5 py-1.5 text-xs text-zinc-300 transition hover:bg-white/10 disabled:opacity-50"
              >
                <RefreshCw
                  className={`h-3.5 w-3.5 ${isRestartingBackend ? "animate-spin" : ""}`}
                />
                重啟後端
              </button>
            )}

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

            {!isProcessing && resumableJob && resumableJob.remaining > 0 && (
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
              onClick={handleOpenHistory}
              className="flex items-center gap-1.5 rounded-lg border border-white/10 bg-white/5 px-3 py-1.5 text-xs font-medium text-zinc-200 transition hover:bg-white/10"
            >
              <History className="h-3.5 w-3.5 text-teal-400" />
              歷史紀錄
              {historyJobs.filter((j) => j.completed > 0).length > 0 && (
                <span className="rounded-full bg-teal-500/20 px-1.5 py-0.2 text-[10px] text-teal-300">
                  {historyJobs.filter((j) => j.completed > 0).length}
                </span>
              )}
            </button>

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

      <main className="mx-auto max-w-7xl px-4 py-4 sm:px-6 space-y-4">
        {health?.model_status === "error" && (
          <div className="flex items-start gap-3 rounded-2xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-xs text-rose-200">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
            <div className="space-y-1">
              <p className="font-medium text-rose-100">
                翻譯模型載入失敗：{health.model_error || "請檢查 echosub-api/.env 設定"}
              </p>
              <p className="text-rose-200/80">
                可在{" "}
                <code className="rounded bg-black/30 px-1 py-0.5">echosub-api/.env</code>{" "}
                改設{" "}
                <code className="rounded bg-black/30 px-1 py-0.5">
                  TRANSLATOR_BACKEND=openai
                </code>{" "}
                接本機 Ollama 或雲端 API，修改後按右上角「重啟後端」即可生效。
              </p>
            </div>
          </div>
        )}

        {siblingSrtOffer && (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-teal-400/30 bg-teal-500/10 px-4 py-2.5 text-xs text-teal-100">
            <span>
              偵測到影片同目錄已有字幕檔{" "}
              <strong className="font-semibold text-white">
                {siblingSrtOffer.fileName}
              </strong>
              ，要直接載入而不重跑 Whisper 嗎？
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={handleApplySiblingSrt}
                className="rounded-lg bg-teal-400 px-3 py-1 font-medium text-zinc-950 transition hover:bg-teal-300"
              >
                直接套用此字幕
              </button>
              <button
                type="button"
                onClick={() => setSiblingSrtOffer(null)}
                className="rounded-lg border border-white/15 px-2.5 py-1 text-zinc-300 transition hover:bg-white/10"
              >
                忽略
              </button>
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
                { id: "srt", label: "開啟 SRT / VTT", icon: FileText },
              ] as const
            ).map(({ id, label, icon: Icon }) => (
              <button
                key={id}
                type="button"
                onClick={() => {
                  setSourceTab(id);
                  if (id === "media" && selectedMediaPath && !isLocalMedia) {
                    setIsLocalMedia(true);
                    setActiveUrl(
                      `${API_BASE_URL}/media/local?path=${encodeURIComponent(selectedMediaPath)}`,
                    );
                  } else if (id === "youtube" && isLocalMedia && inputUrl.trim()) {
                    setIsLocalMedia(false);
                    setActiveUrl(inputUrl.trim());
                  }
                }}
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
              <button
                type="button"
                disabled={isProcessing}
                onClick={() => handlePickLocalMedia(true)}
                className="flex items-center gap-2 rounded-xl bg-teal-500 px-4 py-2 text-sm font-medium text-zinc-950 transition hover:bg-teal-400 disabled:opacity-50"
              >
                <FolderOpen className="h-4 w-4" />
                選擇本地影片並產生字幕
              </button>
              <button
                type="button"
                onClick={() => handlePickLocalMedia(false)}
                className="flex items-center gap-1.5 rounded-xl border border-white/15 bg-white/5 px-3.5 py-2 text-xs font-medium text-zinc-200 transition hover:bg-white/10"
              >
                <Play className="h-3.5 w-3.5" />
                僅載入影片（自動找同目錄字幕）
              </button>
              <span className="truncate text-xs text-zinc-400">
                {selectedMediaName
                  ? `目前檔案：${selectedMediaName}`
                  : "支援直接把檔案拖進視窗，直連本機磁碟免上傳"}
              </span>
            </div>
          )}

          {sourceTab === "srt" && (
            <div className="flex flex-wrap items-center gap-2.5">
              <button
                type="button"
                onClick={handlePickSrtDialog}
                className="flex items-center gap-1.5 rounded-xl border border-white/15 bg-zinc-950/70 px-3.5 py-2 text-xs font-medium text-zinc-200 transition hover:border-teal-400/50"
              >
                <Upload className="h-3.5 w-3.5" />
                選擇 .srt / .vtt 檔
              </button>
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
            {sourceTab === "media" && !isLocalMedia ? (
              <div
                role="button"
                tabIndex={0}
                onClick={() => void handlePickLocalMedia(true)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    void handlePickLocalMedia(true);
                  }
                }}
                className="flex aspect-video w-full cursor-pointer flex-col items-center justify-center rounded-2xl border-2 border-dashed border-white/15 bg-zinc-950/80 p-8 text-center transition hover:border-teal-400/50 hover:bg-zinc-900/70 space-y-4"
              >
                <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-teal-500/15 ring-1 ring-teal-400/30">
                  <Film className="h-7 w-7 text-teal-400" />
                </div>
                <div className="space-y-1.5">
                  <p className="text-base font-semibold text-zinc-100">
                    選擇本地影片，或直接把檔案拖曳到這裡
                  </p>
                  <p className="text-xs text-zinc-400">
                    直連本機磁碟免上傳，支援 .mp4 / .mkv / .webm / .mov / .mp3 / .wav
                  </p>
                </div>
                <div className="flex flex-wrap items-center justify-center gap-2.5">
                  <span className="inline-flex items-center gap-1.5 rounded-xl bg-teal-500 px-4 py-2 text-xs font-medium text-zinc-950">
                    <FolderOpen className="h-3.5 w-3.5" />
                    選擇影片並產生雙語字幕
                  </span>
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      void handlePickLocalMedia(false);
                    }}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-white/15 bg-white/5 px-3.5 py-2 text-xs font-medium text-zinc-200 transition hover:bg-white/10"
                  >
                    <Play className="h-3.5 w-3.5" />
                    僅載入影片
                  </button>
                </div>
              </div>
            ) : (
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
            )}

            {/* Subtitle Toolbar */}
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-white/10 bg-zinc-900/50 px-4 py-3 text-xs backdrop-blur-md">
              <div className="flex flex-wrap items-center gap-3">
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
                  儲存 SRT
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

      <HistoryDrawer
        open={historyOpen}
        jobs={historyJobs}
        loading={historyLoading}
        activeJobId={activeJobId}
        onClose={() => setHistoryOpen(false)}
        onRefresh={() => void refreshHistory()}
        onSelectJob={(job) => void handleSelectHistoryJob(job)}
        onDeleteJob={(jobId) => void handleDeleteHistoryJob(jobId)}
      />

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

      <ManualModal
        open={manualOpen}
        onClose={() => setManualOpen(false)}
        onOpenExternal={desktop?.openExternal}
      />
    </div>
  );
}
