"use client";

import { useState } from "react";
import {
  BookOpen,
  Cpu,
  ExternalLink,
  Film,
  History,
  HelpCircle,
  Puzzle,
  Sparkles,
  Terminal,
  X,
} from "lucide-react";

export const GITHUB_MANUAL_URL =
  "https://github.com/lanceden/EchoSub/blob/main/docs/USER_GUIDE.md";

interface ManualModalProps {
  open: boolean;
  onClose: () => void;
  onOpenExternal?: (url: string) => void;
  variant?: "desktop" | "web";
}

type ManualSectionId =
  | "quickstart"
  | "engines"
  | "sources"
  | "player"
  | "history"
  | "extension"
  | "agent-skills"
  | "faq";

const SECTIONS: {
  id: ManualSectionId;
  label: string;
  icon: typeof BookOpen;
}[] = [
  { id: "quickstart", label: "快速開始", icon: Sparkles },
  { id: "engines", label: "翻譯引擎與 API", icon: Cpu },
  { id: "sources", label: "影片與字幕來源", icon: Film },
  { id: "player", label: "播放器與字幕", icon: BookOpen },
  { id: "history", label: "歷史紀錄與續譯", icon: History },
  { id: "extension", label: "瀏覽器擴充套件", icon: Puzzle },
  { id: "agent-skills", label: "AI 代理技能", icon: Terminal },
  { id: "faq", label: "常見問題", icon: HelpCircle },
];

export default function ManualModal({
  open,
  onClose,
  onOpenExternal,
  variant = "web",
}: ManualModalProps) {
  const isDesktop = variant === "desktop";
  const [activeSection, setActiveSection] =
    useState<ManualSectionId>("quickstart");

  if (!open) return null;

  const handleOpenGithub = () => {
    if (onOpenExternal) {
      onOpenExternal(GITHUB_MANUAL_URL);
    } else {
      window.open(GITHUB_MANUAL_URL, "_blank", "noopener,noreferrer");
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
      <div className="flex h-[82vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-white/15 bg-zinc-950 shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-white/10 px-5 py-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-teal-500/15 ring-1 ring-teal-400/30">
              <BookOpen className="h-4 w-4 text-teal-400" />
            </div>
            <div>
              <h2 className="text-sm font-semibold text-white">
                EchoSub 操作手冊
              </h2>
              <p className="text-xs text-zinc-400">
                引擎設定、字幕操作、斷點續譯與擴充套件完整說明
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleOpenGithub}
              className="flex items-center gap-1.5 rounded-lg border border-white/10 bg-white/5 px-3 py-1.5 text-xs font-medium text-zinc-200 transition hover:border-teal-400/40 hover:bg-white/10"
            >
              <ExternalLink className="h-3.5 w-3.5 text-teal-400" />
              在 GitHub 開啟完整手冊
            </button>
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg p-1.5 text-zinc-400 transition hover:bg-white/10 hover:text-white"
              aria-label="關閉操作手冊"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Body */}
        <div className="flex min-h-0 flex-1 flex-col sm:flex-row">
          {/* Left Navigation */}
          <nav className="flex shrink-0 gap-1 overflow-x-auto border-b border-white/10 bg-zinc-900/40 p-2.5 sm:w-52 sm:flex-col sm:overflow-y-auto sm:border-r sm:border-b-0">
            {SECTIONS.map(({ id, label, icon: Icon }) => (
              <button
                key={id}
                type="button"
                onClick={() => setActiveSection(id)}
                className={`flex shrink-0 items-center gap-2 rounded-xl px-3 py-2 text-left text-xs font-medium transition ${
                  activeSection === id
                    ? "bg-teal-500/20 text-teal-200 ring-1 ring-teal-400/40"
                    : "text-zinc-400 hover:bg-white/5 hover:text-zinc-200"
                }`}
              >
                <Icon className="h-3.5 w-3.5 shrink-0" />
                {label}
              </button>
            ))}
          </nav>

          {/* Content */}
          <div className="min-h-0 flex-1 overflow-y-auto p-5 text-xs leading-relaxed text-zinc-300 space-y-4 select-text">
            {activeSection === "quickstart" && (
              <>
                <h3 className="text-base font-semibold text-white">
                  快速開始使用 EchoSub
                </h3>
                <p>
                  EchoSub 會自動為線上影片與本地影音檔產生可點擊、可搜尋的雙語字幕（繁體中文＋原文）。只需三個步驟即可開始：
                </p>
                <ol className="list-decimal space-y-2 pl-5 text-zinc-200">
                  <li>
                    <strong>選擇翻譯引擎</strong>：點擊頂部「設定」，選擇本機離線模型（免 API 費），或填入{" "}
                    <strong>OpenAI</strong>、<strong>Anthropic Claude</strong>、<strong>Ollama</strong>、<strong>Gemini</strong> API。
                  </li>
                  <li>
                    <strong>匯入影片</strong>：
                    {isDesktop
                      ? "貼上 YouTube / ok.ru 網址，或直接選擇／拖曳本地影片與 `.srt` 字幕檔。"
                      : "貼上 YouTube / ok.ru 網址，或直接選擇本地影片與 `.srt` 字幕檔。"}
                  </li>
                  <li>
                    <strong>即時觀看與互動</strong>：字幕會逐句串流顯示於影片與右側逐字稿；點擊任何一句可立即跳轉時間軸，最後也能一鍵匯出 `.srt`。
                  </li>
                </ol>
                <div className="rounded-xl border border-teal-400/25 bg-teal-500/10 p-3.5 text-teal-100">
                  <strong>提示：</strong>想先體驗介面功能，可隨時點頂部「<strong>載入範例</strong>」查看內建互動範例。
                </div>
              </>
            )}

            {activeSection === "engines" && (
              <>
                <h3 className="text-base font-semibold text-white">
                  翻譯引擎與 API 設定
                </h3>
                <p>
                  點擊「<strong>設定</strong>」按鈕可隨時熱切換翻譯引擎並保存至本機使用者資料目錄的{" "}
                  <code className="rounded bg-white/10 px-1.5 py-0.5 text-zinc-100">
                    %APPDATA%\EchoSub\.env
                  </code>
                  （macOS／Linux 為對應的應用程式資料目錄），免重啟後端立即生效：
                </p>
                <div className="space-y-3">
                  <div className="rounded-xl border border-white/10 bg-zinc-900/60 p-3.5 space-y-1">
                    <h4 className="font-semibold text-white">1. 本機離線模型（local）</h4>
                    <p>
                      預設使用 <code className="text-teal-300">tencent/HY-MT1.5-1.8B</code>（約 3.6 GB，建議 8 GB+ VRAM），完全離線免費。也可切換為{" "}
                      <code className="text-teal-300">Qwen/Qwen3-4B</code> 或{" "}
                      <code className="text-teal-300">tencent/HY-MT1.5-7B</code>。
                    </p>
                    {isDesktop && (
                      <>
                        <p>
                          桌面版首次使用前，需先在「設定」→「<strong>選用元件</strong>」的「離線翻譯元件」按「<strong>安裝執行程式</strong>」（PyTorch，下載約 2.7 GB，需 NVIDIA 顯示卡）。這是執行模型的程式，不是翻譯模型；模型已在電腦裡時不會重新下載。
                        </p>
                        <p>
                          已用 Ollama 下載 HY-MT 的話不需安裝，請改選下方的「OpenAI / Ollama 相容 API」。
                        </p>
                      </>
                    )}
                  </div>
                  <div className="rounded-xl border border-white/10 bg-zinc-900/60 p-3.5 space-y-1">
                    <h4 className="font-semibold text-white">2. OpenAI / Ollama / Gemini（openai）</h4>
                    <p>
                      支援本機 Ollama（<code className="text-teal-300">http://localhost:11434/v1</code>，實測推薦 <code className="text-teal-300">ali6parmak/hy-mt1.5:1.8b</code> 或 <code className="text-teal-300">qwen3:8b</code>）、OpenAI 官方 API（<code className="text-teal-300">https://api.openai.com/v1</code>，如 <code className="text-teal-300">gpt-4.1-mini</code> / <code className="text-teal-300">gpt-6.1-terra</code>）與 Google Gemini OpenAI 相容端點，並可即時查詢可用模型下拉選單。
                    </p>
                  </div>
                  <div className="rounded-xl border border-white/10 bg-zinc-900/60 p-3.5 space-y-1">
                    <h4 className="font-semibold text-white">3. Anthropic Claude（anthropic）</h4>
                    <p>
                      原生支援 Claude Messages API，只需輸入 <code className="text-teal-300">sk-ant-...</code> API Key，即可選用{" "}
                      <code className="text-teal-300">claude-haiku-5-5</code>（快速經濟）或{" "}
                      <code className="text-teal-300">claude-sonnet-5-5</code>（翻譯細膩），並可即時查詢 API 模型清單。
                    </p>
                  </div>
                  <div className="rounded-xl border border-white/10 bg-zinc-900/60 p-3.5 space-y-1">
                    <h4 className="font-semibold text-white">4. Google Gemini（gemini）</h4>
                    <p>
                      獨立保存 Gemini API Key（<code className="text-teal-300">AIza...</code>），支援{" "}
                      <code className="text-teal-300">gemini-4-hydrogen</code> 與{" "}
                      <code className="text-teal-300">gemini-4-carbon</code>（並可即時查詢模型清單），與 OpenAI / Claude 金鑰互不覆蓋。
                    </p>
                  </div>
                </div>
                <p className="text-zinc-400">
                  所有 API Key 僅保存於本機 <code className="rounded bg-white/10 px-1 py-0.5">.env</code>；日後修改模型或語言時，API Key 欄位留空即可保留原金鑰。
                </p>
              </>
            )}

            {activeSection === "sources" && (
              <>
                <h3 className="text-base font-semibold text-white">
                  匯入影片與字幕來源
                </h3>
                <ul className="list-disc space-y-2.5 pl-5">
                  <li>
                    <strong className="text-white">線上影片網址</strong>：貼上 YouTube、ok.ru、Vimeo 等連結，優先抓取現成字幕；若影片無字幕，會自動啟動本地 Whisper 進行語音辨識。{isDesktop && "有 NVIDIA 顯示卡時，可在「設定」→「選用元件」安裝「語音辨識 GPU 加速」。"}
                  </li>
                  <li>
                    <strong className="text-white">本地影片 / 音檔（Whisper）</strong>：支援 `.mp4`、`.mkv`、`.webm`、`.mov`、`.mp3`、`.wav` 等格式。
                    {isDesktop
                      ? <>桌面版支援<strong>全視窗直接拖放</strong>、磁碟直連免上傳，並會自動偵測同目錄同名 `.srt` 檔；遇到不支援的 `.mkv` / HEVC 編碼時會自動啟用 FFmpeg 相容串流。</>
                      : "若需要免上傳直連磁碟與 `.mkv` 自動轉碼，推薦使用 Electron 桌面版。"}
                  </li>
                  <li>
                    <strong className="text-white">上傳 SRT / VTT</strong>：直接匯入既有字幕檔進行預覽或即時串流翻譯成雙語字幕。
                  </li>
                </ul>
              </>
            )}

            {activeSection === "player" && (
              <>
                <h3 className="text-base font-semibold text-white">
                  播放器、雙語字幕與逐字稿操作
                </h3>
                <ul className="list-disc space-y-2.5 pl-5">
                  <li>
                    <strong className="text-white">自由拖曳字幕框</strong>：按住影片上的雙語字幕即可拖到任何位置，點工具列「重設位置」即可歸位。
                  </li>
                  <li>
                    <strong className="text-white">顯示與外觀</strong>：工具列可切換「中英雙語 / 僅中文 / 僅原文」、字體大小（SM / MD / LG）與底色透明度。
                  </li>
                  <li>
                    <strong className="text-white">劇院全螢幕</strong>：點擊影片下方倍速旁的「全螢幕」按鈕（或按快捷鍵 <code className="text-teal-300">F</code>）可在全螢幕時保留自訂雙語字幕。
                  </li>
                  <li>
                    <strong className="text-white">逐句控制與 A-B 循環</strong>：支援上下句（<code className="text-teal-300">←</code>/<code className="text-teal-300">→</code>）、重播本句（<code className="text-teal-300">R</code>）、循環本句（<code className="text-teal-300">L</code>）、A-B 循環（<code className="text-teal-300">A</code>/<code className="text-teal-300">B</code>/<code className="text-teal-300">C</code>）與倍速切換，並自動記憶播放進度。
                  </li>
                  <li>
                    <strong className="text-white">雙語逐字稿、單句編輯與詞彙表</strong>：可搜尋關鍵字、雙擊任一句手動編修譯文、一鍵 AI 重翻單句，並透過右上角「詞彙表」管理專有名詞對照。
                  </li>
                  <li>
                    <strong className="text-white">匯出 SRT</strong>：點擊「匯出 SRT」可下載標準雙語 `.srt` 檔{isDesktop ? "（桌面版可原生另存於影片同目錄）" : ""}。
                  </li>
                </ul>
              </>
            )}

            {activeSection === "history" && (
              <>
                <h3 className="text-base font-semibold text-white">
                  歷史紀錄與斷點續譯
                </h3>
                <ul className="list-disc space-y-2.5 pl-5">
                  <li>
                    <strong className="text-white">逐句自動存檔</strong>：所有翻譯結果、播放進度與專有名詞詞彙表都會即時保存於本機 SQLite 資料庫。
                  </li>
                  <li>
                    <strong className="text-white">斷點續譯</strong>：長片翻譯中途可按「停止任務」，之後按「繼續翻譯」或重新提交相同影片，系統會從上次完成的句數接著翻，不重跑 Whisper 也不重翻已完成句子。
                  </li>
                  <li>
                    <strong className="text-white">歷史紀錄抽屜（桌面版）</strong>：可搜尋過往任務、查看上次播放進度、一鍵載入影片與雙語字幕，或移除舊紀錄（不會刪除本機原始影片）。
                  </li>
                </ul>

                <div className="rounded-xl border border-white/10 bg-zinc-900/60 p-3.5 space-y-2">
                  <h4 className="font-semibold text-white">資料存放位置與自行備份</h4>
                  <p className="text-zinc-300">
                    為避免升級或覆蓋安裝時遺失資料，設定與資料庫獨立存放於系統使用者資料目錄（Windows 預設為{" "}
                    <code className="rounded bg-white/10 px-1.5 py-0.5 text-teal-300">
                      %APPDATA%\EchoSub\
                    </code>
                    ，亦可用 <code className="text-teal-300">ECHOSUB_DATA_DIR</code> 自訂）：
                  </p>
                  <ul className="list-disc space-y-1 pl-5 text-zinc-300">
                    <li>
                      <code className="text-teal-300">.env</code>：翻譯引擎設定與各平台 API Key（請妥善保管勿外洩）。
                    </li>
                    <li>
                      <code className="text-teal-300">echosub.db</code>：SQLite 資料庫，包含歷史翻譯字幕、播放進度與專有名詞詞彙表。
                    </li>
                  </ul>
                  <p className="text-[11px] text-zinc-400">
                    如需換機或手動備份，建議先關閉 EchoSub 後直接複製上述兩個檔案即可；從舊版升級時會自動單次遷移舊目錄資料。
                  </p>
                </div>
              </>
            )}

            {activeSection === "extension" && (
              <>
                <h3 className="text-base font-semibold text-white">
                  瀏覽器擴充套件（Chrome / Edge）
                </h3>
                <p>
                  想直接在 YouTube、ok.ru、Bilibili 原網站看片時疊加雙語字幕，可安裝專案內的{" "}
                  <code className="rounded bg-white/10 px-1.5 py-0.5 text-zinc-100">
                    echosub-extension
                  </code>
                  ：
                </p>
                <ol className="list-decimal space-y-2 pl-5">
                  <li>
                    開啟 <code className="text-teal-300">chrome://extensions/</code>（或 <code className="text-teal-300">edge://extensions/</code>）並開啟「開發人員模式」。
                  </li>
                  <li>
                    點擊「載入未封裝項目」，選擇 <code className="text-teal-300">echosub-extension</code> 資料夾。
                  </li>
                  <li>
                    保持本機 EchoSub 後端運行，在影片頁面點擴充套件圖示 →「開始抓字幕並翻譯」即可。
                  </li>
                </ol>
              </>
            )}

            {activeSection === "agent-skills" && (
              <>
                <h3 className="text-base font-semibold text-white">
                  AI 代理技能（Claude Code / Antigravity / Codex）
                </h3>
                <p>
                  如果你平常在 <strong>Claude Code</strong>、<strong>Antigravity（AGY）</strong>或{" "}
                  <strong>Codex</strong> 裡工作，不必手動開啟 EchoSub 視窗，也能直接在對話中說「幫我翻譯這支影片」取得雙語 SRT。
                </p>
                <div className="space-y-2.5">
                  <div className="rounded-xl border border-white/10 bg-zinc-900/60 p-3.5 space-y-1.5">
                    <h4 className="font-semibold text-white">可用技能</h4>
                    <ul className="list-disc space-y-1 pl-5">
                      <li>
                        <code className="text-teal-300">echosub-fast</code>：快速模式，求快，適合日常影片或未特別指定模式時使用。
                      </li>
                      <li>
                        <code className="text-teal-300">echosub-high</code>：高品質模式，自動整理專有名詞術語表、語音辨識來源校正人名，並批次翻譯維持前後文一致。
                      </li>
                    </ul>
                  </div>
                  <div className="rounded-xl border border-white/10 bg-zinc-900/60 p-3.5 space-y-1.5">
                    <h4 className="font-semibold text-white">安裝與更新</h4>
                    <p>
                      {isDesktop ? (
                        <>
                          打開頂部「<strong>設定</strong>」→「<strong>AI 代理技能</strong>」，即可對{" "}
                          <strong>Antigravity</strong>、<strong>Claude Code</strong> 與{" "}
                          <strong>Codex</strong> 一鍵安裝或同步更新至最新版。
                        </>
                      ) : (
                        <>
                          下載 EchoSub 桌面版後，在「<strong>設定</strong>」→「<strong>AI 代理技能</strong>」即可一鍵安裝或同步更新；也可從專案的{" "}
                          <code className="text-teal-300">plugins/echosub/</code> 手動載入。
                        </>
                      )}
                    </p>
                  </div>
                  <div className="rounded-xl border border-white/10 bg-zinc-900/60 p-3.5 space-y-1.5">
                    <h4 className="font-semibold text-white">三種翻譯來源</h4>
                    <p>
                      可自由使用 EchoSub 設定好的<strong>本地模型</strong>、<strong>雲端 API</strong>，或直接請<strong>目前對話中的代理</strong>翻譯（時間軸由腳本鎖定並驗證索引，不會錯位）。未安裝 EchoSub 時，本機{" "}
                      <code className="text-teal-300">.srt</code>／<code className="text-teal-300">.vtt</code>（或影片同名字幕檔）也可由代理直接翻譯，成品依代理表現而定。
                    </p>
                  </div>
                </div>
              </>
            )}

            {activeSection === "faq" && (
              <>
                <h3 className="text-base font-semibold text-white">
                  常見問題（FAQ）
                </h3>
                <div className="space-y-3">
                  <div className="rounded-xl border border-white/10 bg-zinc-900/60 p-3.5 space-y-1">
                    <h4 className="font-semibold text-white">顯示「後端未連線」或「Demo 模式」？</h4>
                    <p>
                      {isDesktop ? (
                        <>後端會隨 EchoSub 自動啟動，請點擊頂部「重啟後端」；仍無法連線時，點「開啟 log 資料夾」查看 <code className="text-teal-300">backend.log</code>。</>
                      ) : (
                        <>請確認本機 <code className="text-teal-300">echosub-api</code> 已啟動（根目錄執行 <code className="text-teal-300">pnpm all</code> 或 <code className="text-teal-300">pnpm backend</code>）。</>
                      )}
                    </p>
                  </div>
                  {isDesktop && (
                    <div className="rounded-xl border border-white/10 bg-zinc-900/60 p-3.5 space-y-1">
                      <h4 className="font-semibold text-white">翻譯模型已在電腦裡，為什麼還要下載？</h4>
                      <p>
                        「安裝執行程式」下載的是執行模型所需的 PyTorch，不是翻譯模型，已下載的模型會直接使用。若改用 Ollama 則不需安裝，因為 Ollama 已內附執行模型的程式。
                      </p>
                    </div>
                  )}
                  <div className="rounded-xl border border-white/10 bg-zinc-900/60 p-3.5 space-y-1">
                    <h4 className="font-semibold text-white">沒有獨立顯卡或 VRAM 不足？</h4>
                    <p>
                      開啟「設定」切換至 <strong>OpenAI</strong>、<strong>Anthropic Claude</strong> 或 <strong>Google Gemini</strong>，無需下載本地模型即可翻譯；Whisper 語音模型也可改選 <code className="text-teal-300">small</code> 或 <code className="text-teal-300">base</code>。
                    </p>
                  </div>
                  <div className="rounded-xl border border-white/10 bg-zinc-900/60 p-3.5 space-y-1">
                    <h4 className="font-semibold text-white">修改 API Key 後需要重啟程式嗎？</h4>
                    <p>
                      不需要，在「設定」視窗按儲存後，後端會立即熱切換翻譯引擎並寫入 <code className="text-teal-300">.env</code>。
                    </p>
                  </div>
                </div>
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
