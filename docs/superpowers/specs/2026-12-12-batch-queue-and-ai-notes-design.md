# EchoSub 批次佇列與 AI 章節筆記／ASS 匯出 設計規格

- 日期：2026-12-12
- 狀態：已定案（§8 已決事項已於 2026-12-12 決議）
- 適用範圍：`echosub-api`、`packages/echosub-shared`、`echosub-desktop`、`echosub-ui`

---

## 1. 背景與問題

EchoSub 目前已完成單片處理的完整體驗（YouTube／本機影片字幕抓取、Whisper 轉錄、逐句串流翻譯、SQLite 斷點續譯、AB 循環與快捷鍵、術語表），但在以下兩個常見高頻情境仍有缺口：

1. **系列課程與多檔處理成本高**：面對 YouTube 播放清單或多集本機課程影片，使用者必須手動一部一部貼網址或拖放等待，無法一次排隊讓背景依序完成。
2. **長片複習與跨播放器匯出不足**：看完技術演講或長篇教學後，缺少依時間軸整理的章節重點與 Markdown 筆記；匯出格式也只有純 `.srt`，無法保留桌面／網頁播放器上的「中上英下」雙語排版樣式（`.ass`）。

同時，EchoSub 已完成 pnpm workspace 與 `@echosub/shared` 共用套件重構，因此這兩項新功能應從設計階段就**優先最大化共用**，避免桌面版與網頁版各自重複開發。

---

## 2. 目標與非目標

### 目標

1. **多檔／播放清單批次佇列（Batch Queue）**：支援貼上 YouTube 播放清單網址、桌面版多檔／資料夾拖放、網頁版多檔選取，由 `echosub-api` 統一排程、依序執行並持久化至 SQLite。
2. **AI 章節大綱與筆記／`.ass` 匯出**：利用既有的翻譯引擎連線（OpenAI / Claude / Gemini / Ollama / 本機模型）生成帶時間戳記的章節大綱與重點筆記，並提供雙語 `.ass` 與 Markdown 匯出。
3. **Monorepo 共用優先**：後端 API 100% 共用；前端純轉換函式與核心 UI 元件集中於 `packages/echosub-shared/`（`@echosub/shared`），桌面版與網頁版僅保留檔案選取與存檔對話框的平台薄層。

### 非目標

- 本次不修改 `echosub-extension/`（瀏覽器擴充套件不在 pnpm workspace 內，維持輕量疊加字幕定位）。
- 本次不實作 FFmpeg 硬字幕燒錄（Hardsub）與 Anki 單字卡，留待後續規格評估。
- 不變更現有 `EchoSubPlayer.tsx` 雙端分離架構。
- 不強制預設開啟平行轉錄（GPU VRAM 有限，預設循序處理）。

---

## 3. Monorepo 共用邊界設計

```text
echosub-api/                  # 100% 共用：佇列排程器、播放清單解析、AI 摘要、SQLite 持久化
packages/echosub-shared/      # 80%～95% 共用：
  ├─ src/lib/subtitles.ts     #   新增 buildAssFromCues()、buildMarkdownNotes()
  ├─ src/components/
  │   ├─ QueueDrawer.tsx      #   共用佇列抽屜（進度、取消、重試、點擊切換播放）
  │   └─ SummaryModal.tsx     #   共用章節大綱／重點筆記視窗（點擊章節跳轉、匯出 MD）
echosub-desktop/              # 薄層：多檔／資料夾 file_path 選取、原生另存新檔對話框
echosub-ui/                   # 薄層：瀏覽器 <input multiple> 上傳、Blob 下載
```

> [!IMPORTANT]
> `@echosub/shared` 內部僅可使用相對路徑（不可使用 `@/`）。新增元件後須確認 `echosub-desktop/src/index.css` 與 `echosub-ui/src/app/globals.css` 的 `@source` 涵蓋 `packages/echosub-shared/src`，並以 `pnpm verify` 同時驗證兩端建置與型別。

---

## 4. 功能一：批次佇列（Batch Queue）

### 4.1 設計原則

- **排程權責在後端**：即使使用者關閉網頁分頁或切換目前正在觀看的影片，佇列仍由 `echosub-api` 在背景依序推進並寫入 SQLite。
- **預設單線執行（Concurrency = 1）**：背景佇列一次只執行 1 筆任務，複用現有 `jobs` 表與斷點續譯機制。
  - 注意：`WhisperTranscriber` 與 `LocalTransformersTranslator` 皆為單例並以 `asyncio.Lock` 序列化推論（`transcriber.py`、`translator.py`），並行任務**不會**重複載入模型而爆 VRAM，而是互相等鎖。
  - 實際的衝突是**延遲**：Whisper 鎖的粒度是「整支影片轉錄」，背景項目轉錄長片時，其他任務會在轉錄階段卡住數分鐘；本地翻譯鎖為逐句粒度，兩個任務會交錯而各自變慢；雲端後端（OpenAI / Anthropic / Gemini / Ollama）的翻譯階段無此鎖。
- **互動任務優先（Interactive First）**：使用者在首頁、桌面版或擴充套件直接發起的單支影片任務（下稱「互動任務」）**一律維持現行立即串流**，不進入佇列。
  - 排程器在**取出下一筆** `pending` 項目前，先檢查是否有進行中的互動任務；若有則暫停取件，待所有互動任務結束（`done` / `error` / 取消）後自動恢復。
  - 已在執行中的佇列項目**不中斷**、照常跑完（現行架構無中途讓出機制，本次不實作搶占）。
  - 互動任務若在轉錄階段需等待 Whisper 鎖，串流送出 `status` 事件告知原因（例如「背景佇列正在轉錄《XXX》，完成後開始」），避免使用者誤以為卡住。
  - 實作上以 `JobManager` 區分任務來源（例如 `origin: 'interactive' | 'queue'`），排程器依此判斷，不需變更 NDJSON 事件格式。

### 4.2 SQLite Schema 擴充（`echosub-api/services/db.py`）

新增 `queue_items` 資料表，與現有 `jobs` 關聯：

```sql
CREATE TABLE IF NOT EXISTS queue_items (
    item_id TEXT PRIMARY KEY,
    batch_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    kind TEXT NOT NULL,           -- 'url' | 'media_path' | 'media_upload'
    source_value TEXT NOT NULL,   -- 影片 URL 或本機檔案路徑
    title TEXT NOT NULL DEFAULT '',
    source_lang TEXT NOT NULL DEFAULT 'en',
    target_lang TEXT NOT NULL DEFAULT 'zh-TW',
    status TEXT NOT NULL DEFAULT 'pending', -- 'pending' | 'running' | 'done' | 'error' | 'cancelled'
    job_id TEXT,                  -- 建立後對應至 jobs.job_id
    error TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    FOREIGN KEY (job_id) REFERENCES jobs(job_id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_queue_items_status_pos
    ON queue_items(status, position ASC, created_at ASC);
```

- 後端重啟時，若發現 `status = 'running'` 的項目，自動重設為 `pending`（若已有 `job_id` 則排程執行時直接觸發續譯），確保不遺失進度。

### 4.3 YouTube 播放清單展開（`echosub-api/services/youtube.py`）

新增輔助函式 `extract_playlist_entries(url: str) -> list[dict]`：
- 使用 `yt-dlp` 的 `extract_flat: True`（不設定 `noplaylist: True`），快速取得播放清單內每支影片的 `url`、`title` 與順序，不預先下載影片或字幕。
- 若輸入網址不是播放清單（單支影片），維持原有即時串流流程；前端偵測到清單參數（如 `list=`）或使用者明確選擇「加入佇列」時，呼叫佇列端點。

### 4.4 後端 API 端點（`echosub-api/routes/queue.py` 或併入 `translate.py`）

| Method | Path | 說明 |
| --- | --- | --- |
| `GET` | `/queue` | 取得目前佇列項目清單（含對應 `job` 的進度摘要：`translated_count`、`total`、`stage`） |
| `POST` | `/queue/playlist` | 傳入 `{ "url", "source_lang", "target_lang" }`，展開播放清單並批次寫入 `queue_items` |
| `POST` | `/queue/paths` | 桌面版專用：傳入 `{ "file_paths": [...], "source_lang", "target_lang" }` |
| `POST` | `/queue/upload` | 網頁版專用：多檔 `multipart/form-data` 上傳暫存後加入佇列 |
| `POST` | `/queue/{item_id}/retry` | 重試失敗或已取消的項目（若已有 `job_id` 則走斷點續譯） |
| `POST` | `/queue/reorder` | 調整 `pending` 項目順序 |
| `DELETE` | `/queue/{item_id}` | 取消執行中項目或移除 `pending` / 已完成項目 |
| `DELETE` | `/queue/completed` | 一鍵清除已完成與已取消紀錄 |

### 4.5 前端共用元件（`@echosub/shared`）

新增 `QueueDrawer.tsx`：
- **Props**：`open`、`onClose`、`apiBaseUrl`、`activeJobId`、`onSelectJob(jobId)`。
- **功能**：
  - 顯示整體進度摘要（例如 `已完成 3 / 8 部`）與各項目狀態徽章。
  - 執行中項目顯示目前階段（抓取字幕／Whisper 轉錄／翻譯 `N / Total`）。
  - 點擊已完成（或進行中）的項目直接呼叫 `onSelectJob(jobId)` 載入播放器觀看。
  - 支援單筆取消、失敗重試與清除已完成清單。

### 4.6 兩端整合差異

- **桌面版（`echosub-desktop`）**：支援一次選取或拖放多個本機影音檔（或資料夾掃描支援的副檔名），直接傳送 `file_paths` 給 `POST /queue/paths`（零上傳）。
- **網頁版（`echosub-ui`）**：在「上傳影音」分頁支援 `<input type="file" multiple>` 批次加入 `POST /queue/upload`。

---

## 5. 功能二：AI 章節大綱與筆記／`.ass` 匯出

### 5.1 設計原則

- **複用既有 `TranslatorBackend`**：不額外維護第二套 API Key 或 SDK 設定，直接使用使用者在 `SettingsModal` 設定好的引擎（OpenAI / Anthropic / Gemini / Ollama 等 OpenAI 相容端點）。
- **`local` 後端不建議用於摘要**：本地後端使用的是翻譯專用模型（如 TranslateGemma、HY-MT），不適合章節歸納與結構化 JSON 輸出。`local` 後端時：
  - `SummaryModal` 仍可手動生成，但顯示提示「目前為本地翻譯模型，摘要品質可能不佳，建議切換至雲端或 Ollama 等通用模型」。
  - 自動生成（見 5.6）一律不觸發。
- **預設手動觸發**：避免每部片都多花一次 LLM 費用，預設由使用者點擊「生成 AI 章節與筆記」；自動生成為選用開關，預設關閉。
- **長文分段處理（Map-Reduce）**：當影片逐字稿超過模型單次建議上下文長度時，先依時間區間切塊生成段落摘要，再整併為最終章節大綱，避免長片超長截斷或爆 Token。
- **結果持久化**：摘要生成後存入 SQLite，下次從歷史紀錄打開同一部影片可直接檢視，不重複消耗 API 額度。

### 5.2 SQLite Schema 擴充（`echosub-api/services/db.py`）

```sql
CREATE TABLE IF NOT EXISTS job_summaries (
    job_id TEXT PRIMARY KEY,
    summary_md TEXT NOT NULL,
    chapters_json TEXT NOT NULL DEFAULT '[]', -- [{"title": "...", "start_ms": 0, "end_ms": 120000, "bullets": ["..."]}]
    backend_name TEXT NOT NULL DEFAULT '',
    model_name TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    FOREIGN KEY (job_id) REFERENCES jobs(job_id) ON DELETE CASCADE
);
```

### 5.3 後端摘要服務與 API（`echosub-api`）

- **介面擴充**：在 `TranslatorBackend`（[translator.py](file:///z:/repo/EchoSub/echosub-api/services/translator.py)）新增通用的非逐句文字生成方法（例如 `generate_text(system_prompt, user_prompt)`），各後端實作對應呼叫並保留 `OpenCC` 繁體轉換（`s2twp`）。
- **新增端點**：
  - `GET /jobs/{job_id}/summary`：讀取既有章節與筆記快照；尚未生成時回傳 `null`（HTTP 200 `{ "summary": null }` 或 404）。
  - `POST /jobs/{job_id}/summary`：傳入 `{ "force": false }`，讀取該 `job_id` 的 `cues` 生成結構化章節（含 `start_ms` / `end_ms` / `title` / `bullets`）與總結 Markdown，寫入 `job_summaries` 後回傳。

### 5.4 共用純函式（`packages/echosub-shared/src/lib/subtitles.ts`）

1. **`buildAssFromCues(cues, options?)`**：
   - 產出標準 `[Script Info]`、`[V4+ Styles]`、`[Events]` 區段。
   - 提供兩組預設 Style（例如 `ZhTop` 與 `EnBottom`，支援傳入 `fontScale`、`displayMode`），確保在 PotPlayer / VLC / mpv 開啟時能呈現與 EchoSub 一致的「中上英下」排版與可讀描邊。
2. **`buildMarkdownNotes({ title, sourceUrl, summaryMd, chapters, cues, includeTranscript })`**：
   - 組合影片標題、來源、AI 總結、帶 `[mm:ss]` 時間標記的章節重點，以及可選附錄的完整雙語逐字稿，輸出標準 Markdown 字串。

### 5.5 共用 UI 元件（`packages/echosub-shared/src/components/SummaryModal.tsx`）

- **Props**：`open`、`onClose`、`apiBaseUrl`、`jobId`、`jobTitle`、`cues`、`onSeek(seconds)`、`onExportMarkdown?(content, defaultFilename)`。
- **行為**：
  - 開啟時先查詢 `GET /jobs/{job_id}/summary`；若尚未生成則顯示「生成 AI 章節與筆記」按鈕（並顯示目前使用的模型名稱）。
  - 顯示章節時間軸列表，點擊任一章節標題或時間戳記即呼叫 `onSeek(start_ms / 1000)` 並可選擇收合視窗。
  - 提供「重新生成」、「複製 Markdown」、「匯出 `.md` 筆記」按鈕；網頁版預設用 Blob 下載，桌面版可傳入 `onExportMarkdown` 呼叫原生另存新檔。
- **匯出選單擴充**：在桌面版與網頁版的匯出區新增「匯出雙語 `.ass`」選項（呼叫 `buildAssFromCues`）。

### 5.6 自動生成設定

- 新增設定項 `AUTO_SUMMARY`（`Settings.auto_summary`，可經 `POST /settings` 熱切換，並於 `SettingsModal` 提供選項）：

  | 值 | 行為 |
  | --- | --- |
  | `off`（預設） | 僅手動生成 |
  | `queue` | 僅批次佇列項目在翻譯完成後自動生成 |
  | `all` | 佇列項目與互動任務完成後皆自動生成 |

- 觸發條件：任務 `done` 且該 `job_id` 尚無 `job_summaries` 紀錄，且目前翻譯後端**非** `local`。
- 自動生成以獨立背景工作執行，**不阻塞**佇列取下一筆項目（雲端呼叫不佔 GPU，可與下一筆的轉錄並行）。
- **失敗隔離**：摘要失敗不影響 `queue_items.status`（項目仍為 `done`），僅記錄於日誌；使用者可在 `SummaryModal` 手動重試。`QueueDrawer` 可在項目上以小圖示標示「筆記已生成／生成失敗」。
- 新增設定需同步更新 `README.md`、`echosub-api/README.md`、`echosub-api/.env.example` 與 `docs/USER_GUIDE.md`（對齊 `AGENTS.md` 文件同步規範）。

---

## 6. 測試與驗證計畫

所有後端測試不得依賴真實網路請求或下載大型模型權重（對齊 `AGENTS.md`）：

1. **後端測試（`echosub-api/tests/`）**：
   - `test_queue.py`：測試 `queue_items` CRUD、循序執行排程、失敗重試、後端重啟恢復 `running -> pending`、以及 mock `yt-dlp` 展開播放清單；**互動任務優先**：有進行中互動任務時排程器不取件、互動任務結束後自動恢復、執行中的佇列項目不被中斷。
   - `test_summary.py`：以 mock `TranslatorBackend` 測試章節 JSON 解析、長逐字稿分段彙整、OpenCC 繁體轉換與 `job_summaries` 快取讀取；**自動生成**：`AUTO_SUMMARY` 三種值的觸發範圍、`local` 後端不觸發、已有摘要不重複生成、摘要失敗不改變佇列項目狀態。
2. **前端與 Monorepo 驗證**：
   - 執行 `pnpm verify`（涵蓋 `verify:hygiene`、`@echosub/shared`、`echosub-desktop` typecheck + build、`echosub-ui` typecheck + lint、`pytest`）。
3. **手動端對端檢查**：
   - 桌面版測試多檔拖放與 `.ass` / `.md` 原生另存新檔；網頁版測試播放清單加入佇列與章節點擊跳轉。

---

## 7. 建議實作順序

1. **Phase 1（低風險、立即可用）**：`@echosub/shared` 的 `buildAssFromCues()`、`buildMarkdownNotes()` + 雙端「匯出 `.ass`」按鈕。
2. **Phase 2（AI 章節與筆記）**：`echosub-api` 的 `TranslatorBackend.generate_text`、`job_summaries` 表與 `/summary` 端點 + `@echosub/shared` `SummaryModal`。
3. **Phase 3（批次佇列）**：`echosub-api` 的 `queue_items`、背景排程器（含互動任務優先）與播放清單展開 + `@echosub/shared` `QueueDrawer` + 桌面／網頁多檔匯入串接；`AUTO_SUMMARY` 自動生成（5.6）依賴佇列，於本階段一併實作。

---

## 8. 已決事項（Decisions）

1. **佇列與即時任務的關係**（2026-12-12 決定）：單支影片**一律立即串流、不進佇列**，採「互動任務優先」——排程器在有互動任務進行時暫停取下一筆，執行中的佇列項目不中斷；互動任務需等待 Whisper 鎖時以 `status` 事件告知。不採「佇列忙碌時把單支影片排隊」，因為那會讓使用者等整份清單跑完，且 VRAM 風險已由既有模型鎖處理。詳見 4.1。
2. **AI 摘要的觸發時機**（2026-12-12 決定）：預設手動生成；設定頁提供 `AUTO_SUMMARY`（`off` / `queue` / `all`，預設 `off`）。`local` 翻譯後端不自動生成並於手動生成時提示；摘要失敗不影響佇列項目狀態。詳見 5.1、5.6。
