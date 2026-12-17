#!/usr/bin/env node
/**
 * EchoSub 桌面版驗證 helper（零依賴，Node 22+）。用法見同目錄 SKILL.md。
 */
import { spawn, spawnSync } from "node:child_process";
import {
  appendFileSync, cpSync, existsSync, mkdirSync, openSync, readFileSync, rmSync, writeFileSync,
} from "node:fs";
import http from "node:http";
import net from "node:net";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const SELF = fileURLToPath(import.meta.url);
const REPO = path.resolve(path.dirname(SELF), "..", "..", "..");
const RUNS = path.join(REPO, ".verify-runs");
const CURRENT = path.join(RUNS, "current");
const DESKTOP = path.join(REPO, "echosub-desktop");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const argv = process.argv.slice(2);
const flag = (name) => {
  const i = argv.indexOf(name);
  if (i === -1) return undefined;
  const [, value] = argv.splice(i, 2);
  return value;
};
const toggle = (name) => {
  const i = argv.indexOf(name);
  if (i !== -1) argv.splice(i, 1);
  return i !== -1;
};

// ---------- 狀態 ----------

function loadState() {
  if (!existsSync(CURRENT)) throw new Error("沒有進行中的實例，先執行 up");
  const id = readFileSync(CURRENT, "utf8").trim();
  return JSON.parse(readFileSync(path.join(RUNS, id, "state.json"), "utf8"));
}
const log = (state, line) =>
  appendFileSync(path.join(state.evidence, "actions.log"), `${new Date().toISOString()} ${line}\n`);

/** 只認命令列含本次 run 目錄的 PID，避免 PID 被回收後誤殺別的程序。 */
function ownsPid(pid, runDir) {
  const res = spawnSync("powershell", ["-NoProfile", "-Command",
    `(Get-CimInstance Win32_Process -Filter "ProcessId=${Number(pid)}").CommandLine`], { encoding: "utf8" });
  return res.stdout.toLowerCase().includes(path.basename(runDir).toLowerCase());
}

const freePort = () => new Promise((resolve, reject) => {
  const server = net.createServer();
  server.once("error", reject);
  server.listen(0, "127.0.0.1", () => {
    const { port } = server.address();
    server.close(() => resolve(port));
  });
});

async function getJson(url) {
  const res = await fetch(url, { signal: AbortSignal.timeout(5000) });
  if (!res.ok) throw new Error(`${url} 回傳 HTTP ${res.status}`);
  return res.json();
}

// ---------- 假的 OpenAI 相容端點 ----------

function fakeLlm(port, delayMs) {
  http.createServer((req, res) => {
    let body = "";
    req.setEncoding("utf8");
    req.on("data", (c) => (body += c));
    req.on("end", () => {
      console.log(`${new Date().toISOString()} ${req.method} ${req.url} ${body}`);
      const send = (data) => {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify(data));
      };
      if (req.url.startsWith("/v1/models")) {
        return send({ object: "list", data: [{ id: "verify-fake", object: "model" }] });
      }
      const prompt = JSON.parse(body || "{}").messages?.at(-1)?.content ?? "";
      const line = prompt.includes("Target line: ")
        ? prompt.split("Target line: ").at(-1)
        : prompt.split("\n\n").at(-1);
      setTimeout(() => send({
        id: "verify", object: "chat.completion", created: 0, model: "verify-fake",
        choices: [{ index: 0, finish_reason: "stop", message: { role: "assistant", content: `【假譯】${line.trim()}` } }],
      }), delayMs);
    });
  }).listen(port, "127.0.0.1", () => console.log(`fake llm on ${port}`));
}

// ---------- 啟動 ----------

function findPython() {
  let runtime = {};
  try {
    runtime = JSON.parse(readFileSync(path.join(DESKTOP, "electron", "runtime.json"), "utf8"));
  } catch { /* 沒有 runtime.json */ }
  const candidates = [
    process.env.VERIFY_PYTHON,
    path.join(DESKTOP, "python-runtime", "python", "python.exe"),
    runtime.pythonPath,
    "python",
  ].filter(Boolean);
  for (const exe of candidates) {
    const res = spawnSync(exe, ["-c", "import fastapi, uvicorn, openai, opencc, multipart, pydantic_settings"]);
    if (res.status === 0) return exe;
  }
  throw new Error(`找不到裝有後端依賴的 Python，試過：${candidates.join(", ")}（可用 VERIFY_PYTHON 指定，或先 pnpm --filter echosub-desktop build:python）`);
}

function cleanEnv() {
  const drop = /^(echosub_|python|openai_|anthropic_|gemini_|translator_|whisper_|local_|high_quality_|preload_|source_lang|target_lang|auto_summary|cors_|opencc_|electron_run_as_node|virtual_env)|_translation_quality$/i;
  return Object.fromEntries(Object.entries(process.env).filter(([k]) => !drop.test(k)));
}

function spawnDetached(exe, args, env, logFile) {
  const out = openSync(logFile, "a");
  const child = spawn(exe, args, { env, detached: true, stdio: ["ignore", out, out], windowsHide: false });
  child.unref();
  return child.pid;
}

async function up() {
  if (existsSync(CURRENT)) {
    const prev = loadState();
    if (ownsPid(prev.electronPid, prev.runDir) || ownsPid(prev.llmPid, prev.runDir)) {
      throw new Error(`已有實例在跑（${prev.id}），先執行 down`);
    }
    rmSync(CURRENT);
  }
  const noBuild = toggle("--no-build");
  const delayMs = Number(flag("--llm-delay") ?? 300);
  const python = findPython();
  if (!noBuild) {
    const build = spawnSync("pnpm", ["--filter", "echosub-desktop", "build:renderer"], { cwd: REPO, stdio: "inherit", shell: true });
    if (build.status !== 0) throw new Error("build:renderer 失敗");
  }

  const id = new Date().toISOString().replace(/[:.]/g, "-");
  const runDir = path.join(RUNS, id);
  const [dataDir, profile, apiDir, evidence] = ["data", "profile", "api", "evidence"].map((d) => path.join(runDir, d));
  for (const dir of [dataDir, profile, evidence]) mkdirSync(dir, { recursive: true });
  writeFileSync(path.join(RUNS, ".gitignore"), "*\n");

  // 後端跑在副本上：原目錄的 .env / echosub.db / .jobs_cache 會被自動遷移進資料目錄
  const source = path.join(REPO, "echosub-api");
  cpSync(source, apiDir, {
    recursive: true,
    filter: (src) => !/^(\.env|.*\.db(-wal|-shm)?|\.jobs_cache|__pycache__|\.pytest_cache|\.venv|venv|tests)$/.test(path.basename(src)),
  });

  const [llmPort, apiPort, cdpPort] = [await freePort(), await freePort(), await freePort()];
  writeFileSync(path.join(dataDir, ".env"), [
    "TRANSLATOR_BACKEND=openai",
    `OPENAI_BASE_URL=http://127.0.0.1:${llmPort}/v1`,
    "OPENAI_API_KEY=verify-only",
    "OPENAI_MODEL=verify-fake",
    "ONLINE_TRANSLATION_QUALITY=fast",
    "LOCAL_TRANSLATION_QUALITY=fast",
    "SRT_TRANSLATION_QUALITY=fast",
    "PRELOAD_ON_STARTUP=false",
    "",
  ].join("\n"));

  const state = { id, runDir, dataDir, profile, apiDir, evidence, llmPort, apiPort, cdpPort, python };
  const save = () => {
    writeFileSync(path.join(runDir, "state.json"), JSON.stringify(state, null, 2));
    writeFileSync(CURRENT, id);
  };
  state.llmPid = spawnDetached(process.execPath, [SELF, "fake-llm", String(llmPort), String(delayMs), runDir], cleanEnv(), path.join(evidence, "fake-llm.log"));
  save();

  state.electron = createRequire(path.join(DESKTOP, "package.json"))("electron");
  state.env = {
    ECHOSUB_DATA_DIR: dataDir, ECHOSUB_API_DIR: apiDir, ECHOSUB_API_PORT: String(apiPort),
    ECHOSUB_PYTHON: python, PYTHONNOUSERSITE: "1",
    // 保險：任何路徑誤觸 Whisper 或本地模型時，直接失敗而不是下載數 GB 權重
    HF_HUB_OFFLINE: "1",
  };
  state.electronPid = spawnDetached(state.electron,
    [DESKTOP, `--remote-debugging-port=${cdpPort}`, `--user-data-dir=${profile}`],
    { ...cleanEnv(), ...state.env }, path.join(evidence, "electron.log"));
  save();

  const deadline = Date.now() + 60_000;
  let last = "";
  while (Date.now() < deadline) {
    await sleep(700);
    try {
      const health = await getJson(`http://127.0.0.1:${apiPort}/health`);
      const body = await evaluate(state, "document.body.innerText");
      if (health.app === "echosub" && !body.includes("正在連線本地後端")) {
        log(state, `up ${id}`);
        console.log(`ready ${id}\nevidence: ${evidence}\napi: http://127.0.0.1:${apiPort}  cdp: ${cdpPort}`);
        return;
      }
    } catch (error) {
      last = error.message;
    }
  }
  throw new Error(`60 秒內未就緒（${last}）。看 ${evidence} 與 ${path.join(dataDir, "backend.log")}，然後執行 down`);
}

async function down() {
  const state = loadState();
  log(state, "down");
  for (const pid of [state.electronPid, state.llmPid]) {
    if (ownsPid(pid, state.runDir)) spawnSync("taskkill", ["/pid", String(pid), "/T", "/F"], { stdio: "ignore" });
  }
  await sleep(1500);
  const backendLog = path.join(state.dataDir, "backend.log");
  if (existsSync(backendLog)) cpSync(backendLog, path.join(state.evidence, "backend.log"));
  const left = [];
  for (const dir of [state.dataDir, state.profile, state.apiDir, path.join(state.runDir, "media")]) {
    try {
      rmSync(dir, { recursive: true, force: true, maxRetries: 10, retryDelay: 500 });
    } catch {
      left.push(dir);
    }
  }
  const alive = listeners([state.apiPort, state.cdpPort, state.llmPort]);
  if (alive.length) {
    console.error(`✗ 仍有程序在監聽本次的埠：${alive.join(", ")}`);
    process.exitCode = 1;
  }
  rmSync(CURRENT);
  if (left.length) console.log(`清不掉（仍被佔用）：${left.join(", ")}`);
  console.log(`stopped. evidence kept: ${state.evidence}`);
}

async function doctor() {
  const state = loadState();
  const rows = [];
  const check = async (name, fn) => {
    try {
      const detail = await fn();
      rows.push(`ok    ${name}${detail ? `：${detail}` : ""}`);
    } catch (error) {
      rows.push(`FAIL  ${name}：${error.message}`);
      process.exitCode = 1;
    }
  };
  const assert = (cond, msg) => { if (!cond) throw new Error(msg); };
  await check("Electron 是本次啟動的", () => assert(ownsPid(state.electronPid, state.runDir), "程序不在"));
  await check("假翻譯端點是本次啟動的", () => assert(ownsPid(state.llmPid, state.runDir), "程序不在"));
  await check("後端是 EchoSub 且用假端點", async () => {
    const h = await getJson(`http://127.0.0.1:${state.apiPort}/health`);
    assert(h.app === "echosub" && h.model === "verify-fake" && h.configured, JSON.stringify(h));
    return `port ${state.apiPort}`;
  });
  await check("後端埠的持有者在本次 run 內", () => {
    const res = spawnSync("powershell", ["-NoProfile", "-Command",
      `(Get-NetTCPConnection -LocalPort ${state.apiPort} -State Listen).OwningProcess`], { encoding: "utf8" });
    const owner = Number(res.stdout.trim().split(/\s+/)[0]);
    assert(isOwnBackend(owner, state), `PID ${owner} 不是本次啟動的後端`);
    return `PID ${owner}`;
  });
  await check("renderer 指向本次後端", async () => {
    const url = await evaluate(state, "window.echosubDesktop.apiUrl");
    assert(url === `http://127.0.0.1:${state.apiPort}`, url);
    return url;
  });
  console.log(rows.join("\n"));
}

function isOwnBackend(pid, state) {
  if (!pid) return false;
  const res = spawnSync("powershell", ["-NoProfile", "-Command",
    `$p = Get-CimInstance Win32_Process -Filter "ProcessId=${Number(pid)}"; "$($p.ParentProcessId)|$($p.CommandLine)"`], { encoding: "utf8" });
  const [parent, commandLine = ""] = res.stdout.trim().split("|");
  return Number(parent) === state.electronPid && commandLine.includes(`--port ${state.apiPort}`);
}

/** 回傳仍在監聽指定埠的 PID。 */
function listeners(ports) {
  const res = spawnSync("powershell", ["-NoProfile", "-Command",
    `Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object LocalPort -in ${ports.join(",")} | ForEach-Object { "$($_.LocalPort)=PID $($_.OwningProcess)" }`], { encoding: "utf8" });
  return res.stdout.trim().split(/\r?\n/).filter(Boolean);
}

// ---------- CDP ----------

async function withPage(state, fn) {
  const targets = await getJson(`http://127.0.0.1:${state.cdpPort}/json/list`);
  const page = targets.find((t) => t.type === "page" && t.url.startsWith("http://127.0.0.1"));
  if (!page) throw new Error("找不到 renderer 頁面");
  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    ws.onopen = resolve;
    ws.onerror = () => reject(new Error("CDP 連線失敗"));
  });
  let seq = 0;
  const pending = new Map();
  ws.onmessage = (event) => {
    const msg = JSON.parse(event.data);
    const waiter = pending.get(msg.id);
    if (!waiter) return;
    pending.delete(msg.id);
    msg.error ? waiter.reject(new Error(msg.error.message)) : waiter.resolve(msg.result);
  };
  const send = (method, params = {}) => new Promise((resolve, reject) => {
    pending.set(++seq, { resolve, reject });
    ws.send(JSON.stringify({ id: seq, method, params }));
  });
  try {
    return await fn(send);
  } finally {
    ws.close();
  }
}

async function run(send, expression) {
  const res = await send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
  if (res.exceptionDetails) throw new Error(res.exceptionDetails.exception?.description ?? res.exceptionDetails.text);
  return res.result.value;
}
const evaluate = (state, expression) => withPage(state, (send) => run(send, expression));

/** 依 aria-label / 文字 / title 找可見的互動元素，回傳中心座標。完全相符優先於包含。 */
const LOCATE = (needle, nth) => `(() => {
  const needle = ${JSON.stringify(needle)};
  const all = [...document.querySelectorAll('button,[role="button"],a,input,textarea,select')]
    .filter(el => el.checkVisibility({ visibilityProperty: true }) && el.getBoundingClientRect().width > 0);
  const names = el => [el.getAttribute('aria-label'), el.innerText?.trim(), el.getAttribute('title'), el.getAttribute('placeholder')].filter(Boolean);
  let hits = all.filter(el => names(el).some(n => n === needle));
  if (!hits.length) hits = all.filter(el => names(el).some(n => n.includes(needle)));
  const nth = ${JSON.stringify(nth ?? null)};
  if (nth !== null) hits = hits.slice(nth - 1, nth);
  if (hits.length !== 1) return { error: hits.length + ' 個元素符合 ' + needle + '：' + hits.map(el => names(el)[0]).join(' | ') };
  const el = hits[0];
  if (el.disabled) return { error: needle + ' 目前是 disabled' };
  el.scrollIntoView({ block: 'center' });
  const r = el.getBoundingClientRect();
  const x = r.x + r.width / 2, y = r.y + r.height / 2;
  const top = document.elementFromPoint(x, y);
  if (!el.contains(top)) return { error: needle + ' 被其他元素蓋住或無法點擊' };
  return { x, y };
})()`;

async function clickOn(send, needle, nth) {
  const at = await run(send, LOCATE(needle, nth));
  if (at.error) throw new Error(at.error);
  await send("Input.dispatchMouseEvent", { type: "mouseMoved", x: at.x, y: at.y });
  for (const type of ["mousePressed", "mouseReleased"]) {
    await send("Input.dispatchMouseEvent", { type, x: at.x, y: at.y, button: "left", clickCount: 1 });
  }
}

const KEYS = { ArrowLeft: 37, ArrowRight: 39, Enter: 13, Escape: 27 };

async function drive(command, args) {
  const state = loadState();
  log(state, `${command} ${args.join(" ")}`);
  switch (command) {
    case "click": {
      const nth = args[1] === "--nth" ? Number(args[2]) : undefined;
      return withPage(state, (send) => clickOn(send, args[0], nth));
    }
    case "fill":
      return withPage(state, async (send) => {
        await clickOn(send, args[0]);
        await run(send, "document.activeElement.select?.()");
        await send("Input.insertText", { text: args[1] });
      });
    case "type":
      // 取代目前聚焦欄位中選取的文字（先用 eval 聚焦並 select()）
      return withPage(state, (send) => send("Input.insertText", { text: args[0] }));
    case "key": {
      const key = args[0];
      const extra = KEYS[key] ? { windowsVirtualKeyCode: KEYS[key] } : { text: key };
      return withPage(state, async (send) => {
        await send("Input.dispatchKeyEvent", { type: "keyDown", key, ...extra });
        await send("Input.dispatchKeyEvent", { type: "keyUp", key });
      });
    }
    case "drop": {
      const file = path.resolve(args[0]);
      if (!existsSync(file)) throw new Error(`檔案不存在：${file}`);
      // 拖放影音檔一律啟動 Whisper（即使旁邊有 .srt），驗證時不允許
      if (!/\.(srt|vtt)$/i.test(file)) throw new Error("drop 只接受字幕檔；影音檔請用 open（需同名 .srt）");
      return withPage(state, async (send) => {
        // 落點選上方來源列：畫面中央是 YouTube iframe，跨來源框架會吃掉拖放事件
        const size = await run(send, "(() => { const r = document.querySelector('main section').getBoundingClientRect(); return { x: r.x + r.width / 2, y: r.y + r.height / 2 }; })()");
        const data = { items: [], files: [file], dragOperationsMask: 1 };
        for (const type of ["dragEnter", "dragOver", "drop"]) {
          await send("Input.dispatchDragEvent", { type, ...size, data });
        }
      });
    }
    case "open": {
      // 走 second-instance：等同在檔案總管對影片按「以 EchoSub 開啟」
      const file = path.resolve(args[0]);
      if (!existsSync(file)) throw new Error(`檔案不存在：${file}`);
      const { dir, name } = path.parse(file);
      if (!existsSync(path.join(dir, name + ".srt"))) throw new Error("沒有同名 .srt 的影音檔會啟動 Whisper，拒絕開啟");
      spawnSync(state.electron, [DESKTOP, `--user-data-dir=${state.profile}`, file], { env: { ...cleanEnv(), ...state.env }, timeout: 20_000 });
      return;
    }
    case "media": {
      // 10 秒靜音 WAV 加同名字幕，供 open 使用；隨 down 一起刪除
      const dir = path.join(state.runDir, "media");
      mkdirSync(dir, { recursive: true });
      const data = 8000 * 2 * 10;
      const wav = Buffer.alloc(44 + data);
      wav.write("RIFF", 0); wav.writeUInt32LE(36 + data, 4); wav.write("WAVEfmt ", 8);
      wav.writeUInt32LE(16, 16); wav.writeUInt16LE(1, 20); wav.writeUInt16LE(1, 22);
      wav.writeUInt32LE(8000, 24); wav.writeUInt32LE(16000, 28); wav.writeUInt16LE(2, 32); wav.writeUInt16LE(16, 34);
      wav.write("data", 36); wav.writeUInt32LE(data, 40);
      writeFileSync(path.join(dir, "clip.wav"), wav);
      cpSync(path.join(path.dirname(SELF), "fixtures", "three-lines.srt"), path.join(dir, "clip.srt"));
      return console.log(path.join(dir, "clip.wav"));
    }
    case "wait": {
      const needle = args[0];
      const deadline = Date.now() + Number(args[1] ?? 30) * 1000;
      while (Date.now() < deadline) {
        if ((await evaluate(state, "document.body.innerText")).includes(needle)) {
          log(state, `seen ${needle}`);
          return;
        }
        await sleep(300);
      }
      throw new Error(`逾時，畫面上沒有出現：${needle}`);
    }
    case "text":
      return console.log(await evaluate(state, "document.body.innerText"));
    case "eval":
      return console.log(JSON.stringify(await evaluate(state, args[0]), null, 2));
    case "shot": {
      const file = path.join(state.evidence, `${args[0]}.png`);
      await withPage(state, async (send) => {
        const { data } = await send("Page.captureScreenshot", { format: "png" });
        writeFileSync(file, Buffer.from(data, "base64"));
      });
      return console.log(file);
    }
    case "api": {
      const data = await getJson(`http://127.0.0.1:${state.apiPort}${args[0].replace(/^\/?/, "/")}`);
      const json = JSON.stringify(data, null, 2);
      if (args[1]) writeFileSync(path.join(state.evidence, `${args[1]}.json`), json);
      return console.log(json);
    }
    default:
      throw new Error(`未知指令：${command}`);
  }
}

// ---------- 入口 ----------

const [command, ...rest] = argv;
try {
  if (command === "fake-llm") fakeLlm(Number(rest[0]), Number(rest[1]));
  else if (command === "up") { argv.shift(); await up(); }
  else if (command === "down") await down();
  else if (command === "doctor") await doctor();
  else await drive(command, rest);
} catch (error) {
  console.error(`✗ ${error.message}`);
  process.exitCode = 1;
}
