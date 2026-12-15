#!/usr/bin/env node
/**
 * 組裝桌面版隨附的 Python：下載固定版本的 python-build-standalone、驗證 SHA-256，
 * 再依 echosub-api/requirements-desktop.lock（含雜湊）安裝核心套件。
 * 產物在 echosub-desktop/python-runtime/（不進版控），內容沒變時直接沿用。
 */
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const PYTHON_RELEASE = "20261211";
const PYTHON_ARCHIVE = `cpython-3.12.16+${PYTHON_RELEASE}-x86_64-pc-windows-msvc-install_only_stripped.tar.gz`;
const PYTHON_SHA256 = "7e10570ab4d0c7b21560f86ddf8b2214f4192a9ec4428c57b8250adab68755cd";
const PYTHON_URL = `https://github.com/astral-sh/python-build-standalone/releases/download/${PYTHON_RELEASE}/${encodeURIComponent(PYTHON_ARCHIVE)}`;
/** 後端用不到的部分，移除以縮小發佈包。 */
const UNUSED_PATHS = ["tcl", "include", "libs", "Lib/test", "Lib/idlelib", "Lib/tkinter", "Lib/turtledemo"];

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const lockFile = path.join(repoRoot, "echosub-api", "requirements-desktop.lock");
const outDir = path.join(repoRoot, "echosub-desktop", "python-runtime");
const pythonDir = path.join(outDir, "python");
const pythonExe = path.join(pythonDir, "python.exe");
const stampFile = path.join(outDir, "stamp.txt");

const sha256 = (data) => createHash("sha256").update(data).digest("hex");

function run(command, args) {
  const env = { ...process.env, PYTHONNOUSERSITE: "1" };
  delete env.PYTHONHOME;
  delete env.PYTHONPATH;
  const result = spawnSync(command, args, { cwd: outDir, stdio: "inherit", env });
  if (result.error) throw result.error;
  if (result.status !== 0) throw new Error(`${path.basename(command)} 結束代碼 ${result.status}`);
}

if (process.platform !== "win32") {
  console.error("目前只支援在 Windows 組裝桌面版的 Python。");
  process.exit(1);
}

const stamp = sha256(readFileSync(lockFile, "utf8").replaceAll("\r\n", "\n") + readFileSync(fileURLToPath(import.meta.url), "utf8").replaceAll("\r\n", "\n"));
if (existsSync(pythonExe) && existsSync(stampFile) && readFileSync(stampFile, "utf8") === stamp) {
  console.log("內建 Python 已是最新，略過組裝。");
  process.exit(0);
}

rmSync(outDir, { recursive: true, force: true });
mkdirSync(outDir, { recursive: true });

console.log(`下載 ${PYTHON_ARCHIVE}`);
const response = await fetch(PYTHON_URL);
if (!response.ok) throw new Error(`下載 Python 失敗：HTTP ${response.status}`);
const archive = Buffer.from(await response.arrayBuffer());
if (sha256(archive) !== PYTHON_SHA256) throw new Error("Python 壓縮檔的 SHA-256 不符，已中止。");
const archivePath = path.join(outDir, "python.tar.gz");
writeFileSync(archivePath, archive);

// 指定系統內建的 bsdtar，避免 PATH 上 Git 的 GNU tar 把 C: 當成遠端主機
run(path.join(process.env.SystemRoot ?? "C:\\Windows", "System32", "tar.exe"), ["-xf", archivePath]);
rmSync(archivePath);

run(pythonExe, [
  "-m", "pip", "install",
  "--require-hashes", "--only-binary", ":all:",
  "--no-warn-script-location", "--disable-pip-version-check",
  "-r", lockFile,
]);
run(pythonExe, ["-m", "pip", "check", "--disable-pip-version-check"]);

for (const unused of UNUSED_PATHS) {
  rmSync(path.join(pythonDir, unused), { recursive: true, force: true });
}
writeFileSync(stampFile, stamp);
console.log(`內建 Python 組裝完成：${pythonDir}`);
