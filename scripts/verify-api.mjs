#!/usr/bin/env node
/**
 * 執行後端測試（echosub-api/pytest）。
 * Python 執行檔可用 PYTHON 環境變數覆寫，預設 Windows 為 python、其他平台為 python3。
 */
import { spawnSync } from "node:child_process";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const rootDir = resolve(fileURLToPath(new URL("..", import.meta.url)));
const python = process.env.PYTHON ?? (process.platform === "win32" ? "python" : "python3");

const result = spawnSync(python, ["-m", "pytest", ...process.argv.slice(2)], {
  cwd: resolve(rootDir, "echosub-api"),
  stdio: "inherit",
});

if (result.error) {
  console.error(`無法執行 ${python}：${result.error.message}`);
  process.exit(1);
}
process.exit(result.status ?? 1);
