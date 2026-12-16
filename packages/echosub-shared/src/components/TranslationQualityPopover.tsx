"use client";

import { useEffect, useRef, useState } from "react";
import { Loader2, Settings, Sparkles, Zap } from "lucide-react";

export type TranslationQualityMode = "fast" | "high";
export type TranslationSourceTab = "online" | "local" | "srt";

export interface TranslationQualitySettings {
  online_translation_quality: TranslationQualityMode;
  local_translation_quality: TranslationQualityMode;
  srt_translation_quality: TranslationQualityMode;
  high_quality_batch_size: number;
  high_quality_auto_glossary: boolean;
  supports_high_quality_batch?: boolean;
}

export const DEFAULT_QUALITY_SETTINGS: TranslationQualitySettings = {
  online_translation_quality: "fast",
  local_translation_quality: "high",
  srt_translation_quality: "high",
  high_quality_batch_size: 40,
  high_quality_auto_glossary: true,
  supports_high_quality_batch: true,
};

interface TranslationQualityPopoverProps {
  apiBaseUrl: string;
  activeSource: TranslationSourceTab;
  settings: TranslationQualitySettings;
  onChange: (next: TranslationQualitySettings) => void;
  onOpenFullSettings: () => void;
  disabled?: boolean;
}

const SOURCE_ROWS: Array<{
  tab: TranslationSourceTab;
  key:
    | "online_translation_quality"
    | "local_translation_quality"
    | "srt_translation_quality";
  label: string;
}> = [
  { tab: "online", key: "online_translation_quality", label: "線上影片" },
  { tab: "local", key: "local_translation_quality", label: "本地影音" },
  { tab: "srt", key: "srt_translation_quality", label: "SRT / VTT" },
];

export default function TranslationQualityPopover({
  apiBaseUrl,
  activeSource,
  settings,
  onChange,
  onOpenFullSettings,
  disabled = false,
}: TranslationQualityPopoverProps) {
  const [open, setOpen] = useState(false);
  const [savingKey, setSavingKey] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const containerRef = useRef<HTMLDivElement>(null);

  const activeMode: TranslationQualityMode =
    activeSource === "online"
      ? settings.online_translation_quality
      : activeSource === "srt"
        ? settings.srt_translation_quality
        : settings.local_translation_quality;

  useEffect(() => {
    if (!open) return;
    const handlePointerDown = (e: MouseEvent) => {
      if (
        containerRef.current &&
        !containerRef.current.contains(e.target as Node)
      ) {
        setOpen(false);
      }
    };
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [open]);

  const updateField = async (
    key:
      | "online_translation_quality"
      | "local_translation_quality"
      | "srt_translation_quality",
    value: TranslationQualityMode,
  ) => {
    if (settings[key] === value || savingKey) return;
    const prev = settings;
    const optimistic: TranslationQualitySettings = {
      ...settings,
      [key]: value,
    };
    onChange(optimistic);
    setSavingKey(key);
    setError(null);
    try {
      const res = await fetch(`${apiBaseUrl}/settings/quality`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ [key]: value }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = (await res.json()) as {
        settings?: Partial<TranslationQualitySettings>;
        supports_high_quality_batch?: boolean;
      };
      if (data.settings) {
        onChange({
          ...optimistic,
          ...data.settings,
          supports_high_quality_batch:
            data.supports_high_quality_batch ??
            optimistic.supports_high_quality_batch,
        });
      }
    } catch (err) {
      onChange(prev);
      setError(
        `更新失敗：${err instanceof Error ? err.message : "無法連線後端"}`,
      );
    } finally {
      setSavingKey(null);
    }
  };

  return (
    <div ref={containerRef} className="relative shrink-0">
      <button
        type="button"
        disabled={disabled}
        onClick={() => {
          setError(null);
          setOpen((v) => !v);
        }}
        title="設定線上、本地與字幕檔的翻譯品質模式"
        className={`flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition disabled:opacity-50 ${
          activeMode === "high"
            ? "border-teal-400/40 bg-teal-500/15 text-teal-200 hover:bg-teal-500/25"
            : "border-white/10 bg-zinc-900/90 text-zinc-300 hover:border-white/20 hover:text-white"
        }`}
      >
        {activeMode === "high" ? (
          <Sparkles className="h-3.5 w-3.5 text-teal-300" />
        ) : (
          <Zap className="h-3.5 w-3.5 text-amber-300" />
        )}
        <span>{activeMode === "high" ? "高品質翻譯" : "快速翻譯"}</span>
      </button>

      {open && (
        <div className="absolute right-0 top-full z-40 mt-2 w-72 rounded-xl border border-white/15 bg-zinc-950/95 p-3.5 shadow-2xl backdrop-blur-md">
          <div className="mb-2.5 flex items-center justify-between">
            <div className="text-xs font-semibold text-white">
              翻譯品質預設
            </div>
            {savingKey && (
              <Loader2 className="h-3.5 w-3.5 animate-spin text-teal-400" />
            )}
          </div>

          <p className="mb-3 text-[11px] leading-relaxed text-zinc-400">
            <span className="text-zinc-200">快速</span>：逐句即時串流；
            <span className="text-teal-200">高品質</span>：批次上下文＋自動專有名詞表，譯文更連貫。
          </p>

          <div className="space-y-2">
            {SOURCE_ROWS.map((row) => {
              const value = settings[row.key];
              const isCurrent = row.tab === activeSource;
              return (
                <div
                  key={row.key}
                  className={`flex items-center justify-between rounded-lg border px-2.5 py-1.5 ${
                    isCurrent
                      ? "border-teal-400/30 bg-teal-500/10"
                      : "border-white/5 bg-zinc-900/60"
                  }`}
                >
                  <div className="flex items-center gap-1.5">
                    <span className="text-xs font-medium text-zinc-200">
                      {row.label}
                    </span>
                    {isCurrent && (
                      <span className="rounded bg-teal-500/20 px-1.5 py-0.5 text-[10px] text-teal-300">
                        目前
                      </span>
                    )}
                  </div>
                  <div className="flex items-center rounded-md border border-white/10 bg-zinc-950 p-0.5 text-[11px]">
                    <button
                      type="button"
                      disabled={Boolean(savingKey)}
                      onClick={() => void updateField(row.key, "fast")}
                      className={`rounded px-2 py-0.5 font-medium transition ${
                        value === "fast"
                          ? "bg-white/15 text-white"
                          : "text-zinc-400 hover:text-zinc-200"
                      }`}
                    >
                      快速
                    </button>
                    <button
                      type="button"
                      disabled={Boolean(savingKey)}
                      onClick={() => void updateField(row.key, "high")}
                      className={`rounded px-2 py-0.5 font-medium transition ${
                        value === "high"
                          ? "bg-teal-500/25 text-teal-200"
                          : "text-zinc-400 hover:text-zinc-200"
                      }`}
                    >
                      高品質
                    </button>
                  </div>
                </div>
              );
            })}
          </div>

          {settings.supports_high_quality_batch === false && (
            <p className="mt-2.5 rounded-lg border border-amber-400/25 bg-amber-500/10 px-2.5 py-1.5 text-[11px] leading-relaxed text-amber-200">
              目前的翻譯模型僅支援單句格式，選擇高品質時會自動退回逐句翻譯。
            </p>
          )}

          {error && (
            <p className="mt-2 text-[11px] text-rose-300">{error}</p>
          )}

          <div className="mt-3 flex items-center justify-between border-t border-white/10 pt-2.5">
            <span className="text-[11px] text-zinc-500">
              每批 {settings.high_quality_batch_size} 句
              {settings.high_quality_auto_glossary ? "・自動術語" : ""}
            </span>
            <button
              type="button"
              onClick={() => {
                setOpen(false);
                onOpenFullSettings();
              }}
              className="inline-flex items-center gap-1 text-[11px] font-medium text-teal-300 transition hover:text-teal-200"
            >
              <Settings className="h-3 w-3" />
              前往完整設定
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
