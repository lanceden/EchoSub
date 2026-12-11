# EchoSub

**貼上 YouTube 連結或拖進本地影片，直接在本機生出可點擊、可搜尋的雙語字幕播放器。**

![EchoSub 介面預覽](./docs/demo.png)

## 跟瀏覽器翻譯外掛、YouTube 自動翻譯差在哪？

平常看國外技術課或演講影片，內建翻譯常常翻得很生硬、沒字幕的影片完全沒輒，也沒辦法回頭搜尋講者剛才提過哪個專有名詞。EchoSub 把整條流程搬到本地跑：

- **獨立 Electron 桌面版（推薦）**：點兩下直接開，背景自動啟動與回收本地後端（免開終端機、免開瀏覽器）；本地影片直連磁碟免上傳、支援全視窗拖放開片、`.mkv` / HEVC 自動 FFmpeg 相容串流、原生另存同目錄 `.srt`，並內建 **SQLite 歷史紀錄清單**。
- **貼上 YouTube 網址就直接跑**：後端自動抓字幕、把零碎片段合併成完整句子再逐句串流翻譯；如果影片根本沒字幕，會自動退回本地 **Whisper（`faster-whisper`）** 辨識語音。
- **本地影片／音檔也能用**：支援 `.mp4`、`.mkv`、`.webm`、`.mov`、`.mp3`、`.wav` 等格式，桌面版直連磁碟零上傳，後端用 Whisper 轉錄並即時串流雙語字幕，檔案完全不上傳到雲端。
- **互動式雙語逐字稿側欄**：邊看邊同步高亮目前這一句，點任何一句直接跳轉時間軸，也能直接搜尋中文或英文關鍵字。
- **播放器自己調到順眼**：字幕框可自由拖拉位置，支援切換「中英雙語／僅中文／僅原文」、字體大小、底色透明度，也能一鍵匯出標準 `.srt` 檔。
- **翻譯模型隨你換**：預設用免申請權限的本地輕量模型 `tencent/HY-MT1.5-1.8B`，也可以改環境變數換成 `google/translategemma-4b-it`、`Qwen/Qwen3-4B`，或直接接本機 Ollama／OpenAI／Gemini API。

## 專案結構

```text
EchoSub/
├── echosub-api/        # FastAPI 後端（YouTube / yt-dlp 字幕與串流、Whisper 辨識、上下文雙語翻譯、SQLite 歷史紀錄）
├── echosub-desktop/    # Electron + Vite 桌面版（點兩下啟動、自動管理後端、本地大檔零上傳、歷史紀錄抽屜）
├── echosub-ui/         # Next.js 16 網頁版播放器與互動式逐字稿介面
├── echosub-extension/  # Chrome / Edge 擴充套件（免建置，直接疊雙語字幕在原網站影片上）
└── docs/               # 介面預覽圖
```

## 快速開始

### 桌面版（`echosub-desktop`，推薦）

先安裝後端 Python 依賴與桌面端依賴（需要 Node.js 20+、pnpm、Python 3.11+；Whisper 辨識與 `.mkv` 相容串流需系統有 `ffmpeg`）：

```bash
cd echosub-api
python -m pip install -r requirements.txt
cp .env.example .env

cd ../echosub-desktop
pnpm install
```

在專案根目錄執行：

```bash
# 開發模式（熱重載）
pnpm desktop:dev

# 打包 Windows 執行檔（產出 echosub-desktop/release/win-unpacked/EchoSub.exe）
pnpm desktop:pack
```

打包後可執行以下指令在 Windows 桌面建立捷徑，之後**點兩下桌面圖示即可直接啟動**（自動在背景拉起並回收 `echosub-api`，無需手動開終端機）：

```powershell
pwsh -ExecutionPolicy Bypass -File echosub-desktop/scripts/create-shortcut.ps1
```

### 網頁版（`echosub-ui` + `echosub-api`）

只想先看介面效果的話，單獨啟動前端就會自動載入內建的互動範例（Demo 模式），不用先裝 Python 環境。

要同時啟動前後端，先安裝兩邊的依賴，再從專案根目錄執行 `pnpm all`：

```bash
cd echosub-ui
pnpm install
cd ../echosub-api
python -m pip install -r requirements.txt
cd ..
pnpm all
```

需要 Python 3.11+（如果要用 Whisper 辨識音訊，系統需有 `ffmpeg`）。按 `Ctrl+C` 可一起停止前後端。若要建立後端環境設定，將 `echosub-api/.env.example` 複製為 `echosub-api/.env`。

也可以從專案根目錄分別啟動單一服務：

```bash
pnpm frontend
pnpm backend
```

### 1. 啟動前端（`echosub-ui`）

需要 Node.js 20+ 與 pnpm（或 npm）。

```bash
cd echosub-ui
pnpm install
pnpm dev
```

打開 `http://localhost:3000` 就能開始用。若後端不是跑在 `http://localhost:8000`，在 `echosub-ui/.env.local` 設定 `NEXT_PUBLIC_API_URL` 即可。

### 2. 啟動後端（`echosub-api`）

需要 Python 3.11+（如果要用 Whisper 辨識音訊，系統需有 `ffmpeg`）。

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

#### 切換翻譯模型或改接 API

修改 `echosub-api/.env` 即可：

```env
# 1. 本地模型（預設，免申請權限）
TRANSLATOR_BACKEND=local
LOCAL_MODEL_ID=tencent/HY-MT1.5-1.8B
# 也可以換成：tencent/HY-MT1.5-7B、Qwen/Qwen3-4B、google/translategemma-4b-it（需 HF_TOKEN）

# 2. 改接本機 Ollama（不想在 FastAPI 裡佔 VRAM 時推薦）
# TRANSLATOR_BACKEND=openai
# OPENAI_BASE_URL=http://localhost:11434/v1
# OPENAI_API_KEY=ollama
# OPENAI_MODEL=qwen3:8b
```

只用 `openai` 模式的話，不需要安裝 `torch` 與 `transformers`。

### 3. 安裝瀏覽器擴充套件（`echosub-extension`，選用）

如果平常習慣直接在 YouTube、`ok.ru`、Bilibili 等原網站看片，不需要另外開 `echosub-ui`，只要開著 `echosub-api` 再裝上這個擴充套件即可（純 Manifest V3，免編譯）：

1. 打開 Chrome 網址列輸入 `chrome://extensions/`（Edge 請輸入 `edge://extensions/`）。
2. 開啟右上角（或左側）的「**開發人員模式**」。
3. 點擊「**載入未封裝項目**」，選擇本專案底下的 `echosub-extension` 資料夾。
4. 確認本機 `echosub-api` 已啟動後，打開任意影片網頁，點擊右上角 **EchoSub** 圖示 → 按「**開始抓字幕並翻譯**」，雙語字幕就會直接疊在原網站的影片上（可拖曳位置、切換雙語／單語、調整字體大小、匯出 SRT，全螢幕也會保留字幕）。

## 後端 API

| Method | Path | 說明 |
| --- | --- | --- |
| `GET` | `/health` | 檢查服務狀態與目前使用的翻譯／Whisper 模型 |
| `GET` | `/jobs` | 列出 SQLite（`echosub-api/echosub.db`）中所有翻譯歷史紀錄（支援 `q` 搜尋） |
| `DELETE` | `/jobs/{job_id}/record` | 從 SQLite 刪除單筆歷史紀錄（不刪除本機原始影片檔） |
| `POST` | `/youtube/translate_stream` | 傳入 `{ "url": "..." }`，自動抓字幕（無字幕時改跑 Whisper），以 NDJSON 串流回傳進度與雙語字幕 |
| `POST` | `/media/transcribe_path_stream` | 桌面端專用：傳入 `{ "file_path": "..." }`，零上傳直連磁碟執行 Whisper 與雙語翻譯（自動命中既有 SQLite 紀錄） |
| `GET` | `/media/local` | 桌面端專用：串流本機影音檔（支援 HTTP Range 與 `transcode=1` FFmpeg 相容轉碼） |
| `POST` | `/media/transcribe_stream` | 網頁端上傳本地影片或音檔（欄位 `file`），跑 Whisper 辨識後以 NDJSON 串流回傳雙語字幕 |
| `POST` | `/translate_srt` | 上傳 `.srt` 或 `.vtt`，整份翻完回傳 JSON |
| `POST` | `/translate_srt_stream` | 上傳 `.srt` 或 `.vtt`，以 `text/plain` 逐段串流回傳雙語 SRT |
| `POST` | `/translate_srt_test` | 只翻前 `max_seconds` 秒（預設 10 秒），方便快速測試模型 |

翻譯 API 皆支援指定 `source_lang` 與 `target_lang`（預設 `en` → `zh-TW`，並透過 OpenCC 轉為台灣常用繁體詞彙）；翻譯結果與影片名稱／路徑會逐句永久保存於本機 SQLite（`echosub-api/echosub.db`）。
