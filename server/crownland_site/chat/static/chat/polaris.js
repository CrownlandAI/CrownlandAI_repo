(function(){
  'use strict';

  const WS_ORIGIN = (location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host;
  const WS_DIALOG = `${WS_ORIGIN}/api/polaris/ws/dialog`;
  const ASR_ENDPOINT = '/api/polaris/asr';
  const DEFAULT_AUDIO_MIME = 'audio/mpeg';

  const STATUS_LABELS = {
    offline: 'Offline',
    connecting: 'Connecting…',
    ready: 'Ready',
    processing: 'Processing…',
    listening: 'Listening…',
    playing: 'Playing…',
    error: 'Error'
  };

  let overlay; let startScreen; let sessionScreen;
  let startButton; let closeButton; let sessionCloseButton;
  let statusBadge; let transcriptList; let progressEl;
  let typedForm; let typedInput; let recordButton;

  let ws = null;
  let sid = null;
  let recording = false;
  let mediaRecorder = null;
  let mediaStream = null;
  let audioChunks = [];
  let currentAudio = null;
  let lastSent = { norm: '', at: 0 };

  document.addEventListener('DOMContentLoaded', init);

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
    typedForm = document.getElementById('polaris-typed-form');
    typedInput = document.getElementById('polaris-typed-input');
    recordButton = document.getElementById('polaris-record');

    const openButtons = document.querySelectorAll('.js-open-polaris');
    openButtons.forEach(btn => btn.addEventListener('click', openOverlay));

    if (closeButton) closeButton.addEventListener('click', closeOverlay);
    overlay.querySelectorAll('[data-overlay-close]').forEach(el => el.addEventListener('click', closeOverlay));
    if (sessionCloseButton) sessionCloseButton.addEventListener('click', closeOverlay);
    if (startButton) startButton.addEventListener('click', beginSession);
    if (typedForm) typedForm.addEventListener('submit', handleTypedSubmit);
    if (recordButton) recordButton.addEventListener('click', toggleRecording);

    overlay.addEventListener('keydown', (evt) => {
      if (evt.key === 'Escape') {
        evt.preventDefault();
        closeOverlay();
      }
    });

    resetUi();
  }

  function openOverlay(){
    if (!overlay) return;
    overlay.classList.add('active');
    overlay.setAttribute('aria-hidden', 'false');
    document.body.classList.add('overlay-open');
    resetUi();
    showStartScreen();
  }

  function closeOverlay(){
    if (!overlay) return;
    overlay.classList.remove('active');
    overlay.setAttribute('aria-hidden', 'true');
    document.body.classList.remove('overlay-open');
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
  }

  function resetUi(){
    if (transcriptList) transcriptList.innerHTML = '';
    if (typedInput) typedInput.value = '';
    enableInputs(false);
    setLoading(false);
    setStatus('offline');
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
          setStatus('ready');
          enableInputs(true);
          appendSystemMessage('Polaris is ready.');
          break;
        case 'diagnostic':
          appendSystemMessage(`${msg.detail || 'Diagnostic'} (${msg.level || 'info'})`);
          if ((msg.level || '').toLowerCase() === 'error') setStatus('error');
          setLoading(false);
          break;
        case 'bot_response':
          handleBotPayload(msg);
          break;
        case 'response_text':
          handleBotPayload({ format: 'text', data: msg });
          break;
        default:
          console.debug('[Polaris] WS message', msg);
      }
      return;
    }
    // Binary data -> audio bytes
    setStatus('playing');
    setLoading(false);
    const bufPromise = event.data instanceof Blob ? event.data.arrayBuffer() : Promise.resolve(event.data);
    bufPromise.then(buffer => {
      polarisPlayBytes(buffer, DEFAULT_AUDIO_MIME);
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
    if (recording) return;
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
    if (typedInput){
      typedInput.disabled = !isEnabled;
    }
    if (recordButton){
      recordButton.disabled = !isEnabled;
      recordButton.classList.toggle('disabled', !isEnabled);
    }
  }

  function setLoading(isLoading){
    if (!progressEl) return;
    progressEl.classList.toggle('hidden', !isLoading);
    if (isLoading){
      if (!recording) setStatus('processing');
    } else if (!recording){
      setStatus('ready');
    }
  }

  function setStatus(state){
    if (!statusBadge) return;
    const label = STATUS_LABELS[state] || state;
    statusBadge.textContent = label;
    statusBadge.classList.remove('ready', 'listening', 'processing', 'playing', 'error');
    switch (state){
      case 'ready':
        statusBadge.classList.add('ready');
        break;
      case 'listening':
        statusBadge.classList.add('listening');
        break;
      case 'processing':
        statusBadge.classList.add('processing');
        break;
      case 'playing':
        statusBadge.classList.add('playing');
        break;
      case 'error':
        statusBadge.classList.add('error');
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

  function stopAudioPlayback(){
    if (!currentAudio) return;
    try {
      currentAudio.audio.pause();
      currentAudio.audio.currentTime = 0;
    } catch (_) {}
    if (currentAudio.url){
      URL.revokeObjectURL(currentAudio.url);
    }
    currentAudio = null;
  }

  function polarisPlayBytes(buffer, mime){
    try {
      stopAudioPlayback();
      const blob = new Blob([buffer], { type: mime || DEFAULT_AUDIO_MIME });
      const url = URL.createObjectURL(blob);
      const audio = new Audio(url);
      audio.addEventListener('ended', () => setStatus('ready'));
      audio.addEventListener('error', () => setStatus('error'));
      audio.play().catch(err => {
        console.error('[Polaris] audio play failed', err);
        setStatus('error');
      });
      currentAudio = { audio, url };
    } catch (err){
      console.error('[Polaris] playBytes error', err);
      setStatus('error');
    }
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
