const { app, BrowserWindow, dialog, ipcMain, shell } = require("electron");
const { spawn, execFileSync } = require("node:child_process");
const fs = require("node:fs");
const http = require("node:http");
const net = require("node:net");
const path = require("node:path");
const { registerUpdateIpc } = require("./update-check.cjs");
const { registerSkillsSyncIpc } = require("./skills-sync.cjs");

const API_HOST = "127.0.0.1";
/**
 * 桌面版後端的候選埠，依序嘗試。避開開發者常用的 8000；41735 是下方的靜態伺服器。
 * 變更時需同步 echosub-extension 的 manifest.json（host_permissions）與 background.js。
 */
const API_PORT_CANDIDATES = [41736, 41737, 41738, 41739, 41740];
/** 手動啟動的後端（pnpm backend）所用的埠：只沿用既有的 EchoSub，不在此啟動新後端。 */
const API_PORT_MANUAL = 8000;
/** 使用者以 ECHOSUB_API_PORT 明確指定時只用該埠，被佔用就報錯，不自動更換。 */
const API_PORT_OVERRIDE = parsePort(process.env.ECHOSUB_API_PORT);
const STATIC_PORT_PREFERRED = 41735;

const MEDIA_EXTENSIONS = new Set([
  ".mp4",
  ".webm",
  ".mkv",
  ".mov",
  ".m4v",
  ".avi",
  ".mp3",
  ".wav",
  ".m4a",
  ".flac",
  ".ogg",
  ".aac",
]);

const MIME_TYPES = {
  ".html": "text/html; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".mjs": "application/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".webp": "image/webp",
  ".ico": "image/x-icon",
  ".woff": "font/woff",
  ".woff2": "font/woff2",
};

let mainWindow = null;
let staticServer = null;
let backendProcess = null;
let backendManagedByApp = false;
let backendLogs = [];
let apiPort = API_PORT_OVERRIDE ?? API_PORT_CANDIDATES[0];

function parsePort(value) {
  const port = Number(value);
  return Number.isInteger(port) && port > 0 && port < 65536 ? port : null;
}

function apiBaseUrl() {
  return `http://${API_HOST}:${apiPort}`;
}
let pendingOpenFile = null;

function pushBackendLog(chunk) {
  const lines = String(chunk)
    .split(/\r?\n/)
    .map((line) => line.trimEnd())
    .filter(Boolean);
  if (lines.length === 0) return;
  backendLogs.push(...lines);
  if (backendLogs.length > 200) {
    backendLogs = backendLogs.slice(-200);
  }
}

/** 與後端 config.get_data_dir() 一致：存放 .env、echosub.db 與 backend.log。 */
function resolveDataDir() {
  const override = (process.env.ECHOSUB_DATA_DIR || "").trim();
  if (override) return override;
  if (process.platform === "win32") return path.join(app.getPath("appData"), "EchoSub");
  if (process.platform === "darwin") return path.join(app.getPath("home"), "Library", "Application Support", "EchoSub");
  const xdg = (process.env.XDG_DATA_HOME || "").trim();
  return path.join(xdg || path.join(app.getPath("home"), ".local", "share"), "echosub");
}

async function openLogFolder() {
  const dir = resolveDataDir();
  const logFile = path.join(dir, "backend.log");
  if (fs.existsSync(logFile)) {
    shell.showItemInFolder(logFile);
    return;
  }
  fs.mkdirSync(dir, { recursive: true });
  const err = await shell.openPath(dir);
  if (err) {
    dialog.showErrorBox("無法開啟 log 資料夾", `${dir}\n${err}`);
  }
}

function readRuntimeConfig() {
  const candidates = [
    path.join(__dirname, "runtime.json"),
    path.join(process.resourcesPath || "", "runtime.json"),
  ];
  for (const file of candidates) {
    try {
      if (file && fs.existsSync(file)) {
        return JSON.parse(fs.readFileSync(file, "utf-8"));
      }
    } catch {
      // ignore invalid config
    }
  }
  return {};
}

function resolveApiDir() {
  const runtimeCfg = readRuntimeConfig();
  const candidates = [
    process.env.ECHOSUB_API_DIR,
    runtimeCfg.apiDir,
    process.resourcesPath ? path.join(process.resourcesPath, "echosub-api") : null,
    path.resolve(__dirname, "..", "..", "echosub-api"),
    path.resolve(process.execPath, "..", "..", "..", "..", "echosub-api"),
    path.resolve(process.execPath, "..", "..", "echosub-api"),
    path.resolve(process.cwd(), "echosub-api"),
    path.resolve(process.cwd(), "..", "echosub-api"),
  ].filter(Boolean);

  for (const dir of candidates) {
    try {
      if (fs.existsSync(path.join(dir, "main.py"))) {
        return dir;
      }
    } catch {
      // ignore
    }
  }
  return null;
}

/** 發佈版隨附的 Python（scripts/build-python-runtime.mjs 產生），使用者不需自行安裝。 */
function bundledPythonPath() {
  if (!process.resourcesPath) return null;
  return process.platform === "win32"
    ? path.join(process.resourcesPath, "python", "python.exe")
    : path.join(process.resourcesPath, "python", "bin", "python3");
}

function resolvePythonExecutable(apiDir) {
  const runtimeCfg = readRuntimeConfig();
  const candidates = [
    process.env.ECHOSUB_PYTHON,
    runtimeCfg.pythonPath,
    bundledPythonPath(),
    process.env.PYTHON,
    apiDir ? path.join(apiDir, ".venv", "Scripts", "python.exe") : null,
    apiDir ? path.join(apiDir, "venv", "Scripts", "python.exe") : null,
    apiDir ? path.join(apiDir, ".venv", "bin", "python") : null,
    apiDir ? path.join(apiDir, "venv", "bin", "python") : null,
  ].filter(Boolean);

  for (const exe of candidates) {
    if (fs.existsSync(exe)) return exe;
  }
  return process.platform === "win32" ? "python" : "python3";
}

/** 確認埠上的服務真的是 EchoSub，而不只是「有東西回應 /health」。 */
function isEchoSubBackend(port, timeoutMs = 1200) {
  return new Promise((resolve) => {
    const req = http.get(`http://${API_HOST}:${port}/health`, (res) => {
      let body = "";
      res.setEncoding("utf-8");
      res.on("data", (chunk) => {
        body += chunk;
        if (body.length > 65536) req.destroy();
      });
      res.on("end", () => {
        try {
          const data = JSON.parse(body);
          // 0.9.0 以前的後端沒有 app 欄位，改以 EchoSub 特有的欄位組合辨識
          resolve(
            data?.app === "echosub" ||
              (data?.model_status !== undefined && data?.whisper_model !== undefined),
          );
        } catch {
          resolve(false);
        }
      });
    });
    // 整體時限：避免對方連線後一直不回應或持續傳資料
    const timer = setTimeout(() => req.destroy(), timeoutMs);
    req.on("error", () => resolve(false));
    req.on("close", () => {
      clearTimeout(timer);
      resolve(false);
    });
  });
}

function canConnect(port, timeoutMs = 500) {
  return new Promise((resolve) => {
    const socket = net.connect({ host: API_HOST, port });
    const finish = (result) => {
      socket.destroy();
      resolve(result);
    };
    socket.setTimeout(timeoutMs, () => finish(false));
    socket.once("connect", () => finish(true));
    socket.once("error", () => finish(false));
  });
}

function canListen(port) {
  return new Promise((resolve) => {
    const server = net.createServer();
    server.once("error", () => resolve(false));
    server.listen({ host: API_HOST, port, exclusive: true }, () => {
      server.close(() => resolve(true));
    });
  });
}

/**
 * Windows 上別的程式監聽 0.0.0.0 時，仍可能成功綁定 127.0.0.1 的同一個埠，
 * 所以要先確認連不上；再試著監聽，以排除系統保留的埠。
 */
async function isPortFree(port) {
  return !(await canConnect(port)) && (await canListen(port));
}

/** 優先沿用既有的 EchoSub 後端，否則找第一個可用的埠；全部被佔用時 port 為 null。 */
async function resolveBackendPort() {
  const startable = API_PORT_OVERRIDE ? [API_PORT_OVERRIDE] : API_PORT_CANDIDATES;
  const reusable = API_PORT_OVERRIDE ? startable : [...startable, API_PORT_MANUAL];

  const matches = await Promise.all(reusable.map((port) => isEchoSubBackend(port)));
  const existing = reusable.find((_port, index) => matches[index]);
  if (existing) return { port: existing, reused: true };

  for (const port of startable) {
    if (await isPortFree(port)) return { port, reused: false };
    pushBackendLog(`[EchoSub] 埠 ${port} 已被其他程式佔用`);
  }
  return { port: null, reused: false };
}

function reportPortsOccupied() {
  const message = API_PORT_OVERRIDE
    ? `ECHOSUB_API_PORT 指定的埠 ${API_PORT_OVERRIDE} 已被其他程式佔用。`
    : `後端可用的埠（${API_PORT_CANDIDATES[0]}–${API_PORT_CANDIDATES.at(-1)}）都已被其他程式佔用。`;
  pushBackendLog(`[EchoSub] 後端未啟動：${message}`);
  void dialog.showMessageBox({
    type: "error",
    title: "EchoSub 後端無法啟動",
    message,
    detail: API_PORT_OVERRIDE
      ? "請關閉佔用該埠的程式，或改用其他埠後重新開啟 EchoSub。"
      : "請關閉佔用的程式後按「重啟後端」，或以環境變數 ECHOSUB_API_PORT 指定其他埠。",
  });
}

async function ensureBackendRunning() {
  const { port, reused } = await resolveBackendPort();
  if (port === null) {
    reportPortsOccupied();
    return { started: false, reused: false, apiDir: resolveApiDir() };
  }
  apiPort = port;
  if (reused) {
    pushBackendLog(`[EchoSub] 已連線至既有的後端服務 ${apiBaseUrl()}`);
    return { started: false, reused: true, apiDir: resolveApiDir() };
  }

  const apiDir = resolveApiDir();
  if (!apiDir) {
    pushBackendLog("[EchoSub] 找不到 echosub-api 目錄，將以離線 / Demo 模式啟動");
    return { started: false, reused: false, apiDir: null };
  }

  const pythonExe = resolvePythonExecutable(apiDir);
  pushBackendLog(`[EchoSub] 正在背景啟動後端：${pythonExe} (cwd=${apiDir}, port=${apiPort})`);

  const env = {
    ...process.env,
    PYTHONIOENCODING: "utf-8",
    PYTHONUNBUFFERED: "1",
  };
  // 後端據此決定是否提供「安裝選用元件」，不能沿用外部環境的值
  delete env.ECHOSUB_BUNDLED_PYTHON;
  if (pythonExe === bundledPythonPath()) {
    // 與使用者電腦上的 Python 完全隔離，避免載入不相容的套件
    delete env.PYTHONHOME;
    delete env.PYTHONPATH;
    env.PYTHONNOUSERSITE = "1";
    env.ECHOSUB_BUNDLED_PYTHON = "1";
  }

  const child = spawn(
    pythonExe,
    ["-m", "uvicorn", "main:app", "--host", API_HOST, "--port", String(apiPort)],
    {
      cwd: apiDir,
      windowsHide: true,
      stdio: ["ignore", "pipe", "pipe"],
      env,
    },
  );

  backendProcess = child;
  backendManagedByApp = true;

  child.stdout?.on("data", (data) => pushBackendLog(data));
  child.stderr?.on("data", (data) => pushBackendLog(data));
  child.on("error", (err) => {
    pushBackendLog(`[EchoSub] 後端啟動失敗：${err.message}`);
  });
  child.on("exit", (code, signal) => {
    pushBackendLog(
      `[EchoSub] 後端進程已結束 (code=${code ?? "null"}, signal=${signal ?? "null"})`,
    );
    if (backendProcess === child) {
      backendProcess = null;
      backendManagedByApp = false;
    }
  });

  return { started: true, reused: false, apiDir };
}

function stopManagedBackend() {
  if (!backendManagedByApp || !backendProcess || backendProcess.exitCode !== null) {
    return;
  }
  const pid = backendProcess.pid;
  backendManagedByApp = false;
  backendProcess = null;

  try {
    if (process.platform === "win32" && pid) {
      execFileSync("taskkill", ["/pid", String(pid), "/T", "/F"], {
        windowsHide: true,
        stdio: "ignore",
      });
    } else if (pid) {
      process.kill(pid, "SIGTERM");
    }
  } catch {
    // ignore if already exited
  }
}

function findSiblingSrt(mediaFilePath) {
  if (!mediaFilePath) return null;
  const parsed = path.parse(mediaFilePath);
  const candidates = [
    path.join(parsed.dir, `${parsed.name}.srt`),
    path.join(parsed.dir, `${parsed.name}.zh-TW.srt`),
    path.join(parsed.dir, `${parsed.name}.bilingual.srt`),
    path.join(parsed.dir, `${parsed.name}.vtt`),
  ];

  for (const srtPath of candidates) {
    try {
      if (fs.existsSync(srtPath) && fs.statSync(srtPath).isFile()) {
        const content = fs.readFileSync(srtPath, "utf-8");
        return { filePath: srtPath, fileName: path.basename(srtPath), content };
      }
    } catch {
      // ignore unreadable files
    }
  }
  return null;
}

function extractMediaArgFromArgv(argv) {
  for (const arg of argv.slice(1)) {
    if (!arg || arg.startsWith("-")) continue;
    const ext = path.extname(arg).toLowerCase();
    if (MEDIA_EXTENSIONS.has(ext) && fs.existsSync(arg)) {
      return path.resolve(arg);
    }
  }
  return null;
}

function startStaticRendererServer(distDir) {
  return new Promise((resolve, reject) => {
    const server = http.createServer((req, res) => {
      const urlPath = decodeURIComponent((req.url || "/").split("?")[0]);
      const safeRel = urlPath === "/" ? "index.html" : urlPath.replace(/^\/+/, "");
      let filePath = path.resolve(distDir, safeRel);

      if (!filePath.startsWith(distDir) || !fs.existsSync(filePath) || fs.statSync(filePath).isDirectory()) {
        filePath = path.join(distDir, "index.html");
      }

      const ext = path.extname(filePath).toLowerCase();
      res.writeHead(200, {
        "Content-Type": MIME_TYPES[ext] || "application/octet-stream",
        "Cache-Control": "no-cache",
      });
      fs.createReadStream(filePath).pipe(res);
    });

    const onListen = () => {
      const addr = server.address();
      staticServer = server;
      resolve(`http://${API_HOST}:${addr.port}`);
    };

    server.once("error", (err) => {
      if (err.code === "EADDRINUSE") {
        server.listen(0, API_HOST, onListen);
      } else {
        reject(err);
      }
    });

    server.listen(STATIC_PORT_PREFERRED, API_HOST, onListen);
  });
}

function resolveAppIcon() {
  const rawCandidates = [
    path.resolve(__dirname, "..", "build", "icon.ico"),
    path.resolve(__dirname, "..", "build", "icon.png"),
  ];
  const candidates = [
    ...rawCandidates.map((file) =>
      file.replace(/app\.asar(?!\.unpacked)/, "app.asar.unpacked"),
    ),
    ...rawCandidates,
  ];
  for (const file of candidates) {
    if (fs.existsSync(file)) return file;
  }
  return undefined;
}

async function createMainWindow() {
  const isMac = process.platform === "darwin";

  mainWindow = new BrowserWindow({
    width: 1440,
    height: 900,
    minWidth: 960,
    minHeight: 640,
    backgroundColor: "#181a24",
    autoHideMenuBar: true,
    titleBarStyle: isMac ? "hiddenInset" : "hidden",
    ...(isMac
      ? {}
      : {
          titleBarOverlay: {
            color: "#181a24",
            symbolColor: "#c8cce0",
            height: 40,
          },
        }),
    icon: resolveAppIcon(),
    title: "EchoSub — 本地雙語字幕劇院",
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false,
    },
  });

  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//i.test(url)) {
      void shell.openExternal(url);
    }
    return { action: "deny" };
  });

  const devUrl = process.env.ECHOSUB_DEV_URL;
  if (devUrl) {
    await mainWindow.loadURL(devUrl);
  } else {
    const distDir = path.resolve(__dirname, "..", "dist");
    const localUrl = await startStaticRendererServer(distDir);
    await mainWindow.loadURL(localUrl);
  }

  mainWindow.webContents.on("did-finish-load", () => {
    if (pendingOpenFile && mainWindow && !mainWindow.isDestroyed()) {
      const filePath = pendingOpenFile;
      pendingOpenFile = null;
      mainWindow.webContents.send("echosub:open-media-file", {
        filePath,
        fileName: path.basename(filePath),
        siblingSrt: findSiblingSrt(filePath),
      });
    }
  });

  mainWindow.on("closed", () => {
    mainWindow = null;
  });
}

function registerIpcHandlers() {
  // preload 在頁面載入時同步取得實際埠號
  ipcMain.on("backend:getApiUrl", (event) => {
    event.returnValue = apiBaseUrl();
  });

  ipcMain.handle("dialog:openMedia", async () => {
    if (!mainWindow) return null;
    const result = await dialog.showOpenDialog(mainWindow, {
      title: "選擇本地影片或音檔",
      properties: ["openFile"],
      filters: [
        {
          name: "影音檔案",
          extensions: [
            "mp4",
            "webm",
            "mkv",
            "mov",
            "m4v",
            "avi",
            "mp3",
            "wav",
            "m4a",
            "flac",
            "ogg",
            "aac",
          ],
        },
        { name: "所有檔案", extensions: ["*"] },
      ],
    });
    if (result.canceled || result.filePaths.length === 0) return null;
    const filePath = result.filePaths[0];
    return {
      filePath,
      fileName: path.basename(filePath),
      siblingSrt: findSiblingSrt(filePath),
    };
  });

  ipcMain.handle("dialog:openMediaMultiple", async () => {
    if (!mainWindow) return [];
    const result = await dialog.showOpenDialog(mainWindow, {
      title: "選擇多個影音檔案加入佇列",
      properties: ["openFile", "multiSelections"],
      filters: [
        {
          name: "影音檔案",
          extensions: [
            "mp4",
            "webm",
            "mkv",
            "mov",
            "m4v",
            "avi",
            "mp3",
            "wav",
            "m4a",
            "flac",
            "ogg",
            "aac",
          ],
        },
        { name: "所有檔案", extensions: ["*"] },
      ],
    });
    if (result.canceled) return [];
    return result.filePaths || [];
  });

  ipcMain.handle("dialog:openSrt", async () => {
    if (!mainWindow) return null;
    const result = await dialog.showOpenDialog(mainWindow, {
      title: "選擇字幕檔（.srt / .vtt）",
      properties: ["openFile"],
      filters: [
        { name: "字幕檔案", extensions: ["srt", "vtt"] },
        { name: "所有檔案", extensions: ["*"] },
      ],
    });
    if (result.canceled || result.filePaths.length === 0) return null;
    const filePath = result.filePaths[0];
    const content = fs.readFileSync(filePath, "utf-8");
    return {
      filePath,
      fileName: path.basename(filePath),
      content,
    };
  });

  ipcMain.handle("dialog:saveSrt", async (_event, { defaultPath, content }) => {
    if (!mainWindow) return { saved: false };
    const result = await dialog.showSaveDialog(mainWindow, {
      title: "儲存雙語字幕（.srt）",
      defaultPath: defaultPath || "echosub-bilingual.srt",
      filters: [{ name: "SRT 字幕", extensions: ["srt"] }],
    });
    if (result.canceled || !result.filePath) {
      return { saved: false };
    }
    fs.writeFileSync(result.filePath, content, "utf-8");
    return { saved: true, filePath: result.filePath };
  });

  ipcMain.handle(
    "dialog:saveFile",
    async (_event, { title, defaultPath, content, filters }) => {
      if (!mainWindow) return { saved: false };
      const result = await dialog.showSaveDialog(mainWindow, {
        title: title || "另存新檔",
        defaultPath: defaultPath || "echosub-export.txt",
        filters: Array.isArray(filters) && filters.length > 0 ? filters : undefined,
      });
      if (result.canceled || !result.filePath) {
        return { saved: false };
      }
      fs.writeFileSync(result.filePath, content, "utf-8");
      return { saved: true, filePath: result.filePath };
    },
  );

  ipcMain.handle("fs:readSiblingSrt", async (_event, mediaFilePath) => {
    return findSiblingSrt(mediaFilePath);
  });

  ipcMain.handle("backend:getInfo", async () => {
    const healthy = await isEchoSubBackend(apiPort, 800);
    return {
      apiUrl: apiBaseUrl(),
      healthy,
      managedByApp: backendManagedByApp,
      apiDir: resolveApiDir(),
      recentLogs: backendLogs.slice(-40),
    };
  });

  ipcMain.handle("backend:restart", async () => {
    stopManagedBackend();
    await new Promise((r) => setTimeout(r, 400));
    const previousUrl = apiBaseUrl();
    const res = await ensureBackendRunning();
    const apiUrl = apiBaseUrl();
    if (apiUrl !== previousUrl) {
      // 埠號變了：重新載入頁面，讓前端改用新位址
      mainWindow?.webContents.reload();
    }
    return { ...res, apiUrl };
  });

  ipcMain.handle("shell:openLogFolder", async () => {
    await openLogFolder();
  });

  ipcMain.handle("shell:openExternal", async (_event, url) => {
    if (typeof url === "string" && /^https?:\/\//i.test(url)) {
      await shell.openExternal(url);
    }
  });
}

if (process.platform === "win32") {
  app.setAppUserModelId("com.echosub.desktop");
}

const gotSingleInstanceLock = app.requestSingleInstanceLock();
if (!gotSingleInstanceLock) {
  app.quit();
} else {
  pendingOpenFile = extractMediaArgFromArgv(process.argv);

  app.on("second-instance", (_event, argv) => {
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.focus();
      const incoming = extractMediaArgFromArgv(argv);
      if (incoming) {
        mainWindow.webContents.send("echosub:open-media-file", {
          filePath: incoming,
          fileName: path.basename(incoming),
          siblingSrt: findSiblingSrt(incoming),
        });
      }
    }
  });

/**
 * 打包版啟動時在資料目錄寫入 install.json，供代理技能定位內建 Python、後端與版本。
 * 檔案只含路徑與版本，不含任何使用者設定或金鑰。
 */
function writeInstallManifest() {
  if (!app.isPackaged) return;
  try {
    const dir = resolveDataDir();
    fs.mkdirSync(dir, { recursive: true });
    const payload = {
      version: app.getVersion(),
      exePath: app.getPath("exe"),
      apiDir: resolveApiDir() || path.join(process.resourcesPath, "echosub-api"),
      pythonPath: bundledPythonPath(),
      updatedAt: new Date().toISOString(),
    };
    const target = path.join(dir, "install.json");
    const tmp = path.join(dir, `install.${process.pid}.tmp`);
    fs.writeFileSync(tmp, JSON.stringify(payload, null, 2), "utf-8");
    fs.renameSync(tmp, target);
  } catch (err) {
    pushBackendLog(
      `[EchoSub] 寫入 install.json 失敗：${err instanceof Error ? err.message : String(err)}`,
    );
  }
}

  app.whenReady().then(async () => {
    registerIpcHandlers();
    registerUpdateIpc();
    registerSkillsSyncIpc();
    // 先決定埠號再開視窗（只等選埠，不等後端啟動完成）
    await ensureBackendRunning();
    await createMainWindow();
    writeInstallManifest();
  });

  app.on("before-quit", () => {
    stopManagedBackend();
    if (staticServer) {
      try {
        staticServer.close();
      } catch {
        // ignore
      }
      staticServer = null;
    }
  });

  app.on("window-all-closed", () => {
    if (process.platform !== "darwin") {
      app.quit();
    }
  });
}
