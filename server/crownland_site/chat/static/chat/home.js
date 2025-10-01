/* chat/home.js — Voice-first The Voice UI (ported from the original app.js)
   - Dialog WS early to get SID (waitForSid before persona)
   - Start plays Preload greeting
   - Persona ACK with X-Session-ID
   - Ask uses mic → ASR → send transcript over WS
   - Sun persona renders article text only (no chat box)
*/
(function(){
  'use strict';

  // Endpoints
  const WS_ORIGIN  = (location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host;
  const WS_DIALOG  = `${WS_ORIGIN}/api/thevoice/ws/dialog`;
  const WS_PRELOAD = `${WS_ORIGIN}/api/thevoice/ws/preload`;

  // State
  let ws = null;
  let SID = null;
  let currentPersona = null;
  let recording = false;
  let mediaRecorder = null;
  let chunks = [];
  let currentAudio = null;

  const DEFAULT_AUDIO_MIME = 'audio/mpeg';
  let streamActive = false;
  let streamCodec  = DEFAULT_AUDIO_MIME;
  let streamChunks = [];

  // DOM nodes
  let startBtn, startScreen, mainUI, personaControls, askUI, askBtn;
  let sunOutput, sunHeadline, sunSubheadline, sunBody, sunHistoryList, articleStatus;
  let sunHistory = [];

  document.addEventListener('DOMContentLoaded', initUI);

  function $(s, root){ return (root||document).querySelector(s); }
  function $all(s, root){ return Array.from((root||document).querySelectorAll(s)); }

  function initUI(){
    // Map nodes
    startBtn        = $('#start-button');
    startScreen     = $('#start-screen');
    mainUI          = $('#main-ui');
    personaControls = $('#persona-controls');
    askUI           = $('#ask-ui');
    askBtn          = $('#askBtn');

    sunOutput       = $('#sun-output');
    sunHeadline     = $('#sun-headline');
    sunSubheadline  = $('#sun-subheadline');
    sunBody         = $('#sun-body');
    sunHistoryList  = $('#sun-history-list');
    articleStatus   = $('#article-status');

    // Wire
    if (startBtn) startBtn.addEventListener('click', onStartClicked);
    if (askBtn) {
      askBtn.type = 'button';
      askBtn.disabled = true; // enable after persona ack
      askBtn.addEventListener('click', onAskClick);
    }

    if (personaControls){
      personaControls.querySelectorAll('.persona-btn').forEach((btn) => {
        btn.addEventListener('click', async () => {
          personaControls.querySelectorAll('.persona-btn').forEach((b) => b.classList.remove('active'));
          btn.classList.add('active');
          if (askUI) askUI.classList.remove('hidden');
          if (askBtn) askBtn.disabled = true;

          const p = (btn.dataset.persona || '').toLowerCase();
          await waitForSid();
          try {
            const data = await setPersona(p);
            currentPersona = p;
            if (askBtn) askBtn.disabled = false;
            if ((data?.io_mode || '').toLowerCase() === 'text' || p === 'sun') {
              stopAudioPlayback();
              if (sunOutput) sunOutput.classList.remove('hidden');
            }
          } catch (e) {
            console.warn('[Persona] ACK failed', e);
          }
        });
      });
    }

    // Open dialog WS early to acquire SID
    openDialogWS();

    // Click‑dummy for other bots for now
    $all('.bot-card .start-voice, .bot-card .start-text').forEach((b) => {
      const card = b.closest('.bot-card');
      if (card && card.dataset.prompt !== 'thevoice'){
        b.addEventListener('click', (e) => { e.preventDefault(); notifySoon(b); });
      }
    });
  }

  function notifySoon(node){ try { node.blur(); } catch {} console.log('[UI] Feature coming soon'); }

  // WS: Dialog
  function openDialogWS(){
    if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) return;
    ws = new WebSocket(WS_DIALOG);
    ws.binaryType = 'arraybuffer';
    streamActive = false; streamCodec = DEFAULT_AUDIO_MIME; streamChunks = [];
    ws.onmessage = onDialogMessage;
    ws.onerror   = (e) => console.warn('[WS] dialog error', e);
    ws.onclose   = () => { SID = null; };
  }

  async function waitForSid(timeoutMs=5000){
    const t0 = Date.now();
    while (!SID && Date.now()-t0 < timeoutMs){
      await new Promise(r => setTimeout(r, 30));
    }
    if (!SID) throw new Error('No SID from dialog');
  }

  function onDialogMessage(ev){
    if (typeof ev.data === 'string'){
      const msg = safeParse(ev.data);
      if (msg?.type === 'ready' && msg?.sid){ SID = msg.sid; return; }
      if (msg?.type === 'interrupt'){ stopAudioPlayback(); showArticleStatus(true); return; }
      if (msg?.type === 'sun_progress') { showArticleStatus(true); return; }
      if (msg?.type === 'sun_article' || (msg && msg.headline && msg.body)){
        if (sunOutput && sunHeadline && sunSubheadline && sunBody){
          sunHeadline.textContent    = msg.headline || '';
          sunSubheadline.textContent = msg.subheadline || '';
          const safe = sanitizeHTML(msg.body || '');
          sunBody.innerHTML = safe;
          fixExternalLinks(sunBody);
          sunOutput.classList.remove('hidden');
          showArticleStatus(false);
          pushSunHistory({ headline: msg.headline || '', subheadline: msg.subheadline || '', body: safe });
        }
        return;
      }
      if (msg?.type === 'audio_stream_start'){
        streamCodec  = (msg.codec && typeof msg.codec === 'string') ? msg.codec : DEFAULT_AUDIO_MIME;
        streamActive = true; streamChunks = []; return;
      }
      if (msg?.type === 'audio_stream_end'){
        try {
          if (streamActive && streamChunks.length){
            const merged = mergeArrayBuffers(streamChunks);
            playBytes(merged, streamCodec);
          }
        } finally { streamActive = false; streamChunks = []; streamCodec = DEFAULT_AUDIO_MIME; }
        return;
      }
      if (msg?.type === 'diagnostic'){ console.warn('[WS diag]', msg); return; }
      return;
    }
    // Binary frames → audio (streaming or classic)
    (async () => {
      const buffer = ev.data instanceof Blob ? await ev.data.arrayBuffer() : ev.data;
      if (streamActive) streamChunks.push(buffer); else playBytes(buffer, streamCodec);
    })();
  }

  // Persona ACK
  async function setPersona(p){
    if (!SID) throw new Error('No SID');
    const r = await fetch('/api/thevoice/persona', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Session-ID': SID },
      body: JSON.stringify({ persona: p })
    });
    if (!r.ok) throw new Error('persona ack failed');
    return r.json().catch(() => ({}));
  }

  // Start/Preload
  function onStartClicked(){
    const preloadWS = new WebSocket(WS_PRELOAD);
    const preloadChunks = [];
    preloadWS.binaryType = 'arraybuffer';
    preloadWS.onmessage = (e) => {
      if (typeof e.data === 'string'){
        const msg = safeParse(e.data); if (msg?.type === 'ready') return;
      }
      if (e.data instanceof ArrayBuffer) preloadChunks.push(e.data);
      else if (e.data instanceof Blob) e.data.arrayBuffer().then((buf)=> preloadChunks.push(buf));
    };
    preloadWS.onclose = () => {
      if (preloadChunks.length) playBytes(mergeArrayBuffers(preloadChunks), DEFAULT_AUDIO_MIME);
      if (startScreen) startScreen.classList.add('hidden');
      if (mainUI)      mainUI.classList.remove('hidden');
    };
    preloadWS.onerror = (e) => console.warn('[WS] preload error', e);
  }

  // Ask: Mic → ASR → WS
  function onAskClick(e){
    e.preventDefault();
    if (!SID || !currentPersona || !askBtn || askBtn.disabled) return;
    if (!recording) startRecording(); else stopRecording();
  }

  function uiSetRecording(on){
    recording = on;
    if (askBtn){
      askBtn.textContent = on ? 'Stop' : 'Ask a Question';
      askBtn.classList.toggle('recording', on);
    }
  }

  async function startRecording(){
    try{
      const codec = (window.MediaRecorder && (
        MediaRecorder.isTypeSupported('audio/webm;codecs=opus') ? 'audio/webm;codecs=opus' :
        (MediaRecorder.isTypeSupported('audio/webm') ? 'audio/webm' : null)
      ));
      if (!codec) { console.error('MediaRecorder: audio/webm not supported'); return; }
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      chunks = [];
      mediaRecorder = new MediaRecorder(stream, { mimeType: codec });
      mediaRecorder.ondataavailable = (e) => { if (e.data && e.data.size) chunks.push(e.data); };
      mediaRecorder.onstop = async () => {
        const blob = new Blob(chunks, { type: 'audio/webm' });
        if (blob.size < 2048){ uiSetRecording(false); return; }
        await sendAsr(blob);
        uiSetRecording(false);
        try { stream.getTracks().forEach(t => t.stop()); } catch {}
      };
      mediaRecorder.start();
      uiSetRecording(true);
      startSilenceDetector(stream, mediaRecorder);
    } catch (e){ console.error('getUserMedia failed', e); uiSetRecording(false); }
  }

  function stopRecording(){ try { if (mediaRecorder && mediaRecorder.state === 'recording') mediaRecorder.stop(); } catch {} }

  async function sendAsr(blob){
    const res = await fetch('/api/thevoice/asr', {
      method: 'POST',
      headers: { 'Content-Type': 'audio/webm', ...(SID ? { 'X-Session-ID': SID } : {}), },
      body: blob
    });
    if (!res.ok){ console.error('ASR failed', res.status); return; }
    const { text } = await res.json();
    if (!text || !text.trim()) return;
    if (ws && ws.readyState === WebSocket.OPEN) { ws.send(text); }
    else if (ws) {
      const pending = text;
      const handler = (ev) => {
        try{ const msg = safeParse(ev.data); if (msg?.type === 'ready' && pending){ ws.send(pending); ws.removeEventListener('message', handler); } }catch{}
      };
      ws.addEventListener('message', handler);
      openDialogWS();
    }
  }

  // Audio playback helpers
  function playBytes(buffer, mime){
    try {
      stopAudioPlayback();
      const blob = new Blob([buffer], { type: mime || DEFAULT_AUDIO_MIME });
      const url  = URL.createObjectURL(blob);
      const audio = new Audio(url);
      currentAudio = audio;
      audio.play().finally(() => { try { URL.revokeObjectURL(url); } catch {} });
    } catch (e) { console.error('[AUDIO] play failed:', e); }
  }
  function stopAudioPlayback(){ try{ if (currentAudio){ try { currentAudio.pause(); } catch {} try { currentAudio.src = ''; } catch {} currentAudio = null; } }catch(e){ console.warn('[UI] Audio stop failed:', e); } }

  // Silence detector
  function startSilenceDetector(stream, mediaRecorder){
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    const ctx = new AudioCtx();
    const src = ctx.createMediaStreamSource(stream);
    const analyser = ctx.createAnalyser(); analyser.fftSize = 2048; src.connect(analyser);
    const data = new Uint8Array(analyser.fftSize);
    let silenceMs = 0, elapsed = 0; const step = 50, rmsThreshold = 0.012, maxMs = 15000, holdMs = 1600;
    function tick(){
      analyser.getByteTimeDomainData(data);
      let sum = 0; for (let i=0;i<data.length;i++){ const v=(data[i]-128)/128; sum += v*v; }
      const rms = Math.sqrt(sum / data.length);
      silenceMs = (rms < rmsThreshold) ? (silenceMs + step) : 0;
      elapsed += step;
      if (silenceMs >= holdMs || elapsed >= maxMs){ try { mediaRecorder.stop(); } catch {} try { ctx.close(); } catch {} return; }
      setTimeout(tick, step);
    }
    setTimeout(tick, step);
  }

  // Sun helpers
  function sanitizeHTML(html){
    if (window.DOMPurify) return DOMPurify.sanitize(html, { ALLOWED_TAGS:['p','ul','ol','li','em','strong','a','h1','h2','h3','blockquote','code','pre','section','div'], ALLOWED_ATTR:['href','title','target','rel'], FORBID_ATTR:['style','on*'] });
    return String(html||'').replace(/<script[\s\S]*?>[\s\S]*?<\/script>/gi, '');
  }
  function fixExternalLinks(root){ try { root.querySelectorAll('a').forEach(a => { const href=a.getAttribute('href')||''; if (href.startsWith('http')){ a.setAttribute('target','_blank'); a.setAttribute('rel','noopener'); } }); } catch {}
  }
  function showArticleStatus(on){ if (articleStatus) articleStatus.classList.toggle('hidden', !on); }
  function pushSunHistory(item){
    try{
      sunHistory.unshift({ ts: Date.now(), ...item });
      sunHistory = sunHistory.slice(0, 10);
      if (!sunHistoryList) return;
      sunHistoryList.innerHTML = sunHistory
        .map((it, i) => `<li><button type="button" data-i="${i}" class="history-item">${escapeHtml(it.headline||'Untitled')}</button></li>`)
        .join('');
      const parent = sunHistoryList.parentElement; if (parent) parent.classList.remove('hidden');
      sunHistoryList.querySelectorAll('.history-item').forEach(btn => {
        btn.addEventListener('click', (e) => {
          const i = Number(e.currentTarget.getAttribute('data-i')||'0');
          const it = sunHistory[i]; if (!it) return;
          if (sunHeadline)    sunHeadline.textContent    = it.headline || '';
          if (sunSubheadline) sunSubheadline.textContent = it.subheadline || '';
          if (sunBody)        { sunBody.innerHTML = it.body || ''; fixExternalLinks(sunBody); }
        });
      });
    }catch{}
  }

  function escapeHtml(s){ return String(s||'').replace(/[&<>"']/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;','\'':'&#39;'}[m])); }
  function mergeArrayBuffers(buffers){ const total = buffers.reduce((n,b)=> n+b.byteLength, 0); const out = new Uint8Array(total); let off=0; for (const b of buffers){ out.set(new Uint8Array(b), off); off += b.byteLength; } return out.buffer; }
  function safeParse(s){ try { return s ? JSON.parse(s) : null; } catch { return null; } }
})();

