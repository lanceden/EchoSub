#!/usr/bin/env node
/**
 * EchoSub Repo 衛生檢查（跨平台，Windows / Linux CI 皆可執行）。
 * 1. 禁止殘留 package-lock.json / yarn.lock（本專案統一使用 pnpm）。
 * 2. pnpm-lock.yaml / pnpm-workspace.yaml 只能存在於根目錄（單一 workspace）。
 * 3. echosub-desktop/package.json 與 echosub-extension/manifest.json 的 version 必須一致。
 */
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const errors = [];
const toRelPath = (fullPath) => path.relative(repoRoot, fullPath).replaceAll("\\", "/");

const IGNORED_DIRS = new Set([
  ".git",
  "node_modules",
  ".next",
  "dist",
  "release",
  "python-runtime",
  ".venv",
  "venv",
  "__pycache__",
  ".pytest_cache",
  ".jobs_cache",
]);
// 其他工作階段的 git worktree（完整的 repo 副本），不屬於這份工作目錄。
const IGNORED_PATHS = new Set([".claude/worktrees"]);
const FORBIDDEN_FILES = new Set(["package-lock.json", "yarn.lock"]);
const ROOT_ONLY_FILES = new Set(["pnpm-lock.yaml", "pnpm-workspace.yaml"]);

function walk(dir) {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const fullPath = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      if (!IGNORED_DIRS.has(entry.name) && !IGNORED_PATHS.has(toRelPath(fullPath))) walk(fullPath);
      continue;
    }
    const relPath = toRelPath(fullPath);
    if (FORBIDDEN_FILES.has(entry.name)) {
      errors.push(`不允許的 lockfile：${relPath}（本專案統一使用 pnpm）`);
    }
    if (ROOT_ONLY_FILES.has(entry.name) && dir !== repoRoot) {
      errors.push(`${relPath} 只能放在根目錄（請改用根目錄的 pnpm workspace）`);
    }
  }
}

function readJson(relPath) {
  return JSON.parse(readFileSync(path.join(repoRoot, relPath), "utf8"));
}

walk(repoRoot);

try {
  const desktopVersion = readJson("echosub-desktop/package.json").version;
  const extensionVersion = readJson("echosub-extension/manifest.json").version;
  const agyPluginVersion = readJson("plugins/echosub/plugin.json").version;
  const claudePluginVersion = readJson("plugins/echosub/.claude-plugin/plugin.json").version;
  const versions = [
    ["echosub-desktop/package.json", desktopVersion],
    ["echosub-extension/manifest.json", extensionVersion],
    ["plugins/echosub/plugin.json", agyPluginVersion],
    ["plugins/echosub/.claude-plugin/plugin.json", claudePluginVersion],
  ];
  const mismatches = versions.filter(([, ver]) => ver !== desktopVersion);
  if (mismatches.length > 0) {
    errors.push(
      `版本不一致：${versions.map(([file, ver]) => `${file}=${ver}`).join("、")}`,
    );
  }
} catch (error) {
  errors.push(`無法讀取版本資訊：${error.message}`);
}

if (errors.length > 0) {
  console.error("Repo 衛生檢查失敗：");
  for (const message of errors) console.error(`  - ${message}`);
  process.exit(1);
}
console.log("Repo 衛生檢查通過。");
