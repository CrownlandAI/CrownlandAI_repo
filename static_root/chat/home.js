/* chat/home.js — Redesigned UI Logic */
(function(){
  'use strict';

  // Endpoints
  const WS_ORIGIN  = (location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host;
  let WS_DIALOG  = `${WS_ORIGIN}/api/thevoice/ws/dialog`;
  let WS_PRELOAD = `${WS_ORIGIN}/api/thevoice/ws/preload`;

  // State
  let ws = null;
  let SID = null;
  let currentPersona = null;
  let pendingPersona = null;
  let autoPersonaLaunch = null;
  let recording = false;
  let mediaRecorder = null;
  let chunks = [];
  let currentAudio = null;

  const DEFAULT_AUDIO_MIME = 'audio/mpeg';
  const WS_AUDIO_CHUNK_BYTES = 64 * 1024; // 64 KB chunks for WS uploads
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
    webm_opus_44100: 'audio/webm; codecs=\"opus\"',
    webm_opus_44100_32: 'audio/webm; codecs=\"opus\"',
    webm_opus_44100_64: 'audio/webm; codecs=\"opus\"',
    webm_opus_48000_96: 'audio/webm; codecs=\"opus\"',
  };
  const HAS_MEDIA_SOURCE = typeof window !== 'undefined' && typeof window.MediaSource !== 'undefined';

  let streamActive = false;
  let streamCodec  = DEFAULT_AUDIO_MIME;
  let streamChunks = [];
  let streamMode   = 'buffer'; // 'buffer' | 'mse'
  let streamMediaSource = null;
  let streamSourceBuffer = null;
  let streamObjectUrl = null;
  let streamQueue = [];
  let streamEnded = false;
  let isSpeaking = false;
  let researchActive = false;
  let researchLock = false;

  // Simple dedup for rapid identical sends
  let _lastSent = { norm: '', t: 0 };

  // DOM nodes (new structure)
  let startScreen, personaScreen, interactionScreen;
  let startBtn, personaControls, backToPersonaBtn, activePersonaDisplay;
  let askUI, askBtn, askBtnText, micIcon;
  let typedForm, typedInput, suggestionsBox, statusBadge, progressEl, researchStatusEl;
  let sunOutput, sunHeadline, sunSubheadline, sunBody, sunHistoryList, articleStatus;
  let liveTextEl, speakingSunEl, liveTextSlot, visualizerSlot;
  let liveTextMode = null;
  let liveTextBuffer = '';
  let sunHistory = [];

  // Reusable “speaking sun” visualizer instances
  let speakingSunViz = null;
  let greetingSunViz = null;
  let sunVizDriver = null;

  const TYPED_TEXT = 'CrownlandAI does not build assistants. We build AI structures capable of bearing responsibility.';
  let voiceOverlay, voiceOverlayPanel, overlayCloseBtn, overlayDismissEls, openOverlayButtons;
  let scrollTopBtn, navContainerEl, mobileMenuToggleBtn, mainNavEl;
  let privacyBannerEl, privacyCloseBtn;
  let authGreetingEl, greetingSunEl, startIconEl;
  let lastOverlayTrigger = null;
  let focusTrapCleanup = null;
  let typedTimer = null;
  let pendingGreetingAudio = false;
  let greetingTimeout = null;
  let startBtnLabelIdle = '';
  let startBtnLabelBusy = '';
  const VOICE_PREF_KEY = 'crownland.voice.pref';
  const PERSONA_PREF_KEY = 'crownland.voice.persona';
  const BOT_PREF_KEY = 'crownland.voice.bot';
  const TEXT_UI_PREF_KEY = 'crownland.voice.text_ui';
  const PRIVACY_BANNER_KEY = 'crownland.privacy.dismissed';
  const VOICE_PREF_DEFAULT = { mode: 'voice', granted: false };
  let voicePrefState = { ...VOICE_PREF_DEFAULT };
  let defaultPersona = 'altman';
  let botsCatalog = [];
  let botIndex = {};
  let activeBot = null;
  let autoListen = false;
  let autoResumeTimer = null;
  let userInterrupted = false;
  let manualInterruptRequested = false;
  let textChatVisible = false;
  let voiceConsentEl, voiceConsentAllowBtn, voiceConsentDeclineBtn, voiceConsentErrorEl;
  let textChatToggleBtn;
  let voiceConsentHeadlineDefault = '';
  let voiceConsentSummaryDefault = '';
  let voiceConsentEnableDefault = '';
  let voiceConsentStayDefault = '';
  let pendingConsentRequest = false;

  const visitContext = readVisitContext();
  const VISIT_HEARTBEAT_MIN_MS = 30000;
  let lastVisitHeartbeat = 0;
  const visitStartPerf = (typeof performance !== 'undefined' && performance.now) ? performance.now() : 0;

  document.addEventListener('DOMContentLoaded', initUI);
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'hidden') {
      sendVisitHeartbeat('page_hidden', true);
    } else {
      sendVisitHeartbeat('page_visible', true);
    }
  });

  function $(s, root){ return (root||document).querySelector(s); }
  function $all(s, root){ return Array.from((root||document).querySelectorAll(s)); }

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
      bot_slug: (getActiveBot() && getActiveBot().slug) ? getActiveBot().slug : 'thevoice',
      persona: currentPersona || pendingPersona || '',
      conversation_session_id: SID || null,
      reason: reason || undefined,
    };
    try {
      const blob = new Blob([JSON.stringify(payload)], { type: 'application/json' });
      if (navigator.sendBeacon && navigator.sendBeacon(visitContext.url, blob)) return;
    } catch (err) {
      console.warn('[Visit] sendBeacon failed, falling back', err);
    }
    try {
      fetch(visitContext.url, {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      }).catch(() => {});
    } catch (err) {
      console.warn('[Visit] heartbeat fetch failed', err);
    }
  }

  function loadBotCatalog(){
    const script = document.getElementById('bot-catalog-data');
    if (!script) {
      botsCatalog = [];
      botIndex = {};
      return;
    }
    try {
      botsCatalog = JSON.parse(script.textContent || '[]') || [];
    } catch (err) {
      console.warn('[Voice] bot catalog parse failed', err);
      botsCatalog = [];
    }
    // Only surface The Voice in the hero launch area; Polaris stays on the lower card.
    botsCatalog = botsCatalog.filter((bot) => (bot?.slug || '').toLowerCase() === 'thevoice');
    botIndex = {};
    botsCatalog.forEach((bot) => {
      const key = (bot?.slug || '').toLowerCase();
      if (key) botIndex[key] = bot;
    });
  }

  function resolveBot(slug){
    const key = (slug || '').toLowerCase();
    return botIndex[key] || null;
  }

  function getActiveBot(){
    return activeBot || (botsCatalog.length ? botsCatalog[0] : null);
  }

  function personaPrefKey(){
    const bot = getActiveBot();
    return `${PERSONA_PREF_KEY}.${bot ? bot.slug : 'thevoice'}`;
  }

  function computeDialogUrl(bot){
    const base = String(bot?.ws_prefix || `/api/${bot?.slug || 'thevoice'}/ws/`).replace(/\/+$/, '');
    return `${WS_ORIGIN}${base}/dialog`;
  }

  function computePreloadUrl(bot){
    const base = String(bot?.ws_prefix || `/api/${bot?.slug || 'thevoice'}/ws/`).replace(/\/+$/, '');
    return `${WS_ORIGIN}${base}/preload`;
  }

  function personaEndpoint(){
    const bot = getActiveBot();
    const slug = bot ? bot.slug : 'thevoice';
    return `/api/${slug}/persona`;
  }

  function getPersonaMeta(slug){
    const bot = getActiveBot();
    if (!bot || !Array.isArray(bot.personas)) return null;
    const key = (slug || '').toLowerCase();
    return bot.personas.find((p) => (p.slug || p.name || '').toLowerCase() === key) || null;
  }

  function renderBotLaunchButtons(){
    const container = document.getElementById('bot-launch-buttons');
    if (!container) return;
    container.innerHTML = '';
    if (!botsCatalog.length) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'btn btn-primary js-open-voice';
      btn.textContent = 'Launch The Voice';
      btn.addEventListener('click', () => openOverlayForBot('thevoice'));
      container.appendChild(btn);
      return;
    }
    botsCatalog.forEach((bot) => {
      if (bot.status && bot.status !== 'ready') return;
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'btn btn-primary bot-launch-btn js-open-voice';
      btn.dataset.bot = bot.slug;
      btn.textContent = bot.slug === 'thevoice' ? 'Launch The Voice' : `Launch ${bot.slug}`;
      btn.addEventListener('click', () => openOverlayForBot(bot.slug));
      container.appendChild(btn);
    });
  }

  function renderPersonasForBot(bot){
    if (!personaControls) return;
    if (!bot || !Array.isArray(bot.personas) || !bot.personas.length) {
      return; // keep static fallback cards
    }
    personaControls.innerHTML = '';
    bot.personas.forEach((persona) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'persona-card persona-btn';
      btn.dataset.persona = (persona.slug || persona.name || '').toLowerCase();
      const label = persona.name || persona.slug;
      const mode = (persona.output_mode || persona.io_mode || '').toLowerCase();
      const modeLabel = mode && mode.startsWith('text') ? 'Text persona' : 'Voice persona';
      btn.innerHTML = `<h3 class="font-bold text-xl">${label}</h3><p class="text-gray-400">${modeLabel}</p>`;
      btn.addEventListener('click', () => handlePersonaSelection(btn, { persona: btn.dataset.persona }));
      personaControls.appendChild(btn);
    });
  }

  function openOverlayForBot(slug){
    const candidate = resolveBot(slug) || botsCatalog.find((b) => (b.slug || '').toLowerCase() === String(slug || '').toLowerCase());
    const chosen = candidate || getActiveBot();
    if (chosen) {
      activeBot = chosen;
      WS_DIALOG = computeDialogUrl(chosen);
      WS_PRELOAD = computePreloadUrl(chosen);
      if (chosen.slug) localStorage.setItem(BOT_PREF_KEY, chosen.slug);
      renderPersonasForBot(chosen);
      defaultPersona = resolveDefaultPersona();
      updateActivePersonaDisplay(currentPersona || defaultPersona);
      if (ws && ws.readyState === WebSocket.OPEN) {
        try { ws.close(); } catch {}
        ws = null;
        SID = null;
      }
    }
    openOverlay();
  }

  function initUI(){
    // Map view containers
    startScreen       = $('#start-screen');
    personaScreen     = $('#persona-screen');
    interactionScreen = $('#interaction-screen');

    // Map interactive elements
    startBtn          = $('#start-button');
    if (startBtn) {
      startBtnLabelIdle = (startBtn.dataset.labelIdle || startBtn.textContent || '').trim();
      startBtnLabelBusy = (startBtn.dataset.labelBusy || startBtnLabelIdle || 'Connecting…').trim();
    }
    startIconEl       = $('#start-screen .icon-container');
    personaControls   = $('#persona-controls');
    backToPersonaBtn  = $('#back-to-persona');
    activePersonaDisplay = $('#active-persona-display');
    loadBotCatalog();
    const storedBot = localStorage.getItem(BOT_PREF_KEY);
    activeBot = resolveBot(storedBot) || botsCatalog.find((b) => (b.status || '').toLowerCase() === 'ready') || botsCatalog[0] || null;
    if (activeBot) {
      WS_DIALOG = computeDialogUrl(activeBot);
      WS_PRELOAD = computePreloadUrl(activeBot);
    }
    if (personaControls && activeBot) {
      renderPersonasForBot(activeBot);
    }
    defaultPersona = resolveDefaultPersona();

    askUI             = $('#ask-ui');
    askBtn            = $('#askBtn');
    askBtnText        = $('#askBtn-text');
    micIcon           = $('#mic-icon');

    typedForm         = $('#typed-form');
    typedInput        = $('#typed-input');
    suggestionsBox    = $('#suggestions');
    statusBadge       = $('#status-badge');
    progressEl        = $('#progress');
    researchStatusEl  = $('#research-status');

    sunOutput         = $('#sun-output');
    sunHeadline       = $('#sun-headline');
    sunSubheadline    = $('#sun-subheadline');
    sunBody           = $('#sun-body');
    sunHistoryList    = $('#sun-history-list');
    articleStatus     = $('#article-status');
    liveTextEl        = $('#live-text');
    speakingSunEl     = $('#speaking-sun');
    liveTextSlot      = liveTextEl ? liveTextEl.closest('.live-text-slot') : null;
    visualizerSlot    = speakingSunEl ? speakingSunEl.closest('.visualizer-slot') : null;

    authGreetingEl        = $('.auth-greeting');
    greetingSunEl         = $('#greeting-visual');
    voiceConsentEl        = $('#voice-consent');
    voiceConsentAllowBtn  = $('#voice-consent-allow');
    voiceConsentDeclineBtn = $('#voice-consent-decline');
    voiceConsentErrorEl   = $('#voice-consent-error');
    textChatToggleBtn     = $('#text-chat-toggle');

    if (voiceConsentEl) {
      const headlineEl = $('.voice-consent__copy h3', voiceConsentEl);
      const summaryEl = $('.voice-consent__summary', voiceConsentEl);
      voiceConsentHeadlineDefault = (headlineEl && headlineEl.textContent || '').trim();
      voiceConsentSummaryDefault = (summaryEl && summaryEl.textContent || '').trim();
    }
    if (voiceConsentAllowBtn) {
      voiceConsentEnableDefault = (voiceConsentAllowBtn.textContent || '').trim();
      voiceConsentAllowBtn.addEventListener('click', requestVoiceConsent);
    }
    if (voiceConsentDeclineBtn) {
      voiceConsentStayDefault = (voiceConsentDeclineBtn.textContent || '').trim();
      voiceConsentDeclineBtn.addEventListener('click', handleVoiceDecline);
    }
    if (textChatToggleBtn) {
      textChatToggleBtn.addEventListener('click', toggleTextChat);
    }

    ensureSunVisualizers();
    renderBotLaunchButtons();
    voiceOverlay           = $('#voice-overlay');
    voiceOverlayPanel      = voiceOverlay ? $('.voice-overlay__panel', voiceOverlay) : null;
    overlayCloseBtn        = $('#voice-overlay-close');
    overlayDismissEls      = voiceOverlay ? $all('[data-overlay-close]', voiceOverlay) : [];
    openOverlayButtons     = $all('.js-open-voice');
    scrollTopBtn          = $('#scrollToTopBtn');
    navContainerEl        = $('#nav-container');
    mobileMenuToggleBtn   = $('#mobile-menu-toggle');
    mainNavEl             = $('#main-nav');
    privacyBannerEl       = $('#privacy-banner');
    privacyCloseBtn       = $('#privacy-banner-close');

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
        btn.addEventListener('click', () => handlePersonaSelection(btn));
      });
    }

    openDialogWS();
    initOverlayControls();
    initNavigation();
    initVisibilityObservers();
    initTypedTerminal();
    initScrollToTop();
    initPrivacyBanner();
    initAuthGreetingBanner();
    hydratePreferences();
    syncTextChatVisibility();
    updateVoicePreferenceUI();
    if (window.lucide && typeof window.lucide.createIcons === 'function') {
      try { window.lucide.createIcons(); } catch (err) { console.warn('[UI] lucide render failed', err); }
    }
    sendVisitHeartbeat('page_load', true);
    clearLiveText();
  }

  function ensureSunVisualizers(){
    const SunViz = window.CrownlandSun || null;
    if (!SunViz || typeof SunViz.SunVisualizer !== 'function') return null;
    if (!speakingSunViz && speakingSunEl) speakingSunViz = new SunViz.SunVisualizer(speakingSunEl);
    if (!greetingSunViz && greetingSunEl) greetingSunViz = new SunViz.SunVisualizer(greetingSunEl);
    if (!sunVizDriver && typeof SunViz.SunVisualizerAudioDriver === 'function') {
      const visualizers = [speakingSunViz, greetingSunViz].filter(Boolean);
      if (visualizers.length) {
        sunVizDriver = new SunViz.SunVisualizerAudioDriver({ visualizers });
      }
    }
    return sunVizDriver;
  }

  // --- View Management ---
  function showView(viewToShow) {
    [startScreen, personaScreen, interactionScreen].forEach(view => { if (view) view.classList.remove('active-view'); });
    if (viewToShow) viewToShow.classList.add('active-view');
  }
  function showPersonaScreen() {
    stopAudioPlayback();
    setSuggestionsVisible(true);
    showView(personaScreen);
    if (personaControls){
      personaControls.querySelectorAll('.persona-btn').forEach((btn) => {
        btn.classList.remove('preferred');
        btn.removeAttribute('aria-current');
      });
      const preferred = selectPersonaByName(defaultPersona);
      if (preferred && !preferred.classList.contains('active')) {
        preferred.classList.add('preferred');
        preferred.setAttribute('aria-current', 'true');
      }
    }
    updateVisualizerState();
  }
  function showInteractionScreen() {
    showView(interactionScreen);
    updateVisualizerState();
  }
  const PERSONA_LABELS = { altman: 'Technologist', anand: 'Government', young: 'Journalist', sun: 'Editorial' };
  function updateActivePersonaDisplay(persona) {
    if (!activePersonaDisplay) return;
    const key = (persona||'').toLowerCase();
    let label = PERSONA_LABELS[key];
    if (!label && key) label = key.charAt(0).toUpperCase() + key.slice(1);
    if (!label) label = '—';
    const botLabel = getActiveBot()?.slug ? getActiveBot().slug : 'Bot';
    activePersonaDisplay.textContent = `${botLabel}: ${label}`;
  }

  function setSuggestionsVisible(on){
    if (!suggestionsBox) return;
    const shouldShow = !!on && currentPersona !== 'sun';
    suggestionsBox.classList.toggle('hidden', !shouldShow);
  }

  function resetOverlayState(opts = {}){
    const defaultView = (opts.defaultView || 'start').toLowerCase();
    currentPersona = null;
    pendingPersona = null;
    setResearchLock(false);
    autoPersonaLaunch = null;
    userInterrupted = false;
    manualInterruptRequested = false;
    clearAutoRecordingTimer();
    stopRecording();
    setSuggestionsVisible(true);
    stopAudioPlayback();
    setSpeaking(false);
    setLoading(false);
    updateActivePersonaDisplay('');
    sunHistory = [];
    if (sunHistoryList) {
      sunHistoryList.innerHTML = '';
      const parent = sunHistoryList.parentElement;
      if (parent) parent.classList.add('hidden');
    }
    if (sunOutput) sunOutput.classList.add('hidden');
    clearLiveText();
    if (articleStatus) {
      articleStatus.textContent = '';
      articleStatus.classList.add('hidden');
    }
    if (typedInput) {
      typedInput.value = '';
      try { typedInput.disabled = true; } catch {}
    }
    if (askBtn) askBtn.disabled = true;
    updateTextInputState();
    if (personaControls){
      personaControls.querySelectorAll('.persona-btn').forEach(btn => {
        btn.classList.remove('active');
        btn.removeAttribute('aria-busy');
        btn.disabled = false;
      });
    }
    setStatus('offline');
    pendingGreetingAudio = false;
    if (greetingTimeout) { clearTimeout(greetingTimeout); greetingTimeout = null; }
    showGreetingAnimation(false);
    if (startBtn) {
      startBtn.disabled = false;
      startBtn.classList.remove('is-busy');
      startBtn.removeAttribute('aria-busy');
      if (startBtnLabelIdle) startBtn.textContent = startBtnLabelIdle;
    }
    syncTextChatVisibility();
    if (voiceConsentEl) {
      voiceConsentEl.classList.add('hidden');
      voiceConsentEl.setAttribute('aria-hidden', 'true');
    }
    const targetView = (defaultView === 'persona') ? personaScreen : (defaultView === 'interaction' ? interactionScreen : startScreen);
    showView(targetView);
    updateVisualizerState();
  }

  function prepareSunView(){
    if (!sunOutput || !articleStatus) return;
    articleStatus.textContent = 'Connecting…';
    articleStatus.classList.remove('hidden');
    if (sunHeadline) sunHeadline.textContent = '';
    if (sunSubheadline) sunSubheadline.textContent = '';
    if (sunBody) sunBody.innerHTML = '<p class="sun-placeholder">The structured article will appear here once the response is ready.</p>';
    sunOutput.classList.remove('hidden');
  }

  function showGreetingAnimation(on){
    ensureSunVisualizers();
    const hasSun = !!greetingSunViz || !!greetingSunEl;
    if (!hasSun) return;
    const show = !!on;
    if (greetingSunViz) {
      greetingSunViz.setVisible(show);
    } else if (greetingSunEl) {
      greetingSunEl.classList.toggle('hidden', !show);
      if (!show) {
        try { greetingSunEl.style.setProperty('--speak', '0'); } catch {}
      }
    }
    if (startIconEl) startIconEl.classList.toggle('hidden', show);
  }

  function completeGreetingSequence(force=false){
    if (!pendingGreetingAudio && !force) return;
    pendingGreetingAudio = false;
    if (greetingTimeout) { clearTimeout(greetingTimeout); greetingTimeout = null; }
    if (!voiceOverlay || !voiceOverlay.classList.contains('active')) {
      if (startBtn) {
        startBtn.disabled = false;
        startBtn.classList.remove('is-busy');
        startBtn.setAttribute('aria-busy', 'false');
        if (startBtnLabelIdle) startBtn.textContent = startBtnLabelIdle;
      }
      return;
    }
    showGreetingAnimation(false);
    if (startBtn) {
      startBtn.classList.remove('is-busy');
      startBtn.setAttribute('aria-busy', 'false');
      if (startBtnLabelIdle) startBtn.textContent = startBtnLabelIdle;
    }
    const hasConfirmedPersona = !!currentPersona;
    const hasPendingPersona = !!pendingPersona;
    if (hasConfirmedPersona || hasPendingPersona) {
      showInteractionScreen();
      if (hasConfirmedPersona) {
        const isLoading = progressEl && !progressEl.classList.contains('hidden');
        if (!recording && !isSpeaking && !isLoading) {
          setStatus('ready');
        }
        updateVoicePreferenceUI();
      } else {
        setStatus('offline');
      }
    } else {
      showPersonaScreen();
      setStatus('offline');
      if (personaControls){
        const firstPersona = personaControls.querySelector('.persona-btn');
        if (firstPersona && typeof firstPersona.focus === 'function') {
          try { firstPersona.focus({ preventScroll: true }); } catch {}
        }
      }
    }
  }

  function initAuthGreetingBanner(){
    if (!authGreetingEl) return;
    requestAnimationFrame(() => authGreetingEl.classList.add('auth-greeting--visible'));
    setTimeout(() => {
      authGreetingEl.classList.add('auth-greeting--dismissed');
      setTimeout(() => {
        if (authGreetingEl && authGreetingEl.parentElement) {
          authGreetingEl.parentElement.removeChild(authGreetingEl);
        }
      }, 350);
    }, 3000);
  }

  async function handlePersonaSelection(btn, opts = {}){
    if (!btn && !opts.persona) return;
    const persona = (opts.persona || (btn && btn.dataset.persona) || '').toLowerCase();
    if (!persona) return;
    let targetBtn = btn;
    if (!targetBtn && personaControls) {
      targetBtn = selectPersonaByName(persona);
    }
    if (!targetBtn) return;

    pendingPersona = persona;
    updateActivePersonaDisplay(persona);

    if (askBtn) askBtn.disabled = true;
    updateTextInputState();

    if (personaControls){
      personaControls.querySelectorAll('.persona-btn').forEach((el) => {
        el.classList.remove('active');
        el.classList.remove('preferred');
        el.setAttribute('aria-disabled', 'true');
        el.removeAttribute('aria-current');
        el.disabled = true;
      });
    }
    targetBtn.classList.add('active');
    targetBtn.setAttribute('aria-busy', 'true');

    let hadError = false;
    setLoading(true);
    setStatus('processing', 'Connecting…');
    stopAudioPlayback();
    setSpeaking(false);
    setSuggestionsVisible(false);
    showInteractionScreen();
    updateVisualizerState();
    setLiveText('Connecting to the persona…', 'status');

    try {
      await waitForSid();
      await setPersona(persona);
      currentPersona = persona;
      pendingPersona = null;
      updateVisualizerState();
      updateTextInputState();
      sunHistory = [];
      if (sunHistoryList) {
        sunHistoryList.innerHTML = '';
        const parent = sunHistoryList.parentElement;
        if (parent) parent.classList.add('hidden');
      }
      clearLiveText('status');
      if (persona === 'sun') {
        prepareSunView();
        if (!textChatVisible) {
          textChatVisible = true;
          persistTextChatState();
        }
      } else {
        if (sunOutput) sunOutput.classList.add('hidden');
        if (articleStatus) {
          articleStatus.textContent = '';
          articleStatus.classList.add('hidden');
        }
        setSuggestionsVisible(true);
      }
      persistPersonaPreference(persona);
      setStatus('ready');
      updateVoicePreferenceUI();
      updateTextInputState();
      sendVisitHeartbeat('persona_set', true);
    } catch (err) {
      console.warn('[Persona] ACK failed', err);
      targetBtn.classList.remove('active');
      hadError = true;
      setStatus('error');
      pendingPersona = null;
      updateVisualizerState();
      showPersonaScreen();
      updateActivePersonaDisplay('');
      clearLiveText('status');
    } finally {
      setLoading(false, { skipStatus: hadError });
      if (hadError) {
        setTimeout(() => {
          if (!voiceOverlay || !voiceOverlay.classList.contains('active')) return;
          if (!recording && !isSpeaking) setStatus('offline');
        }, 1300);
      }
      if (personaControls){
        personaControls.querySelectorAll('.persona-btn').forEach((el) => {
          el.removeAttribute('aria-disabled');
          el.removeAttribute('aria-busy');
          el.disabled = false;
        });
      }
    }
    syncTextChatVisibility();
  }

  function launchLiveMode(){
    if (autoPersonaLaunch) return;
    const persona = resolveDefaultPersona();
    if (!personaControls) {
      showInteractionScreen();
      return;
    }
    const targetBtn = selectPersonaByName(persona);
    if (!targetBtn) {
      showPersonaScreen();
      return;
    }
    autoPersonaLaunch = Promise.resolve(handlePersonaSelection(targetBtn, { persona }))
      .catch((err) => {
        console.warn('[Voice] auto persona selection failed', err);
      })
      .finally(() => { autoPersonaLaunch = null; });
  }

  // WS: Dialog
  function openDialogWS(){
    if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) return;
    ws = new WebSocket(WS_DIALOG);
    ws.binaryType = 'arraybuffer';
    streamActive = false; streamCodec = DEFAULT_AUDIO_MIME; streamChunks = [];
    ws.onmessage = onDialogMessage;
    ws.onerror   = (e) => console.warn('[WS] dialog error', e);
    ws.onclose   = () => {
      SID = null;
      userInterrupted = false;
      manualInterruptRequested = false;
      setStatus('offline');
      setResearchLock(false);
    };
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
      if (msg?.type === 'ready' && msg?.sid){
        SID = msg.sid;
        setStatus('ready');
        setResearchLock(false);
        updateVoicePreferenceUI();
        researchActive = false;
        hideResearchStatus();
        sendVisitHeartbeat('ws_ready', true);
        return;
      }
      if (msg?.type === 'web_research'){ handleWebResearch(msg); return; }
      if (msg?.type === 'asr_status'){ handleAsrStatus(msg); return; }
      if (msg?.type === 'asr_transcript'){ handleAsrTranscript(msg); return; }
      if (msg?.type === 'interrupt'){
        userInterrupted = manualInterruptRequested;
        stopAudioPlayback();
        setSpeaking(false);
        showArticleStatus(true);
        researchActive = false;
        hideResearchStatus();
        setResearchLock(false);
        clearLiveText();
        return;
      }
      if (msg?.type === 'text_stream_start'){
        userInterrupted = false;
        manualInterruptRequested = false;
        clearLiveText('input');
        setLiveText('', 'output');
        setLoading(true);
        if (researchActive) {
          researchActive = false;
          hideResearchStatus();
        }
        return;
      }
      if (msg?.type === 'text_stream_delta'){
        const delta = typeof msg.delta === 'string' ? msg.delta : '';
        appendLiveText(delta, 'output');
        return;
      }
      if (msg?.type === 'text_stream_end'){
        setLoading(false);
        if (!streamActive) setResearchLock(false);
        return;
      }
      if (msg?.type === 'response_text'){
        if (typeof msg.text === 'string' && msg.text.trim()) {
          setLiveText(msg.text.trim(), 'output');
        }
        return;
      }
      if (msg?.type === 'sun_progress') {
        if (articleStatus) articleStatus.textContent = msg.message || 'Writing…';
        showArticleStatus(true);
        setLoading(true);
        return;
      }
      if (msg?.type === 'sun_article' || (msg && msg.headline && msg.body)){
        setLoading(false);
        userInterrupted = false;
        manualInterruptRequested = false;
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
        if (userInterrupted) {
          streamActive = false;
          streamChunks = [];
          streamCodec = DEFAULT_AUDIO_MIME;
          return;
        }
        setLoading(false); // stop progress when speaking starts
        streamCodec = (msg.codec && typeof msg.codec === 'string') ? msg.codec : DEFAULT_AUDIO_MIME;
        beginStreamPlayback(streamCodec);
        setSpeaking(true);
        return;
      }
      if (msg?.type === 'audio_stream_end'){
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
        }
        if (userInterrupted) {
          userInterrupted = false;
          manualInterruptRequested = false;
          setSpeaking(false);
          if (autoListen) maybeStartRecording({ delay: 220 });
        }
        setResearchLock(false);
        return;
      }
      if (msg?.type === 'diagnostic'){ console.warn('[WS diag]', msg); return; }
      return;
    }
    // Binary frames → audio (streaming or classic)
    (async () => {
      const buffer = ev.data instanceof Blob ? await ev.data.arrayBuffer() : ev.data;
      if (streamActive) {
        if (streamMode === 'mse') {
          if (userInterrupted) return;
          enqueueStreamChunk(buffer);
        } else {
          if (userInterrupted) return;
          streamChunks.push(buffer);
        }
      } else {
        if (userInterrupted) return;
        playBytes(buffer, streamCodec);
      }
    })();
  }

  function handleAsrStatus(msg){
    const stage = String(msg.stage || '').toLowerCase();
    if (stage === 'recording') {
      setStatus('listening');
      return;
    }
    if (stage === 'transcribing') {
      setLoading(true, { skipStatus: true });
      setStatus('processing', 'Transcribing…');
      return;
    }
    if (stage === 'cancelled') {
      setLoading(false);
      clearLiveText('input');
      const reason = String(msg.reason || '');
      if (reason && reason !== 'already_active') {
        setStatus('error');
        setTimeout(() => {
          if (!recording && !isSpeaking) setStatus(currentPersona ? 'ready' : 'offline');
        }, 1500);
      } else if (!recording && !isSpeaking) {
        setStatus(currentPersona ? 'ready' : 'offline');
      }
      if (autoListen && !recording && !isSpeaking) {
        maybeStartRecording({ delay: 320 });
      }
      return;
    }
    if (stage === 'complete') {
      if (!isSpeaking) setStatus(currentPersona ? 'ready' : 'offline');
      if (!msg.text_present) {
        clearLiveText('input');
      }
      setLoading(false);
      if (autoListen && !recording && !isSpeaking) {
        maybeStartRecording({ delay: 260 });
      }
    }
  }

  function handleAsrTranscript(msg){
    const text = typeof msg.text === 'string' ? msg.text.trim() : '';
    if (!text){
      clearLiveText('input');
      return;
    }
    setLiveText(text, 'input');
  }

  function setResearchLock(lockOn){
    researchLock = !!lockOn;
    if (researchLock) {
      stopRecording();
      clearAutoRecordingTimer();
    }
    updateVoicePreferenceUI();
    updateTextInputState();
  }

  function updateTextInputState(){
    const allow = !!(currentPersona || pendingPersona) && !researchLock;
    if (typedInput) {
      try { typedInput.disabled = !allow; } catch {}
    }
    if (typedForm){
      const submitBtn = typedForm.querySelector('button[type="submit"]');
      if (submitBtn) submitBtn.disabled = !allow;
    }
  }

  function handleWebResearch(msg){
    const state = String(msg.state || '').toLowerCase();
    const label = typeof msg.label === 'string' ? msg.label.trim() : '';
    const message = typeof msg.message === 'string' ? msg.message.trim() : '';
    const banner = label || message;
    if (state === 'pending') {
      researchActive = true;
      setResearchLock(true);
      showResearchStatus(banner || 'Researching…');
      setStatus('research', banner || message || 'Researching…');
      return;
    }
    if (state === 'ready') {
      researchActive = false;
      hideResearchStatus();
      if (banner) setStatus('ready', banner);
      return;
    }
    if (state === 'complete') {
      researchActive = false;
      hideResearchStatus();
      if (banner) {
        setStatus('ready', banner);
      } else if (!recording && !isSpeaking) {
        setStatus('processing');
      }
      return;
    }
    if (state === 'error') {
      researchActive = false;
      showResearchStatus('Research konnte nicht abgeschlossen werden.');
      setStatus('processing', 'Processing…');
      setTimeout(() => {
        if (!researchActive) hideResearchStatus();
      }, 2000);
      setResearchLock(false);
      return;
    }
    // default: clear any banner
    researchActive = false;
    hideResearchStatus();
    setResearchLock(false);
  }

  // Persona ACK
  async function setPersona(p){
    if (!SID) throw new Error('No SID');
    const bot = getActiveBot();
    const endpoint = personaEndpoint();
    const r = await fetch(endpoint, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Session-ID': SID,
        'X-Bot': bot?.slug || 'thevoice',
      },
      body: JSON.stringify({ persona: p })
    });
    if (!r.ok) throw new Error('persona ack failed');
    return r.json().catch(() => ({}));
  }

  // Start/Preload
  function onStartClicked(){
    if (pendingGreetingAudio) return;
    pendingGreetingAudio = true;
    showView(startScreen);
    showGreetingAnimation(true);
    setStatus('processing', startBtnLabelBusy || 'Connecting…');
    if (startBtn) {
      startBtn.disabled = true;
      startBtn.classList.add('is-busy');
      startBtn.setAttribute('aria-busy', 'true');
      if (startBtnLabelBusy) startBtn.textContent = startBtnLabelBusy;
    }
    if (greetingTimeout) clearTimeout(greetingTimeout);
    greetingTimeout = setTimeout(() => completeGreetingSequence(true), 30000);

    const botSlug = getActiveBot()?.slug || 'thevoice';
    if (!WS_PRELOAD || botSlug !== 'thevoice') {
      completeGreetingSequence(true);
      return;
    }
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
      if (preloadChunks.length) {
        playBytes(mergeArrayBuffers(preloadChunks), DEFAULT_AUDIO_MIME);
      } else {
        console.warn('[Start] No greeting audio received, continuing to persona selection.');
        completeGreetingSequence(true);
      }
    };
    preloadWS.onerror = (e) => {
      console.warn('[WS] preload error', e);
      completeGreetingSequence(true);
    };
  }

  // Ask: Mic → ASR → WS
  function onAskClick(e){
    e.preventDefault();
    if (!askBtn) return;
    if (askBtn.disabled) {
      if (voicePrefState.mode === 'voice' && !voicePrefState.granted) {
        showVoiceConsent('request');
      }
      return;
    }
    if (!SID || !currentPersona) return;
    if (isSpeaking) {
      requestInterrupt('user_button');
      return;
    }
    if (!canRecordVoice()) {
      if (voicePrefState.mode === 'voice') {
        showVoiceConsent('request');
      }
      return;
    }
    if (!recording) startRecording(); else stopRecording();
  }

  function uiSetRecording(on){
    recording = on;
    if (askBtn){ askBtn.classList.toggle('recording', on); }
    setStatus(on ? 'listening' : 'ready');
    updateVisualizerState();
    if (!on && autoListen) {
      maybeStartRecording({ delay: 240 });
    }
  }

  async function startRecording(){
    if (researchLock) return;
    if (!canRecordVoice()) {
      if (voicePrefState.mode === 'voice' && !voicePrefState.granted) {
        showVoiceConsent('request');
      }
      return;
    }
    clearVoiceConsentError();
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
      clearAutoRecordingTimer();
      chunks = [];
      mediaRecorder = new MediaRecorder(stream, { mimeType: codec });
      mediaRecorder.ondataavailable = (e) => { if (e.data && e.data.size) chunks.push(e.data); };
      mediaRecorder.onstop = async () => {
        const blob = new Blob(chunks, { type: 'audio/webm' });
        if (blob.size < 2048){ uiSetRecording(false); return; }
        await sendAudioBlob(blob);
        uiSetRecording(false);
        try { stream.getTracks().forEach(t => t.stop()); } catch {}
      };
      mediaRecorder.start();
      uiSetRecording(true);
      startSilenceDetector(stream, mediaRecorder);
    } catch (e){ console.error('getUserMedia failed', e); uiSetRecording(false); }
  }
  function stopRecording(){ try { if (mediaRecorder && mediaRecorder.state === 'recording') mediaRecorder.stop(); } catch {} }

  async function sendAudioBlob(blob){
    if (!blob || !blob.size) return;
    setSuggestionsVisible(false);
    try {
      await waitForSid();
    } catch (err) {
      console.error('[ASR] No SID, cannot send audio', err);
      return;
    }
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      console.error('[ASR] Dialog WS not ready');
      return;
    }

    const mime = blob.type || 'audio/webm';
    try {
      const buffer = await blob.arrayBuffer();
      const totalBytes = buffer.byteLength;
      const chunkSize = WS_AUDIO_CHUNK_BYTES;
      ws.send(JSON.stringify({ type: 'audio_start', mime, size: totalBytes }));
      setLoading(true, { skipStatus: true });
      setStatus('processing', 'Uploading…');
      for (let offset = 0; offset < totalBytes; offset += chunkSize) {
        const chunk = buffer.slice(offset, Math.min(totalBytes, offset + chunkSize));
        ws.send(chunk);
      }
      ws.send(JSON.stringify({
        type: 'audio_end',
        chunks: Math.ceil(totalBytes / chunkSize),
      }));
    } catch (err) {
      console.error('[ASR] WS audio send failed', err);
      try { ws && ws.send(JSON.stringify({ type: 'audio_cancel', reason: 'client_error' })); } catch {}
      setLoading(false);
    }
  }

  // Send typed text directly over dialog WS
  function sendText(text){
    if (!text || !SID || !currentPersona) return;
    if (researchLock) {
      setLiveText('Research in progress. Please wait for the answer.', 'status');
      return;
    }

    // Hide suggestions on first interaction
    setSuggestionsVisible(false);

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
    if (!audio) return;
    currentAudio = audio;
    const cleanupUrl = () => {
      if (!objectUrl) return;
      try { URL.revokeObjectURL(objectUrl); } catch {}
    };
    audio.addEventListener('playing', () => {
      setSpeaking(true);
      startSunAnalyzer(audio);
      if (pendingGreetingAudio && greetingTimeout) {
        clearTimeout(greetingTimeout);
        greetingTimeout = null;
      }
    });
    audio.addEventListener('ended', () => {
      setSpeaking(false);
      stopSunAnalyzer();
      cleanupUrl();
      if (!currentPersona && pendingGreetingAudio) completeGreetingSequence();
    });
    audio.addEventListener('pause', () => {
      setSpeaking(false);
      stopSunAnalyzer();
      if (!currentPersona && pendingGreetingAudio) completeGreetingSequence(true);
    });
    audio.addEventListener('error', () => {
      setSpeaking(false);
      stopSunAnalyzer();
      cleanupUrl();
      if (!currentPersona && pendingGreetingAudio) completeGreetingSequence(true);
    });
  }

  function teardownStreamingState(){
    try {
      if (streamSourceBuffer) {
        streamSourceBuffer.removeEventListener('updateend', flushStreamQueue);
      }
    } catch {}
    streamSourceBuffer = null;
    try {
      if (streamMediaSource && streamMediaSource.readyState === 'open') {
        streamMediaSource.endOfStream();
      }
    } catch {}
    streamMediaSource = null;
    if (streamObjectUrl){
      try { URL.revokeObjectURL(streamObjectUrl); } catch {}
    }
    streamObjectUrl = null;
    streamQueue = [];
    streamEnded = false;
    streamMode = 'buffer';
  }

  function beginStreamPlayback(codec){
    stopAudioPlayback();
    streamActive = true;
    streamChunks = [];
    streamQueue = [];
    streamEnded = false;

    const mime = resolveMime(codec);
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
    attachAudioEvents(audio, streamObjectUrl);

    const playPromise = audio.play();
    if (playPromise && typeof playPromise.then === 'function') {
      playPromise.catch((err) => console.warn('[AUDIO] autoplay rejected:', err));
    }

    const handleSourceOpen = () => {
      if (!streamMediaSource) return;
      streamMediaSource.removeEventListener('sourceopen', handleSourceOpen);
      try {
        streamSourceBuffer = streamMediaSource.addSourceBuffer(mime);
        streamSourceBuffer.mode = 'sequence';
        streamSourceBuffer.addEventListener('updateend', flushStreamQueue);
        flushStreamQueue();
      } catch (e) {
        console.warn('[AUDIO] Failed to initialise MediaSource buffer:', e);
        teardownStreamingState();
        streamMode = 'buffer';
      }
    };

    streamMediaSource.addEventListener('sourceopen', handleSourceOpen);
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
    } catch (err) {
      console.warn('[AUDIO] Failed to enqueue stream chunk:', err);
    }
  }

  function flushStreamQueue(){
    if (streamMode !== 'mse' || !streamSourceBuffer || !streamMediaSource) return;
    if (streamSourceBuffer.updating) return;

    if (streamQueue.length){
      const chunk = streamQueue.shift();
      try {
        streamSourceBuffer.appendBuffer(chunk);
      } catch (err) {
        console.warn('[AUDIO] appendBuffer failed:', err);
        // revert to buffered playback for the remainder
        streamChunks.push(chunk);
        streamMode = 'buffer';
        teardownStreamingState();
      }
      return;
    }

    if (streamEnded && streamMediaSource.readyState === 'open') {
      try {
        streamMediaSource.endOfStream();
      } catch (e) {
        console.warn('[AUDIO] endOfStream failed:', e);
      } finally {
        streamEnded = false;
      }
    }
  }

  function finalizeStreamPlayback(){
    if (streamMode === 'mse'){
      streamEnded = true;
      flushStreamQueue();
    }
  }

  function playBytes(buffer, mime){
    try {
      stopAudioPlayback();
      const blob = new Blob([buffer], { type: resolveMime(mime || DEFAULT_AUDIO_MIME) });
      const url  = URL.createObjectURL(blob);
      const audio = new Audio(url);
      attachAudioEvents(audio, url);
      const p = audio.play();
      if (p && typeof p.then === 'function') {
        p.then(() => {
          setLoading(false);
        }).catch((err) => {
          console.warn('[AUDIO] play rejected:', err);
          setLoading(false);
          if (pendingGreetingAudio) completeGreetingSequence(true);
        });
      } else {
        setLoading(false);
      }
    } catch (e) {
      console.error('[AUDIO] play failed:', e);
      if (pendingGreetingAudio) completeGreetingSequence(true);
    }
  }
  function stopAudioPlayback(){
    try{
      if (currentAudio){
        try { currentAudio.pause(); } catch {}
        try { currentAudio.src = ''; } catch {}
      }
      currentAudio = null;
      teardownStreamingState();
      streamActive = false;
      streamChunks = [];
      setSpeaking(false);
      stopSunAnalyzer();
    }catch(e){
      console.warn('[UI] Audio stop failed:', e);
    }
  }

  function startSunAnalyzer(audio){
    try {
      const driver = ensureSunVisualizers();
      if (!driver || !audio) return;
      const maybePromise = driver.start(audio);
      if (maybePromise && typeof maybePromise.catch === 'function') {
        maybePromise.catch(err => console.warn('[SUN] analyzer start failed', err));
      }
    } catch (e) {
      console.warn('[SUN] analyzer init failed', e);
    }
  }

  function stopSunAnalyzer(){
    try {
      const driver = sunVizDriver || ensureSunVisualizers();
      if (driver && typeof driver.stop === 'function') {
        driver.stop();
      } else {
        if (speakingSunEl) speakingSunEl.style.setProperty('--speak', '0');
        if (greetingSunEl) greetingSunEl.style.setProperty('--speak', '0');
      }
    } catch (e) {
      console.warn('[SUN] analyzer teardown failed', e);
    }
  }

  // --- Preference & auto-listen helpers -------------------------------------

  function hydratePreferences(){
    try {
      voicePrefState = loadVoicePreference();
    } catch {
      voicePrefState = { ...VOICE_PREF_DEFAULT };
    }
    autoListen = voicePrefState.mode === 'voice' && voicePrefState.granted;
    const storedPersona = readPref(personaPrefKey());
    if (storedPersona) {
      defaultPersona = String(storedPersona).trim().toLowerCase() || defaultPersona;
    }
    const textPref = readPref(TEXT_UI_PREF_KEY);
    if (textPref) {
      textChatVisible = String(textPref).trim().toLowerCase() === 'expanded';
    }
  }

  function readPref(key){
    try {
      return window.localStorage.getItem(key);
    } catch {
      return null;
    }
  }

  function writePref(key, value){
    try {
      if (value === null || typeof value === 'undefined') {
        window.localStorage.removeItem(key);
      } else {
        window.localStorage.setItem(key, String(value));
      }
    } catch {}
  }

  function loadVoicePreference(){
    const raw = readPref(VOICE_PREF_KEY);
    if (!raw) return { ...VOICE_PREF_DEFAULT };
    try {
      const parsed = JSON.parse(raw);
      const mode = parsed && parsed.mode === 'text' ? 'text' : 'voice';
      const granted = !!(parsed && parsed.granted);
      return { mode, granted };
    } catch {
      return { ...VOICE_PREF_DEFAULT };
    }
  }

  function persistVoicePreference(){
    writePref(VOICE_PREF_KEY, JSON.stringify(voicePrefState));
  }

  function persistPersonaPreference(persona){
    if (!persona) return;
    defaultPersona = String(persona).trim().toLowerCase() || defaultPersona;
    writePref(personaPrefKey(), defaultPersona);
  }

  function persistTextChatState(){
    writePref(TEXT_UI_PREF_KEY, textChatVisible ? 'expanded' : 'collapsed');
  }

  function toggleTextChat(){
    textChatVisible = !textChatVisible;
    persistTextChatState();
    syncTextChatVisibility();
    if (textChatVisible && typedInput && typeof typedInput.focus === 'function') {
      try { typedInput.focus({ preventScroll: true }); } catch {}
    }
  }

  function syncTextChatVisibility(){
    if (typedForm) {
      typedForm.classList.toggle('is-collapsed', !textChatVisible);
    }
    if (askUI) {
      askUI.classList.toggle('text-collapsed', !textChatVisible);
    }
    if (textChatToggleBtn) {
      const showLabel = textChatToggleBtn.getAttribute('data-label-text') || 'Text Chat';
      const hideLabel = textChatToggleBtn.getAttribute('data-label-voice') || 'Voice Input';
      textChatToggleBtn.textContent = textChatVisible ? hideLabel : showLabel;
      textChatToggleBtn.setAttribute('aria-pressed', String(!!textChatVisible));
    }
    updateLiveTextView(liveTextBuffer);
  }

  function personaSupportsVoice(name){
    const meta = getPersonaMeta(name);
    const mode = (meta && (meta.output_mode || meta.io_mode || '') || '').toLowerCase();
    if (mode && mode.startsWith('text')) return false;
    return (String(name || '').trim().toLowerCase() !== 'sun');
  }

  function updateVoicePreferenceUI(){
    const hasPersona = !!currentPersona;
    const persona = ((hasPersona ? currentPersona : defaultPersona) || '').toLowerCase();
    const voiceCapable = personaSupportsVoice(persona);
    const wantsVoice = voicePrefState.mode === 'voice';
    const consentGranted = wantsVoice && voicePrefState.granted;
    autoListen = consentGranted && voiceCapable && hasPersona;

    if (askBtn) {
      const enabled = voiceCapable && wantsVoice && consentGranted && hasPersona && !researchLock;
      askBtn.disabled = !enabled;
      askBtn.setAttribute('aria-disabled', String(!enabled));
    }
    if (micIcon) {
      micIcon.classList.toggle('muted', !voiceCapable || !wantsVoice || !consentGranted || !hasPersona);
    }

    if (!hasPersona) {
      hideVoiceConsent();
      stopRecording();
      clearAutoRecordingTimer();
      setStatus('offline');
      updateVisualizerState();
      updateLiveTextView(liveTextBuffer);
      return;
    }

    if (!voiceCapable) {
      hideVoiceConsent();
      stopRecording();
      clearAutoRecordingTimer();
      setStatus('ready');
      updateVisualizerState();
      updateLiveTextView(liveTextBuffer);
      return;
    }

    if (!wantsVoice) {
      stopRecording();
      clearAutoRecordingTimer();
      showVoiceConsent('disabled');
      setStatus('ready');
      updateVisualizerState();
      updateLiveTextView(liveTextBuffer);
      return;
    }

    if (!consentGranted) {
      stopRecording();
      clearAutoRecordingTimer();
      showVoiceConsent('request');
      setStatus('offline');
      updateVisualizerState();
      updateLiveTextView(liveTextBuffer);
      return;
    }

    hideVoiceConsent();
    updateVisualizerState();
    if (!recording && !isSpeaking) {
      maybeStartRecording({ delay: 220 });
    }
    updateLiveTextView(liveTextBuffer);
  }

  function showVoiceConsent(mode){
    if (!voiceConsentEl) return;
    const headlineEl = $('.voice-consent__copy h3', voiceConsentEl);
    const summaryEl = $('.voice-consent__summary', voiceConsentEl);
    if (mode === 'disabled') {
      if (headlineEl) headlineEl.textContent = 'Voice input disabled';
      if (summaryEl) summaryEl.textContent = 'Voice input is currently disabled. Enable the microphone to resume the live conversation.';
      if (voiceConsentAllowBtn && voiceConsentEnableDefault) voiceConsentAllowBtn.textContent = voiceConsentEnableDefault;
      if (voiceConsentDeclineBtn && voiceConsentStayDefault) voiceConsentDeclineBtn.textContent = voiceConsentStayDefault;
    } else {
      if (headlineEl) headlineEl.textContent = voiceConsentHeadlineDefault || 'Enable voice input';
      if (summaryEl) summaryEl.textContent = voiceConsentSummaryDefault || 'Authorise the microphone once and we will keep listening automatically.';
      if (voiceConsentAllowBtn && voiceConsentEnableDefault) voiceConsentAllowBtn.textContent = voiceConsentEnableDefault;
      if (voiceConsentDeclineBtn && voiceConsentStayDefault) voiceConsentDeclineBtn.textContent = voiceConsentStayDefault;
    }
    voiceConsentEl.classList.remove('hidden');
    voiceConsentEl.setAttribute('aria-hidden', 'false');
  }

  function hideVoiceConsent(){
    if (!voiceConsentEl) return;
    voiceConsentEl.classList.add('hidden');
    voiceConsentEl.setAttribute('aria-hidden', 'true');
    clearVoiceConsentError();
  }

  function setVoiceConsentError(message){
    if (!voiceConsentErrorEl) return;
    voiceConsentErrorEl.textContent = message;
    voiceConsentErrorEl.classList.remove('hidden');
  }

  function clearVoiceConsentError(){
    if (!voiceConsentErrorEl) return;
    voiceConsentErrorEl.textContent = '';
    voiceConsentErrorEl.classList.add('hidden');
  }

  async function requestVoiceConsent(){
    if (pendingConsentRequest) return;
    pendingConsentRequest = true;
    clearVoiceConsentError();
    try {
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        throw new Error('Microphone access is not supported in this browser.');
      }
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      try { stream.getTracks().forEach((track) => track.stop()); } catch {}
      voicePrefState = { mode: 'voice', granted: true };
      persistVoicePreference();
      hideVoiceConsent();
      sendClientEvent('voice_consent', { granted: true });
      updateVoicePreferenceUI();
    } catch (err) {
      console.warn('[Voice] consent denied', err);
      setVoiceConsentError('We could not enable the microphone. Please check your browser permissions.');
      sendClientEvent('voice_consent', { granted: false, error: err && err.name ? err.name : 'unknown' });
    } finally {
      pendingConsentRequest = false;
    }
  }

  function handleVoiceDecline(){
    voicePrefState = { mode: 'text', granted: false };
    persistVoicePreference();
    sendClientEvent('voice_consent', { granted: false, reason: 'user_declined' });
    if (!textChatVisible) {
      textChatVisible = true;
      persistTextChatState();
      syncTextChatVisibility();
    }
    updateVoicePreferenceUI();
  }

  function canRecordVoice(){
    if (!currentPersona) return false;
    return voicePrefState.mode === 'voice' && voicePrefState.granted && personaSupportsVoice(currentPersona);
  }

  function clearAutoRecordingTimer(){
    if (autoResumeTimer){
      clearTimeout(autoResumeTimer);
      autoResumeTimer = null;
    }
  }

  function maybeStartRecording(opts = {}){
    if (!autoListen || !canRecordVoice() || researchLock) return;
    if (recording || isSpeaking) return;
    if (!ws || ws.readyState !== WebSocket.OPEN) return;
    if (progressEl && !progressEl.classList.contains('hidden')) return;
    if (pendingConsentRequest) return;
    const delay = Math.max(0, Number.isFinite(opts.delay) ? Number(opts.delay) : 180);
    clearAutoRecordingTimer();
    autoResumeTimer = setTimeout(() => {
      if (!autoListen || !canRecordVoice() || recording || isSpeaking || researchLock) return;
      startRecording();
    }, delay);
  }

  function selectPersonaByName(name){
    if (!personaControls) return null;
    const key = String(name || '').trim().toLowerCase();
    let btn = personaControls.querySelector(`[data-persona="${key}"]`);
    if (!btn) {
      btn = personaControls.querySelector('.persona-btn');
    }
    return btn;
  }

  function resolveDefaultPersona(){
    const stored = readPref(personaPrefKey());
    if (stored) return stored.toLowerCase();
    if (currentPersona) return currentPersona;
    const bot = getActiveBot();
    if (bot && Array.isArray(bot.personas) && bot.personas.length) {
      return (bot.personas[0].slug || bot.personas[0].name || defaultPersona || 'altman').toLowerCase();
    }
    const fallback = personaControls && personaControls.querySelector('.persona-btn');
    if (fallback && fallback.dataset.persona) return fallback.dataset.persona.toLowerCase();
    return defaultPersona || 'altman';
  }

  function sendClientEvent(name, payload){
    if (!ws || ws.readyState !== WebSocket.OPEN) return;
    const event = {
      type: 'client_event',
      event: name,
      payload: payload || {},
    };
    try {
      ws.send(JSON.stringify(event));
    } catch (err) {
      console.warn('[WS] client_event send failed', err);
    }
  }

  function requestInterrupt(origin){
    if (userInterrupted) return;
    manualInterruptRequested = true;
    userInterrupted = true;
    stopAudioPlayback();
    setSpeaking(false);
    setStatus('ready');
    if (ws && ws.readyState === WebSocket.OPEN) {
      try { ws.send(JSON.stringify({ type: 'interrupt', reason: origin || 'user' })); }
      catch (err) { console.warn('[WS] interrupt send failed', err); }
    }
    sendClientEvent('interrupt', { origin: origin || 'user' });
    clearAutoRecordingTimer();
    if (autoListen) {
      maybeStartRecording({ delay: 240 });
    }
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

  function shouldShowLiveText(text){
    const content = typeof text === 'string' ? text : '';
    if (!content.trim()) return false;
    const personaKey = (currentPersona || '').toLowerCase();
    if (personaKey === 'sun') return true;
    if (voicePrefState.mode === 'text') return true;
    return !!textChatVisible;
  }

  function updateLiveTextView(text){
    if (!liveTextEl) return;
    const content = typeof text === 'string' ? text : '';
    const hasContent = content.trim().length > 0;
    const shouldRender = hasContent && shouldShowLiveText(content);
    liveTextEl.textContent = content;
    liveTextEl.classList.toggle('hidden', !shouldRender);
    liveTextEl.setAttribute('aria-hidden', shouldRender ? 'false' : 'true');
    if (liveTextMode) {
      liveTextEl.dataset.mode = liveTextMode;
    } else if (liveTextEl.dataset) {
      delete liveTextEl.dataset.mode;
    }
    const slot = liveTextSlot || (liveTextEl.parentElement || null);
    if (slot) {
      slot.classList.toggle('has-content', !!shouldRender);
    }
  }

  function setLiveText(text, mode){
    if (mode && mode !== liveTextMode) {
      liveTextBuffer = '';
      liveTextMode = mode;
    } else if (mode) {
      liveTextMode = mode;
    }
    liveTextBuffer = typeof text === 'string' ? text : '';
    updateLiveTextView(liveTextBuffer);
  }

  function appendLiveText(delta, mode){
    const nextMode = mode || liveTextMode || 'status';
    if (nextMode !== liveTextMode) {
      liveTextBuffer = '';
      liveTextMode = nextMode;
    }
    liveTextBuffer = (liveTextBuffer || '') + (typeof delta === 'string' ? delta : '');
    updateLiveTextView(liveTextBuffer);
  }

  function clearLiveText(mode){
    if (mode && liveTextMode !== mode) return;
    liveTextMode = null;
    liveTextBuffer = '';
    updateLiveTextView('');
  }

  // UI State Helpers
  function setStatus(state, labelOverride){
    if (!statusBadge) return;
    statusBadge.classList.remove('ready','listening','processing','playing','error','research');
    switch (state) {
      case 'ready':
        statusBadge.textContent = 'Ready';
        statusBadge.classList.add('ready');
        break;
      case 'listening':
        statusBadge.textContent = 'Listening…';
        statusBadge.classList.add('listening');
        break;
      case 'processing':
        statusBadge.textContent = labelOverride || 'Processing…';
        statusBadge.classList.add('processing');
        break;
      case 'playing':
        statusBadge.textContent = 'Speaking…';
        statusBadge.classList.add('playing');
        break;
      case 'research':
        statusBadge.textContent = labelOverride || 'Researching…';
        statusBadge.classList.add('research');
        break;
      case 'error':
        statusBadge.textContent = 'Error';
        statusBadge.classList.add('error');
        break;
      case 'offline':
      default:
        statusBadge.textContent = 'Offline';
        break;
    }
  }
  function setLoading(on, opts = {}){
    if (!progressEl) return;
    progressEl.classList.toggle('hidden', !on);
    if (on) {
      if (researchActive) {
        setStatus('research');
      } else {
        setStatus('processing');
      }
    } else if (!opts.skipStatus && !recording && !isSpeaking) {
      if (researchActive) {
        setStatus('research');
      } else {
        setStatus(currentPersona ? 'ready' : 'offline');
      }
    }
  }

  function personaForVisualizer(){
    const persona = currentPersona || pendingPersona || '';
    const normalized = String(persona || '').trim().toLowerCase();
    return normalized && personaSupportsVoice(normalized) ? normalized : null;
  }

  function updateVisualizerState(){
    try { ensureSunVisualizers(); } catch {}
    const persona = personaForVisualizer();
    const interactionActive = !interactionScreen || interactionScreen.classList.contains('active-view');
    const hasPersona = !!persona && interactionActive;
    const normalizedCurrent = String(currentPersona || '').trim().toLowerCase();
    const confirmedPersona = !!normalizedCurrent && persona === normalizedCurrent;
    const listening = confirmedPersona && recording && !isSpeaking;
    const idle = hasPersona && !isSpeaking && !recording;

    if (speakingSunViz && typeof speakingSunViz.setVisible === 'function') {
      speakingSunViz.setVisible(hasPersona);
      if (hasPersona && !isSpeaking && typeof speakingSunViz.setLevel === 'function') {
        const level = listening ? 0.32 : 0.14;
        try { speakingSunViz.setLevel(level); } catch { /* ignore */ }
      }
    } else if (speakingSunEl) {
      speakingSunEl.classList.toggle('hidden', !hasPersona);
      if (hasPersona && !isSpeaking) {
        const level = listening ? 0.32 : 0.14;
        speakingSunEl.style.setProperty('--speak', level.toFixed(3));
      } else if (!hasPersona) {
        speakingSunEl.style.setProperty('--speak', '0');
      }
    }
    if (speakingSunEl) {
      speakingSunEl.classList.toggle('is-speaking', !!hasPersona && !!isSpeaking);
      speakingSunEl.classList.toggle('is-listening', !!listening);
      speakingSunEl.classList.toggle('is-idle', !!idle);
      speakingSunEl.classList.toggle('thinking', !!hasPersona && !isSpeaking && !recording);
    }
    if (visualizerSlot) {
      visualizerSlot.classList.toggle('is-active', !!hasPersona);
    }
  }

  function setSpeaking(on){
    isSpeaking = !!on;
    try {
      ensureSunVisualizers();
      const showGreetingViz = isSpeaking && (!currentPersona || pendingGreetingAudio);
      if (greetingSunViz && typeof greetingSunViz.setVisible === 'function') {
        greetingSunViz.setVisible(showGreetingViz);
      } else if (greetingSunEl) {
        greetingSunEl.classList.toggle('hidden', !showGreetingViz);
        if (!showGreetingViz) greetingSunEl.style.setProperty('--speak', '0');
      }
      if (!isSpeaking && sunVizDriver && typeof sunVizDriver.setLevel === 'function') {
        sunVizDriver.setLevel(0);
      }
    } catch {}
    updateVisualizerState();
    if (askBtn) {
      askBtn.classList.toggle('is-speaking', !!on);
    }
    if (on) {
      setStatus('playing');
    } else if (!recording) {
      const isLoading = progressEl && !progressEl.classList.contains('hidden');
      if (!isLoading) setStatus(currentPersona ? 'ready' : 'offline');
      if (autoListen) maybeStartRecording({ delay: 260 });
    }
  }

  // Landing helpers
  function initOverlayControls(){
    if (!voiceOverlay) return;
    if (openOverlayButtons && openOverlayButtons.length){
      openOverlayButtons.forEach((btn) => {
        btn.addEventListener('click', (evt) => {
          evt.preventDefault();
          lastOverlayTrigger = evt.currentTarget;
          const targetBot = btn.dataset.bot || 'thevoice';
          openOverlayForBot(targetBot);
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
    if (!lastOverlayTrigger || lastOverlayTrigger === document.body) {
      lastOverlayTrigger = document.activeElement;
    }
    resetOverlayState({ defaultView: 'interaction' });
    voiceOverlay.classList.add('active');
    voiceOverlay.setAttribute('aria-hidden', 'false');
    document.body.classList.add('overlay-open');
    sendVisitHeartbeat('overlay_open', true);
    openDialogWS();
    if (focusTrapCleanup) { focusTrapCleanup(); }
    const initialFocus = backToPersonaBtn || askBtn || voiceConsentAllowBtn || overlayCloseBtn;
    focusTrapCleanup = activateFocusTrap(voiceOverlayPanel || voiceOverlay, initialFocus || overlayCloseBtn);
    if (initialFocus && typeof initialFocus.focus === 'function') {
      try { initialFocus.focus({ preventScroll: true }); } catch {}
    }
    launchLiveMode();
  }

  function closeOverlay(){
    if (!voiceOverlay) return;
    sendVisitHeartbeat('overlay_close', true);
    voiceOverlay.classList.remove('active');
    voiceOverlay.setAttribute('aria-hidden', 'true');
    document.body.classList.remove('overlay-open');
    if (focusTrapCleanup) {
      focusTrapCleanup();
      focusTrapCleanup = null;
    }
    resetOverlayState();
    if (lastOverlayTrigger && typeof lastOverlayTrigger.focus === 'function') {
      try { lastOverlayTrigger.focus({ preventScroll: true }); } catch {}
    }
    lastOverlayTrigger = null;
  }

  function activateFocusTrap(container, initialFocusEl){
    if (!container) return () => {};
    const selectors = [
      'a[href]',
      'button:not([disabled])',
      'textarea:not([disabled])',
      'input:not([disabled])',
      'select:not([disabled])',
      '[tabindex]:not([tabindex="-1"])'
    ].join(',');
    const focusables = $all(selectors, container).filter((el) => {
      const style = window.getComputedStyle(el);
      return style.visibility !== 'hidden' && style.display !== 'none';
    });
    if (!focusables.length) return () => {};
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    let targetFocus = initialFocusEl && container.contains(initialFocusEl) ? initialFocusEl : first;
    const handleKeyDown = (evt) => {
      if (evt.key !== 'Tab') return;
      if (evt.shiftKey && document.activeElement === first) {
        evt.preventDefault();
        last.focus();
      } else if (!evt.shiftKey && document.activeElement === last) {
        evt.preventDefault();
        first.focus();
      }
    };
    container.addEventListener('keydown', handleKeyDown);
    try { targetFocus.focus({ preventScroll: true }); } catch {}
    return () => container.removeEventListener('keydown', handleKeyDown);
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

  function initPrivacyBanner(){
    if (!privacyBannerEl) return;
    if (hasDismissedPrivacyBanner()) {
      privacyBannerEl.classList.add('is-hidden');
      return;
    }
    if (privacyCloseBtn) {
      privacyCloseBtn.addEventListener('click', dismissPrivacyBanner);
    }
  }

  function dismissPrivacyBanner(){
    if (!privacyBannerEl) return;
    privacyBannerEl.classList.add('is-hidden');
    try {
      window.localStorage.setItem(PRIVACY_BANNER_KEY, 'true');
    } catch (err) {
      console.warn('[UI] Unable to persist privacy banner state', err);
    }
  }

  function hasDismissedPrivacyBanner(){
    try {
      return window.localStorage.getItem(PRIVACY_BANNER_KEY) === 'true';
    } catch (err) {
      return false;
    }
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
