import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { useMotionValue } from 'motion/react';

/* Non-verbal cues such as [sighs] are performed by the voice engine but hidden on screen. */
export const clean = s => String(s ?? '').replace(/\[(?:[a-z][a-z \-]{1,24})\]\s*/gi, '').trim();

let settings = {};
export const setVoiceSettings = s => { settings = s || {}; };

const subs = new Set();
const state = { speaking: null }; // text currently being spoken
const notify = () => subs.forEach(f => f());

export const Voice = {
  voices: [], queue: [], cache: new Map(), audio: null, playing: false, gen: 0, warned: false, fast: false, onDone: null,
  onError: null,
  // Set on the phone: the system voice (Android's WebView has no speechSynthesis).
  nativeSay: null, nativeStop: null,
  // False when the speech recogniser needs the microphone to itself (phones).
  recordWhileDictating: true,
  // Set on Android: the built-in offline recogniser records the turn itself and reports its level.
  takeNativeClip: null, nativeLevel: null, currentRecognition: null, offlineRecognition: false,
  load() {
    if (!('speechSynthesis' in window)) return;
    const pick = () => { this.voices = speechSynthesis.getVoices().filter(v => v.lang.startsWith('en')); };
    pick();
    speechSynthesis.onvoiceschanged = pick;
  },
  get engine() { return settings.tts_ready ? settings.tts_provider : 'browser'; },
  speak(text, opts = {}, onDone) { this.stop(); this.onDone = onDone || null; this.enqueue(text, opts); },
  enqueue(text, opts = {}) {
    if (!String(text || '').trim()) return;
    this.queue.push({ text, url: this.engine === 'browser' ? null : this.fetchAudio(text, opts) });
    if (!this.playing) this.next();
  },
  fetchAudio(text, opts) {
    const key = [opts.conv || 0, this.engine, settings.tts_model, settings.rate, text].join('|');
    if (!this.cache.has(key)) {
      this.cache.set(key, fetch('/api/tts', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text, conversation_id: opts.conv || null }),
      }).then(async r => {
        if (!r.ok) { const d = await r.json().catch(() => ({})); throw new Error(d.error || '语音生成失败'); }
        return URL.createObjectURL(await r.blob());
      }).catch(err => {
        this.cache.delete(key);
        if (!this.warned) {
          this.warned = true;
          this.onError && this.onError(err.message + ' 已临时改用浏览器朗读。');
          setTimeout(() => { this.warned = false; }, 30000);
        }
        return null;
      }));
      if (this.cache.size > 80) {
        const [oldKey, oldValue] = this.cache.entries().next().value || [];
        if (oldKey) {
          this.cache.delete(oldKey);
          oldValue?.then?.(url => url && URL.revokeObjectURL(url)).catch(() => {});
        }
      }
    }
    return this.cache.get(key);
  },
  async next() {
    const item = this.queue.shift();
    if (!item) {
      this.playing = false; state.speaking = null; notify();
      const cb = this.onDone; this.onDone = null; cb && cb();
      return;
    }
    this.playing = true; state.speaking = item.text; notify();
    const gen = this.gen;
    const url = item.url ? await item.url : null;
    if (gen !== this.gen) return;
    const done = () => { if (gen === this.gen) this.next(); };
    if (url) {
      const a = this.audio = new Audio(url);
      const boost = this.fast ? 1.1 : 1;
      const noSpeed = this.engine === 'deepseek' || (this.engine === 'elevenlabs' && /v3|v4/.test(settings.tts_model || ''));
      a.playbackRate = (noSpeed ? Number(settings.rate) || 1 : 1) * boost;
      a.preservesPitch = true;
      attachMeter(a);
      a.onended = a.onerror = done;
      a.play().catch(done);
    } else {
      this.browserSay(clean(item.text), done);
    }
  },
  browserSay(text, done) {
    if (this.nativeSay && text) {
      const gen = this.gen;
      this.nativeSay(text, (Number(settings.rate) || 1) * (this.fast ? 1.1 : 1))
        .catch(() => {})
        .then(() => { if (gen === this.gen) done(); });
      return;
    }
    if (!('speechSynthesis' in window) || !text) return done();
    const u = new SpeechSynthesisUtterance(text);
    u.lang = 'en-US';
    u.rate = (Number(settings.rate) || 1) * (this.fast ? 1.1 : 1);
    const v = this.voices.find(x => x.name === settings.voice)
      || this.voices.find(x => /Premium|Enhanced|Siri/.test(x.name) && x.lang === 'en-US')
      || this.voices.find(x => /Samantha|Ava|Allison|Google US English/.test(x.name))
      || this.voices.find(x => x.lang === 'en-US');
    if (v) u.voice = v;
    u.onend = u.onerror = done;
    speechSynthesis.speak(u);
  },
  stop() {
    this.gen++; this.queue = []; this.playing = false; this.onDone = null;
    if (this.audio) { this.audio.pause(); this.audio = null; }
    if ('speechSynthesis' in window) speechSynthesis.cancel();
    if (this.nativeStop) this.nativeStop();
    if (state.speaking) { state.speaking = null; notify(); }
  },
  Rec: typeof window !== 'undefined' ? (window.SpeechRecognition || window.webkitSpeechRecognition) : null,
};

export function useSpeaking() {
  return useSyncExternalStore(cb => { subs.add(cb); return () => subs.delete(cb); }, () => state.speaking);
}

/* Splits streamed text into speakable sentences as they complete. */
export function sentenceFeeder(opts) {
  let spoken = 0;
  return {
    feed(text, final) {
      const rest = text.slice(spoken);
      let cut = 0;
      if (final) cut = rest.length;
      else {
        const re = /[.!?…]+["')\]]*\s+/g;
        let m;
        while ((m = re.exec(rest))) { if (m.index + m[0].length >= 24) cut = m.index + m[0].length; }
      }
      if (cut > 0) {
        const piece = rest.slice(0, cut).trim();
        spoken += cut;
        if (piece) Voice.enqueue(piece, opts);
      }
    },
  };
}

const DICTATION_ERRORS = {
  'not-allowed': '需要允许使用麦克风',
  'audio-capture': '没有找到可用的麦克风',
  network: '语音识别连不上服务。请检查网络，或到“设置 → 语音”改用第三方识别服务；也可以先点键盘输入。',
  'no-speech': '没有听清，再说一次，或点键盘输入。',
  'service-not-allowed': '这台设备没有可用的语音识别服务。请到“设置 → 语音”配置识别服务，或先用键盘输入。',
  'language-not-supported': '这台设备缺少英文语音识别。请到“设置 → 语音”配置识别服务，或先用键盘输入。',
  'recognizer-failed': '系统语音识别没有返回结果。请再说一次；如果反复出现，到“设置 → 语音”配置识别服务，或先用键盘输入。',
  'recognizer-busy': '语音识别正在被占用，稍等几秒再试，或先用键盘输入。',
};

/* Dictation into a text value. Returns { supported, listening, interim, toggle, stop }. */
export function useDictation(onText) {
  const recRef = useRef(null);
  const [listening, setListening] = useState(false);
  const [starting, setStarting] = useState(false);
  const [interim, setInterim] = useState('');
  const cb = useRef(onText);
  cb.current = onText;
  const stop = useCallback(({ discard = false } = {}) => {
    const rec = recRef.current;
    if (!rec) return;
    if (discard && typeof rec.abort === 'function') rec.abort();
    else rec.stop();
  }, []);
  const toggle = useCallback((base = '') => {
    if (!Voice.Rec) return;
    if (recRef.current) { recRef.current.stop(); return; }
    Voice.stop();
    const rec = new Voice.Rec();
    rec.lang = 'en-US'; rec.continuous = true; rec.interimResults = true;
    const prefix = base ? base.replace(/\s*$/, ' ') : '';
    rec.onstart = () => setStarting(false);
    rec.onresult = e => {
      let fin = '', tmp = '';
      for (const r of e.results) (r.isFinal ? (fin += r[0].transcript) : (tmp += r[0].transcript));
      setInterim(tmp);
      cb.current((prefix + fin + tmp).replace(/\s+/g, ' ').trimStart());
    };
    rec.onerror = e => {
      setStarting(false);
      const message = DICTATION_ERRORS[e.error];
      if (message) cb.current(null, message, e.error);
    };
    rec.onend = () => { recRef.current = null; setStarting(false); setListening(false); setInterim(''); };
    recRef.current = rec;
    setStarting(true);
    try {
      rec.start();
      setListening(true);
    } catch {
      recRef.current = null;
      setStarting(false);
      setListening(false);
      cb.current(null, '无法开始语音识别，请检查麦克风权限。', 'recognizer-failed');
    }
  }, []);
  useEffect(() => () => recRef.current && recRef.current.abort(), []);
  return { supported: !!Voice.Rec, listening, starting, interim, toggle, stop };
}

/* Records the same voice turn that dictation transcribes.  The clip is kept
   local to this device/account and is uploaded only after the turn completes. */
export function useVoiceRecorder() {
  const recorderRef = useRef(null);
  const streamRef = useRef(null);
  const promiseRef = useRef(null);
  const resolveRef = useRef(null);
  const wantedRef = useRef(false);
  const startingRef = useRef(false);
  const [starting, setStarting] = useState(false);
  const [recording, setRecording] = useState(false);
  const [error, setError] = useState('');
  const supported = typeof window !== 'undefined'
    && !!navigator.mediaDevices?.getUserMedia
    && typeof window.MediaRecorder !== 'undefined';

  const stop = useCallback(() => {
    const active = !!recorderRef.current || startingRef.current;
    const clip = promiseRef.current;
    wantedRef.current = false;
    const recorder = recorderRef.current;
    if (recorder && recorder.state !== 'inactive') {
      try { recorder.stop(); } catch { /* already stopping */ }
    }
    return active ? clip : null;
  }, []);

  const start = useCallback(async () => {
    if (!supported || recorderRef.current || startingRef.current) return null;
    wantedRef.current = true;
    startingRef.current = true;
    setStarting(true);
    promiseRef.current = null; // never hand out the previous turn's clip
    setError('');
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      startingRef.current = false;
      setStarting(false);
      if (!wantedRef.current) {
        resolveRef.current?.(null);
        resolveRef.current = null;
        promiseRef.current = null;
        stream.getTracks().forEach(track => track.stop());
        return null;
      }
      streamRef.current = stream;
      const candidates = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4'];
      const mimeType = candidates.find(type => window.MediaRecorder.isTypeSupported?.(type)) || '';
      const recorder = new window.MediaRecorder(stream, mimeType ? { mimeType } : undefined);
      recorderRef.current = recorder;
      const chunks = [];
      const startedAt = performance.now();
      let pauses = 0;
      let raf = 0;
      let audioContext = null;
      let resolveClip;
      promiseRef.current = new Promise(resolve => { resolveClip = resolve; resolveRef.current = resolve; });

      const cleanup = () => {
        cancelAnimationFrame(raf);
        if (audioContext) audioContext.close().catch(() => {});
        stream.getTracks().forEach(track => track.stop());
      };

      try {
        const AC = window.AudioContext || window.webkitAudioContext;
        if (AC) {
          audioContext = new AC();
          audioContext.resume?.().catch(() => {});
          const analyser = audioContext.createAnalyser();
          analyser.fftSize = 512;
          audioContext.createMediaStreamSource(stream).connect(analyser);
          const samples = new Uint8Array(analyser.fftSize);
          let voiced = false;
          let quietSince = 0;
          let counted = false;
          const tick = () => {
            analyser.getByteTimeDomainData(samples);
            let energy = 0;
            for (const value of samples) {
              const sample = (value - 128) / 128;
              energy += sample * sample;
            }
            const rms = Math.sqrt(energy / samples.length);
            if (rms > 0.03) {
              voiced = true;
              quietSince = 0;
              counted = false;
            } else if (voiced) {
              if (!quietSince) quietSince = performance.now();
              else if (!counted && performance.now() - quietSince > 650) {
                pauses += 1;
                counted = true;
              }
            }
            raf = requestAnimationFrame(tick);
          };
          tick();
        }
      } catch { /* metering is optional; recording still works */ }

      recorder.ondataavailable = event => {
        if (event.data?.size) chunks.push(event.data);
      };
      recorder.onstop = () => {
        const type = recorder.mimeType || mimeType || 'audio/webm';
        const blob = new Blob(chunks, { type });
        const duration_ms = Math.max(300, Math.round(performance.now() - startedAt));
        cleanup();
        recorderRef.current = null;
        streamRef.current = null;
        setRecording(false);
        const clip = {
          blob,
          mime: type.split(';', 1)[0],
          duration_ms,
          pauses,
        };
        resolveClip(clip);
        resolveRef.current = null;
        promiseRef.current = null;
      };
      recorder.start(250);
      setRecording(true);
      return promiseRef.current;
    } catch (err) {
      startingRef.current = false;
      setStarting(false);
      setError(err?.name === 'NotAllowedError' ? '需要允许使用麦克风' : '录音暂时不可用');
      streamRef.current?.getTracks().forEach(track => track.stop());
      streamRef.current = null;
      recorderRef.current = null;
      setRecording(false);
      resolveRef.current?.(null);
      resolveRef.current = null;
      promiseRef.current = null;
      return null;
    }
  }, [supported]);

  useEffect(() => () => {
    wantedRef.current = false;
    const recorder = recorderRef.current;
    if (recorder && recorder.state !== 'inactive') recorder.stop();
  }, []);

  return { start, stop, starting, recording, error, supported };
}

export function blobToBase64(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || '').split(',', 2)[1] || '');
    reader.onerror = () => reject(reader.error || new Error('读取录音失败'));
    reader.readAsDataURL(blob);
  });
}

/* Optional lightweight VAD: while the partner is speaking, a sustained local
   voice turns into a barge-in callback.  It uses browser echo cancellation and
   never sends microphone audio anywhere by itself. */
export function useBargeIn(active, onBarge, { threshold = 0.08, holdMs = 320, warmupMs = 450 } = {}) {
  const callback = useRef(onBarge);
  callback.current = onBarge;
  useEffect(() => {
    if (!active || !navigator.mediaDevices?.getUserMedia) return undefined;
    let startedAt = 0;
    let stream = null;
    let context = null;
    let raf = 0;
    let stopped = false;
    let started = 0;
    let triggered = false;
    const cleanup = () => {
      stopped = true;
      cancelAnimationFrame(raf);
      if (stream) stream.getTracks().forEach(track => track.stop());
      stream = null;
      if (context) context.close().catch(() => {});
      context = null;
    };
    navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    }).then(s => {
      if (stopped) { s.getTracks().forEach(track => track.stop()); return; }
      stream = s;
      startedAt = performance.now();
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return cleanup();
      context = new AC();
      context.resume?.().catch(() => {});
      const analyser = context.createAnalyser();
      analyser.fftSize = 512;
      context.createMediaStreamSource(s).connect(analyser);
      const samples = new Uint8Array(analyser.fftSize);
      const tick = () => {
        if (stopped) return;
        if (performance.now() - startedAt < warmupMs) {
          raf = requestAnimationFrame(tick);
          return;
        }
        analyser.getByteTimeDomainData(samples);
        let energy = 0;
        for (const value of samples) {
          const sample = (value - 128) / 128;
          energy += sample * sample;
        }
        const rms = Math.sqrt(energy / samples.length);
        if (rms > threshold) {
          if (!started) started = performance.now();
          if (!triggered && performance.now() - started > holdMs) {
            triggered = true;
            cleanup();
            callback.current?.();
            return;
          }
        } else {
          started = 0;
        }
        raf = requestAnimationFrame(tick);
      };
      tick();
    }).catch(() => {});
    return cleanup;
  }, [active, threshold, holdMs, warmupMs]);
}

const words = s => clean(s).toLowerCase().replace(/[’]/g, "'").match(/[a-z0-9']+/g) || [];

/* Word-level comparison of a target sentence and what was heard. */
export function shadowScore(target, said) {
  const t = words(target), x = words(said);
  const dp = Array.from({ length: t.length + 1 }, () => new Array(x.length + 1).fill(0));
  for (let i = t.length - 1; i >= 0; i--) for (let j = x.length - 1; j >= 0; j--)
    dp[i][j] = t[i] === x[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
  const hit = new Set();
  for (let i = 0, j = 0; i < t.length && j < x.length;) {
    if (t[i] === x[j]) { hit.add(i); i++; j++; } else if (dp[i + 1][j] >= dp[i][j + 1]) i++; else j++;
  }
  const raw = clean(target).match(/[\w'’]+|[^\w\s]+|\s+/g) || [];
  let k = 0;
  const tokens = raw.map(tok => (/[\w'’]/.test(tok) ? { text: tok, hit: hit.has(k++) } : { text: tok }));
  return { pct: t.length ? Math.round((hit.size / t.length) * 100) : 0, tokens };
}


/* ---------- level meters for the waveform UI */

let ctx = null, analyser = null, bins = null;
function audioCtx() {
  if (ctx) return ctx;
  const AC = window.AudioContext || window.webkitAudioContext;
  if (!AC) return null;
  ctx = new AC();
  analyser = ctx.createAnalyser();
  analyser.fftSize = 128;
  analyser.smoothingTimeConstant = 0.72;
  analyser.connect(ctx.destination);
  bins = new Uint8Array(analyser.frequencyBinCount);
  return ctx;
}
/* Call from a user gesture so later playback can be metered. */
export function unlockAudio() { const c = audioCtx(); if (c && c.state === 'suspended') c.resume().catch(() => {}); }

/* Routes an <audio> element through the analyser, but only when the context is running;
   otherwise the element plays directly and the meter falls back to a synthetic wave. */
function attachMeter(a) {
  const c = audioCtx();
  if (!c || c.state !== 'running') return;
  try { c.createMediaElementSource(a).connect(analyser); a._metered = true; } catch { /* already attached */ }
}

/* Fills `out` (0..1 values) with the current spectrum of what the partner is saying. */
export function speechLevels(out, t = performance.now()) {
  const n = out.length;
  if (!state.speaking) { out.fill(0); return out; }
  if (Voice.audio && Voice.audio._metered && analyser) {
    analyser.getByteFrequencyData(bins);
    const usable = Math.floor(bins.length * 0.7);
    for (let i = 0; i < n; i++) out[i] = bins[Math.floor((i / n) * usable)] / 255;
    return out;
  }
  // Browser speech (or un-metered audio): a lively synthetic voice envelope.
  const s = t / 1000;
  const env = 0.55 + 0.45 * Math.sin(s * 5.3) * Math.sin(s * 2.1 + 1);
  for (let i = 0; i < n; i++) {
    const v = 0.5 + 0.5 * Math.sin(s * 9 + i * 0.9) * Math.cos(s * 4.7 - i * 0.37);
    out[i] = Math.max(0.05, env * v * (1 - Math.abs(i - n / 2) / n));
  }
  return out;
}

/* Microphone loudness (0..1) as a motion value while `active`; stays 0 if the mic can't be metered. */
export function useMicLevel(active) {
  const level = useMotionValue(0);
  useEffect(() => {
    level.set(0);
    if (!active) return;
    if (Voice.nativeLevel) {
      // The offline recogniser owns the microphone; it reports the level itself.
      let smooth = 0;
      const off = Voice.nativeLevel(v => { smooth = smooth * 0.6 + v * 0.4; level.set(smooth); });
      return () => { off(); level.set(0); };
    }
    if (!navigator.mediaDevices?.getUserMedia) return;
    let stream, raf, live = true, mctx;
    navigator.mediaDevices.getUserMedia({ audio: true }).then(s => {
      if (!live) { s.getTracks().forEach(t => t.stop()); return; }
      stream = s;
      const AC = window.AudioContext || window.webkitAudioContext;
      mctx = new AC();
      const an = mctx.createAnalyser();
      an.fftSize = 256;
      mctx.createMediaStreamSource(s).connect(an);
      const buf = new Uint8Array(an.fftSize);
      let smooth = 0;
      const tick = () => {
        an.getByteTimeDomainData(buf);
        let sum = 0;
        for (const b of buf) sum += ((b - 128) / 128) ** 2;
        const rms = Math.min(1, Math.sqrt(sum / buf.length) * 4);
        smooth = smooth * 0.8 + rms * 0.2;
        level.set(smooth);
        raf = requestAnimationFrame(tick);
      };
      tick();
    }).catch(() => {});
    return () => {
      live = false;
      cancelAnimationFrame(raf);
      stream && stream.getTracks().forEach(t => t.stop());
      mctx && mctx.close().catch(() => {});
      level.set(0);
    };
  }, [active]); // eslint-disable-line react-hooks/exhaustive-deps
  return level;
}


/* Same contract as useDictation, but the words come from the speech-recognition
   service set in Settings (POST /api/asr) instead of the browser: the turn is
   recorded with `recorder` (useVoiceRecorder) and transcribed when it stops.
   Works wherever the service is reachable and keeps the learner's own words. */
export function useServerDictation(recorder, onText, api) {
  const [listening, setListening] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [interim, setInterim] = useState('');
  const baseRef = useRef('');
  const activeRef = useRef(false);
  const runRef = useRef(0);
  const abortRef = useRef(null);
  const cb = useRef(onText);
  cb.current = onText;

  const abort = useCallback(() => {
    const ctl = abortRef.current;
    abortRef.current = null;
    ctl?.abort();
  }, []);

  const stop = useCallback(async ({ discard = false } = {}) => {
    if (!activeRef.current && !discard) return;
    activeRef.current = false;
    const run = ++runRef.current;
    if (discard) {
      abort();
      setListening(false); setTranscribing(false); setInterim('');
    }
    const clip = await recorder.stop();
    if (discard || run !== runRef.current) {
      if (run === runRef.current) { setListening(false); setTranscribing(false); setInterim(''); }
      return;
    }
    if (!clip?.blob?.size) { setListening(false); setTranscribing(false); setInterim(''); return; }
    setTranscribing(true);
    setInterim('正在识别…');
    const ctl = new AbortController();
    abortRef.current = ctl;
    try {
      const audio_base64 = await blobToBase64(clip.blob);
      if (run !== runRef.current || ctl.signal.aborted) return;
      const out = await api('/api/asr', { audio_base64, mime: clip.mime }, { signal: ctl.signal });
      if (run !== runRef.current) return;
      cb.current((baseRef.current + out.text).replace(/\s+/g, ' ').trimStart());
    } catch (err) {
      if (run !== runRef.current || ctl.signal.aborted || err?.name === 'AbortError') return;
      cb.current(null, err.message || '语音识别失败');
    } finally {
      if (abortRef.current === ctl) abortRef.current = null;
      if (run === runRef.current) { setInterim(''); setListening(false); setTranscribing(false); }
    }
  }, [recorder, api, abort]);

  const toggle = useCallback((base = '') => {
    if (activeRef.current) { stop(); return; }
    if (!recorder.supported) {
      cb.current(null, '这台设备暂时不能录音，请先用键盘输入。');
      return;
    }
    abort();
    Voice.stop();
    baseRef.current = base ? base.replace(/\s*$/, ' ') : '';
    runRef.current += 1;
    activeRef.current = true;
    recorder.start(); // no-op when the page already started this turn's recording
    setTranscribing(false);
    setListening(true);
  }, [recorder, stop, abort]);

  useEffect(() => () => {
    abort();
    activeRef.current = false;
    runRef.current += 1;
  }, [abort]);

  return { supported: recorder.supported, listening, transcribing, interim, toggle, stop };
}
