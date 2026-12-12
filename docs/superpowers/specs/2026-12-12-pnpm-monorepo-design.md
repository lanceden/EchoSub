# EchoSub 改為 pnpm Monorepo 與共用前端套件 設計規格

- 日期：2026-12-12
- 狀態：已定案（§7 待決事項已於 2026-12-12 決議）
- 參考專案：`Z:\repo\ai-audit-intelligence`、`Z:\repo\memorySeatManagement-mono-repo`

## 1. 背景與問題

EchoSub 目前是「多個子專案放在同一個 repo」，但**不是 pnpm workspace**：

- `echosub-desktop/`、`echosub-ui/` 各自有 `pnpm-lock.yaml` 與 `pnpm-workspace.yaml`，要分別 `pnpm install`。
- 根目錄 `package.json` 只用 `pnpm --dir` 轉呼叫，根目錄的 `pnpm-lock.yaml` 是空的（`importers: .: {}`）。
- CI（`.github/workflows/ci.yml`、`release.yml`）每個 job 各自在子目錄安裝，並各自指定 `cache-dependency-path`。
- 桌面版在 commit `50b9efe` 時把網頁版元件**複製**過去，之後兩邊各自修改，形成重複程式碼。

### 1.1 重複程式碼現況（`echosub-ui/src` 對比 `echosub-desktop/src`，忽略換行差異）

| 檔案 | 網頁版行數 | 桌面版行數 | 實際差異 |
| --- | --- | --- | --- |
| `lib/subtitles.ts` | 175 | 170 | 只差一段 JSDoc 註解 |
| `components/DraggableSubtitlesOverlay.tsx` | 154 | 152 | 只差 `"use client"` |
| `components/SettingsModal.tsx` | 761 | 759 | `"use client"` + 一行錯誤訊息文字 |
| `components/TranscriptSidebar.tsx` | 483 | 481 | `"use client"` + 配色 className + 一行空狀態文案 |
| `components/GlossaryModal.tsx` | 311 | 307 | `"use client"` + 載入寫法（async/await 對比 Promise 鏈），行為相同 |
| `components/ManualModal.tsx` | 338 | 348 | 桌面版多了 `onOpenExternal` prop + 數段平台相關文案 |
| `components/EchoSubPlayer.tsx` | 326 | 407 | +128 / −47，差異大（桌面版有本機檔與 FFmpeg 播放） |
| `components/HistoryDrawer.tsx` | — | 242 | 桌面版獨有 |

結論：除了 `EchoSubPlayer` 以外，差異都很小，可以低成本合併成單一來源。

### 1.2 參考專案的做法（兩者一致）

- 根目錄 `pnpm-workspace.yaml` 列出 JS 子專案，**全 repo 只有一份** `pnpm-lock.yaml`。
- 建置期設定（`allowBuilds`、`overrides`）集中寫在根目錄 `pnpm-workspace.yaml`。
- 根目錄 `package.json` 用 `pnpm --filter <pkg>` 加 `concurrently` 統一提供 `dev:*`、`build:*`、`verify:*` 指令。
- 非 JS 後端（.NET）**不加入 workspace**，由根目錄 script 直接呼叫（例如 `dotnet watch --project ...`）。
- CI：在根目錄執行一次 `pnpm install --frozen-lockfile`，再用 `pnpm --filter` 或 `pnpm verify:*` 執行檢查；`cache-dependency-path` 指向根目錄的 `pnpm-lock.yaml`。
- `verify:hygiene` 檢查 repo 是否殘留 `package-lock.json` / `yarn.lock`。

## 2. 目標與非目標

### 目標

1. 採用與參考專案相同的 pnpm workspace 結構：單一 lockfile、根目錄統一指令、CI 單次安裝。
2. 新增共用套件 `packages/echosub-shared`（`@echosub/shared`），讓字幕解析與低差異元件只保留一份原始碼。
3. 除了 §7 決議的兩項統一（設定視窗錯誤訊息、網頁版逐字稿側欄改用桌面版配色）以外，對使用者沒有可見的行為改變；桌面版打包產物（`EchoSub.exe`、免安裝 zip）照常可用。

### 非目標

- 不把 `echosub-api/`（Python）納入 pnpm workspace，做法與參考專案的 .NET API 相同。
- 不把 `echosub-extension/`（免建置純 JS）改成需要建置的套件。
- 本次不合併 `EchoSubPlayer.tsx`（差異大，另開規格評估），也不調整 `HistoryDrawer.tsx`。
- 不升級任何依賴的主版本（React、Next、Electron、Vite、Tailwind 維持現有版本範圍）。
- 不引入 Turborepo / Nx（參考專案也沒有使用）。

## 3. 目標目錄結構

```text
EchoSub/
├─ package.json              # 根目錄：統一 scripts、packageManager、concurrently
├─ pnpm-workspace.yaml       # packages 清單 + allowBuilds（合併兩個子專案的設定）
├─ pnpm-lock.yaml            # 唯一的 lockfile
├─ scripts/
│  ├─ all.mjs                # 保留（負責找 Python、啟動 uvicorn）
│  └─ repo-hygiene.mjs       # 新增
├─ packages/
│  └─ echosub-shared/        # 新增 @echosub/shared（只放原始碼，不需建置）
│     ├─ package.json
│     ├─ tsconfig.json
│     └─ src/
│        ├─ index.ts
│        ├─ lib/subtitles.ts
│        └─ components/…
├─ echosub-api/              # Python，不在 workspace 內
├─ echosub-desktop/          # workspace 成員
├─ echosub-ui/               # workspace 成員
└─ echosub-extension/        # 不在 workspace 內（沒有 package.json）
```

## 4. 第一階段：建立 Workspace（不動任何程式碼）

### 4.1 根目錄 `pnpm-workspace.yaml`

```yaml
packages:
  - "echosub-desktop"
  - "echosub-ui"
  - "packages/*"
allowBuilds:
  electron: true
  electron-winstaller: true
  esbuild: true
  sharp: true
```

- 刪除 `echosub-desktop/pnpm-workspace.yaml`、`echosub-ui/pnpm-workspace.yaml`，裡面的 `allowBuilds` / `onlyBuiltDependencies` 合併到上面的檔案。
- 刪除 `echosub-desktop/pnpm-lock.yaml`、`echosub-ui/pnpm-lock.yaml`，由根目錄重新產生。

### 4.2 pnpm 版本統一

本機目前是 pnpm 11.21，CI 則釘在 pnpm 10。`allowBuilds` 是 pnpm 11 的設定，而且 pnpm 11 只讀取 `pnpm-workspace.yaml` 裡的設定（memorySeatManagement 已記錄過版本不一致時 `ERR_PNPM_LOCKFILE_CONFIG_MISMATCH` 會讓 frozen install 失敗）。

- 根目錄 `package.json` 加上 `"packageManager": "pnpm@11.21.0"`。
- CI 改用 `pnpm/action-setup` 並移除 `version: 10`，改由 `packageManager` 決定版本。
- pnpm 11 已不支援 Node 18–21，因此 CI 的 `node-version` 從 20 升到 **22**（memorySeatManagement 也是 22）。
- 更新 `AGENTS.md` 中「CI 用 pnpm 10」的敘述。

### 4.3 根目錄 `package.json` scripts

保留現有指令名稱（`all`、`frontend`、`backend`、`desktop*`）以免影響使用者習慣；把 `--dir` 改成 `--filter`，並新增 `verify:*`：

```jsonc
{
  "name": "echosub",
  "private": true,
  "packageManager": "pnpm@11.21.0",
  "scripts": {
    "all": "node scripts/all.mjs",
    "frontend": "node scripts/all.mjs frontend",
    "backend": "node scripts/all.mjs backend",
    "desktop": "pnpm --filter echosub-desktop start",
    "desktop:dev": "pnpm --filter echosub-desktop dev",
    "desktop:pack": "pnpm --filter echosub-desktop pack:win",
    "desktop:zip": "pnpm --filter echosub-desktop pack:zip",
    "ui:dev": "pnpm --filter echosub-ui dev",
    "verify:hygiene": "node scripts/repo-hygiene.mjs",
    "verify:shared": "pnpm --filter @echosub/shared typecheck",
    "verify:desktop": "pnpm --filter echosub-desktop typecheck && pnpm --filter echosub-desktop build:renderer",
    "verify:ui": "pnpm --filter echosub-ui typecheck && pnpm --filter echosub-ui lint",
    "verify:api": "node scripts/verify-api.mjs",
    "verify": "pnpm verify:hygiene && pnpm verify:shared && pnpm verify:desktop && pnpm verify:ui && pnpm verify:api"
  }
}
```

- `echosub-desktop`、`echosub-ui` 各自加上 `"typecheck": "tsc --noEmit"` script。
- 上方是兩個階段都完成後的樣子；`verify:shared` 要到第二階段建立 `@echosub/shared` 時才加入。
- `scripts/verify-api.mjs` 沿用 `all.mjs` 的規則尋找 Python（`PYTHON` 環境變數，否則 Windows 用 `python`、其他平台用 `python3`）。
- `scripts/all.mjs` 保留不改：它目前直接執行 `echosub-ui/node_modules/next/dist/bin/next`，在 workspace 底下 pnpm 仍會在該位置建立 symlink，可以正常運作。它也負責處理 `PYTHON` 環境變數與 Windows / POSIX 的差異，比改成 `concurrently` 一行指令更穩。

### 4.4 `scripts/repo-hygiene.mjs`

參考 `ai-audit-intelligence/scripts/repo-hygiene.mjs`，檢查以下項目（不符合就以 exit code 1 結束）：

1. 不得出現 `package-lock.json`、`yarn.lock`。
2. 根目錄以外不得出現 `pnpm-lock.yaml` 或 `pnpm-workspace.yaml`。
3. `echosub-desktop/package.json` 與 `echosub-extension/manifest.json` 的 `version` 必須一致（把 AGENTS.md 的發版慣例自動化）。

### 4.5 Electron 打包注意事項

`electron/main.cjs` 與 `preload.cjs` 只 `require` 了 `electron` 與 `node:*` 內建模組，renderer 的依賴則全部由 Vite 打包進 `dist/`。workspace 模式下，electron-builder 收集 `dependencies` 時容易被 pnpm 的 symlink（尤其是之後的 `workspace:*`）影響。

- 把 `echosub-desktop` 的 `dependencies`（react、react-dom、react-player、lucide-react、clsx、tailwind-merge，以及之後的 `@echosub/shared`）全部移到 `devDependencies`，讓 electron-builder 不必把 `node_modules` 放進 asar。這樣做也能縮小打包體積。
- `build.extraResources` 的 `from: "../echosub-api"` 是相對路徑，結構不變，不需修改。
- 驗收時必須實際執行 `pnpm desktop:pack`，確認 `release/win-unpacked/EchoSub.exe` 能啟動並帶起後端。

### 4.6 CI 調整

`ci.yml`：

- `desktop-check` 與 `web-ui-check` 改為在根目錄執行 `pnpm install --frozen-lockfile`，`cache-dependency-path: pnpm-lock.yaml`，之後分別執行 `pnpm verify:desktop` / `pnpm verify:ui`。
- 新增 `hygiene` 步驟（`pnpm verify:hygiene`，不需安裝依賴）。
- `api-tests` 不變。

`release.yml`：

- 在根目錄執行 `pnpm install --frozen-lockfile --filter echosub-desktop...`（結尾的 `...` 會一併安裝它依賴的 workspace 套件），並把 `cache-dependency-path` 改成 `pnpm-lock.yaml`。
- 建置步驟維持 `working-directory: echosub-desktop`。

### 4.7 第一階段驗收

- [ ] 在乾淨的 clone 只需在根目錄執行一次 `pnpm install`，所有前端子專案就能運作。
- [ ] repo 裡只剩根目錄一份 `pnpm-lock.yaml`。
- [ ] 主要依賴解析出來的版本與遷移前相同：比對舊 lockfile 中 react、next、electron、vite、tailwindcss 的版本，不得出現非預期的升版。
- [ ] `pnpm verify` 全部通過。
- [ ] `pnpm all`、`pnpm desktop:dev` 可正常啟動。
- [ ] `pnpm desktop:pack` 產出的 `EchoSub.exe` 可以啟動，也能帶起 `echosub-api`。
- [ ] CI 的三個 job 加上 hygiene 全部通過。

## 5. 第二階段：共用套件 `@echosub/shared`

### 5.1 套件形式：只放原始碼（Just-in-Time Package）

不另外建置，直接匯出 `.ts` / `.tsx`，由 Vite 與 Next 各自轉譯。這樣不需要 watch 或 build 步驟，開發時也能即時熱更新。

```jsonc
// packages/echosub-shared/package.json
{
  "name": "@echosub/shared",
  "version": "0.0.0",
  "private": true,
  "type": "module",
  "exports": {
    ".": "./src/index.ts",
    "./subtitles": "./src/lib/subtitles.ts",
    "./components/*": "./src/components/*.tsx"
  },
  "scripts": { "typecheck": "tsc --noEmit" },
  "peerDependencies": {
    "react": "^19",
    "react-dom": "^19",
    "lucide-react": "^1",
    "clsx": "^2",
    "tailwind-merge": "^3"
  },
  "devDependencies": {
    "@types/react": "^19",
    "@types/react-dom": "^19",
    "typescript": "^5"
  }
}
```

- React 系列套件一律宣告為 `peerDependencies`，避免出現兩份 React。
- 共用套件內部**只用相對路徑 import**，不能用 `@/…`，因為兩個 app 的 `@` 指向不同的目錄。
- 兩個 app 的依賴加上 `"@echosub/shared": "workspace:*"`；桌面版放在 `devDependencies`（理由見 4.5）。

### 5.2 整合設定

| 項目 | echosub-desktop（Vite） | echosub-ui（Next 16） |
| --- | --- | --- |
| 轉譯 | Vite 會直接處理 workspace 內的 TS 原始碼，不需額外設定 | `next.config.ts` 加上 `transpilePackages: ["@echosub/shared"]`（修改前依 `echosub-ui/AGENTS.md` 先查閱 `node_modules/next/dist/docs/`，確認 Next 16 的設定方式） |
| Tailwind 4 掃描 | `src/index.css` 加上 `@source "../../packages/echosub-shared/src";` | `src/app/globals.css` 加上 `@source "../../../packages/echosub-shared/src";` |
| `"use client"` | 共用元件保留這個指令；Vite / Rollup 可能會出現 "Module level directives" 警告，可在 `build.rollupOptions.onwarn` 中過濾 | 必須保留 |

> Tailwind 4 預設不會掃描 `node_modules` 或 workspace 外部路徑。如果漏掉 `@source`，共用元件的 class 會被清除，造成樣式消失，而且 typecheck 和 lint 都抓不到，必須用肉眼檢查。

### 5.3 搬移順序與差異處理

由差異最小的檔案開始，每搬一個檔案就驗證一次：

| 順序 | 檔案 | 差異處理方式 |
| --- | --- | --- |
| 1 | `lib/subtitles.ts` | 保留網頁版（多一段 JSDoc 註解） |
| 2 | `DraggableSubtitlesOverlay.tsx` | 保留 `"use client"` 後直接合併 |
| 3 | `GlossaryModal.tsx` | 採用網頁版的 async/await 寫法（避免觸發 `eslint-config-next` 的 `react-hooks/set-state-in-effect` 規則；桌面版在 effect 一開始就同步 setState，正是 `0d83b82` 在 SettingsModal 修過的同類問題） |
| 4 | `SettingsModal.tsx` | 兩邊統一使用網頁版文案「無法連線後端（請確認 echosub-api 已啟動）」，不另外加 prop（§7 決議 2） |
| 5 | `ManualModal.tsx` | 採用桌面版的 `onOpenExternal` prop 設計；平台相關文案用 `variant: "desktop" \| "web"` prop 切換 |
| 6 | `TranscriptSidebar.tsx` | 配色統一採用桌面版的 AGY 配色（`bg-[#242736]/75`、`border-white/[0.06]`、`bg-[#161822]` 等），不使用 CSS 變數（§7 決議 3）；空狀態文案因平台功能不同，改為 `emptyHint` prop |

搬移完成後，兩個 app 原本的同名檔案直接刪除，import 改為 `@echosub/shared/...`。

**保留在各 app 的檔案**：`EchoSubPlayer.tsx`（另開規格處理）、`HistoryDrawer.tsx`、`App.tsx` / `page.tsx`、`types/electron.d.ts`。

### 5.4 第二階段驗收

- [ ] 上表 6 個檔案在 repo 中只剩一份原始碼。
- [ ] `pnpm verify` 全部通過。
- [ ] 手動視覺檢查兩個 app：逐字稿側欄兩邊都是 AGY 配色，而且網頁版側欄與周圍仍使用 zinc 色系的區塊並列時，視覺上可以接受（若明顯不協調，另開 issue 處理網頁版整體配色，不在本次範圍）；字幕拖曳、設定視窗、術語表、操作手冊的「在 GitHub 開啟」（桌面版要用系統瀏覽器開啟，網頁版開新分頁）。
- [ ] `pnpm desktop:pack` 產物中的 UI 樣式正常（確認 Tailwind `@source` 有生效）。
- [ ] `AGENTS.md` 的「前端程式碼重複」段落改寫為「共用元件放在 `packages/echosub-shared`；平台專屬元件留在各 app」。

## 6. 文件同步

- `AGENTS.md`：專案概觀表（新增 `packages/echosub-shared`）、常用指令（根目錄 `pnpm install`、`pnpm verify`）、驗證段落（對應 `verify:*`）、pnpm 版本。注意 `AGENTS.md` 目前在 git 中屬於未追蹤檔案，需要一併提交。
- `README.md`：開發環境安裝步驟改成在根目錄執行一次 `pnpm install`。
- `docs/USER_GUIDE.md`：沒有使用者可見的變更，不需修改。

## 7. 決議事項（2026-12-12）

| # | 議題 | 決議 | 影響章節 |
| --- | --- | --- | --- |
| 1 | pnpm 版本 | **釘 pnpm 11**（`packageManager: pnpm@11.21.0`），CI 跟著改用 11，繼續使用 `allowBuilds` | §4.1、§4.2、§4.6 |
| 2 | SettingsModal 錯誤訊息 | **兩邊統一**為「無法連線後端（請確認 echosub-api 已啟動）」 | §5.3 第 4 項 |
| 3 | TranscriptSidebar 配色 | **統一採用桌面版 AGY 配色**，不做 CSS 變數 | §5.3 第 6 項、§5.4 |
| 4 | 分階段提交 | **拆成兩個 PR**：`build: adopt pnpm workspace`（第一階段）、`refactor(ui): extract @echosub/shared`（第二階段，以第一個 PR 的分支為基底） | §8 |

## 8. 風險與回復

| 風險 | 影響 | 對策 |
| --- | --- | --- |
| 重新產生 lockfile 時依賴被升版 | 行為改變 | 依 §4.7 比對主要依賴版本；必要時在 `pnpm-workspace.yaml` 用 `overrides` 釘版 |
| electron-builder 處理 pnpm symlink 失敗 | 打包失敗或 exe 缺檔 | 依 §4.5 把 renderer 依賴全部移到 devDependencies，並實際打包驗證 |
| Tailwind 沒掃到共用套件 | 樣式消失 | 依 §5.2 加上 `@source`，並做視覺驗收 |
| Next 無法轉譯 symlink 的 TS 套件 | build 失敗 | 設定 `transpilePackages`，並依 Next 16 文件確認 |
| CI 與本機的 pnpm 版本不一致 | frozen install 失敗 | 用 `packageManager` 欄位統一版本 |

回復方式：兩個階段各自是獨立的 PR，直接 `git revert` 即可。第一階段只改設定檔，不動程式碼，回復成本很低。
