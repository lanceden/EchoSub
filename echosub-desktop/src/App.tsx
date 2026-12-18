import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  BookOpen,
  ChevronDown,
  Download,
  FileText,
  Film,
  FolderOpen,
  History,
  Keyboard,
  Languages,
  Link2,
  ListVideo,
  Loader2,
  Maximize2,
  PanelLeft,
  Play,
  RefreshCw,
  Repeat,
  RotateCcw,
  Settings,
  SkipBack,
  SkipForward,
  Trash2,
  Sparkles,
  Square,
  Upload,
} from "lucide-react";
import EchoSubPlayer, { type AbLoopRange } from "@/components/EchoSubPlayer";
import HistoryDrawer, {
  type HistoryJobSummary,
} from "@/components/HistoryDrawer";
import {
  buildAssFromCues,
  buildDefaultSubtitleFilename,
  buildSrtFromCues,
  DEMO_SUBTITLES,
  DEMO_VIDEO_URL,
  formatDisplayTime,
  GlossaryModal,
  ManualModal,
  parseSubtitleText,
  QueueDrawer,
  type QueueItemData,
  SettingsModal,
  SummaryModal,
  TranscriptSidebar,
  NoVideoPlaceholder,
  type VideoSnapshot,
  TranslationQualityPopover,
  DEFAULT_QUALITY_SETTINGS,
  type AppSettingsPayload,
  type SavedHealthSnapshot,
  type SubtitleCue,
  type SubtitleDisplayMode,
  type SubtitleFontScale,
  type TranslationQualitySettings,
  ServerModelStatus,
  useServerModelState,
} from "@echosub/shared";
import { AgentSkillsSyncSection } from "./components/AgentSkillsSyncSection";
import {
  UpdateBanner,
  UpdateNavItem,
  useUpdateCheck,
} from "@/components/UpdateNotice";
import type { OpenMediaResult, SiblingSrtInfo } from "@/types/electron";

const API_BASE_URL =
  window.echosubDesktop?.apiUrl ?? "http://127.0.0.1:41736";
const STORAGE_KEY = "echosub.desktop.activeJob.v1";
const PLAYBACK_RATES = [0.5, 0.75, 1, 1.25, 1.5, 2] as const;
const SIDEBAR_STORAGE_KEY = "echosub.desktop.sidebarOpen.v1";
const RECENT_HISTORY_STORAGE_KEY = "echosub.desktop.recentHistoryOpen.v1";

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
  type: "job" | "meta" | "media" | "status" | "cue" | "done" | "cancelled" | "error";
  job_id?: string;
  kind?: SourceTab;
  source_label?: string;
  file_name?: string;
  video_url?: string | null;
  is_hls?: boolean;
  can_resume?: boolean;
  completed?: number;
  last_position_ms?: number;
  message?: string;
  index?: number;
  total?: number;
  progress?: number | null;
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

function buildDefaultExportPath(
  mediaPath: string | null,
  ext: string,
): string {
  if (!mediaPath) return `echosub-bilingual.${ext}`;
  const replaced = mediaPath.replace(/\.[^.\\/]+$/, `.${ext}`);
  return replaced === mediaPath ? `${mediaPath}.${ext}` : replaced;
}

function isMediaFileName(name: string): boolean {
  return /\.(mp4|webm|mkv|mov|m4v|avi|mp3|wav|m4a|flac|ogg|aac)$/i.test(name);
}

function isSrtFileName(name: string): boolean {
  return /\.(srt|vtt)$/i.test(name);
}

export default function App() {
  const desktop = window.echosubDesktop;
  const update = useUpdateCheck(desktop);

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
  const [currentJobId, setCurrentJobId] = useState<string | null>(null);
  const [resumableJob, setResumableJob] = useState<{
    jobId: string;
    remaining: number;
  } | null>(null);
  const [playbackRate, setPlaybackRate] = useState<number>(1);
  const [abLoop, setAbLoop] = useState<AbLoopRange | null>(null);
  const [togglePlaySignal, setTogglePlaySignal] = useState(0);
  const [fullscreenSignal, setFullscreenSignal] = useState(0);
  // 最近紀錄的刪除需按兩次：第一次只標記待確認
  const [pendingDeleteJobId, setPendingDeleteJobId] = useState<string | null>(
    null,
  );
  const [glossaryOpen, setGlossaryOpen] = useState(false);
  const [summaryOpen, setSummaryOpen] = useState(false);
  const [queueOpen, setQueueOpen] = useState(false);
  const [glossaryCount, setGlossaryCount] = useState(0);
  const [retranslatingCueId, setRetranslatingCueId] = useState<number | null>(
    null,
  );
  const [shortcutHintOpen, setShortcutHintOpen] = useState(false);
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
  const [videoTitle, setVideoTitle] = useState<string | null>(null);
  // 目前串流中的任務是否為線上影片，決定串流事件要不要當成本機媒體播放
  const onlineMediaJobRef = useRef(false);
  // 畫面字幕來自字幕檔時記住它的檔名：影片仍在播放，但下載要沿用字幕檔名
  const [subtitleFileName, setSubtitleFileName] = useState<string | null>(null);
  const [siblingSrtOffer, setSiblingSrtOffer] =
    useState<SiblingSrtInfo | null>(null);
  const [selectedSrtFile, setSelectedSrtFile] = useState<File | null>(null);
  const [isDraggingFile, setIsDraggingFile] = useState(false);
  const [isRestartingBackend, setIsRestartingBackend] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [historyJobs, setHistoryJobs] = useState<HistoryJobSummary[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [qualitySettings, setQualitySettings] =
    useState<TranslationQualitySettings>(DEFAULT_QUALITY_SETTINGS);
  const [manualOpen, setManualOpen] = useState(false);

  const refreshQualitySettings = useCallback(async () => {
    try {
      const res = await fetch(`${API_BASE_URL}/settings`, {
        cache: "no-store",
      });
      if (!res.ok) return;
      const data = (await res.json()) as AppSettingsPayload;
      setQualitySettings({
        online_translation_quality: data.online_translation_quality ?? "fast",
        local_translation_quality: data.local_translation_quality ?? "high",
        srt_translation_quality: data.srt_translation_quality ?? "high",
        high_quality_batch_size: data.high_quality_batch_size ?? 40,
        high_quality_auto_glossary: data.high_quality_auto_glossary ?? true,
        supports_high_quality_batch: data.supports_high_quality_batch ?? true,
      });
    } catch {
      // 後端尚未就緒時維持預設值
    }
  }, []);

  useEffect(() => {
    if (!health?.online) return;
    let cancelled = false;
    fetch(`${API_BASE_URL}/settings`, { cache: "no-store" })
      .then(async (res) => {
        if (!res.ok) return null;
        return (await res.json()) as AppSettingsPayload;
      })
      .then((data) => {
        if (cancelled || !data) return;
        setQualitySettings({
          online_translation_quality: data.online_translation_quality ?? "fast",
          local_translation_quality: data.local_translation_quality ?? "high",
          srt_translation_quality: data.srt_translation_quality ?? "high",
          high_quality_batch_size: data.high_quality_batch_size ?? 40,
          high_quality_auto_glossary: data.high_quality_auto_glossary ?? true,
          supports_high_quality_batch: data.supports_high_quality_batch ?? true,
        });
      })
      .catch(() => {
        // 後端尚未就緒時維持預設值
      });
    return () => {
      cancelled = true;
    };
  }, [health?.online]);
  const [sidebarOpen, setSidebarOpen] = useState<boolean>(() => {
    try {
      const saved = window.localStorage.getItem(SIDEBAR_STORAGE_KEY);
      return saved === null ? true : saved === "true";
    } catch {
      return true;
    }
  });
  const [recentHistoryOpen, setRecentHistoryOpen] = useState<boolean>(() => {
    try {
      const saved = window.localStorage.getItem(RECENT_HISTORY_STORAGE_KEY);
      return saved === null ? true : saved === "true";
    } catch {
      return true;
    }
  });

  const toggleRecentHistory = useCallback(() => {
    setRecentHistoryOpen((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem(RECENT_HISTORY_STORAGE_KEY, String(next));
      } catch {
        // ignore
      }
      return next;
    });
  }, []);

  const toggleSidebar = useCallback(() => {
    setSidebarOpen((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem(SIDEBAR_STORAGE_KEY, String(next));
      } catch {
        // ignore
      }
      return next;
    });
  }, []);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "b") {
        e.preventDefault();
        toggleSidebar();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [toggleSidebar]);

  const abortControllerRef = useRef<AbortController | null>(null);
  const dragDepthRef = useRef(0);
  const hasRestoredSessionRef = useRef(false);
  const hasPromptedSetupRef = useRef(false);
  const lastSavedPosMsRef = useRef(0);
  const lastSaveTsRef = useRef(0);
  const currentTimeMsRef = useRef(1000);
  const currentJobIdRef = useRef<string | null>(null);
  // 換了影片但字幕仍屬於原任務時（編輯、重翻照樣寫回），不能把新影片的播放進度記到該任務
  const activeUrlRef = useRef(activeUrl);
  const jobVideoUrlsRef = useRef<string[]>([]);
  const jobPositionMsRef = useRef(0);
  useEffect(() => {
    activeUrlRef.current = activeUrl;
  }, [activeUrl]);

  // 只載入字幕時卸下原本的影片，避免字幕疊在不相干的畫面上
  const videoRef = useRef<VideoSnapshot | null>(null);
  const [stashedVideo, setStashedVideo] = useState<VideoSnapshot | null>(null);
  useEffect(() => {
    videoRef.current = {
      activeUrl,
      isLocalMedia,
      selectedMediaName,
      videoTitle,
      selectedMediaPath,
    };
  }, [activeUrl, isLocalMedia, selectedMediaName, videoTitle, selectedMediaPath]);

  const detachVideo = useCallback((previous = videoRef.current) => {
    // 畫面上本來就沒有影片時保留上一次的暫存；示範影片不是使用者的影片，不必還原
    if (previous?.activeUrl === DEMO_VIDEO_URL) setStashedVideo(null);
    else if (previous?.activeUrl) setStashedVideo(previous);
    activeUrlRef.current = "";
    setActiveUrl("");
    setIsLocalMedia(false);
    setSelectedMediaName(null);
    setVideoTitle(null);
    setSelectedMediaPath(null);
    setSiblingSrtOffer(null);
  }, []);

  const restoreVideo = (snapshot: VideoSnapshot) => {
    setActiveUrl(snapshot.activeUrl);
    setIsLocalMedia(snapshot.isLocalMedia);
    setSelectedMediaName(snapshot.selectedMediaName);
    setVideoTitle(snapshot.videoTitle);
    setSelectedMediaPath(snapshot.selectedMediaPath ?? null);
  };

  const readNdjsonStream = useCallback(async (
    res: Response,
    onJobKind?: (kind: string) => void,
  ) => {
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
          // 要在記錄任務影片網址之前通知，才不會把即將卸下的影片算進這個任務
          onJobKind?.(event.kind ?? "youtube");
          setActiveJobId(event.job_id);
          setCurrentJobId(event.job_id);
          const sameJob = event.job_id === currentJobIdRef.current;
          currentJobIdRef.current = event.job_id;
          setAbLoop(null);
          const restoredPos = event.last_position_ms ?? 0;
          lastSavedPosMsRef.current = restoredPos;
          jobPositionMsRef.current = restoredPos;
          // 記下這個任務對應的影片網址；沒有 video_url（SRT 任務）就是目前畫面上的影片。
          // 同一任務重新串流（續譯）時，影片可能已經換掉，不能拿畫面上的來補
          if (!sameJob) jobVideoUrlsRef.current = [];
          const jobUrl = !event.video_url
            ? null
            : event.video_url.startsWith("http")
              ? event.video_url
              : `${API_BASE_URL}${event.video_url}`;
          if (jobUrl) jobVideoUrlsRef.current.push(jobUrl);
          else if (!sameJob) jobVideoUrlsRef.current.push(activeUrlRef.current);
          // 非 YouTube 的線上影片在後端也是 "media"，來源是網址，不可當成本機檔案
          const isOnlineMedia =
            event.kind === "media" &&
            /^https?:\/\//i.test(event.source_label ?? "");
          onlineMediaJobRef.current = isOnlineMedia;
          // 本地檔案任務：切分頁或重新開啟同一個檔案時走的是路徑網址
          if (
            event.kind === "media" &&
            !isOnlineMedia &&
            /[\\/]/.test(event.source_label ?? "")
          ) {
            jobVideoUrlsRef.current.push(
              `${API_BASE_URL}/media/local?path=${encodeURIComponent(event.source_label!)}`,
            );
          }
          if (restoredPos > 2000) {
            setCurrentTimeMs(restoredPos);
            setSeekRequest((prev) => ({
              seconds: restoredPos / 1000,
              seq: (prev?.seq ?? 0) + 1,
            }));
          }
          const kind = event.kind ?? "youtube";
          setSubtitleFileName(
            kind === "srt" ? (event.source_label ?? null) : null,
          );
          saveSession({
            jobId: event.job_id,
            kind,
            sourceLabel: event.source_label ?? "",
            videoUrl: event.video_url ?? null,
          });
          if (event.kind === "youtube" && event.video_url) {
            setSourceTab("youtube");
            setSelectedMediaPath(null);
            setSelectedMediaName(null);
            setVideoTitle(
              event.file_name && !/^https?:\/\//i.test(event.file_name)
                ? event.file_name
                : null,
            );
            setInputUrl(event.video_url);
            setActiveUrl(event.video_url);
            setIsLocalMedia(false);
          } else if (isOnlineMedia) {
            setSourceTab("youtube");
            setSelectedMediaPath(null);
            setSelectedMediaName(null);
            setVideoTitle(
              event.file_name && !/^https?:\/\//i.test(event.file_name)
                ? event.file_name
                : null,
            );
            setInputUrl(event.source_label!);
            setIsLocalMedia(false);
            setActiveUrl(jobUrl ?? event.source_label!);
          } else if (event.kind === "media") {
            setSourceTab("media");
            if (event.source_label) {
              const name = getBaseName(event.source_label);
              setSelectedMediaName(name);
              setVideoTitle(
                event.file_name && !/^https?:\/\//i.test(event.file_name)
                  ? event.file_name
                  : name,
              );
              if (/[\\/]/.test(event.source_label)) {
                setSelectedMediaPath(event.source_label);
              }
            } else if (
              event.file_name &&
              !/^https?:\/\//i.test(event.file_name)
            ) {
              setVideoTitle(event.file_name);
            }
            if (event.video_url) {
              const resolvedUrl = event.video_url.startsWith("http")
                ? event.video_url
                : `${API_BASE_URL}${event.video_url}`;
              setIsLocalMedia(!event.is_hls);
              setActiveUrl(resolvedUrl);
            }
          }
        } else if (event.type === "meta" && event.file_name) {
          const targetJobId = event.job_id ?? currentJobIdRef.current;
          const resolvedName = event.file_name;
          if (
            (!targetJobId || targetJobId === currentJobIdRef.current) &&
            !/^https?:\/\//i.test(resolvedName)
          ) {
            setVideoTitle(resolvedName);
          }
          if (targetJobId) {
            setHistoryJobs((prev) =>
              prev.map((item) =>
                item.job_id === targetJobId
                  ? { ...item, file_name: resolvedName }
                  : item,
              ),
            );
          }
        } else if (event.type === "media" && event.video_url) {
          const resolvedUrl = event.video_url.startsWith("http")
            ? event.video_url
            : `${API_BASE_URL}${event.video_url}`;
          jobVideoUrlsRef.current.push(resolvedUrl);
          setIsLocalMedia(!onlineMediaJobRef.current && !event.is_hls);
          setActiveUrl(resolvedUrl);
        } else if (event.type === "status") {
          setProgressText(event.message ?? "處理中...");
          if (typeof event.progress === "number") {
            setProgressPercent(event.progress);
          }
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

  // 畫面字幕換成不屬於任何任務的來源時，切斷與前一個任務的連結，
  // 否則編輯、重翻、續譯與播放進度仍會寫進（或讀自）那個任務
  const detachJob = useCallback(() => {
    abortControllerRef.current?.abort();
    saveSession(null);
    setActiveJobId(null);
    setCurrentJobId(null);
    currentJobIdRef.current = null;
    setResumableJob(null);
    setRetranslatingCueId(null);
    setIsProcessing(false);
    setSubtitleFileName(null);
  }, []);

  const attachToJobStream = useCallback(
    async (jobId: string, label?: string) => {
      abortControllerRef.current?.abort();
      const controller = new AbortController();
      abortControllerRef.current = controller;

      // 呼叫端可能剛改過媒體名稱，趁尚未重新渲染先記下原本的影片
      const previousVideo = videoRef.current;

      setIsProcessing(true);
      setResumableJob(null);
      setRetranslatingCueId(null);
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
          detachJob();
          setCues(DEMO_SUBTITLES);
          setProgressText("先前的背景任務已過期，已載入互動範例");
          return;
        }
        await readNdjsonStream(res, (kind) => {
          if (kind === "srt") detachVideo(previousVideo);
        });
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
    [detachJob, detachVideo, readNdjsonStream],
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
      // 埠可能被其他服務佔用：沒有 EchoSub 的欄位就視為未連線
      if (data.model_status === undefined) {
        setHealth(null);
        return null;
      }
      const next: BackendHealth = { online: true, ...data };
      setHealth(next);
      return next;
    } catch {
      setHealth(null);
      return null;
    }
  }, []);

  const titleBackfillTriggeredRef = useRef(false);

  const refreshHistory = useCallback(async () => {
    setHistoryLoading(true);
    try {
      const res = await fetch(`${API_BASE_URL}/jobs?limit=200`, {
        cache: "no-store",
      });
      if (!res.ok) return;
      const data = (await res.json()) as { jobs?: HistoryJobSummary[] };
      const list = data.jobs ?? [];
      setHistoryJobs(list);

      const hasUntitledUrl = list.some(
        (job) =>
          job.source_label.startsWith("http") &&
          (!job.file_name ||
            job.file_name === job.source_label ||
            job.file_name.startsWith("http")),
      );
      if (hasUntitledUrl && !titleBackfillTriggeredRef.current) {
        titleBackfillTriggeredRef.current = true;
        void fetch(`${API_BASE_URL}/jobs/refresh_titles`, {
          method: "POST",
        })
          .then((r) => (r.ok ? r.json() : null))
          .then((refreshed: { updated?: number; jobs?: HistoryJobSummary[] } | null) => {
            if (refreshed?.jobs && (refreshed.updated ?? 0) > 0) {
              setHistoryJobs(refreshed.jobs);
            }
          })
          .catch(() => {
            // ignore background title backfill error
          });
      }
    } catch {
      // ignore offline error
    } finally {
      setHistoryLoading(false);
    }
  }, []);

  const refreshGlossary = useCallback(async () => {
    try {
      const res = await fetch(`${API_BASE_URL}/glossary`, {
        cache: "no-store",
      });
      if (!res.ok) return;
      const data = (await res.json()) as { entries?: unknown[] };
      setGlossaryCount(data.entries?.length ?? 0);
    } catch {
      // ignore offline error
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
          detachJob();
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
    [detachJob],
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
      void refreshGlossary();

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
  }, [health?.online, attachToJobStream, refreshHistory, refreshGlossary]);

  // 批次佇列在後端執行，抽屜關閉後仍會繼續：輪詢佇列，有項目結束就更新最近紀錄
  useEffect(() => {
    if (!health?.online) return;
    let finished = "";
    const timer = window.setInterval(async () => {
      try {
        const res = await fetch(`${API_BASE_URL}/queue`, { cache: "no-store" });
        if (!res.ok) return;
        const data = (await res.json()) as { items?: QueueItemData[] };
        const next = (data.items ?? [])
          .filter((i) => i.status !== "pending" && i.status !== "running")
          .map((i) => `${i.item_id}:${i.status}`)
          .join();
        if (next === finished) return;
        finished = next;
        void refreshHistory();
      } catch {
        // ignore offline error
      }
    }, 5000);
    return () => window.clearInterval(timer);
  }, [health?.online, refreshHistory]);

  // 互動任務結束（完成、停止或失敗）後同樣更新最近紀錄
  useEffect(() => {
    if (!isProcessing && hasRestoredSessionRef.current) void refreshHistory();
  }, [isProcessing, refreshHistory]);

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

  const handleRetranslateAll = async () => {
    const jobId = currentJobIdRef.current;
    if (!jobId) return;

    abortControllerRef.current?.abort();
    const controller = new AbortController();
    abortControllerRef.current = controller;

    setIsProcessing(true);
    setProgressText("準備重新翻譯...");

    try {
      // 新任務的影片網址不同、播放器會重新載入：先存目前位置，才能接著原處播放
      await fetch(`${API_BASE_URL}/jobs/${jobId}/position`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          position_ms: Math.round(jobPositionMsRef.current),
        }),
        signal: controller.signal,
      });
      const res = await fetch(`${API_BASE_URL}/jobs/${jobId}/retranslate`, {
        method: "POST",
        signal: controller.signal,
      });
      // 被拒絕時保留畫面上的舊字幕
      if (!res.ok) {
        const data = (await res.json().catch(() => null)) as {
          detail?: string;
        } | null;
        throw new Error(data?.detail ?? `HTTP ${res.status}`);
      }
      setCues([]);
      setProgressPercent(0);
      await readNdjsonStream(res);
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        setProgressText(
          `重新翻譯失敗：${err instanceof Error ? err.message : "無法連線後端"}`,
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
    setSelectedMediaName(null);
    setVideoTitle(null);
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

  // 只掛上影片：保留畫面上的字幕，不觸發辨識
  const handlePickMatchingVideo = async () => {
    if (!desktop) return;
    const picked = await desktop.openMediaDialog();
    if (!picked) return;
    setSelectedMediaPath(picked.filePath);
    setSelectedMediaName(picked.fileName);
    setVideoTitle(null);
    setIsLocalMedia(true);
    setActiveUrl(
      `${API_BASE_URL}/media/local?path=${encodeURIComponent(picked.filePath)}`,
    );
  };

  const handleApplySiblingSrt = async () => {
    if (!siblingSrtOffer) return;
    if (isProcessing) {
      await handleCancelJob();
    }
    const parsed = parseSubtitleText(siblingSrtOffer.content);
    detachJob();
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
    detachJob();
    setSubtitleFileName(picked.fileName);
    detachVideo();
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
    detachJob();
    setAbLoop(null);
    setPlaybackRate(1);
    setSiblingSrtOffer(null);
    setSelectedMediaPath(null);
    setSelectedMediaName(null);
    setVideoTitle(null);
    setIsLocalMedia(false);
    setSourceTab("youtube");
    setInputUrl(DEMO_VIDEO_URL);
    setActiveUrl(DEMO_VIDEO_URL);
    setCues(DEMO_SUBTITLES);
    setCurrentTimeMs(1000);
    setProgressPercent(null);
    setProgressText("已載入互動範例，點擊右側字幕可直接跳轉播放");
  };

  const triggerBrowserDownload = (filename: string, content: string) => {
    const blob = new Blob([content], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    a.click();
    URL.revokeObjectURL(url);
  };

  const exportName = subtitleFileName || videoTitle || selectedMediaName;

  const handleDownloadSrt = async () => {
    if (cues.length === 0) return;
    const srt = buildSrtFromCues(cues);
    const fallbackName = buildDefaultSubtitleFilename(
      exportName,
      "srt",
    );

    if (desktop?.saveSrtDialog) {
      const defaultPath = selectedMediaPath && !subtitleFileName
        ? buildDefaultExportPath(selectedMediaPath, "srt")
        : fallbackName;
      const res = await desktop.saveSrtDialog(defaultPath, srt);
      if (res.saved && res.filePath) {
        setProgressText(`已儲存字幕至：${res.filePath}`);
      }
      return;
    }

    triggerBrowserDownload(fallbackName, srt);
  };

  const handleDownloadAss = async () => {
    if (cues.length === 0) return;
    const resolvedTitle =
      exportName ||
      activeUrl ||
      "EchoSub Bilingual Subtitles";
    const ass = buildAssFromCues(cues, {
      title: resolvedTitle,
      displayMode,
      fontScale,
    });
    const fallbackName = buildDefaultSubtitleFilename(
      exportName,
      "ass",
    );

    if (desktop?.saveFileDialog) {
      const defaultPath = selectedMediaPath && !subtitleFileName
        ? buildDefaultExportPath(selectedMediaPath, "ass")
        : fallbackName;
      const res = await desktop.saveFileDialog({
        title: "儲存雙語特效字幕（.ass）",
        defaultPath,
        content: ass,
        filters: [{ name: "ASS 特效字幕", extensions: ["ass"] }],
      });
      if (res.saved && res.filePath) {
        setProgressText(`已儲存 ASS 字幕至：${res.filePath}`);
      }
      return;
    }

    triggerBrowserDownload(fallbackName, ass);
  };

  const handleOpenHistory = () => {
    setHistoryOpen(true);
    void refreshHistory();
  };

  const handleEnqueueLocalFiles = async () => {
    if (!desktop?.openMediaMultipleDialog) return;
    const paths = await desktop.openMediaMultipleDialog();
    if (!paths || paths.length === 0) return;
    const res = await fetch(`${API_BASE_URL}/queue/paths`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ file_paths: paths }),
    });
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}`);
    }
    setProgressText(`已加入 ${paths.length} 個檔案至背景佇列`);
  };

  const handleSelectHistoryJob = async (job: HistoryJobSummary) => {
    setHistoryOpen(false);
    setSiblingSrtOffer(null);
    if (job.media_path) {
      setSelectedMediaPath(job.media_path);
      setSelectedMediaName(job.file_name);
    } else {
      setSelectedMediaPath(null);
      setSelectedMediaName(null);
    }
    setVideoTitle(
      job.file_name && !/^https?:\/\//i.test(job.file_name)
        ? job.file_name
        : null,
    );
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

  const seekToMs = useCallback((ms: number) => {
    const clamped = Math.max(0, ms);
    setCurrentTimeMs(clamped);
    currentTimeMsRef.current = clamped;
    setSeekRequest((prev) => ({
      seconds: clamped / 1000,
      seq: (prev?.seq ?? 0) + 1,
    }));
  }, []);

  const handleTimeUpdateMs = useCallback((ms: number) => {
    setCurrentTimeMs(ms);
    currentTimeMsRef.current = ms;
    const jobId = currentJobIdRef.current;
    if (!jobId || !jobVideoUrlsRef.current.includes(activeUrlRef.current)) return;
    jobPositionMsRef.current = ms;
    const now = Date.now();
    if (
      now - lastSaveTsRef.current >= 3000 &&
      Math.abs(ms - lastSavedPosMsRef.current) >= 2000
    ) {
      lastSaveTsRef.current = now;
      lastSavedPosMsRef.current = ms;
      void fetch(`${API_BASE_URL}/jobs/${jobId}/position`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ position_ms: Math.round(ms) }),
      }).catch(() => {});
    }
  }, []);

  // 離開或關閉視窗前補存目前播放進度
  useEffect(() => {
    const flushPosition = () => {
      const jobId = currentJobIdRef.current;
      const pos = Math.round(jobPositionMsRef.current);
      if (!jobId || pos < 2000) return;
      void fetch(`${API_BASE_URL}/jobs/${jobId}/position`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ position_ms: pos }),
        keepalive: true,
      }).catch(() => {});
    };
    window.addEventListener("beforeunload", flushPosition);
    return () => window.removeEventListener("beforeunload", flushPosition);
  }, []);

  const jumpPrevCue = useCallback(() => {
    if (cues.length === 0) return;
    const now = currentTimeMsRef.current;
    let targetIdx = 0;
    for (let i = cues.length - 1; i >= 0; i -= 1) {
      if (cues[i].start < now - 600) {
        targetIdx = i;
        break;
      }
    }
    seekToMs(cues[targetIdx].start);
  }, [cues, seekToMs]);

  const jumpNextCue = useCallback(() => {
    if (cues.length === 0) return;
    const now = currentTimeMsRef.current;
    const next = cues.find((c) => c.start > now + 150);
    if (next) {
      seekToMs(next.start);
    }
  }, [cues, seekToMs]);

  const replayCurrentCue = useCallback(() => {
    if (cues.length === 0) return;
    if (activeCue) {
      seekToMs(activeCue.start);
      return;
    }
    const now = currentTimeMsRef.current;
    for (let i = cues.length - 1; i >= 0; i -= 1) {
      if (cues[i].start <= now) {
        seekToMs(cues[i].start);
        return;
      }
    }
    seekToMs(cues[0].start);
  }, [activeCue, cues, seekToMs]);

  const handleToggleAbLoop = useCallback(() => {
    const now = currentTimeMsRef.current;
    setAbLoop((prev) => {
      if (!prev) {
        return { startMs: now, endMs: null };
      }
      if (prev.endMs === null) {
        const startMs = Math.min(prev.startMs, now);
        const endMs = Math.max(prev.startMs + 500, now);
        seekToMs(startMs);
        return { startMs, endMs };
      }
      return null;
    });
  }, [seekToMs]);

  const handleLoopActiveCue = useCallback(() => {
    if (!activeCue) return;
    setAbLoop((prev) => {
      if (
        prev &&
        prev.startMs === activeCue.start &&
        prev.endMs === activeCue.end
      ) {
        return null;
      }
      seekToMs(activeCue.start);
      return { startMs: activeCue.start, endMs: activeCue.end };
    });
  }, [activeCue, seekToMs]);

  const adjustPlaybackRate = useCallback((delta: number) => {
    setPlaybackRate((prev) => {
      const idx = PLAYBACK_RATES.findIndex((r) => Math.abs(r - prev) < 0.01);
      const safeIdx = idx === -1 ? 2 : idx;
      const nextIdx = Math.max(
        0,
        Math.min(PLAYBACK_RATES.length - 1, safeIdx + delta),
      );
      return PLAYBACK_RATES[nextIdx];
    });
  }, []);

  // 全域播放與逐句快捷鍵
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (settingsOpen || manualOpen || historyOpen || glossaryOpen) return;
      const target = e.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable)
      ) {
        return;
      }
      if (e.ctrlKey || e.metaKey || e.altKey) return;

      const key = e.key;
      if ((key === "ArrowLeft" || key === "[") && cues.length > 0) {
        e.preventDefault();
        jumpPrevCue();
      } else if ((key === "ArrowRight" || key === "]") && cues.length > 0) {
        e.preventDefault();
        jumpNextCue();
      } else if (key === "r" || key === "R") {
        e.preventDefault();
        replayCurrentCue();
      } else if (key === "l" || key === "L") {
        e.preventDefault();
        handleLoopActiveCue();
      } else if (key === "a" || key === "A") {
        e.preventDefault();
        setAbLoop({ startMs: currentTimeMsRef.current, endMs: null });
      } else if (key === "b" || key === "B") {
        e.preventDefault();
        setAbLoop((prev) => {
          const startMs = prev ? Math.min(prev.startMs, currentTimeMsRef.current) : Math.max(0, currentTimeMsRef.current - 3000);
          const endMs = Math.max(startMs + 500, currentTimeMsRef.current);
          seekToMs(startMs);
          return { startMs, endMs };
        });
      } else if (key === "c" || key === "C") {
        e.preventDefault();
        setAbLoop(null);
      } else if (key === "-" || key === "_") {
        e.preventDefault();
        adjustPlaybackRate(-1);
      } else if (key === "=" || key === "+") {
        e.preventDefault();
        adjustPlaybackRate(1);
      } else if (key === "0") {
        e.preventDefault();
        setPlaybackRate(1);
      } else if (key === "k" || key === "K") {
        e.preventDefault();
        setTogglePlaySignal((n) => n + 1);
      } else if (key === "f" || key === "F") {
        e.preventDefault();
        setFullscreenSignal((n) => n + 1);
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [
    settingsOpen,
    manualOpen,
    historyOpen,
    glossaryOpen,
    cues.length,
    jumpPrevCue,
    jumpNextCue,
    replayCurrentCue,
    handleLoopActiveCue,
    adjustPlaybackRate,
    seekToMs,
  ]);

  const handleUpdateCue = useCallback(
    async (cueId: number, patch: { zh?: string; en?: string }) => {
      setCues((prev) =>
        prev.map((c) =>
          c.id === cueId
            ? {
                ...c,
                zh: patch.zh !== undefined ? patch.zh : c.zh,
                en: patch.en !== undefined ? patch.en : c.en,
              }
            : c,
        ),
      );
      const jobId = currentJobIdRef.current;
      if (!jobId) return;
      try {
        await fetch(`${API_BASE_URL}/jobs/${jobId}/cues/${cueId}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(patch),
        });
      } catch {
        // ignore offline error
      }
    },
    [],
  );

  const handleRetranslateCue = useCallback(
    async (cueId: number, instruction?: string) => {
      const jobId = currentJobIdRef.current;
      if (!jobId) return;
      setRetranslatingCueId(cueId);
      try {
        const res = await fetch(
          `${API_BASE_URL}/jobs/${jobId}/cues/${cueId}/retranslate`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ instruction: instruction || null }),
          },
        );
        if (!res.ok) {
          const detail = await res.text();
          throw new Error(detail || `HTTP ${res.status}`);
        }
        const data = (await res.json()) as {
          cue?: { zh?: string; en?: string };
        };
        // 等待期間字幕來源已換掉：丟棄回應，免得套到同編號的別句
        if (currentJobIdRef.current !== jobId) return;
        if (data.cue) {
          setCues((prev) =>
            prev.map((c) =>
              c.id === cueId
                ? {
                    ...c,
                    zh: data.cue?.zh ?? c.zh,
                    en: data.cue?.en ?? c.en,
                  }
                : c,
            ),
          );
          setProgressText(`已使用目前模型與詞彙表重翻第 ${cueId} 句`);
        }
      } catch (err) {
        if (currentJobIdRef.current !== jobId) return;
        setProgressText(
          `單句重翻失敗：${err instanceof Error ? err.message : "無法連線後端"}`,
        );
      } finally {
        if (currentJobIdRef.current === jobId) setRetranslatingCueId(null);
      }
    },
    [],
  );

  const handleSelectCue = (cue: SubtitleCue) => {
    seekToMs(cue.start);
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
      detachJob();
      setSubtitleFileName(file.name);
      detachVideo();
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

  const completedHistoryJobs = useMemo(
    () => historyJobs.filter((j) => j.completed > 0),
    [historyJobs],
  );

  const isWinOverlay = Boolean(desktop && desktop.platform !== "darwin");
  const isMacTitlebar = Boolean(desktop && desktop.platform === "darwin");

  const serverModelState = useServerModelState(API_BASE_URL, health);

  const statusIndicator = !health ? (
    <>
      <Loader2 className="h-3 w-3 shrink-0 animate-spin text-amber-400" />
      <span className="truncate text-[#c8cce0]">正在連線本地後端...</span>
    </>
  ) : health.configured === false ? (
    <>
      <span className="h-2 w-2 shrink-0 rounded-full bg-amber-400" />
      <span className="truncate text-amber-200">尚未設定引擎（點此設定）</span>
    </>
  ) : serverModelState && health.model ? (
    <ServerModelStatus model={health.model} state={serverModelState} />
  ) : health.model_status === "ready" ? (
    <>
      <span className="h-2 w-2 shrink-0 rounded-full bg-emerald-400" />
      <span className="truncate text-[#c8cce0]">
        {health.backend} · {health.model ?? "ready"}
      </span>
    </>
  ) : health.model_status === "loading" ? (
    <>
      <Loader2 className="h-3 w-3 shrink-0 animate-spin text-amber-400" />
      <span className="truncate text-amber-200">
        模型載入中 · {health.model ?? "..."}
      </span>
    </>
  ) : health.model_status === "error" ? (
    <>
      <span className="h-2 w-2 shrink-0 rounded-full bg-rose-400" />
      <span className="truncate text-rose-300">模型載入失敗</span>
    </>
  ) : (
    <>
      <span className="h-2 w-2 shrink-0 rounded-full bg-sky-400" />
      <span className="truncate text-[#c8cce0]">
        {health.backend} · 待命（{health.model ?? "尚未載入"}）
      </span>
    </>
  );

  return (
    <div
      onDragEnter={handleDragEnter}
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
      className="relative flex h-screen w-screen flex-col overflow-hidden bg-[#181a24] text-[#e4e6f0] select-none"
    >
      {isDraggingFile && (
        <div className="pointer-events-none fixed inset-0 z-50 flex items-center justify-center bg-[#10121a]/80 backdrop-blur-sm">
          <div className="space-y-2 rounded-3xl border-2 border-dashed border-teal-400/70 bg-[#1e202c]/95 px-10 py-8 text-center shadow-2xl">
            <Film className="mx-auto h-10 w-10 text-teal-400" />
            <p className="text-base font-semibold text-white">
              放開即可直接開啟本地影片或字幕檔
            </p>
            <p className="text-xs text-[#969bb0]">
              桌面版直連磁碟路徑，免上傳、支援 .mp4 / .webm / .mkv / .mp3 / .wav / .srt
            </p>
          </div>
        </div>
      )}

      {/* AGY-style Integrated Frameless Top Bar */}
      <header
        className={`app-drag flex h-10 shrink-0 items-center justify-between gap-2 bg-[#181a24] px-3 ${
          isMacTitlebar ? "pl-20" : ""
        } ${isWinOverlay ? "pr-[142px]" : ""}`}
      >
        <div className="app-no-drag flex min-w-0 items-center gap-1.5">
          <button
            type="button"
            onClick={toggleSidebar}
            title={sidebarOpen ? "收合左側導覽欄 (Ctrl+B)" : "展開左側導覽欄 (Ctrl+B)"}
            aria-label={sidebarOpen ? "收合左側導覽欄" : "展開左側導覽欄"}
            className={`flex h-7 w-7 items-center justify-center rounded-md transition ${
              sidebarOpen
                ? "bg-white/[0.08] text-[#e4e6f0]"
                : "text-[#969bb0] hover:bg-white/[0.06] hover:text-white"
            }`}
          >
            <PanelLeft className="h-4 w-4" />
          </button>

          <div className="ml-1 flex min-w-0 items-center gap-2 text-xs">
            <span className="font-semibold tracking-tight text-[#e4e6f0]">
              EchoSub
            </span>
            {(() => {
              const label = isLocalMedia
                ? selectedMediaName
                : activeUrl === DEMO_VIDEO_URL && !currentJobId
                  ? "互動範例（Demo）"
                  : activeUrl
                    ? activeUrl.replace(/^https?:\/\/(www\.)?/, "")
                    : subtitleFileName ?? selectedSrtFile?.name ?? null;
              if (!label) return null;
              return (
                <>
                  <span className="text-[#565b70]">/</span>
                  <span
                    className="max-w-[320px] truncate text-[#969bb0]"
                    title={label}
                  >
                    {label}
                  </span>
                </>
              );
            })()}
          </div>
        </div>

        <div className="app-no-drag flex items-center gap-2">
          {isProcessing && (
            <button
              type="button"
              onClick={handleCancelJob}
              className="flex items-center gap-1.5 rounded-md border border-rose-500/30 bg-rose-500/15 px-2.5 py-1 text-xs font-medium text-rose-300 transition hover:bg-rose-500/25"
            >
              <Square className="h-3 w-3 fill-current" />
              停止任務
            </button>
          )}

          {!isProcessing && resumableJob && resumableJob.remaining > 0 && (
            <button
              type="button"
              onClick={handleResumeJob}
              className="flex items-center gap-1.5 rounded-md border border-teal-400/35 bg-teal-500/15 px-2.5 py-1 text-xs font-medium text-teal-200 transition hover:bg-teal-500/25"
            >
              <Play className="h-3 w-3 fill-current" />
              繼續翻譯（剩 {resumableJob.remaining} 句）
            </button>
          )}

          {!sidebarOpen && (
            <button
              type="button"
              onClick={() => setSettingsOpen(true)}
              title="點擊開啟翻譯引擎與模型設定"
              className="hidden max-w-[240px] items-center gap-1.5 rounded-md bg-white/[0.05] px-2.5 py-1 text-[11px] transition hover:bg-white/[0.09] sm:flex"
            >
              {statusIndicator}
            </button>
          )}
        </div>
      </header>

      <UpdateBanner update={update} onOpenExternal={desktop?.openExternal} />

      {/* Body Row: Collapsible Left Nav Bar + Full-Bleed Main Workspace */}
      <div className="flex min-h-0 flex-1 overflow-hidden">
        {/* Left Navigation Sidebar */}
        <aside
          aria-label="主導覽欄"
          className={`flex shrink-0 flex-col overflow-hidden bg-[#181a24] transition-[width,opacity] duration-200 ease-out ${
            sidebarOpen
              ? "w-60 opacity-100"
              : "pointer-events-none w-0 opacity-0"
          }`}
        >
          <div className="flex h-full w-60 flex-col px-2.5 pb-3 pt-1">
            {/* Brand Summary */}
            <div className="mb-3 flex items-center gap-3 px-2 pt-1">
              <img
                src="/icon.png"
                alt="EchoSub"
                className="h-10 w-10 shrink-0 rounded-xl shadow-md shadow-teal-500/15 ring-1 ring-white/15"
              />
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2">
                  <span className="text-sm font-semibold tracking-tight text-white">
                    EchoSub
                  </span>
                  <span className="rounded bg-teal-500/15 px-1.5 py-0.5 text-[10px] font-medium text-teal-300 ring-1 ring-teal-400/25">
                    Desktop
                  </span>
                </div>
                <p className="mt-0.5 truncate text-[11px] leading-relaxed text-[#82879e]">
                  本機即時生成雙語字幕劇院
                </p>
              </div>
            </div>

            {/* Primary Action Pill (AGY style) */}
            <button
              type="button"
              disabled={isProcessing}
              onClick={() => {
                setSourceTab("media");
                void handlePickLocalMedia(true);
              }}
              className="mb-3 flex w-full items-center justify-between rounded-xl border border-white/[0.09] bg-[#242736] px-3 py-2 text-xs font-medium text-[#e4e6f0] shadow-sm transition hover:border-teal-400/35 hover:bg-[#2b2f40] disabled:opacity-50"
            >
              <span className="flex items-center gap-2">
                <FolderOpen className="h-3.5 w-3.5 text-teal-400" />
                開啟本地影片
              </span>
              <span className="rounded bg-white/[0.06] px-1.5 py-0.5 font-mono text-[10px] text-[#82879e]">
                拖放
              </span>
            </button>

            {/* Primary Navigation Links */}
            <nav className="space-y-0.5">
              <button
                type="button"
                onClick={() => setSettingsOpen(true)}
                className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] font-medium text-[#c8cce0] transition hover:bg-white/[0.06] hover:text-white"
              >
                <Settings className="h-4 w-4 text-[#8c92aa]" />
                <span>設定</span>
              </button>

              <button
                type="button"
                onClick={() => setManualOpen(true)}
                className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] font-medium text-[#c8cce0] transition hover:bg-white/[0.06] hover:text-white"
              >
                <BookOpen className="h-4 w-4 text-[#8c92aa]" />
                <span>操作手冊</span>
              </button>

              <button
                type="button"
                onClick={() => setQueueOpen(true)}
                className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] font-medium text-[#c8cce0] transition hover:bg-white/[0.06] hover:text-white"
              >
                <ListVideo className="h-4 w-4 text-[#8c92aa]" />
                <span>批次佇列</span>
              </button>

              <button
                type="button"
                onClick={handleOpenHistory}
                className="flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-[13px] font-medium text-[#c8cce0] transition hover:bg-white/[0.06] hover:text-white"
              >
                <span className="flex items-center gap-2.5">
                  <History className="h-4 w-4 text-[#8c92aa]" />
                  <span>歷史紀錄</span>
                </span>
                {completedHistoryJobs.length > 0 && (
                  <span className="rounded-full bg-teal-500/15 px-1.5 py-0.5 text-[10px] font-medium text-teal-300">
                    {completedHistoryJobs.length}
                  </span>
                )}
              </button>

              <button
                type="button"
                onClick={handleLoadDemo}
                className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] font-medium text-[#c8cce0] transition hover:bg-white/[0.06] hover:text-white"
              >
                <Sparkles className="h-4 w-4 text-[#8c92aa]" />
                <span>載入範例</span>
              </button>

              {desktop && (
                <button
                  type="button"
                  disabled={isRestartingBackend}
                  onClick={handleRestartBackend}
                  title="重新啟動本地翻譯後端（修改 .env 後可用）"
                  className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] font-medium text-[#c8cce0] transition hover:bg-white/[0.06] hover:text-white disabled:opacity-50"
                >
                  <RefreshCw
                    className={`h-4 w-4 text-[#8c92aa] ${
                      isRestartingBackend ? "animate-spin text-teal-400" : ""
                    }`}
                  />
                  <span>重啟後端</span>
                </button>
              )}

              {desktop?.openLogFolder && (
                <button
                  type="button"
                  onClick={() => void desktop.openLogFolder()}
                  title="開啟 backend.log 所在資料夾（排查翻譯失敗時使用）"
                  className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] font-medium text-[#c8cce0] transition hover:bg-white/[0.06] hover:text-white"
                >
                  <FileText className="h-4 w-4 text-[#8c92aa]" />
                  <span>開啟 log 資料夾</span>
                </button>
              )}

              {desktop?.checkForUpdate && <UpdateNavItem update={update} />}
            </nav>

            {/* Recent History List (AGY Projects-style list) */}
            <div className="mt-5 flex min-h-0 flex-1 flex-col overflow-hidden">
              <div className="mb-1.5 flex items-center justify-between px-2.5">
                <button
                  type="button"
                  onClick={toggleRecentHistory}
                  aria-expanded={recentHistoryOpen}
                  className="flex items-center gap-1 text-[11px] font-medium tracking-wide text-[#6e7389] transition hover:text-[#c8cce0]"
                >
                  <ChevronDown
                    className={`h-3.5 w-3.5 transition-transform duration-150 ${
                      recentHistoryOpen ? "" : "-rotate-90"
                    }`}
                  />
                  <span>最近紀錄</span>
                </button>
                {completedHistoryJobs.length > 0 && (
                  <button
                    type="button"
                    onClick={handleOpenHistory}
                    className="text-[11px] text-[#7c829b] transition hover:text-[#c8cce0]"
                  >
                    全部
                  </button>
                )}
              </div>

              {recentHistoryOpen && (
                <div className="flex-1 space-y-0.5 overflow-y-auto pr-0.5">
                  {completedHistoryJobs.length === 0 ? (
                    <p className="px-2.5 py-1.5 text-[11px] text-[#63687e]">
                      尚無已完成的翻譯紀錄
                    </p>
                  ) : (
                    completedHistoryJobs.map((job) => (
                      <div
                        key={job.job_id}
                        onMouseLeave={() => setPendingDeleteJobId(null)}
                        className={`group flex w-full items-center rounded-lg text-xs transition ${
                          activeJobId === job.job_id
                            ? "bg-white/[0.09] text-white"
                            : "text-[#9ca1b6] hover:bg-white/[0.05] hover:text-[#e4e6f0]"
                        }`}
                      >
                        <button
                          type="button"
                          onClick={() => void handleSelectHistoryJob(job)}
                          title={
                            job.file_name !== job.source_label
                              ? `${job.file_name}\n${job.source_label}`
                              : job.file_name
                          }
                          className="min-w-0 flex-1 truncate py-1.5 pl-2.5 pr-1 text-left"
                        >
                          {job.file_name}
                        </button>
                        {/* 句數與刪除按鈕疊在同一格，滑鼠移入（或鍵盤聚焦）時切換 */}
                        <div className="relative mr-1 flex h-6 min-w-9 shrink-0 items-center justify-end">
                          <span className="pr-1.5 font-mono text-[10px] text-[#686d82] group-has-focus-visible:invisible group-hover:invisible">
                            {job.completed}
                          </span>
                          <button
                            type="button"
                            onClick={() => {
                              if (pendingDeleteJobId !== job.job_id) {
                                setPendingDeleteJobId(job.job_id);
                                return;
                              }
                              setPendingDeleteJobId(null);
                              void handleDeleteHistoryJob(job.job_id);
                            }}
                            onBlur={() => setPendingDeleteJobId(null)}
                            title={
                              pendingDeleteJobId === job.job_id
                                ? "再按一次確認刪除"
                                : "刪除此紀錄（不刪除原始影片檔）"
                            }
                            aria-label={
                              pendingDeleteJobId === job.job_id
                                ? `確認刪除 ${job.file_name}`
                                : `刪除 ${job.file_name}`
                            }
                            className={`absolute inset-y-0 right-0 flex items-center justify-center whitespace-nowrap rounded-md px-1.5 opacity-0 transition focus-visible:opacity-100 group-has-focus-visible:opacity-100 group-hover:opacity-100 ${
                              pendingDeleteJobId === job.job_id
                                ? "bg-rose-500/25 text-[10px] font-medium text-rose-200"
                                : "text-zinc-500 hover:bg-rose-500/15 hover:text-rose-300"
                            }`}
                          >
                            {pendingDeleteJobId === job.job_id ? (
                              "確認"
                            ) : (
                              <Trash2 className="h-3.5 w-3.5" />
                            )}
                          </button>
                        </div>
                      </div>
                    ))
                  )}
                </div>
              )}
            </div>

            {/* Bottom Pinned Engine Status */}
            <div className="mt-2 border-t border-white/[0.06] pt-2.5">
              <button
                type="button"
                onClick={() => setSettingsOpen(true)}
                title="點擊開啟翻譯引擎與模型設定"
                className="flex w-full items-center gap-2 rounded-xl border border-white/[0.06] bg-[#1e202c] px-2.5 py-2 text-left text-[11px] transition hover:border-teal-400/35 hover:bg-[#242736]"
              >
                {statusIndicator}
              </button>
            </div>
          </div>
        </aside>

        {/* Main Workspace Canvas */}
        <main
          className={`flex min-w-0 flex-1 flex-col overflow-y-auto border-t border-white/[0.06] bg-[#1e202c] transition-[border-radius] duration-200 ${
            sidebarOpen ? "rounded-tl-xl border-l" : ""
          }`}
        >
          <div className="flex flex-1 flex-col space-y-3.5 p-4 lg:p-5">
            {health?.model_status === "error" && (
              <div className="flex items-start gap-3 rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-xs text-rose-200 select-text">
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
                    接本機 Ollama 或雲端 API，修改後按左側導覽欄「重啟後端」即可生效。
                  </p>
                </div>
              </div>
            )}

            {siblingSrtOffer && (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-teal-400/30 bg-teal-500/10 px-4 py-2.5 text-xs text-teal-100">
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
                    className="rounded-lg border border-white/15 px-2.5 py-1 text-[#c8cce0] transition hover:bg-white/10"
                  >
                    忽略
                  </button>
                </div>
              </div>
            )}

            {/* Compact Source Bar */}
            <section className="space-y-2.5 rounded-xl border border-white/[0.06] bg-[#242736]/75 p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-1">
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
                      className={`flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium transition ${
                        sourceTab === id
                          ? "bg-teal-500/15 text-teal-300 ring-1 ring-teal-400/35"
                          : "text-[#969bb0] hover:bg-white/[0.05] hover:text-[#e4e6f0]"
                      }`}
                    >
                      <Icon className="h-3.5 w-3.5" />
                      {label}
                    </button>
                  ))}
                </div>

                <TranslationQualityPopover
                  apiBaseUrl={API_BASE_URL}
                  activeSource={
                    sourceTab === "youtube"
                      ? "online"
                      : sourceTab === "srt"
                        ? "srt"
                        : "local"
                  }
                  settings={qualitySettings}
                  onChange={setQualitySettings}
                  onOpenFullSettings={() => setSettingsOpen(true)}
                  disabled={!health?.online}
                />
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
                    placeholder="貼上 YouTube / ok.ru / Vimeo 等影片網址（沒字幕會自動跑 Whisper）"
                    className="flex-1 rounded-lg border border-white/[0.08] bg-[#161822] px-3 py-1.5 text-sm text-[#e4e6f0] placeholder:text-[#686d82] focus:border-teal-400/50 focus:outline-none select-text"
                  />
                  <div className="flex gap-2">
                    <button
                      type="submit"
                      disabled={isProcessing}
                      className="flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-teal-500 px-3.5 py-1.5 text-xs font-semibold text-zinc-950 transition hover:bg-teal-400 disabled:opacity-50 sm:flex-none"
                    >
                      {isProcessing ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Sparkles className="h-3.5 w-3.5" />
                      )}
                      抓字幕並翻譯
                    </button>
                    <button
                      type="button"
                      onClick={(e) => handleYouTubeSubmit(e, false)}
                      className="flex items-center gap-1.5 rounded-lg border border-white/[0.08] bg-white/[0.04] px-3 py-1.5 text-xs text-[#c8cce0] transition hover:bg-white/[0.08]"
                    >
                      <Play className="h-3.5 w-3.5" />
                      僅播放
                    </button>
                  </div>
                </form>
              )}

              {sourceTab === "media" && (
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={isProcessing}
                    onClick={() => handlePickLocalMedia(true)}
                    className="flex items-center gap-1.5 rounded-lg bg-teal-500 px-3.5 py-1.5 text-xs font-semibold text-zinc-950 transition hover:bg-teal-400 disabled:opacity-50"
                  >
                    <FolderOpen className="h-3.5 w-3.5" />
                    選擇本地影片並產生字幕
                  </button>
                  <button
                    type="button"
                    onClick={() => handlePickLocalMedia(false)}
                    className="flex items-center gap-1.5 rounded-lg border border-white/[0.08] bg-white/[0.04] px-3 py-1.5 text-xs font-medium text-[#c8cce0] transition hover:bg-white/[0.08]"
                  >
                    <Play className="h-3.5 w-3.5" />
                    僅載入影片（自動找同目錄字幕）
                  </button>
                  <span className="truncate text-xs text-[#82879e] select-text">
                    {selectedMediaName
                      ? `目前檔案：${selectedMediaName}`
                      : "支援直接把檔案拖進視窗，直連本機磁碟免上傳"}
                  </span>
                </div>
              )}

              {sourceTab === "srt" && (
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={handlePickSrtDialog}
                    className="flex items-center gap-1.5 rounded-lg border border-white/[0.08] bg-[#161822] px-3 py-1.5 text-xs font-medium text-[#c8cce0] transition hover:border-teal-400/50"
                  >
                    <Upload className="h-3.5 w-3.5" />
                    選擇 .srt / .vtt 檔
                  </button>
                  <button
                    type="button"
                    disabled={!selectedSrtFile || isProcessing}
                    onClick={handleTranslateSrt}
                    className="flex items-center gap-1.5 rounded-lg bg-teal-500 px-3.5 py-1.5 text-xs font-semibold text-zinc-950 transition hover:bg-teal-400 disabled:opacity-40"
                  >
                    {isProcessing ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Languages className="h-3.5 w-3.5" />
                    )}
                    串流翻譯成雙語
                  </button>
                  {selectedSrtFile && (
                    <span className="text-xs text-[#82879e]">
                      {selectedSrtFile.name}
                    </span>
                  )}
                </div>
              )}
            </section>

            {/* Main Cinema Workspace */}
            <section className="grid flex-1 grid-cols-1 items-stretch gap-4 lg:grid-cols-[minmax(0,1fr)_360px] xl:grid-cols-[minmax(0,1fr)_400px]">
              {/* Left: Video + Subtitle Control Bar */}
              <div className="flex flex-col space-y-3">
                {!activeUrl && !(sourceTab === "media" && !isLocalMedia) ? (
                  <NoVideoPlaceholder
                    onPickVideo={() => void handlePickMatchingVideo()}
                    onRestoreVideo={
                      stashedVideo
                        ? () => restoreVideo(stashedVideo)
                        : undefined
                    }
                  />
                ) : sourceTab === "media" && !isLocalMedia ? (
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
                    className="flex aspect-video max-h-[calc(100vh-260px)] min-h-[240px] w-full cursor-pointer flex-col items-center justify-center space-y-4 rounded-xl border border-dashed border-white/15 bg-[#161822]/85 p-8 text-center transition hover:border-teal-400/45 hover:bg-[#1a1d2a]"
                  >
                    <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-teal-500/15 ring-1 ring-teal-400/30">
                      <Film className="h-6 w-6 text-teal-400" />
                    </div>
                    <div className="space-y-1">
                      <p className="text-sm font-semibold text-[#e4e6f0]">
                        選擇本地影片，或直接把檔案拖曳到這裡
                      </p>
                      <p className="text-xs text-[#82879e]">
                        直連本機磁碟免上傳，支援 .mp4 / .mkv / .webm / .mov / .mp3 / .wav
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center justify-center gap-2">
                      <span className="inline-flex items-center gap-1.5 rounded-lg bg-teal-500 px-3.5 py-1.5 text-xs font-semibold text-zinc-950">
                        <FolderOpen className="h-3.5 w-3.5" />
                        選擇影片並產生雙語字幕
                      </span>
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          void handlePickLocalMedia(false);
                        }}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-white/[0.1] bg-white/[0.04] px-3 py-1.5 text-xs font-medium text-[#c8cce0] transition hover:bg-white/[0.08]"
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
                    playbackRate={playbackRate}
                    abLoop={abLoop}
                    togglePlaySignal={togglePlaySignal}
                    fullscreenSignal={fullscreenSignal}
                    onTimeUpdateMs={handleTimeUpdateMs}
                  />
                )}

                {/* Playback Navigation, Speed & A-B Loop Bar */}
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-white/[0.06] bg-[#242736]/75 px-3.5 py-2 text-xs">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <button
                      type="button"
                      disabled={cues.length === 0}
                      onClick={jumpPrevCue}
                      title="跳到上一句字幕（快捷鍵：← 或 [）"
                      className="flex items-center gap-1 rounded-lg border border-white/[0.08] bg-[#161822] px-2 py-1 text-[#c8cce0] transition hover:border-teal-400/40 hover:text-white disabled:opacity-40"
                    >
                      <SkipBack className="h-3.5 w-3.5" />
                      上一句
                    </button>
                    <button
                      type="button"
                      disabled={cues.length === 0}
                      onClick={replayCurrentCue}
                      title="重播目前這一句（快捷鍵：R）"
                      className="flex items-center gap-1 rounded-lg border border-white/[0.08] bg-[#161822] px-2 py-1 text-[#c8cce0] transition hover:border-teal-400/40 hover:text-white disabled:opacity-40"
                    >
                      <RotateCcw className="h-3.5 w-3.5" />
                      重播
                    </button>
                    <button
                      type="button"
                      disabled={cues.length === 0}
                      onClick={jumpNextCue}
                      title="跳到下一句字幕（快捷鍵：→ 或 ]）"
                      className="flex items-center gap-1 rounded-lg border border-white/[0.08] bg-[#161822] px-2 py-1 text-[#c8cce0] transition hover:border-teal-400/40 hover:text-white disabled:opacity-40"
                    >
                      下一句
                      <SkipForward className="h-3.5 w-3.5" />
                    </button>

                    <span className="mx-1 h-4 w-px bg-white/10" />

                    <button
                      type="button"
                      onClick={handleToggleAbLoop}
                      title="設定 A-B 區間循環（快捷鍵：A 設起點 / B 設終點 / C 清除）"
                      className={`flex items-center gap-1 rounded-lg border px-2.5 py-1 transition ${
                        abLoop
                          ? "border-teal-400/50 bg-teal-500/20 font-medium text-teal-200"
                          : "border-white/[0.08] bg-[#161822] text-[#c8cce0] hover:border-teal-400/40 hover:text-white"
                      }`}
                    >
                      <Repeat className="h-3.5 w-3.5" />
                      {!abLoop
                        ? "A-B 循環"
                        : abLoop.endMs === null
                          ? `設 B 點（A=${formatDisplayTime(abLoop.startMs)}）`
                          : `清除 A-B`}
                    </button>

                    <button
                      type="button"
                      disabled={!activeCue}
                      onClick={handleLoopActiveCue}
                      title="單句循環目前字幕（快捷鍵：L）"
                      className={`rounded-lg border px-2 py-1 transition disabled:opacity-40 ${
                        abLoop &&
                        activeCue &&
                        abLoop.startMs === activeCue.start &&
                        abLoop.endMs === activeCue.end
                          ? "border-amber-400/50 bg-amber-500/20 font-medium text-amber-200"
                          : "border-white/[0.08] bg-[#161822] text-[#969bb0] hover:text-white"
                      }`}
                    >
                      循環本句
                    </button>
                  </div>

                  <div className="flex items-center gap-2">
                    <div
                      className="flex items-center gap-0.5 rounded-lg bg-[#161822] p-0.5 ring-1 ring-white/[0.07]"
                      title="播放倍速（快捷鍵：- 降速 / + 加速 / 0 原速）"
                    >
                      {PLAYBACK_RATES.map((rate) => (
                        <button
                          key={rate}
                          type="button"
                          onClick={() => setPlaybackRate(rate)}
                          className={`rounded-md px-1.5 py-0.5 font-mono text-[11px] transition ${
                            Math.abs(playbackRate - rate) < 0.01
                              ? "bg-teal-500/20 font-semibold text-teal-300"
                              : "text-[#8c92aa] hover:text-[#e4e6f0]"
                          }`}
                        >
                          {rate}x
                        </button>
                      ))}
                    </div>

                    <button
                      type="button"
                      onClick={() => setFullscreenSignal((n) => n + 1)}
                      title="劇院全螢幕（保留自訂雙語字幕，快捷鍵：F）"
                      className="flex items-center gap-1 rounded-lg border border-white/[0.08] bg-[#161822] px-2 py-1 text-[#c8cce0] transition hover:border-teal-400/40 hover:bg-white/[0.08] hover:text-white"
                    >
                      <Maximize2 className="h-3.5 w-3.5" />
                      全螢幕
                    </button>

                    <button
                      type="button"
                      onClick={() => setShortcutHintOpen((v) => !v)}
                      title="查看播放快捷鍵"
                      className={`rounded-lg border p-1.5 transition ${
                        shortcutHintOpen
                          ? "border-teal-400/50 bg-teal-500/20 text-teal-200"
                          : "border-white/[0.08] bg-[#161822] text-[#969bb0] hover:text-white"
                      }`}
                    >
                      <Keyboard className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>

                {shortcutHintOpen && (
                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 rounded-xl border border-teal-400/25 bg-[#161822]/90 px-3.5 py-2 text-[11px] text-[#c8cce0]">
                    <span>
                      <kbd className="rounded bg-white/10 px-1.5 py-0.5 font-mono text-teal-300">←</kbd>{" "}
                      /{" "}
                      <kbd className="rounded bg-white/10 px-1.5 py-0.5 font-mono text-teal-300">→</kbd>{" "}
                      上下句
                    </span>
                    <span>
                      <kbd className="rounded bg-white/10 px-1.5 py-0.5 font-mono text-teal-300">R</kbd>{" "}
                      重播本句
                    </span>
                    <span>
                      <kbd className="rounded bg-white/10 px-1.5 py-0.5 font-mono text-teal-300">L</kbd>{" "}
                      循環本句
                    </span>
                    <span>
                      <kbd className="rounded bg-white/10 px-1.5 py-0.5 font-mono text-teal-300">A</kbd>{" "}
                      /{" "}
                      <kbd className="rounded bg-white/10 px-1.5 py-0.5 font-mono text-teal-300">B</kbd>{" "}
                      /{" "}
                      <kbd className="rounded bg-white/10 px-1.5 py-0.5 font-mono text-teal-300">C</kbd>{" "}
                      A-B 循環
                    </span>
                    <span>
                      <kbd className="rounded bg-white/10 px-1.5 py-0.5 font-mono text-teal-300">-</kbd>{" "}
                      /{" "}
                      <kbd className="rounded bg-white/10 px-1.5 py-0.5 font-mono text-teal-300">+</kbd>{" "}
                      /{" "}
                      <kbd className="rounded bg-white/10 px-1.5 py-0.5 font-mono text-teal-300">0</kbd>{" "}
                      倍速
                    </span>
                    <span>
                      <kbd className="rounded bg-white/10 px-1.5 py-0.5 font-mono text-teal-300">K</kbd>{" "}
                      播放／暫停
                    </span>
                    <span>
                      <kbd className="rounded bg-white/10 px-1.5 py-0.5 font-mono text-teal-300">F</kbd>{" "}
                      劇院全螢幕
                    </span>
                  </div>
                )}

                {/* Subtitle Toolbar */}
                <div className="flex flex-wrap items-center justify-between gap-2.5 rounded-xl border border-white/[0.06] bg-[#242736]/75 px-3.5 py-2.5 text-xs">
                  <div className="flex flex-wrap items-center gap-2.5">
                    <div className="flex items-center rounded-lg bg-[#161822] p-0.5 ring-1 ring-white/[0.07]">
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
                              : "text-[#8c92aa] hover:text-[#e4e6f0]"
                          }`}
                        >
                          {item.label}
                        </button>
                      ))}
                    </div>

                    <div className="flex items-center gap-0.5 rounded-lg bg-[#161822] p-0.5 ring-1 ring-white/[0.07]">
                      {(["sm", "md", "lg"] as const).map((size) => (
                        <button
                          key={size}
                          type="button"
                          onClick={() => setFontScale(size)}
                          className={`rounded-md px-2 py-1 uppercase transition ${
                            fontScale === size
                              ? "bg-white/[0.12] font-medium text-white"
                              : "text-[#8c92aa] hover:text-[#e4e6f0]"
                          }`}
                        >
                          {size}
                        </button>
                      ))}
                    </div>

                    <label className="flex items-center gap-2 text-[#8c92aa]">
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
                      className="flex items-center gap-1 rounded-lg border border-white/[0.08] bg-white/[0.04] px-2.5 py-1.5 text-[#c8cce0] transition hover:bg-white/[0.08]"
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
                    <button
                      type="button"
                      disabled={cues.length === 0}
                      onClick={handleDownloadAss}
                      title="匯出保留「中上英下」排版樣式的 ASS 雙語字幕"
                      className="flex items-center gap-1.5 rounded-lg border border-indigo-400/30 bg-indigo-500/15 px-3 py-1.5 font-medium text-indigo-300 transition hover:bg-indigo-500/25 disabled:opacity-40"
                    >
                      <Download className="h-3.5 w-3.5" />
                      儲存 ASS
                    </button>
                    <button
                      type="button"
                      disabled={cues.length === 0}
                      onClick={() => setSummaryOpen(true)}
                      title="生成或檢視 AI 章節大綱與 Markdown 筆記"
                      className="flex items-center gap-1.5 rounded-lg border border-purple-400/30 bg-purple-500/15 px-3 py-1.5 font-medium text-purple-300 transition hover:bg-purple-500/25 disabled:opacity-40"
                    >
                      <Sparkles className="h-3.5 w-3.5" />
                      AI 筆記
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
                canRetranslate={Boolean(currentJobId && health?.online)}
                retranslatingCueId={retranslatingCueId}
                glossaryCount={glossaryCount}
                onSelectCue={handleSelectCue}
                onUpdateCue={handleUpdateCue}
                onRetranslateCue={handleRetranslateCue}
                onOpenGlossary={() => setGlossaryOpen(true)}
                onRetranslateAll={
                  currentJobId &&
                  health?.online &&
                  !isProcessing &&
                  !resumableJob &&
                  retranslatingCueId === null &&
                  cues.length > 0
                    ? handleRetranslateAll
                    : undefined
                }
              />
            </section>
          </div>
        </main>
      </div>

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
        extraSections={<AgentSkillsSyncSection />}
        onSaved={(savedHealth: SavedHealthSnapshot) => {
          setHealth((prev) => ({
            ...(prev ?? { online: true }),
            ...savedHealth,
            online: true,
          }));
          void refreshHealth();
          void refreshQualitySettings();
        }}
      />

      <ManualModal
        open={manualOpen}
        onClose={() => setManualOpen(false)}
        onOpenExternal={desktop?.openExternal}
        variant="desktop"
      />

      <GlossaryModal
        open={glossaryOpen}
        apiBaseUrl={API_BASE_URL}
        onClose={() => setGlossaryOpen(false)}
        onSaved={(entries) => {
          setGlossaryCount(entries.length);
          setProgressText(`已儲存詞彙表（共 ${entries.length} 筆術語）`);
        }}
      />

      <SummaryModal
        open={summaryOpen}
        onClose={() => setSummaryOpen(false)}
        apiBaseUrl={API_BASE_URL}
        jobId={currentJobId}
        jobTitle={
          exportName || activeUrl || "EchoSub 影片筆記"
        }
        sourceUrl={isLocalMedia ? null : activeUrl}
        cues={cues}
        backendType={health?.backend}
        modelName={health?.model}
        onSeek={(seconds) => {
          seekToMs(seconds * 1000);
          setSummaryOpen(false);
        }}
        onExportMarkdown={
          desktop?.saveFileDialog
            ? async (content, defaultFilename) => {
                const defaultPath = selectedMediaPath && !subtitleFileName
                  ? buildDefaultExportPath(selectedMediaPath, "md")
                  : defaultFilename;
                const res = await desktop.saveFileDialog({
                  title: "儲存 AI 章節筆記（.md）",
                  defaultPath,
                  content,
                  filters: [{ name: "Markdown 筆記", extensions: ["md"] }],
                });
                if (res.saved && res.filePath) {
                  setProgressText(`已儲存筆記至：${res.filePath}`);
                }
              }
            : undefined
        }
      />

      <QueueDrawer
        open={queueOpen}
        onClose={() => setQueueOpen(false)}
        apiBaseUrl={API_BASE_URL}
        activeJobId={currentJobId}
        onSelectJob={(jobId, title) => {
          setSiblingSrtOffer(null);
          setSelectedMediaPath(null);
          setSelectedMediaName(title);
          setVideoTitle(title && !/^https?:\/\//i.test(title) ? title : null);
          void attachToJobStream(jobId, title);
        }}
        onEnqueueLocalFiles={
          desktop?.openMediaMultipleDialog ? handleEnqueueLocalFiles : undefined
        }
      />
    </div>
  );
}
