import { useEffect, useState } from "react";
import {
  Check,
  Cloud,
  Cpu,
  HardDriveDownload,
  Loader2,
  Settings,
  X,
} from "lucide-react";

export interface AppSettingsPayload {
  configured: boolean;
  translator_backend: "local" | "openai";
  local_model_id: string;
  openai_base_url: string;
  openai_api_key_set: boolean;
  openai_api_key_preview: string;
  openai_model: string;
  whisper_model_id: string;
  whisper_device: string;
  source_lang: string;
  target_lang: string;
  preload_on_startup: boolean;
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

const API_PRESETS = [
  {
    label: "本機 Ollama",
    baseUrl: "http://localhost:11434/v1",
    apiKey: "ollama",
    model: "qwen3:8b",
  },
  {
    label: "OpenAI",
    baseUrl: "https://api.openai.com/v1",
    apiKey: "",
    model: "gpt-4o-mini",
  },
  {
    label: "Google Gemini",
    baseUrl: "https://generativelanguage.googleapis.com/v1beta/openai/",
    apiKey: "",
    model: "gemini-2.5-flash",
  },
];

export default function SettingsModal({
  open,
  apiBaseUrl,
  isFirstRun,
  onClose,
  onSaved,
}: SettingsModalProps) {
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [backend, setBackend] = useState<"local" | "openai">("local");
  const [localModelId, setLocalModelId] = useState("tencent/HY-MT1.5-1.8B");
  const [openaiBaseUrl, setOpenaiBaseUrl] = useState("http://localhost:11434/v1");
  const [openaiApiKey, setOpenaiApiKey] = useState("");
  const [apiKeyPreview, setApiKeyPreview] = useState("");
  const [openaiModel, setOpenaiModel] = useState("qwen3:8b");
  const [whisperModelId, setWhisperModelId] = useState("large-v3-turbo");
  const [sourceLang, setSourceLang] = useState("en");
  const [targetLang, setTargetLang] = useState("zh-TW");
  const [preloadOnStartup, setPreloadOnStartup] = useState(false);
  const [loadNow, setLoadNow] = useState(true);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setError(null);
    setLoading(true);
    setOpenaiApiKey("");

    fetch(`${apiBaseUrl}/settings`, { cache: "no-store" })
      .then(async (res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return (await res.json()) as AppSettingsPayload;
      })
      .then((data) => {
        if (cancelled) return;
        setBackend(data.translator_backend);
        setLocalModelId(data.local_model_id);
        setOpenaiBaseUrl(data.openai_base_url);
        setApiKeyPreview(data.openai_api_key_preview || "");
        setOpenaiModel(data.openai_model);
        setWhisperModelId(data.whisper_model_id);
        setSourceLang(data.source_lang);
        setTargetLang(data.target_lang);
        setPreloadOnStartup(Boolean(data.preload_on_startup));
      })
      .catch((err) => {
        if (cancelled) return;
        setError(
          `讀取設定失敗：${err instanceof Error ? err.message : "無法連線後端"}`,
        );
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [open, apiBaseUrl]);

  if (!open) return null;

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
          whisper_model_id: whisperModelId,
          source_lang: sourceLang,
          target_lang: targetLang,
          preload_on_startup: preloadOnStartup,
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
      <div className="w-full max-w-xl overflow-hidden rounded-2xl border border-white/15 bg-zinc-950 shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-white/10 px-5 py-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-teal-500/15 ring-1 ring-teal-400/30">
              <Settings className="h-4 w-4 text-teal-400" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-sm font-semibold text-white">
                  翻譯引擎與模型設定
                </h2>
                {isFirstRun && (
                  <span className="rounded-full bg-amber-500/20 px-2 py-0.5 text-[11px] font-medium text-amber-300 ring-1 ring-amber-400/30">
                    首次啟動設定
                  </span>
                )}
              </div>
              <p className="text-xs text-zinc-400">
                先選擇離線本機模型或外部 API，確認儲存後才會下載或載入模型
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

        <form onSubmit={handleSave} className="max-h-[80vh] overflow-y-auto p-5 space-y-5">
          {loading ? (
            <div className="flex items-center justify-center gap-2 py-12 text-xs text-zinc-400">
              <Loader2 className="h-4 w-4 animate-spin text-teal-400" />
              正在讀取目前設定...
            </div>
          ) : (
            <>
              {isFirstRun && (
                <div className="rounded-xl border border-teal-400/25 bg-teal-500/10 px-3.5 py-2.5 text-xs text-teal-100 leading-relaxed">
                  EchoSub 預設不會在啟動時自動下載大型模型。如果你沒有獨立顯卡或不想佔用磁碟空間，可以直接選擇右側的{" "}
                  <strong>Ollama / OpenAI / Gemini API</strong>。
                </div>
              )}

              {/* Mode Selector */}
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <button
                  type="button"
                  onClick={() => setBackend("local")}
                  className={`flex flex-col items-start gap-1.5 rounded-xl border p-3.5 text-left transition ${
                    backend === "local"
                      ? "border-teal-400/60 bg-teal-500/15 text-white"
                      : "border-white/10 bg-zinc-900/70 text-zinc-300 hover:border-white/20"
                  }`}
                >
                  <div className="flex w-full items-center justify-between">
                    <span className="flex items-center gap-2 text-xs font-semibold">
                      <Cpu className="h-4 w-4 text-teal-400" />
                      本機離線模型
                    </span>
                    {backend === "local" && (
                      <Check className="h-4 w-4 text-teal-400" />
                    )}
                  </div>
                  <p className="text-[11px] text-zinc-400">
                    完全離線免費，首次使用需從 Hugging Face 下載權重（建議 8 GB+ VRAM）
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
                    <span className="flex items-center gap-2 text-xs font-semibold">
                      <Cloud className="h-4 w-4 text-teal-400" />
                      Ollama / OpenAI / Gemini API
                    </span>
                    {backend === "openai" && (
                      <Check className="h-4 w-4 text-teal-400" />
                    )}
                  </div>
                  <p className="text-[11px] text-zinc-400">
                    免下載大模型、無獨顯也能跑，支援本機 Ollama 或任何 OpenAI 相容端點
                  </p>
                </button>
              </div>

              {/* Mode-specific config */}
              {backend === "local" ? (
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
                      預設 HY-MT1.5-1.8B 約 3.6 GB，僅在確認儲存或開始翻譯時才會下載。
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
              ) : (
                <div className="space-y-3 rounded-xl border border-white/10 bg-zinc-900/50 p-4">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="text-[11px] text-zinc-400 mr-1">快速填入：</span>
                    {API_PRESETS.map((preset) => (
                      <button
                        key={preset.label}
                        type="button"
                        onClick={() => {
                          setOpenaiBaseUrl(preset.baseUrl);
                          setOpenaiModel(preset.model);
                          if (preset.apiKey) setOpenaiApiKey(preset.apiKey);
                        }}
                        className="rounded-lg border border-white/10 bg-zinc-900 px-2.5 py-1 text-[11px] text-zinc-300 transition hover:border-teal-400/50 hover:text-white"
                      >
                        {preset.label}
                      </button>
                    ))}
                  </div>

                  <div className="space-y-1">
                    <label className="text-xs font-medium text-zinc-200">
                      API Base URL
                    </label>
                    <input
                      type="url"
                      value={openaiBaseUrl}
                      onChange={(e) => setOpenaiBaseUrl(e.target.value)}
                      required
                      placeholder="http://localhost:11434/v1"
                      className="w-full rounded-lg border border-white/10 bg-zinc-950 px-3 py-2 text-xs text-white outline-none focus:border-teal-400/60"
                    />
                  </div>

                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                    <div className="space-y-1">
                      <label className="text-xs font-medium text-zinc-200">
                        模型名稱（Model）
                      </label>
                      <input
                        type="text"
                        value={openaiModel}
                        onChange={(e) => setOpenaiModel(e.target.value)}
                        required
                        placeholder="qwen3:8b / gpt-4o-mini"
                        className="w-full rounded-lg border border-white/10 bg-zinc-950 px-3 py-2 text-xs text-white outline-none focus:border-teal-400/60"
                      />
                    </div>

                    <div className="space-y-1">
                      <label className="text-xs font-medium text-zinc-200">
                        API Key
                      </label>
                      <input
                        type="password"
                        value={openaiApiKey}
                        onChange={(e) => setOpenaiApiKey(e.target.value)}
                        placeholder={
                          apiKeyPreview
                            ? `已設定（${apiKeyPreview}），留空維持不變`
                            : "Ollama 可填 ollama"
                        }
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
                    <option value="large-v3-turbo">large-v3-turbo（約 1.6 GB）</option>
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
                </p>
              </div>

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
