/**
 * 代理技能一鍵安裝／同步（Claude Code、Antigravity、Codex）。
 * 只能 require `electron` 與 `node:*`（打包規範）。
 */
const { app, ipcMain } = require("electron");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const EXCLUDED_NAMES = new Set(["tests", "__pycache__", ".pytest_cache"]);

function resolveBundledSkillsDir() {
  if (app.isPackaged) {
    return path.join(process.resourcesPath, "skills", "echosub");
  }
  return path.resolve(__dirname, "..", "..", "plugins", "echosub");
}

function readJsonSafe(filePath) {
  try {
    if (!fs.existsSync(filePath)) return null;
    return JSON.parse(fs.readFileSync(filePath, "utf-8"));
  } catch {
    return null;
  }
}

function getBundledVersion(sourceDir) {
  const manifest = readJsonSafe(path.join(sourceDir, "plugin.json"));
  if (manifest && typeof manifest.version === "string") {
    return manifest.version;
  }
  return app.getVersion();
}

function copyDirFiltered(src, dest) {
  fs.mkdirSync(dest, { recursive: true });
  for (const entry of fs.readdirSync(src, { withFileTypes: true })) {
    if (EXCLUDED_NAMES.has(entry.name)) continue;
    const srcPath = path.join(src, entry.name);
    const destPath = path.join(dest, entry.name);
    if (entry.isDirectory()) {
      copyDirFiltered(srcPath, destPath);
    } else if (entry.isFile()) {
      fs.copyFileSync(srcPath, destPath);
    }
  }
}

function getTargets() {
  const home = os.homedir();
  return [
    {
      id: "antigravity",
      label: "Antigravity (AGY)",
      kind: "plugin",
      targetPath: path.join(home, ".gemini", "config", "plugins", "echosub"),
      versionFile: path.join(home, ".gemini", "config", "plugins", "echosub", "plugin.json"),
    },
    {
      id: "claude",
      label: "Claude Code",
      kind: "plugin",
      targetPath: path.join(home, ".claude", "plugins", "echosub"),
      versionFile: path.join(
        home,
        ".claude",
        "plugins",
        "echosub",
        ".claude-plugin",
        "plugin.json",
      ),
    },
    {
      id: "codex",
      label: "Codex (~/.agents)",
      kind: "skills",
      targetPath: path.join(home, ".agents", "skills"),
      scriptsPath: path.join(home, ".agents", "scripts"),
      versionFile: path.join(home, ".agents", "skills", "echosub-fast", ".echosub-version.json"),
    },
  ];
}

function inspectTarget(target, bundledVersion) {
  if (target.kind === "plugin") {
    const manifest = readJsonSafe(target.versionFile);
    const installed = manifest !== null;
    const installedVersion =
      installed && typeof manifest.version === "string" ? manifest.version : null;
    return {
      id: target.id,
      label: target.label,
      targetPath: target.targetPath,
      installed,
      installedVersion,
      outdated: Boolean(installed && installedVersion && installedVersion !== bundledVersion),
    };
  }

  const fastSkill = path.join(target.targetPath, "echosub-fast", "SKILL.md");
  const highSkill = path.join(target.targetPath, "echosub-high", "SKILL.md");
  const installed = fs.existsSync(fastSkill) && fs.existsSync(highSkill);
  const versionMeta = readJsonSafe(target.versionFile);
  const installedVersion =
    versionMeta && typeof versionMeta.version === "string" ? versionMeta.version : null;
  return {
    id: target.id,
    label: target.label,
    targetPath: target.targetPath,
    installed,
    installedVersion,
    outdated: Boolean(installed && installedVersion && installedVersion !== bundledVersion),
  };
}

function syncTarget(targetId) {
  const sourceDir = resolveBundledSkillsDir();
  if (!fs.existsSync(sourceDir)) {
    return { ok: false, targetId, error: `找不到隨附技能包：${sourceDir}` };
  }
  const target = getTargets().find((t) => t.id === targetId);
  if (!target) {
    return { ok: false, targetId, error: `不支援的目標平台：${targetId}` };
  }
  const bundledVersion = getBundledVersion(sourceDir);

  try {
    if (target.kind === "plugin") {
      copyDirFiltered(sourceDir, target.targetPath);
    } else {
      for (const skillName of ["echosub-fast", "echosub-high"]) {
        copyDirFiltered(
          path.join(sourceDir, "skills", skillName),
          path.join(target.targetPath, skillName),
        );
      }
      copyDirFiltered(path.join(sourceDir, "scripts"), target.scriptsPath);
      fs.writeFileSync(
        target.versionFile,
        JSON.stringify({ version: bundledVersion }, null, 2),
        "utf-8",
      );
    }
    return {
      ok: true,
      targetId: target.id,
      version: bundledVersion,
      targetPath: target.targetPath,
    };
  } catch (err) {
    return {
      ok: false,
      targetId: target.id,
      error: err instanceof Error ? err.message : String(err),
    };
  }
}

function getSkillsStatus() {
  const sourceDir = resolveBundledSkillsDir();
  const available = fs.existsSync(sourceDir);
  const bundledVersion = available ? getBundledVersion(sourceDir) : app.getVersion();
  return {
    available,
    bundledVersion,
    targets: getTargets().map((target) => inspectTarget(target, bundledVersion)),
  };
}

function registerSkillsSyncIpc() {
  ipcMain.handle("skills:getStatus", () => getSkillsStatus());
  ipcMain.handle("skills:sync", (_event, targetId) => syncTarget(String(targetId || "")));
}

module.exports = {
  registerSkillsSyncIpc,
  getSkillsStatus,
  syncTarget,
};
