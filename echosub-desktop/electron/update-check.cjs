/**
 * 新版提示：向 GitHub 查詢最新正式版，只提示、不自動下載。
 * 只能 require `electron` 與 `node:*`（打包規範）。
 */
const { app, ipcMain } = require("electron");
const fs = require("node:fs");
const path = require("node:path");

const RELEASES_REPO = "lanceden/EchoSub";
const LATEST_API = `https://api.github.com/repos/${RELEASES_REPO}/releases/latest`;
const RELEASE_PAGE_PREFIX = `https://github.com/${RELEASES_REPO}/`;
const REQUEST_TIMEOUT_MS = 8000;

/** 解析 SemVer（只取比較需要的部分）；無法解析時回傳 null。 */
function parseVersion(text) {
  const m = /^v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+.*)?$/.exec(
    String(text ?? "").trim(),
  );
  if (!m) return null;
  return {
    core: [Number(m[1]), Number(m[2]), Number(m[3])],
    pre: m[4] ? m[4].split(".") : [],
  };
}

/** 依 SemVer 比較：a 較新回傳正數，相同回傳 0，a 較舊回傳負數。 */
function compareVersions(a, b) {
  for (let i = 0; i < 3; i += 1) {
    if (a.core[i] !== b.core[i]) return a.core[i] - b.core[i];
  }
  // 沒有預發佈標記的版本，比同號碼的預發佈版新
  if (a.pre.length === 0 || b.pre.length === 0) {
    return b.pre.length - a.pre.length;
  }
  const len = Math.max(a.pre.length, b.pre.length);
  for (let i = 0; i < len; i += 1) {
    const x = a.pre[i];
    const y = b.pre[i];
    if (x === undefined) return -1;
    if (y === undefined) return 1;
    const xNum = /^\d+$/.test(x);
    const yNum = /^\d+$/.test(y);
    if (xNum && yNum) {
      if (Number(x) !== Number(y)) return Number(x) - Number(y);
    } else if (xNum !== yNum) {
      return xNum ? -1 : 1;
    } else if (x !== y) {
      return x < y ? -1 : 1;
    }
  }
  return 0;
}

function prefsPath() {
  return path.join(app.getPath("userData"), "update-prefs.json");
}

/** 讀偏好；檔案不存在或損毀時用預設值（預設開啟自動檢查）。 */
function readPrefs() {
  const defaults = { enabled: true, skippedVersion: null };
  try {
    const raw = JSON.parse(fs.readFileSync(prefsPath(), "utf-8"));
    return {
      enabled: raw.enabled !== false,
      skippedVersion:
        typeof raw.skippedVersion === "string" ? raw.skippedVersion : null,
    };
  } catch {
    return defaults;
  }
}

function writePrefs(prefs) {
  try {
    fs.mkdirSync(path.dirname(prefsPath()), { recursive: true });
    fs.writeFileSync(prefsPath(), JSON.stringify(prefs), "utf-8");
  } catch {
    // 寫不進去只代表偏好不會保留，不影響使用
  }
}

/**
 * 查詢最新正式版。`latest` 端點不含 draft 與 pre-release，所以 RC 不會被推給使用者。
 * 失敗時回傳 `{ status: "error" }`，由前端決定要不要顯示。
 */
async function checkForUpdate() {
  const currentVersion = app.getVersion();
  const current = parseVersion(currentVersion);
  try {
    const res = await fetch(LATEST_API, {
      headers: {
        Accept: "application/vnd.github+json",
        "User-Agent": `EchoSub-Desktop/${currentVersion}`,
      },
      signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
    });
    if (!res.ok) return { status: "error", currentVersion };
    const release = await res.json();
    const latest = parseVersion(release?.tag_name);
    if (!current || !latest) return { status: "error", currentVersion };
    const latestVersion = String(release.tag_name).replace(/^v/, "");
    const page =
      typeof release.html_url === "string" &&
      release.html_url.startsWith(RELEASE_PAGE_PREFIX)
        ? release.html_url
        : `${RELEASE_PAGE_PREFIX}releases/latest`;
    return {
      status: compareVersions(latest, current) > 0 ? "available" : "latest",
      currentVersion,
      latestVersion,
      url: page,
    };
  } catch {
    return { status: "error", currentVersion };
  }
}

function registerUpdateIpc() {
  ipcMain.handle("update:getPrefs", () => ({
    ...readPrefs(),
    currentVersion: app.getVersion(),
  }));

  ipcMain.handle("update:setEnabled", (_event, enabled) => {
    writePrefs({ ...readPrefs(), enabled: Boolean(enabled) });
  });

  ipcMain.handle("update:skipVersion", (_event, version) => {
    if (typeof version === "string") {
      writePrefs({ ...readPrefs(), skippedVersion: version });
    }
  });

  ipcMain.handle("update:check", () => checkForUpdate());
}

module.exports = { registerUpdateIpc, parseVersion, compareVersions };
