const DEFAULT_API_BASE = "http://127.0.0.1:8000";

/** @type {Map<number, { jobId: string | null, status: string, message: string, total: number | null, cues: Array<any>, controller: AbortController | null }>} */
const tabJobs = new Map();

async function getSettings() {
  const stored = await chrome.storage.local.get({
    apiBase: DEFAULT_API_BASE,
    displayMode: "bilingual",
    fontScale: "md",
  });
  return {
    apiBase: (stored.apiBase || DEFAULT_API_BASE).replace(/\/+$/, ""),
    displayMode: stored.displayMode || "bilingual",
    fontScale: stored.fontScale || "md",
  };
}

function getOrCreateTabState(tabId) {
  let state = tabJobs.get(tabId);
  if (!state) {
    state = {
      jobId: null,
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
  const settings = await getSettings();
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
    const res = await fetch(`${settings.apiBase}/url/translate_stream`, {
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
  const settings = await getSettings();
  const jobId = state.jobId;
  if (state.controller) {
    state.controller.abort();
    state.controller = null;
  }
  state.status = "cancelled";
  state.message = `已停止（保留 ${state.cues.length} 句）`;
  notifyPopup(tabId);

  if (jobId) {
    fetch(`${settings.apiBase}/jobs/${jobId}`, { method: "DELETE" }).catch(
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
    getSettings()
      .then(async ({ apiBase }) => {
        try {
          const res = await fetch(`${apiBase}/health`);
          if (!res.ok) {
            sendResponse({ online: false });
            return;
          }
          const data = await res.json();
          sendResponse({ online: true, ...data });
        } catch {
          sendResponse({ online: false });
        }
      })
      .catch(() => sendResponse({ online: false }));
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
      void getSettings().then(async ({ apiBase }) => {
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
