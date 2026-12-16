# EchoSub 專案架構

> 本機執行的雙語字幕工具與互動式播放器（pnpm workspace monorepo + Python FastAPI 後端）。

## 1. 頂層目錄結構

| 目錄 | 技術棧 | 職責 |
| --- | --- | --- |
| `echosub-api/` | Python 3.11+、FastAPI、SQLite、faster-whisper、transformers | 核心後端（不在 pnpm workspace）：字幕抓取、Whisper 語音辨識、多引擎翻譯、佇列、摘要與持久化 |
| `packages/echosub-shared/` | TypeScript、React 19 | 共用前端套件（`@echosub/shared`）：字幕解析與 SRT/ASS/Markdown 匯出、共用 UI 元件（直接匯出原始碼由 Vite / Next 轉譯） |
| `echosub-desktop/` | Electron 35 + Vite 7 + React 19 + Tailwind 4 | 主力桌面版：自動啟動／管理內建 Python 與 `echosub-api`（Port `41736`–`41740`），提供本機靜態服務與檔案 IPC |
| `echosub-ui/` | Next.js 16 + React 19 + Tailwind 4 | 網頁版播放器（支援無後端 Demo 模式，預設連 `http://localhost:8000`） |
| `echosub-extension/` | Chrome / Edge Manifest V3（純 JS） | 免建置瀏覽器擴充套件，自動探測本機後端（`41736`–`41740`、`8000`） |
| `scripts/` | Node.js | 開發與發佈腳本（`all.mjs`、`build-python-runtime.mjs`、`lock-python.mjs`、`smoke-desktop.mjs`、`repo-hygiene.mjs`、`verify-api.mjs`） |
| `docs/` | Markdown | 操作手冊（`USER_GUIDE.md`）與設計規格（`docs/superpowers/specs/`） |

---

## 2. 後端架構（`echosub-api/`）

### 進入點與設定
- `main.py`：FastAPI app、CORS、lifespan（初始化 `ComponentManager` → `TranslatorBackend` → `JobManager` → `WhisperTranscriber` → `QueueManager`，以及背景補抓歷史 URL 標題與檔案輪替 log）。
- `config.py`：`Settings`（pydantic-settings）；使用者資料目錄由 `get_data_dir()` 決定（Windows 為 `%APPDATA%\EchoSub`，可用 `ECHOSUB_DATA_DIR` 覆寫），存放 `.env`、`echosub.db`、`backend.log` 與快取。

### API 路由（`routes/`）
- `routes/translate.py`：任務建立與管理（YouTube／網址、本地檔案路徑／上傳、SRT/VTT 檔）、NDJSON 即時串流（`/jobs/{job_id}/stream`）、斷點續譯、單句編輯與重譯、詞彙表（Glossary）、AI 摘要筆記、遠端影音與 HLS 代理。
- `routes/queue.py`：背景排程佇列（批次加入任務、順序執行、狀態查詢）。
- `routes/settings.py`：設定讀寫、翻譯引擎熱切換（`POST /settings`），以及輕量品質預設更新（`PATCH /settings/quality`，寫入 `.env` 且不重啟模型）。
- `routes/components.py`：桌面版選用元件（`whisper-gpu`、`local-model`）的安裝、移除與狀態查詢。

### 核心服務（`services/`）
- `youtube.py`：YouTube／網頁字幕抓取（含 yt-dlp fallback）、音訊下載、串流資訊與標題擷取。
- `transcriber.py`：`WhisperTranscriber`（延遲載入 `faster-whisper`，使用 PyAV `_decode_audio_16k()` 轉 16kHz mono float32 以相容新版 PyAV；啟用 `vad_filter=True`、`word_timestamps=True`、`condition_on_previous_text=False`，以詞間距 `max_word_gap=2.0s` 切分跨靜音長句，並自動將 Whisper 標錯起點的前導孤詞碎片併回主句真實起點，支援用後自動卸載釋放 VRAM）。
- `translator.py`：`TranslatorBackend` 抽象與實作（`local` / `openai` / `anthropic` / `gemini`，含 Ollama 與 HY-MT 專用 prompt）；支援前後句 context window、命中詞彙表注入、OpenCC `s2twp` 轉台灣繁體（含台灣詞彙保護與重複轉換修復）。
- `batch_translator.py`：高品質批次翻譯引擎（`quality_mode="high"`）：翻譯前自動抽取人名／專有名詞表（含多詞人名單名，使用者既有詞彙表優先）、批次上下文 + `index<TAB>translation` TSV 防錯行、缺漏單句補翻／大量缺漏拆半重試；HY-MT 與 TranslateGemma 等單句模型自動退回逐句模式。
- `jobs.py`：`JobManager` 與 `TranslationJob`，負責生命週期、NDJSON 事件（`status`、`cue`、`done`、`error`）、取消與斷點續譯，以及歷史內容延遲載入。
- `db.py`：SQLite 持久化（翻譯中存 `source_entries` 與逐句 `cues`；完成後封存為 JSON 存入 `job_archives` 並清理逐句列）。
- `queue.py`：`QueueManager`，協調背景批次任務執行。
- `summarizer.py`：呼叫翻譯引擎的 `generate_text()` 產生章節大綱與重點筆記。
- `srt.py`：SRT / WebVTT 解析、時間戳轉換與雙語 SRT 輸出。
- `media_tools.py`：尋找 `ffmpeg`（優先使用 `imageio-ffmpeg` 隨附執行檔，其次系統 PATH）。
- `components.py` / `capabilities.py`：選用大型依賴（`torch`、CUDA 函式庫等）的安裝管理與硬體能力偵測。

---

## 3. 前端與擴充套件架構

### 共用套件（`packages/echosub-shared/src/`）
- `lib/subtitles.ts`：字幕解析、時間格式化、匯出雙語 SRT、**匯出中上英下 ASS（`buildAssFromCues`，單條 `Dialogue` + `\N{\rEnBottom}` 雙樣式，自動跟隨字級與顯示模式）**、以及匯出 Markdown AI 筆記（`buildMarkdownNotes`）。
- `components/`：`DraggableSubtitlesOverlay`（可拖曳雙語字幕疊加層）、`TranscriptSidebar`（可點擊搜尋與單句編輯的逐字稿側欄）、`TranslationQualityPopover`（頂部來源列右側固定的快速／高品質切換小面板）、`SettingsModal`（含線上／本地／SRT 翻譯品質預設與批次設定）、`GlossaryModal`、`SummaryModal`、`QueueDrawer`、`ComponentInstaller`、`ServerModelStatus`、`ManualModal`。

### 平台專屬應用
- `echosub-desktop/`：`electron/main.cjs` 負責尋找內建或環境 Python、啟動 `uvicorn`、代理本地影音與 IPC；`electron/preload.cjs` 暴露 API；`src/components/EchoSubPlayer.tsx` 與 `HistoryDrawer.tsx` 為桌面版播放器與歷史抽屜。
- `echosub-ui/`：Next.js 16 網頁版入口（`src/app/page.tsx`）與網頁版播放器（`src/components/EchoSubPlayer.tsx`）。
- `echosub-extension/`：`background.js` 負責探測本機後端與轉發請求，`content.js` / `overlay.css` 在網頁播放器上疊加雙語字幕，`popup.*` 提供快速操作介面。

---

## 4. 現行字幕處理管線

支援兩種翻譯品質模式（於設定頁與頂部 `TranslationQualityPopover` 統一管理預設值，亦可單次覆蓋）：
- **快速模式（`fast`，線上影片預設）**：逐句附前後句 context 與詞彙表即時串流翻譯。
- **高品質模式（`high`，本地影音與 SRT 預設）**：自動抽取專有名詞表 + 批次上下文 TSV 翻譯（預設 40 句／批、索引防錯行、缺漏自動補翻），每批完成即串流至前端並支援斷點續譯。

1. **YouTube / 線上網址**
   - 優先抓既有字幕（若設定 `force_whisper` 或無字幕且允許 fallback，才下載音訊送 `WhisperTranscriber`）。
   - 依 `online_translation_quality` 進入快速或高品質翻譯管線。
2. **本地影音檔（路徑或上傳）**
   - 目前送進 `WhisperTranscriber`（單次 `faster-whisper` 辨識 + 孤詞斷句修復）取得 `SubtitleEntry[]`，接著依 `local_translation_quality`（預設 `high`）進入翻譯管線。
   - **後續規劃（Phase 2 / 3）**：本地 MKV/MP4 優先抽取內嵌文字字幕軌（支援 en/es/it）、輕量幻覺去重，以及視需要補上 Unicode 化的事後時間軸原地修復。
3. **SRT / VTT 字幕檔**
   - 透過 `parse_subtitles()` 解析後依 `srt_translation_quality`（預設 `high`）進入翻譯管線。
