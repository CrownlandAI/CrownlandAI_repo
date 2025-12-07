(function(){
  'use strict';

  const WS_ORIGIN = (location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host;
  const WS_DIALOG = `${WS_ORIGIN}/api/neurotrust/ws/dialog`;
  const ASR_ENDPOINT = '/api/neurotrust/asr';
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

  let startBtn, stopBtn, recordBtn, statusEl, transcriptEl, typedForm, typedInput, pulseEl;
  let ws = null;
  let sid = null;
  let recording = false;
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
  let currentAudio = null;
  let userSpeaking = false;
  let wsReady = false;
  let pendingMessages = [];

  document.addEventListener('DOMContentLoaded', init);

  function init(){
    startBtn = document.getElementById('nt-start');
    stopBtn = document.getElementById('nt-stop');
    recordBtn = document.getElementById('nt-record');
    statusEl = document.getElementById('nt-status');
    transcriptEl = document.getElementById('nt-transcript');
    typedForm = document.getElementById('nt-typed-form');
    typedInput = document.getElementById('nt-typed-input');
    pulseEl = document.getElementById('nt-pulse');

    if (startBtn) startBtn.addEventListener('click', beginSession);
    if (stopBtn) stopBtn.addEventListener('click', closeSession);
    if (recordBtn) recordBtn.addEventListener('mousedown', startRecording);
    if (recordBtn) recordBtn.addEventListener('mouseup', () => stopRecording(false));
    if (recordBtn) recordBtn.addEventListener('mouseleave', () => stopRecording(false));
    if (typedForm) typedForm.addEventListener('submit', handleTypedSubmit);

    // Auto-connect so the session is ready as soon as the page loads.
    beginSession();
  }

  function setStatus(label){
    if (statusEl) statusEl.textContent = label;
  }

  function appendLine(text, who){
    if (!transcriptEl || !text) return;
    const line = document.createElement('div');
    line.className = 'nt-line ' + who;
    line.textContent = text;
    transcriptEl.appendChild(line);
    transcriptEl.scrollTop = transcriptEl.scrollHeight;
  }

  function beginSession(){
    ensureWs();
    setStatus('Connecting…');
    startBtn?.classList.add('hidden');
    stopBtn?.classList.remove('hidden');
  }

  function closeSession(){
    stopRecording(true);
    closeWs();
    startBtn?.classList.remove('hidden');
    stopBtn?.classList.add('hidden');
    setStatus('Offline');
  }

  function ensureWs(){
    if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) return;
    ws = new WebSocket(WS_DIALOG);
    ws.binaryType = 'arraybuffer';
    wsReady = false;
    ws.onopen = () => setStatus('Connecting…');
    ws.onclose = () => { sid = null; wsReady = false; pendingMessages = []; setStatus('Offline'); };
    ws.onerror = () => setStatus('Error');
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
        flushPendingMessages();
        return;
      }
      if (msg.type === 'interrupt'){
        streamActive = false;
        streamChunks = [];
        setPulseState(false, false);
        return;
      }
      if (msg.type === 'text_stream_start'){
        streamCodec = DEFAULT_AUDIO_MIME;
        streamActive = false;
        setPulseState(true, false);
        return;
      }
      if (msg.type === 'text_stream_delta'){
        if (msg.delta) appendLine(String(msg.delta), 'bot');
        return;
      }
      if (msg.type === 'response_text'){
        if (msg.text) appendLine(String(msg.text), 'bot');
        setPulseState(false, false);
        return;
      }
      if (msg.type === 'audio_stream_start'){
        streamCodec = (msg.codec && typeof msg.codec === 'string') ? msg.codec : DEFAULT_AUDIO_MIME;
        beginStreamPlayback(streamCodec);
        setPulseState(false, true);
        return;
      }
      if (msg.type === 'audio_stream_end'){
        try {
          if (streamMode === 'mse') {
            finalizeStreamPlayback();
          } else if (streamActive && streamChunks.length){
            const merged = mergeArrayBuffers(streamChunks);
            playBytes(merged, streamCodec);
          }
        } finally {
          streamActive = false;
          streamChunks = [];
          streamCodec = DEFAULT_AUDIO_MIME;
          setPulseState(false, false);
          if (!recording) setStatus('Ready');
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
    if (ws && ws.readyState === WebSocket.OPEN && wsReady){
      ws.send(text);
    } else {
      pendingMessages.push(text);
      setStatus('Connecting…');
    }
  }

  function startRecording(){
    if (recording) return;
    ensureWs();
    navigator.mediaDevices.getUserMedia({ audio: true }).then(stream => {
      mediaStream = stream;
      mediaRecorder = new MediaRecorder(stream);
      audioChunks = [];
      mediaRecorder.ondataavailable = (ev) => audioChunks.push(ev.data);
      mediaRecorder.onstop = () => handleRecordingComplete();
      mediaRecorder.start();
      recording = true;
      userSpeaking = true;
      sendInterrupt('user_speaking');
      setStatus('Listening…');
      setPulseState(true, false);
    }).catch(err => {
      console.error('Mic error', err);
      setStatus('Mic blocked');
    });
  }

  function stopRecording(cancel){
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
    }
  }

  function handleRecordingComplete(){
    if (!audioChunks.length){
      setStatus('Ready');
      setPulseState(false, false);
      return;
    }
    const blob = new Blob(audioChunks, { type: 'audio/webm' });
    audioChunks = [];
    setStatus('Transcribing…');
    uploadAsr(blob).then(text => {
      setStatus('Ready');
      setPulseState(false, false);
      if (text) sendUserText(text);
    }).catch(err => {
      console.error('ASR failed', err);
      setStatus('Error');
      setPulseState(false, false);
    });
  }

  async function uploadAsr(blob){
    const resp = await fetch(ASR_ENDPOINT, {
      method: 'POST',
      headers: { 'content-type': blob.type || 'audio/webm' },
      body: blob,
    });
    if (!resp.ok) throw new Error('ASR HTTP ' + resp.status);
    const data = await resp.json();
    return (data.text || '').trim();
  }

  function sendInterrupt(reason){
    if (ws && ws.readyState === WebSocket.OPEN){
      ws.send(JSON.stringify({ type: 'interrupt', reason: reason || 'user' }));
    }
  }

  function closeWs(){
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
    audio.play().catch((err) => console.warn('[NT] autoplay rejected:', err));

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
    audio.play().catch(err => console.warn('audio play failed', err));
    audio.onended = () => {
      if (streamMode !== 'mse' && url.startsWith('blob:')) {
        URL.revokeObjectURL(url);
      }
      currentAudio = null;
    };
  }

  function flushPendingMessages(){
    if (!ws || ws.readyState !== WebSocket.OPEN || !pendingMessages.length || !wsReady) return;
    const queue = pendingMessages.slice();
    pendingMessages = [];
    queue.forEach(msg => ws.send(msg));
  }

  function setPulseState(listening, speaking){
    if (!pulseEl) return;
    pulseEl.style.opacity = speaking ? '1' : '0.85';
    pulseEl.style.animationDuration = speaking ? '1.4s' : '2.4s';
    pulseEl.style.filter = listening ? 'drop-shadow(0 0 12px rgba(124,58,237,0.45))' : 'none';
  }
})();
