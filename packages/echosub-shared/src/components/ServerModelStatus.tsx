"use client";

import { useEffect, useState } from "react";
import { Loader2 } from "lucide-react";

export type ServerModelState = "loaded" | "loading" | "unloaded" | "insufficient";

interface ServerModelStatusPayload {
  model: string;
  /** null 表示端點不提供載入狀態（目前只有 oMLX 提供） */
  state: ServerModelState | null;
}

interface HealthLike {
  configured?: boolean;
  backend?: string;
  model?: string | null;
  model_status?: string;
}

const POLL_INTERVAL_MS = 30_000;

/** 查詢推論伺服器上目前模型的實際載入狀態；不支援或查不到時回傳 null。 */
export function useServerModelState(
  apiBaseUrl: string,
  health: HealthLike | null,
): ServerModelState | null {
  const [status, setStatus] = useState<ServerModelStatusPayload | null>(null);
  const enabled =
    health?.backend === "openai" &&
    health.configured !== false &&
    health.model_status === "ready";

  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    let inFlight = false;

    const refresh = async () => {
      if (document.hidden || inFlight) return;
      inFlight = true;
      let next: ServerModelStatusPayload | null = null;
      try {
        const res = await fetch(`${apiBaseUrl}/settings/model-status`, {
          cache: "no-store",
        });
        if (res.ok) next = (await res.json()) as ServerModelStatusPayload;
      } catch {
        // 查不到時退回原本的顯示
      } finally {
        inFlight = false;
      }
      if (!cancelled) setStatus(next);
    };
    const onActive = () => void refresh();

    void refresh();
    const timer = window.setInterval(onActive, POLL_INTERVAL_MS);
    window.addEventListener("focus", onActive);
    document.addEventListener("visibilitychange", onActive);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
      window.removeEventListener("focus", onActive);
      document.removeEventListener("visibilitychange", onActive);
    };
    // health 物件在儲存設定後會更新，藉此立即重新查詢
  }, [apiBaseUrl, enabled, health]);

  // 剛切換模型時，忽略前一個模型的結果
  return enabled && status?.model === health?.model ? (status?.state ?? null) : null;
}

const STATE_DISPLAY: Record<
  ServerModelState,
  { label: string; dot: string; text: string }
> = {
  loaded: { label: "已載入", dot: "bg-emerald-400", text: "text-emerald-300" },
  loading: { label: "載入中", dot: "", text: "text-amber-200" },
  unloaded: { label: "未載入", dot: "bg-sky-400", text: "text-sky-300" },
  insufficient: {
    label: "記憶體可能不足",
    dot: "bg-amber-400",
    text: "text-amber-200",
  },
};

export function ServerModelStatus({
  model,
  state,
}: {
  model: string;
  state: ServerModelState;
}) {
  const display = STATE_DISPLAY[state];
  return (
    <>
      {state === "loading" ? (
        <Loader2 className="h-3 w-3 shrink-0 animate-spin text-amber-400" />
      ) : (
        <span className={`h-2 w-2 shrink-0 rounded-full ${display.dot}`} />
      )}
      <span className="min-w-0 truncate text-[#c8cce0]">{model}</span>
      <span className={`shrink-0 ${display.text}`}>· {display.label}</span>
    </>
  );
}
