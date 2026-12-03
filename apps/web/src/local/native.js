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
  safe(App.addListener('pause', () => voice?.stop?.()));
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
const ERRORS = { permission: 'not-allowed' };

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
      this.stopped = false;
      this.handles = [];
    }

    emit() {
      const results = this.finals.map(t => Object.assign([{ transcript: t }], { isFinal: true }));
      if (this.partial) results.push(Object.assign([{ transcript: this.partial }], { isFinal: false }));
      this.onresult?.({ results });
    }

    async start() {
      this.stopped = false;
      try {
        let perm = await SpeechRecognition.checkPermissions();
        if (perm.speechRecognition !== 'granted') perm = await SpeechRecognition.requestPermissions();
        if (perm.speechRecognition !== 'granted') throw Object.assign(new Error('permission'), { code: 'permission' });
        this.handles.push(await SpeechRecognition.addListener('partialResults', ({ matches }) => {
          if (this.stopped && this.aborted) return;
          this.partial = (matches && matches[0]) || '';
          this.emit();
        }));
        this.handles.push(await SpeechRecognition.addListener('listeningState', ({ status }) => {
          if (status !== 'stopped') return;
          if (this.partial) { this.finals.push(this.partial + ' '); this.partial = ''; if (!this.aborted) this.emit(); }
          if (this.continuous && !this.stopped) this.listen();
          else this.end();
        }));
        await this.listen();
      } catch (err) {
        this.onerror?.({ error: ERRORS[err.code] || 'aborted' });
        this.end();
      }
    }

    async listen() {
      try {
        await SpeechRecognition.start({ language: this.lang, maxResults: 1, partialResults: this.interimResults, popup: false });
      } catch {
        // "No match" and similar end one listening round, not the whole dictation.
        if (!(this.continuous && !this.stopped)) this.end();
      }
    }

    end() {
      if (this.ended) return;
      this.ended = true;
      for (const h of this.handles) safe(h.remove());
      this.handles = [];
      this.onend?.();
    }

    stop() {
      this.stopped = true;
      safe(SpeechRecognition.stop());
      setTimeout(() => this.end(), 1200); // in case the recogniser never reports "stopped"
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
  await Promise.all([installSpeech(voice), installRecognition(voice)]);
}

export function hideSplash() {
  if (NATIVE) safe(SplashScreen.hide({ fadeOutDuration: 220 }));
}
