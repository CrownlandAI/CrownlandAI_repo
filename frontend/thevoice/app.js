// app.js — DOM-safe Init, persona-gated Ask, WS-Audio+Sun handling (Alpha UI 1.2)
"use strict";

/* ────────────────────────────────────────────────────────────────────────────
   WS Endpoints
   ─────────────────────────────────────────────────────────────────────────── */
const WS_ORIGIN  = (location.protocol === "https:" ? "wss://" : "ws://") + location.host;
const WS_DIALOG  = `${WS_ORIGIN}/api/thevoice/ws/dialog`;
const WS_PRELOAD = `${WS_ORIGIN}/api/thevoice/ws/preload`;

/* ────────────────────────────────────────────────────────────────────────────
   Zustand
   ─────────────────────────────────────────────────────────────────────────── */
let ws = null, SID = null;
let currentPersona = null;

let recording = false;
let mediaRecorder = null, chunks = [];

// Aktuelle Audio-Wiedergabe
let currentAudio = null;

// Audio Defaults
const DEFAULT_AUDIO_MIME = "audio/mpeg";

// Leichter Streaming-Puffer (ohne MSE)
let streamActive = false;
let streamCodec  = DEFAULT_AUDIO_MIME;
let streamChunks = [];

// MSE progressive playback state
let mseActive = false;
let mseMediaSource = null;
let mseSourceBuffer = null;
let mseQueue = [];
let mseObjectUrl = null;
let mseCodec = null;

// Simple dedup for rapid identical sends (client-side)
let _lastSent = { norm: "", t: 0 };

/* DOM-Knoten (nach DOMContentLoaded gesetzt) */
let startBtn, startScreen, mainUI, personaControls, askUI, askBtn;
let sunOutput, sunHeadline, sunSubheadline, sunBody;
let sunHistory = [];
let sunHistoryList, articleStatus;

/* ────────────────────────────────────────────────────────────────────────────
   Bootstrapping
   ─────────────────────────────────────────────────────────────────────────── */
document.addEventListener("DOMContentLoaded", initUI);

function initUI() {
  wireUI();
  openDialogWS();                 // Dialog-WS früh öffnen, um SID zu erhalten
}

/* ────────────────────────────────────────────────────────────────────────────
   UI-Wiring (nach DOM-Ready)
   ─────────────────────────────────────────────────────────────────────────── */
function wireUI() {
  const $ = (s) => document.querySelector(s);

  startBtn        = $("#start-button");
  startScreen     = $("#start-screen");
  mainUI          = $("#main-ui");
  personaControls = $("#persona-controls");
  askUI           = $("#ask-ui");
  askBtn          = document.getElementById("askBtn");      // kanonische ID

  sunOutput       = document.getElementById("sun-output");
  sunHeadline     = document.getElementById("sun-headline");
  sunSubheadline  = document.getElementById("sun-subheadline");
  sunBody         = document.getElementById("sun-body");
  sunHistoryList  = document.getElementById("sun-history-list");
  articleStatus   = document.getElementById("article-status");

  if (!startBtn || !startScreen || !mainUI || !personaControls) {
    console.error("[BOOT] Missing base nodes", { startBtn, startScreen, mainUI, personaControls });
    return;
  }

  // Start → Preload-WS
  startBtn.onclick = onStartClicked;

  // Persona-Buttons
  personaControls.querySelectorAll(".persona-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      personaControls.querySelectorAll(".persona-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      if (askUI) askUI.classList.remove("hidden");
      if (askBtn) { askBtn.disabled = true; }                 // Ask kurz sperren vor Persona-ACK
      await setPersona(btn.dataset.persona);
    });
  });

  // Ask-Button (nach Persona-ACK freischalten)
  if (askBtn) {
    askBtn.type = "button";
    askBtn.classList.remove("disabled");
    askBtn.disabled = true;
    askBtn.addEventListener("click", onAskClick);
  }
}

// ─────────────────────────────────────────────────────────────────────────────
// Dialog-WebSocket (inkl. Streaming-Hooks)
// ─────────────────────────────────────────────────────────────────────────────
function openDialogWS() {
  if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) return;

  ws = new WebSocket(WS_DIALOG);
  ws.binaryType = "arraybuffer";

  // Lokaler, klarer Streaming-Status (überschattet NICHT die globalen)
  streamActive = false;
  streamCodec  = DEFAULT_AUDIO_MIME;
  streamChunks = [];

  ws.onopen = () => console.log("[WS] dialog open");

  ws.onmessage = async (ev) => {
    // 1) Text-Frames → JSON
    if (typeof ev.data === "string") {
      const msg = safeParse(ev.data);

      // 1.1 Handshake
      if (msg?.type === "ready" && msg?.sid) {
        SID = msg.sid;
        console.log("[WS] dialog ready, sid=", SID);
        return;
      }

      // 1.2 Sofortiges Stop-Signal (vor neuer Ausgabe)
      if (msg?.type === "interrupt") {
        stopAudioPlayback();
        showArticleStatus(true); // "Writing…" anzeigen
        return;
      }

      // 1.2b Sun-Progress (optional früh)
      if (msg?.type === "sun_progress") {
        if (msg.stage === "headline" && sunHeadline)    sunHeadline.textContent    = msg.payload || "";
        if (msg.stage === "subheadline" && sunSubheadline) sunSubheadline.textContent = msg.payload || "";
        return;
      }

      // 1.3 Sun-Artikel (Textmodus)
      if (msg?.type === "sun_article" || (msg && msg.headline && msg.body)) {
        if (sunOutput && sunHeadline && sunSubheadline && sunBody) {
          sunHeadline.textContent    = msg.headline || "";
          sunSubheadline.textContent = msg.subheadline || "";
          // Body-HTML sicher einsetzen
          const safe = sanitizeHTML(msg.body || "");
          sunBody.innerHTML = safe;
          fixExternalLinks(sunBody);
          sunOutput.classList.remove("hidden");
          pushSunHistory({ headline: msg.headline || "", subheadline: msg.subheadline || "", body: safe });
          showArticleStatus(false);
        }
        return;
      }

      // 1.4 Streaming-Start/Ende (Marker vom Server)
      if (msg?.type === "audio_stream_start") {
        streamCodec  = (msg.codec && typeof msg.codec === "string") ? msg.codec : DEFAULT_AUDIO_MIME;
        streamActive = true;
        streamChunks = [];
        // Try progressive playback via MSE when server marks it or codec indicates webm/ogg
        const wantMSE = Boolean(msg && (msg.mse === true || /audio\/(webm|ogg)/i.test(streamCodec)));
        if (wantMSE && window.MediaSource && MediaSource.isTypeSupported && MediaSource.isTypeSupported(streamCodec)) {
          try { initMSE(streamCodec); }
          catch (e) { console.warn('[MSE] init failed — fallback to buffer', e); resetMSE(); }
        } else {
          resetMSE();
        }
        return;
      }
      if (msg?.type === "audio_stream_end") {
        try {
          if (mseActive && mseMediaSource) {
            try { mseMediaSource.endOfStream(); } catch {}
          } else if (streamActive && streamChunks.length) {
            const merged = mergeArrayBuffers(streamChunks);
            playBytes(merged, streamCodec);
          }
        } finally {
          streamActive = false;
          streamChunks = [];
          streamCodec  = DEFAULT_AUDIO_MIME;
          if (mseActive) {
            // Keep audio playing; cleanup later
            mseActive = false;
          }
        }
        return;
      }

      // 1.5 Diagnostik
      if (msg?.type === "diagnostic") {
        console.warn("[WS diag]", msg);
        return;
      }

      // Unbekannte Textframes ignorieren
      return;
    }

    // 2) Binary-Frames → Audio (Streaming ODER klassisch)
    if (ev.data instanceof ArrayBuffer || ev.data instanceof Blob) {
      const buffer = ev.data instanceof Blob ? await ev.data.arrayBuffer() : ev.data;
      if (streamActive) {
        if (mseActive && mseSourceBuffer) {
          appendToMSE(buffer);
        } else {
          streamChunks.push(buffer);
        }
      } else {
        playBytes(buffer, streamCodec);
      }
      return;
    }

    console.warn("[WS] Unhandled frame:", ev.data);
  };

  ws.onerror  = (e) => console.warn("[WS] dialog error", e);
  ws.onclose  = () => { SID = null; };
}

/* ────────────────────────────────────────────────────────────────────────────
   Persona-ACK (mit Dialog-SID)
   ─────────────────────────────────────────────────────────────────────────── */
async function setPersona(p) {
  if (!SID) {
    console.warn("[Persona] No dialog SID yet; aborting ACK");
    return;
  }
  const r = await fetch("/api/thevoice/persona", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Session-ID": SID,          // Dialog-Session koppeln
    },
    body: JSON.stringify({ persona: p })
  });
  if (!r.ok) throw new Error("persona ack failed");

  currentPersona = p;               // Gate schließen
  if (askBtn) {
    askBtn.disabled = false;
    askBtn.classList.remove("disabled");
  }

  // Falls Sun → Lese-Modus prominent machen
  try {
    const ack = await r.json();
    if ((ack?.io_mode || "").toLowerCase() === "text" || p.toLowerCase() === "sun") {
      stopAudioPlayback();
      sunOutput?.classList.remove("hidden");
    }
  } catch {}
}

/* ────────────────────────────────────────────────────────────────────────────
   Start/Preload (neutrale Begrüßung)
   ─────────────────────────────────────────────────────────────────────────── */
function onStartClicked() {
  console.debug("[UI] Start button clicked");

  const preloadWS = new WebSocket(WS_PRELOAD);
  const preloadChunks = [];
  preloadWS.binaryType = "arraybuffer";

  preloadWS.onopen = () => console.debug("[WS] Preload connected");

  preloadWS.onmessage = (e) => {
    // SID aus Preload wird bewusst ignoriert (nur Dialog-WS liefert die Session)
    const msg = safeParse(typeof e.data === "string" ? e.data : null);
    if (msg && msg.type === "ready" && msg.sid) return;

    if (e.data instanceof ArrayBuffer) {
      preloadChunks.push(e.data);
    } else if (e.data instanceof Blob) {
      e.data.arrayBuffer().then((buf) => preloadChunks.push(buf));
    }
  };

  preloadWS.onerror = (e) => console.error("[WS] Preload error:", e);

  preloadWS.onclose = () => {
    console.debug("[WS] Preload closed");
    if (preloadChunks.length) {
      playBytes(mergeArrayBuffers(preloadChunks), DEFAULT_AUDIO_MIME);
    } else {
      console.warn("Preload closed without audio payload");
    }
    // UI-Switch
    startScreen?.classList.add("hidden");
    mainUI?.classList.remove("hidden");
  };
}

/* ────────────────────────────────────────────────────────────────────────────
   Ask-Button: Aufnahme → ASR → Dialog-WS
   ─────────────────────────────────────────────────────────────────────────── */
function onAskClick(e) {
  e.preventDefault();
  if (!SID || !currentPersona || !askBtn || askBtn.disabled) return;
  if (!recording) startRecording(); else stopRecording();
}

function uiSetRecording(on) {
  recording = on;
  if (askBtn) {
    askBtn.textContent = on ? "Stop" : "Ask a Question";
    askBtn.classList.toggle("recording", on); // CSS: #askBtn.recording { background: #ffd400; ... }
  }
}

async function startRecording() {
  try {
    const codec = (window.MediaRecorder && (
      MediaRecorder.isTypeSupported("audio/webm;codecs=opus") ? "audio/webm;codecs=opus" :
      (MediaRecorder.isTypeSupported("audio/webm") ? "audio/webm" : null)
    ));
    if (!codec) {
      console.error("MediaRecorder: audio/webm not supported");
      return;
    }

    const stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      }
    });
    chunks = [];
    mediaRecorder = new MediaRecorder(stream, { mimeType: codec });

    mediaRecorder.ondataavailable = (e) => { if (e.data && e.data.size) chunks.push(e.data); };
    mediaRecorder.onstop = async () => {
      const blob = new Blob(chunks, { type: "audio/webm" });
      if (blob.size < 2048) { uiSetRecording(false); return; }
      await sendAsr(blob);
      uiSetRecording(false);
      try { stream.getTracks().forEach(t => t.stop()); } catch {}
    };

    mediaRecorder.start();
    uiSetRecording(true);
    startSilenceDetector(stream, mediaRecorder);  // Silence-Stop statt fester Dauer
  } catch (e) {
    console.error("getUserMedia failed", e);
    uiSetRecording(false);
  }
}

function stopRecording() {
  try { if (mediaRecorder && mediaRecorder.state === "recording") mediaRecorder.stop(); }
  catch { /* noop */ }
}

async function sendAsr(blob) {
  const res = await fetch("/api/thevoice/asr", {
    method: "POST",
    headers: {
      "Content-Type": "audio/webm",
      ...(SID ? { "X-Session-ID": SID } : {}),
    },
    body: blob
  });
  if (!res.ok) { console.error("ASR failed", res.status); return; }
  const { text } = await res.json();
  console.debug("[ASR]", text);

  if (!text || !text.trim()) return;

  // Deduplicate identical utterances within 3s window
  const norm = text.trim().toLowerCase();
  const now = Date.now();
  if (_lastSent.norm === norm && (now - _lastSent.t) < 3000) {
    console.debug("[ASR] duplicate suppressed");
    return;
  }
  _lastSent = { norm, t: now };

  if (ws && ws.readyState === WebSocket.OPEN) {
    ws.send(text);
  } else if (ws) {
    // Falls 'ready' noch nicht kam, später senden
    const pending = text;
    const handler = (ev) => {
      const msg = safeParse(ev.data);
      if (msg && msg.type === "ready" && msg.sid && pending) {
        ws.send(pending);
        ws.removeEventListener("message", handler);
      }
    };
    ws.addEventListener("message", handler);
  }
}

/* ────────────────────────────────────────────────────────────────────────────
   Audio utils
   ─────────────────────────────────────────────────────────────────────────── */
function playBytes(data, mime) {
  const type = (typeof mime === "string" && mime) ? mime : DEFAULT_AUDIO_MIME;

  let blob = null;
  if (data instanceof ArrayBuffer) {
    blob = new Blob([data], { type });
  } else if (data instanceof Blob) {
    blob = data.type ? data : new Blob([data], { type });
  }
  if (!blob || blob.size === 0) {
    console.warn("[AUDIO] Empty blob");
    return;
  }

  const url = URL.createObjectURL(blob);
  if (currentAudio) {
    try { currentAudio.pause(); } catch {}
    try { currentAudio.src = ""; } catch {}
    currentAudio = null;
  }
  const audio = new Audio(url);
  currentAudio = audio;

  // Objekt-URL freigeben, wenn fertig/fehler
  const revoke = () => { try { URL.revokeObjectURL(url); } catch {} };
  audio.addEventListener("ended", revoke, { once: true });
  audio.addEventListener("error", revoke, { once: true });

  audio.play().catch((err) => console.error("[AUDIO] play failed:", err));
}

function startSilenceDetector(stream, mediaRecorder) {
  const AudioCtx = window.AudioContext || window.webkitAudioContext;
  const ctx = new AudioCtx();
  const src = ctx.createMediaStreamSource(stream);
  const analyser = ctx.createAnalyser();
  analyser.fftSize = 2048;
  src.connect(analyser);

  const data = new Uint8Array(analyser.fftSize);
  let silenceMs = 0, elapsed = 0;
  const step = 50, rmsThreshold = 0.012, maxMs = 15000, holdMs = 1600;

  function tick() {
    analyser.getByteTimeDomainData(data);
    let sum = 0;
    for (let i = 0; i < data.length; i++) {
      const v = (data[i] - 128) / 128;
      sum += v * v;
    }
    const rms = Math.sqrt(sum / data.length);

    if (rms < rmsThreshold) {
      silenceMs += step;
    } else {
      silenceMs = 0;
    }

    elapsed += step;

    if (silenceMs >= holdMs || elapsed >= maxMs) {
      try { mediaRecorder.stop(); } catch {}
      try { ctx.close(); } catch {}
      return;
    }
    setTimeout(tick, step);
  }

  setTimeout(tick, step);
}

function mergeArrayBuffers(buffers) {
  const total = buffers.reduce((n, b) => n + b.byteLength, 0);
  const out = new Uint8Array(total);
  let offset = 0;
  for (const b of buffers) {
    out.set(new Uint8Array(b), offset);
    offset += b.byteLength;
  }
  return out.buffer;
}

function stopAudioPlayback() {
  try {
    if (currentAudio) {
      try { currentAudio.pause(); } catch {}
      try { currentAudio.src = ""; } catch {}
      currentAudio = null;
    }
    resetMSE();
  } catch (e) {
    console.warn("[UI] Audio stop failed:", e);
  }
}

/* ────────────────────────────────────────────────────────────────────────────
   Sanitizing + Link-Härtung + History
   ─────────────────────────────────────────────────────────────────────────── */
function sanitizeHTML(html) {
  if (window.DOMPurify) {
    return DOMPurify.sanitize(html, {
      ALLOWED_TAGS: ['p','ul','ol','li','em','strong','a','h1','h2','h3','blockquote','code','pre','section','div'],
      ALLOWED_ATTR: ['href','title','target','rel'],
      FORBID_ATTR: ['style','on*']
    });
  }
  // minimaler Notfall-Fallback
  return String(html || "").replace(/<script[\s\S]*?>[\s\S]*?<\/script>/gi, "");
}

function fixExternalLinks(root) {
  try {
    root.querySelectorAll('a').forEach(a => {
      const href = a.getAttribute('href') || '';
      if (href.startsWith('http')) {
        a.setAttribute('target','_blank');
        a.setAttribute('rel','noopener');
      }
    });
  } catch {}
}

function showArticleStatus(on) {
  if (!articleStatus) return;
  articleStatus.classList.toggle('hidden', !on);
}

function pushSunHistory(item) {
  sunHistory.unshift({ ts: Date.now(), ...item });
  sunHistory = sunHistory.slice(0, 10);
  if (!sunHistoryList) return;
  sunHistoryList.innerHTML = sunHistory
    .map((it, i) => `<li><button type="button" data-i="${i}" class="history-item">${escapeHtml(it.headline||'Untitled')}</button></li>`)
    .join("");
  sunHistoryList.parentElement?.classList.remove("hidden");
  sunHistoryList.querySelectorAll('.history-item').forEach(btn => {
    btn.addEventListener('click', (e) => {
      const i = Number(e.currentTarget.getAttribute('data-i')||'0');
      const it = sunHistory[i]; if (!it) return;
      sunHeadline.textContent    = it.headline || "";
      sunSubheadline.textContent = it.subheadline || "";
      sunBody.innerHTML          = it.body || "";
      fixExternalLinks(sunBody);
    });
  });
}

function escapeHtml(s){return String(s||"").replace(/[&<>"']/g,m=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[m]));}

/* ────────────────────────────────────────────────────────────────────────────
   Helpers
   ─────────────────────────────────────────────────────────────────────────── */
function safeParse(s) {
  try { return s ? JSON.parse(s) : null; }
  catch { return null; }
}

/* ────────────────────────────────────────────────────────────────────────────
   MSE helpers (progressive playback)
   ─────────────────────────────────────────────────────────────────────────── */
function initMSE(mime) {
  resetMSE();
  mseCodec = mime;
  mseMediaSource = new MediaSource();
  mseActive = true;
  mseQueue = [];

  const url = URL.createObjectURL(mseMediaSource);
  if (!currentAudio) currentAudio = new Audio();
  currentAudio.src = url;
  mseObjectUrl = url;

  mseMediaSource.addEventListener('sourceopen', () => {
    try {
      mseSourceBuffer = mseMediaSource.addSourceBuffer(mseCodec);
      mseSourceBuffer.mode = 'sequence';
      mseSourceBuffer.addEventListener('updateend', () => {
        if (!mseSourceBuffer || !mseQueue.length || mseSourceBuffer.updating) return;
        const next = mseQueue.shift();
        try { mseSourceBuffer.appendBuffer(next); } catch (e) { console.warn('[MSE] append failed', e); }
      });
      currentAudio.play().catch(() => {});
    } catch (e) {
      console.warn('[MSE] SourceBuffer init failed', e);
      resetMSE();
    }
  });
}

function appendToMSE(buffer) {
  if (!mseActive || !mseSourceBuffer) return;
  if (mseSourceBuffer.updating) {
    mseQueue.push(buffer);
  } else {
    try { mseSourceBuffer.appendBuffer(buffer); }
    catch (e) {
      console.warn('[MSE] appendBuffer error', e);
      mseQueue.push(buffer);
    }
  }
}

function resetMSE() {
  try {
    if (mseSourceBuffer) {
      try { mseSourceBuffer.abort(); } catch {}
    }
    if (mseMediaSource && mseMediaSource.readyState === 'open') {
      try { mseMediaSource.endOfStream(); } catch {}
    }
  } catch {}
  try { if (mseObjectUrl) URL.revokeObjectURL(mseObjectUrl); } catch {}
  mseActive = false;
  mseMediaSource = null;
  mseSourceBuffer = null;
  mseQueue = [];
  mseObjectUrl = null;
  mseCodec = null;
}
