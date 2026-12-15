"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Check, HardDriveDownload, Loader2, Trash2, X } from "lucide-react";

type ComponentId = "whisper-gpu" | "local-model";

interface ComponentItem {
  id: ComponentId;
  state: "not_installed" | "outdated" | "installing" | "installed" | "removing";
  download_mb: number;
  installed_mb: number;
  progress: number | null;
  message: string | null;
  error: string | null;
}

interface ComponentsPayload {
  supported: boolean;
  gpu_present: boolean;
  components: ComponentItem[];
}

interface ComponentInstallerProps {
  apiBaseUrl: string;
  /** 元件安裝完成時呼叫，讓設定視窗重新讀取可用功能 */
  onInstalled: () => void;
  /** 回報離線翻譯元件是否列在此區塊，讓「本機離線模型」卡片能引導使用者過來 */
  onLocalModelListed: (listed: boolean) => void;
  /** 翻譯模型是否已在電腦裡，已下載時不再提示需要另外下載 */
  modelDownloaded: boolean;
}

const COMPONENT_TEXT: Record<ComponentId, { title: string; desc: string; install: string }> = {
  "whisper-gpu": {
    title: "語音辨識 GPU 加速",
    desc: "讓 Whisper 使用 NVIDIA 顯示卡，大幅縮短長片辨識時間",
    install: "下載並安裝",
  },
  "local-model": {
    title: "離線翻譯元件",
    desc: "執行「本機離線模型」所需的程式，並包含語音辨識 GPU 加速",
    install: "安裝執行程式",
  },
};

// 後端要求此標頭，避免其他網站觸發下載
const REQUEST_HEADERS = { "X-EchoSub-Request": "1" };

function formatSize(mb: number): string {
  return mb >= 1000 ? `${(mb / 1024).toFixed(1)} GB` : `${mb} MB`;
}

export function ComponentInstaller({
  apiBaseUrl,
  onInstalled,
  onLocalModelListed,
  modelDownloaded,
}: ComponentInstallerProps) {
  const [data, setData] = useState<ComponentsPayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirmRemove, setConfirmRemove] = useState<ComponentId | null>(null);
  const installingRef = useRef<ComponentId | null>(null);

  const apply = useCallback(
    (next: ComponentsPayload) => {
      const previous = installingRef.current;
      installingRef.current =
        next.components.find((item) => item.state === "installing")?.id ?? null;
      setData(next);
      onLocalModelListed(
        next.supported &&
          next.components.some(
            (item) =>
              item.id === "local-model" &&
              (item.state !== "not_installed" || next.gpu_present),
          ),
      );
      if (
        previous &&
        next.components.some((item) => item.id === previous && item.state === "installed")
      ) {
        onInstalled();
      }
    },
    [onInstalled, onLocalModelListed],
  );

  const refresh = useCallback(async () => {
    try {
      const res = await fetch(`${apiBaseUrl}/components`, { cache: "no-store" });
      // 舊版後端沒有此端點，直接不顯示
      if (res.ok) apply((await res.json()) as ComponentsPayload);
    } catch {
      // 後端暫時無法連線時保留目前畫面
    }
  }, [apiBaseUrl, apply]);

  const installing = data?.components.some((item) => item.state === "installing") ?? false;

  useEffect(() => {
    const first = window.setTimeout(() => void refresh(), 0);
    const timer = installing ? window.setInterval(() => void refresh(), 1000) : undefined;
    return () => {
      window.clearTimeout(first);
      window.clearInterval(timer);
    };
  }, [installing, refresh]);

  const send = async (path: string, method: "POST" | "DELETE") => {
    setError(null);
    setConfirmRemove(null);
    try {
      const res = await fetch(`${apiBaseUrl}/components/${path}`, {
        method,
        headers: REQUEST_HEADERS,
      });
      const body = (await res.json()) as ComponentsPayload & { detail?: string };
      if (!res.ok) throw new Error(body.detail || `HTTP ${res.status}`);
      apply(body);
    } catch (err) {
      setError(err instanceof Error ? err.message : "無法連線後端");
    }
  };

  if (!data?.supported) return null;

  const hasLocalModel = data.components.some(
    (item) => item.id === "local-model" && item.state === "installed",
  );
  const visible = data.components.filter((item) => {
    if (item.state !== "not_installed") return true;
    // 沒有 NVIDIA 顯示卡時用不到；離線翻譯元件已包含 GPU 加速，不重複提供
    return data.gpu_present && !(item.id === "whisper-gpu" && hasLocalModel);
  });
  if (visible.length === 0) return null;

  return (
    <div className="space-y-3 rounded-xl border border-white/10 bg-zinc-900/50 p-4">
      <div className="text-xs font-medium text-zinc-200">選用元件</div>
      {visible.map((item) => {
        const text = COMPONENT_TEXT[item.id];
        const canInstall = item.state === "not_installed" || item.state === "outdated";
        return (
          <div key={item.id} className="scroll-mt-4 space-y-2" data-component={item.id}>
            <div className="flex items-center justify-between gap-3">
              <div className="min-w-0">
                <div className="text-xs text-zinc-100">{text.title}</div>
                <p className="text-[11px] text-zinc-400">
                  {text.desc}
                </p>
                {canInstall && item.id === "local-model" && (
                  <p className="text-[11px] text-teal-200/90">
                    {modelDownloaded
                      ? "翻譯模型已在電腦裡，只需下載執行程式（PyTorch）"
                      : "需下載執行程式（PyTorch）；翻譯模型另於首次使用時下載"}
                  </p>
                )}
                {canInstall && (
                  <p className="text-[11px] text-zinc-500">
                    下載約 {formatSize(item.download_mb)}，安裝後佔用約{" "}
                    {formatSize(item.installed_mb)}
                    {item.state === "outdated" && "；EchoSub 更新後需要重新安裝"}
                  </p>
                )}
              </div>
              <div className="shrink-0">
                {canInstall && (
                  <button
                    type="button"
                    data-install
                    disabled={installing}
                    onClick={() => void send(`${item.id}/install`, "POST")}
                    className="flex items-center gap-1.5 rounded-lg border border-teal-400/40 bg-teal-500/15 px-3 py-1.5 text-[11px] font-medium text-teal-200 outline-none transition hover:bg-teal-500/25 focus:ring-2 focus:ring-teal-300 disabled:opacity-50"
                  >
                    <HardDriveDownload className="h-3.5 w-3.5" />
                    {item.state === "outdated" ? "重新安裝" : text.install}
                  </button>
                )}
                {item.state === "installing" && (
                  <button
                    type="button"
                    onClick={() => void send(`${item.id}/install`, "DELETE")}
                    className="flex items-center gap-1.5 rounded-lg border border-white/10 bg-white/5 px-3 py-1.5 text-[11px] text-zinc-300 transition hover:bg-white/10"
                  >
                    <X className="h-3.5 w-3.5" />
                    取消
                  </button>
                )}
                {item.state === "installed" && (
                  <div className="flex items-center gap-2">
                    <span className="flex items-center gap-1 text-[11px] text-teal-300">
                      <Check className="h-3.5 w-3.5" />
                      已安裝
                    </span>
                    <button
                      type="button"
                      onClick={() =>
                        confirmRemove === item.id
                          ? void send(item.id, "DELETE")
                          : setConfirmRemove(item.id)
                      }
                      className="flex items-center gap-1 rounded-lg border border-white/10 px-2 py-1 text-[11px] text-zinc-400 transition hover:text-zinc-200"
                    >
                      <Trash2 className="h-3 w-3" />
                      {confirmRemove === item.id ? "確定移除？" : "移除"}
                    </button>
                  </div>
                )}
                {item.state === "removing" && (
                  <span className="text-[11px] text-amber-300">重新啟動 EchoSub 後移除</span>
                )}
              </div>
            </div>
            {item.state === "installing" && (
              <div className="space-y-1">
                <div
                  role="progressbar"
                  aria-label={text.title}
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-valuenow={item.progress ?? 0}
                  className="h-1.5 overflow-hidden rounded-full bg-white/10"
                >
                  <div
                    className="h-full bg-teal-400 transition-all"
                    style={{ width: `${item.progress ?? 0}%` }}
                  />
                </div>
                <p className="flex items-center gap-1.5 text-[11px] text-zinc-400">
                  <Loader2 className="h-3 w-3 animate-spin" />
                  {item.message}
                </p>
              </div>
            )}
            {item.error && <p className="text-[11px] text-rose-300">{item.error}</p>}
          </div>
        );
      })}
      {installing && (
        <p className="text-[11px] text-zinc-500">
          可以關閉此視窗繼續使用；關閉 EchoSub 會中止安裝。
        </p>
      )}
      {error && <p className="text-[11px] text-rose-300">{error}</p>}
    </div>
  );
}
