"use client";

import { useEffect, useState } from "react";
import { BookA, Loader2, Plus, Trash2, X } from "lucide-react";

export interface GlossaryEntry {
  source: string;
  target: string;
}

interface Props {
  open: boolean;
  apiBaseUrl: string;
  onClose: () => void;
  onSaved?: (entries: GlossaryEntry[]) => void;
}

export default function GlossaryModal({
  open,
  apiBaseUrl,
  onClose,
  onSaved,
}: Props) {
  const [entries, setEntries] = useState<GlossaryEntry[]>([]);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [newSource, setNewSource] = useState("");
  const [newTarget, setNewTarget] = useState("");
  const [bulkMode, setBulkMode] = useState(false);
  const [bulkText, setBulkText] = useState("");

  useEffect(() => {
    if (!open) return;
    let cancelled = false;

    async function loadGlossary() {
      setLoading(true);
      setError(null);
      try {
        const res = await fetch(`${apiBaseUrl}/glossary`, {
          cache: "no-store",
        });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = (await res.json()) as { entries?: GlossaryEntry[] };
        if (cancelled) return;
        const list = data.entries ?? [];
        setEntries(list);
        setBulkText(list.map((e) => `${e.source} = ${e.target}`).join("\n"));
      } catch (err) {
        if (cancelled) return;
        setError(
          `讀取詞彙表失敗：${err instanceof Error ? err.message : "無法連線後端"}`,
        );
      } finally {
        if (!cancelled) setLoading(false);
      }
    }

    void loadGlossary();

    return () => {
      cancelled = true;
    };
  }, [open, apiBaseUrl]);

  if (!open) return null;

  const handleAddRow = (e: React.FormEvent) => {
    e.preventDefault();
    const src = newSource.trim();
    const tgt = newTarget.trim();
    if (!src || !tgt) return;

    setEntries((prev) => {
      const filtered = prev.filter(
        (item) => item.source.toLowerCase() !== src.toLowerCase(),
      );
      return [...filtered, { source: src, target: tgt }];
    });
    setNewSource("");
    setNewTarget("");
  };

  const handleDeleteRow = (source: string) => {
    setEntries((prev) => prev.filter((item) => item.source !== source));
  };

  const parseBulkText = (raw: string): GlossaryEntry[] => {
    const result: GlossaryEntry[] = [];
    for (const line of raw.split(/\r?\n/)) {
      const trimmed = line.trim();
      if (!trimmed || trimmed.startsWith("#")) continue;
      const sepMatch = trimmed.match(/(=>|->|=|:|\t)/);
      if (!sepMatch || sepMatch.index === undefined) continue;
      const sep = sepMatch[0];
      const idx = sepMatch.index;
      const src = trimmed.slice(0, idx).trim();
      const tgt = trimmed.slice(idx + sep.length).trim();
      if (src && tgt) {
        result.push({ source: src, target: tgt });
      }
    }
    return result;
  };

  const toggleBulkMode = () => {
    if (!bulkMode) {
      setBulkText(entries.map((e) => `${e.source} = ${e.target}`).join("\n"));
      setBulkMode(true);
    } else {
      setEntries(parseBulkText(bulkText));
      setBulkMode(false);
    }
  };

  const handleSave = async () => {
    const payloadEntries = bulkMode ? parseBulkText(bulkText) : entries;
    setSaving(true);
    setError(null);
    try {
      const res = await fetch(`${apiBaseUrl}/glossary`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ entries: payloadEntries }),
      });
      if (!res.ok) {
        const detail = await res.text();
        throw new Error(detail || `HTTP ${res.status}`);
      }
      const data = (await res.json()) as { entries?: GlossaryEntry[] };
      const saved = data.entries ?? payloadEntries;
      setEntries(saved);
      onSaved?.(saved);
      onClose();
    } catch (err) {
      setError(
        `儲存詞彙表失敗：${err instanceof Error ? err.message : "無法連線後端"}`,
      );
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm"
      onClick={onClose}
    >
      <div
        className="w-full max-w-xl overflow-hidden rounded-2xl border border-white/15 bg-zinc-950 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between border-b border-white/10 px-5 py-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-teal-500/15 ring-1 ring-teal-400/30">
              <BookA className="h-4 w-4 text-teal-400" />
            </div>
            <div>
              <h2 className="text-sm font-semibold text-white">
                專有名詞詞彙表（Glossary）
              </h2>
              <p className="text-xs text-zinc-400">
                翻譯或單句重翻命中以下原文術語時，將自動提示模型採用指定譯名
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-zinc-400 transition hover:bg-white/10 hover:text-white"
            aria-label="關閉詞彙表"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="max-h-[75vh] overflow-y-auto p-5 space-y-4">
          {loading ? (
            <div className="flex items-center justify-center gap-2 py-10 text-xs text-zinc-400">
              <Loader2 className="h-4 w-4 animate-spin text-teal-400" />
              讀取詞彙表中...
            </div>
          ) : (
            <>
              <div className="flex items-center justify-between">
                <span className="text-xs text-zinc-400">
                  共 {bulkMode ? parseBulkText(bulkText).length : entries.length} 筆術語
                </span>
                <button
                  type="button"
                  onClick={toggleBulkMode}
                  className="rounded-lg border border-white/10 bg-white/5 px-2.5 py-1 text-xs text-zinc-300 transition hover:bg-white/10"
                >
                  {bulkMode ? "切回表格編輯" : "批次文字編輯"}
                </button>
              </div>

              {bulkMode ? (
                <div className="space-y-1.5">
                  <textarea
                    value={bulkText}
                    onChange={(e) => setBulkText(e.target.value)}
                    rows={8}
                    placeholder={"每行一筆，格式：原文 = 譯文\nTransformer = Transformer 架構\nAgent = 代理人"}
                    className="w-full rounded-xl border border-white/10 bg-zinc-900/80 p-3 font-mono text-xs text-zinc-100 placeholder:text-zinc-500 focus:border-teal-400/60 focus:outline-none"
                  />
                  <p className="text-[11px] text-zinc-500">
                    支援以 <code className="text-zinc-300">=</code>、
                    <code className="text-zinc-300">=&gt;</code>、
                    <code className="text-zinc-300">-&gt;</code> 或{" "}
                    <code className="text-zinc-300">:</code> 分隔原文與譯文。
                  </p>
                </div>
              ) : (
                <>
                  <form
                    onSubmit={handleAddRow}
                    className="flex flex-col gap-2 sm:flex-row"
                  >
                    <input
                      type="text"
                      value={newSource}
                      onChange={(e) => setNewSource(e.target.value)}
                      placeholder="原文術語（如 Transformer）"
                      className="flex-1 rounded-xl border border-white/10 bg-zinc-900 px-3 py-2 text-xs text-white placeholder:text-zinc-500 focus:border-teal-400/60 focus:outline-none"
                    />
                    <input
                      type="text"
                      value={newTarget}
                      onChange={(e) => setNewTarget(e.target.value)}
                      placeholder="指定譯名（如 Transformer 架構）"
                      className="flex-1 rounded-xl border border-white/10 bg-zinc-900 px-3 py-2 text-xs text-white placeholder:text-zinc-500 focus:border-teal-400/60 focus:outline-none"
                    />
                    <button
                      type="submit"
                      disabled={!newSource.trim() || !newTarget.trim()}
                      className="flex items-center justify-center gap-1 rounded-xl bg-teal-500/20 px-3.5 py-2 text-xs font-medium text-teal-200 ring-1 ring-teal-400/30 transition hover:bg-teal-500/30 disabled:opacity-40"
                    >
                      <Plus className="h-3.5 w-3.5" />
                      新增
                    </button>
                  </form>

                  <div className="max-h-64 space-y-1.5 overflow-y-auto pr-1">
                    {entries.length === 0 ? (
                      <div className="rounded-xl border border-dashed border-white/10 py-8 text-center text-xs text-zinc-500">
                        尚未新增任何專有名詞，新增後會在下次翻譯或「單句重翻」時自動生效。
                      </div>
                    ) : (
                      entries.map((item) => (
                        <div
                          key={item.source}
                          className="flex items-center justify-between gap-2 rounded-xl border border-white/10 bg-zinc-900/60 px-3 py-2 text-xs"
                        >
                          <div className="flex min-w-0 flex-1 items-center gap-2">
                            <span className="truncate font-mono text-zinc-200">
                              {item.source}
                            </span>
                            <span className="text-zinc-500">→</span>
                            <span className="truncate text-teal-300">
                              {item.target}
                            </span>
                          </div>
                          <button
                            type="button"
                            onClick={() => handleDeleteRow(item.source)}
                            className="rounded-md p-1 text-zinc-500 transition hover:bg-rose-500/15 hover:text-rose-300"
                            title="刪除此詞條"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      ))
                    )}
                  </div>
                </>
              )}

              {error && (
                <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-3.5 py-2.5 text-xs text-rose-200">
                  {error}
                </div>
              )}

              <div className="flex items-center justify-end gap-2 border-t border-white/10 pt-4">
                <button
                  type="button"
                  onClick={onClose}
                  className="rounded-xl border border-white/10 bg-white/5 px-4 py-2 text-xs font-medium text-zinc-300 transition hover:bg-white/10"
                >
                  取消
                </button>
                <button
                  type="button"
                  disabled={saving}
                  onClick={handleSave}
                  className="flex items-center gap-1.5 rounded-xl bg-teal-500 px-4 py-2 text-xs font-semibold text-zinc-950 transition hover:bg-teal-400 disabled:opacity-50"
                >
                  {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                  儲存詞彙表
                </button>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
