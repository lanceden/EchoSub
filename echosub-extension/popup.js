/** 舊版會把預設位址存進設定，視同未手動指定（自動偵測）。 */
const LEGACY_DEFAULT_API_BASE = "http://127.0.0.1:8000";
const AUTO_PLACEHOLDER = "自動偵測";

let activeTabId = null;
let activeTabUrl = "";
let activeTabTitle = "";
let currentCues = [];

const healthPill = document.getElementById("health-pill");
const pageUrlEl = document.getElementById("page-url");
const startBtn = document.getElementById("start-btn");
const stopBtn = document.getElementById("stop-btn");
const statusText = document.getElementById("status-text");
const progressWrap = document.getElementById("progress-wrap");
const progressBar = document.getElementById("progress-bar");
const downloadBtn = document.getElementById("download-btn");
const apiInput = document.getElementById("api-input");
const modeButtons = Array.from(document.querySelectorAll("#mode-group .seg-btn"));
const sizeButtons = Array.from(document.querySelectorAll("#size-group .seg-btn"));
const updateBanner = document.getElementById("update-banner");
const updateText = document.getElementById("update-text");
const updateLink = document.getElementById("update-link");
const updateSkip = document.getElementById("update-skip");
const updateAuto = document.getElementById("update-auto");
const updateCheck = document.getElementById("update-check");
const updateStatus = document.getElementById("update-status");

/** 目前橫幅對應的新版號，供「略過此版」使用。 */
let shownUpdateVersion = "";

function formatSrtTime(ms) {
  const clamped = Math.max(0, Math.round(ms));
  const h = Math.floor(clamped / 3600000);
  const m = Math.floor((clamped % 3600000) / 60000);
  const s = Math.floor((clamped % 60000) / 1000);
  const rem = clamped % 1000;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")},${String(rem).padStart(3, "0")}`;
}

function renderState(state) {
  if (!state) return;
  currentCues = state.cues || [];
  statusText.textContent = state.message || "";

  const isRunning = state.status === "running";
  startBtn.disabled = isRunning || !activeTabUrl.startsWith("http");
  stopBtn.classList.toggle("hidden", !isRunning);

  if (state.total && state.total > 0) {
    const pct = Math.min(100, Math.round((currentCues.length / state.total) * 100));
    progressWrap.classList.remove("hidden");
    progressBar.style.width = `${pct}%`;
  } else {
    progressWrap.classList.add("hidden");
  }

  downloadBtn.disabled = currentCues.length === 0;
  downloadBtn.textContent = `匯出雙語 SRT（${currentCues.length} 句）`;
}

function renderHealth(data) {
  // 未手動指定時，以 placeholder 顯示自動找到的位址
  apiInput.placeholder = data?.apiBase ? `自動：${data.apiBase}` : AUTO_PLACEHOLDER;
  if (!data || !data.online) {
    healthPill.className = "pill pill-err";
    healthPill.textContent = "API 未連線";
    return;
  }
  if (data.model_status === "ready") {
    healthPill.className = "pill pill-ok";
    healthPill.textContent = `已就緒 · ${data.model || data.backend}`;
  } else if (data.model_status === "error") {
    healthPill.className = "pill pill-err";
    healthPill.textContent = "模型載入失敗";
  } else {
    healthPill.className = "pill pill-warn";
    healthPill.textContent = "模型載入中...";
  }
}

/**
 * 顯示新版提示。`manual` 為使用者按下「檢查更新」：忽略「略過此版」，並回報檢查結果。
 */
function renderUpdate(info, manual) {
  updateStatus.textContent = "";
  const skipped = !manual && info?.latestVersion === info?.skipped;
  if (info?.status === "available" && !skipped) {
    shownUpdateVersion = info.latestVersion;
    updateText.textContent = `EchoSub ${info.latestVersion} 已發佈（目前 ${info.currentVersion}）。桌面版與擴充套件請一起更新。`;
    updateLink.href = info.url;
    updateBanner.classList.remove("hidden");
    return;
  }
  updateBanner.classList.add("hidden");
  if (!manual) return;
  if (info?.status === "latest") {
    updateStatus.textContent = `已是最新版本（v${info.currentVersion}）`;
  } else {
    updateStatus.textContent = "無法連線到 GitHub，請稍後再試";
  }
}

function checkUpdate(manual) {
  chrome.runtime.sendMessage({ type: "GET_UPDATE", force: manual }, (info) => {
    if (chrome.runtime.lastError) return;
    renderUpdate(info, manual);
  });
}

async function init() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  activeTabId = tab?.id ?? null;
  activeTabUrl = tab?.url || "";
  activeTabTitle = (tab?.title || "").replace(/\s*-\s*YouTube$/i, "").trim();
  pageUrlEl.textContent = activeTabUrl || "無法取得頁面網址";

  const stored = await chrome.storage.local.get({
    apiBase: "",
    displayMode: "bilingual",
    fontScale: "md",
  });

  apiInput.value = stored.apiBase === LEGACY_DEFAULT_API_BASE ? "" : stored.apiBase;
  modeButtons.forEach((btn) =>
    btn.classList.toggle("active", btn.dataset.mode === stored.displayMode),
  );
  sizeButtons.forEach((btn) =>
    btn.classList.toggle("active", btn.dataset.size === stored.fontScale),
  );

  chrome.runtime.sendMessage({ type: "GET_HEALTH" }, renderHealth);

  const updatePrefs = await chrome.storage.local.get({ updateAutoCheck: true });
  updateAuto.checked = updatePrefs.updateAutoCheck !== false;
  checkUpdate(false);

  if (activeTabId !== null) {
    chrome.runtime.sendMessage(
      { type: "GET_TAB_STATE", tabId: activeTabId },
      renderState,
    );
  }
}

startBtn.addEventListener("click", () => {
  if (activeTabId === null || !activeTabUrl) return;
  chrome.runtime.sendMessage({
    type: "START_TRANSLATE",
    tabId: activeTabId,
    url: activeTabUrl,
  });
});

stopBtn.addEventListener("click", () => {
  if (activeTabId === null) return;
  chrome.runtime.sendMessage({ type: "STOP_JOB", tabId: activeTabId });
});

modeButtons.forEach((btn) => {
  btn.addEventListener("click", async () => {
    const mode = btn.dataset.mode;
    modeButtons.forEach((b) => b.classList.toggle("active", b === btn));
    await chrome.storage.local.set({ displayMode: mode });
    if (activeTabId !== null) {
      chrome.runtime.sendMessage({ type: "SETTINGS_CHANGED", tabId: activeTabId });
    }
  });
});

sizeButtons.forEach((btn) => {
  btn.addEventListener("click", async () => {
    const size = btn.dataset.size;
    sizeButtons.forEach((b) => b.classList.toggle("active", b === btn));
    await chrome.storage.local.set({ fontScale: size });
    if (activeTabId !== null) {
      chrome.runtime.sendMessage({ type: "SETTINGS_CHANGED", tabId: activeTabId });
    }
  });
});

apiInput.addEventListener("change", async () => {
  const val = apiInput.value.trim().replace(/\/+$/, "");
  apiInput.value = val;
  await chrome.storage.local.set({ apiBase: val });
  chrome.runtime.sendMessage({ type: "GET_HEALTH" }, renderHealth);
});

updateAuto.addEventListener("change", async () => {
  await chrome.storage.local.set({ updateAutoCheck: updateAuto.checked });
  if (updateAuto.checked) {
    checkUpdate(false);
  } else {
    updateBanner.classList.add("hidden");
  }
});

updateCheck.addEventListener("click", () => checkUpdate(true));

updateSkip.addEventListener("click", () => {
  chrome.runtime.sendMessage({ type: "SKIP_UPDATE", version: shownUpdateVersion });
  updateBanner.classList.add("hidden");
});

downloadBtn.addEventListener("click", () => {
  if (currentCues.length === 0) return;
  const srt = currentCues
    .map((cue, idx) => {
      const text = [cue.zh, cue.en].filter(Boolean).join("\n");
      return `${idx + 1}\n${formatSrtTime(cue.start)} --> ${formatSrtTime(cue.end)}\n${text}`;
    })
    .join("\n\n");
  const blob = new Blob([srt], { type: "text/plain;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  const sanitizedTitle = activeTabTitle
    .replace(/[<>:"/\\|?*\x00-\x1f]+/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .replace(/[. ]+$/, "")
    .slice(0, 180)
    .trim();
  a.download = `${sanitizedTitle || "echosub-bilingual"}.srt`;
  a.click();
  URL.revokeObjectURL(url);
});

chrome.runtime.onMessage.addListener((msg) => {
  if (msg.type === "ECHOSUB_POPUP_STATE" && msg.tabId === activeTabId) {
    renderState(msg.state);
  }
});

void init();
