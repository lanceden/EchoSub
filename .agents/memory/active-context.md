# 目前進度

## 2026-12-17：整份重新翻譯（分支 `feat/retranslate-job`）

- `POST /jobs/{job_id}/retranslate`：建立新任務沿用原文，不重跑 Whisper；完成後刪除舊任務（`jobs.replaces_job_id`）。
- 重翻未完成時，`find_latest_by_source`／`find_latest_media_job` 會略過半成品，讓舊版繼續可用。
- 桌面版與網頁版的按鈕與確認對話框都在共用的 `TranscriptSidebar`。
- 網頁版只通過 typecheck／lint，尚未實機操作。
