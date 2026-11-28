const state = {
  apiKey: sessionStorage.getItem("nepaliVoiceApiKey") || "",
  user: JSON.parse(sessionStorage.getItem("nepaliVoiceUser") || "null"),
  voices: [],
  selectedVoiceId: "",
  audioUrl: null,
  account: null,
  authMode: "login", // 'login', 'register', 'apikey'
  chatHistory: [],
};

const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => document.querySelectorAll(selector);

function showAlert(message, isError = true) {
  const alert = $("#global-alert");
  if (!message) {
    alert.classList.add("hidden");
    return;
  }
  alert.textContent = message;
  alert.className = `alert ${isError ? "alert-error" : "alert-success"}`;
  alert.classList.remove("hidden");
}

function clearAlert() {
  showAlert(null);
}

function setBusy(btn, busy, text = "Loading...") {
  if (!btn) return;
  if (busy) {
    btn.dataset.origText = btn.textContent;
    btn.textContent = text;
    btn.disabled = true;
  } else {
    btn.textContent = btn.dataset.origText || btn.textContent;
    btn.disabled = false;
  }
}

async function api(path, options = {}) {
  if (!state.apiKey) throw new Error("Authentication required. Please sign in.");
  const headers = new Headers(options.headers || {});
  headers.set("X-API-Key", state.apiKey);

  const response = await fetch(path, { ...options, headers });
  if (!response.ok) {
    let body = null;
    try { body = await response.json(); } catch {}
    const msg = body?.detail || body?.message || "Request failed";
    throw new Error(msg);
  }
  return response;
}

// -------------------------------------------------------------
// Auth Mode & Submission
// -------------------------------------------------------------

function setAuthMode(mode) {
  state.authMode = mode;
  $$(".auth-tab-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.authMode === mode);
  });

  const nameField = $("#field-name");
  const emailField = $("#field-email");
  const passwordField = $("#field-password");
  const apiKeyField = $("#field-apikey");
  const submitBtn = $("#auth-submit-btn");

  if (mode === "login") {
    nameField.classList.add("hidden");
    emailField.classList.remove("hidden");
    passwordField.classList.remove("hidden");
    apiKeyField.classList.add("hidden");
    submitBtn.textContent = "Sign In";
  } else if (mode === "register") {
    nameField.classList.remove("hidden");
    emailField.classList.remove("hidden");
    passwordField.classList.remove("hidden");
    apiKeyField.classList.add("hidden");
    submitBtn.textContent = "Create Account";
  } else if (mode === "apikey") {
    nameField.classList.add("hidden");
    emailField.classList.add("hidden");
    passwordField.classList.add("hidden");
    apiKeyField.classList.remove("hidden");
    submitBtn.textContent = "Connect with Key";
  }
  clearAlert();
}

$$(".auth-tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => setAuthMode(btn.dataset.authMode));
});

$("#auth-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  clearAlert();
  const submitBtn = $("#auth-submit-btn");

  try {
    if (state.authMode === "login") {
      const email = $("#auth-email").value.trim();
      const password = $("#auth-password").value;
      if (!email || !password) throw new Error("Email and password are required.");

      setBusy(submitBtn, true, "Signing in...");
      const res = await fetch("/v1/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Login failed");

      state.apiKey = data.api_key;
      state.user = data.user;
      sessionStorage.setItem("nepaliVoiceApiKey", state.apiKey);
      sessionStorage.setItem("nepaliVoiceUser", JSON.stringify(state.user));

    } else if (state.authMode === "register") {
      const name = $("#auth-name").value.trim();
      const email = $("#auth-email").value.trim();
      const password = $("#auth-password").value;
      if (!name || !email || !password) throw new Error("All fields are required.");

      setBusy(submitBtn, true, "Creating account...");
      const res = await fetch("/v1/auth/register", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, email, password }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Registration failed");

      state.apiKey = data.api_key;
      state.user = data.user;
      sessionStorage.setItem("nepaliVoiceApiKey", state.apiKey);
      sessionStorage.setItem("nepaliVoiceUser", JSON.stringify(state.user));

    } else if (state.authMode === "apikey") {
      let key = $("#auth-key-input").value.trim();
      if (key.startsWith("API_KEY=")) key = key.replace(/^API_KEY=/, "").trim();
      if (key.startsWith("X-API-Key:")) key = key.replace(/^X-API-Key:/, "").trim();
      if (!key) throw new Error("API Key is required.");

      state.apiKey = key;
      state.user = { name: key === "master" ? "Master Admin" : "API Key User" };
      sessionStorage.setItem("nepaliVoiceApiKey", state.apiKey);
      sessionStorage.setItem("nepaliVoiceUser", JSON.stringify(state.user));
    }

    await initDashboard();
  } catch (err) {
    showAlert(err.message, true);
  } finally {
    setBusy(submitBtn, false);
  }
});

$("#logout-btn").addEventListener("click", () => {
  state.apiKey = "";
  state.user = null;
  state.account = null;
  sessionStorage.removeItem("nepaliVoiceApiKey");
  sessionStorage.removeItem("nepaliVoiceUser");
  $("#auth-section").classList.add("hidden");
  $("#dashboard-section").classList.add("hidden");
  $("#nav-menu").classList.add("hidden");
  $("#user-profile").classList.add("hidden");
  $("#landing-section").classList.remove("hidden");
  clearAlert();
});

// Google Login Button
$("#google-login-btn").addEventListener("click", async () => {
  clearAlert();
  const googleBtn = $("#google-login-btn");
  setBusy(googleBtn, true, "Authenticating Google...");
  try {
    // Mock Google authentication - in production this would redirect to OAuth
    await new Promise((resolve) => setTimeout(resolve, 1000));
    const email = "google-user@example.com";
    const name = "Google User";
    const res = await fetch("/v1/auth/register", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, email, password: "google_oauth_" + Date.now() }),
    });
    const data = await res.json();
    if (!res.ok) {
      // If user already exists, try login
      const loginRes = await fetch("/v1/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password: "google_oauth_" + Date.now() }),
      });
      if (!loginRes.ok) {
        throw new Error("Google login failed. Please try manual login.");
      }
      const loginData = await loginRes.json();
      state.apiKey = loginData.api_key;
      state.user = loginData.user;
    } else {
      state.apiKey = data.api_key;
      state.user = data.user;
    }
    sessionStorage.setItem("nepaliVoiceApiKey", state.apiKey);
    sessionStorage.setItem("nepaliVoiceUser", JSON.stringify(state.user));
    await initDashboard();
  } catch (err) {
    showAlert(err.message, true);
  } finally {
    setBusy(googleBtn, false);
  }
});

// Try Now Button - Show Auth Section
$("#try-now-btn").addEventListener("click", () => {
  $("#landing-section").classList.add("hidden");
  $("#auth-section").classList.remove("hidden");
});

// -------------------------------------------------------------
// Navigation Tabs
// -------------------------------------------------------------

$$(".nav-tab[data-tab]").forEach((btn) => {
  btn.addEventListener("click", () => {
    const targetTab = btn.dataset.tab;
    $$(".nav-tab[data-tab]").forEach((b) => b.classList.toggle("active", b === btn));
    $$(".tab-content").forEach((section) => {
      section.classList.toggle("active", section.id === targetTab);
    });
  });
});

// -------------------------------------------------------------
// Dashboard Operations
// -------------------------------------------------------------

function renderPlanButtons() {
  const currentPlan = state.account?.plan_id || "starter";
  $$(".upgrade-plan-btn").forEach((btn) => {
    const plan = btn.dataset.plan;
    if (plan === currentPlan) {
      btn.textContent = "Current Plan";
      btn.className = "btn btn-secondary btn-block upgrade-plan-btn";
      btn.disabled = true;
    } else {
      btn.disabled = false;
      btn.className = "btn btn-primary btn-block upgrade-plan-btn";
      if (plan === "pro") btn.textContent = "Upgrade to Pro";
      else if (plan === "business") btn.textContent = "Upgrade to Enterprise";
      else if (plan === "starter") btn.textContent = "Switch to Starter";
    }
  });
}

async function initDashboard() {
  clearAlert();
  try {
    const meRes = await api("/v1/me");
    state.account = await meRes.json();

    // Update UI headers
    $("#auth-section").classList.add("hidden");
    $("#dashboard-section").classList.remove("hidden");
    $("#nav-menu").classList.remove("hidden");
    $("#user-profile").classList.remove("hidden");
    $("#user-badge").textContent = state.user?.name || state.account.name || "User";

    $("#stat-name").textContent = state.account.name;
    $("#stat-requests").textContent = state.account.total_requests.toLocaleString();
    $("#stat-chars").textContent = state.account.total_chars.toLocaleString();
    $("#stat-remaining").textContent =
      state.account.remaining_chars !== null ? state.account.remaining_chars.toLocaleString() : "Unlimited";

    $("#active-key-display").value = state.apiKey;
    renderPlanButtons();

    // Handle Admin UI
    if (state.account.is_master) {
      $("#admin-key-panel").classList.remove("hidden");
      await loadAdminKeys();
    } else {
      $("#admin-key-panel").classList.add("hidden");
    }

    await loadVoices();
  } catch (err) {
    sessionStorage.removeItem("nepaliVoiceApiKey");
    sessionStorage.removeItem("nepaliVoiceUser");
    state.apiKey = "";
    state.user = null;
    $("#auth-section").classList.remove("hidden");
    $("#dashboard-section").classList.add("hidden");
    $("#nav-menu").classList.add("hidden");
    $("#user-profile").classList.add("hidden");
    showAlert(`Session error: ${err.message}`, true);
  }
}

async function loadVoices() {
  const res = await api("/v1/voices");
  const data = await res.json();
  state.voices = data.voices;
  renderVoices();
}

function renderVoices() {
  const grid = $("#voice-grid");
  const chatSelect = $("#chat-voice-select");

  grid.innerHTML = "";
  chatSelect.innerHTML = "";

  if (!state.voices.length) {
    grid.innerHTML = `<div style="grid-column: 1/-1; padding: 20px; text-align: center; color: var(--text-muted);">No voices available.</div>`;
    return;
  }

  if (!state.selectedVoiceId || !state.voices.some((v) => v.id === state.selectedVoiceId)) {
    state.selectedVoiceId = state.voices[0].id;
  }

  state.voices.forEach((v) => {
    // Render Voice Card
    const card = document.createElement("div");
    card.className = `voice-card ${v.id === state.selectedVoiceId ? "selected" : ""}`;
    card.innerHTML = `
      <div class="voice-card-header">
        <div class="voice-icon"><svg viewBox="0 0 24 24"><path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3z"></path><path d="M19 10v2a7 7 0 0 1-14 0v-2"></path></svg></div>
        <span class="badge ${v.type === "preset" ? "badge-preset" : "badge-custom"}">${v.type}</span>
      </div>
      <h4>${escapeHtml(v.name)}</h4>
      <p>${v.type === "preset" ? "Platform Preset" : "Private Voice Clone"}</p>
    `;

    card.addEventListener("click", () => {
      state.selectedVoiceId = v.id;
      renderVoices();
    });

    if (v.type === "custom") {
      const delBtn = document.createElement("button");
      delBtn.className = "voice-delete-btn";
      delBtn.title = "Delete custom voice";
      delBtn.textContent = "×";
      delBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        deleteVoice(v.id, v.name);
      });
      card.appendChild(delBtn);
    }

    grid.appendChild(card);

    // Render Option for Chat Select
    const opt = new Option(`${v.name} (${v.type})`, v.id);
    chatSelect.add(opt);
  });

  chatSelect.value = state.selectedVoiceId;
}

function escapeHtml(str) {
  return str.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

async function deleteVoice(voiceId, voiceName) {
  if (!confirm(`Delete custom voice "${voiceName}"?`)) return;
  try {
    await api(`/v1/voices/${voiceId}`, { method: "DELETE" });
    showAlert(`Voice "${voiceName}" deleted.`, false);
    await loadVoices();
  } catch (err) {
    showAlert(err.message, true);
  }
}

$("#refresh-voices-btn").addEventListener("click", async () => {
  try {
    await loadVoices();
    showAlert("Voice list updated.", false);
  } catch (err) {
    showAlert(err.message, true);
  }
});

// Character Counter
$("#tts-text").addEventListener("input", (e) => {
  const len = e.target.value.length;
  $("#char-count-label").textContent = `${len} / 5000 chars`;
});

// TTS Generation
$("#tts-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  clearAlert();
  const text = $("#tts-text").value.trim();
  const voiceId = state.selectedVoiceId;
  if (!text) return showAlert("Please enter Nepali text.", true);
  if (!voiceId) return showAlert("Please select a voice model.", true);

  const submitBtn = e.submitter;
  setBusy(submitBtn, true, "Synthesizing audio...");

  try {
    const res = await api("/v1/tts", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, voice_id: voiceId }),
    });

    const blob = await res.blob();
    if (state.audioUrl) URL.revokeObjectURL(state.audioUrl);
    state.audioUrl = URL.createObjectURL(blob);

    const player = $("#audio-player");
    const downloadLink = $("#audio-download");

    player.src = state.audioUrl;
    downloadLink.href = state.audioUrl;
    $("#audio-result").classList.remove("hidden");

    player.play().catch(() => {});
    showAlert("Audio generated successfully!", false);

    // Refresh stats
    const meRes = await api("/v1/me");
    state.account = await meRes.json();
    $("#stat-requests").textContent = state.account.total_requests.toLocaleString();
    $("#stat-chars").textContent = state.account.total_chars.toLocaleString();
    $("#stat-remaining").textContent =
      state.account.remaining_chars !== null ? state.account.remaining_chars.toLocaleString() : "Unlimited";
  } catch (err) {
    showAlert(err.message, true);
  } finally {
    setBusy(submitBtn, false);
  }
});

// Voice Cloning
$("#clone-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  clearAlert();
  const name = $("#clone-name").value.trim();
  const fileInput = $("#clone-file");
  const consentText = $("#consent-text").value.trim();
  const consentCheck = $("#consent-checkbox").checked;

  if (!fileInput.files.length) return showAlert("Please select a WAV audio file.", true);
  if (!consentCheck) return showAlert("You must consent to voice cloning authority.", true);

  const form = new FormData();
  form.append("name", name);
  form.append("voice", fileInput.files[0]);
  form.append("consent", "true");
  form.append("consent_text", consentText);

  const submitBtn = e.submitter;
  setBusy(submitBtn, true, "Uploading & Cloning...");

  try {
    const res = await api("/v1/voices", { method: "POST", body: form });
    const data = await res.json();
    e.target.reset();
    showAlert(`Voice clone "${data.voice.name}" created!`, false);
    await loadVoices();
    state.selectedVoiceId = data.voice.id;
    renderVoices();
  } catch (err) {
    showAlert(err.message, true);
  } finally {
    setBusy(submitBtn, false);
  }
});

// -------------------------------------------------------------
// AI Customer Support Chat
// -------------------------------------------------------------

$("#chat-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  clearAlert();
  const inputEl = $("#chat-input");
  const text = inputEl.value.trim();
  const voiceId = $("#chat-voice-select").value;
  const geminiKey = $("#chat-gemini-key").value.trim() || null;

  if (!text) return;
  inputEl.value = "";

  appendChatMessage("user", text);

  const submitBtn = e.submitter;
  setBusy(submitBtn, true, "Thinking...");

  try {
    const res = await api("/v1/chat-support", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text,
        voice_id: voiceId,
        history: state.chatHistory,
        gemini_api_key: geminiKey,
      }),
    });

    const data = await res.json();
    state.chatHistory = data.history;

    appendChatMessage("assistant", data.response_text, data.audio_url);
  } catch (err) {
    showAlert(`Chat Support Error: ${err.message}`, true);
  } finally {
    setBusy(submitBtn, false);
  }
});

function appendChatMessage(role, content, audioUrl = null) {
  const container = $("#chat-messages");
  const bubble = document.createElement("div");
  bubble.className = `chat-bubble ${role}`;

  const roleLabel = role === "user" ? "You" : "Nepali Agent";
  bubble.innerHTML = `
    <strong style="font-size: 11px; text-transform: uppercase; opacity: 0.8; display: block; margin-bottom: 4px;">${roleLabel}</strong>
    <div>${escapeHtml(content)}</div>
  `;

  if (audioUrl) {
    const audioDiv = document.createElement("div");
    audioDiv.className = "chat-bubble-audio";
    const audio = document.createElement("audio");
    audio.controls = true;
    audio.src = audioUrl;
    audio.autoplay = true;
    audioDiv.appendChild(audio);
    bubble.appendChild(audioDiv);
  }

  container.appendChild(bubble);
  container.scrollTop = container.scrollHeight;
}

$$(".chip").forEach((chip) => {
  chip.addEventListener("click", () => {
    $("#chat-input").value = chip.dataset.text;
    $("#chat-form").dispatchEvent(new Event("submit", { cancelable: true, bubbles: true }));
  });
});

$("#clear-chat-btn").addEventListener("click", () => {
  state.chatHistory = [];
  const container = $("#chat-messages");
  container.innerHTML = `
    <div class="chat-bubble assistant">
      <strong style="font-size: 11px; text-transform: uppercase; color: var(--text-muted); display: block; margin-bottom: 4px;">Nepali Agent</strong>
      नमस्ते! म तपाईंको नेपाली ग्राहक सेवा सहायक हुँ। म तपाईंलाई कसरी सहयोग गर्न सक्छु?
    </div>
  `;
});

// Copy Key Button
$("#copy-key-btn").addEventListener("click", () => {
  const keyInput = $("#active-key-display");
  keyInput.select();
  navigator.clipboard.writeText(keyInput.value);
  showAlert("API Key copied to clipboard!", false);
});

// Admin Keys
async function loadAdminKeys() {
  try {
    const res = await api("/v1/admin/api-keys");
    const data = await res.json();
    const list = $("#admin-key-list");
    list.innerHTML = "";

    data.api_keys.forEach((k) => {
      const row = document.createElement("div");
      row.style.cssText = "display:flex; justify-content:space-between; align-items:center; padding:10px; background:var(--bg); border-radius:8px; font-size:12px;";
      row.innerHTML = `
        <div>
          <strong>${escapeHtml(k.name)}</strong>
          <span style="color:var(--text-muted); display:block;">Quota: ${(k.total_chars || 0).toLocaleString()} / ${(k.char_quota || 0).toLocaleString()} chars</span>
        </div>
      `;

      if (!k.revoked_at) {
        const revokeBtn = document.createElement("button");
        revokeBtn.className = "btn btn-danger";
        revokeBtn.style.padding = "4px 8px";
        revokeBtn.style.fontSize = "11px";
        revokeBtn.textContent = "Revoke";
        revokeBtn.onclick = () => revokeAdminKey(k.id);
        row.appendChild(revokeBtn);
      } else {
        const tag = document.createElement("span");
        tag.style.color = "var(--danger)";
        tag.textContent = "Revoked";
        row.appendChild(tag);
      }

      list.appendChild(row);
    });
  } catch (err) {
    console.error(err);
  }
}

async function revokeAdminKey(keyId) {
  if (!confirm("Revoke this customer key?")) return;
  try {
    await api(`/v1/admin/api-keys/${keyId}`, { method: "DELETE" });
    showAlert("Key revoked.", false);
    await loadAdminKeys();
  } catch (err) {
    showAlert(err.message, true);
  }
}

$("#admin-key-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  clearAlert();
  const name = $("#admin-key-name").value.trim();
  const quota = parseInt($("#admin-key-quota").value, 10) || 100000;

  try {
    const res = await api("/v1/admin/api-keys", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, char_quota: quota }),
    });
    const data = await res.json();
    const box = $("#created-key-box");
    box.textContent = `New Key: ${data.key} (Copy this key now!)`;
    box.classList.remove("hidden");
    e.target.reset();
    await loadAdminKeys();
  } catch (err) {
    showAlert(err.message, true);
  }
});

// Billing & Upgrades
$$(".upgrade-plan-btn").forEach((btn) => {
  btn.addEventListener("click", async () => {
    clearAlert();
    const planId = btn.dataset.plan;
    setBusy(btn, true, "Upgrading...");
    try {
      const res = await api("/v1/billing/upgrade", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ plan_id: planId }),
      });
      const data = await res.json();
      showAlert(data.message, false);

      const meRes = await api("/v1/me");
      state.account = await meRes.json();
      $("#stat-remaining").textContent =
        state.account.remaining_chars !== null ? state.account.remaining_chars.toLocaleString() : "Unlimited";
      renderPlanButtons();
    } catch (err) {
      showAlert(err.message, true);
    } finally {
      setBusy(btn, false);
    }
  });
});

$$(".buy-topup-btn").forEach((btn) => {
  btn.addEventListener("click", async () => {
    clearAlert();
    const chars = parseInt(btn.dataset.chars, 10);
    setBusy(btn, true, "Adding Quota...");
    try {
      const res = await api("/v1/billing/upgrade", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ topup_chars: chars }),
      });
      const data = await res.json();
      showAlert(`Added ${chars.toLocaleString()} characters to your account!`, false);

      const meRes = await api("/v1/me");
      state.account = await meRes.json();
      $("#stat-remaining").textContent =
        state.account.remaining_chars !== null ? state.account.remaining_chars.toLocaleString() : "Unlimited";
    } catch (err) {
      showAlert(err.message, true);
    } finally {
      setBusy(btn, false);
    }
  });
});

// Auto-initialize if session key exists
if (state.apiKey) {
  initDashboard();
} else {
  setAuthMode("login");
}
