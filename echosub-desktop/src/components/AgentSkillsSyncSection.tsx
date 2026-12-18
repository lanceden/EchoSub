import { useCallback, useEffect, useState } from "react";
import { Check, Download, Loader2, RefreshCw, Terminal } from "lucide-react";

import type {
  AgentSkillsStatusResult,
  AgentSkillTargetStatus,
} from "../types/electron";

export function AgentSkillsSyncSection() {
  const desktop = window.echosubDesktop;
  const [status, setStatus] = useState<AgentSkillsStatusResult | null>(null);
  const [loading, setLoading] = useState(true);
  const [syncingId, setSyncingId] = useState<string | null>(null);
  const [message, setMessage] = useState<{
    type: "ok" | "error";
    text: string;
  } | null>(null);

  const loadStatus = useCallback(async () => {
    if (!desktop?.getAgentSkillsStatus) {
      setLoading(false);
      return;
    }
    setLoading(true);
    try {
      const res = await desktop.getAgentSkillsStatus();
      setStatus(res);
    } catch {
      setStatus(null);
    } finally {
      setLoading(false);
    }
  }, [desktop]);

  useEffect(() => {
    void loadStatus();
  }, [loadStatus]);

  if (!desktop?.getAgentSkillsStatus || !desktop?.syncAgentSkill) {
    return null;
  }

  const handleSync = async (target: AgentSkillTargetStatus) => {
    setSyncingId(target.id);
    setMessage(null);
    try {
      const res = await desktop.syncAgentSkill(target.id);
      if (res.ok) {
        setMessage({
          type: "ok",
          text: `已將 EchoSub 代理技能 v${res.version} 同步至 ${target.label}（${res.targetPath}）。`,
        });
        await loadStatus();
      } else {
        setMessage({
          type: "error",
          text: res.error || `同步 ${target.label} 失敗`,
        });
      }
    } catch (err) {
      setMessage({
        type: "error",
        text: err instanceof Error ? err.message : `同步 ${target.label} 失敗`,
      });
    } finally {
      setSyncingId(null);
    }
  };

  const hasOutdated = status?.targets.some((t) => t.outdated) ?? false;

  return (
    <div className="space-y-3 rounded-xl border border-white/10 bg-zinc-900/40 p-4">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Terminal className="h-4 w-4 text-teal-400" />
          <div>
            <div className="text-xs font-medium text-zinc-200">
              AI 代理技能（echosub-fast / echosub-high）
            </div>
            <p className="text-[11px] text-zinc-500">
              在 Claude Code、Antigravity（AGY）或 Codex 中直接呼叫 EchoSub 翻譯字幕（內建版本 v
              {status?.bundledVersion ?? "—"}）
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={() => void loadStatus()}
          disabled={loading}
          className="rounded-lg border border-white/10 bg-white/5 p-1.5 text-zinc-400 transition hover:bg-white/10 hover:text-zinc-200 disabled:opacity-50"
          title="重新偵測安裝狀態"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
        </button>
      </div>

      {hasOutdated && (
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-[11px] text-amber-200">
          偵測到已安裝的代理技能版本落後於目前桌面版，建議按下方「同步更新」。
        </div>
      )}

      {loading ? (
        <div className="flex items-center gap-2 py-2 text-xs text-zinc-400">
          <Loader2 className="h-3.5 w-3.5 animate-spin" />
          正在偵測本機代理技能...
        </div>
      ) : !status?.available ? (
        <p className="text-xs text-zinc-500">找不到隨附技能包，無法一鍵同步。</p>
      ) : (
        <div className="space-y-2">
          {status.targets.map((target) => {
            const busy = syncingId === target.id;
            const upToDate = target.installed && !target.outdated;
            return (
              <div
                key={target.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-white/10 bg-zinc-950/70 px-3 py-2"
              >
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2 text-xs font-medium text-zinc-200">
                    <span>{target.label}</span>
                    {upToDate ? (
                      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2 py-0.5 text-[10px] text-emerald-300">
                        <Check className="h-2.5 w-2.5" />
                        已安裝 v{target.installedVersion}
                      </span>
                    ) : target.outdated ? (
                      <span className="rounded-full bg-amber-500/15 px-2 py-0.5 text-[10px] text-amber-300">
                        舊版 v{target.installedVersion}
                      </span>
                    ) : (
                      <span className="rounded-full bg-zinc-800 px-2 py-0.5 text-[10px] text-zinc-400">
                        未安裝
                      </span>
                    )}
                  </div>
                  <div
                    className="truncate text-[10px] text-zinc-500"
                    title={target.targetPath}
                  >
                    {target.targetPath}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => void handleSync(target)}
                  disabled={busy}
                  className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-teal-500/30 bg-teal-500/10 px-2.5 py-1.5 text-[11px] font-medium text-teal-200 transition hover:bg-teal-500/20 disabled:opacity-50"
                >
                  {busy ? (
                    <Loader2 className="h-3 w-3 animate-spin" />
                  ) : (
                    <Download className="h-3 w-3" />
                  )}
                  {target.outdated
                    ? "同步更新"
                    : target.installed
                      ? "重新同步"
                      : "一鍵安裝"}
                </button>
              </div>
            );
          })}
        </div>
      )}

      {message && (
        <div
          className={`rounded-lg border px-3 py-2 text-[11px] ${
            message.type === "ok"
              ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-200"
              : "border-rose-500/30 bg-rose-500/10 text-rose-200"
          }`}
        >
          {message.text}
        </div>
      )}
    </div>
  );
}
