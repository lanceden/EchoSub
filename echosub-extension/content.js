(() => {
  if (window.__ECHOSUB_CONTENT_LOADED__) return;
  window.__ECHOSUB_CONTENT_LOADED__ = true;

  let cues = [];
  let displayMode = "bilingual";
  let fontScale = "md";
  let boundVideo = null;
  let overlayEl = null;
  let zhEl = null;
  let enEl = null;
  let isDragging = false;
  let dragOffset = { x: 0, y: 0 };
  let customPos = null; // { left, top }

  function ensureOverlay() {
    if (overlayEl && overlayEl.isConnected) return overlayEl;

    overlayEl = document.createElement("div");
    overlayEl.id = "echosub-ext-overlay";
    overlayEl.className = `echosub-ext-overlay echosub-size-${fontScale}`;
    overlayEl.style.display = "none";

    zhEl = document.createElement("div");
    zhEl.className = "echosub-ext-zh";
    enEl = document.createElement("div");
    enEl.className = "echosub-ext-en";

    overlayEl.appendChild(zhEl);
    overlayEl.appendChild(enEl);

    overlayEl.addEventListener("pointerdown", (e) => {
      e.preventDefault();
      e.stopPropagation();
      overlayEl.setPointerCapture(e.pointerId);
      const rect = overlayEl.getBoundingClientRect();
      dragOffset = {
        x: e.clientX - rect.left,
        y: e.clientY - rect.top,
      };
      isDragging = true;
      overlayEl.classList.add("echosub-dragging");
    });

    overlayEl.addEventListener("pointermove", (e) => {
      if (!isDragging) return;
      const left = Math.max(
        8,
        Math.min(window.innerWidth - overlayEl.offsetWidth - 8, e.clientX - dragOffset.x),
      );
      const top = Math.max(
        8,
        Math.min(window.innerHeight - overlayEl.offsetHeight - 8, e.clientY - dragOffset.y),
      );
      customPos = { left, top };
      overlayEl.style.left = `${left}px`;
      overlayEl.style.top = `${top}px`;
      overlayEl.style.bottom = "auto";
      overlayEl.style.transform = "none";
    });

    const endDrag = (e) => {
      if (!isDragging) return;
      isDragging = false;
      overlayEl.classList.remove("echosub-dragging");
      if (overlayEl.hasPointerCapture(e.pointerId)) {
        overlayEl.releasePointerCapture(e.pointerId);
      }
    };
    overlayEl.addEventListener("pointerup", endDrag);
    overlayEl.addEventListener("pointercancel", endDrag);

    mountOverlay();
    return overlayEl;
  }

  function mountOverlay() {
    if (!overlayEl) return;
    const fsEl = document.fullscreenElement;
    // 若網頁播放器容器進入全螢幕，將字幕掛進全螢幕容器內才能顯示在最上層
    const targetParent =
      fsEl && fsEl.tagName !== "VIDEO" ? fsEl : document.body;
    if (targetParent && overlayEl.parentElement !== targetParent) {
      targetParent.appendChild(overlayEl);
    }
  }

  function positionOverlayNearVideo() {
    if (!overlayEl || customPos) return;
    if (document.fullscreenElement || !boundVideo) {
      overlayEl.style.left = "50%";
      overlayEl.style.top = "auto";
      overlayEl.style.bottom = "64px";
      overlayEl.style.transform = "translateX(-50%)";
      return;
    }

    const rect = boundVideo.getBoundingClientRect();
    if (rect.width < 100 || rect.height < 80) return;

    const centerX = rect.left + rect.width / 2;
    const bottomFromViewport = window.innerHeight - rect.bottom + 54;
    overlayEl.style.left = `${centerX}px`;
    overlayEl.style.top = "auto";
    overlayEl.style.bottom = `${Math.max(16, bottomFromViewport)}px`;
    overlayEl.style.transform = "translateX(-50%)";
    overlayEl.style.maxWidth = `${Math.min(rect.width * 0.9, 960)}px`;
  }

  function queryAllVideosDeep(root) {
    const found = [];
    const stack = [root];
    while (stack.length > 0) {
      const node = stack.pop();
      if (!node || !node.querySelectorAll) continue;
      for (const v of node.querySelectorAll("video")) {
        found.push(v);
      }
      for (const el of node.querySelectorAll("*")) {
        if (el.shadowRoot) {
          stack.push(el.shadowRoot);
        }
      }
    }
    return found;
  }

  function findPrimaryVideo() {
    const videos = queryAllVideosDeep(document);
    if (videos.length === 0) return null;
    videos.sort((a, b) => {
      const ra = a.getBoundingClientRect();
      const rb = b.getBoundingClientRect();
      return rb.width * rb.height - ra.width * ra.height;
    });
    return videos[0];
  }

  function renderCurrentCue() {
    if (!boundVideo || cues.length === 0) {
      if (overlayEl) overlayEl.style.display = "none";
      return;
    }

    const nowMs = boundVideo.currentTime * 1000;
    const active = cues.find((c) => nowMs >= c.start && nowMs <= c.end);
    if (!active) {
      if (overlayEl) overlayEl.style.display = "none";
      return;
    }

    const el = ensureOverlay();
    el.className = `echosub-ext-overlay echosub-size-${fontScale}${isDragging ? " echosub-dragging" : ""}`;

    const showZh =
      (displayMode === "bilingual" || displayMode === "zh") && active.zh;
    const showEn =
      (displayMode === "bilingual" || displayMode === "en") && active.en;

    if (!showZh && !showEn) {
      el.style.display = "none";
      return;
    }

    zhEl.textContent = showZh ? active.zh : "";
    zhEl.style.display = showZh ? "block" : "none";
    enEl.textContent = showEn ? active.en : "";
    enEl.style.display = showEn ? "block" : "none";

    el.style.display = "block";
    positionOverlayNearVideo();
  }

  function attachVideo() {
    const candidate = findPrimaryVideo();
    if (!candidate || candidate === boundVideo) return;

    if (boundVideo) {
      boundVideo.removeEventListener("timeupdate", renderCurrentCue);
      boundVideo.removeEventListener("seeked", renderCurrentCue);
    }
    boundVideo = candidate;
    boundVideo.addEventListener("timeupdate", renderCurrentCue);
    boundVideo.addEventListener("seeked", renderCurrentCue);
    renderCurrentCue();
  }

  document.addEventListener("fullscreenchange", () => {
    customPos = null;
    mountOverlay();
    positionOverlayNearVideo();
    renderCurrentCue();
  });

  window.addEventListener("resize", positionOverlayNearVideo);
  window.addEventListener("scroll", positionOverlayNearVideo, { passive: true });

  const observer = new MutationObserver(() => {
    if (!boundVideo || !boundVideo.isConnected) {
      boundVideo = null;
      attachVideo();
    }
  });
  if (document.documentElement) {
    observer.observe(document.documentElement, {
      childList: true,
      subtree: true,
    });
  }

  chrome.runtime.onMessage.addListener((msg) => {
    if (msg.type === "ECHOSUB_UPDATE_CUES") {
      cues = Array.isArray(msg.cues) ? msg.cues : [];
      if (msg.displayMode) displayMode = msg.displayMode;
      if (msg.fontScale) fontScale = msg.fontScale;
      attachVideo();
      renderCurrentCue();
    }
  });

  // Shadow DOM 內動態建立或切換 <video> 時 MutationObserver 不會觸發，定期同步確保一定綁上
  window.setInterval(() => {
    if (cues.length === 0) return;
    if (!boundVideo || !boundVideo.isConnected) {
      boundVideo = null;
      attachVideo();
    } else {
      renderCurrentCue();
    }
  }, 300);

  attachVideo();
  chrome.runtime.sendMessage({ type: "CONTENT_READY" }).catch(() => {});
})();
