/* chat/home.js — Redesigned UI Logic */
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

  // Simple dedup for rapid identical sends
  let _lastSent = { norm: '', t: 0 };

  // DOM nodes (new structure)
  let startScreen, personaScreen, interactionScreen;
  let startBtn, personaControls, backToPersonaBtn, activePersonaDisplay;
  let askUI, askBtn, askBtnText, micIcon;
  let typedForm, typedInput, suggestionsBox, statusBadge, progressEl;
  let sunOutput, sunHeadline, sunSubheadline, sunBody, sunHistoryList, articleStatus;
  let liveTextEl, speakingSunEl;
  let sunHistory = [];

  const TYPED_TEXT = 'CrownlandAI does not build assistants. We build AI structures capable of bearing responsibility.';
  let voiceOverlay, overlayCloseBtn, overlayDismissEls, openOverlayButtons;
  let scrollTopBtn, navContainerEl, mobileMenuToggleBtn, mainNavEl;
  let typedTimer = null;

  document.addEventListener('DOMContentLoaded', initUI);

  function $(s, root){ return (root||document).querySelector(s); }
  function $all(s, root){ return Array.from((root||document).querySelectorAll(s)); }

  function initUI(){
    // Map view containers
    startScreen       = $('#start-screen');
    personaScreen     = $('#persona-screen');
    interactionScreen = $('#interaction-screen');

    // Map interactive elements
    startBtn          = $('#start-button');
    personaControls   = $('#persona-controls');
    backToPersonaBtn  = $('#back-to-persona');
    activePersonaDisplay = $('#active-persona-display');

    askUI             = $('#ask-ui');
    askBtn            = $('#askBtn');
    askBtnText        = $('#askBtn-text');
    micIcon           = $('#mic-icon');

    typedForm         = $('#typed-form');
    typedInput        = $('#typed-input');
    suggestionsBox    = $('#suggestions');
    statusBadge       = $('#status-badge');
    progressEl        = $('#progress');

    sunOutput         = $('#sun-output');
    sunHeadline       = $('#sun-headline');
    sunSubheadline    = $('#sun-subheadline');
    sunBody           = $('#sun-body');
    sunHistoryList    = $('#sun-history-list');
    articleStatus     = $('#article-status');
    liveTextEl        = $('#live-text');
    speakingSunEl     = $('#speaking-sun');

    voiceOverlay          = $('#voice-overlay');
    overlayCloseBtn       = $('#voice-overlay-close');
    overlayDismissEls     = voiceOverlay ? $all('[data-overlay-close]', voiceOverlay) : [];
    openOverlayButtons    = $all('.js-open-voice');
    scrollTopBtn          = $('#scrollToTopBtn');
    navContainerEl        = $('#nav-container');
    mobileMenuToggleBtn   = $('#mobile-menu-toggle');
    mainNavEl             = $('#main-nav');

    // Wire up events
    if (startBtn) startBtn.addEventListener('click', onStartClicked);
    if (backToPersonaBtn) backToPersonaBtn.addEventListener('click', showPersonaScreen);

    if (askBtn) {
      askBtn.disabled = true;
      askBtn.addEventListener('click', onAskClick);
    }
    if (typedInput) { try { typedInput.disabled = true; } catch {} }
    if (typedForm) {
      typedForm.addEventListener('submit', (e) => {
        e.preventDefault();
        const q = (typedInput?.value || '').trim();
        if (!q) return;
        sendText(q);
        try { typedInput.value = ''; } catch {}
      });
    }

    if (personaControls){
      personaControls.querySelectorAll('.persona-btn').forEach((btn) => {
        btn.addEventListener('click', async () => {
          const p = (btn.dataset.persona || '').toLowerCase();
          personaControls.querySelectorAll('.persona-btn').forEach((b) => b.classList.remove('active'));
          btn.classList.add('active');
          if (askBtn) askBtn.disabled = true;
          showInteractionScreen();
          updateActivePersonaDisplay(p);

          await waitForSid();
          try {
            const data = await setPersona(p);
            currentPersona = p;
            if (askBtn) askBtn.disabled = false;
            if (typedInput) {
              try { typedInput.disabled = false; } catch {}
            }
            const isSun = p === 'sun';
            if (sunOutput) sunOutput.classList.toggle('hidden', !isSun);
            if (suggestionsBox) suggestionsBox.classList.toggle('hidden', isSun);
            if (liveTextEl) liveTextEl.classList.add('hidden');
            if (isSun) stopAudioPlayback();
          } catch (e) {
            console.warn('[Persona] ACK failed', e);
            showPersonaScreen();
          }
        });
      });
    }

    openDialogWS();
    initOverlayControls();
    initNavigation();
    initVisibilityObservers();
    initTypedTerminal();
    initScrollToTop();
    if (window.lucide && typeof window.lucide.createIcons === 'function') {
      try { window.lucide.createIcons(); } catch (err) { console.warn('[UI] lucide render failed', err); }
    }
  }

  // --- View Management ---
  function showView(viewToShow) {
    [startScreen, personaScreen, interactionScreen].forEach(view => { if (view) view.classList.remove('active-view'); });
    if (viewToShow) viewToShow.classList.add('active-view');
  }
  function showPersonaScreen() { stopAudioPlayback(); showView(personaScreen); }
  function showInteractionScreen() { showView(interactionScreen); }
  const PERSONA_LABELS = { altman: 'Technologist', anand: 'Government', young: 'Journalist', sun: 'Editorial' };
  function updateActivePersonaDisplay(persona) {
    if (!activePersonaDisplay) return;
    const key = (persona||'').toLowerCase();
    const label = PERSONA_LABELS[key] || (key.charAt(0).toUpperCase() + key.slice(1));
    activePersonaDisplay.textContent = `Persona: ${label}`;
  }

  // WS: Dialog
  function openDialogWS(){
    if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) return;
    ws = new WebSocket(WS_DIALOG);
    ws.binaryType = 'arraybuffer';
    streamActive = false; streamCodec = DEFAULT_AUDIO_MIME; streamChunks = [];
    ws.onmessage = onDialogMessage;
    ws.onerror   = (e) => console.warn('[WS] dialog error', e);
    ws.onclose   = () => { SID = null; setStatus('offline'); };
  }

  async function waitForSid(timeoutMs=5000){
    const t0 = Date.now();
    while (!SID && Date.now()-t0 < timeoutMs){
      if (!ws || ws.readyState === WebSocket.CLOSED) openDialogWS();
      await new Promise(r => setTimeout(r, 100));
    }
    if (!SID) throw new Error('No SID from dialog');
  }

  function onDialogMessage(ev){
    if (typeof ev.data === 'string'){
      const msg = safeParse(ev.data);
      if (msg?.type === 'ready' && msg?.sid){ SID = msg.sid; setStatus('ready'); return; }
      if (msg?.type === 'interrupt'){ stopAudioPlayback(); setSpeaking(false); showArticleStatus(true); if (liveTextEl){ liveTextEl.textContent=''; liveTextEl.classList.add('hidden'); } return; }
      if (msg?.type === 'text_stream_start'){ if (liveTextEl){ liveTextEl.textContent=''; liveTextEl.classList.add('hidden'); } setLoading(true); return; }
      if (msg?.type === 'text_stream_delta'){ /* intentionally hidden: no text UI */ return; }
      if (msg?.type === 'text_stream_end'){ setLoading(false); return; }
      if (msg?.type === 'sun_progress') { showArticleStatus(true); setLoading(true); return; }
      if (msg?.type === 'sun_article' || (msg && msg.headline && msg.body)){
        setLoading(false);
        if (sunOutput && sunHeadline && sunSubheadline && sunBody){
          sunHeadline.textContent    = msg.headline || '';
          sunSubheadline.textContent = msg.subheadline || '';
          const safe = sanitizeHTML(msg.body || '');
          sunBody.innerHTML = safe;
          fixExternalLinks(sunBody);
          sunOutput.classList.remove('hidden');
          if (suggestionsBox) suggestionsBox.classList.add('hidden');
          showArticleStatus(false);
          pushSunHistory({ headline: msg.headline || '', subheadline: msg.subheadline || '', body: safe });
        }
        return;
      }
      if (msg?.type === 'audio_stream_start'){
        if (liveTextEl){ liveTextEl.classList.add('hidden'); }
        setLoading(false); // stop progress when speaking starts
        setSpeaking(true);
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
      if (streamActive) { streamChunks.push(buffer); } else { playBytes(buffer, streamCodec); }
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
    // First, transition UI
    showView(personaScreen);

    // Then, connect and play audio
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
    if (askBtn){ askBtn.classList.toggle('recording', on); }
    setStatus(on ? 'listening' : 'ready');
  }

  async function startRecording(){
    try{
      const codec = (window.MediaRecorder && (
        MediaRecorder.isTypeSupported('audio/webm;codecs=opus') ? 'audio/webm;codecs=opus' :
        (MediaRecorder.isTypeSupported('audio/webm') ? 'audio/webm' : null)
      ));
      if (!codec) { console.error('MediaRecorder: audio/webm not supported'); return; }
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
    sendText(text); // Use the common sendText function
  }

  // Send typed text directly over dialog WS
  function sendText(text){
    if (!text || !SID || !currentPersona) return;

    // Hide suggestions on first interaction
    if (suggestionsBox) suggestionsBox.classList.add('hidden');

    // Deduplicate identical utterances within 3s window
    const norm = String(text).trim().toLowerCase();
    const now = Date.now();
    if (_lastSent.norm === norm && (now - _lastSent.t) < 3000) {
      console.debug('[sendText] duplicate suppressed');
      return;
    }
    _lastSent = { norm, t: now };

    if (ws && ws.readyState === WebSocket.OPEN) { ws.send(text); }
    else {
      waitForSid().then(() => {
          if (ws && ws.readyState === WebSocket.OPEN) {
              ws.send(text);
          }
      }).catch(err => console.error("Could not send text, WS connection failed", err));
    }
    setLoading(true);
  }

  // Audio playback helpers
  // audio analysis state for sun visualizer
  let audioCtx = null;
  let analyser = null;
  let mediaElSource = null;
  let analyserData = null;
  let vizRAF = null;

  function playBytes(buffer, mime){
    try {
      stopAudioPlayback();
      const blob = new Blob([buffer], { type: mime || DEFAULT_AUDIO_MIME });
      const url  = URL.createObjectURL(blob);
      const audio = new Audio(url);
      currentAudio = audio;
      // speaking indicator tied to real playback state
      audio.addEventListener('playing', () => { setSpeaking(true); startSunAnalyzer(audio); });
      audio.addEventListener('ended',   () => { setSpeaking(false); stopSunAnalyzer(); });
      audio.addEventListener('pause',   () => { setSpeaking(false); stopSunAnalyzer(); });
      audio.addEventListener('error',   () => { setSpeaking(false); stopSunAnalyzer(); });
      const p = audio.play();
      if (p && typeof p.then === 'function') {
        p.then(() => setLoading(false)).catch(() => setLoading(false)).finally(() => { try { URL.revokeObjectURL(url); } catch {} });
      } else {
        setLoading(false);
        try { URL.revokeObjectURL(url); } catch {}
      }
    } catch (e) { console.error('[AUDIO] play failed:', e); }
  }
  function stopAudioPlayback(){ try{ if (currentAudio){ try { currentAudio.pause(); } catch {} try { currentAudio.src = ''; } catch {} currentAudio = null; } setSpeaking(false); stopSunAnalyzer(); }catch(e){ console.warn('[UI] Audio stop failed:', e); } }

  function startSunAnalyzer(audio){
    try {
      if (!speakingSunEl) return;
      if (!(window.AudioContext || window.webkitAudioContext)) return;
      if (!audioCtx) audioCtx = new (window.AudioContext || window.webkitAudioContext)();
      // resume context on user gesture if needed
      if (typeof audioCtx.resume === 'function') audioCtx.resume().catch(()=>{});

      mediaElSource = audioCtx.createMediaElementSource(audio);
      analyser = audioCtx.createAnalyser();
      analyser.fftSize = 1024;
      analyser.smoothingTimeConstant = 0.7;
      mediaElSource.connect(analyser);
      analyser.connect(audioCtx.destination);
      analyserData = new Uint8Array(analyser.fftSize);

      // drive CSS var --speak with RMS
      const tick = () => {
        try {
          if (!analyser) return;
          analyser.getByteTimeDomainData(analyserData);
          let sum = 0;
          for (let i = 0; i < analyserData.length; i++){
            const v = (analyserData[i] - 128) / 128;
            sum += v*v;
          }
          const rms = Math.sqrt(sum / analyserData.length);
          // map to 0..1 with gentle curve
          let level = Math.max(0, (rms - 0.015) / 0.20);
          if (level > 1) level = 1;
          if (speakingSunEl) speakingSunEl.style.setProperty('--speak', level.toFixed(3));
        } finally {
          vizRAF = requestAnimationFrame(tick);
        }
      };
      if (vizRAF) cancelAnimationFrame(vizRAF);
      vizRAF = requestAnimationFrame(tick);
    } catch (e) {
      console.warn('[SUN] analyzer init failed', e);
    }
  }

  function stopSunAnalyzer(){
    try {
      if (vizRAF) cancelAnimationFrame(vizRAF);
      vizRAF = null;
      if (speakingSunEl) speakingSunEl.style.setProperty('--speak', '0');
      // let GC clean nodes; closing audioCtx could break future playbacks, so keep it.
      try { if (mediaElSource) mediaElSource.disconnect(); } catch {}
      try { if (analyser) analyser.disconnect(); } catch {}
      mediaElSource = null;
      analyser = null; analyserData = null;
    } catch {}
  }

  // Silence detector
  function startSilenceDetector(stream, mediaRecorder){
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) { console.warn("AudioContext not supported"); return; }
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
      if (mediaRecorder.state !== 'recording') { try { ctx.close(); } catch {} return; }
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

  // Utils
  function escapeHtml(s){ return String(s||'').replace(/[&<>"']/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;','\'':'&#39;'}[m])); }
  function mergeArrayBuffers(buffers){ const total = buffers.reduce((n,b)=> n+b.byteLength, 0); const out = new Uint8Array(total); let off=0; for (const b of buffers){ out.set(new Uint8Array(b), off); off += b.byteLength; } return out.buffer; }
  function safeParse(s){ try { return s ? JSON.parse(s) : null; } catch { return null; } }

  // UI State Helpers
  function setStatus(state){
    if (!statusBadge) return;
    statusBadge.classList.remove('ready','listening');
    if (state === 'ready') { statusBadge.textContent = 'Ready'; statusBadge.classList.add('ready'); }
    else if (state === 'listening') { statusBadge.textContent = 'Listening…'; statusBadge.classList.add('listening'); }
    else { statusBadge.textContent = 'Offline'; }
  }
  function setLoading(on){
    if (!progressEl) return;
    progressEl.classList.toggle('hidden', !on);
    if (on) {
      if (!recording && statusBadge) statusBadge.textContent = 'Processing…';
    } else if (!recording) {
      setStatus('ready');
    }
  }

  function setSpeaking(on){
    try {
      if (speakingSunEl) speakingSunEl.classList.toggle('hidden', !on);
      if (!on && speakingSunEl) speakingSunEl.style.setProperty('--speak', '0');
    } catch {}
  }

  // Landing helpers
  function initOverlayControls(){
    if (!voiceOverlay) return;
    if (openOverlayButtons && openOverlayButtons.length){
      openOverlayButtons.forEach((btn) => {
        btn.addEventListener('click', (evt) => {
          evt.preventDefault();
          openOverlay();
        });
      });
    }
    if (overlayCloseBtn) overlayCloseBtn.addEventListener('click', closeOverlay);
    if (overlayDismissEls && overlayDismissEls.length){
      overlayDismissEls.forEach((el) => el.addEventListener('click', closeOverlay));
    }
    document.addEventListener('keydown', (evt) => {
      if (evt.key === 'Escape' && voiceOverlay && voiceOverlay.classList.contains('active')) {
        closeOverlay();
      }
    });
  }

  function openOverlay(){
    if (!voiceOverlay) return;
    voiceOverlay.classList.add('active');
    voiceOverlay.setAttribute('aria-hidden', 'false');
    document.body.classList.add('overlay-open');
    openDialogWS();
    if (overlayCloseBtn) {
      try { overlayCloseBtn.focus({ preventScroll: true }); } catch {}
    }
  }

  function closeOverlay(){
    if (!voiceOverlay) return;
    voiceOverlay.classList.remove('active');
    voiceOverlay.setAttribute('aria-hidden', 'true');
    document.body.classList.remove('overlay-open');
  }

  function initNavigation(){
    if (navContainerEl && mobileMenuToggleBtn){
      mobileMenuToggleBtn.addEventListener('click', () => {
        const isOpen = navContainerEl.classList.toggle('mobile-menu-open');
        mobileMenuToggleBtn.setAttribute('aria-expanded', String(isOpen));
      });
    }
    if (mainNavEl){
      mainNavEl.addEventListener('click', (evt) => {
        const link = evt.target.closest('a');
        if (!link) return;
        if (navContainerEl && navContainerEl.classList.contains('mobile-menu-open')) {
          navContainerEl.classList.remove('mobile-menu-open');
          if (mobileMenuToggleBtn) mobileMenuToggleBtn.setAttribute('aria-expanded', 'false');
        }
      });
    }
    if (!('IntersectionObserver' in window) || !mainNavEl) return;
    const navLinks = $all('a', mainNavEl);
    const sections = $all('section[id]');
    if (!navLinks.length || !sections.length) return;
    const observer = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        if (!entry.isIntersecting) return;
        const id = entry.target.getAttribute('id');
        navLinks.forEach((link) => {
          const href = link.getAttribute('href') || '';
          const hash = href.split('#')[1];
          link.classList.toggle('active', hash === id);
        });
      });
    }, { threshold: 0.5 });
    sections.forEach((section) => observer.observe(section));
  }

  function initVisibilityObservers(){
    if (!('IntersectionObserver' in window)) {
      $all('.fade-in').forEach((el) => el.classList.add('is-visible'));
      $all('.stagger-fade-in').forEach((el) => el.classList.add('is-visible'));
      return;
    }
    const fadeEls = $all('.fade-in');
    if (fadeEls.length){
      const fadeObserver = new IntersectionObserver((entries, obs) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting){
            entry.target.classList.add('is-visible');
            obs.unobserve(entry.target);
          }
        });
      }, { threshold: 0.12 });
      fadeEls.forEach((el) => fadeObserver.observe(el));
    }
    const staggerEls = $all('.stagger-fade-in');
    if (staggerEls.length){
      const staggerObserver = new IntersectionObserver((entries, obs) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting){
            entry.target.classList.add('is-visible');
            obs.unobserve(entry.target);
          }
        });
      }, { threshold: 0.25 });
      staggerEls.forEach((el) => staggerObserver.observe(el));
    }
  }

  function initTypedTerminal(){
    const output = $('#typed-output');
    if (!output) return;
    output.textContent = '';
    let index = 0;
    if (typedTimer) {
      clearTimeout(typedTimer);
      typedTimer = null;
    }
    const typeNext = () => {
      if (index >= TYPED_TEXT.length) return;
      output.textContent += TYPED_TEXT.charAt(index);
      index += 1;
      typedTimer = setTimeout(typeNext, 45 + Math.random() * 60);
    };
    setTimeout(typeNext, 800);
  }

  function initScrollToTop(){
    if (!scrollTopBtn) return;
    window.addEventListener('scroll', () => {
      const shouldShow = window.scrollY > 320;
      scrollTopBtn.classList.toggle('visible', shouldShow);
    });
    scrollTopBtn.addEventListener('click', (evt) => {
      evt.preventDefault();
      window.scrollTo({ top: 0, behavior: 'smooth' });
    });
  }

  // Suggestions: click to send question
  document.addEventListener('click', (e) => {
    const el = e.target.closest('.suggestion');
    if (el) {
      const q = (el.textContent || '').trim();
      if (q) {
        if(typedInput) typedInput.value = q;
        sendText(q);
        if(typedInput) typedInput.value = '';
      }
    }
  });
})();
