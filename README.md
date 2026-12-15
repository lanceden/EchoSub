# EchoSub

**貼上 YouTube 連結或拖進本地影片，直接在本機生出可點擊、可搜尋的雙語字幕播放器。**

> 完整使用說明請見 **[操作手冊（docs/USER_GUIDE.md）](./docs/USER_GUIDE.md)**（網頁版與桌面版皆可點頂部「操作手冊」直接開啟，擴充套件內亦有快速連結）。
>
> 不知道該選哪個翻譯模型？請看 **[翻譯模型實測比較（docs/MODEL_BENCHMARK.md）](./docs/MODEL_BENCHMARK.md)**：本機、Ollama 與自架伺服器的速度與譯文品質實測，以及低階顯卡的推薦模型。

![EchoSub 介面預覽](./docs/demo.png)

## 跟瀏覽器翻譯外掛、YouTube 自動翻譯差在哪？

平常看國外技術課或演講影片，內建翻譯常常翻得很生硬、沒字幕的影片完全沒輒，也沒辦法回頭搜尋講者剛才提過哪個專有名詞。EchoSub 把整條流程搬到本地跑：

- **獨立 Electron 桌面版（推薦）**：點兩下直接開，背景自動啟動與回收本地後端（免開終端機、免開瀏覽器）；本地影片直連磁碟免上傳、支援全視窗拖放開片、`.mkv` / HEVC 自動 FFmpeg 相容串流、原生另存同目錄 `.srt`，並內建 **SQLite 歷史紀錄清單**。
- **貼上 YouTube 網址就直接跑**：後端自動抓字幕、把零碎片段合併成完整句子再逐句串流翻譯；如果影片根本沒字幕，會自動退回本地 **Whisper（`faster-whisper`）** 辨識語音。
- **本地影片／音檔也能用**：支援 `.mp4`、`.mkv`、`.webm`、`.mov`、`.mp3`、`.wav` 等格式，桌面版直連磁碟零上傳，後端用 Whisper 轉錄並即時串流雙語字幕，檔案完全不上傳到雲端。
- **互動式雙語逐字稿側欄**：邊看邊同步高亮目前這一句，點任何一句直接跳轉時間軸，也能直接搜尋中文或英文關鍵字。
- **播放器自己調到順眼**：字幕框可自由拖拉位置，支援切換「中英雙語／僅中文／僅原文」、字體大小、底色透明度，也能一鍵匯出標準 `.srt` 或保留「中上英下」排版的 `.ass` 特效字幕。
- **AI 章節大綱與 Markdown 筆記**：用現有設定的模型（OpenAI / Claude / Gemini / Ollama 等）為影片整理可點擊時間軸的章節大綱與重點筆記，支援長片分段摘要（Map-Reduce）與匯出 `.md`。
- **批次佇列（播放清單與多檔排程）**：貼上 YouTube 播放清單網址或一次加入多部本地影音檔，背景依序轉錄翻譯並支援斷點續譯；單支即時觀看維持「互動任務優先」。
- **翻譯模型隨你換（介面一鍵設定）**：預設用免申請權限的本地輕量模型 `tencent/HY-MT1.5-1.8B`，也可在介面「**設定**」視窗直接輸入 **OpenAI API**、**Anthropic Claude API**、本機 **Ollama** 或 **Google Gemini** 金鑰，熱切換免重啟後端。

## 專案結構

```text
EchoSub/
├── echosub-api/        # FastAPI 後端（YouTube / yt-dlp 字幕與串流、Whisper 辨識、雙語翻譯、批次佇列、AI 筆記、SQLite）
├── packages/echosub-shared/ # 共用字幕／ASS／Markdown 轉換與前端 UI 元件（@echosub/shared）
├── echosub-desktop/    # Electron + Vite 桌面版（點兩下啟動、自動管理後端、本地大檔零上傳、歷史紀錄抽屜）
├── echosub-ui/         # Next.js 16 網頁版播放器與互動式逐字稿介面
├── echosub-extension/  # Chrome / Edge 擴充套件（免建置，直接疊雙語字幕在原網站影片上）
└── docs/               # 介面預覽圖、設計規格（docs/superpowers/specs/）、操作手冊（USER_GUIDE.md）與模型實測（MODEL_BENCHMARK.md）
```

## 快速開始

### 桌面版（`echosub-desktop`，推薦）

**一般使用者**：從 [Releases](https://github.com/lanceden/EchoSub/releases) 下載 `EchoSub-Desktop-win-x64-*.zip`，解壓縮後點兩下 `EchoSub.exe` 即可，**不需安裝 Python 或輸入任何指令**。發佈版內含字幕抓取、雲端／Ollama 翻譯與 Whisper（CPU）所需元件；有 NVIDIA 顯示卡時，可在「設定」→「選用元件」按鈕安裝 **語音辨識 GPU 加速**（下載約 527 MB）或 **離線翻譯元件**（下載約 2.7 GB，已包含 GPU 加速）。播放 `.mkv` 等需轉碼的格式所需的 `ffmpeg` 也已內附。發佈版包含的第三方元件與授權見 [THIRD_PARTY_NOTICES.md](./THIRD_PARTY_NOTICES.md)。

**從原始碼執行或打包**：先安裝後端 Python 依賴與前端依賴（需要 Node.js 22+、pnpm 11、Python 3.11+；`ffmpeg` 由 `imageio-ffmpeg` 套件提供，不需另外安裝）。前端子專案是 pnpm workspace，**只要在專案根目錄執行一次 `pnpm install`**：

```bash
cd echosub-api
python -m pip install -r requirements.txt
cp .env.example .env

cd ..
pnpm install
```

在專案根目錄執行：

```bash
# 開發模式（熱重載）
pnpm desktop:dev

# 打包 Windows 執行檔（產出 echosub-desktop/release/win-unpacked/EchoSub.exe）
pnpm desktop:pack

# 驗證打包後的 EchoSub.exe 在沒有系統 Python 時也能啟動後端
pnpm desktop:smoke
```

打包時會自動下載固定版本的 Python 並安裝核心套件（首次約需下載 150 MB，之後沿用），放進發佈包的 `resources/python`。若要讓打包版改用自己的 Python 環境，請設定環境變數 `ECHOSUB_PYTHON` 為該環境的 `python.exe`。

打包後可執行以下指令在 Windows 桌面建立捷徑，之後**點兩下桌面圖示即可直接啟動**（自動在背景拉起並回收 `echosub-api`，無需手動開終端機）：

```powershell
pwsh -ExecutionPolicy Bypass -File echosub-desktop/scripts/create-shortcut.ps1
```

桌面版後端預設使用埠 `41736`，被其他程式佔用時會依序改用 `41737`–`41740`，不會佔用開發常用的 `8000`；若已有手動啟動的 `echosub-api`（含 `8000`）則直接沿用。要固定使用特定埠，可設定環境變數 `ECHOSUB_API_PORT`（指定後不會自動換埠，被佔用時會顯示錯誤）。

### 網頁版（`echosub-ui` + `echosub-api`）

只想先看介面效果的話，單獨啟動前端就會自動載入內建的互動範例（Demo 模式），不用先裝 Python 環境。

要同時啟動前後端，先安裝依賴，再從專案根目錄執行 `pnpm all`：

```bash
pnpm install
cd echosub-api
python -m pip install -r requirements.txt
cd ..
pnpm all
```

需要 Python 3.11+（`ffmpeg` 已由 `imageio-ffmpeg` 套件提供）。按 `Ctrl+C` 可一起停止前後端。若要建立後端環境設定，將 `echosub-api/.env.example` 複製為 `echosub-api/.env`。

也可以從專案根目錄分別啟動單一服務：

```bash
pnpm frontend
pnpm backend
```

### 1. 啟動前端（`echosub-ui`）

需要 Node.js 22+ 與 pnpm 11（版本由根目錄 `package.json` 的 `packageManager` 釘住，可用 `corepack enable` 自動切換）。

```bash
pnpm install      # 在專案根目錄執行
pnpm ui:dev
```

打開 `http://localhost:3000` 就能開始用。若後端不是跑在 `http://localhost:8000`，在 `echosub-ui/.env.local` 設定 `NEXT_PUBLIC_API_URL` 即可。

### 2. 啟動後端（`echosub-api`）

需要 Python 3.11+（`ffmpeg` 已由 `imageio-ffmpeg` 套件提供）。

```bash
cd echosub-api
pip install -r requirements.txt
cp .env.example .env
uvicorn main:app --reload --port 8000
```

第一次啟動本地模式會自動從 Hugging Face 下載權重（請預留磁碟空間，並視網速等待幾分鐘，網頁右上角會顯示「模型下載／載入中」直到轉成綠燈）：
- 翻譯模型 `tencent/HY-MT1.5-1.8B`：約 **3.6 GB**
- 語音模型 `faster-whisper large-v3-turbo`：約 **1.6 GB**（第一次真的需要語音辨識時才下載，平常不佔 VRAM）

如果電腦沒有獨立顯卡、磁碟空間不夠，或不想在本地下載大模型，可以直接切到下方的 `openai` 模式接 Ollama 或雲端 API。

### 實測效能與資源佔用

以下數據於本機 **NVIDIA GeForce RTX 5070 Ti Laptop GPU（12 GB VRAM）**、Windows 11、CUDA 環境實測（預設設定：`HY-MT1.5-1.8B` 使用 `bfloat16`、`faster-whisper large-v3-turbo` 使用 `float16` + `vad_filter=True` + `beam_size=5`）：

| 元件 | 磁碟權重 | VRAM 佔用 | 啟動／首句延遲 | 處理速度 |
| --- | --- | --- | --- | --- |
| 翻譯 `tencent/HY-MT1.5-1.8B`（`bfloat16`） | 約 3.6 GB | 約 4.0 GB（權重 + KV cache） | 首句延遲 **1.66 秒**（模型熱身後） | 平均 **1.21 秒／句**（約 **0.82 句／秒**，10 句技術英文串流實測） |
| 語音 `faster-whisper large-v3-turbo`（`float16`） | 約 1.6 GB | 載入 **2.1 GB**、轉錄峰值 **2.3 GB**（延遲載入，平常不佔用） | 冷載入 **3.83 秒** | **19.1× 即時速度**（43 秒英文語音耗時 2.25 秒） |

- 兩者同時常駐合計約 **6.3 GB VRAM**（建議 **8 GB 以上 VRAM** 獨顯）；若顯卡記憶體不足或僅有 CPU，建議改用下方 `TRANSLATOR_BACKEND=openai` 接本機 Ollama（量化版模型）或雲端 API。低階顯卡推薦 `ollama pull ali6parmak/hy-mt1.5:1.8b`（約 1.1 GB，與預設本地模型同一顆，熱機後每句約 0.1 秒），模型名稱含 `hy-mt` 時會自動套用 HY-MT 官方提示格式。各模型的速度與譯文品質比較見 [翻譯模型實測比較](./docs/MODEL_BENCHMARK.md)。

#### 切換翻譯模型或改接 OpenAI / Claude / Gemini API

最簡單的方式是直接點擊桌面版或網頁版右上角的「**設定**」，在視窗中選擇「本機離線模型」、「OpenAI / Ollama 相容 API」、「Anthropic Claude」或「Google Gemini」並輸入 API Key 儲存（立即熱切換，免重啟後端；各平台 API Key 獨立保存互不覆蓋）：

![翻譯引擎與 API 設定](./docs/settings.png)

也可以手動修改 `echosub-api/.env`：

```env
# 1. 本地模型（預設，免申請權限）
TRANSLATOR_BACKEND=local
LOCAL_MODEL_ID=tencent/HY-MT1.5-1.8B
# 也可以換成：tencent/HY-MT1.5-7B、Qwen/Qwen3-4B、google/translategemma-4b-it（需 HF_TOKEN）

# 2. 改接 OpenAI / 本機 Ollama / Gemini（OpenAI 相容端點）
# TRANSLATOR_BACKEND=openai
# OPENAI_BASE_URL=https://api.openai.com/v1
# OPENAI_API_KEY=sk-...
# OPENAI_MODEL=gpt-4o-mini

# 3. 改接 Anthropic Claude API
# TRANSLATOR_BACKEND=anthropic
# ANTHROPIC_BASE_URL=https://api.anthropic.com
# ANTHROPIC_API_KEY=sk-ant-...
# ANTHROPIC_MODEL=claude-haiku-4-5

# 4. 改接 Google Gemini API
# TRANSLATOR_BACKEND=gemini
# GEMINI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
# GEMINI_API_KEY=AIza...
# GEMINI_MODEL=gemini-2.5-flash
```

只用 `openai`、`anthropic` 或 `gemini` 模式的話，不需要安裝 `torch` 與 `transformers`。

### 3. 安裝瀏覽器擴充套件（`echosub-extension`，選用）

如果平常習慣直接在 YouTube、`ok.ru`、Bilibili 等原網站看片，不需要另外開 `echosub-ui`，只要開著 EchoSub 桌面版（或 `echosub-api`）再裝上這個擴充套件即可（純 Manifest V3，免編譯）：

1. 打開 Chrome 網址列輸入 `chrome://extensions/`（Edge 請輸入 `edge://extensions/`）。
2. 開啟右上角（或左側）的「**開發人員模式**」。
3. 點擊「**載入未封裝項目**」，選擇本專案底下的 `echosub-extension` 資料夾。
4. 確認 EchoSub 桌面版或 `echosub-api` 已啟動後（擴充套件會自動尋找後端的埠，不需設定），打開任意影片網頁，點擊右上角 **EchoSub** 圖示 → 按「**開始抓字幕並翻譯**」，雙語字幕就會直接疊在原網站的影片上（可拖曳位置、切換雙語／單語、調整字體大小、匯出 SRT，全螢幕也會保留字幕）。

## 後端 API

| Method | Path | 說明 |
| --- | --- | --- |
| `GET` | `/health` | 檢查服務狀態與目前使用的翻譯／Whisper 模型（`app` 固定為 `echosub`，供用戶端辨識） |
| `GET` | `/components` | 桌面版選用元件（GPU 加速、離線翻譯）的狀態與安裝進度 |
| `POST` / `DELETE` | `/components/{id}/install` | 開始／取消安裝元件（需 `X-EchoSub-Request: 1` 標頭） |
| `DELETE` | `/components/{id}` | 標記移除元件，下次啟動時刪除（需 `X-EchoSub-Request: 1` 標頭） |
| `GET` | `/settings` | 取得目前翻譯引擎設定（遮罩回傳 OpenAI / Claude / Gemini API Key 預覽） |
| `POST` | `/settings` | 寫入使用者資料目錄 `.env`（Windows 預設 `%APPDATA%\EchoSub\.env`）並熱切換翻譯引擎與 Whisper 設定 |
| `GET` | `/settings/model-status` | 目前模型在 oMLX 上的載入狀態：`state` 為 `loaded`、`loading`、`unloaded`、`insufficient`，端點不支援時為 `null` |
| `POST` | `/settings/models` | 向翻譯端點查詢可用模型；端點為 oMLX 時另附各模型的載入狀態（`loaded`、`loading`、`size_bytes`）與記憶體用量（`memory`） |
| `GET` | `/jobs` | 列出 SQLite（Windows 預設 `%APPDATA%\EchoSub\echosub.db`）中所有翻譯歷史紀錄（支援 `q` 搜尋與 `limit`） |
| `GET` | `/jobs/latest` | 取得最新一筆任務摘要 |
| `GET` | `/jobs/by_url` | 依影片網址查找既有任務（供前端／擴充套件重連） |
| `GET` | `/jobs/{job_id}` | 取得單筆任務完整快照（含已翻譯的所有 `cues` 與 `can_resume` 狀態） |
| `GET` | `/jobs/{job_id}/stream` | 訂閱任務 NDJSON 串流，支援 `?from_index=N` 補送斷線後的字幕 |
| `POST` | `/jobs/{job_id}/resume` | **斷點續譯**：從上次中斷、取消或後端重啟時的句數繼續翻譯，不重跑 Whisper 也不重翻已完成句子 |
| `DELETE` | `/jobs/{job_id}` | 取消執行中的任務（保留已翻譯句數與原文段落，供後續 `resume`） |
| `DELETE` | `/jobs/{job_id}/record` | 從 SQLite 永久刪除單筆歷史紀錄（不刪除本機原始影片檔） |
| `POST` | `/youtube/translate_stream` | 傳入 `{ "url": "..." }`，自動抓字幕（無字幕時改跑 Whisper），以 NDJSON 串流回傳進度與雙語字幕（命中既有紀錄時自動重播或續譯） |
| `POST` | `/media/transcribe_path_stream` | 桌面端專用：傳入 `{ "file_path": "..." }`，零上傳直連磁碟執行 Whisper 與雙語翻譯（命中既有紀錄時自動重播或續譯） |
| `GET` | `/media/local` | 桌面端專用：串流本機影音檔（支援 HTTP Range 與 `transcode=1` FFmpeg 相容轉碼） |
| `POST` | `/media/transcribe_stream` | 網頁端上傳本地影片或音檔（欄位 `file`），跑 Whisper 辨識後以 NDJSON 串流回傳雙語字幕 |
| `POST` | `/translate_srt` | 上傳 `.srt` 或 `.vtt`，整份翻完回傳 JSON |
| `POST` | `/translate_srt_stream` | 上傳 `.srt` 或 `.vtt`，以 `text/plain` 逐段串流回傳雙語 SRT |
| `POST` | `/translate_srt_test` | 只翻前 `max_seconds` 秒（預設 10 秒），方便快速測試模型 |
| `GET` / `POST` | `/jobs/{job_id}/summary` | 讀取或使用目前翻譯模型生成 AI 章節大綱與重點筆記（持久化於 SQLite） |
| `GET` / `POST` / `DELETE` | `/queue`、`/queue/playlist`、`/queue/paths`、`/queue/upload` | 批次佇列排程管理（展開 YouTube 播放清單、多檔本機路徑或上傳、互動任務優先） |

翻譯 API 皆支援指定 `source_lang` 與 `target_lang`（預設 `en` → `zh-TW`，並透過 OpenCC 轉為台灣常用繁體詞彙）；翻譯結果、播放進度、詞彙表與設定皆永久保存於本機使用者資料目錄（Windows 預設 `%APPDATA%\EchoSub\` 內的 `echosub.db` 與 `.env`，升級版本不會覆蓋，詳見 [操作手冊](./docs/USER_GUIDE.md) 的備份說明）。

### 斷點續譯（Resume）機制

- **逐句持久化**：取得原始字幕／Whisper 轉錄段落（`source_entries`）後立即寫入 SQLite，後續每翻完一句就即時寫入 `cues`；整份翻譯完成後，逐句資料會整包壓成 JSON 存入 `job_archives` 並刪除逐句列（未完成的任務保留逐句資料以便斷點續譯），歷史紀錄啟動時只載入 metadata 與句數，開啟時才讀取字幕內容。
- **中斷與重啟恢復**：手動呼叫 `DELETE /jobs/{job_id}` 取消任務、發生錯誤或後端意外重啟時，未完成的任務會轉為 `cancelled`／`error` 並標記 `can_resume: true`，已翻好的句子全部保留。
- **兩種續譯方式**：
  1. 明確呼叫 `POST /jobs/{job_id}/resume`，後端直接從 `len(cues)` 繼續翻譯並串流後續事件，不重跑 Whisper。
  2. 直接再次對相同網址呼叫 `POST /youtube/translate_stream` 或對相同本機檔案呼叫 `POST /media/transcribe_path_stream`，後端會自動偵測既有可續譯任務，先補送已完成字幕再接著翻譯剩餘段落。

## 測試與 CI

後端單元與 API 測試位於 `echosub-api/tests/`（涵蓋字幕解析、SQLite 持久化、任務生命週期與斷點續譯 API），並透過 `.github/workflows/ci.yml` 在每次 push / PR 自動執行後端測試與前端型別／建置檢查：

```bash
cd echosub-api
python -m pip install -r requirements-dev.txt
pytest
```
