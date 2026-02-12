(function(){
  'use strict';

  const WS_ORIGIN = (location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host;
  const WS_DIALOG = `${WS_ORIGIN}/api/neurotrust/ws/dialog`;
  const ASR_ENDPOINT = '/api/neurotrust/asr';
  const ASR_MIN_BYTES = 2048;
  const ASR_MIN_DURATION_MS = 700;
  const RECORD_TOGGLE_HINT = 'Press the microphone once to start recording, then press again to send.';
  const STATUS_RECOVERY_MS = 1800;
  const COMPLETE_ACK_TIMEOUT_MS = 1500;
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

  let startBtn, stopBtn, recordBtn, statusEl, transcriptEl, typedForm, typedInput, pulseEl, introOverlay, shellEl;
  let streamingText = '';
  let currentBotLine = null;
  let chatDrawer, openChatBtn, closeChatBtn, statusDot, micWrap, subtitleEl, blobEl;
  let ws = null;
  let sid = null;
  let recording = false;
  let micPending = false;
  let cancelPendingStart = false;
  let mediaRecorder = null;
  let mediaStream = null;
  let audioChunks = [];
  let streamActive = false;
  let streamCodec = DEFAULT_AUDIO_MIME;
  let streamMode = 'buffer';
  let streamChunks = [];
  let streamMediaSource = null;
  let streamSourceBuffer = null;
  let streamObjectUrl = null;
  let streamQueue = [];
  let streamEnded = false;
  let dropAudioUntilNextStart = false;
  let currentAudio = null;
  let reactiveAudioContext = null;
  let reactiveAnalyserNode = null;
  let reactiveSourceNode = null;
  let reactiveBins = null;
  let reactiveFrameId = 0;
  let reactiveLevel = 0;
  let userSpeaking = false;
  let wsReady = false;
  let pendingMessages = [];
  let subtitleTimer = null;
  let defaultSubtitle = '';
  let statusRecoveryTimer = null;
  let recordingStartedAt = 0;
  let closingRequested = false;
  let closeAckTimer = null;

  document.addEventListener('DOMContentLoaded', init);

  function init(){
    startBtn = document.getElementById('nt-start');
    stopBtn = document.getElementById('nt-stop');
    recordBtn = document.getElementById('nt-record');
    statusEl = document.getElementById('nt-status');
    transcriptEl = document.getElementById('nt-history') || document.getElementById('nt-transcript');
    typedForm = document.getElementById('nt-typed-form');
    typedInput = document.getElementById('nt-typed-input');
    pulseEl = document.getElementById('nt-pulse');
    introOverlay = document.getElementById('nt-intro');
    shellEl = document.getElementById('nt-shell');
    chatDrawer = document.getElementById('nt-chat-drawer');
    openChatBtn = document.getElementById('nt-open-chat');
    closeChatBtn = document.getElementById('nt-close-chat');
    statusDot = document.getElementById('nt-status-dot');
    micWrap = document.querySelector('.nt-mic');
    subtitleEl = document.getElementById('nt-subtitle');
    blobEl = document.getElementById('nt-blob');
    defaultSubtitle = (subtitleEl?.textContent || '').trim();

    if (startBtn) startBtn.addEventListener('click', beginSession);
    if (stopBtn) stopBtn.addEventListener('click', closeSession);
    if (recordBtn) {
      recordBtn.addEventListener('click', toggleRecording);
      recordBtn.addEventListener('contextmenu', (ev) => ev.preventDefault());
      recordBtn.classList.add('is-idle');
      recordBtn.setAttribute('aria-pressed', 'false');
    }
    if (typedForm) typedForm.addEventListener('submit', handleTypedSubmit);
    if (openChatBtn) openChatBtn.addEventListener('click', () => openChat());
    if (closeChatBtn) closeChatBtn.addEventListener('click', () => closeChat());
    window.addEventListener('blur', () => stopRecording(true));

    // Ensure initial controls are visible: show start, hide stop.
    startBtn?.classList.remove('hidden');
    stopBtn?.classList.add('hidden');
    setPulseState(false, false);
  }

  function setStatus(label){
    if (statusEl) statusEl.textContent = label;
    if (statusDot){
      const l = (label || '').toLowerCase();
      let color = '#9ca3af';
      let glow = 'rgba(156, 163, 175, 0.12)';
      if (l.includes('ready')){
        color = '#10b981';
        glow = 'rgba(16, 185, 129, 0.15)';
      } else if (l.includes('record')){
        color = '#ef4444';
        glow = 'rgba(239, 68, 68, 0.2)';
      } else if (l.includes('listen') || l.includes('connect') || l.includes('transcrib')){
        color = '#3b82f6';
        glow = 'rgba(59, 130, 246, 0.15)';
      } else if (l.includes('short') || l.includes('speech') || l.includes('asr') || l.includes('blocked')){
        color = '#f59e0b';
        glow = 'rgba(245, 158, 11, 0.18)';
      } else if (l.includes('error')){
        color = '#ef4444';
        glow = 'rgba(239, 68, 68, 0.15)';
      }
      statusDot.style.background = color;
      statusDot.style.boxShadow = `0 0 0 6px ${glow}`;
    }
  }

  function openChat(){
    if (!chatDrawer) return;
    chatDrawer.classList.add('open');
    chatDrawer.setAttribute('aria-hidden', 'false');
    openChatBtn?.setAttribute('aria-expanded', 'true');
  }

  function closeChat(){
    if (!chatDrawer) return;
    chatDrawer.classList.remove('open');
    chatDrawer.setAttribute('aria-hidden', 'true');
    openChatBtn?.setAttribute('aria-expanded', 'false');
  }

  function ensureChatVisible(){
    // Keep chat drawer opt-in; do not auto-open on every turn.
  }

  function appendLine(text, who){
    if (!transcriptEl) return null;
    const line = document.createElement('div');
    line.className = 'nt-bubble ' + (who === 'user' ? 'user' : 'ai');
    line.textContent = text || '';
    transcriptEl.appendChild(line);
    transcriptEl.scrollTop = transcriptEl.scrollHeight;
    ensureChatVisible();
    return line;
  }

  function beginSession(){
    ensureWs();
    setStatus('Connecting…');
    startBtn?.classList.add('hidden');
    stopBtn?.classList.remove('hidden');
    introOverlay?.classList.add('is-hidden');
    shellEl?.classList.add('is-active');
  }

  function closeSession(){
    stopRecording(true);
    stopAudioPlayback();
    requestSessionComplete();
  }

  function applySessionClosedUi(){
    startBtn?.classList.remove('hidden');
    stopBtn?.classList.add('hidden');
    introOverlay?.classList.remove('is-hidden');
    shellEl?.classList.remove('is-active');
    setStatus('Offline');
    setSubtitle(defaultSubtitle || RECORD_TOGGLE_HINT, 'hint');
  }

  function requestSessionComplete(){
    setStatus('Closing…');
    setSubtitle('Ending session…', 'hint');
    if (ws && ws.readyState === WebSocket.OPEN && wsReady){
      closingRequested = true;
      try {
        ws.send(JSON.stringify({ type: 'complete', reason: 'ui_stop' }));
      } catch (_err){
        closingRequested = false;
        closeWs();
        applySessionClosedUi();
        return;
      }
      if (closeAckTimer){
        clearTimeout(closeAckTimer);
      }
      closeAckTimer = setTimeout(() => {
        closeAckTimer = null;
        if (!closingRequested){
          return;
        }
        closingRequested = false;
        closeWs();
        applySessionClosedUi();
      }, COMPLETE_ACK_TIMEOUT_MS);
      return;
    }
    closeWs();
    applySessionClosedUi();
  }

  function ensureWs(){
    if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) return;
    ws = new WebSocket(WS_DIALOG);
    ws.binaryType = 'arraybuffer';
    wsReady = false;
    ws.onopen = () => setStatus('Connecting…');
    ws.onclose = () => {
      sid = null;
      wsReady = false;
      pendingMessages = [];
      ws = null;
      if (closeAckTimer){
        clearTimeout(closeAckTimer);
        closeAckTimer = null;
      }
      if (closingRequested){
        closingRequested = false;
        applySessionClosedUi();
        return;
      }
      setStatus('Offline');
    };
    ws.onerror = () => {
      setStatus('Connection issue');
      scheduleStatusRecovery();
    };
    ws.onmessage = handleWsMessage;
  }

  function handleWsMessage(evt){
    if (typeof evt.data === 'string'){
      const msg = safeParse(evt.data);
      if (!msg) return;
      if (msg.type === 'ready'){
        sid = msg.sid;
        wsReady = true;
        setStatus('Ready');
        setSubtitle(defaultSubtitle || RECORD_TOGGLE_HINT, 'hint');
        flushPendingMessages();
        return;
      }
      if (msg.type === 'session_completed'){
        if (closeAckTimer){
          clearTimeout(closeAckTimer);
          closeAckTimer = null;
        }
        closingRequested = false;
        closeWs();
        applySessionClosedUi();
        return;
      }
      if (msg.type === 'interrupt'){
        dropAudioUntilNextStart = true;
        stopAudioPlayback();
        streamActive = false;
        streamChunks = [];
        streamingText = '';
        currentBotLine = null;
        setPulseState(false, false);
        setStatus('Ready');
        return;
      }
      if (msg.type === 'text_stream_start'){
        streamCodec = DEFAULT_AUDIO_MIME;
        streamActive = false;
        streamingText = '';
        currentBotLine = appendLine('', 'bot');
        setPulseState(true, false);
        setSubtitle('Processing…', 'hint');
        return;
      }
      if (msg.type === 'text_stream_delta'){
        if (msg.delta){
          streamingText += String(msg.delta);
          if (currentBotLine){
            currentBotLine.textContent = streamingText;
          } else {
            currentBotLine = appendLine(streamingText, 'bot');
          }
          setSubtitle(streamingText, 'bot');
          transcriptEl.scrollTop = transcriptEl.scrollHeight;
        }
        return;
      }
      if (msg.type === 'response_text'){
        const finalText = (msg.text || streamingText || '').trim();
        if (finalText){
          if (currentBotLine){
            currentBotLine.textContent = finalText;
          } else {
            currentBotLine = appendLine(finalText, 'bot');
          }
          setSubtitle(finalText, 'bot');
        }
        streamingText = '';
        currentBotLine = null;
        setPulseState(false, false);
        return;
      }
      if (msg.type === 'audio_stream_start'){
        dropAudioUntilNextStart = false;
        streamCodec = (msg.codec && typeof msg.codec === 'string') ? msg.codec : DEFAULT_AUDIO_MIME;
        beginStreamPlayback(streamCodec);
        setPulseState(false, true);
        if (!subtitleEl?.textContent){
          setSubtitle('Responding…', 'hint');
        }
        return;
      }
      if (msg.type === 'audio_stream_end'){
        let playbackHandedOff = false;
        try {
          if (streamMode === 'mse') {
            finalizeStreamPlayback();
            playbackHandedOff = !!currentAudio;
          } else if (streamActive && streamChunks.length){
            const merged = mergeArrayBuffers(streamChunks);
            playBytes(merged, streamCodec);
            playbackHandedOff = true;
          }
        } finally {
          streamActive = false;
          streamChunks = [];
          streamCodec = DEFAULT_AUDIO_MIME;
          if (!playbackHandedOff){
            stopBlobReactivity();
            setPulseState(false, false);
            if (!recording) setStatus('Ready');
            const keep = subtitleEl?.textContent || '';
            if (!keep.trim()) {
              setSubtitle(defaultSubtitle || RECORD_TOGGLE_HINT, 'hint');
            }
          }
        }
        return;
      }
      if (msg.type === 'diagnostic'){
        console.warn('[NT diag]', msg);
        return;
      }
        return;
      }

      (async () => {
        if (dropAudioUntilNextStart) return;
        const buffer = evt.data instanceof Blob ? await evt.data.arrayBuffer() : evt.data;
        if (streamActive){
          enqueueStreamChunk(buffer);
        } else {
          playBytes(buffer, streamCodec);
      }
    })();
  }

  function handleTypedSubmit(e){
    e.preventDefault();
    const text = (typedInput?.value || '').trim();
    if (!text) return;
    sendUserText(text);
    typedInput.value = '';
  }

  function sendUserText(text){
    ensureWs();
    appendLine(text, 'user');
    setSubtitle(text, 'user');
    if (ws && ws.readyState === WebSocket.OPEN && wsReady){
      ws.send(text);
    } else {
      pendingMessages.push(text);
      setStatus('Connecting…');
    }
  }

  function toggleRecording(){
    if (recording){
      stopRecording(false);
      return;
    }
    if (micPending){
      cancelPendingStart = true;
      setStatus('Ready');
      setSubtitle(defaultSubtitle || RECORD_TOGGLE_HINT, 'hint');
      setPulseState(false, false);
      return;
    }
    startRecording();
  }

  function startRecording(){
    if (recording || micPending) return;
    ensureWs();
    stopAudioPlayback();
    cancelPendingStart = false;
    micPending = true;
    setStatus('Connecting microphone…');
    setSubtitle('Grant microphone access if prompted.', 'hint');
    setPulseState(true, false);
    navigator.mediaDevices.getUserMedia({ audio: true }).then(stream => {
      micPending = false;
      if (cancelPendingStart){
        stream.getTracks().forEach(t => t.stop());
        setPulseState(false, false);
        cancelPendingStart = false;
        setStatus('Ready');
        setSubtitle(defaultSubtitle || RECORD_TOGGLE_HINT, 'hint');
        return;
      }
      mediaStream = stream;
      mediaRecorder = new MediaRecorder(stream);
      audioChunks = [];
      mediaRecorder.ondataavailable = (ev) => audioChunks.push(ev.data);
      mediaRecorder.onstop = () => handleRecordingComplete();
      mediaRecorder.start();
      recordingStartedAt = Date.now();
      recording = true;
      userSpeaking = true;
      sendInterrupt('user_speaking');
      setStatus('Recording…');
      setPulseState(true, false);
      setSubtitle('Recording… Press again to stop and send.', 'hint');
    }).catch(err => {
      micPending = false;
      cancelPendingStart = false;
      console.error('Mic error', err);
      setStatus('Microphone blocked');
      setPulseState(false, false);
      scheduleStatusRecovery();
    });
  }

  function stopRecording(cancel){
    if (micPending && !recording){
      cancelPendingStart = true;
      setPulseState(false, false);
      setStatus('Ready');
      setSubtitle(defaultSubtitle || RECORD_TOGGLE_HINT, 'hint');
      return;
    }
    if (!recording) return;
    recording = false;
    userSpeaking = false;
    if (mediaRecorder && mediaRecorder.state !== 'inactive'){
      mediaRecorder.stop();
    }
    if (mediaStream){
      mediaStream.getTracks().forEach(t => t.stop());
      mediaStream = null;
    }
    if (cancel){
      audioChunks = [];
      setStatus('Ready');
      setPulseState(false, false);
      setSubtitle(defaultSubtitle || RECORD_TOGGLE_HINT, 'hint');
    } else {
      setPulseState(false, false);
    }
  }

  function handleRecordingComplete(){
    const recordingDuration = recordingStartedAt ? (Date.now() - recordingStartedAt) : 0;
    recordingStartedAt = 0;
    if (!audioChunks.length){
      setStatus('Ready');
      setPulseState(false, false);
      return;
    }
    const blob = new Blob(audioChunks, { type: 'audio/webm' });
    audioChunks = [];
    if (!blob.size || blob.size < ASR_MIN_BYTES || recordingDuration < ASR_MIN_DURATION_MS){
      setStatus('Too short');
      setPulseState(false, false);
      setSubtitle('Recording was too short. Speak a bit longer before stopping.', 'hint');
      scheduleStatusRecovery();
      return;
    }
    setStatus('Transcribing…');
    setSubtitle('Transcribing…', 'hint');
    uploadAsr(blob).then(text => {
      setStatus('Ready');
      setPulseState(false, false);
      if (text){
        setSubtitle(text, 'user');
        sendUserText(text);
      } else {
        setStatus('No speech detected');
        setSubtitle('I did not catch words. Please try again closer to the microphone.', 'hint');
        scheduleStatusRecovery();
      }
    }).catch(err => {
      console.error('ASR failed', err);
      const message = String(err?.message || err || '');
      if (message.includes('422')){
        setStatus('Too short');
        setSubtitle('Recording was too short. Speak a bit longer before stopping.', 'hint');
      } else if (message.includes('502')){
        setStatus('ASR unavailable');
        setSubtitle('Transcription service is temporarily unavailable. Please retry.', 'hint');
      } else {
        setStatus('ASR failed');
        setSubtitle('Speech could not be transcribed.', 'hint');
      }
      setPulseState(false, false);
      scheduleStatusRecovery();
    });
  }

  async function uploadAsr(blob){
    const headers = { 'content-type': blob.type || 'audio/webm' };
    if (sid) headers['x-session-id'] = sid;
    const resp = await fetch(ASR_ENDPOINT, {
      method: 'POST',
      headers,
      body: blob,
    });
    if (!resp.ok) throw new Error('ASR HTTP ' + resp.status);
    const data = await resp.json();
    return (data.text || '').trim();
  }

  function sendInterrupt(reason){
    if (ws && ws.readyState === WebSocket.OPEN && wsReady){
      ws.send(JSON.stringify({ type: 'interrupt', reason: reason || 'user' }));
    }
  }

  function closeWs(){
    if (closeAckTimer){
      clearTimeout(closeAckTimer);
      closeAckTimer = null;
    }
    closingRequested = false;
    if (ws){
      try { ws.close(); } catch (e) { /* noop */ }
    }
    ws = null;
    sid = null;
    wsReady = false;
    pendingMessages = [];
  }

  function safeParse(raw){
    try { return JSON.parse(raw); } catch (e){ return null; }
  }

  function stopAudioPlayback(){
    stopBlobReactivity();
    if (currentAudio){
      try { currentAudio.pause(); } catch (_e){}
      try { currentAudio.src = ''; } catch (_e){}
      currentAudio = null;
    }
    if (streamSourceBuffer){
      try { streamSourceBuffer.abort(); } catch (_e){}
      streamSourceBuffer = null;
    }
    if (streamMediaSource){
      try { streamMediaSource.endOfStream(); } catch (_e){}
      streamMediaSource = null;
    }
    if (streamObjectUrl){
      try { URL.revokeObjectURL(streamObjectUrl); } catch (_e){}
      streamObjectUrl = null;
    }
    streamActive = false;
    streamChunks = [];
    streamQueue = [];
    streamEnded = false;
  }

  function ensureReactiveAudioContext(){
    if (reactiveAudioContext){
      return reactiveAudioContext;
    }
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx){
      return null;
    }
    try {
      reactiveAudioContext = new AudioCtx();
    } catch (_err){
      reactiveAudioContext = null;
    }
    return reactiveAudioContext;
  }

  function bindBlobReactivity(audio){
    if (!audio || !blobEl){
      return;
    }
    const context = ensureReactiveAudioContext();
    if (!context){
      return;
    }
    stopBlobReactivity();
    try {
      reactiveSourceNode = context.createMediaElementSource(audio);
      reactiveAnalyserNode = context.createAnalyser();
      reactiveAnalyserNode.fftSize = 512;
      reactiveAnalyserNode.smoothingTimeConstant = 0.92;
      reactiveBins = new Uint8Array(reactiveAnalyserNode.fftSize);
      reactiveSourceNode.connect(reactiveAnalyserNode);
      reactiveAnalyserNode.connect(context.destination);
      reactiveLevel = 0;
      if (context.state === 'suspended'){
        context.resume().catch(() => {});
      }
      runBlobReactivity();
    } catch (err){
      console.warn('[NT] Blob reactivity unavailable', err);
      stopBlobReactivity();
    }
  }

  function runBlobReactivity(){
    if (!reactiveAnalyserNode || !reactiveBins || !blobEl){
      return;
    }
    const tick = () => {
      if (!reactiveAnalyserNode || !reactiveBins || !blobEl){
        reactiveFrameId = 0;
        return;
      }
      // Time-domain RMS tends to look calmer than frequency-band averages and avoids jittery "dancing".
      reactiveAnalyserNode.getByteTimeDomainData(reactiveBins);
      let sumSquares = 0;
      for (let idx = 0; idx < reactiveBins.length; idx += 1){
        const centered = (reactiveBins[idx] - 128) / 128;
        sumSquares += centered * centered;
      }
      const rms = Math.sqrt(sumSquares / reactiveBins.length);
      const gated = Math.max(0, rms - 0.02);
      const normalized = Math.max(0, Math.min(1, gated / 0.18));
      const target = Math.pow(normalized, 0.8);

      const attack = 0.08;
      const release = 0.045;
      const smoothing = target > reactiveLevel ? attack : release;
      let next = reactiveLevel + (target - reactiveLevel) * smoothing;
      const maxStep = 0.012;
      if (next > reactiveLevel + maxStep) next = reactiveLevel + maxStep;
      if (next < reactiveLevel - maxStep) next = reactiveLevel - maxStep;
      reactiveLevel = next;
      applyBlobReactiveLevel(reactiveLevel);
      reactiveFrameId = requestAnimationFrame(tick);
    };
    if (reactiveFrameId){
      cancelAnimationFrame(reactiveFrameId);
      reactiveFrameId = 0;
    }
    reactiveFrameId = requestAnimationFrame(tick);
  }

  function applyBlobReactiveLevel(level){
    if (!blobEl){
      return;
    }
    const clamped = Math.max(0, Math.min(1, Number(level) || 0));
    // Keep the motion subtle: speed and color react to loudness, but avoid big jumps.
    const scale = 1 + (clamped * 0.05);
    const blur = 1 - (clamped * 0.08);
    const brightness = 1 + (clamped * 0.06);
    const speed = 1 + (clamped * 0.28);
    const saturation = 1 + (clamped * 0.18);
    const hue = clamped * 5;
    const shadowAlpha = 0.28 + (clamped * 0.05);
    blobEl.style.setProperty('--nt-reactive-scale', scale.toFixed(3));
    blobEl.style.setProperty('--nt-reactive-blur', blur.toFixed(3));
    blobEl.style.setProperty('--nt-reactive-brightness', brightness.toFixed(3));
    blobEl.style.setProperty('--nt-reactive-speed', speed.toFixed(3));
    blobEl.style.setProperty('--nt-reactive-saturation', saturation.toFixed(3));
    blobEl.style.setProperty('--nt-reactive-hue', `${hue.toFixed(2)}deg`);
    blobEl.style.setProperty('--nt-reactive-shadow-alpha', shadowAlpha.toFixed(3));
  }

  function stopBlobReactivity(){
    if (reactiveFrameId){
      cancelAnimationFrame(reactiveFrameId);
      reactiveFrameId = 0;
    }
    if (reactiveSourceNode){
      try { reactiveSourceNode.disconnect(); } catch (_e){}
      reactiveSourceNode = null;
    }
    if (reactiveAnalyserNode){
      try { reactiveAnalyserNode.disconnect(); } catch (_e){}
      reactiveAnalyserNode = null;
    }
    reactiveBins = null;
    reactiveLevel = 0;
    applyBlobReactiveLevel(0);
  }

  function bindPlaybackLifecycle(audio, cleanupUrl){
    if (!audio){
      return;
    }
    audio.onended = () => {
      if (cleanupUrl && cleanupUrl.startsWith('blob:')){
        try { URL.revokeObjectURL(cleanupUrl); } catch (_e){}
        if (streamObjectUrl === cleanupUrl){
          streamObjectUrl = null;
        }
      }
      if (currentAudio === audio){
        currentAudio = null;
      }
      stopBlobReactivity();
      setPulseState(false, false);
      if (!recording){
        setStatus('Ready');
      }
      const keep = subtitleEl?.textContent || '';
      if (!keep.trim()){
        setSubtitle(defaultSubtitle || RECORD_TOGGLE_HINT, 'hint');
      }
    };
    audio.onerror = () => {
      if (currentAudio === audio){
        currentAudio = null;
      }
      stopBlobReactivity();
      setPulseState(false, false);
      if (!recording){
        setStatus('Audio error');
        scheduleStatusRecovery();
      }
    };
  }

  // --- Audio playback helpers ---
  function beginStreamPlayback(codec){
    // Aligns with TheVoice/Polaris: prefer MSE when supported, otherwise buffer.
    // Voice ID/SSOT lives in bots/NeuroTrust 1.0/NeuroTrust System Files/voice_map.yaml
    stopAudioPlayback();
    streamActive = true;
    streamChunks = [];
    streamQueue = [];
    streamEnded = false;

    const mime = STREAM_CODEC_MIME_MAP[codec] || DEFAULT_AUDIO_MIME;
    if (!HAS_MEDIA_SOURCE || !window.MediaSource || typeof window.MediaSource.isTypeSupported !== 'function' || !window.MediaSource.isTypeSupported(mime)){
      streamMode = 'buffer';
      return;
    }

    streamMode = 'mse';
    streamMediaSource = new MediaSource();
    streamObjectUrl = URL.createObjectURL(streamMediaSource);

    const audio = new Audio();
    audio.preload = 'auto';
    audio.src = streamObjectUrl;
    currentAudio = audio;
    bindPlaybackLifecycle(audio, streamObjectUrl);
    bindBlobReactivity(audio);
    audio.play().catch((err) => {
      console.warn('[NT] autoplay rejected:', err);
      stopBlobReactivity();
    });

    const onSourceOpen = () => {
      if (!streamMediaSource) return;
      streamMediaSource.removeEventListener('sourceopen', onSourceOpen);
      try {
        streamSourceBuffer = streamMediaSource.addSourceBuffer(mime);
        streamSourceBuffer.mode = 'sequence';
        streamSourceBuffer.addEventListener('updateend', flushStreamQueue);
        flushStreamQueue();
      } catch (e) {
        console.warn('[NT] Failed to init SourceBuffer, fallback to buffer', e);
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
      console.warn('[NT] enqueue chunk failed', err);
    }
  }

  function flushStreamQueue(){
    if (!streamSourceBuffer || streamSourceBuffer.updating) return;
    if (!streamQueue.length) return;
    try {
      streamSourceBuffer.appendBuffer(streamQueue.shift());
    } catch (err){
      console.warn('[NT] appendBuffer failed', err);
      return;
    }
    streamSourceBuffer.addEventListener('updateend', flushStreamQueue, { once: true });
  }

  function finalizeStreamPlayback(){
    if (streamMediaSource && streamMediaSource.readyState === 'open'){
      try {
        streamMediaSource.endOfStream();
      } catch (e) {
        console.warn('[NT] endOfStream error', e);
      }
    }
  }

  function teardownStreamingState(){
    streamActive = false;
    streamChunks = [];
    streamQueue = [];
    streamEnded = false;
    if (streamSourceBuffer){
      try { streamSourceBuffer.abort(); } catch (_e){}
    }
    streamSourceBuffer = null;
    if (streamMediaSource){
      try { streamMediaSource.endOfStream(); } catch (_e){}
    }
    streamMediaSource = null;
    if (streamObjectUrl){
      URL.revokeObjectURL(streamObjectUrl);
    }
    streamObjectUrl = null;
  }

  function mergeArrayBuffers(chunks){
    const total = chunks.reduce((sum, buf) => sum + buf.byteLength, 0);
    const tmp = new Uint8Array(total);
    let offset = 0;
    chunks.forEach(buf => { tmp.set(new Uint8Array(buf), offset); offset += buf.byteLength; });
    return tmp.buffer;
  }

  function playBytes(buffer, codec){
    const mime = STREAM_CODEC_MIME_MAP[codec] || DEFAULT_AUDIO_MIME;
    const blob = new Blob([buffer], { type: mime });
    playUrl(URL.createObjectURL(blob));
  }

  function playUrl(url){
    stopAudioPlayback();
    const audio = new Audio();
    currentAudio = audio;
    audio.src = url;
    bindPlaybackLifecycle(audio, url);
    bindBlobReactivity(audio);
    audio.play().catch(err => {
      console.warn('audio play failed', err);
      stopBlobReactivity();
    });
  }

  function flushPendingMessages(){
    if (!ws || ws.readyState !== WebSocket.OPEN || !pendingMessages.length || !wsReady) return;
    const queue = pendingMessages.slice();
    pendingMessages = [];
    queue.forEach(msg => ws.send(msg));
  }

  function setPulseState(listening, speaking){
    if (pulseEl){
      pulseEl.style.opacity = speaking ? '1' : '0.85';
      pulseEl.style.animationDuration = speaking ? '1.4s' : '2.4s';
      pulseEl.style.filter = listening ? 'drop-shadow(0 0 12px rgba(124,58,237,0.45))' : 'none';
    }
    if (micWrap){
      micWrap.classList.toggle('is-live', !!listening);
      micWrap.classList.toggle('is-speaking', !!speaking);
    }
    if (recordBtn){
      recordBtn.classList.toggle('is-arming', !!(listening && !recording));
      recordBtn.classList.toggle('is-active', !!recording);
      recordBtn.classList.toggle('is-speaking', !!(speaking && !recording));
      recordBtn.classList.toggle('is-idle', !!(!listening && !speaking && !recording));
      recordBtn.setAttribute('aria-pressed', recording ? 'true' : 'false');
    }
    if (blobEl){
      blobEl.classList.toggle('is-listening', !!(listening && !speaking));
      blobEl.classList.toggle('is-speaking', !!speaking);
    }
  }

  function setSubtitle(text, mode){
    if (!subtitleEl) return;
    if (subtitleTimer){
      clearTimeout(subtitleTimer);
      subtitleTimer = null;
    }
    const content = (text || '').trim();
    subtitleEl.textContent = content || (defaultSubtitle || '');
    subtitleEl.classList.toggle('hint', mode === 'hint' || !content);
    subtitleEl.classList.add('visible');
    if (content && mode !== 'bot'){
      subtitleTimer = setTimeout(() => {
        subtitleEl.textContent = defaultSubtitle || '';
        subtitleEl.classList.add('hint');
      }, 4200);
    }
  }

  function scheduleStatusRecovery(){
    if (statusRecoveryTimer){
      clearTimeout(statusRecoveryTimer);
      statusRecoveryTimer = null;
    }
    statusRecoveryTimer = setTimeout(() => {
      statusRecoveryTimer = null;
      if (!recording && !micPending){
        setStatus(wsReady ? 'Ready' : 'Offline');
      }
    }, STATUS_RECOVERY_MS);
  }
})();
