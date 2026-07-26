// Ootsav Creative Studio — frontend
//
// Talks to server.py over:
//   GET  /api/state    -> current conversation state (for reloads)
//   POST /api/message  -> SSE stream of this turn's events
//   POST /api/upload    -> add a reference image
//   POST /api/reset     -> start a new creative from scratch

const messagesEl = document.getElementById("messages");
const composerEl = document.getElementById("composer");
const textInputEl = document.getElementById("textInput");
const sendBtn = document.getElementById("sendBtn");
const dropzoneEl = document.getElementById("dropzone");
const fileInputEl = document.getElementById("fileInput");
const thumbGridEl = document.getElementById("thumbGrid");
const stagePillEl = document.getElementById("stagePill");
const refCapLabelEl = document.getElementById("refCapLabel");
const refHintEl = document.getElementById("refHint");
const restartBtn = document.getElementById("restartBtn");

let renderedCount = 0;           // how many entries of messages[] are in the DOM
const renderedImageUrls = new Set();
const renderedVideoUrls = new Set();
let currentSlateEl = null;       // the in-progress Director's Slate, if any
let typingEl = null;              // the "..." typing indicator bubble, if showing

const STAGE_LABELS = {
  collecting_required_fields: "collecting brief",
  collecting_additional_context: "final touches",
  ready_to_generate: "generating",
  reviewing_image: "reviewing",
};

// ---------------------------------------------------- rendering helpers --

function scrollToBottom() {
  messagesEl.scrollTop = messagesEl.scrollHeight;
}

function addBubble(role, text) {
  const el = document.createElement("div");
  el.className = `bubble ${role}`;
  el.textContent = text;
  messagesEl.appendChild(el);
  scrollToBottom();
  return el;
}

function addStatus(text) {
  const el = document.createElement("div");
  el.className = "bubble status";
  el.textContent = text;
  messagesEl.appendChild(el);
  scrollToBottom();
  return el;
}

function showTyping() {
  if (typingEl) return typingEl; // already showing
  const el = document.createElement("div");
  el.className = "bubble typing";
  el.innerHTML = `
    <span class="typing-dot"></span>
    <span class="typing-dot"></span>
    <span class="typing-dot"></span>
  `;
  messagesEl.appendChild(el);
  scrollToBottom();
  typingEl = el;
  return el;
}

function hideTyping() {
  if (typingEl) {
    typingEl.remove();
    typingEl = null;
  }
}

function addSlate(prompt) {
  const el = document.createElement("div");
  el.className = "slate";
  el.innerHTML = `
    <div class="slate-stripe"></div>
    <div class="slate-body">
      <div class="slate-label">Creative Director — Scene Brief</div>
      <div class="slate-prompt"></div>
      <div class="slate-generating">
        <span class="dot-pulse"></span>
        <span class="generating-text">Generating your creative...</span>
      </div>
    </div>
  `;
  el.querySelector(".slate-prompt").textContent = prompt;
  messagesEl.appendChild(el);
  scrollToBottom();
  return el;
}

function finishSlate(el) {
  if (!el) return;
  const status = el.querySelector(".slate-generating");
  if (status) status.remove();
}

function addMediaCard(url, kind) {
  // NOT rendering an <img>/<video> element at all anymore — instead a
  // plain link the user clicks to open the raw URL in a new tab. This
  // sidesteps the "generated media silently doesn't display" problem
  // entirely, since there's no image/video element that can fail to
  // load in the first place.
  const el = document.createElement("a");
  el.className = "media-link";
  el.href = url;
  el.target = "_blank";
  el.rel = "noopener";

  const icon = kind === "video" ? "▶" : "🖼";
  const label = kind === "video" ? "Generated video ready" : "Generated image ready";

  el.innerHTML = `
    <span class="media-link-icon">${icon}</span>
    <span class="media-link-text">
      <span class="media-link-title">${label}</span>
      <span class="media-link-sub">Click to open in a new tab</span>
    </span>
  `;

  messagesEl.appendChild(el);
  scrollToBottom();
}

function renderNewMedia(state) {
  for (const url of state.generated_image_urls || []) {
    if (!renderedImageUrls.has(url)) {
      renderedImageUrls.add(url);
      addMediaCard(url, "image");
    }
  }
  for (const url of state.generated_video_urls || []) {
    if (!renderedVideoUrls.has(url)) {
      renderedVideoUrls.add(url);
      addMediaCard(url, "video");
    }
  }
}

function renderThumbnails(pending) {
  thumbGridEl.innerHTML = "";
  for (const item of pending) {
    const div = document.createElement("div");
    div.className = "thumb";
    div.innerHTML = `<img src="${item.url}" alt="${item.name}" />`;
    thumbGridEl.appendChild(div);
  }
}

function applySidebar(state) {
  renderThumbnails(state.pending_reference_images || []);

  refCapLabelEl.textContent = ` (max ${state.max_reference_images})`;
  refHintEl.textContent = state.is_reel
    ? "This is a reel — only one reference image carries through to the video model."
    : "Add up to " + state.max_reference_images + " images while you're building a post.";

  const label = STAGE_LABELS[state.conversation_stage] || state.conversation_stage;
  stagePillEl.textContent = label;
  stagePillEl.classList.toggle(
    "active",
    state.conversation_stage === "ready_to_generate" || state.conversation_stage === "reviewing_image"
  );
}

function renderFullState(state) {
  // Used on initial load / after reset — (re)builds the whole thread.
  messagesEl.innerHTML = "";
  renderedImageUrls.clear();
  renderedVideoUrls.clear();
  renderedCount = 0;
  typingEl = null; // the node above was just wiped out with innerHTML = ""

  for (const m of state.messages) {
    addBubble(m.role === "user" ? "user" : "assistant", m.content);
  }
  renderedCount = state.messages.length;

  renderNewMedia(state);
  applySidebar(state);
}

// ---------------------------------------------------- chat turn (SSE) --

async function sendMessage(text) {
  addBubble("user", text);
  textInputEl.value = "";
  textInputEl.disabled = true;
  sendBtn.disabled = true;
  currentSlateEl = null;
  showTyping();

  let response;
  try {
    response = await fetch("/api/message", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    });
  } catch (err) {
    hideTyping();
    addStatus(`Couldn't reach the server: ${err}`);
    textInputEl.disabled = false;
    sendBtn.disabled = false;
    return;
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });
    const blocks = buffer.split("\n\n");
    buffer = blocks.pop(); // last (possibly incomplete) block stays in the buffer

    for (const block of blocks) {
      if (!block.trim()) continue;

      let eventName = "message";
      let dataLine = "";
      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) eventName = line.slice(6).trim();
        if (line.startsWith("data:")) dataLine = line.slice(5).trim();
      }

      let data = {};
      try { data = JSON.parse(dataLine); } catch { /* ignore */ }

      handleEvent(eventName, data);
    }
  }

  hideTyping();
  textInputEl.disabled = false;
  sendBtn.disabled = false;
  textInputEl.focus();
}

function handleEvent(eventName, data) {
  hideTyping(); // any real event means something is actually happening now

  if (eventName === "status") {
    addStatus(data.message);
  } else if (eventName === "director_prompt") {
    currentSlateEl = addSlate(data.final_prompt);
  } else if (eventName === "done") {
    finishSlate(currentSlateEl);
    currentSlateEl = null;

    // Only append the NEW assistant message(s) — the user's own message
    // for this turn was already shown optimistically above.
    const newEntries = data.messages.slice(renderedCount + 1);
    for (const m of newEntries) {
      addBubble(m.role === "user" ? "user" : "assistant", m.content);
    }
    renderedCount = data.messages.length;

    renderNewMedia(data);
    applySidebar(data);
  } else if (eventName === "error") {
    finishSlate(currentSlateEl);
    currentSlateEl = null;
    addStatus(`Something went wrong: ${data.message}`);
  }
}

// ---------------------------------------------------- uploads --

async function uploadFile(file) {
  const formData = new FormData();
  formData.append("file", file);

  const response = await fetch("/api/upload", { method: "POST", body: formData });
  if (!response.ok) {
    addStatus("That upload didn't go through — try again?");
    return;
  }
  const state = await response.json();
  applySidebar(state);
}

dropzoneEl.addEventListener("click", () => fileInputEl.click());

fileInputEl.addEventListener("change", () => {
  for (const file of fileInputEl.files) uploadFile(file);
  fileInputEl.value = "";
});

["dragover", "dragenter"].forEach((evt) =>
  dropzoneEl.addEventListener(evt, (e) => {
    e.preventDefault();
    dropzoneEl.classList.add("drag-over");
  })
);
["dragleave", "drop"].forEach((evt) =>
  dropzoneEl.addEventListener(evt, (e) => {
    e.preventDefault();
    dropzoneEl.classList.remove("drag-over");
  })
);
dropzoneEl.addEventListener("drop", (e) => {
  const files = e.dataTransfer.files;
  for (const file of files) uploadFile(file);
});

// ---------------------------------------------------- composer / restart --

composerEl.addEventListener("submit", (e) => {
  e.preventDefault();
  const text = textInputEl.value.trim();
  if (!text) return;
  sendMessage(text);
});

restartBtn.addEventListener("click", async () => {
  if (!confirm("Start a brand new creative? This clears the current conversation.")) return;
  const response = await fetch("/api/reset", { method: "POST" });
  const state = await response.json();
  renderFullState(state);
});

// ---------------------------------------------------- boot --

(async function init() {
  const response = await fetch("/api/state");
  const state = await response.json();
  renderFullState(state);

  if (state.messages.length === 0) {
    addBubble(
      "assistant",
      "Hi! I'm the Ootsav marketing assistant. What would you like to create today — a post, a story, or a reel?"
    );
  }
})();