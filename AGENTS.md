# AGENTS.md

給 AI 程式助手（Antigravity、Codex、Claude Code、Cursor 等）的專案工作指南。使用者面向的說明請看 [README.md](./README.md) 與 [docs/USER_GUIDE.md](./docs/USER_GUIDE.md)。

## 專案概觀

EchoSub 是本機執行的雙語字幕工具：輸入 YouTube 網址或本地影音檔，後端抓字幕（或用 Whisper 轉錄）並逐句串流翻譯，前端提供可點擊、可搜尋的雙語逐字稿播放器。

這是一個 **pnpm workspace monorepo**（結構與 `ai-audit-intelligence`、`memorySeatManagement-mono-repo` 一致）：前端子專案共用根目錄唯一的 `pnpm-lock.yaml`，Python 後端與免建置的擴充套件不在 workspace 內。設計規格見 [docs/superpowers/specs/2026-12-12-pnpm-monorepo-design.md](./docs/superpowers/specs/2026-12-12-pnpm-monorepo-design.md)。

| 目錄 | 技術 | 說明 |
| --- | --- | --- |
| `echosub-api/` | Python 3.11+、FastAPI、pydantic-settings、SQLite、faster-whisper、transformers | 後端（**不在** pnpm workspace）：字幕抓取、Whisper 轉錄、翻譯、任務與斷點續譯 |
| `packages/echosub-shared/` | TypeScript、React 19 | workspace 成員（`@echosub/shared`）。共用字幕解析與前端元件（不需預先建置） |
| `echosub-desktop/` | Electron 35 + Vite 7 + React 19 + Tailwind 4 | workspace 成員。桌面版（主力產品），自動在背景啟動／回收 `echosub-api` |
| `echosub-ui/` | Next.js 16 + React 19 + Tailwind 4 | workspace 成員。網頁版播放器（無後端時有 Demo 模式） |
| `echosub-extension/` | Chrome / Edge Manifest V3，純 JS | 免建置的瀏覽器擴充套件（**不在** pnpm workspace），自動尋找本機後端（`41736`–`41740`、`8000`） |
| `plugins/echosub/` | Markdown + Python 標準庫 | 免建置的跨平台代理技能包（**不在** pnpm workspace），提供 `echosub-fast` / `echosub-high`，同時相容 Antigravity、Claude Code 與 Codex |
| `scripts/` | Node | `all.mjs`（`pnpm all` 同時啟動前後端）、`build-python-runtime.mjs`（組裝內建 Python）、`lock-python.mjs`（產生 Python 鎖定檔）、`smoke-desktop.mjs`（打包驗證）、`repo-hygiene.mjs`、`verify-api.mjs` |
| `docs/` | Markdown / 圖片 | 操作手冊、截圖與設計規格（`docs/superpowers/specs/`） |

## 常用指令

套件管理一律使用 **pnpm 11**（根目錄 `package.json` 的 `packageManager` 釘版；pnpm 11 需要 **Node 22+**，CI 亦同）。`allowBuilds` / `overrides` 只能寫在根目錄 `pnpm-workspace.yaml`。開發環境為 Windows + PowerShell。

```powershell
# 前端依賴：只在根目錄安裝一次（不要在子專案內 pnpm install，也不要產生子專案 lockfile）
pnpm install

# 後端
cd echosub-api
python -m pip install -r requirements.txt      # 完整依賴（含 torch / whisper）
python -m pip install -r requirements-dev.txt  # 只跑測試用的輕量依賴
python -m uvicorn main:app --reload --port 8000
pytest                                         # 測試在 tests/，pytest.ini 已設 pythonpath

# 根目錄（子專案指令用 pnpm --filter <name> <script>）
pnpm all | pnpm frontend | pnpm backend
pnpm desktop:dev | pnpm desktop:pack           # pack 產出 echosub-desktop/release/win-unpacked/EchoSub.exe
pnpm desktop:smoke                            # 驗證打包版在沒有系統 Python 時能啟動
pnpm ui:dev
pnpm verify                                    # hygiene + shared + desktop + ui + api 全部檢查
```

## 修改後的驗證（對齊 CI `.github/workflows/ci.yml`）

依變更範圍在根目錄執行對應檢查，全部通過才算完成（不確定就跑 `pnpm verify`）：

- 動到 `echosub-api/` → `pnpm verify:api`（即 `pytest`）
- 動到 `packages/echosub-shared/` → `pnpm verify`（需同時檢查桌面版與網頁版相容性）
- 動到 `echosub-desktop/` → `pnpm verify:desktop`（typecheck + `build:renderer`）
- 動到 `echosub-ui/` → `pnpm verify:ui`（typecheck + lint）
- 動到 `package.json`、`pnpm-workspace.yaml`、版本號或新增檔案 → `pnpm verify:hygiene`（禁止子專案 lockfile / `package-lock.json`、檢查桌面版與擴充套件版本一致）
- 動到桌面版依賴或打包設定 → 另外執行 `pnpm desktop:pack` 再執行 `pnpm desktop:smoke`，確認沒有系統 Python 時也能帶起後端。桌面版 renderer 依賴一律放 `devDependencies`（由 Vite 打包），`electron/*.cjs` 只能 `require` `electron` 與 `node:*`。
- `echosub-extension/` 沒有建置或測試，修改後請檢查 `manifest.json` 仍為合法 JSON，並說明需手動在瀏覽器重新載入擴充套件驗證。

## 架構重點

### 後端（`echosub-api/`）

- `main.py`：建立 FastAPI app、CORS、lifespan，掛上 `routes/settings.py` 與 `routes/translate.py`。
- `config.py`：`Settings`（pydantic-settings）。**使用者資料目錄**由 `get_data_dir()` 決定（Windows 為 `%APPDATA%\EchoSub`，可用 `ECHOSUB_DATA_DIR` 覆寫），其中存放 `.env`、`echosub.db` 與快取；`echosub-api/.env` 只是舊版遷移來源。
- `services/`：
  - `youtube.py`：YouTube 字幕抓取（含 yt-dlp fallback）
  - `transcriber.py`：faster-whisper 轉錄（延遲載入）
  - `translator.py`：翻譯後端 `local` / `openai` / `anthropic` / `gemini`，可經 `POST /settings` 熱切換
  - `jobs.py`：任務生命週期、NDJSON 串流、取消與**斷點續譯**
  - `db.py`：SQLite 持久化（翻譯中用 `source_entries` 與逐句 `cues`；`done` 後整包封存為 JSON 存 `job_archives` 並刪除逐句列，寫入逐句前會先展開封存）
  - `components.py` / `capabilities.py`：桌面版選用元件的安裝與移除、GPU 與離線翻譯的可用性偵測
  - `media_tools.py`：尋找 ffmpeg（優先用 `imageio-ffmpeg` 隨附版本，其次系統路徑）
  - `srt.py`：SRT / VTT 解析與輸出
- 串流端點回傳 `application/x-ndjson`，事件類型為 `status`、`cue`、`done`、`error`。修改事件格式時，**桌面版、網頁版與擴充套件三端都要同步更新**。
- 翻譯預設 `en → zh-TW`，結果經 OpenCC（`s2twp`）轉台灣繁體用語。

### 桌面版（`echosub-desktop/`）

- `electron/main.cjs`：主程序，負責尋找 Python（`ECHOSUB_PYTHON` / `runtime.json` / 發佈版內建的 `resources/python` / `PYTHON` / `.venv`）、啟動 `uvicorn`、提供本地靜態伺服器與 IPC；`electron/preload.cjs` 暴露 API，型別在 `src/types/electron.d.ts`。
- 打包時 `electron-builder` 會把整個 `../echosub-api` 以 `extraResources` 帶入（排除 `.env`、`*.db`、`tests/`、venv 等），並帶入 `scripts/build-python-runtime.mjs` 組裝的內建 Python（`python-runtime/`）。**使用者不需自行安裝 Python**：核心功能的依賴須寫在 `requirements-core.txt` 並執行 `pnpm lock:python`；`torch` 等大型依賴屬於選用元件（`echosub-api/components/`，由 `services/components.py` 在使用者按下按鈕後安裝），程式須能在缺少時給出提示。新增後端檔案若不該被打包，記得更新 `package.json` 的 `build.extraResources.filter`。

### 共用前端套件（`packages/echosub-shared/`）

字幕解析（`lib/subtitles.ts`）與共用的元件（`DraggableSubtitlesOverlay`、`GlossaryModal`、`ManualModal`、`SettingsModal`、`TranscriptSidebar`）集中在 `packages/echosub-shared/`（`@echosub/shared`），直接匯出 `.ts` / `.tsx` 由 Vite 與 Next 各自轉譯。平台專屬元件（`EchoSubPlayer.tsx`、`HistoryDrawer.tsx`）留在各 app；共用套件內部僅可使用相對路徑（不可使用 `@/`），新增共用元件檔案時須確認兩端全域 CSS 的 `@source` 涵蓋該目錄。

### 網頁版（`echosub-ui/`）

使用 Next.js 16，API 可能與訓練資料不同；修改前請先閱讀 [echosub-ui/AGENTS.md](./echosub-ui/AGENTS.md) 的指示（查閱 `node_modules/next/dist/docs/`）。後端位址由 `NEXT_PUBLIC_API_URL` 設定，預設 `http://localhost:8000`。

## 慣例

- **專案記憶（Memory Protocol）**：開啟新任務或新對話時，優先讀取 `.agents/memory/`；完成階段性開發或修改重要架構後，主動更新 `.agents/memory/active-context.md`（若有新踩坑經驗則追加至 `.agents/memory/lessons-learned.md`），詳見 [.agents/rules/memory-protocol.md](./.agents/rules/memory-protocol.md)。
- **語言**：UI 文字、註解、文件、使用者訊息一律使用**繁體中文（台灣用語）**；程式識別字使用英文。
- **Commit 訊息**：Conventional Commits 英文格式，例如 `fix(api): ...`、`feat(ui): ...`、`fix(player): ...`。
- **版本號**：發版時需同步更新 `echosub-desktop/package.json`、`echosub-extension/manifest.json`、`plugins/echosub/plugin.json`、`plugins/echosub/.claude-plugin/plugin.json` 與 `plugins/echosub/scripts/echosub_run.py`（`SKILL_VERSION`）的版本號；推送 `v*` tag 會觸發 `.github/workflows/release.yml` 打包 Windows 免安裝版與擴充套件 zip。
- **文件同步**：新增或變更 API 端點、環境變數或使用者可見功能時，同步更新 `README.md`、`echosub-api/README.md`、`echosub-api/.env.example` 與 `docs/USER_GUIDE.md`（介面內的「操作手冊」會連到該檔）。
- **測試**：後端新功能請在 `echosub-api/tests/` 補測試；測試不得依賴下載模型權重或網路（`requirements-dev.txt` 不含 torch / whisper，需以 mock 或替身處理）。

## Git 流程：一律開分支、走 PR merge

- **不直接 commit 或 push 到 `main`**。每項工作從最新的 `origin/main` 開分支，命名 `<類型>/<主題>`，類型用 `feat`、`fix`、`docs`、`chore`、`refactor`、`test`。
- 使用者要求 commit 或收工時，完整流程是：commit 到分支 → `git push -u origin <分支>` → `gh pr create --base main` → CI 通過後 `gh pr merge --merge --delete-branch`。用 merge commit，不用 squash 或 rebase，保留分支歷史。
- PR 描述寫三件事：改了什麼、為什麼改、怎麼驗證的（跑了哪些指令、結果如何）。
- CI 失敗、或使用者說要先 review 時，不 merge，回報 PR 連結與狀態。
- merge 後：本機切回 `main`、`git pull`，再 `git branch -d <分支>` 刪掉本機分支。
- 一個 PR 只做一件事；不相關的改動分開開 PR。
- Commit 訊息沿用上方 Conventional Commits 格式；PR 標題同樣格式。

## 注意事項

- **不要提交**：`.env`、`*.db`、`.jobs_cache/`、`echosub-desktop/release/`、`dist/`、`node_modules/`、`electron/runtime.json` 等本機產物；也不要讀取或外流 `.env` 內的 API Key。
- **不要自動下載大型模型**：本地翻譯模型約 3.6 GB、Whisper 約 1.6 GB。`PRELOAD_ON_STARTUP` 預設為 `false`，除非使用者明確要求，不要更改此行為或在驗證時觸發下載。
- 後端埠：桌面版依序使用 `41736`–`41740`（`ECHOSUB_API_PORT` 可指定單一埠），手動啟動與 `scripts/all.mjs` 使用 `8000`。變更時需同步 `echosub-desktop/electron/main.cjs`、`echosub-extension/background.js` 與 `manifest.json` 的 `host_permissions`。
- `GET /health` 的 `app: "echosub"` 是桌面版與擴充套件辨識後端的依據，不可移除。
- `CORS_ORIGINS` 預設只允許 `localhost:3000/3001`；新增前端來源時要一併調整。
