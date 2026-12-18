---
name: echosub-high
description: >-
  以高品質模式產生 YouTube、線上影片、本地影音或 SRT/VTT 的雙語字幕檔（SRT）。
  會自動整理專有名詞術語表、語音辨識來源先校正人名，並批次翻譯維持前後文一致。
  當使用者明確要求「高品質翻譯」「精翻」「準一點」「校正人名」時使用。
---

# EchoSub 高品質雙語字幕（`echosub-high`）

以高品質模式產出雙語 SRT（中上原下），適合技術演講、訪談、電影或專有名詞較多的影片。

共用腳本位置：`../../scripts/echosub_run.py`（相對於本檔）。

## 1. 決定翻譯來源

- **使用者沒指定來源**：先用 `locate` 檢查本機 EchoSub。若 EchoSub 可用且已設定翻譯引擎（本地模型或雲端 API），走 **路線 A（後端翻譯）**；若後端尚未設定翻譯引擎，詢問使用者要開啟 EchoSub 設定，或改由目前代理直翻（**路線 B**）。
- **使用者明說「用本地模型翻」「用 API 翻」**：走 **路線 A**。
- **使用者明說「你直接翻」「用代理翻」**：走 **路線 B**。

## 2. 定位 EchoSub

```powershell
python <script_path> locate
```

- 找不到 EchoSub 時：
  - 網址或無同名字幕的本地影音 → 回報找不到 EchoSub 與下載連結 `https://github.com/lanceden/EchoSub/releases`，或以 `locate --save-path "<資料夾>"` 記住使用者提供的路徑。
  - `.srt`／`.vtt` 或本地影片旁已有同名 `.srt`／`.vtt` → 可改走無 EchoSub 代理直翻（`extract --allow-no-echosub`），並以中性語氣告知：此模式未經過 EchoSub 的字幕整理與術語表管線，翻譯品質與風格將直接取決於目前對話代理的表現。

## 3. 路線 A：EchoSub 後端高品質翻譯

```powershell
"<pythonPath>" "<script_path>" run --input "<網址或檔案路徑>" --quality high
```

常用選用參數：`--source-lang <代碼>`、`--target-lang <代碼>`、`--out "<輸出路徑>"`。

- 若目前設定的後端翻譯引擎不支援高品質批次模式，腳本會主動提示將自動退回快速模式，照實轉達使用者。
- **絕不讀取 `.env` 或外流 API Key，絕不代為下載大型模型**。

## 4. 路線 B：由目前代理高品質直翻（術語表＋人名校正＋鎖定時間軸）

1. **提取原文並鎖定時間軸**：
   ```powershell
   "<pythonPath>" "<script_path>" extract --input "<網址或檔案路徑>" --work-dir "<暫存資料夾>" --batch-size 50 --allow-no-echosub
   ```
2. **先建術語表與（ASR 來源時）校正人名**：
   - 通覽各批原文，整理一份一致的專有名詞／人名對照表。
   - 若 `extract` 回傳 `is_asr: true`，先辨識明顯聽錯的人名或專有名詞，在翻譯時還原成一致譯法（**不修改原始條目數量與編號**）。
3. **帶術語表分批翻譯**：
   - 依序翻譯 `<暫存資料夾>/batches/batch_*.json` 為自然流暢的繁體中文（台灣用語，除非使用者指定其他目標語言），輸出至 `<暫存資料夾>/translated/batch_*.json`，格式為 `[{"index": 1, "zh": "譯文"}, ...]`。
   - **嚴格規則**：不可修改時間戳、不可合併或拆分條目、不可跳號、不可讓相同短句共用不合語境的譯文。
4. **驗證並合回雙語 SRT**：
   ```powershell
   "<pythonPath>" "<script_path>" merge --timeline "<暫存資料夾>/timeline.json" --translations "<暫存資料夾>/translated" --out "<輸出路徑>"
   ```
   - 若腳本回報缺漏或索引不符，僅補翻缺失的 `index` 後重新 `merge`。

## 5. 回報結果

回報輸出檔路徑、總句數、耗時、使用的翻譯來源與模式（`high`）。若腳本尾端附有技能更新提示，一併轉達給使用者。
