/**
 * What makes the app feel native on the phone: system bars that follow the
 * theme, the Android back button, haptics, the splash screen, the system voice
 * and speech recogniser (Android's WebView has neither), app lifecycle and
 * sharing files.
 */
import { registerPlugin, SystemBars, SystemBarsStyle } from '@capacitor/core';
import { App } from '@capacitor/app';
import { Directory, Filesystem } from '@capacitor/filesystem';
import { Haptics, ImpactStyle } from '@capacitor/haptics';
import { Keyboard } from '@capacitor/keyboard';
import { Share } from '@capacitor/share';
import { SplashScreen } from '@capacitor/splash-screen';
import { SpeechRecognition } from '@capacitor-community/speech-recognition';
import { TextToSpeech } from '@capacitor-community/text-to-speech';
import { NATIVE, PLATFORM } from './mode.js';

const safe = promise => Promise.resolve(promise).catch(() => {});

/* Native helper in MainActivity: paints the window behind the system bars. */
const WindowColor = registerPlugin('WindowColor');

/* ---------- haptics */
export const haptic = {
  tap: () => NATIVE && safe(Haptics.impact({ style: ImpactStyle.Light })),
  firm: () => NATIVE && safe(Haptics.impact({ style: ImpactStyle.Medium })),
  select: () => NATIVE && safe(Haptics.selectionStart().then(() => Haptics.selectionChanged()).then(() => Haptics.selectionEnd())),
  success: () => NATIVE && safe(Haptics.notification({ type: 'SUCCESS' })),
  warn: () => NATIVE && safe(Haptics.notification({ type: 'WARNING' })),
};

function installHaptics() {
  // One quiet tick for navigation and the important buttons, never for every tap.
  document.addEventListener('click', e => {
    const el = e.target.closest?.('.tabbar a, .mic-big, .rate button, .review-rate button, [data-haptic], .btn.primary, .main-task-cta');
    if (!el) return;
    if (el.closest('.tabbar')) haptic.select();
    else if (el.matches('.mic-big')) haptic.firm();
    else haptic.tap();
  }, { capture: true, passive: true });
}

/* ---------- status/navigation bar icons follow the page colour */
function luminance(color) {
  const m = /rgba?\(([\d.]+),\s*([\d.]+),\s*([\d.]+)/.exec(color || '');
  if (!m) return 1;
  const [r, g, b] = m.slice(1, 4).map(v => {
    const c = Number(v) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function toHex(color) {
  const m = /rgba?\(([\d.]+),\s*([\d.]+),\s*([\d.]+)/.exec(color || '');
  if (!m) return null;
  return '#' + m.slice(1, 4).map(v => Math.round(Number(v)).toString(16).padStart(2, '0')).join('');
}

function installSystemBars() {
  let last = '';
  const apply = () => {
    const bg = getComputedStyle(document.body).backgroundColor;
    const style = luminance(bg) < 0.35 ? SystemBarsStyle.Dark : SystemBarsStyle.Light;
    const hex = toHex(bg);
    const key = style + hex;
    if (key === last) return;
    last = key;
    safe(SystemBars.setStyle({ style }));
    if (hex) safe(WindowColor.set({ color: hex }));
  };
  apply();
  new MutationObserver(() => requestAnimationFrame(apply))
    .observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme', 'data-mode', 'style', 'class'] });
  matchMedia('(prefers-color-scheme: dark)').addEventListener?.('change', () => requestAnimationFrame(apply));
}

/* ---------- Android back button: close what is open, else go back, else leave */
function installBackButton() {
  safe(App.addListener('backButton', () => {
    const open = document.querySelector('[role="dialog"], [data-state="open"][data-radix-popper-content-wrapper], .palette, .hint-panel, .lookup');
    if (open) {
      const esc = new KeyboardEvent('keydown', { key: 'Escape', code: 'Escape', keyCode: 27, bubbles: true, cancelable: true });
      (document.activeElement || document.body).dispatchEvent(esc);
      document.dispatchEvent(esc);
      return;
    }
    const hash = location.hash.replace(/^#/, '');
    if (hash && hash !== 'today' && history.length > 1) history.back();
    else if (hash && hash !== 'today') location.hash = '#today';
    else safe(App.minimizeApp());
  }));
}

/* ---------- lifecycle */
function installLifecycle(voice) {
  safe(App.addListener('pause', () => {
    voice?.stop?.();
    window.dispatchEvent(new Event('parley:pause'));
  }));
  safe(App.addListener('resume', () => window.dispatchEvent(new Event('parley:resume'))));
}

/* ---------- keyboard: keep the field being typed in visible */
function installKeyboard() {
  safe(Keyboard.addListener('keyboardDidShow', () => {
    const el = document.activeElement;
    if (el && /^(INPUT|TEXTAREA)$/.test(el.tagName)) el.scrollIntoView({ block: 'center', behavior: 'smooth' });
  }));
  document.documentElement.classList.add('native', 'platform-' + PLATFORM);
}

/* ---------- the system voice (Android's WebView has no speechSynthesis) */
async function installSpeech(voice) {
  let voiceIndex;
  try {
    const { voices } = await TextToSpeech.getSupportedVoices();
    const english = voices.map((v, i) => ({ ...v, i })).filter(v => /^en[-_]US/i.test(v.lang));
    const best = english.find(v => /enhanced|premium|network/i.test(v.name)) || english[0];
    voiceIndex = best?.i;
  } catch { /* the default voice is fine */ }
  voice.nativeSay = (text, rate) => TextToSpeech.speak({
    text, lang: 'en-US', rate: Math.max(0.5, Math.min(2, Number(rate) || 1)), pitch: 1, volume: 1,
    category: 'playback', queueStrategy: 0, ...(voiceIndex === undefined ? {} : { voice: voiceIndex }),
  });
  voice.nativeStop = () => safe(TextToSpeech.stop());
}

/* ---------- the system speech recogniser behind the Web Speech API shape the pages use */
function speechError(err) {
  if (err?.code === 'permission') return 'not-allowed';
  if (err?.code === 'cancelled') return 'aborted';
  const text = String(err?.message || err || '').toLowerCase();
  if (/permission/.test(text)) return 'not-allowed';
  if (/network|timeout|connection|server/.test(text)) return 'network';
  if (/audio/.test(text)) return 'audio-capture';
  if (/no match|no speech|didn't understand/.test(text)) return 'no-speech';
  if (/busy/.test(text)) return 'recognizer-busy';
  return 'recognizer-failed';
}

function recognizerClass() {
  return class NativeRecognition {
    constructor() {
      this.lang = 'en-US';
      this.continuous = false;
      this.interimResults = true;
      this.onresult = null;
      this.onerror = null;
      this.onend = null;
      this.finals = [];
      this.partial = '';
      this.lastFinal = '';
      this.lastFinalAt = 0;
      this.stopped = false;
      this.heard = false;
      this.handles = [];
      this.watch = null;
      this.watchMisses = 0;
      this.roundEnded = false;
      this.finalWait = null;
      this.restartWait = null;
      this.endWait = null;
    }

    emit() {
      const results = this.finals.map(t => Object.assign([{ transcript: t }], { isFinal: true }));
      if (this.partial) results.push(Object.assign([{ transcript: this.partial }], { isFinal: false }));
      this.onresult?.({ results });
    }

    // On Android requestPermissions() resolves with "prompt" while the system
    // dialog is still open. Wait for the dialog result before reading it again.
    async permission() {
      let perm = await SpeechRecognition.checkPermissions();
      if (perm.speechRecognition === 'granted' || perm.speechRecognition === 'denied') return perm;
      await SpeechRecognition.requestPermissions();
      for (let i = 0; i < 120; i += 1) {
        if (this.stopped || this.aborted) throw Object.assign(new Error('cancelled'), { code: 'cancelled' });
        await new Promise(resolve => setTimeout(resolve, 250));
        perm = await SpeechRecognition.checkPermissions();
        if (perm.speechRecognition === 'granted' || perm.speechRecognition === 'denied') return perm;
      }
      return perm;
    }

    async start() {
      this.stopped = false;
      try {
        const perm = await this.permission();
        if (perm.speechRecognition !== 'granted') throw Object.assign(new Error('permission'), { code: 'permission' });
        this.handles.push(await SpeechRecognition.addListener('partialResults', ({ matches }) => {
          if (this.stopped && this.aborted) return;
          const next = (matches && matches[0]) || '';
          if (next) this.heard = true;
          const normalize = value => String(value || '').toLowerCase().replace(/[^\w']+/g, ' ').trim();
          // Android can report the same utterance once more as the final result
          // after telling us the listening round already stopped.
          if (next && normalize(next) === normalize(this.lastFinal) && Date.now() - this.lastFinalAt < 4000) return;
          this.partial = next;
          this.emit();
          // Android reports the final words through this event after onEndOfSpeech.
          // Keep the recogniser and its listeners alive until those words arrive.
          if (this.roundEnded) {
            clearTimeout(this.finalWait);
            this.finalWait = setTimeout(() => {
              if (!this.ended && this.roundEnded) this.afterRound(this.finalize());
            }, 80);
          }
        }));
        this.handles.push(await SpeechRecognition.addListener('listeningState', ({ status }) => {
          if (status !== 'stopped' || this.roundEnded) return;
          this.roundEnded = true;
          clearTimeout(this.finalWait);
          // "stopped" means the speaker paused, not that recognition is done.
          // onResults follows a moment later and may be the only result we get.
          this.finalWait = setTimeout(() => {
            if (!this.ended && this.roundEnded) this.afterRound(this.finalize());
          }, this.partial ? 250 : 1000);
        }));
        if (await this.listen()) this.onstart?.();
        if (!this.ended) this.watchdog();
      } catch (err) {
        if (!this.stopped) this.onerror?.({ error: speechError(err) });
        this.end();
      }
    }

    async listen() {
      clearTimeout(this.finalWait);
      clearTimeout(this.restartWait);
      this.finalWait = null;
      this.restartWait = null;
      this.roundEnded = false;
      try {
        await SpeechRecognition.start({ language: this.lang, maxResults: 1, partialResults: this.interimResults, popup: false });
        this.watchMisses = 0;
        return true;
      } catch (err) {
        // The plugin reports recogniser failures to the start call. Keep the
        // real reason so the page can offer speech settings instead of a
        // misleading "didn't hear you" every time the microphone is tapped.
        if (!this.stopped && !this.aborted) this.onerror?.({ error: speechError(err) });
        this.end();
        return false;
      }
    }

    finalize() {
      const text = String(this.partial || '').trim();
      this.partial = '';
      if (!text) return false;
      this.finals.push(text + ' ');
      this.lastFinal = text;
      this.lastFinalAt = Date.now();
      if (!this.aborted) this.emit();
      return true;
    }

    afterRound(hasText) {
      this.roundEnded = false;
      clearTimeout(this.finalWait);
      this.finalWait = null;
      if (this.ended) return;
      if (this.stopped) { this.end(); return; }
      if (!hasText) {
        this.onerror?.({ error: 'recognizer-failed' });
        this.end();
        return;
      }
      if (!this.continuous) { this.end(); return; }
      // Start the next round only after the final result has been delivered.
      // Restarting at onEndOfSpeech cancels the result we are waiting for.
      this.restartWait = setTimeout(() => {
        this.restartWait = null;
        if (!this.ended && !this.stopped) this.listen();
      }, 80);
    }

    // The Android plugin reports errors to the original start() call, not to
    // the event listeners. Poll the native state so a failed round cannot leave
    // the page showing "listening" forever.
    watchdog() {
      if (this.ended) return;
      clearInterval(this.watch);
      this.watch = setInterval(async () => {
        if (this.ended || this.stopped) return;
        try {
          const { listening } = await SpeechRecognition.isListening();
          if (this.ended || this.stopped) return;
          if (listening) {
            this.watchMisses = 0;
            return;
          }
          this.watchMisses += 1;
          if (this.watchMisses < 3) return;
          this.onerror?.({ error: this.heard ? 'no-speech' : 'recognizer-failed' });
          safe(SpeechRecognition.stop());
          this.end();
        } catch { /* the next tick can retry */ }
      }, 700);
    }

    end() {
      if (this.ended) return;
      this.ended = true;
      clearInterval(this.watch);
      this.watch = null;
      clearTimeout(this.finalWait);
      clearTimeout(this.restartWait);
      clearTimeout(this.endWait);
      this.finalWait = null;
      this.restartWait = null;
      this.endWait = null;
      for (const h of this.handles) safe(h.remove());
      this.handles = [];
      this.onend?.();
    }

    stop() {
      this.stopped = true;
      safe(SpeechRecognition.stop());
      clearTimeout(this.endWait);
      this.endWait = setTimeout(() => {
        // A tap-to-send with no text is the recogniser failing silently, not
        // the learner mumbling. Report the setup problem instead of looping.
        if (!this.aborted && !this.finals.length && !this.partial) {
          this.onerror?.({ error: 'recognizer-failed' });
        }
        this.end(); // in case the recogniser never reports "stopped"
      }, 1600);
    }

    abort() {
      this.aborted = true;
      this.stop();
    }
  };
}

async function installRecognition(voice) {
  try {
    const { available } = await SpeechRecognition.available();
    if (!available) { voice.Rec = null; return; }
    voice.Rec = recognizerClass();
    // The recogniser owns the microphone while it listens; recording the same
    // turn at the same time would fail on most phones.
    voice.recordWhileDictating = false;
  } catch {
    voice.Rec = null;
  }
}

/* ---------- offline English recognition on Android (Vosk, inside the app) */
const OfflineSpeech = registerPlugin('OfflineSpeech');
const levelListeners = new Set();

/** Vosk writes lower case without punctuation; make the transcript look like typed English. */
function tidy(text) {
  let t = String(text || '').replace(/\s+/g, ' ').trim();
  if (!t) return '';
  t = t.replace(/\bi\b/g, 'I').replace(/\bi'(m|ve|ll|d)\b/g, "I'$1");
  return t.charAt(0).toUpperCase() + t.slice(1);
}

function base64ToBlob(b64, type) {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i += 1) bytes[i] = bin.charCodeAt(i);
  return new Blob([bytes], { type });
}

function offlineRecognizerClass(voice) {
  return class OfflineRecognition {
    constructor() {
      this.lang = 'en-US';
      this.continuous = true;
      this.interimResults = true;
      this.onstart = null;
      this.onresult = null;
      this.onerror = null;
      this.onend = null;
      this.text = '';
      this.handles = [];
      this.claimed = false; // the page took this turn's recording
      this.clip = new Promise(resolve => { this.resolveClip = resolve; });
    }

    emit(final) {
      this.onresult?.({ results: [Object.assign([{ transcript: this.text }], { isFinal: final })] });
    }

    async start() {
      voice.currentRecognition = this;
      this.starting = (async () => {
        this.handles.push(await OfflineSpeech.addListener('partial', ({ text }) => {
          if (this.aborted || this.ended) return;
          this.text = tidy(text);
          this.emit(false);
        }));
        this.handles.push(await OfflineSpeech.addListener('level', ({ level }) => {
          for (const fn of levelListeners) fn(level);
        }));
        await OfflineSpeech.start();
      })();
      try {
        await this.starting;
        if (!this.ended) this.onstart?.();
      } catch (err) {
        const code = err?.code;
        if (!this.aborted) this.onerror?.({ error: code === 'permission' ? 'not-allowed' : code === 'model' ? 'recognizer-failed' : 'audio-capture' });
        this.resolveClip(null);
        this.end();
      }
    }

    async stop() {
      if (this.stopping || this.ended) return;
      this.stopping = true;
      try { await this.starting; } catch { return; } // start failed and already ended
      try {
        const res = await OfflineSpeech.stop();
        // Keep what was already shown if the engine's last word comes back empty.
        this.text = tidy(res.text) || this.text;
        if (!this.aborted) {
          if (this.text) this.emit(true);
          else this.onerror?.({ error: 'no-speech' });
        }
        this.resolveClip(res.audio ? {
          blob: base64ToBlob(res.audio, 'audio/wav'), mime: 'audio/wav',
          duration_ms: Number(res.durationMs) || 0, pauses: Number(res.pauses) || 0,
        } : null);
      } catch (err) {
        if (!this.aborted) this.onerror?.({ error: 'audio-capture' });
        this.resolveClip(null);
      }
      this.end();
    }

    /** Throw the words away. The recording is kept when the page already took it (it sends the text itself). */
    abort() {
      this.aborted = true;
      if (this.claimed) { this.stop(); return; }
      this.stopping = true;
      Promise.resolve(this.starting).catch(() => {}).then(() => safe(OfflineSpeech.cancel()));
      this.resolveClip(null);
      this.end();
    }

    end() {
      if (this.ended) return;
      this.ended = true;
      if (voice.currentRecognition === this) voice.currentRecognition = null;
      for (const h of this.handles) safe(h.remove());
      this.handles = [];
      for (const fn of levelListeners) fn(0);
      this.onend?.();
    }
  };
}

async function installOfflineRecognition(voice) {
  voice.Rec = offlineRecognizerClass(voice);
  // The engine owns the microphone while it listens and records the turn itself.
  voice.recordWhileDictating = false;
  voice.offlineRecognition = true;
  voice.takeNativeClip = () => {
    const rec = voice.currentRecognition;
    if (!rec) return null;
    rec.claimed = true;
    return rec.clip;
  };
  voice.nativeLevel = fn => { levelListeners.add(fn); return () => levelListeners.delete(fn); };
  // Unpack and load the model in the background so the first tap on the microphone is quick.
  setTimeout(() => safe(OfflineSpeech.prepare()), 1500);
}

/* ---------- files out: backups and exports go to the system share sheet */
function bytesToBase64(bytes) {
  let bin = '';
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(bin);
}

export async function shareFile(name, bytes, mime = 'application/octet-stream', title = name) {
  if (!NATIVE) {
    const url = URL.createObjectURL(new Blob([bytes], { type: mime }));
    const a = Object.assign(document.createElement('a'), { href: url, download: name });
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
    return;
  }
  const { uri } = await Filesystem.writeFile({ path: name, data: bytesToBase64(bytes), directory: Directory.Cache });
  await Share.share({ title, files: [uri], dialogTitle: title });
}

/** Everything above, once, before the first render. */
export async function setupNative(voice) {
  if (!NATIVE) return;
  installKeyboard();
  installHaptics();
  installSystemBars();
  installBackButton();
  installLifecycle(voice);
  // Android phones sold in China have no usable English recogniser of their
  // own, so the app brings one (offline). Other platforms use the system's.
  const recognition = PLATFORM === 'android' ? installOfflineRecognition(voice) : installRecognition(voice);
  await Promise.all([installSpeech(voice), recognition]);
}

export function hideSplash() {
  if (NATIVE) safe(SplashScreen.hide({ fadeOutDuration: 220 }));
}
