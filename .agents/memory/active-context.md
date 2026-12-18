# 目前進度

## 2026-12-18：跨平台代理技能（分支 `feat/agent-skills`）

- 新增 `plugins/echosub/`，同時相容 Antigravity（`plugin.json`）、Claude Code（`.claude-plugin/plugin.json`）與 Codex（`skills/echosub-fast`、`skills/echosub-high`），共用純標準庫腳本 `scripts/echosub_run.py`。
- 支援三種翻譯來源：EchoSub 本地模型、EchoSub 雲端 API、或由對話代理直翻（後端新增 `/extract/url`、`/extract/media_path`、`/extract/srt` 鎖定時間軸並嚴格校驗索引）；未安裝 EchoSub 時支援 `.srt`/`.vtt` 與本地影片同名字幕的代理直翻。
- 桌面版打包版啟動寫入 `install.json`，並透過 `extraResources` 隨附 `resources/skills/echosub`，於設定頁新增 `AgentSkillsSyncSection` 與 `electron/skills-sync.cjs` 一鍵安裝／同步更新。
- `scripts/repo-hygiene.mjs` 已納入 `plugins/echosub/` 雙 manifest 版號一致性檢查。

## 2026-12-17：整份重新翻譯（分支 `feat/retranslate-job`）

- `POST /jobs/{job_id}/retranslate`：建立新任務沿用原文，不重跑 Whisper；完成後刪除舊任務（`jobs.replaces_job_id`）。
- 重翻未完成時，`find_latest_by_source`／`find_latest_media_job` 會略過半成品，讓舊版繼續可用。
- 桌面版與網頁版的按鈕與確認對話框都在共用的 `TranscriptSidebar`。
- 網頁版只通過 typecheck／lint，尚未實機操作。
