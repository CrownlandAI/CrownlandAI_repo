(function (global) {
  'use strict';

  const AudioCtx = global.AudioContext || global.webkitAudioContext || null;

  function clampLevel(value) {
    if (typeof value !== 'number') {
      value = parseFloat(value);
      if (Number.isNaN(value)) value = 0;
    }
    if (value < 0) return 0;
    if (value > 1) return 1;
    return value;
  }

  class SunVisualizer {
    constructor(root, opts = {}) {
      if (!root) throw new Error('SunVisualizer requires a root element.');
      this.root = root;
      this.hiddenClass = opts.hiddenClass || 'hidden';
      this.currentLevel = 0;
      this.visible = !root.classList.contains(this.hiddenClass);
      if (opts.initiallyHidden === true) {
        this.visible = false;
        this.root.classList.add(this.hiddenClass);
      } else if (opts.initiallyHidden === false) {
        this.visible = true;
        this.root.classList.remove(this.hiddenClass);
      }
      this.setLevel(0);
    }

    setLevel(level) {
      if (!this.root) return;
      const clamped = clampLevel(level);
      this.currentLevel = clamped;
      this.root.style.setProperty('--speak', clamped.toFixed(3));
    }

    setVisible(visible) {
      if (!this.root) return;
      const show = !!visible;
      this.visible = show;
      this.root.classList.toggle(this.hiddenClass, !show);
      if (!show) this.setLevel(0);
    }

    reset() {
      this.setLevel(0);
    }

    destroy() {
      this.reset();
      this.root = null;
    }
  }

  class SunVisualizerAudioDriver {
    constructor(options = {}) {
      this.visualizers = new Set(
        Array.isArray(options.visualizers) ? options.visualizers.filter(Boolean) : []
      );
      this.AudioContextClass = options.audioContextClass || AudioCtx;
      this.audioCtx = null;
      this.analyser = null;
      this.analyserBuffer = null;
      this.mediaElSource = null;
      this.rafId = null;
      this.audioEl = null;
      this._tick = this._tick.bind(this);
    }

    addVisualizer(viz) {
      if (viz) this.visualizers.add(viz);
    }

    removeVisualizer(viz) {
      if (viz && this.visualizers.has(viz)) this.visualizers.delete(viz);
    }

    async start(audioEl) {
      if (!audioEl || !this.AudioContextClass || this.visualizers.size === 0) return;
      this.stop(); // reset previous connections before starting anew
      try {
        if (!this.audioCtx) {
          this.audioCtx = new this.AudioContextClass();
        }
        if (typeof this.audioCtx.resume === 'function') {
          try { await this.audioCtx.resume(); } catch { /* ignore */ }
        }
        this.audioEl = audioEl;
        this.mediaElSource = this.audioCtx.createMediaElementSource(audioEl);
        this.analyser = this.audioCtx.createAnalyser();
        this.analyser.fftSize = 1024;
        this.analyser.smoothingTimeConstant = 0.7;
        this.mediaElSource.connect(this.analyser);
        this.analyser.connect(this.audioCtx.destination);
        this.analyserBuffer = new Uint8Array(this.analyser.fftSize);
        this._tick();
      } catch (err) {
        this.stop();
        throw err;
      }
    }

    stop() {
      if (this.rafId) {
        global.cancelAnimationFrame(this.rafId);
        this.rafId = null;
      }
      if (this.mediaElSource) {
        try { this.mediaElSource.disconnect(); } catch { /* ignore */ }
        this.mediaElSource = null;
      }
      if (this.analyser) {
        try { this.analyser.disconnect(); } catch { /* ignore */ }
        this.analyser = null;
      }
      this.analyserBuffer = null;
      this.audioEl = null;
      this.setLevel(0);
    }

    setLevel(level) {
      const clamped = clampLevel(level);
      this.visualizers.forEach(viz => {
        try { viz.setLevel(clamped); } catch { /* ignore */ }
      });
    }

    _tick() {
      if (!this.analyser || !this.analyserBuffer) return;
      try {
        this.analyser.getByteTimeDomainData(this.analyserBuffer);
        let sum = 0;
        for (let i = 0; i < this.analyserBuffer.length; i++) {
          const v = (this.analyserBuffer[i] - 128) / 128;
          sum += v * v;
        }
        const rms = Math.sqrt(sum / this.analyserBuffer.length);
        let level = Math.max(0, (rms - 0.015) / 0.20);
        if (level > 1) level = 1;
        this.setLevel(level);
      } catch (err) {
        console.warn('[SunVisualizer] tick failed', err);
      } finally {
        this.rafId = global.requestAnimationFrame(this._tick);
      }
    }
  }

  global.CrownlandSun = {
    SunVisualizer,
    SunVisualizerAudioDriver,
  };
})(typeof window !== 'undefined' ? window : this);
