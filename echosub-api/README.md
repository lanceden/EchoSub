# echosub-api

EchoSub 的 FastAPI 後端，提供三條字幕處理路線：YouTube 自動抓字幕（無字幕時自動 fallback 本地 Whisper）、本地影音檔 Whisper 轉錄，以及 `.srt` / `.vtt` 檔案翻譯。

## 啟動方式

```bash
pip install -r requirements.txt
cp .env.example .env
uvicorn main:app --reload --port 8000
```

不需要本機離線翻譯模型時，可改裝 `requirements-core.txt`（不含 `torch`／`transformers`）。

### 依賴檔案

- `requirements-core.txt`：核心依賴。
- `requirements.txt`：核心依賴加上本機離線翻譯模型。
- `requirements-desktop.txt`：核心依賴加上桌面版需隨附的 VC++ 執行階段。
- `requirements-desktop.lock`：桌面版內建 Python 使用的鎖定版本（含雜湊）。
- `components/*.txt`、`components/*.lock`：使用者可在設定頁安裝的選用元件（Whisper GPU 加速、離線翻譯），不含核心已有的套件。

變更任何 `.txt` 後，需安裝 [uv](https://docs.astral.sh/uv/) 並在專案根目錄重新產生鎖定檔：

```bash
pnpm lock:python             # 加上 --upgrade 可更新所有套件
```

YouTube 抓取失效時，通常需要更新 `yt-dlp`。更新元件的主要套件後，請同步修改 `services/components.py` 中顯示給使用者的大小。元件的鎖定檔內容改變時，已安裝的使用者會看到「重新安裝」。

## 環境變數

參考 `.env.example`：

- `TRANSLATOR_BACKEND`：`local`（預設）或 `openai`
- `LOCAL_MODEL_ID`：本地 Hugging Face 模型 ID，預設 `tencent/HY-MT1.5-1.8B`
- `OPENAI_BASE_URL` / `OPENAI_API_KEY` / `OPENAI_MODEL`：`openai` 模式使用的端點與模型（支援 Ollama / LM Studio / OpenAI / Gemini）
- `OPENAI_DISABLE_THINKING`：預設 `false`。設為 `true` 時讓 Qwen3 等推理模型略過思考過程：Base URL 為 Ollama（埠 `11434` 或網址含 `ollama`）時送 `reasoning_effort: "none"`，其他端點（vLLM / oMLX / llama.cpp）送 `chat_template_kwargs.enable_thinking=false`。`OPENAI_MODEL` 名稱含 `hy-mt` 時會自動改用 HY-MT 官方單句提示格式
- `WHISPER_MODEL_ID`：`faster-whisper` 模型名稱，預設 `large-v3-turbo`（首次用到才載入）
- `WHISPER_UNLOAD_AFTER_USE`：轉錄完成後卸載模型以釋放 VRAM，預設 `true`；連續轉錄多個檔案想省去重新載入時間可設為 `false`
- `SOURCE_LANG` / `TARGET_LANG`：預設來源與目標語言（預設 `en` → `zh-TW`）
- `CORS_ORIGINS`：允許存取的前端網域，逗號分隔（預設 `http://localhost:3000,http://localhost:3001`）

## 紀錄檔

啟動後 log 除了輸出到終端機，也會寫入使用者資料目錄（`ECHOSUB_DATA_DIR`，Windows 預設 `%APPDATA%\EchoSub`）的 `backend.log`，單檔上限 2 MB、保留 3 份輪替檔。執行 pytest 時不會寫入。

## API 端點

- `GET /health`：回傳識別欄位 `app`（固定為 `"echosub"`，桌面版與擴充套件用來確認埠上的服務是 EchoSub）、服務狀態、翻譯後端、翻譯模型與 Whisper 模型。
- `GET /settings/model-status`：回傳目前設定的模型（`model`）與其在 oMLX 上的載入狀態（`state`：`loaded`、`loading`、`unloaded`、`insufficient`）；其他端點或查詢失敗時 `state` 為 `null`。只讀取狀態，不會觸發載入。
- `POST /settings/models`：向翻譯端點查詢可用模型清單。端點為 oMLX 時另查 `/v1/models/status`，各模型附上 `loaded`、`loading`、`size_bytes`，並以 `memory`（`used_bytes`、`limit_bytes`）回傳記憶體用量；其他端點不含前三個欄位，`memory` 為 `null`。
- `GET /components`、`POST /components/{id}/install`、`DELETE /components/{id}/install`、`DELETE /components/{id}`：選用元件的狀態、安裝、取消與移除，僅桌面版內建的 Python 可用；會變更狀態的請求需帶 `X-EchoSub-Request: 1` 標頭。元件存放於 `%LOCALAPPDATA%\EchoSub\components`（有設定 `ECHOSUB_DATA_DIR` 時則在該目錄下）。
- `GET /jobs` / `GET /jobs/latest` / `GET /jobs/by_url` / `GET /jobs/{job_id}`：查詢 SQLite 翻譯歷史紀錄與單筆任務快照（含 `can_resume` 與已翻譯 `cues`）。
- `GET /jobs/{job_id}/stream?from_index=0`：訂閱任務 NDJSON 串流，支援從指定句數補送。
- `POST /jobs/{job_id}/resume`：從中斷、取消或重啟時的句數斷點續譯，不重跑 Whisper 與已完成句子。
- `POST /jobs/{job_id}/retranslate`：用目前的翻譯引擎與詞彙表整份重翻已完成的任務（沿用原文，不重跑 Whisper），以 NDJSON 串流回傳；建立新任務，完成後刪除舊任務。任務未完成、缺少原文或已在重翻時回 `409`。
- `DELETE /jobs/{job_id}` / `DELETE /jobs/{job_id}/record`：取消執行中任務（保留進度供續譯）或從 SQLite 永久刪除紀錄。
- `POST /youtube/translate_stream`：JSON body `{ "url": "https://youtu.be/...", "fallback_whisper": true }`，以 `application/x-ndjson` 串流回傳 `status`、`cue`、`done`、`error` 事件（命中既有紀錄時自動重播或續譯）。Whisper 辨識階段的 `status` 事件另帶 `progress`（0–100，依已辨識的音訊位置計算），訊息內也會附上目前位置／總長。
- `POST /media/transcribe_path_stream` / `GET /media/local`：桌面端零上傳直連磁碟轉錄與影音串流（支援 `transcode=1` FFmpeg 轉碼）。
- `POST /media/transcribe_stream`：以 `multipart/form-data` 上傳影音檔（欄位 `file`），先跑 `faster-whisper` 再串流翻譯，回傳格式同上。
- `POST /translate_srt` / `POST /translate_srt_stream` / `POST /translate_srt_test`：上傳 `.srt` 或 `.vtt`（欄位 `file`），支援 `?source_lang=en&target_lang=zh-TW`。
- `POST /extract/url`、`POST /extract/media_path`、`POST /extract/srt`：僅擷取或轉錄原文與時間軸（不呼叫翻譯器），回傳 `{ title, source_lang, is_asr, count, entries }`，供代理技能直翻路線使用。

## 測試

```bash
pip install -r requirements-dev.txt
pytest
```
