#!/usr/bin/env node
/**
 * 以 uv 重新產生桌面版 Python 依賴的鎖定檔（含雜湊）。
 * 用法：pnpm lock:python [--upgrade]
 * 選用元件的鎖定檔以核心鎖定檔為限制條件，並移除核心已有的套件，避免重複安裝或版本衝突。
 */
import { spawnSync } from "node:child_process";
import { readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const apiDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "echosub-api");
const CORE_LOCK = "requirements-desktop.lock";
const COMPONENTS = [
  {
    name: "local-model",
    args: ["--extra-index-url", "https://download.pytorch.org/whl/cu128", "--index-strategy", "unsafe-best-match"],
    exclude: [],
  },
  // nvrtc 只在執行期編譯 GPU 程式時使用，CTranslate2 用不到
  { name: "whisper-gpu", args: [], exclude: ["nvidia-cuda-nvrtc-cu12"] },
];

function compile(input, output, extraArgs = []) {
  const result = spawnSync("uv", [
    "pip", "compile", input, "-o", output, "--quiet",
    "--python-version", "3.12", "--python-platform", "x86_64-pc-windows-msvc",
    "--only-binary", ":all:", "--generate-hashes", "--no-annotate",
    "--custom-compile-command", "pnpm lock:python",
    ...extraArgs, ...process.argv.slice(2),
  ], { cwd: apiDir, stdio: "inherit" });
  if (result.error) throw new Error(`無法執行 uv（https://docs.astral.sh/uv/）：${result.error.message}`);
  if (result.status !== 0) process.exit(result.status ?? 1);
}

/** 拆成每個套件一個區塊（名稱行加上後續縮排的雜湊行）。 */
function parseLock(file) {
  const blocks = new Map();
  let current = null;
  for (const line of readFileSync(path.join(apiDir, file), "utf8").split(/\r?\n/)) {
    const name = line.match(/^([A-Za-z0-9._-]+)==/)?.[1];
    if (name) blocks.set(name, (current = [line]));
    else if (/^\s+--hash/.test(line)) current?.push(line);
  }
  return blocks;
}

compile("requirements-desktop.txt", CORE_LOCK);
const core = parseLock(CORE_LOCK);
for (const { name, args, exclude } of COMPONENTS) {
  const lock = `components/${name}.lock`;
  compile(`components/${name}.txt`, lock, ["-c", CORE_LOCK, ...args]);
  const blocks = [...parseLock(lock)].filter(([pkg]) => !core.has(pkg) && !exclude.includes(pkg));
  const header = "# 由 pnpm lock:python 產生，請勿手動修改（已排除核心內建的套件，安裝時須使用 --no-deps）";
  writeFileSync(path.join(apiDir, lock), `${[header, ...blocks.map(([, lines]) => lines.join("\n"))].join("\n")}\n`);
  console.log(`${lock}：${blocks.map(([pkg]) => pkg).join("、")}`);
}
