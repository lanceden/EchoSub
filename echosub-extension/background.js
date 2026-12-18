/**
 * 自動尋找後端時依序探測的埠：桌面版使用 41736–41740，手動啟動的 echosub-api 使用 8000。
 * 變更時需同步 manifest.json 的 host_permissions 與 echosub-desktop/electron/main.cjs。
 */
const API_PORT_CANDIDATES = [41736, 41737, 41738, 41739, 41740, 8000];
/** 舊版會把預設位址存進設定，視同未手動指定。 */
const LEGACY_DEFAULT_API_BASE = "http://127.0.0.1:8000";
const PROBE_TIMEOUT_MS = 1500;

/** @type {string | null} 上次自動找到的後端位址 */
let detectedApiBase = null;
/** @type {Promise<string | null> | null} 進行中的探測，避免多個分頁同時重複掃描 */
let detecting = null;

/** 新版提示：只查詢 GitHub 最新正式版並提示，不自動下載。 */
const RELEASES_REPO = "lanceden/EchoSub";
const LATEST_API = `https://api.github.com/repos/${RELEASES_REPO}/releases/latest`;
const RELEASE_PAGE_PREFIX = `https://github.com/${RELEASES_REPO}/`;
const UPDATE_CACHE_MS = 24 * 60 * 60 * 1000;
const UPDATE_RETRY_MS = 60 * 60 * 1000;
const UPDATE_TIMEOUT_MS = 8000;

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

/** a 較新回傳正數，相同回傳 0，a 較舊回傳負數。 */
function compareVersions(a, b) {
  for (let i = 0; i < 3; i += 1) {
    if (a.core[i] !== b.core[i]) return a.core[i] - b.core[i];
  }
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

/**
 * 回傳新版提示所需的資訊。結果快取 24 小時；`force`（使用者手動按「檢查更新」）略過快取。
 * 自動檢查關閉時，除非 `force`，否則完全不連線。
 */
async function getUpdateInfo(force) {
  const currentVersion = chrome.runtime.getManifest().version;
  const stored = await chrome.storage.local.get({
    updateAutoCheck: true,
    updateSkipped: "",
    updateCache: null,
  });
  const enabled = stored.updateAutoCheck !== false;
  const base = { enabled, currentVersion, skipped: stored.updateSkipped };
  if (!enabled && !force) return { ...base, status: "off" };

  let cache = stored.updateCache;
  const now = Date.now();
  const fresh = cache?.latestVersion && now - cache.checkedAt < UPDATE_CACHE_MS;
  const backingOff = cache?.failedAt && now - cache.failedAt < UPDATE_RETRY_MS;
  if (force || (!fresh && !backingOff)) {
    try {
      const res = await fetch(LATEST_API, {
        headers: { Accept: "application/vnd.github+json" },
        cache: "no-store",
        signal: AbortSignal.timeout(UPDATE_TIMEOUT_MS),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const release = await res.json();
      if (!parseVersion(release?.tag_name)) throw new Error("bad tag");
      const url =
        typeof release.html_url === "string" &&
        release.html_url.startsWith(RELEASE_PAGE_PREFIX)
          ? release.html_url
          : `${RELEASE_PAGE_PREFIX}releases/latest`;
      cache = {
        checkedAt: now,
        latestVersion: String(release.tag_name).replace(/^v/, ""),
        url,
      };
      await chrome.storage.local.set({ updateCache: cache });
    } catch {
      await chrome.storage.local.set({
        updateCache: { ...(cache ?? {}), failedAt: now },
      });
      if (!cache?.latestVersion) return { ...base, status: "error" };
    }
  }

  const current = parseVersion(currentVersion);
  const latest = parseVersion(cache?.latestVersion);
  if (!current || !latest) return { ...base, status: "error" };
  return {
    ...base,
    status: compareVersions(latest, current) > 0 ? "available" : "latest",
    latestVersion: cache.latestVersion,
    url: cache.url,
  };
}

/** @type {Map<number, { jobId: string | null, apiBase: string | null, status: string, message: string, total: number | null, cues: Array<any>, controller: AbortController | null }>} */
const tabJobs = new Map();

async function getSettings() {
  const stored = await chrome.storage.local.get({
    displayMode: "bilingual",
    fontScale: "md",
  });
  return {
    displayMode: stored.displayMode || "bilingual",
    fontScale: stored.fontScale || "md",
  };
}

async function isEchoSubBackend(apiBase) {
  try {
    const res = await fetch(`${apiBase}/health`, {
      cache: "no-store",
      signal: AbortSignal.timeout(PROBE_TIMEOUT_MS),
    });
    if (!res.ok) return false;
    const data = await res.json();
    // 0.9.0 以前的後端沒有 app 欄位，改以 EchoSub 特有的欄位組合辨識
    return (
      data?.app === "echosub" ||
      (data?.model_status !== undefined && data?.whisper_model !== undefined)
    );
  } catch {
    return false;
  }
}

async function detectApiBase() {
  if (detectedApiBase && (await isEchoSubBackend(detectedApiBase))) {
    return detectedApiBase;
  }
  const bases = API_PORT_CANDIDATES.map((port) => `http://127.0.0.1:${port}`);
  const matches = await Promise.all(bases.map(isEchoSubBackend));
  detectedApiBase = bases.find((_base, index) => matches[index]) ?? null;
  return detectedApiBase;
}

/** 手動設定的位址優先；未設定時自動尋找，找不到回傳 null。 */
async function resolveApiBase() {
  const { apiBase } = await chrome.storage.local.get({ apiBase: "" });
  const manual = (apiBase || "").replace(/\/+$/, "");
  if (manual && manual !== LEGACY_DEFAULT_API_BASE) return manual;

  detecting ??= detectApiBase().finally(() => {
    detecting = null;
  });
  return detecting;
}

function getOrCreateTabState(tabId) {
  let state = tabJobs.get(tabId);
  if (!state) {
    state = {
      jobId: null,
      apiBase: null,
      status: "idle",
      message: "點擊按鈕即可為目前頁面影片產生雙語字幕",
      total: null,
      cues: [],
      controller: null,
    };
    tabJobs.set(tabId, state);
  }
  return state;
}

function serializeState(state) {
  return {
    jobId: state.jobId,
    status: state.status,
    message: state.message,
    total: state.total,
    completed: state.cues.length,
    cues: state.cues,
  };
}

async function pushCuesToTab(tabId) {
  const state = tabJobs.get(tabId);
  if (!state) return;
  const settings = await getSettings();
  const payload = {
    type: "ECHOSUB_UPDATE_CUES",
    cues: state.cues,
    displayMode: settings.displayMode,
    fontScale: settings.fontScale,
  };
  try {
    await chrome.tabs.sendMessage(tabId, payload);
  } catch {
    // 若分頁在擴充套件重載前就已開啟，主動補注入 content.js 與 overlay.css 到所有 frame
    try {
      await chrome.scripting.insertCSS({
        target: { tabId, allFrames: true },
        files: ["overlay.css"],
      });
      await chrome.scripting.executeScript({
        target: { tabId, allFrames: true },
        files: ["content.js"],
      });
      await chrome.tabs.sendMessage(tabId, payload);
    } catch {
      // 無法注入的特殊頁面（chrome:// 等）略過
    }
  }
}

function notifyPopup(tabId) {
  const state = tabJobs.get(tabId);
  if (!state) return;
  chrome.runtime
    .sendMessage({
      type: "ECHOSUB_POPUP_STATE",
      tabId,
      state: serializeState(state),
    })
    .catch(() => {
      // popup 未開啟時略過
    });
}

async function startTranslateForTab(tabId, pageUrl) {
  const state = getOrCreateTabState(tabId);

  if (state.controller) {
    state.controller.abort();
  }
  const controller = new AbortController();
  state.controller = controller;
  state.jobId = null;
  state.status = "running";
  state.message = "正在連線本機 echosub-api...";
  state.total = null;
  state.cues = [];

  notifyPopup(tabId);
  await pushCuesToTab(tabId);

  try {
    const apiBase = await resolveApiBase();
    if (!apiBase) {
      throw new Error("找不到 EchoSub 後端，請先開啟 EchoSub 桌面版或啟動 echosub-api");
    }
    state.apiBase = apiBase;
    const res = await fetch(`${apiBase}/url/translate_stream`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        url: pageUrl,
        fallback_whisper: true,
      }),
      signal: controller.signal,
    });

    if (!res.ok || !res.body) {
      const detail = await res.text();
      throw new Error(detail || `HTTP ${res.status}`);
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop() ?? "";

      for (const line of lines) {
        const trimmed = line.trim();
        if (!trimmed) continue;
        const event = JSON.parse(trimmed);

        if (event.type === "job" && event.job_id) {
          state.jobId = event.job_id;
        } else if (event.type === "status") {
          state.message = event.message || "處理中...";
          if (typeof event.total === "number") {
            state.total = event.total;
          }
          notifyPopup(tabId);
        } else if (event.type === "cue") {
          const cue = {
            id: event.index,
            start: event.start_ms,
            end: event.end_ms,
            zh: event.zh,
            en: event.en,
          };
          if (!state.cues.some((c) => c.id === cue.id)) {
            state.cues.push(cue);
          }
          if (event.total) {
            state.total = event.total;
            state.message = `即時翻譯中 (${state.cues.length}/${event.total})`;
          }
          notifyPopup(tabId);
          await pushCuesToTab(tabId);
        } else if (event.type === "done") {
          state.status = "done";
          state.total = state.cues.length;
          state.message = `翻譯完成，共 ${state.cues.length} 句雙語字幕`;
          notifyPopup(tabId);
          await pushCuesToTab(tabId);
        } else if (event.type === "cancelled") {
          state.status = "cancelled";
          state.message =
            event.message || `已停止（保留 ${state.cues.length} 句）`;
          notifyPopup(tabId);
        } else if (event.type === "error") {
          throw new Error(event.message || "後端處理失敗");
        }
      }
    }
  } catch (err) {
    if (err && err.name === "AbortError") {
      state.status = "cancelled";
      state.message = `已停止（保留 ${state.cues.length} 句）`;
    } else {
      state.status = "error";
      state.message = `失敗：${err instanceof Error ? err.message : "無法連線 echosub-api"}`;
    }
    notifyPopup(tabId);
  } finally {
    if (state.controller === controller) {
      state.controller = null;
    }
  }
}

async function stopJobForTab(tabId) {
  const state = tabJobs.get(tabId);
  if (!state) return;
  const { jobId, apiBase } = state;
  if (state.controller) {
    state.controller.abort();
    state.controller = null;
  }
  state.status = "cancelled";
  state.message = `已停止（保留 ${state.cues.length} 句）`;
  notifyPopup(tabId);

  if (jobId && apiBase) {
    fetch(`${apiBase}/jobs/${jobId}`, { method: "DELETE" }).catch(
      () => {},
    );
  }
}

chrome.tabs.onRemoved.addListener((tabId) => {
  const state = tabJobs.get(tabId);
  if (state?.controller) {
    state.controller.abort();
  }
  tabJobs.delete(tabId);
});

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.type === "GET_HEALTH") {
    resolveApiBase()
      .then(async (apiBase) => {
        if (!apiBase) {
          sendResponse({ online: false });
          return;
        }
        try {
          const res = await fetch(`${apiBase}/health`);
          if (!res.ok) {
            sendResponse({ online: false });
            return;
          }
          const data = await res.json();
          sendResponse({ online: true, apiBase, ...data });
        } catch {
          sendResponse({ online: false });
        }
      })
      .catch(() => sendResponse({ online: false }));
    return true;
  }

  if (msg.type === "GET_UPDATE") {
    getUpdateInfo(Boolean(msg.force))
      .then(sendResponse)
      .catch(() => sendResponse({ status: "error" }));
    return true;
  }

  if (msg.type === "SKIP_UPDATE" && typeof msg.version === "string") {
    chrome.storage.local
      .set({ updateSkipped: msg.version })
      .then(() => sendResponse({ ok: true }));
    return true;
  }

  if (msg.type === "GET_TAB_STATE") {
    const state = getOrCreateTabState(msg.tabId);
    sendResponse(serializeState(state));
    return false;
  }

  if (msg.type === "START_TRANSLATE") {
    void startTranslateForTab(msg.tabId, msg.url);
    sendResponse({ ok: true });
    return false;
  }

  if (msg.type === "STOP_JOB") {
    void stopJobForTab(msg.tabId);
    sendResponse({ ok: true });
    return false;
  }

  if (msg.type === "SETTINGS_CHANGED" && typeof msg.tabId === "number") {
    void pushCuesToTab(msg.tabId);
    sendResponse({ ok: true });
    return false;
  }

  if (msg.type === "CONTENT_READY" && sender.tab?.id) {
    const tabId = sender.tab.id;
    const pageUrl = sender.tab.url || "";
    const existing = tabJobs.get(tabId);
    if (existing && (existing.status === "running" || existing.cues.length > 0)) {
      void pushCuesToTab(tabId);
    } else if (pageUrl.startsWith("http")) {
      // 重新整理頁面後，若後端已有同網址的任務，自動續接回此分頁
      void resolveApiBase().then(async (apiBase) => {
        if (!apiBase) return;
        try {
          const res = await fetch(
            `${apiBase}/jobs/by_url?url=${encodeURIComponent(pageUrl)}`,
          );
          if (!res.ok) return;
          const data = await res.json();
          if (data?.job?.job_id) {
            await startTranslateForTab(tabId, pageUrl);
          }
        } catch {
          // ignore
        }
      });
    }
    return false;
  }

  return false;
});
