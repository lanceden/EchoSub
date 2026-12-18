#!/usr/bin/env node
/**
 * 發佈前驗證：在找不到系統 Python 的環境啟動打包後的 EchoSub.exe，確認後端真的能用。
 * 用法：node scripts/smoke-desktop.mjs [win-unpacked 目錄]
 */
import { spawn, spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const appDir = path.resolve(process.argv[2] ?? path.join(repoRoot, "echosub-desktop", "release", "win-unpacked"));
const API_PORT = 41790;
const API_BASE = `http://127.0.0.1:${API_PORT}`;
const START_TIMEOUT_MS = 120_000;

const tempDir = mkdtempSync(path.join(os.tmpdir(), "echosub-smoke-"));
const dataDir = path.join(tempDir, "data");
const systemRoot = process.env.SystemRoot ?? "C:\\Windows";

// 只留下系統路徑，並移除所有 Python 相關設定，模擬沒裝過 Python 的電腦
const env = Object.fromEntries(
  Object.entries(process.env).filter(([key]) => !/^(path|python.*|echosub_.*|virtual_env)$/i.test(key)),
);
Object.assign(env, {
  PATH: `${systemRoot}\\System32;${systemRoot}`,
  ECHOSUB_DATA_DIR: dataDir,
  ECHOSUB_API_PORT: String(API_PORT),
});

async function getJson(route) {
  const res = await fetch(`${API_BASE}${route}`, { signal: AbortSignal.timeout(5000) });
  if (!res.ok) throw new Error(`${route} 回傳 HTTP ${res.status}`);
  return res.json();
}

function check(condition, message) {
  if (!condition) throw new Error(`未通過：${message}`);
  console.log(`✓ ${message}`);
}

let child;
let failed = false;
try {
  const modules = "fastapi, uvicorn, openai, opencc, yt_dlp, youtube_transcript_api, av, ctranslate2, faster_whisper";
  // 電腦上若已裝 VC++ 執行階段，缺檔也不會出錯，所以直接檢查載入的是不是隨附的那份
  const script = `
import ctypes, os, sys
import ${modules}
get_path = ctypes.WinDLL("kernel32").GetModuleFileNameW
get_path.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint32]
for name in ("msvcp140.dll", "msvcp140_1.dll", "vcruntime140.dll", "vcruntime140_1.dll"):
    buffer = ctypes.create_unicode_buffer(1024)
    get_path(ctypes.WinDLL(name)._handle, buffer, 1024)
    loaded = os.path.normcase(os.path.realpath(buffer.value))
    if not loaded.startswith(os.path.normcase(os.path.realpath(sys.prefix))):
        sys.exit(f"{name} 載入自系統而非內建版本：{loaded}")
`;
  const imports = spawnSync(path.join(appDir, "resources", "python", "python.exe"), ["-s", "-c", script], {
    env: { ...env, PYTHONIOENCODING: "utf-8" }, encoding: "utf8",
  });
  if (imports.status !== 0) console.error(imports.stderr || imports.error);
  check(imports.status === 0, "內建 Python 能載入所有核心套件與 VC++ 執行階段");

  const ffmpeg = spawnSync(path.join(appDir, "resources", "python", "python.exe"), ["-s", "-c", [
    "import subprocess, sys, imageio_ffmpeg",
    "cmd = [imageio_ffmpeg.get_ffmpeg_exe(), '-v', 'error', '-f', 'lavfi', '-i', 'testsrc=duration=1', '-f', 'lavfi', '-i', 'sine=duration=1', '-c:v', 'libx264', '-c:a', 'aac', '-f', 'mp4', '-movflags', 'frag_keyframe+empty_moov', '-']",
    "sys.exit(subprocess.run(cmd, stdout=subprocess.DEVNULL).returncode)",
  ].join("\n")], { env });
  check(["THIRD_PARTY_NOTICES.md", "licenses/GPL-3.0.txt"].every((file) => existsSync(path.join(appDir, "resources", file))), "附有第三方授權聲明與 GPL 全文");
  check(
    ["skills/echosub/plugin.json", "skills/echosub/.claude-plugin/plugin.json", "skills/echosub/scripts/echosub_run.py"].every((file) => existsSync(path.join(appDir, "resources", file)))
    && !existsSync(path.join(appDir, "resources", "skills", "echosub", "tests")),
    "附有代理技能包（且不含 tests 目錄）",
  );
  check(ffmpeg.status === 0, "內附 ffmpeg 能轉碼成 H.264 + AAC");

  const pip = spawnSync(path.join(appDir, "resources", "python", "python.exe"), ["-s", "-m", "pip", "--version"], { env });
  check(pip.status === 0, "內建 pip 可用（安裝選用元件需要）");

  child = spawn(path.join(appDir, "EchoSub.exe"), [`--user-data-dir=${path.join(tempDir, "profile")}`], { env, stdio: "ignore" });
  const deadline = Date.now() + START_TIMEOUT_MS;
  let health = null;
  while (!health && Date.now() < deadline) {
    if (child.exitCode !== null) throw new Error(`EchoSub.exe 提前結束（代碼 ${child.exitCode}）`);
    health = await getJson("/health").catch(() => null);
    if (!health) await new Promise((r) => setTimeout(r, 500));
  }
  check(health?.app === "echosub", "EchoSub.exe 能自行啟動後端");
  check(Array.isArray((await getJson("/jobs?limit=1")).jobs), "資料庫可讀取");
  check((await getJson("/components")).supported === true, "可在設定頁安裝選用元件");
  check((await getJson("/settings")).local_model_available === false, "使用的是內建 Python，不是系統 Python");
  const installFile = path.join(dataDir, "install.json");
  check(existsSync(installFile), "打包版已於資料目錄寫入 install.json");
  const installMeta = JSON.parse(readFileSync(installFile, "utf8"));
  check(Boolean(installMeta.version && installMeta.exePath && installMeta.apiDir && installMeta.pythonPath), "install.json 欄位完整");
} catch (error) {
  failed = true;
  console.error(`✗ ${error.message}`);
  try {
    console.error(readFileSync(path.join(dataDir, "backend.log"), "utf8").slice(-4000));
  } catch {
    console.error("（沒有 backend.log，後端可能完全沒有啟動）");
  }
} finally {
  if (child?.pid && child.exitCode === null) {
    spawnSync("taskkill", ["/pid", String(child.pid), "/T", "/F"], { stdio: "ignore" });
    await new Promise((r) => setTimeout(r, 1000));
  }
  try {
    rmSync(tempDir, { recursive: true, force: true, maxRetries: 5, retryDelay: 500 });
  } catch {
    // 暫存目錄清不掉不影響驗證結果
  }
}
process.exit(failed ? 1 : 0);
