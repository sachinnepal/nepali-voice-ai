const state = {
  apiKey: sessionStorage.getItem("nepaliVoiceApiKey") || "",
  geminiKey: localStorage.getItem("nepaliGeminiApiKey") || "",
  voices: [],
  selectedVoiceId: "",
  history: []
};

const $ = (selector) => document.querySelector(selector);
const elements = {
  apiKey: $("#api-key"),
  geminiKey: $("#gemini-key"),
  voiceSelect: $("#voice-select"),
  status: $("#connection-status"),
  notice: $("#notice"),
  chatBox: $("#chat-box"),
  chatForm: $("#chat-form"),
  userInput: $("#user-input"),
  sendBtn: $("#send-btn"),
  clearBtn: $("#clear-chat"),
};

elements.apiKey.value = state.apiKey;
elements.geminiKey.value = state.geminiKey;

function setStatus(msg, kind = "muted") {
  elements.status.textContent = msg;
  elements.status.className = `status ${kind}`;
}
function showNotice(msg, error = false) {
  elements.notice.textContent = msg;
  elements.notice.className = `notice ${error ? "error" : ""}`;
}
function clearNotice() { elements.notice.className = "notice hidden"; }

async function api(path, options = {}) {
  if (!state.apiKey) throw new Error("Connect with an API key first.");
  const headers = new Headers(options.headers || {});
  headers.set("X-API-Key", state.apiKey);
  if (options.body && typeof options.body === "string") {
    headers.set("Content-Type", "application/json");
  }
  const res = await fetch(path, { ...options, headers });
  if (!res.ok) {
    let body = null;
    try { body = await res.json(); } catch {}
    throw new Error(body?.detail || body?.message || "Request failed.");
  }
  return res;
}

async function loadVoices() {
  const res = await api("/v1/voices");
  state.voices = (await res.json()).voices;
  elements.voiceSelect.innerHTML = '<option value="">Select voice</option>';
  for (const v of state.voices) {
    const opt = new Option(`${v.name} (${v.type})`, v.id);
    elements.voiceSelect.add(opt);
  }
  if (state.voices.length) {
    state.selectedVoiceId = state.voices[0].id;
    elements.voiceSelect.value = state.selectedVoiceId;
  }
  setStatus("Connected", "ok");
}

async function connect(e) {
  if (e) e.preventDefault();
  let key = elements.apiKey.value.trim();
  if (key.startsWith("API_KEY=")) key = key.replace(/^API_KEY=/, "").trim();
  state.apiKey = key;
  state.geminiKey = elements.geminiKey.value.trim();
  sessionStorage.setItem("nepaliVoiceApiKey", state.apiKey);
  localStorage.setItem("nepaliGeminiApiKey", state.geminiKey);
  clearNotice();
  try {
    await loadVoices();
  } catch (err) {
    setStatus("Connection failed", "error");
    showNotice(err.message, true);
  }
}

function appendUserBubble(text) {
  const div = document.createElement("div");
  div.className = "message-bubble user";
  div.textContent = text;
  elements.chatBox.appendChild(div);
  elements.chatBox.scrollTop = elements.chatBox.scrollHeight;
}

function appendAssistantBubble(text, audioUrl) {
  const div = document.createElement("div");
  div.className = "message-bubble assistant";
  div.innerHTML = `
    <div class="agent-header">Nepali Support Agent</div>
    <div></div>
    ${audioUrl ? `
      <div class="agent-audio">
        <audio controls src="${audioUrl}"></audio>
        <a class="button quiet" href="${audioUrl}" download="response.wav" style="min-height:30px; padding:0 10px;">WAV</a>
      </div>
    ` : ''}
  `;
  div.querySelector("div:nth-child(2)").textContent = text;
  elements.chatBox.appendChild(div);
  elements.chatBox.scrollTop = elements.chatBox.scrollHeight;
  if (audioUrl) {
    const player = div.querySelector("audio");
    player.play().catch(() => {});
  }
}

async function sendMessage(e) {
  if (e) e.preventDefault();
  const text = elements.userInput.value.trim();
  if (!text) return;
  if (!state.selectedVoiceId) return showNotice("Please select a voice model.", true);

  appendUserBubble(text);
  elements.userInput.value = "";
  elements.sendBtn.disabled = true;
  elements.sendBtn.textContent = "Agent thinking & speaking…";
  clearNotice();

  try {
    const res = await api("/v1/chat-support", {
      method: "POST",
      body: JSON.stringify({
        text,
        voice_id: state.selectedVoiceId,
        history: state.history,
        gemini_api_key: state.geminiKey || null
      })
    });
    const data = await res.json();
    state.history = data.history;
    appendAssistantBubble(data.response_text, data.audio_url);
  } catch (err) {
    showNotice(err.message, true);
  } finally {
    elements.sendBtn.disabled = false;
    elements.sendBtn.textContent = "Send & Speak";
  }
}

elements.voiceSelect.addEventListener("change", (e) => { state.selectedVoiceId = e.target.value; });
$("#connect-form").addEventListener("submit", connect);
elements.chatForm.addEventListener("submit", sendMessage);

elements.clearBtn.addEventListener("click", () => {
  state.history = [];
  elements.chatBox.innerHTML = `
    <div class="message-bubble assistant">
      <div class="agent-header">Nepali Support Agent</div>
      <div>नमस्ते! म तपाईंको नेपाली ग्राहक सेवा सहायक हुँ। म तपाईंलाई कसरी सहयोग गर्न सक्छु?</div>
    </div>
  `;
  showNotice("Chat history cleared.");
});

document.querySelectorAll(".chip").forEach((chip) => {
  chip.addEventListener("click", () => {
    elements.userInput.value = chip.dataset.text;
    elements.userInput.focus();
  });
});

if (state.apiKey) connect();
