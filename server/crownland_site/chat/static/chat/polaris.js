(function(){
  'use strict';

  const WS_ORIGIN = (location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host;
  const WS_DIALOG = `${WS_ORIGIN}/api/polaris/ws/dialog`;
  const ASR_ENDPOINT = '/api/polaris/asr';
  const DEFAULT_AUDIO_MIME = 'audio/mpeg';
  const STREAM_CODEC_MIME_MAP = {
    mp3: 'audio/mpeg',
    mp3_44100_32: 'audio/mpeg',
    mp3_44100_64: 'audio/mpeg',
    mp3_44100_96: 'audio/mpeg',
    mp3_44100_128: 'audio/mpeg',
    mp3_48000_192: 'audio/mpeg',
    mp3_48000_256: 'audio/mpeg',
    pcm: 'audio/wav',
    pcm_16000: 'audio/wav',
    pcm_22050: 'audio/wav',
    pcm_44100: 'audio/wav',
    wav: 'audio/wav',
  };
  const HAS_MEDIA_SOURCE = typeof window !== 'undefined' && typeof window.MediaSource !== 'undefined';

  const STATUS_LABELS = {
    offline: 'Offline',
    connecting: 'Connecting…',
    ready: 'Ready',
    processing: 'Processing…',
    listening: 'Listening…',
    playing: 'Playing…',
    research: 'Researching…',
    error: 'Error'
  };

  let overlay; let startScreen; let sessionScreen;
  let startButton; let closeButton; let sessionCloseButton;
  let statusBadge; let transcriptList; let progressEl; let researchStatusEl;
  let typedForm; let typedInput; let recordButton;
  let viewVisualBtn; let viewTextBtn; let visualWrapper; let visualizerEl;

  let ws = null;
  let sid = null;
  let recording = false;
  let mediaRecorder = null;
  let mediaStream = null;
  let audioChunks = [];
  let currentAudio = null;
  let streamActive = false;
  let streamCodec = DEFAULT_AUDIO_MIME;
  let streamMode = 'buffer';
  let streamChunks = [];
  let streamMediaSource = null;
  let streamSourceBuffer = null;
  let streamObjectUrl = null;
  let streamQueue = [];
  let lastSent = { norm: '', at: 0 };
  let streamTextBuffer = '';
  let streamEnded = false;
  let researchActive = false;
  let researchLock = false;
  let inputsEnabled = false;
  let viewMode = 'visual';

  const visitContext = readVisitContext();
  const VISIT_HEARTBEAT_MIN_MS = 30000;
  let lastVisitHeartbeat = 0;
  const visitStartPerf = (typeof performance !== 'undefined' && performance.now) ? performance.now() : 0;

  document.addEventListener('DOMContentLoaded', init);
  document.addEventListener('visibilitychange', () => {
    sendVisitHeartbeat(document.visibilityState === 'hidden' ? 'page_hidden' : 'page_visible', true);
  });

  function init(){
    overlay = document.getElementById('polaris-overlay');
    if (!overlay) return;

    startScreen = document.getElementById('polaris-start-screen');
    sessionScreen = document.getElementById('polaris-session');
    startButton = document.getElementById('polaris-start-button');
    closeButton = document.getElementById('polaris-overlay-close');
    sessionCloseButton = document.getElementById('polaris-close-session');
    statusBadge = document.getElementById('polaris-status');
    transcriptList = document.getElementById('polaris-transcript');
    progressEl = document.getElementById('polaris-progress');
    researchStatusEl = document.getElementById('polaris-research-status');
    typedForm = document.getElementById('polaris-typed-form');
    typedInput = document.getElementById('polaris-typed-input');
    recordButton = document.getElementById('polaris-record');
    viewVisualBtn = document.getElementById('polaris-view-visual');
    viewTextBtn = document.getElementById('polaris-view-text');
    visualWrapper = document.getElementById('polaris-visual-wrapper');
    visualizerEl = document.getElementById('polaris-visual');

    const openButtons = document.querySelectorAll('.js-open-polaris');
    openButtons.forEach(btn => btn.addEventListener('click', openOverlay));

    if (closeButton) closeButton.addEventListener('click', closeOverlay);
    overlay.querySelectorAll('[data-overlay-close]').forEach(el => el.addEventListener('click', closeOverlay));
    if (sessionCloseButton) sessionCloseButton.addEventListener('click', closeOverlay);
    if (startButton) startButton.addEventListener('click', beginSession);
    if (typedForm) typedForm.addEventListener('submit', handleTypedSubmit);
    if (recordButton) recordButton.addEventListener('click', toggleRecording);
    if (viewVisualBtn) viewVisualBtn.addEventListener('click', () => setViewMode('visual'));
    if (viewTextBtn) viewTextBtn.addEventListener('click', () => setViewMode('text'));

    overlay.addEventListener('keydown', (evt) => {
      if (evt.key === 'Escape') {
        evt.preventDefault();
        closeOverlay();
      }
    });

    resetUi();
    sendVisitHeartbeat('page_load', true);
  }

  function readVisitContext(){
    const body = document.body;
    if (!body) return null;
    const vid = body.dataset.visitId;
    const url = body.dataset.visitHeartbeatUrl;
    if (!vid || !url) return null;
    return {
      id: vid,
      url,
      page: body.dataset.visitPage || (location && location.pathname) || '',
      startedAt: body.dataset.visitStart || null
    };
  }

  function sendVisitHeartbeat(reason, force){
    if (!visitContext || !visitContext.id || !visitContext.url) return;
    const now = (typeof performance !== 'undefined' && performance.now) ? performance.now() : Date.now();
    if (!force && lastVisitHeartbeat && (now - lastVisitHeartbeat) < VISIT_HEARTBEAT_MIN_MS) return;
    lastVisitHeartbeat = now;
    const payload = {
      visit_id: visitContext.id,
      page: visitContext.page,
      started_at: visitContext.startedAt,
      duration_ms: Math.round(now - visitStartPerf),
      last_seen_at: new Date().toISOString(),
      bot_slug: 'polaris',
      persona: 'polaris',
      conversation_session_id: sid || null,
      reason: reason || undefined,
    };
    try {
      const blob = new Blob([JSON.stringify(payload)], { type: 'application/json' });
      if (navigator.sendBeacon && navigator.sendBeacon(visitContext.url, blob)) return;
    } catch (err){
      console.warn('[Polaris] visit beacon failed', err);
    }
    try {
      fetch(visitContext.url, {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      }).catch(() => {});
    } catch (err){
      console.warn('[Polaris] visit heartbeat fetch failed', err);
    }
  }

  function openOverlay(){
    if (!overlay) return;
    overlay.classList.add('active');
    overlay.setAttribute('aria-hidden', 'false');
    document.body.classList.add('overlay-open');
    sendVisitHeartbeat('overlay_open', true);
    resetUi();
    showStartScreen();
  }

  function closeOverlay(){
    if (!overlay) return;
    overlay.classList.remove('active');
    overlay.setAttribute('aria-hidden', 'true');
    document.body.classList.remove('overlay-open');
    sendVisitHeartbeat('overlay_close', true);
    stopRecording(true);
    stopAudioPlayback();
    closeWs();
    resetUi();
    showStartScreen();
  }

  function beginSession(){
    showSessionScreen();
    setStatus('connecting');
    ensureConnection();
    enableInputs(false);
    appendSystemMessage('Session initialised. Preparing Polaris.');
    setViewMode('visual');
  }

  function resetUi(){
    if (transcriptList) transcriptList.innerHTML = '';
    if (typedInput) typedInput.value = '';
    researchActive = false;
    researchLock = false;
    hideResearchStatus();
    enableInputs(false);
    setLoading(false);
    setStatus('offline');
    setViewMode('visual');
    setVisualizerState({ speaking: false, listening: false, thinking: false });
    stopVisualizerAudio();
  }

  function showStartScreen(){
    if (startScreen) startScreen.classList.add('active-view');
    if (sessionScreen) sessionScreen.classList.remove('active-view');
  }

  function showSessionScreen(){
    if (startScreen) startScreen.classList.remove('active-view');
    if (sessionScreen) sessionScreen.classList.add('active-view');
  }

  function ensureConnection(){
    if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) return;
    ws = new WebSocket(WS_DIALOG);
    ws.binaryType = 'arraybuffer';
    ws.onopen = () => setStatus('connecting');
    ws.onmessage = handleWsMessage;
    ws.onerror = (err) => {
      console.warn('[Polaris] WS error', err);
      setStatus('error');
    };
    ws.onclose = () => {
      sid = null;
      researchActive = false;
      researchLock = false;
      hideResearchStatus();
      setStatus('offline');
      enableInputs(false);
    };
  }

  async function waitForSid(timeout = 5000){
    const start = Date.now();
    while (!sid && Date.now() - start < timeout){
      if (!ws || ws.readyState === WebSocket.CLOSED){
        ensureConnection();
      }
      await new Promise(res => setTimeout(res, 120));
    }
    if (!sid) throw new Error('No session id');
  }

  function handleWsMessage(event){
    if (typeof event.data === 'string'){
      const msg = safeParse(event.data);
      if (!msg) return;
      switch (msg.type){
        case 'ready':
          sid = msg.sid;
          researchActive = false;
          hideResearchStatus();
          setStatus('ready');
          enableInputs(true);
          appendSystemMessage('Polaris is ready.');
          sendVisitHeartbeat('ws_ready', true);
          break;
        case 'diagnostic':
          appendSystemMessage(`${msg.detail || 'Diagnostic'} (${msg.level || 'info'})`);
          if ((msg.level || '').toLowerCase() === 'error') setStatus('error');
          setLoading(false);
          break;
        case 'text_stream_start':
          streamTextBuffer = '';
          setLoading(true);
          if (researchActive) {
            researchActive = false;
            hideResearchStatus();
          }
          break;
        case 'text_stream_delta':
          if (msg.delta) streamTextBuffer += msg.delta;
          break;
        case 'text_stream_end':
      setLoading(false);
      setResearchLock(false);
      setVisualizerState({ speaking: false, listening: false, thinking: false });
      break;
        case 'audio_stream_start':
          streamCodec = msg.codec || DEFAULT_AUDIO_MIME;
          beginStreamPlayback(streamCodec);
          setStatus('playing');
          setLoading(false);
          break;
        case 'audio_stream_end':
          finalizeStreamPlayback();
          break;
        case 'web_research':
          handleWebResearch(msg);
          break;
        case 'bot_response':
          handleBotPayload(msg);
          break;
        case 'response_text':
          handleBotPayload({ format: 'text', data: msg });
          streamTextBuffer = '';
          break;
        default:
          console.debug('[Polaris] WS message', msg);
      }
      return;
    }
    // Binary data -> audio bytes
    const bufPromise = event.data instanceof Blob ? event.data.arrayBuffer() : Promise.resolve(event.data);
    bufPromise.then(buffer => {
      if (streamActive) {
        if (streamMode === 'mse') {
          enqueueStreamChunk(buffer);
        } else {
          streamChunks.push(buffer);
        }
      } else {
        playBytes(buffer, DEFAULT_AUDIO_MIME);
      }
    }).catch(err => console.warn('[Polaris] audio buffer failed', err));
  }

  function handleBotPayload(payload){
    try { setLoading(false); } catch (_) {}
    if (!payload) return;
    if (payload.format === 'sun_article' && payload.data){
      const data = payload.data;
      const text = `${data.headline || ''}\n${stripHtml(data.body || '')}`.trim();
      if (text) appendTranscript('bot', text);
      setStatus('ready');
      return;
    }
    if (payload.format === 'text' && payload.data){
      const data = payload.data;
      const text = data.text || data.message || '';
      if (text) appendTranscript('bot', text);
      setStatus('ready');
      return;
    }
    if (payload.text){
      appendTranscript('bot', payload.text);
      setStatus('ready');
    }
  }

  function handleWebResearch(msg){
    const state = String(msg.state || '').toLowerCase();
    const label = typeof msg.label === 'string' ? msg.label.trim() : '';
    const message = typeof msg.message === 'string' ? msg.message.trim() : '';
    const banner = label || message;
    if (state === 'pending'){
      researchActive = true;
      setResearchLock(true);
      showResearchStatus(banner || 'Researching…');
      setStatus('research', banner || message || 'Researching…');
      return;
    }
    if (state === 'ready'){
      researchActive = false;
      hideResearchStatus();
      if (banner) setStatus('ready', banner);
      return;
    }
    if (state === 'complete'){
      researchActive = false;
      hideResearchStatus();
      if (banner){
        setStatus('ready', banner);
      } else if (!recording && !streamActive){
        setStatus('processing');
      }
      return;
    }
    if (state === 'error'){
      researchActive = false;
      showResearchStatus('Research konnte nicht abgeschlossen werden.');
      if (!streamActive) setStatus('processing');
      setTimeout(() => { if (!researchActive) hideResearchStatus(); }, 2000);
      setResearchLock(false);
      return;
    }
    researchActive = false;
    hideResearchStatus();
    setResearchLock(false);
  }

  function handleTypedSubmit(evt){
    evt.preventDefault();
    if (!typedInput) return;
    const text = typedInput.value.trim();
    if (!text) return;
    appendTranscript('user', text);
    typedInput.value = '';
    sendText(text);
  }

  function toggleRecording(){
    if (researchLock) return;
    if (recording){
      stopRecording();
    } else {
      startRecording().catch(err => {
        console.error('[Polaris] recording failed', err);
        setStatus('error');
      });
    }
  }

  async function startRecording(){
    if (recording || researchLock) return;
    try {
      const codec = selectCodec();
      if (!codec){
        console.error('[Polaris] No supported audio codec');
        return;
      }
      mediaStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true
        }
      });
      mediaRecorder = new MediaRecorder(mediaStream, { mimeType: codec });
      audioChunks = [];
      mediaRecorder.ondataavailable = (e) => { if (e.data && e.data.size) audioChunks.push(e.data); };
      mediaRecorder.onstop = async () => {
        recording = false;
        setStatus('processing');
        if (recordButton) recordButton.classList.remove('recording');
        const blob = new Blob(audioChunks, { type: codec });
        if (blob.size < 2048){
          setStatus('ready');
          cleanupStream();
          return;
        }
        await sendAsr(blob);
        cleanupStream();
      };
      mediaRecorder.start();
      recording = true;
      if (recordButton) recordButton.classList.add('recording');
      setStatus('listening');
      setVisualizerState({ speaking: false, listening: true, thinking: false });
      startSilenceDetector(mediaStream, mediaRecorder);
    } catch (err){
      cleanupStream();
      throw err;
    }
  }

  function stopRecording(force){
    try {
      if (mediaRecorder && mediaRecorder.state === 'recording'){
        mediaRecorder.stop();
      }
    } catch (err){
      console.warn('[Polaris] stopRecording error', err);
    }
    if (force){
      cleanupStream();
      recording = false;
      if (recordButton) recordButton.classList.remove('recording');
      setStatus('ready');
    }
  }

  function cleanupStream(){
    if (mediaStream){
      try { mediaStream.getTracks().forEach(tr => tr.stop()); } catch (_) {}
    }
    mediaStream = null;
    mediaRecorder = null;
    audioChunks = [];
  }

  function selectCodec(){
    if (window.MediaRecorder){
      if (MediaRecorder.isTypeSupported('audio/webm;codecs=opus')) return 'audio/webm;codecs=opus';
      if (MediaRecorder.isTypeSupported('audio/webm')) return 'audio/webm';
      if (MediaRecorder.isTypeSupported('audio/mp4')) return 'audio/mp4';
    }
    return null;
  }

  async function sendAsr(blob){
    setLoading(true);
    await waitForSid().catch(err => {
      console.error('[Polaris] sid missing', err);
      setLoading(false);
    });
    try {
      const res = await fetch(ASR_ENDPOINT, {
        method: 'POST',
        headers: {
          'Content-Type': blob.type || 'audio/webm',
          ...(sid ? { 'X-Session-ID': sid } : {})
        },
        body: blob
      });
      if (!res.ok){
        console.error('[Polaris] ASR failed', res.status);
        setStatus('error');
        setLoading(false);
        return;
      }
      const data = await res.json();
      const text = (data && data.text) ? String(data.text).trim() : '';
      if (text){
        appendTranscript('user', text);
        sendText(text);
      } else {
        setStatus('ready');
        setLoading(false);
      }
    } catch (err){
      console.error('[Polaris] ASR error', err);
      setStatus('error');
      setLoading(false);
    }
  }

  function sendText(text){
    if (!text) return;
    const norm = text.toLowerCase();
    const now = Date.now();
    if (lastSent.norm === norm && (now - lastSent.at) < 3000){
      console.debug('[Polaris] duplicate suppressed');
      return;
    }
    lastSent = { norm, at: now };
    if (researchLock) {
      appendSystemMessage('Research in progress—please wait for the answer.');
      return;
    }
    ensureConnection();
    waitForSid().then(() => {
      if (!ws || ws.readyState !== WebSocket.OPEN){
        throw new Error('WebSocket not ready');
      }
      ws.send(text);
      setLoading(true);
      setStatus('processing');
    }).catch(err => {
      console.error('[Polaris] unable to send text', err);
      setStatus('error');
    });
  }

  function closeWs(){
    if (ws){
      try { ws.close(); } catch (_) {}
    }
    ws = null;
    sid = null;
  }

  function enableInputs(isEnabled){
    inputsEnabled = !!isEnabled;
    applyInputState();
  }

  function setResearchLock(lock){
    researchLock = !!lock;
    applyInputState();
  }

  function applyInputState(){
    const canUse = inputsEnabled && !researchLock;
    if (typedInput){
      typedInput.disabled = !canUse;
    }
    if (typedForm){
      const submitBtn = typedForm.querySelector('button[type=\"submit\"]');
      if (submitBtn) submitBtn.disabled = !canUse;
    }
    if (recordButton){
      recordButton.disabled = !canUse;
      recordButton.classList.toggle('disabled', !canUse);
    }
  }

  function showResearchStatus(message){
    if (!researchStatusEl) return;
    const text = (typeof message === 'string' && message.trim()) ? message.trim() : 'Researching…';
    researchStatusEl.textContent = text;
    researchStatusEl.classList.remove('hidden');
  }

  function hideResearchStatus(){
    if (!researchStatusEl) return;
    researchStatusEl.textContent = '';
    researchStatusEl.classList.add('hidden');
  }

  function setLoading(isLoading){
    if (!progressEl) return;
    progressEl.classList.toggle('hidden', !isLoading);
    if (isLoading){
      if (!recording) {
        setStatus(researchActive ? 'research' : 'processing');
      }
    } else if (!recording){
      setStatus(researchActive ? 'research' : 'ready');
    }
  }

  function setStatus(state, labelOverride){
    if (!statusBadge) return;
    const label = labelOverride || STATUS_LABELS[state] || state;
    statusBadge.textContent = label;
    statusBadge.classList.remove('ready', 'listening', 'processing', 'playing', 'error', 'research');
    switch (state){
      case 'ready':
        statusBadge.classList.add('ready');
        setVisualizerState({ speaking: false, listening: false, thinking: true });
        break;
      case 'listening':
        statusBadge.classList.add('listening');
        setVisualizerState({ speaking: false, listening: true, thinking: false });
        break;
      case 'processing':
        statusBadge.classList.add('processing');
        setVisualizerState({ speaking: false, listening: false, thinking: true });
        break;
      case 'research':
        statusBadge.classList.add('research');
        setVisualizerState({ speaking: false, listening: false, thinking: true });
        break;
      case 'playing':
        statusBadge.classList.add('playing');
        setVisualizerState({ speaking: true, listening: false, thinking: false });
        break;
      case 'error':
        statusBadge.classList.add('error');
        setVisualizerState({ speaking: false, listening: false, thinking: false });
        break;
      default:
        break;
    }
  }

  function appendTranscript(role, text){
    if (!transcriptList || !text) return;
    const li = document.createElement('li');
    li.className = role === 'user' ? 'user-turn' : (role === 'bot' ? 'bot-turn' : 'system-turn');
    const speaker = document.createElement('span');
    speaker.className = 'speaker';
    speaker.textContent = role === 'user' ? 'You' : (role === 'bot' ? 'Polaris' : 'System');
    const message = document.createElement('div');
    message.className = 'message';
    message.innerHTML = sanitize(text);
    li.appendChild(speaker);
    li.appendChild(message);
    transcriptList.appendChild(li);
    transcriptList.scrollTop = transcriptList.scrollHeight;
  }

  function appendSystemMessage(text){
    appendTranscript('system', text);
  }

  function startSilenceDetector(stream, mediaRecorder){
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) {
      console.warn('[Polaris] AudioContext not supported');
      return;
    }
    const ctx = new AudioCtx();
    const src = ctx.createMediaStreamSource(stream);
    const analyser = ctx.createAnalyser();
    analyser.fftSize = 2048;
    src.connect(analyser);
    const data = new Uint8Array(analyser.fftSize);
    let silenceMs = 0;
    let elapsed = 0;
    const step = 50;
    const rmsThreshold = 0.012;
    const maxMs = 15000;
    const holdMs = 1600;

    function tick(){
      analyser.getByteTimeDomainData(data);
      let sum = 0;
      for (let i = 0; i < data.length; i++){
        const v = (data[i] - 128) / 128;
        sum += v * v;
      }
      const rms = Math.sqrt(sum / data.length);
      silenceMs = (rms < rmsThreshold) ? silenceMs + step : 0;
      elapsed += step;

      if (mediaRecorder.state !== 'recording'){
        try { ctx.close(); } catch (_) {}
        return;
      }
      if (silenceMs >= holdMs || elapsed >= maxMs){
        try { mediaRecorder.stop(); } catch (err){
          console.warn('[Polaris] auto-stop failed', err);
        }
        try { ctx.close(); } catch (_) {}
        return;
      }
      setTimeout(tick, step);
    }

    setTimeout(tick, step);
  }

  function resolveMime(codec){
    if (!codec) return DEFAULT_AUDIO_MIME;
    const key = String(codec).trim().toLowerCase();
    if (STREAM_CODEC_MIME_MAP[key]) return STREAM_CODEC_MIME_MAP[key];
    if (key.includes('/')) return key;
    if (key.startsWith('mp3')) return 'audio/mpeg';
    if (key.startsWith('pcm') || key.startsWith('wav')) return 'audio/wav';
    return DEFAULT_AUDIO_MIME;
  }

  function attachAudioEvents(audio, objectUrl){
    currentAudio = { audio, url: objectUrl };
    const cleanupUrl = () => {
      if (!objectUrl) return;
      try { URL.revokeObjectURL(objectUrl); } catch (_) {}
    };
    audio.addEventListener('playing', () => setStatus('playing'));
    audio.addEventListener('ended', () => {
      cleanupUrl();
      setStatus('ready');
    });
    audio.addEventListener('pause', () => {});
    audio.addEventListener('error', (err) => {
      console.warn('[Polaris] audio error', err);
      cleanupUrl();
      setStatus('error');
    });
  }

  function teardownStreamingState(){
    try {
      if (streamSourceBuffer) {
        streamSourceBuffer.removeEventListener('updateend', flushStreamQueue);
      }
    } catch (_) {}
    streamSourceBuffer = null;
    try {
      if (streamMediaSource && streamMediaSource.readyState === 'open') {
        streamMediaSource.endOfStream();
      }
    } catch (_) {}
    streamMediaSource = null;
    if (streamObjectUrl) {
      try { URL.revokeObjectURL(streamObjectUrl); } catch (_) {}
    }
    streamObjectUrl = null;
    streamQueue = [];
    streamChunks = [];
    streamMode = 'buffer';
    streamActive = false;
    streamEnded = false;
  }

  function beginStreamPlayback(codec){
    stopAudioPlayback();
    streamActive = true;
    streamCodec = resolveMime(codec || DEFAULT_AUDIO_MIME);
    streamMode = 'buffer';
    streamChunks = [];
    streamQueue = [];
    streamEnded = false;

    if (!HAS_MEDIA_SOURCE || !window.MediaSource || typeof window.MediaSource.isTypeSupported !== 'function' || !window.MediaSource.isTypeSupported(streamCodec)){
      streamMode = 'buffer';
      return;
    }

    streamMode = 'mse';
    streamMediaSource = new MediaSource();
    streamObjectUrl = URL.createObjectURL(streamMediaSource);

    const audio = new Audio();
    audio.preload = 'auto';
    audio.src = streamObjectUrl;
    attachAudioEvents(audio, streamObjectUrl);

    const playPromise = audio.play();
    if (playPromise && typeof playPromise.then === 'function'){
      playPromise.catch(err => console.warn('[Polaris] autoplay rejected', err));
    }

    const onSourceOpen = () => {
      if (!streamMediaSource) return;
      streamMediaSource.removeEventListener('sourceopen', onSourceOpen);
      try {
        streamSourceBuffer = streamMediaSource.addSourceBuffer(streamCodec);
        streamSourceBuffer.mode = 'sequence';
        streamSourceBuffer.addEventListener('updateend', flushStreamQueue);
        flushStreamQueue();
      } catch (err){
        console.warn('[Polaris] SourceBuffer init failed, reverting to buffered mode', err);
        teardownStreamingState();
        streamMode = 'buffer';
      }
    };

    streamMediaSource.addEventListener('sourceopen', onSourceOpen);
  }

  function enqueueStreamChunk(buffer){
    if (streamMode !== 'mse'){
      streamChunks.push(buffer);
      return;
    }
    try {
      const chunk = buffer instanceof ArrayBuffer ? buffer.slice(0) : buffer;
      streamQueue.push(chunk);
      flushStreamQueue();
    } catch (err){
      console.warn('[Polaris] enqueueStreamChunk failed', err);
    }
  }

  function flushStreamQueue(){
    if (streamMode !== 'mse' || !streamSourceBuffer || !streamMediaSource) return;
    if (streamSourceBuffer.updating) return;

    if (streamQueue.length){
      const chunk = streamQueue.shift();
      try {
        streamSourceBuffer.appendBuffer(chunk);
      } catch (err){
        console.warn('[Polaris] appendBuffer failed, reverting to buffered playback', err);
        streamChunks.push(chunk);
        teardownStreamingState();
        streamMode = 'buffer';
      }
      return;
    }

    if (streamEnded && streamMediaSource.readyState === 'open'){
      try {
        streamMediaSource.endOfStream();
      } catch (err){
        console.warn('[Polaris] endOfStream failed', err);
      } finally {
        streamEnded = false;
      }
    }
  }

  function finalizeStreamPlayback(){
    if (!streamActive) return;
    if (streamMode === 'mse'){
      streamEnded = true;
      flushStreamQueue();
    } else if (streamChunks.length){
      playBytes(mergeArrayBuffers(streamChunks), streamCodec);
      streamChunks = [];
    }
    streamActive = false;
  }

  function playBytes(buffer, mime){
    try {
      stopAudioPlayback();
      const blob = new Blob([buffer], { type: resolveMime(mime || DEFAULT_AUDIO_MIME) });
      const url = URL.createObjectURL(blob);
      const audio = new Audio(url);
      attachAudioEvents(audio, url);
      const playPromise = audio.play();
      if (playPromise && typeof playPromise.then === 'function'){
        playPromise.catch(err => {
          console.error('[Polaris] audio play failed', err);
          setStatus('error');
        });
      }
    } catch (err){
      console.error('[Polaris] playBytes error', err);
      setStatus('error');
    } finally {
      setLoading(false);
    }
  }

  function setViewMode(mode){
    const next = mode === 'text' ? 'text' : 'visual';
    viewMode = next;
    if (viewVisualBtn) viewVisualBtn.classList.toggle('active', next === 'visual');
    if (viewTextBtn) viewTextBtn.classList.toggle('active', next === 'text');
    if (visualWrapper) visualWrapper.classList.toggle('hidden', next !== 'visual');
    if (transcriptList) transcriptList.classList.toggle('hidden', next !== 'text');
  }

  function setVisualizerState({ speaking, listening, thinking }){
    if (!visualizerEl) return;
    const level = speaking ? 0.9 : listening ? 0.3 : thinking ? 0.12 : 0.02;
    visualizerEl.style.setProperty('--speak', level.toFixed(3));
    visualizerEl.classList.toggle('is-speaking', !!speaking);
    visualizerEl.classList.toggle('is-listening', !!listening);
    visualizerEl.classList.toggle('thinking', !!thinking);
  }

  function stopAudioPlayback(){
    if (currentAudio && currentAudio.audio){
      try { currentAudio.audio.pause(); } catch (_) {}
      try { currentAudio.audio.src = ''; } catch (_) {}
    }
    currentAudio = null;
    teardownStreamingState();
  }

  function mergeArrayBuffers(buffers){
    const total = buffers.reduce((acc, buf) => acc + buf.byteLength, 0);
    const out = new Uint8Array(total);
    let offset = 0;
    buffers.forEach(buf => {
      out.set(new Uint8Array(buf), offset);
      offset += buf.byteLength;
    });
    return out.buffer;
  }

  function safeParse(data){
    try {
      return JSON.parse(data);
    } catch (_){
      return null;
    }
  }

  function sanitize(text){
    if (typeof sanitizeHTML === 'function'){
      return sanitizeHTML(String(text || ''));
    }
    const div = document.createElement('div');
    div.textContent = String(text || '');
    return div.innerHTML;
  }

  function stripHtml(html){
    const div = document.createElement('div');
    div.innerHTML = html || '';
    return div.textContent || div.innerText || '';
  }
})();
