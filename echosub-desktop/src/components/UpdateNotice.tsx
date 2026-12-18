import { useCallback, useEffect, useState } from "react";
import { Download, Loader2, RefreshCw, X } from "lucide-react";
import type { EchoSubDesktopAPI, UpdateCheckResult } from "@/types/electron";

/** 啟動後延遲幾毫秒再檢查，避免和後端啟動搶資源。 */
const AUTO_CHECK_DELAY_MS = 4000;

export interface UpdateCheckState {
  currentVersion: string;
  autoCheck: boolean;
  checking: boolean;
  /** 有新版且使用者尚未略過時才有值，橫幅依此顯示 */
  available: UpdateCheckResult | null;
  /** 手動檢查後的結果文字（已是最新、檢查失敗） */
  message: string | null;
  setAutoCheck: (enabled: boolean) => void;
  checkNow: () => void;
  skip: () => void;
  dismiss: () => void;
}

export function useUpdateCheck(
  desktop: EchoSubDesktopAPI | undefined,
): UpdateCheckState {
  const [currentVersion, setCurrentVersion] = useState("");
  const [autoCheck, setAutoCheckState] = useState(true);
  const [checking, setChecking] = useState(false);
  const [available, setAvailable] = useState<UpdateCheckResult | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const runCheck = useCallback(
    async (manual: boolean, skippedVersion: string | null) => {
      if (!desktop?.checkForUpdate) return;
      setChecking(true);
      setMessage(null);
      try {
        const result = await desktop.checkForUpdate();
        setCurrentVersion(result.currentVersion);
        if (result.status === "available") {
          // 手動檢查一律顯示；自動檢查略過使用者已略過的版本
          if (manual || result.latestVersion !== skippedVersion) {
            setAvailable(result);
          }
        } else {
          setAvailable(null);
          if (manual) {
            setMessage(
              result.status === "latest"
                ? "已是最新版本"
                : "無法連線到 GitHub，請稍後再試",
            );
          }
        }
      } finally {
        setChecking(false);
      }
    },
    [desktop],
  );

  useEffect(() => {
    if (!desktop?.getUpdatePrefs) return;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let cancelled = false;
    void desktop.getUpdatePrefs().then((prefs) => {
      if (cancelled) return;
      setCurrentVersion(prefs.currentVersion);
      setAutoCheckState(prefs.enabled);
      if (prefs.enabled) {
        timer = setTimeout(
          () => void runCheck(false, prefs.skippedVersion),
          AUTO_CHECK_DELAY_MS,
        );
      }
    });
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [desktop, runCheck]);

  const setAutoCheck = useCallback(
    (enabled: boolean) => {
      setAutoCheckState(enabled);
      void desktop?.setUpdateCheckEnabled?.(enabled);
    },
    [desktop],
  );

  const checkNow = useCallback(() => {
    void runCheck(true, null);
  }, [runCheck]);

  const skip = useCallback(() => {
    if (available?.latestVersion) {
      void desktop?.skipUpdateVersion?.(available.latestVersion);
    }
    setAvailable(null);
  }, [available, desktop]);

  const dismiss = useCallback(() => setAvailable(null), []);

  return {
    currentVersion,
    autoCheck,
    checking,
    available,
    message,
    setAutoCheck,
    checkNow,
    skip,
    dismiss,
  };
}

/** 有新版時顯示在標題列下方的細橫幅；只提示，下載由使用者在瀏覽器完成。 */
export function UpdateBanner({
  update,
  onOpenExternal,
}: {
  update: UpdateCheckState;
  onOpenExternal?: (url: string) => Promise<void>;
}) {
  const info = update.available;
  if (!info) return null;
  return (
    <div className="flex shrink-0 items-center justify-center gap-3 border-b border-teal-400/20 bg-teal-500/10 px-3 py-1.5 text-xs text-teal-100">
      <Download className="h-3.5 w-3.5 shrink-0 text-teal-300" />
      <span className="truncate">
        EchoSub {info.latestVersion} 已發佈（目前 {info.currentVersion}）
      </span>
      <button
        type="button"
        onClick={() => info.url && void onOpenExternal?.(info.url)}
        className="shrink-0 rounded-md bg-teal-500/25 px-2.5 py-0.5 font-medium text-teal-100 transition hover:bg-teal-500/40"
      >
        前往下載
      </button>
      <button
        type="button"
        onClick={update.skip}
        className="shrink-0 text-[#8c92aa] transition hover:text-white"
      >
        略過此版
      </button>
      <button
        type="button"
        onClick={update.dismiss}
        aria-label="關閉提示"
        className="shrink-0 text-[#8c92aa] transition hover:text-white"
      >
        <X className="h-3.5 w-3.5" />
      </button>
    </div>
  );
}

/** 左側導覽欄的「檢查更新」按鈕與自動檢查開關。 */
export function UpdateNavItem({ update }: { update: UpdateCheckState }) {
  return (
    <div>
      <button
        type="button"
        disabled={update.checking}
        onClick={update.checkNow}
        title="向 GitHub 查詢是否有新版（只提示，不會自動下載）"
        className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] font-medium text-[#c8cce0] transition hover:bg-white/[0.06] hover:text-white disabled:opacity-50"
      >
        {update.checking ? (
          <Loader2 className="h-4 w-4 animate-spin text-teal-400" />
        ) : (
          <RefreshCw className="h-4 w-4 text-[#8c92aa]" />
        )}
        <span>檢查更新</span>
        {update.currentVersion && (
          <span className="ml-auto text-[11px] font-normal text-[#6e7389]">
            v{update.currentVersion}
          </span>
        )}
      </button>
      {update.message && (
        <p className="px-2.5 pb-1 text-[11px] text-[#8c92aa]">
          {update.message}
        </p>
      )}
      <label
        className="flex cursor-pointer items-center gap-2 px-2.5 pb-1 text-[11px] text-[#6e7389]"
        title="啟動時會連線到 GitHub 查詢最新版本，不會傳送任何個人資料"
      >
        <input
          type="checkbox"
          checked={update.autoCheck}
          onChange={(e) => update.setAutoCheck(e.target.checked)}
          className="h-3 w-3 accent-teal-400"
        />
        啟動時自動檢查
      </label>
    </div>
  );
}
