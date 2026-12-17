---
name: verify-echosub
description: 啟動隔離的 EchoSub 桌面版（Electron），像使用者一樣操作並截圖取證。修改 echosub-desktop、packages/echosub-shared 或 echosub-api 後，要在真實 App 上證明功能可用（字幕翻譯、逐字稿、歷史紀錄、本地影音）時使用。
---

# 驗證 EchoSub 桌面版

主要介面是 `echosub-desktop`（Electron，它會自己啟動 `echosub-api`）。網頁版 `echosub-ui` 與 `echosub-extension` **不在本 skill 範圍**，通過這裡不代表它們沒壞。

所有指令在 repo 根目錄執行，PowerShell 與 Bash 皆可。下文 `$v` 代表：

```powershell
$v = ".claude/skills/verify-echosub/verify.mjs"
```

Bash 改用 `v=.claude/skills/verify-echosub/verify.mjs`。

## Launch

```powershell
node $v up
```

- 先 `build:renderer`，再啟動假的 OpenAI 相容翻譯端點與 Electron。輸出 `ready <run id>` 與 evidence 路徑代表可以操作。
- `--no-build`：renderer 沒改時略過建置。`--llm-delay 3000`：每句翻譯延遲（毫秒），用來觀察串流中的畫面或按「停止任務」。
- 後端跑的是啟動當下 `echosub-api/` 的**副本**，改了後端要 `down` 再 `up`。
- 一次只能有一個驗證實例。它與使用者正在用的 EchoSub 完全分開（獨立埠、資料目錄、profile），不必也不可以關掉使用者的。唯一的交集是靜態伺服器固定先搶 41735 埠：驗證實例在跑時使用者才開 EchoSub，那次啟動會換到隨機埠，讀不到原本的 localStorage（上次任務、側欄狀態）。用完就 `down`。
- Python 依序找 `VERIFY_PYTHON`、`echosub-desktop/python-runtime`、`electron/runtime.json`、`python`，取第一個能 import 後端依賴的。
- 結束：`node $v down`。

## Doctor

畫面或行為怪怪的時候先跑這個，五項都 `ok` 才值得繼續操作：

```powershell
node $v doctor
```

## Drive

| 指令 | 用途 |
| --- | --- |
| `node $v click "<文字／aria-label／title／placeholder>"` | 真實滑鼠點擊。完全相符優先；符合多個、disabled 或被蓋住會報錯；多個相同按鈕加 `--nth N` |
| `node $v fill "<同上>" "<內容>"` | 點該欄位、全選、輸入 |
| `node $v type "<內容>"` | 輸入到目前聚焦的欄位（沒有名稱的欄位：先用 `eval` 聚焦並 `select()`） |
| `node $v key <k\|ArrowRight\|Escape...>` | 快捷鍵 |
| `node $v drop <檔.srt>` | 把字幕檔拖進視窗 |
| `node $v media` | 產生 10 秒靜音 `clip.wav` + `clip.srt`，印出路徑 |
| `node $v open <影音檔>` | 等同在檔案總管用 EchoSub 開啟（需同名 `.srt`） |
| `node $v wait "<畫面文字>" [秒]` | 等畫面出現文字（不含輸入框內的值） |
| `node $v shot <名稱>` | 截圖到 evidence |
| `node $v api <路徑> [名稱]` | GET 隔離後端；給名稱就另存 JSON。路徑不要以 `/` 開頭（Git Bash 會改寫） |
| `node $v text` / `eval "<js>"` | 讀畫面文字／查 DOM。`eval` 只拿來觀察與聚焦，不要用它呼叫內部函式代替使用者操作 |

功能清單與每項的操作步驟在 [features/](features/README.md)。

安全限制（helper 會擋）：影音檔沒有同名 `.srt`、或把影音檔拖進視窗，都會啟動 Whisper。`up` 另設 `HF_HUB_OFFLINE=1`，任何誤觸都只會失敗，不會下載模型。

## Evidence

位置：`.verify-runs/<run id>/evidence/`（自帶 `.gitignore`，`down` 後保留）。含截圖、API JSON、`actions.log`、`fake-llm.log`（實際送出的 prompt）、`backend.log`、`electron.log`。

證明標準：

- 走使用者路徑（點擊、拖放、開檔），不要用 `/translate_srt_test` 之類的測試端點，也不要直接 `POST` API 代替 UI。
- 操作前後各截一張，截完用 Read 打開看，確認畫面真的是你宣稱的狀態。
- 有副作用就另外查：`api jobs?limit=5` 取本次的 `job_id`，再 `api jobs/<job_id> <名稱>` 確認 `status` 與 `cues`。
- 假翻譯端點回傳 `【假譯】<原文>`，只能證明管線接通，**不能**證明翻譯品質、高品質批次模式或任何真實供應商可用。

## Cleanup

```powershell
node $v down
```

只終止本次記錄且命令列含本次 run 目錄的 PID，刪掉資料目錄、profile 與後端副本，保留 evidence。`up` 失敗也要跑 `down`。絕對不要用程序名稱殺 `electron.exe` 或 `python.exe`。

## 做不到的事

- 原生對話框（選擇檔案、儲存 SRT／ASS／筆記）CDP 驅動不了。用 `drop` 或 `open` 代替開檔；儲存功能需要人工確認，或改用桌面自動化工具。
- 打包版行為（內建 Python）不在此驗證，用 `pnpm desktop:pack` 加 `pnpm desktop:smoke`。
