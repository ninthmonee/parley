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

/* Dictation into a text value. Returns { supported, listening, interim, toggle, stop }. */
export function useDictation(onText) {
  const recRef = useRef(null);
  const [listening, setListening] = useState(false);
  const [interim, setInterim] = useState('');
  const cb = useRef(onText);
  cb.current = onText;
  const stop = useCallback(() => { recRef.current && recRef.current.stop(); }, []);
  const toggle = useCallback((base = '') => {
    if (!Voice.Rec) return;
    if (recRef.current) { recRef.current.stop(); return; }
    Voice.stop();
    const rec = new Voice.Rec();
    rec.lang = 'en-US'; rec.continuous = true; rec.interimResults = true;
    const prefix = base ? base.replace(/\s*$/, ' ') : '';
    rec.onresult = e => {
      let fin = '', tmp = '';
      for (const r of e.results) (r.isFinal ? (fin += r[0].transcript) : (tmp += r[0].transcript));
      setInterim(tmp);
      cb.current((prefix + fin + tmp).replace(/\s+/g, ' ').trimStart());
    };
    rec.onerror = e => { if (e.error === 'not-allowed') cb.current(null, '需要允许浏览器使用麦克风'); };
    rec.onend = () => { recRef.current = null; setListening(false); setInterim(''); };
    recRef.current = rec;
    rec.start();
    setListening(true);
  }, []);
  useEffect(() => () => recRef.current && recRef.current.abort(), []);
  return { supported: !!Voice.Rec, listening, interim, toggle, stop };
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
    if (!active || !navigator.mediaDevices?.getUserMedia) return;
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
