"use client";

import { type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import {
  Check,
  Cloud,
  Cpu,
  HardDriveDownload,
  Loader2,
  RefreshCw,
  Settings,
  Sparkles,
  X,
} from "lucide-react";

import { ComponentInstaller } from "./ComponentInstaller";
import type { TranslationQualityMode } from "./TranslationQualityPopover";

export type TranslatorBackendType = "local" | "openai" | "anthropic" | "gemini";

export interface AppSettingsPayload {
  configured: boolean;
  translator_backend: TranslatorBackendType;
  local_model_id: string;
  openai_base_url: string;
  openai_api_key_set: boolean;
  openai_api_key_preview: string;
  openai_model: string;
  openai_disable_thinking?: boolean;
  anthropic_base_url: string;
  anthropic_api_key_set: boolean;
  anthropic_api_key_preview: string;
  anthropic_model: string;
  gemini_base_url: string;
  gemini_api_key_set: boolean;
  gemini_api_key_preview: string;
  gemini_model: string;
  whisper_model_id: string;
  whisper_device: string;
  source_lang: string;
  target_lang: string;
  preload_on_startup: boolean;
  auto_summary?: "off" | "queue" | "all";
  online_translation_quality?: TranslationQualityMode;
  local_translation_quality?: TranslationQualityMode;
  srt_translation_quality?: TranslationQualityMode;
  high_quality_batch_size?: number;
  high_quality_auto_glossary?: boolean;
  supports_high_quality_batch?: boolean;
  /** 舊版後端沒有以下欄位，undefined 視為可用 */
  local_model_available?: boolean;
  local_model_downloaded?: boolean;
  whisper_gpu_available?: boolean;
}

export interface SavedHealthSnapshot {
  status?: string;
  configured?: boolean;
  backend?: string;
  model?: string | null;
  model_status?: "idle" | "loading" | "ready" | "error";
  model_error?: string | null;
  whisper_model?: string;
}

interface SettingsModalProps {
  open: boolean;
  apiBaseUrl: string;
  isFirstRun: boolean;
  onClose: () => void;
  onSaved: (health: SavedHealthSnapshot) => void;
  extraSections?: ReactNode;
}

const LOCAL_MODEL_PRESETS = [
  {
    id: "tencent/HY-MT1.5-1.8B",
    label: "HY-MT1.5-1.8B（推薦）",
    desc: "約 3.6 GB・建議 8 GB VRAM",
  },
  {
    id: "Qwen/Qwen3-4B",
    label: "Qwen3-4B",
    desc: "約 8 GB・建議 12 GB VRAM",
  },
  {
    id: "tencent/HY-MT1.5-7B",
    label: "HY-MT1.5-7B",
    desc: "約 14 GB・建議 16 GB+ VRAM",
  },
];

const OPENAI_API_PRESETS = [
  {
    label: "OpenAI",
    baseUrl: "https://api.openai.com/v1",
    apiKey: "",
    model: "gpt-4.1-mini",
    matchModel: false,
  },
  {
    label: "本機 Ollama（HY-MT 1.8B）",
    baseUrl: "http://localhost:11434/v1",
    apiKey: "ollama",
    model: "ali6parmak/hy-mt1.5:1.8b",
    matchModel: true,
  },
  {
    label: "本機 Ollama（Qwen3 8B）",
    baseUrl: "http://localhost:11434/v1",
    apiKey: "ollama",
    model: "qwen3:8b",
    matchModel: true,
  },
];

const CLAUDE_MODEL_PRESETS = [
  {
    id: "claude-haiku-5-5",
    label: "Claude Haiku 5.5（快速經濟）",
  },
  {
    id: "claude-sonnet-5-5",
    label: "Claude Sonnet 5.5（細膩翻譯）",
  },
];

const GEMINI_MODEL_PRESETS = [
  {
    id: "gemini-4-hydrogen",
    label: "Gemini 4 Hydrogen（推薦）",
  },
  {
    id: "gemini-4-carbon",
    label: "Gemini 4 Carbon（旗艦推理）",
  },
];

interface ProviderModelOption {
  id: string;
  label: string;
  /** 以下欄位只有支援載入狀態的端點（oMLX）才會回傳 */
  loaded?: boolean;
  loading?: boolean;
  size_bytes?: number | null;
}

interface ServerMemory {
  used_bytes: number;
  limit_bytes: number;
}

const formatGb = (bytes: number) => `${(bytes / 1024 ** 3).toFixed(1)} GB`;

function modelOptionLabel(model: ProviderModelOption) {
  if (model.loading) return `${model.label}（載入中）`;
  if (model.loaded) return `${model.label}（已載入）`;
  return model.label;
}

function ModelLoadHint({
  model,
  memory,
}: {
  model: ProviderModelOption | undefined;
  memory: ServerMemory | null;
}) {
  if (!model || model.loaded === undefined) return null;
  if (model.loading) {
    return <p className="text-[11px] text-zinc-400">伺服器正在載入此模型。</p>;
  }
  if (model.loaded) {
    return (
      <p className="text-[11px] text-teal-300">此模型已載入，可直接翻譯。</p>
    );
  }
  if (
    memory &&
    model.size_bytes &&
    memory.used_bytes + model.size_bytes > memory.limit_bytes
  ) {
    return (
      <p className="text-[11px] leading-relaxed text-amber-300/90">
        此模型尚未載入，記憶體可能不足：需要約 {formatGb(model.size_bytes)}
        ，目前已用 {formatGb(memory.used_bytes)}，上限{" "}
        {formatGb(memory.limit_bytes)}
        。伺服器若無法自動卸載其他模型（使用中或已釘選），翻譯會失敗；可改選已載入的模型，或先到伺服器卸載。
      </p>
    );
  }
  return (
    <p className="text-[11px] text-zinc-400">
      此模型尚未載入，第一次翻譯時需等候載入。
    </p>
  );
}

interface ModelSelectorFieldProps {
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
  models: ProviderModelOption[];
  loading: boolean;
  error: string | null;
  memory?: ServerMemory | null;
  onRefresh: () => void;
}

function ModelSelectorField({
  label,
  value,
  onChange,
  placeholder,
  models,
  loading,
  error,
  memory = null,
  onRefresh,
}: ModelSelectorFieldProps) {
  const [manualInput, setManualInput] = useState(false);
  const showDropdown = !manualInput && models.length > 0;
  const hasCurrentInList = models.some((m) => m.id === value);

  return (
    <div className="space-y-1">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <label className="whitespace-nowrap text-xs font-medium text-zinc-200">
          {label}
        </label>
        <div className="flex shrink-0 items-center gap-2.5">
          {models.length > 0 && (
            <button
              type="button"
              onClick={() => setManualInput((prev) => !prev)}
              className="whitespace-nowrap text-[11px] text-zinc-400 underline-offset-2 hover:text-zinc-200 hover:underline"
            >
              {manualInput ? "改用下拉選單" : "手動輸入"}
            </button>
          )}
          <button
            type="button"
            onClick={onRefresh}
            disabled={loading}
            title="向 API 端點重新查詢支援的模型清單"
            className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap text-[11px] text-teal-300 transition hover:text-teal-200 disabled:opacity-50"
          >
            <RefreshCw className={`h-3 w-3 ${loading ? "animate-spin" : ""}`} />
            {loading ? "查詢中…" : "查詢可用模型"}
          </button>
        </div>
      </div>

      {showDropdown ? (
        <select
          value={value}
          onChange={(e) => onChange(e.target.value)}
          className="w-full rounded-lg border border-white/10 bg-zinc-950 px-2.5 py-2 text-xs text-white outline-none focus:border-teal-400/60"
        >
          {!hasCurrentInList && value && (
            <option value={value}>{value}（目前設定）</option>
          )}
          {models.map((m) => (
            <option key={m.id} value={m.id}>
              {modelOptionLabel(m)}
            </option>
          ))}
        </select>
      ) : (
        <input
          type="text"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          required
          placeholder={placeholder}
          className="w-full rounded-lg border border-white/10 bg-zinc-950 px-3 py-2 text-xs text-white outline-none focus:border-teal-400/60"
        />
      )}

      <ModelLoadHint
        model={models.find((m) => m.id === value.trim())}
        memory={memory}
      />
      {error && <p className="text-[11px] text-amber-300/90">{error}</p>}
    </div>
  );
}

export default function SettingsModal(props: SettingsModalProps) {
  if (!props.open) return null;
  return <SettingsModalContent {...props} />;
}

function SettingsModalContent({
  apiBaseUrl,
  isFirstRun,
  onClose,
  onSaved,
  extraSections,
}: SettingsModalProps) {
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [backend, setBackend] = useState<TranslatorBackendType>("local");
  const [localModelId, setLocalModelId] = useState("tencent/HY-MT1.5-1.8B");

  const [openaiBaseUrl, setOpenaiBaseUrl] = useState("https://api.openai.com/v1");
  const [openaiApiKey, setOpenaiApiKey] = useState("");
  const [openaiKeyPreview, setOpenaiKeyPreview] = useState("");
  const [openaiModel, setOpenaiModel] = useState("gpt-4.1-mini");
  const [openaiDisableThinking, setOpenaiDisableThinking] = useState(false);

  const [anthropicBaseUrl, setAnthropicBaseUrl] = useState(
    "https://api.anthropic.com",
  );
  const [anthropicApiKey, setAnthropicApiKey] = useState("");
  const [anthropicKeyPreview, setAnthropicKeyPreview] = useState("");
  const [anthropicModel, setAnthropicModel] = useState("claude-haiku-5-5");

  const [geminiBaseUrl, setGeminiBaseUrl] = useState(
    "https://generativelanguage.googleapis.com/v1beta/openai/",
  );
  const [geminiApiKey, setGeminiApiKey] = useState("");
  const [geminiKeyPreview, setGeminiKeyPreview] = useState("");
  const [geminiModel, setGeminiModel] = useState("gemini-4-hydrogen");

  type CloudBackend = "openai" | "anthropic" | "gemini";
  const [providerModels, setProviderModels] = useState<
    Record<CloudBackend, ProviderModelOption[]>
  >({
    openai: [],
    anthropic: [],
    gemini: [],
  });
  const [openaiMemory, setOpenaiMemory] = useState<ServerMemory | null>(null);
  const [modelsLoading, setModelsLoading] = useState<
    Record<CloudBackend, boolean>
  >({
    openai: false,
    anthropic: false,
    gemini: false,
  });
  const [modelsError, setModelsError] = useState<
    Record<CloudBackend, string | null>
  >({
    openai: null,
    anthropic: null,
    gemini: null,
  });

  const [whisperModelId, setWhisperModelId] = useState("large-v3-turbo");
  const [sourceLang, setSourceLang] = useState("en");
  const [targetLang, setTargetLang] = useState("zh-TW");
  const [preloadOnStartup, setPreloadOnStartup] = useState(false);
  const [autoSummary, setAutoSummary] = useState<"off" | "queue" | "all">("off");
  const [onlineQuality, setOnlineQuality] = useState<TranslationQualityMode>("fast");
  const [localQuality, setLocalQuality] = useState<TranslationQualityMode>("high");
  const [srtQuality, setSrtQuality] = useState<TranslationQualityMode>("high");
  const [highQualityBatchSize, setHighQualityBatchSize] = useState(40);
  const [highQualityAutoGlossary, setHighQualityAutoGlossary] = useState(true);
  const [loadNow, setLoadNow] = useState(true);
  const [localAvailable, setLocalAvailable] = useState(true);
  const [whisperCpuOnly, setWhisperCpuOnly] = useState(false);
  const [downloadedModelId, setDownloadedModelId] = useState<string | null>(null);
  const [canInstallLocal, setCanInstallLocal] = useState(false);
  const componentsRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let cancelled = false;

    fetch(`${apiBaseUrl}/settings`, { cache: "no-store" })
      .then(async (res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return (await res.json()) as AppSettingsPayload;
      })
      .then((data) => {
        if (cancelled) return;
        const canUseLocal = data.local_model_available !== false;
        setLocalAvailable(canUseLocal);
        setDownloadedModelId(data.local_model_downloaded ? data.local_model_id : null);
        setWhisperCpuOnly(data.whisper_gpu_available === false);
        setBackend(
          data.translator_backend === "local" && !canUseLocal
            ? "openai"
            : data.translator_backend,
        );
        setLocalModelId(data.local_model_id);
        setOpenaiBaseUrl(data.openai_base_url);
        setOpenaiKeyPreview(data.openai_api_key_preview || "");
        setOpenaiModel(data.openai_model);
        setOpenaiDisableThinking(Boolean(data.openai_disable_thinking));
        setAnthropicBaseUrl(
          data.anthropic_base_url || "https://api.anthropic.com",
        );
        setAnthropicKeyPreview(data.anthropic_api_key_preview || "");
        setAnthropicModel(data.anthropic_model || "claude-haiku-5-5");
        setGeminiBaseUrl(
          data.gemini_base_url ||
            "https://generativelanguage.googleapis.com/v1beta/openai/",
        );
        setGeminiKeyPreview(data.gemini_api_key_preview || "");
        setGeminiModel(data.gemini_model || "gemini-4-hydrogen");
        setWhisperModelId(data.whisper_model_id);
        setSourceLang(data.source_lang);
        setTargetLang(data.target_lang);
        setPreloadOnStartup(Boolean(data.preload_on_startup));
        setAutoSummary(data.auto_summary ?? "off");
        setOnlineQuality(data.online_translation_quality ?? "fast");
        setLocalQuality(data.local_translation_quality ?? "high");
        setSrtQuality(data.srt_translation_quality ?? "high");
        setHighQualityBatchSize(data.high_quality_batch_size ?? 40);
        setHighQualityAutoGlossary(data.high_quality_auto_glossary ?? true);
      })
      .catch((err) => {
        if (cancelled) return;
        setError(
          `讀取設定失敗：${err instanceof Error ? err.message : "無法連線後端（請確認 echosub-api 已啟動）"}`,
        );
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [apiBaseUrl]);

  // 只更新可用功能，不覆蓋使用者尚未儲存的欄位
  const refreshCapabilities = useCallback(async () => {
    try {
      const res = await fetch(`${apiBaseUrl}/settings`, { cache: "no-store" });
      if (!res.ok) return;
      const data = (await res.json()) as AppSettingsPayload;
      setLocalAvailable(data.local_model_available !== false);
      setDownloadedModelId(data.local_model_downloaded ? data.local_model_id : null);
      setWhisperCpuOnly(data.whisper_gpu_available === false);
    } catch {
      // 下次開啟設定時會重新讀取
    }
  }, [apiBaseUrl]);

  const modelDownloaded = downloadedModelId !== null && downloadedModelId === localModelId.trim();

  const handleLocalCardClick = () => {
    if (localAvailable) {
      setBackend("local");
      return;
    }
    // 尚未安裝元件：帶使用者到安裝按鈕，由使用者自行決定是否下載
    const row = componentsRef.current?.querySelector<HTMLElement>(
      '[data-component="local-model"]',
    );
    row?.scrollIntoView({ behavior: "smooth", block: "center" });
    row?.querySelector<HTMLElement>("[data-install]")?.focus({ preventScroll: true });
  };

  const fetchProviderModels = async (
    target: CloudBackend,
    overrides?: { baseUrl?: string; apiKey?: string },
  ) => {
    setModelsLoading((prev) => ({ ...prev, [target]: true }));
    setModelsError((prev) => ({ ...prev, [target]: null }));
    try {
      const payload =
        target === "anthropic"
          ? {
              backend: "anthropic",
              base_url:
                (overrides?.baseUrl ?? anthropicBaseUrl).trim() || undefined,
              api_key:
                (overrides?.apiKey ?? anthropicApiKey).trim() || undefined,
            }
          : target === "gemini"
            ? {
                backend: "gemini",
                base_url:
                  (overrides?.baseUrl ?? geminiBaseUrl).trim() || undefined,
                api_key:
                  (overrides?.apiKey ?? geminiApiKey).trim() || undefined,
              }
            : {
                backend: "openai",
                base_url:
                  (overrides?.baseUrl ?? openaiBaseUrl).trim() || undefined,
                api_key:
                  (overrides?.apiKey ?? openaiApiKey).trim() || undefined,
              };

      const res = await fetch(`${apiBaseUrl}/settings/models`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        let message = `HTTP ${res.status}`;
        try {
          const errJson = (await res.json()) as { detail?: string };
          if (errJson?.detail) message = errJson.detail;
        } catch {
          // ignore non-json
        }
        throw new Error(message);
      }
      const data = (await res.json()) as {
        models?: ProviderModelOption[];
        memory?: ServerMemory | null;
      };
      const list = Array.isArray(data.models) ? data.models : [];
      setProviderModels((prev) => ({ ...prev, [target]: list }));
      if (target === "openai") setOpenaiMemory(data.memory ?? null);
      if (list.length === 0) {
        setModelsError((prev) => ({
          ...prev,
          [target]: "端點未回傳任何模型，可手動輸入模型名稱",
        }));
      }
    } catch (err) {
      // 查詢失敗時保留模型名稱清單，但清除過期的載入狀態與記憶體資訊，避免誤顯示「已載入」
      setProviderModels((prev) => ({
        ...prev,
        [target]: prev[target].map(({ id, label }) => ({ id, label })),
      }));
      if (target === "openai") setOpenaiMemory(null);
      setModelsError((prev) => ({
        ...prev,
        [target]: err instanceof Error ? err.message : "查詢模型清單失敗",
      }));
    } finally {
      setModelsLoading((prev) => ({ ...prev, [target]: false }));
    }
  };

  useEffect(() => {
    if (!open || loading || backend === "local") return;
    if (providerModels[backend].length > 0) return;

    const canAutoFetch =
      backend === "openai"
        ? Boolean(
            openaiApiKey.trim() ||
              openaiKeyPreview ||
              /localhost|127\.0\.0\.1|ollama/i.test(openaiBaseUrl),
          )
        : backend === "anthropic"
          ? Boolean(anthropicApiKey.trim() || anthropicKeyPreview)
          : Boolean(geminiApiKey.trim() || geminiKeyPreview);

    if (canAutoFetch) {
      void fetchProviderModels(backend);
    }
    // 僅在開啟視窗或切換後端時自動查詢一次，避免輸入過程重複請求
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, loading, backend]);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);

    try {
      const res = await fetch(`${apiBaseUrl}/settings`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          translator_backend: backend,
          local_model_id: localModelId.trim(),
          openai_base_url: openaiBaseUrl.trim(),
          openai_api_key: openaiApiKey.trim() || undefined,
          openai_model: openaiModel.trim(),
          openai_disable_thinking: openaiDisableThinking,
          anthropic_base_url: anthropicBaseUrl.trim(),
          anthropic_api_key: anthropicApiKey.trim() || undefined,
          anthropic_model: anthropicModel.trim(),
          gemini_base_url: geminiBaseUrl.trim(),
          gemini_api_key: geminiApiKey.trim() || undefined,
          gemini_model: geminiModel.trim(),
          whisper_model_id: whisperModelId,
          source_lang: sourceLang,
          target_lang: targetLang,
          preload_on_startup: preloadOnStartup,
          auto_summary: autoSummary,
          online_translation_quality: onlineQuality,
          local_translation_quality: localQuality,
          srt_translation_quality: srtQuality,
          high_quality_batch_size: highQualityBatchSize,
          high_quality_auto_glossary: highQualityAutoGlossary,
          load_now: backend === "local" ? loadNow : true,
        }),
      });
      if (!res.ok) {
        const detail = await res.text();
        throw new Error(detail || `HTTP ${res.status}`);
      }
      const data = (await res.json()) as { health?: SavedHealthSnapshot };
      onSaved(data.health ?? { configured: true });
      onClose();
    } catch (err) {
      setError(
        `儲存設定失敗：${err instanceof Error ? err.message : "請確認後端是否運行中"}`,
      );
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
      <div className="w-full max-w-2xl overflow-hidden rounded-2xl border border-white/15 bg-zinc-950 shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-white/10 px-5 py-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-teal-500/15 ring-1 ring-teal-400/30">
              <Settings className="h-4 w-4 text-teal-400" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-sm font-semibold text-white">
                  翻譯引擎與 API 設定
                </h2>
                {isFirstRun && (
                  <span className="rounded-full bg-amber-500/20 px-2 py-0.5 text-[11px] font-medium text-amber-300 ring-1 ring-amber-400/30">
                    首次啟動設定
                  </span>
                )}
              </div>
              <p className="text-xs text-zinc-400">
                可選擇離線本機模型，或直接輸入 OpenAI / Claude / Gemini / Ollama API 金鑰
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-zinc-400 transition hover:bg-white/10 hover:text-white"
            aria-label="關閉設定"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form
          onSubmit={handleSave}
          className="max-h-[80vh] overflow-y-auto p-5 space-y-5"
        >
          {loading ? (
            <div className="flex items-center justify-center gap-2 py-12 text-xs text-zinc-400">
              <Loader2 className="h-4 w-4 animate-spin text-teal-400" />
              正在讀取目前設定...
            </div>
          ) : (
            <>
              {isFirstRun && (
                <div className="rounded-xl border border-teal-400/25 bg-teal-500/10 px-3.5 py-2.5 text-xs text-teal-100 leading-relaxed">
                  EchoSub 預設不會在啟動時自動下載大型模型。如果你沒有獨立顯卡或不想佔用磁碟空間，可以直接選擇{" "}
                  <strong>OpenAI API</strong> 或 <strong>Anthropic Claude</strong>。
                </div>
              )}

              {/* Mode Selector */}
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <button
                  type="button"
                  onClick={handleLocalCardClick}
                  disabled={!localAvailable && !canInstallLocal}
                  className={`flex flex-col items-start gap-1.5 rounded-xl border p-3.5 text-left transition disabled:cursor-not-allowed disabled:opacity-50 ${
                    backend === "local"
                      ? "border-teal-400/60 bg-teal-500/15 text-white"
                      : "border-white/10 bg-zinc-900/70 text-zinc-300 hover:border-white/20"
                  }`}
                >
                  <div className="flex w-full items-center justify-between">
                    <span className="flex items-center gap-1.5 text-xs font-semibold">
                      <Cpu className="h-4 w-4 text-teal-400" />
                      本機離線模型
                    </span>
                    {backend === "local" && (
                      <Check className="h-4 w-4 text-teal-400" />
                    )}
                    {!localAvailable && canInstallLocal && (
                      <span className="rounded-full border border-amber-400/40 bg-amber-500/10 px-2 py-0.5 text-[10px] text-amber-200">
                        需安裝元件
                      </span>
                    )}
                  </div>
                  <p className="text-[11px] text-zinc-400">
                    {localAvailable
                      ? modelDownloaded
                        ? "離線免費，模型已下載（建議 8 GB+ VRAM）"
                        : "離線免費，需下載權重（建議 8 GB+ VRAM）"
                      : canInstallLocal
                        ? modelDownloaded
                          ? "模型已下載，只缺執行程式（離線翻譯元件），點此前往安裝"
                          : "需安裝離線翻譯元件，點此前往安裝"
                        : "需 NVIDIA 顯示卡與離線翻譯元件；想在本機翻譯可改用 Ollama"}
                  </p>
                </button>

                <button
                  type="button"
                  onClick={() => setBackend("openai")}
                  className={`flex flex-col items-start gap-1.5 rounded-xl border p-3.5 text-left transition ${
                    backend === "openai"
                      ? "border-teal-400/60 bg-teal-500/15 text-white"
                      : "border-white/10 bg-zinc-900/70 text-zinc-300 hover:border-white/20"
                  }`}
                >
                  <div className="flex w-full items-center justify-between">
                    <span className="flex items-center gap-1.5 text-xs font-semibold">
                      <Cloud className="h-4 w-4 text-teal-400" />
                      OpenAI / Ollama 相容 API
                    </span>
                    {backend === "openai" && (
                      <Check className="h-4 w-4 text-teal-400" />
                    )}
                  </div>
                  <p className="text-[11px] text-zinc-400">
                    支援 OpenAI 官方、本機 Ollama 或任何相容端點
                  </p>
                </button>

                <button
                  type="button"
                  onClick={() => setBackend("anthropic")}
                  className={`flex flex-col items-start gap-1.5 rounded-xl border p-3.5 text-left transition ${
                    backend === "anthropic"
                      ? "border-teal-400/60 bg-teal-500/15 text-white"
                      : "border-white/10 bg-zinc-900/70 text-zinc-300 hover:border-white/20"
                  }`}
                >
                  <div className="flex w-full items-center justify-between">
                    <span className="flex items-center gap-1.5 text-xs font-semibold">
                      <Sparkles className="h-4 w-4 text-teal-400" />
                      Anthropic Claude
                    </span>
                    {backend === "anthropic" && (
                      <Check className="h-4 w-4 text-teal-400" />
                    )}
                  </div>
                  <p className="text-[11px] text-zinc-400">
                    原生 Claude Messages API（Haiku / Sonnet）
                  </p>
                </button>

                <button
                  type="button"
                  onClick={() => setBackend("gemini")}
                  className={`flex flex-col items-start gap-1.5 rounded-xl border p-3.5 text-left transition ${
                    backend === "gemini"
                      ? "border-teal-400/60 bg-teal-500/15 text-white"
                      : "border-white/10 bg-zinc-900/70 text-zinc-300 hover:border-white/20"
                  }`}
                >
                  <div className="flex w-full items-center justify-between">
                    <span className="flex items-center gap-1.5 text-xs font-semibold">
                      <Sparkles className="h-4 w-4 text-teal-400" />
                      Google Gemini
                    </span>
                    {backend === "gemini" && (
                      <Check className="h-4 w-4 text-teal-400" />
                    )}
                  </div>
                  <p className="text-[11px] text-zinc-400">
                    Google Gemini API（Hydrogen / Carbon）
                  </p>
                </button>
              </div>

              <div ref={componentsRef} className="empty:hidden">
                <ComponentInstaller
                  apiBaseUrl={apiBaseUrl}
                  onInstalled={refreshCapabilities}
                  onLocalModelListed={setCanInstallLocal}
                  modelDownloaded={modelDownloaded}
                />
              </div>

              {/* Mode-specific config */}
              {backend === "local" && (
                <div className="space-y-3 rounded-xl border border-white/10 bg-zinc-900/50 p-4">
                  <div className="space-y-1.5">
                    <label className="text-xs font-medium text-zinc-200">
                      本地翻譯模型（Hugging Face Model ID）
                    </label>
                    <div className="flex flex-wrap gap-1.5">
                      {LOCAL_MODEL_PRESETS.map((preset) => (
                        <button
                          key={preset.id}
                          type="button"
                          onClick={() => setLocalModelId(preset.id)}
                          className={`rounded-lg border px-2.5 py-1 text-[11px] transition ${
                            localModelId === preset.id
                              ? "border-teal-400/60 bg-teal-500/20 text-teal-200"
                              : "border-white/10 bg-zinc-900 text-zinc-400 hover:text-zinc-200"
                          }`}
                          title={preset.desc}
                        >
                          {preset.label}
                        </button>
                      ))}
                    </div>
                    <input
                      type="text"
                      value={localModelId}
                      onChange={(e) => setLocalModelId(e.target.value)}
                      required
                      className="w-full rounded-lg border border-white/10 bg-zinc-950 px-3 py-2 text-xs text-white outline-none focus:border-teal-400/60"
                    />
                    <p className="flex items-center gap-1.5 text-[11px] text-zinc-400">
                      <HardDriveDownload className="h-3.5 w-3.5 shrink-0 text-amber-400" />
                      {modelDownloaded
                        ? "此模型已在電腦裡，不需重新下載。"
                        : "預設 HY-MT1.5-1.8B 約 3.6 GB，僅在確認儲存或開始翻譯時才會下載。"}
                    </p>
                  </div>

                  <div className="space-y-2 pt-1">
                    <label className="flex items-center gap-2 text-xs text-zinc-300 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={loadNow}
                        onChange={(e) => setLoadNow(e.target.checked)}
                        className="rounded border-white/20 bg-zinc-900 accent-teal-500"
                      />
                      儲存後立即下載／載入翻譯模型（取消勾選則等到開始翻譯時才載入）
                    </label>
                    <label className="flex items-center gap-2 text-xs text-zinc-400 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={preloadOnStartup}
                        onChange={(e) => setPreloadOnStartup(e.target.checked)}
                        className="rounded border-white/20 bg-zinc-900 accent-teal-500"
                      />
                      之後每次啟動 EchoSub 時自動在背景預載此模型
                    </label>
                  </div>
                </div>
              )}

              {backend === "openai" && (
                <div className="space-y-3 rounded-xl border border-white/10 bg-zinc-900/50 p-4">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="text-[11px] text-zinc-400 mr-1">
                      快速填入：
                    </span>
                    {OPENAI_API_PRESETS.map((preset) => {
                      const normalizedBase = openaiBaseUrl
                        .trim()
                        .replace(/\/+$/, "");
                      const presetBase = preset.baseUrl.replace(/\/+$/, "");
                      const isActive =
                        normalizedBase === presetBase &&
                        (!preset.matchModel ||
                          openaiModel.trim() === preset.model);
                      return (
                        <button
                          key={preset.label}
                          type="button"
                          onClick={() => {
                            setOpenaiBaseUrl(preset.baseUrl);
                            setOpenaiModel(preset.model);
                            if (preset.apiKey) setOpenaiApiKey(preset.apiKey);
                            setProviderModels((prev) => ({
                              ...prev,
                              openai: [],
                            }));
                            setModelsError((prev) => ({
                              ...prev,
                              openai: null,
                            }));
                            void fetchProviderModels("openai", {
                              baseUrl: preset.baseUrl,
                              apiKey: preset.apiKey || undefined,
                            });
                          }}
                          className={`rounded-lg border px-2.5 py-1 text-[11px] transition ${
                            isActive
                              ? "border-teal-400/60 bg-teal-500/20 text-teal-200"
                              : "border-white/10 bg-zinc-900 text-zinc-300 hover:border-teal-400/50 hover:text-white"
                          }`}
                        >
                          {preset.label}
                        </button>
                      );
                    })}
                  </div>

                  <ModelSelectorField
                    label="模型名稱（Model）"
                    value={openaiModel}
                    onChange={setOpenaiModel}
                    placeholder="ali6parmak/hy-mt1.5:1.8b / qwen3:8b"
                    models={providerModels.openai}
                    loading={modelsLoading.openai}
                    error={modelsError.openai}
                    memory={openaiMemory}
                    onRefresh={() => void fetchProviderModels("openai")}
                  />

                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                    <div className="space-y-1">
                      <label className="text-xs font-medium text-zinc-200">
                        OpenAI API Key
                      </label>
                      <input
                        type="password"
                        value={openaiApiKey}
                        onChange={(e) => setOpenaiApiKey(e.target.value)}
                        placeholder={
                          openaiKeyPreview
                            ? `已設定（${openaiKeyPreview}），留空維持不變`
                            : "sk-...（Ollama 可填 ollama）"
                        }
                        className="w-full rounded-lg border border-white/10 bg-zinc-950 px-3 py-2 text-xs text-white outline-none focus:border-teal-400/60"
                      />
                    </div>

                    <div className="space-y-1">
                      <label className="text-xs font-medium text-zinc-200">
                        OpenAI / 相容 API Base URL
                      </label>
                      <input
                        type="url"
                        value={openaiBaseUrl}
                        onChange={(e) => {
                          setOpenaiBaseUrl(e.target.value);
                          setProviderModels((prev) => ({
                            ...prev,
                            openai: [],
                          }));
                        }}
                        required
                        placeholder="https://api.openai.com/v1"
                        className="w-full rounded-lg border border-white/10 bg-zinc-950 px-3 py-2 text-xs text-white outline-none focus:border-teal-400/60"
                      />
                    </div>
                  </div>

                  <label className="flex items-start gap-2 text-xs text-zinc-300 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={openaiDisableThinking}
                      onChange={(e) => setOpenaiDisableThinking(e.target.checked)}
                      className="mt-0.5 rounded border-white/20 bg-zinc-900 accent-teal-500"
                    />
                    <span>
                      關閉模型思考（Qwen3 等推理模型可大幅加速翻譯）
                      <span className="block text-[11px] text-zinc-500">
                        Ollama 自動改送 reasoning_effort=none，vLLM / oMLX / llama.cpp 等端點送 enable_thinking=false；官方 OpenAI 等不支援的端點請保持關閉。
                      </span>
                    </span>
                  </label>
                </div>
              )}

              {backend === "anthropic" && (
                <div className="space-y-3 rounded-xl border border-white/10 bg-zinc-900/50 p-4">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="text-[11px] text-zinc-400 mr-1">
                      推薦模型：
                    </span>
                    {CLAUDE_MODEL_PRESETS.map((preset) => (
                      <button
                        key={preset.id}
                        type="button"
                        onClick={() => setAnthropicModel(preset.id)}
                        className={`rounded-lg border px-2.5 py-1 text-[11px] transition ${
                          anthropicModel === preset.id
                            ? "border-teal-400/60 bg-teal-500/20 text-teal-200"
                            : "border-white/10 bg-zinc-900 text-zinc-300 hover:border-teal-400/50 hover:text-white"
                        }`}
                      >
                        {preset.label}
                      </button>
                    ))}
                  </div>

                  <ModelSelectorField
                    label="Claude 模型名稱（Model）"
                    value={anthropicModel}
                    onChange={setAnthropicModel}
                    placeholder="claude-haiku-5-5"
                    models={providerModels.anthropic}
                    loading={modelsLoading.anthropic}
                    error={modelsError.anthropic}
                    onRefresh={() => void fetchProviderModels("anthropic")}
                  />

                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                    <div className="space-y-1">
                      <label className="text-xs font-medium text-zinc-200">
                        Claude API Key
                      </label>
                      <input
                        type="password"
                        value={anthropicApiKey}
                        onChange={(e) => setAnthropicApiKey(e.target.value)}
                        placeholder={
                          anthropicKeyPreview
                            ? `已設定（${anthropicKeyPreview}），留空維持不變`
                            : "sk-ant-..."
                        }
                        className="w-full rounded-lg border border-white/10 bg-zinc-950 px-3 py-2 text-xs text-white outline-none focus:border-teal-400/60"
                      />
                    </div>

                    <div className="space-y-1">
                      <label className="text-xs font-medium text-zinc-200">
                        Anthropic API Base URL
                      </label>
                      <input
                        type="url"
                        value={anthropicBaseUrl}
                        onChange={(e) => {
                          setAnthropicBaseUrl(e.target.value);
                          setProviderModels((prev) => ({
                            ...prev,
                            anthropic: [],
                          }));
                        }}
                        required
                        placeholder="https://api.anthropic.com"
                        className="w-full rounded-lg border border-white/10 bg-zinc-950 px-3 py-2 text-xs text-white outline-none focus:border-teal-400/60"
                      />
                    </div>
                  </div>
                </div>
              )}

              {backend === "gemini" && (
                <div className="space-y-3 rounded-xl border border-white/10 bg-zinc-900/50 p-4">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="text-[11px] text-zinc-400 mr-1">
                      推薦模型：
                    </span>
                    {GEMINI_MODEL_PRESETS.map((preset) => (
                      <button
                        key={preset.id}
                        type="button"
                        onClick={() => setGeminiModel(preset.id)}
                        className={`rounded-lg border px-2.5 py-1 text-[11px] transition ${
                          geminiModel === preset.id
                            ? "border-teal-400/60 bg-teal-500/20 text-teal-200"
                            : "border-white/10 bg-zinc-900 text-zinc-300 hover:border-teal-400/50 hover:text-white"
                        }`}
                      >
                        {preset.label}
                      </button>
                    ))}
                  </div>

                  <ModelSelectorField
                    label="Gemini 模型名稱（Model）"
                    value={geminiModel}
                    onChange={setGeminiModel}
                    placeholder="gemini-4-hydrogen"
                    models={providerModels.gemini}
                    loading={modelsLoading.gemini}
                    error={modelsError.gemini}
                    onRefresh={() => void fetchProviderModels("gemini")}
                  />

                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                    <div className="space-y-1">
                      <label className="text-xs font-medium text-zinc-200">
                        Gemini API Key
                      </label>
                      <input
                        type="password"
                        value={geminiApiKey}
                        onChange={(e) => setGeminiApiKey(e.target.value)}
                        placeholder={
                          geminiKeyPreview
                            ? `已設定（${geminiKeyPreview}），留空維持不變`
                            : "AIza..."
                        }
                        className="w-full rounded-lg border border-white/10 bg-zinc-950 px-3 py-2 text-xs text-white outline-none focus:border-teal-400/60"
                      />
                    </div>

                    <div className="space-y-1">
                      <label className="text-xs font-medium text-zinc-200">
                        Gemini API Base URL
                      </label>
                      <input
                        type="url"
                        value={geminiBaseUrl}
                        onChange={(e) => {
                          setGeminiBaseUrl(e.target.value);
                          setProviderModels((prev) => ({
                            ...prev,
                            gemini: [],
                          }));
                        }}
                        required
                        placeholder="https://generativelanguage.googleapis.com/v1beta/openai/"
                        className="w-full rounded-lg border border-white/10 bg-zinc-950 px-3 py-2 text-xs text-white outline-none focus:border-teal-400/60"
                      />
                    </div>
                  </div>
                </div>
              )}

              {/* Whisper & Language */}
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3 rounded-xl border border-white/10 bg-zinc-900/40 p-4">
                <div className="space-y-1">
                  <label className="text-xs font-medium text-zinc-200">
                    Whisper 語音模型
                  </label>
                  <select
                    value={whisperModelId}
                    onChange={(e) => setWhisperModelId(e.target.value)}
                    className="w-full rounded-lg border border-white/10 bg-zinc-950 px-2.5 py-2 text-xs text-white outline-none focus:border-teal-400/60"
                  >
                    <option value="large-v3-turbo">
                      large-v3-turbo（約 1.6 GB）
                    </option>
                    <option value="small">small（約 500 MB）</option>
                    <option value="base">base（約 150 MB）</option>
                  </select>
                </div>

                <div className="space-y-1">
                  <label className="text-xs font-medium text-zinc-200">
                    預設來源語言
                  </label>
                  <select
                    value={sourceLang}
                    onChange={(e) => setSourceLang(e.target.value)}
                    className="w-full rounded-lg border border-white/10 bg-zinc-950 px-2.5 py-2 text-xs text-white outline-none focus:border-teal-400/60"
                  >
                    <option value="en">英文 (en)</option>
                    <option value="es">西班牙文 (es)</option>
                    <option value="it">義大利文 (it)</option>
                    <option value="ja">日文 (ja)</option>
                    <option value="ko">韓文 (ko)</option>
                    <option value="zh-CN">簡體中文 (zh-CN)</option>
                  </select>
                </div>

                <div className="space-y-1">
                  <label className="text-xs font-medium text-zinc-200">
                    預設目標語言
                  </label>
                  <select
                    value={targetLang}
                    onChange={(e) => setTargetLang(e.target.value)}
                    className="w-full rounded-lg border border-white/10 bg-zinc-950 px-2.5 py-2 text-xs text-white outline-none focus:border-teal-400/60"
                  >
                    <option value="zh-TW">繁體中文・台灣 (zh-TW)</option>
                    <option value="zh-CN">簡體中文 (zh-CN)</option>
                    <option value="en">英文 (en)</option>
                    <option value="ja">日文 (ja)</option>
                  </select>
                </div>

                <p className="sm:col-span-3 text-[11px] text-zinc-500">
                  Whisper 僅於影片沒有現成字幕或開啟本地影音檔時才會延遲下載與載入，平常不佔 VRAM。
                  {whisperCpuOnly &&
                    "目前以 CPU 辨識語音，速度較慢，建議選用 small 或 base。"}
                </p>
              </div>

              {/* Translation Quality */}
              <div className="space-y-3 rounded-xl border border-white/10 bg-zinc-900/40 p-4">
                <div>
                  <h3 className="text-xs font-medium text-zinc-200">
                    翻譯品質預設行為
                  </h3>
                  <p className="mt-0.5 text-[11px] text-zinc-500">
                    「快速」為逐句即時串流；「高品質」採用批次上下文、TSV 索引防錯行與自動專有名詞表（HY-MT 等單句模型會自動退回逐句）。
                  </p>
                </div>

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <div className="space-y-1">
                    <label className="text-xs font-medium text-zinc-300">
                      線上影片預設
                    </label>
                    <select
                      value={onlineQuality}
                      onChange={(e) =>
                        setOnlineQuality(e.target.value as TranslationQualityMode)
                      }
                      className="w-full rounded-lg border border-white/10 bg-zinc-950 px-2.5 py-2 text-xs text-white outline-none focus:border-teal-400/60"
                    >
                      <option value="fast">快速（即時串流，預設）</option>
                      <option value="high">高品質（批次上下文）</option>
                    </select>
                  </div>

                  <div className="space-y-1">
                    <label className="text-xs font-medium text-zinc-300">
                      本地影音預設
                    </label>
                    <select
                      value={localQuality}
                      onChange={(e) =>
                        setLocalQuality(e.target.value as TranslationQualityMode)
                      }
                      className="w-full rounded-lg border border-white/10 bg-zinc-950 px-2.5 py-2 text-xs text-white outline-none focus:border-teal-400/60"
                    >
                      <option value="fast">快速（即時串流）</option>
                      <option value="high">高品質（批次上下文，預設）</option>
                    </select>
                  </div>

                  <div className="space-y-1">
                    <label className="text-xs font-medium text-zinc-300">
                      SRT / VTT 預設
                    </label>
                    <select
                      value={srtQuality}
                      onChange={(e) =>
                        setSrtQuality(e.target.value as TranslationQualityMode)
                      }
                      className="w-full rounded-lg border border-white/10 bg-zinc-950 px-2.5 py-2 text-xs text-white outline-none focus:border-teal-400/60"
                    >
                      <option value="fast">快速（即時串流）</option>
                      <option value="high">高品質（批次上下文，預設）</option>
                    </select>
                  </div>
                </div>

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 pt-1">
                  <div className="space-y-1">
                    <label className="text-xs font-medium text-zinc-300">
                      高品質每批句數
                    </label>
                    <select
                      value={highQualityBatchSize}
                      onChange={(e) =>
                        setHighQualityBatchSize(Number(e.target.value))
                      }
                      className="w-full rounded-lg border border-white/10 bg-zinc-950 px-2.5 py-2 text-xs text-white outline-none focus:border-teal-400/60"
                    >
                      <option value={20}>20 句（較快出字、適合較小模型）</option>
                      <option value={40}>40 句（平衡，預設）</option>
                      <option value={60}>60 句（更長上下文）</option>
                      <option value={80}>80 句（適合大型雲端模型）</option>
                    </select>
                  </div>

                  <div className="flex items-end pb-1">
                    <label className="flex cursor-pointer items-center gap-2 text-xs text-zinc-200">
                      <input
                        type="checkbox"
                        checked={highQualityAutoGlossary}
                        onChange={(e) =>
                          setHighQualityAutoGlossary(e.target.checked)
                        }
                        className="h-3.5 w-3.5 rounded border-white/20 bg-zinc-950 accent-teal-500"
                      />
                      <span>高品質模式自動抽取專有名詞表</span>
                    </label>
                  </div>
                </div>
              </div>

              {/* Auto Summary */}
              <div className="space-y-1.5 rounded-xl border border-white/10 bg-zinc-900/40 p-4">
                <label className="text-xs font-medium text-zinc-200">
                  AI 章節筆記自動生成
                </label>
                <select
                  value={autoSummary}
                  onChange={(e) =>
                    setAutoSummary(e.target.value as "off" | "queue" | "all")
                  }
                  className="w-full rounded-lg border border-white/10 bg-zinc-950 px-2.5 py-2 text-xs text-white outline-none focus:border-teal-400/60"
                >
                  <option value="off">關閉（僅手動點擊生成，預設）</option>
                  <option value="queue">僅批次佇列完成後自動生成</option>
                  <option value="all">佇列與一般單片任務完成後皆自動生成</option>
                </select>
                <p className="text-[11px] text-zinc-500">
                  僅在使用 OpenAI / Claude / Gemini / Ollama 等通用模型時觸發；本地翻譯模型不會自動生成。
                </p>
              </div>

              {extraSections}

              {error && (
                <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-3.5 py-2.5 text-xs text-rose-200">
                  {error}
                </div>
              )}

              {/* Footer */}
              <div className="flex items-center justify-end gap-2 border-t border-white/10 pt-4">
                <button
                  type="button"
                  onClick={onClose}
                  className="rounded-xl border border-white/10 bg-white/5 px-4 py-2 text-xs font-medium text-zinc-300 transition hover:bg-white/10"
                >
                  稍後再說
                </button>
                <button
                  type="submit"
                  disabled={saving}
                  className="flex items-center gap-1.5 rounded-xl bg-teal-500 px-4 py-2 text-xs font-semibold text-zinc-950 transition hover:bg-teal-400 disabled:opacity-50"
                >
                  {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                  {backend === "local" && loadNow
                    ? "儲存並載入模型"
                    : "儲存設定"}
                </button>
              </div>
            </>
          )}
        </form>
      </div>
    </div>
  );
}
