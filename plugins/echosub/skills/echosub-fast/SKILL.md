---
name: echosub-fast
description: >-
  快速產生 YouTube、線上影片、本地影音或 SRT/VTT 的雙語字幕檔（SRT）。
  當使用者說「翻譯字幕」「做雙語字幕」「翻譯這支影片」且未指定高品質模式時優先使用。
  支援 EchoSub 本地模型、雲端 API，或由目前對話代理直接翻譯。
---

# EchoSub 快速雙語字幕（`echosub-fast`）

以快速模式產出雙語 SRT（中上原下），不需使用者手動開啟 EchoSub 視窗。完成後可在回覆中提一句：若希望自動整理專有名詞術語表與校正人名，可改用 `echosub-high`。

共用腳本位置：`../../scripts/echosub_run.py`（相對於本檔）。

## 1. 決定翻譯來源

依使用者需求選擇路線：

- **使用者沒指定來源**：先用 `locate` 檢查本機 EchoSub。若 EchoSub 可用且已設定翻譯引擎（本地模型或雲端 API），走 **路線 A（後端翻譯）**；若後端尚未設定翻譯引擎，詢問使用者要開啟 EchoSub 設定，或改由目前代理直翻（**路線 B**）。
- **使用者明說「用本地模型翻」「用 API 翻」**：走 **路線 A**。
- **使用者明說「你直接翻」「用代理翻」**：走 **路線 B**。

## 2. 定位 EchoSub 與執行腳本

先執行定位檢查（若系統已有 `python` 可直接執行；否則先讀 `%APPDATA%\EchoSub\install.json` 內的 `pythonPath`）：

```powershell
python <script_path> locate
```

- 若回傳 `found: false`：
  - **輸入為網址或沒有同名字幕檔的本地影音**：回報找不到 EchoSub，附下載連結 `https://github.com/lanceden/EchoSub/releases` 並詢問使用者是否要提供 EchoSub 資料夾路徑（提供後以 `locate --save-path "<資料夾>"` 記住）。
  - **輸入為 `.srt`／`.vtt` 或本地影片旁已有同名 `.srt`／`.vtt`**：可改走 **無 EchoSub 代理直翻**（`extract --allow-no-echosub`），並以中性語氣告知使用者：此模式未經過 EchoSub 的字幕整理與術語表管線，翻譯品質與風格將直接取決於目前對話代理的表現。

## 3. 路線 A：EchoSub 後端翻譯（本地模型／雲端 API）

使用定位到的 EchoSub 內建 Python 執行（長時間任務請在背景執行並定期回報 `[進度]` 行）：

```powershell
"<pythonPath>" "<script_path>" run --input "<網址或檔案路徑>" --quality fast
```

常用選用參數：`--source-lang <代碼>`、`--target-lang <代碼>`、`--out "<輸出路徑>"`。

- 若回傳錯誤（例如翻譯引擎未設定、金鑰錯誤、Ollama 未啟動、Whisper 元件尚未下載），原樣轉述原因與下一步；**絕不讀取 `.env` 或印出 API Key，也絕不代為下載大型模型**。
- 若任務中斷，告知已翻譯句數，並說明重跑同一輸入可從斷點續譯。

## 4. 路線 B：由目前代理直接翻譯（鎖定時間軸）

1. **提取原文並鎖定時間軸**（腳本會把時間戳鎖在 `timeline.json`，只輸出 `index` 與 `text` 批次檔）：
   ```powershell
   "<pythonPath>" "<script_path>" extract --input "<網址或檔案路徑>" --work-dir "<暫存資料夾>" --batch-size 50 --allow-no-echosub
   ```
2. **分批翻譯**：
   - 依序讀取 `<暫存資料夾>/batches/batch_*.json`，將每條 `text` 翻譯成自然流暢的繁體中文（台灣用語，除非使用者指定其他目標語言）。
   - 將每批結果寫成對應 JSON（例如 `<暫存資料夾>/translated/batch_001.json`），格式為 `[{"index": 1, "zh": "譯文"}, ...]`。
   - **嚴格規則**：不可修改時間戳、不可合併或拆分條目、不可跳號、不可讓相同短句直接共用不合語境的譯文。
3. **驗證並合回雙語 SRT**：
   ```powershell
   "<pythonPath>" "<script_path>" merge --timeline "<暫存資料夾>/timeline.json" --translations "<暫存資料夾>/translated" --out "<輸出路徑>"
   ```
   - 若腳本回報缺漏或索引不符，僅補翻缺失的 `index` 後重新 `merge`，直到驗證通過。

## 5. 回報結果

回報輸出檔路徑、總句數、耗時、使用的翻譯來源與模式（`fast`）。若腳本尾端附有技能更新提示，一併轉達給使用者。
