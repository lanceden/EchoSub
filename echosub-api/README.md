# echosub-api

EchoSub 的 FastAPI 後端，提供三條字幕處理路線：YouTube 自動抓字幕（無字幕時自動 fallback 本地 Whisper）、本地影音檔 Whisper 轉錄，以及 `.srt` / `.vtt` 檔案翻譯。

## 啟動方式

```bash
pip install -r requirements.txt
cp .env.example .env
uvicorn main:app --reload --port 8000
```

## 環境變數

參考 `.env.example`：

- `TRANSLATOR_BACKEND`：`local`（預設）或 `openai`
- `LOCAL_MODEL_ID`：本地 Hugging Face 模型 ID，預設 `tencent/HY-MT1.5-1.8B`
- `OPENAI_BASE_URL` / `OPENAI_API_KEY` / `OPENAI_MODEL`：`openai` 模式使用的端點與模型（支援 Ollama / LM Studio / OpenAI / Gemini）
- `WHISPER_MODEL_ID`：`faster-whisper` 模型名稱，預設 `large-v3-turbo`（首次用到才載入）
- `SOURCE_LANG` / `TARGET_LANG`：預設來源與目標語言（預設 `en` → `zh-TW`）
- `CORS_ORIGINS`：允許存取的前端網域，逗號分隔（預設 `http://localhost:3000,http://localhost:3001`）

## API 端點

- `GET /health`：回傳服務狀態、翻譯後端、翻譯模型與 Whisper 模型。
- `POST /youtube/translate_stream`：JSON body `{ "url": "https://youtu.be/...", "fallback_whisper": true }`，以 `application/x-ndjson` 串流回傳 `status`、`cue`、`done`、`error` 事件。
- `POST /media/transcribe_stream`：以 `multipart/form-data` 上傳影音檔（欄位 `file`），先跑 `faster-whisper` 再串流翻譯，回傳格式同上。
- `POST /translate_srt` / `POST /translate_srt_stream` / `POST /translate_srt_test`：上傳 `.srt` 或 `.vtt`（欄位 `file`），支援 `?source_lang=en&target_lang=zh-TW`。
