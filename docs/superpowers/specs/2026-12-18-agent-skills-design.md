# EchoSub 代理技能（`echosub-fast`、`echosub-high`）設計規格

- 日期：2026-12-18
- 狀態：草稿，待確認
- 範圍：新增跨平台 plugin 目錄（相容 Claude Code、Codex、Antigravity）；`echosub-desktop/electron/main.cjs` 寫入 `install.json`；後端補「僅擷取／轉錄原文」能力以支援代理直翻；桌面版隨附技能包與設定頁一鍵安裝／同步；文件同步

## 1. 目的

使用者不一定想開 EchoSub 視窗。他們已經在 Claude Code、Codex 或 Antigravity（AGY）裡工作，希望直接說「幫我翻譯這支影片」，就拿到雙語字幕檔。

使用者可以依情境自由選擇**三種翻譯來源**：

1. **EchoSub 本地模型**（離線翻譯模型／Ollama 等）
2. **EchoSub 雲端 API**（OpenAI／Anthropic／Gemini API）
3. **由目前對話中的代理本身直接翻譯**（Claude／GPT／Gemini，無需另設 API Key）

技能提供兩種品質模式，由共用腳本驅動：

| 技能 | 用途 | 送出的 `quality_mode` |
| --- | --- | --- |
| `echosub-fast` | 快速翻譯，求快 | `fast` |
| `echosub-high` | 高品質翻譯，求準 | `high` |

- 走 **EchoSub 後端翻譯**時，`high` 實際做的事（後端現有行為，見 `routes/translate.py` 的 `_run_translation_into_job`）：批次翻譯、分析專有名詞建立術語表、語音辨識來源時先校正聽錯的人名。句數少於 4 句，或翻譯後端不支援批次時，後端會自動退回 `fast`。
- 走 **代理直翻**時，抓字幕／Whisper 轉錄／斷句與規則整理／時間軸鎖定仍由 EchoSub 後端與腳本負責，代理只負責純文字批次翻譯（`high` 多一步先抽術語表與人名校正）。

### 背景與依據

- `docs/superpowers/specs/2026-12-16-subtitle-quality-design.md` 記錄過以前由代理逐步操作全流程的字幕 skill：94 分鐘的片耗時 36 分鐘，且出現時間軸錯位與共用譯文的錯誤。新技能必須沿用這個教訓：**絕不讓代理直接修改時間軸或由代理包辦轉錄／斷句**；即便由代理執行翻譯，也必須由腳本鎖定時間軸並嚴格校驗句子索引一一對應。
- 後端已能每次請求單獨指定 `quality_mode`：`/youtube/translate_stream`、`/url/translate_stream`、`/media/transcribe_stream`、`/media/transcribe_path_stream`、`/jobs/srt`，走後端翻譯時不必改後端設定。

## 2. 目標與非目標

**目標**

1. 在 Claude Code、Codex 與 Antigravity（AGY）中，使用者說一句話即可得到雙語 SRT，不必手動開 EchoSub。
2. 支援三種翻譯來源：EchoSub 本地模型、EchoSub 雲端 API、以及由目前對話代理直接翻譯。
3. 不論使用者把 EchoSub 解壓縮到哪裡都找得到；未安裝 EchoSub 時，若提供 `.srt`／`.vtt` 字幕檔（或本地影片旁已有同名字幕檔）並由代理直翻，仍可直接進行字幕翻譯（並說明翻譯結果依目前代理的表現而定）。
4. 找不到或無法執行時，說出原因與下一步，不要靜默失敗。
5. 兩個技能共用同一支腳本，只有 `quality_mode` 不同。
6. 已安裝技能的使用者能透過本地版本比對、低頻線上檢查與桌面版一鍵同步得知並取得技能更新。

**非目標**

- 未安裝 EchoSub 且需要處理網址或本地影音轉錄的使用者（沒裝就提示去 GitHub Releases 下載，不代為下載或安裝）。
- claude.ai 網頁與 ChatGPT 網頁。它們不能執行本機指令，也連不到本機後端。
- 修改既有 NDJSON 串流事件格式或既有後端翻譯邏輯（僅允許新增「僅擷取／轉錄原文、不執行翻譯」的參數或端點，以支援代理直翻路線）。
- 修改使用者的 EchoSub 設定（翻譯引擎、品質預設、術語表）。
- macOS / Linux。桌面版目前只打包 Windows。

**要避免的做法**

- 讓代理修改時間戳、合併／拆分字幕條目，或讓相同原文共用譯文。
- 技能把使用者的 API Key 或 `.env` 內容讀出來、印出來或帶進對話。
- 技能自行下載模型、Whisper 或任何元件（專案規範：不自動下載大型模型）。

## 3. 考慮過的做法

| 做法 | 取捨 |
| --- | --- |
| A. 純啟動器型（只走 EchoSub 後端翻譯） | 管線單純，但未設定翻譯引擎或想直接用代理訂閱額度翻譯的使用者無法使用 |
| B. 純代理型（不靠 EchoSub） | 不必裝 EchoSub；但無字幕影片無法轉錄、缺少斷句與上下文管線，長片品質不穩 |
| **C. 混合型（採用）** | 以 EchoSub 管線為骨幹（抓字幕／轉錄／斷句／時間軸鎖定），翻譯階段可自由選用後端（本地模型或雲端 API）或由代理直翻；無 EchoSub 時僅對現成 `.srt`／`.vtt` 提供降級純翻並提示限制 |

使用者確認採用 **C**，以兼顧品質、彈性與不同翻譯額度來源。

## 4. 設計

### 4.1 交付形式（相容 Claude Code、Codex、Antigravity）

打包成同時相容 Claude Code 與 Antigravity（AGY）原生格式的 plugin，並保持 `SKILL.md` 為標準格式供 Codex 與各平台獨立載入：

```text
plugins/echosub/
  plugin.json                     # Antigravity 原生 plugin manifest
  .claude-plugin/plugin.json      # Claude Code plugin manifest
  skills/echosub-fast/SKILL.md
  skills/echosub-high/SKILL.md
  scripts/echosub_run.py          # 兩個技能共用
```

- 目錄放在 repo 根目錄 `plugins/echosub/`，不納入 pnpm workspace（與 `echosub-extension/` 同類：免建置）。
- **AGY 相容性**：
  - 根目錄 `plugin.json` 僅使用 Antigravity 支援的頂層欄位（`name`、`displayName`、`description`、`version`、`author`、`homepage`、`repository`、`logo`、`suggestedPrompts`），不放未定義欄位。
  - 本 plugin 不使用 `hooks.json`，因此 `plugin.json` 與 `.claude-plugin/plugin.json` 並存不會產生路徑衝突。
  - AGY 可作為原生 plugin 放進 `~/.gemini/config/plugins/echosub/`（全域）或 `.agents/plugins/echosub/`（workspace），也可單獨將 `skills/` 放入 `~/.gemini/config/skills/` 或 `.agents/skills/`。
- **統一命名為 `echosub-fast`、`echosub-high`**：避免在 AGY 或 Codex 以獨立 skill 方式安裝時，因裸名 `fast`、`high` 與其他技能撞名。
- `SKILL.md` 不使用單一平台專屬語法，內文使用繁體中文（台灣用語），與專案慣例一致。

### 4.2 找到 EchoSub（由上而下，找到就停）

| 層 | 做法 | 備註 |
| --- | --- | --- |
| 1 | 探測 `127.0.0.1` 的 `41736`–`41740` 與 `8000`，`GET /health` 回 `app: "echosub"` 即採用 | 後端已在跑時不需知道安裝位置；與擴充套件相同的探測方式 |
| 2 | 讀 `%APPDATA%\EchoSub\install.json`（`ECHOSUB_DATA_DIR` 有設定時讀該目錄） | 見 §4.3；取得 `pythonPath`、`apiDir` 與桌面版 `version` |
| 3 | 掃常見位置的 `EchoSub*\EchoSub.exe`：下載、桌面、文件資料夾，以及 `C:\Tools` 這類頂層資料夾 | 只在前兩層都失敗時才做；不遞迴掃整顆磁碟 |
| 4 | 問使用者一次：請他貼上 EchoSub 資料夾路徑 | 存入資料目錄的 `skill.json`，之後先讀這個 |

- `install.json` 或 `skill.json` 記錄的路徑若已不存在，視為失效，退回下一層。
- 第 3、4 層找到 `EchoSub.exe` 後，內建 Python 位於 `<資料夾>\resources\python\python.exe`、後端位於 `<資料夾>\resources\echosub-api`（對應 `main.cjs` 的 `bundledPythonPath()` 與後端目錄尋找邏輯）。
- **全部找不到時**：
  - 若輸入是 `.srt`／`.vtt` 字幕檔（或本地影片同資料夾已有同名 `.srt`／`.vtt`），詢問或依使用者指示進入「無 EchoSub 代理直翻模式」（見 §4.5）。
  - 若輸入是網址或沒有現成字幕的本地影音檔，回報「找不到 EchoSub」，附 GitHub Releases 連結，結束。

### 4.3 `install.json`（`main.cjs` 的小改動）

桌面版每次啟動、視窗建立後，寫入 `<資料目錄>\install.json`：

```json
{
  "version": "0.11.0",
  "exePath": "D:\\Apps\\EchoSub\\EchoSub.exe",
  "apiDir": "D:\\Apps\\EchoSub\\resources\\echosub-api",
  "pythonPath": "D:\\Apps\\EchoSub\\resources\\python\\python.exe",
  "updatedAt": "2026-12-18T10:00:00.000Z"
}
```

- 只在打包版（`app.isPackaged`）寫入，避免開發模式把路徑指到原始碼目錄。
- 先寫暫存檔再改名；寫入失敗只記到後端日誌，不影響啟動。
- 檔案內只有路徑與版本，沒有任何使用者設定或金鑰。
- `version` 欄位同時供技能腳本做零網路的本地版本比對（見 §4.7）。
- 只有**新版本**的使用者會有這個檔案；舊版使用者走第 3、4 層。發版與版本號依 `AGENTS.md` 流程處理。

### 4.4 腳本流程（`echosub_run.py`）

只使用 Python 標準庫，優先由 EchoSub 內建 Python 執行（不要求使用者另裝 Python）；降級純翻模式若無 EchoSub 則改用系統 Python（或由代理直接配合純文字流程處理）。`SKILL.md` 負責 §4.2 的定位並呼叫腳本；腳本負責其餘事項。

**共用參數**：輸入（YouTube／影音網址、本地影音路徑、`.srt`／`.vtt` 檔案）、`--quality fast|high`、`--translator auto|backend|agent`（預設 `auto`）、`--source-lang`、`--target-lang`、`--out`、`--no-update-check`。

- `auto` 選擇規則：使用者明說「你直接翻／用代理翻」→ `agent`；否則若 EchoSub 後端已設定翻譯引擎（`configured` 為真）→ `backend`；若後端未設定翻譯引擎，詢問使用者要開啟 EchoSub 設定或改由代理直翻。

#### 路線 A：EchoSub 後端翻譯（本地模型／雲端 API）

1. 找到後端；沒有在跑時，用 `pythonPath` 在 `apiDir` 啟動 `uvicorn main:app --host 127.0.0.1`，埠從 `41736`–`41740` 中選第一個可用的。啟動的環境變數比照 `main.cjs`：移除 `PYTHONHOME`、`PYTHONPATH`，設 `PYTHONNOUSERSITE=1`、`ECHOSUB_BUNDLED_PYTHON=1`。
2. `GET /settings` 確認 `configured` 為真；否則提示使用者可開啟 EchoSub 設定，或改走 `--translator agent` 由代理直翻。`high` 時另檢查 `supports_high_quality_batch`，不支援就告知使用者目前的翻譯引擎會自動以快速模式處理。
3. 依輸入類型呼叫對應端點並帶 `quality_mode`：
   - 網址：`POST /url/translate_stream`（JSON body）
   - 本地影音：`POST /media/transcribe_path_stream`（以 `file_path` 傳本機路徑，不上傳檔案）
   - 字幕檔：`POST /jobs/srt`（上傳）
4. 讀 NDJSON 串流：每隔一段時間把 `status` 進度整理成一行輸出給代理；收到 `cue` 就累積；收到 `done` 結束；收到 `error` 或 `cancelled` 時原樣回報訊息。
5. 把累積的 cue 組成雙語 SRT，寫到 `--out`（預設為輸入檔旁，或目前資料夾加上依標題或網址產生的檔名）。**不覆蓋既有檔案**，同名時加序號。
6. 回報輸出檔路徑、句數、耗時、使用的模式與翻譯來源（以及更新提示，見 §4.7）。
7. 若後端是腳本自己啟動的，結束前關閉它；若是原本就在跑的（例如桌面版開著），不關閉。

結果同時留在 EchoSub 的歷史紀錄中，使用者之後開桌面版也看得到。

#### 路線 B：代理直翻（EchoSub 擷取／轉錄 + 代理翻譯）

1. **提取原文與鎖定時間軸**（子命令 `extract`）：
   - 腳本啟動／連線 EchoSub 後端，呼叫「僅擷取／轉錄原文」端點（重用現有 YouTube 字幕抓取、Whisper 轉錄、斷句與規則整理，但不呼叫後端翻譯器）。
   - 將完整時間軸與原文存成工作暫存檔（`timeline.json`），並輸出只含 `[{"index": 0, "text": "..."}, ...]`（**不含時間戳**）的分批原文 JSON 給代理。
2. **代理分批翻譯**：
   - `echosub-fast`：代理依批次直接翻譯每條 `text`，輸出嚴格對應 `index` 的譯文 JSON。
   - `echosub-high`：代理先通覽原文整理專有名詞術語表與（若為語音辨識）人名校正，再帶術語表分批翻譯。
   - 規則：禁止合併或拆分條目、禁止跳號、禁止相同短句共用譯文。
3. **驗證與合回 SRT**（子命令 `merge`）：
   - 腳本讀取代理產出的譯文 JSON 與先前的 `timeline.json`，嚴格檢查所有 `index` 100% 一一對應且無空白／遺漏（有缺漏則回報缺少的 `index` 供代理補翻）。
   - 套用時間軸（完全沿用原始時間戳，不允許變動），寫出雙語 SRT 到 `--out`（同樣不覆蓋既有檔案）。
4. 若後端是腳本自己啟動的，在 `extract` 完成後即可關閉。

### 4.5 無 EchoSub 的代理直翻模式（僅限 `.srt`／`.vtt` 或已有同名字幕的本地影片）

當電腦未安裝 EchoSub、但使用者提供本機 `.srt`／`.vtt` 字幕檔（或本地影片同資料夾已有同名 `.srt`／`.vtt`）並希望由代理直接翻譯時，允許不經 EchoSub 後端直接執行：

- 腳本解析 `.srt`／`.vtt` 並鎖定原時間軸，抽出 `index + text` 交由代理翻譯後合回雙語 SRT（流程同路線 B 的 `extract`／`merge`，但跳過 EchoSub 後端）。
- **於開始前與結果回報中以中性語氣說明**：此模式未經過 EchoSub 的字幕整理與術語表管線，**翻譯品質與風格將直接取決於目前對話代理的表現**；若需語音轉錄、完整字幕管線或歷史紀錄管理，可安裝 EchoSub（附 GitHub Releases 連結）。

### 4.6 技能行為

- `SKILL.md` 的描述要讓代理在「翻譯字幕」「雙語字幕」「翻譯這支影片」等說法下選用，並以 `echosub-fast`（快）與 `echosub-high`（準）區分：使用者沒指定時，**預設用 `echosub-fast`**，並在回覆中提一句可改用 `echosub-high`。
- 若使用者明確指定「用本地模型翻」「用 API 翻」或「你直接幫我翻」，對應帶入 `--translator backend` 或 `--translator agent`。
- 長時間任務：腳本在背景執行，代理定期讀取進度行回報，不阻塞對話。
- 沒有字幕又沒有本地影音可轉錄時（例如 YouTube 無字幕），後端會自動轉錄；若 Whisper 元件或模型尚未下載，腳本回報提示，**不代為觸發下載**。

### 4.7 技能更新通知與同步機制

由於各家代理對本機安裝的技能沒有統一的自動推播更新，採用四層搭配：

1. **零網路本地版本比對**：
   - 技能內建 `SKILL_VERSION`（與桌面版同版號，寫在 `plugin.json`、`.claude-plugin/plugin.json` 與 `echosub_run.py`）。
   - 每次執行 `echosub_run.py` 讀到 `install.json` 時，直接比對 `SKILL_VERSION` 與桌面版 `version`；若技能落後，於任務結尾附一行提示提醒更新，完全不需連網。
2. **低頻線上版本檢查**：
   - 執行 `echosub_run.py` 時，**每 24 小時最多檢查一次** GitHub Releases（逾時 1–2 秒，快取時間戳與最新版本於 `%APPDATA%\EchoSub\skill-update-check.json`）。
   - 發現新版時**不中斷任務、不自動覆蓋檔案**，僅在完成回報尾端附一行提示與更新方式；離線、逾時或查詢失敗皆靜默略過，並提供 `--no-update-check`（或環境變數 `ECHOSUB_NO_UPDATE_CHECK=1`）關閉。
3. **可拉取更新的安裝方式**：
   - 文件優先建議用可一鍵更新的方式安裝（例如 Claude Code plugin 來源，或 AGY／Codex 以 `git clone` 安裝至對應目錄，更新只需 `git pull`），而非手動下載 zip 覆蓋。
4. **桌面版隨附技能包與設定頁一鍵安裝／同步**：
   - 打包桌面版時，透過 `echosub-desktop/package.json` 的 `extraResources` 將 `plugins/echosub/` 一併帶入發佈目錄（例如 `resources/skills/echosub`）。
   - 桌面版設定頁新增「代理技能」區塊：偵測本機 Claude Code、Antigravity（`~/.gemini/config/plugins/echosub`）、Codex（`~/.agents/skills/` 等）已安裝狀態與版號，提供**一鍵安裝／同步更新**按鈕。
   - 桌面版升級後若偵測到使用者曾安裝舊版技能，於設定頁或通知列提示一鍵同步至新版。

### 4.8 錯誤與回報

| 情況 | 行為 |
| --- | --- |
| 找不到 EchoSub（網址或影音檔） | 說明並附下載連結，結束 |
| 找不到 EchoSub（`.srt`／`.vtt` 或已有同名字幕的本地影片） | 說明可改由目前代理直接翻譯，並註明未經 EchoSub 管線、翻譯成品依代理表現而定 |
| 後端啟動失敗（埠被佔用、Python 缺失） | 回報原因與 `backend.log` 路徑（資料目錄下） |
| 翻譯引擎未設定、金鑰錯誤、Ollama 未啟動 | 轉述後端 `error` 事件的訊息，指引開啟 EchoSub 設定，或詢問改用代理直翻 |
| 代理直翻結果缺漏或索引不符 | 列出缺失／異常的 `index` 供代理補齊，不寫出錯位 SRT |
| 任務被取消或中斷 | 回報「已翻譯 N／M 句」；後端路線重跑同一網址會由後端續譯 |
| 輸出路徑無法寫入 | 改存到使用者資料夾下的 `EchoSub-output`，並告知實際路徑 |

## 5. 測試與驗證

- 腳本的定位邏輯（四層、失效路徑、`ECHOSUB_DATA_DIR`）、NDJSON 解析、SRT 組裝與不覆蓋檔案、代理直翻的 `extract`/`merge` 索引驗證、無 EchoSub 純 SRT 解析、以及版本檢查（本地 `install.json` 比對與 24 小時快取限頻），以標準庫 `unittest`／`pytest` 與假的 HTTP 後端測試，不依賴網路與模型權重。測試放在 `plugins/echosub/tests/`。
- 後端新增「僅擷取／轉錄原文」端點或參數：`pnpm verify:api`（在 `echosub-api/tests/` 補測試，不觸發下載模型或網路）。
- `plugin.json`（AGY）與 `.claude-plugin/plugin.json`（Claude Code）合法 JSON 與版號一致檢查：納入 `pnpm verify:hygiene`。
- `main.cjs` 的 `install.json` 寫入與桌面版設定頁技能同步 UI：`pnpm verify:desktop`（typecheck + `build:renderer`），並以隔離實例確認檔案內容。
- 因桌面版打包會新增 `extraResources` 隨附 `plugins/echosub/`，實作該部分時須執行 `pnpm desktop:pack` 與 `pnpm desktop:smoke` 驗證打包版。
- 手動驗證（寫進實作計畫）：在有裝 EchoSub 的電腦上分別測試 `echosub-fast` 與 `echosub-high`、後端翻譯與代理直翻（YouTube 網址、本地影片、SRT 檔），以及無 EchoSub 的 SRT 降級純翻；並分別在 Claude Code、Antigravity 與 Codex 實測技能探索與執行。

## 6. 文件同步

- `README.md`、`README.zh-TW.md`、`docs/USER_GUIDE.md` 新增「在 Claude Code／Codex／Antigravity 使用」一節：三種翻譯來源說明、安裝與更新方式（含桌面版一鍵同步）、無 EchoSub 降級純翻的限制。
- 後端新增「僅擷取／轉錄原文」端點或參數時，同步更新 `echosub-api/README.md`。
- `.agents/memory/active-context.md` 在實作完成後更新。

## 7. 留給實作者決定

- `plugin.json` 與 `.claude-plugin/plugin.json` 的細節欄位，以及 Codex 端各系統的預設安裝目錄清單。
- 後端「僅擷取／轉錄原文」採獨立端點或既有端點加參數。
- 進度行的輸出頻率與格式、代理直翻預設每批句數（例如 40–60 句）。
- 第 3 層掃描的確切資料夾清單與逾時。
- 預設輸出檔名的產生規則。

## 8. 待確認事項

- plugin 放在本 repo（`plugins/echosub/`）並與桌面版同版號同步發版；後續是否另開獨立 repo 或上架 Antigravity Agent Marketplace／Claude plugin marketplace，可視使用回饋再決定。
- 桌面版設定頁「一鍵安裝／同步技能」是否與第一階段核心技能一起交付，或拆成第二個 PR 避免單一 PR 過大。
