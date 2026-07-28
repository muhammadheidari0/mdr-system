// @ts-nocheck
(function () {
  const API_STATUS = "/api/v1/ai-chat/status";
  const API_MESSAGES = "/api/v1/ai-chat/messages";

  const state = {
    initialized: false,
    statusChecked: false,
    serviceReady: false,
    sending: false,
    conversationId: null,
  };

  function getEl(id) {
    return document.getElementById(id);
  }

  function canUseAiChat() {
    return typeof window.hasCapability === "function" && window.hasCapability("ai_chat:use");
  }

  function setStatus(text) {
    const el = getEl("ai-chat-status");
    if (el) el.textContent = text;
  }

  function setFabVisible(visible) {
    const host = getEl("ai-chat-fab-container");
    if (!host) return;
    host.hidden = !visible;
  }

  function setPanelOpen(open) {
    const panel = getEl("ai-chat-panel");
    if (!panel) return;
    panel.hidden = !open;
    if (open) {
      ensureStatusLoaded();
      setTimeout(() => getEl("ai-chat-input")?.focus(), 30);
    }
  }

  function appendMessage(kind, text) {
    const host = getEl("ai-chat-messages");
    if (!host) return;
    const row = document.createElement("div");
    row.className = `ai-chat-message ${kind}`;
    row.textContent = String(text || "");
    host.appendChild(row);
    host.scrollTop = host.scrollHeight;
  }

  function setSending(sending) {
    state.sending = Boolean(sending);
    const button = getEl("ai-chat-send-btn");
    const input = getEl("ai-chat-input");
    if (button) button.disabled = state.sending || !state.serviceReady;
    if (input) input.disabled = state.sending || !state.serviceReady;
    if (state.sending) {
      setStatus("Thinking...");
    } else if (state.serviceReady) {
      setStatus("Ready");
    }
  }

  async function readError(response, fallback) {
    try {
      const body = await response.clone().json();
      const detail = body?.detail || body?.message || body?.error;
      if (detail) return String(detail);
    } catch (error) {
      try {
        const text = String(await response.clone().text() || "").trim();
        if (text) return text;
      } catch (ignored) {
        // Keep fallback.
      }
    }
    return fallback;
  }

  async function ensureStatusLoaded() {
    if (state.statusChecked) return;
    state.statusChecked = true;
    try {
      const fetcher = window.fetchWithAuth || window.fetch;
      const response = await fetcher(API_STATUS, { authActivity: false });
      if (!response.ok) {
        const message = await readError(response, "AI chat is unavailable.");
        state.serviceReady = false;
        setStatus("Unavailable");
        appendMessage("system", message);
        setSending(false);
        return;
      }
      const body = await response.json();
      state.serviceReady = Boolean(body?.configured);
      if (!state.serviceReady) {
        const missing = Array.isArray(body?.missing) ? body.missing.join(", ") : "configuration";
        setStatus("Not configured");
        appendMessage("system", `AI chat is not configured: ${missing}`);
      } else {
        setStatus("Ready");
      }
      setSending(false);
    } catch (error) {
      state.serviceReady = false;
      setStatus("Unavailable");
      appendMessage("system", "AI chat service status could not be loaded.");
      setSending(false);
    }
  }

  async function submitMessage(event) {
    event.preventDefault();
    if (state.sending) return;
    const input = getEl("ai-chat-input");
    const text = String(input?.value || "").trim();
    if (!text) return;

    await ensureStatusLoaded();
    if (!state.serviceReady) return;

    if (input) input.value = "";
    appendMessage("user", text);
    setSending(true);

    try {
      const fetcher = window.fetchWithAuth || window.fetch;
      const response = await fetcher(API_MESSAGES, {
        method: "POST",
        body: JSON.stringify({
          message: text,
          conversation_id: state.conversationId || null,
        }),
      });
      if (!response.ok) {
        throw new Error(await readError(response, "AI chat request failed."));
      }
      const body = await response.json();
      const reply = String(body?.reply || "").trim();
      state.conversationId = body?.conversation_id || state.conversationId || null;
      appendMessage("assistant", reply || "No reply was returned.");
    } catch (error) {
      appendMessage("system", error?.message || "AI chat request failed.");
    } finally {
      setSending(false);
    }
  }

  function refreshVisibility() {
    const allowed = canUseAiChat();
    setFabVisible(allowed);
    if (!allowed) setPanelOpen(false);
  }

  function init() {
    if (state.initialized) return;
    state.initialized = true;

    getEl("ai-chat-fab-btn")?.addEventListener("click", () => {
      const panel = getEl("ai-chat-panel");
      setPanelOpen(Boolean(panel?.hidden));
    });
    getEl("ai-chat-close-btn")?.addEventListener("click", () => setPanelOpen(false));
    getEl("ai-chat-form")?.addEventListener("submit", submitMessage);
    getEl("ai-chat-input")?.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        getEl("ai-chat-form")?.requestSubmit();
      }
    });

    refreshVisibility();
    window.addEventListener("navigation:capabilities-updated", refreshVisibility);
    window.setTimeout(refreshVisibility, 500);
    window.setTimeout(refreshVisibility, 1500);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
