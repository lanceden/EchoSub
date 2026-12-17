# 整份重新翻譯 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans（本 session 直接執行）。

**Goal:** 已完成的任務可用目前模型整份重翻，翻完才取代舊版。

**Architecture:** 新端點建立一筆新任務（複製原文與媒體資訊），以 `replaces_job_id` 記錄取代關係；新任務完成時由 `JobManager` 刪除舊任務。兩個前端沿用既有的 NDJSON 串流讀取。

**Spec:** `docs/superpowers/specs/2026-12-17-retranslate-job-design.md`

## Global Constraints

- 繁體中文（台灣用語）；不重跑 Whisper；測試用假翻譯器、不碰網路與模型。
- 事件格式不變（擴充套件不用改）。

## Review Focus

- 停止後重送同一網址：應回舊版，不是續跑半成品。
- 重啟後續譯完成：仍要取代舊版。
- 完成寫入後、刪舊版前當掉：下次啟動補刪。
- 舊任務已封存（`job_archives`）：原文仍要讀得到。
- 重翻中按兩次：第二次 409。

### Task 1: 後端

**Files:** `echosub-api/services/db.py`、`services/jobs.py`、`routes/translate.py`；Test `tests/test_retranslate_job.py`

**Interfaces:**
- `TranslationJob.replaces_job_id: str | None`（SQLite `jobs.replaces_job_id`）
- `JobManager.create_job(..., fields: dict | None = None)`：寫入前套用的屬性
- `POST /jobs/{job_id}/retranslate` → NDJSON；404 找不到；409 非 done、沒有原文、或重翻進行中

- [ ] 寫失敗測試：完成後舊任務 404 且 cues 全換新；停止後舊任務保留、`find_latest_by_source` 回舊任務；重啟＋`/resume` 後舊任務刪除；409／404
- [ ] 實作到通過（`pytest`）
- [ ] Commit

### Task 2: 前端

**Files:** `packages/echosub-shared/src/components/TranscriptSidebar.tsx`、`echosub-desktop/src/App.tsx`、`echosub-ui/src/app/page.tsx`

**Interfaces:** `TranscriptSidebar` 新增 `onRetranslateAll?: () => void`（有傳才顯示「重新翻譯」）。兩版僅在目前任務 done、後端在線、未處理中時傳入；先 `window.confirm`，再串流讀取新端點。

- [ ] 實作；`pnpm verify:desktop`、`pnpm verify:ui`
- [ ] Commit

### Task 3: 文件與驗證

- [ ] `README.md`、`echosub-api/README.md`、`docs/USER_GUIDE.md`
- [ ] `pnpm verify`；實機以隔離資料目錄操作一次
- [ ] Commit
