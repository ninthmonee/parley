/**
 * End-to-end check of the installed Android app on a device or emulator.
 *
 *   npm run apk -w @parley/mobile        # build
 *   node e2e/device.mjs                  # install, launch, drive the real WebView
 *
 * The debug APK lets Chrome DevTools attach to its WebView; this script
 * forwards that socket over adb and drives the app with puppeteer, and takes
 * screenshots of the whole screen (native dialogs included) with adb.
 * Screenshots go to e2e/device-shots/.
 */
import { execFileSync } from 'node:child_process';
import { existsSync, mkdirSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import puppeteer from 'puppeteer-core';

const here = dirname(fileURLToPath(import.meta.url));
const SDK = process.env.ANDROID_HOME || join(process.env.HOME, 'Library/Android/sdk');
const ADB = join(SDK, 'platform-tools', 'adb');
const APK_DIR = join(here, '..', 'android', 'app', 'build', 'outputs', 'apk', 'debug');
// One APK per processor type; pick the device's own, else the universal one.
const apkFor = abi => [`app-${abi}-debug.apk`, 'app-universal-debug.apk', 'app-debug.apk'].map(n => join(APK_DIR, n)).find(f => existsSync(f));
const APP = 'com.ninthmonee.parley';
const shots = join(here, 'device-shots');
mkdirSync(shots, { recursive: true });

const adb = (...args) => execFileSync(ADB, args, { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] }).trim();
const sleep = ms => new Promise(r => setTimeout(r, ms));
const results = [];
const check = (name, ok, detail = '') => { results.push({ name, ok }); console.log(ok ? '✓' : '✗', name, detail); };
let n = 0;
const screen = name => {
  n += 1;
  const png = execFileSync(ADB, ['exec-out', 'screencap', '-p'], { maxBuffer: 64 * 1024 * 1024 });
  writeFileSync(join(shots, `${String(n).padStart(2, '0')}-${name}.png`), png);
};

async function launch({ fresh = false } = {}) {
  if (fresh) {
    adb('shell', 'pm', 'clear', APP);
    adb('shell', 'pm', 'grant', APP, 'android.permission.RECORD_AUDIO'); // a real user sees the system prompt here
  }
  adb('shell', 'am', 'force-stop', APP);
  adb('shell', 'am', 'start', '-W', '-n', `${APP}/.MainActivity`);
  let pid = '';
  for (let i = 0; i < 40 && !pid; i += 1) { await sleep(250); try { pid = adb('shell', 'pidof', APP); } catch { /* not yet */ } }
  try { adb('forward', '--remove', 'tcp:9333'); } catch { /* none */ }
  adb('forward', 'tcp:9333', `localabstract:webview_devtools_remote_${pid}`);
  let browser = null;
  for (let i = 0; i < 40 && !browser; i += 1) {
    try { browser = await puppeteer.connect({ browserURL: 'http://127.0.0.1:9333', defaultViewport: null }); } catch { await sleep(500); }
  }
  if (!browser) throw new Error('could not attach to the WebView');
  let page = null;
  for (let i = 0; i < 40 && !page; i += 1) {
    page = (await browser.pages()).find(p => p.url().startsWith('https://localhost')) || null;
    if (!page) await sleep(500);
  }
  if (!page) throw new Error('app page not found');
  await page.waitForFunction(() => window.__parleyLocal, { timeout: 30000 });
  return { browser, page };
}

const api = (page, path, body) => page.evaluate(async (path, body) => {
  const res = await fetch(path, body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const type = res.headers.get('content-type') || '';
  return { status: res.status, data: type.includes('json') ? await res.json() : await res.text() };
}, path, body);

const errors = [];
try {
  check('device connected', adb('devices').split('\n').some(l => /\tdevice$/.test(l)), adb('shell', 'getprop', 'ro.build.version.release'));
  adb('install', '-r', '-t', apkFor(adb('shell', 'getprop', 'ro.product.cpu.abi')));
  check('APK installed', adb('shell', 'pm', 'path', APP).startsWith('package:'));
  check('APK is 1.1', adb('shell', 'dumpsys', 'package', APP).includes('versionName=1.1'));
  adb('shell', 'pm', 'grant', APP, 'android.permission.RECORD_AUDIO');

  const started = Date.now();
  let { browser, page } = await launch({ fresh: true });
  page.on('pageerror', e => errors.push(String(e)));
  page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
  const info = await page.evaluate(() => window.__parleyLocal.info);
  check('app starts with the local back end', true, `${Date.now() - started} ms from launch, sqlite ${info.sqlite}`);
  check('database is persistent (OPFS in the Android WebView)', info.persistent);
  const env = await page.evaluate(() => ({
    native: window.Capacitor?.isNativePlatform?.(), platform: window.Capacitor?.getPlatform?.(),
    ua: navigator.userAgent, html: document.documentElement.className,
  }));
  check('runs as a native Capacitor app', env.native && env.platform === 'android', env.ua.match(/Chrome\/[\d.]+/)?.[0]);
  await sleep(1500);
  screen('first-run');

  const plugins = await page.evaluate(async () => {
    const P = window.Capacitor.Plugins;
    const out = {};
    try { out.voices = (await P.TextToSpeech.getSupportedVoices()).voices.filter(v => /^en/i.test(v.lang)).length; } catch (e) { out.voices = 'error ' + e.message; }
    try { out.speech = (await P.SpeechRecognition.available()).available; } catch (e) { out.speech = 'error ' + e.message; }
    try { await P.Haptics.impact({ style: 'LIGHT' }); out.haptics = true; } catch (e) { out.haptics = 'error ' + e.message; }
    try { await P.Preferences.set({ key: 'probe', value: '1' }); out.prefs = (await P.Preferences.get({ key: 'probe' })).value === '1'; } catch (e) { out.prefs = 'error ' + e.message; }
    return out;
  });
  check('system voice has English voices', typeof plugins.voices === 'number' && plugins.voices > 0, String(plugins.voices));
  check('system speech recogniser is available', plugins.speech === true, String(plugins.speech));
  check('haptics', plugins.haptics === true, String(plugins.haptics));
  check('native preferences (API keys store)', plugins.prefs === true, String(plugins.prefs));

  const say = await page.evaluate(async () => {
    try { await window.Capacitor.Plugins.TextToSpeech.speak({ text: 'Hello, this is Parley.', lang: 'en-US', rate: 1.2 }); return true; } catch (e) { return e.message; }
  });
  check('system voice speaks', say === true, String(say));

  let r = await api(page, '/api/settings', { onboarded: true, listening_mode: 'off', profile: { name: 'Tian', job: 'software engineer' } });
  check('settings save', r.status === 200);
  r = await api(page, '/api/today');
  if (!r.data.scenarios?.length) r = await api(page, '/api/today/generate', {});
  await page.evaluate(() => { location.hash = '#today'; location.reload(); });
  await sleep(500);
  ({ browser, page } = await (async () => { browser.disconnect(); return launch(); })());
  page.on('pageerror', e => errors.push(String(e)));
  await page.waitForSelector('.masthead', { timeout: 20000 });
  await sleep(1500);
  screen('today');
  const today = (await api(page, '/api/today')).data;
  check('today has scenarios', today.scenarios?.length > 0, String(today.scenarios?.length));

  const conv = (await api(page, '/api/conversations', { scenario_id: today.scenarios[0].id })).data;
  await page.evaluate(id => { location.hash = '#scene/' + id; }, conv.id);
  await page.waitForSelector('.dock, .stage-top', { timeout: 20000 });
  await sleep(2500);
  screen('scene');
  const micClear = await page.evaluate(() => {
    const mic = document.querySelector('.mic-big');
    if (!mic) return false;
    const r = mic.getBoundingClientRect();
    const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    return top === mic || mic.contains(top);
  });
  check('voice button is not covered by the tour', micClear);

  // Android uses the bundled offline recogniser (OfflineSpeech plugin).
  // Emulate its live text, then send: the turn must use what was shown even
  // when the engine's last word comes back empty (the emulator mic is silent).
  await page.evaluate(() => {
    window.__parleySpeechListeners = [];
    const cap = window.Capacitor;
    const original = cap.toNative;
    cap.toNative = function (plugin, method, options, callback) {
      const id = original.call(this, plugin, method, options, callback);
      if (plugin === 'OfflineSpeech' && method === 'addListener') {
        window.__parleySpeechListeners.push({ eventName: options?.eventName, id });
      }
      return id;
    };
    cap.__parleyNativePromise = cap.nativePromise;
    cap.nativePromise = function (plugin, method, options) {
      if (window.__parleySpeechStartError && plugin === 'OfflineSpeech' && method === 'start') {
        return Promise.reject(new Error('Microphone is busy'));
      }
      return cap.__parleyNativePromise.call(this, plugin, method, options);
    };
  });
  const idle = () => page.waitForFunction(() => {
    const mic = document.querySelector('.mic-big');
    return mic && !mic.disabled && !mic.classList.contains('on');
  }, { timeout: 20000 });
  await page.click('.mic-big');
  await page.waitForFunction(() => window.__parleySpeechListeners?.some(l => l.eventName === 'partial'), { timeout: 10000 });
  await sleep(500);
  const speechIds = await page.evaluate(() => Object.fromEntries(
    window.__parleySpeechListeners.filter(l => l.eventName).map(l => [l.eventName, l.id]),
  ));
  await page.evaluate(ids => {
    window.Capacitor.fromNative({
      callbackId: ids.partial, pluginId: 'OfflineSpeech', methodName: 'partial',
      success: true, data: { text: 'i can have the dashboard ready by friday' }, save: true,
    });
  }, speechIds);
  await page.waitForFunction(() => document.querySelector('.draft-text')?.textContent.includes('dashboard ready'), { timeout: 4000 });
  await page.click('.mic-big');
  await page.waitForFunction(() => [...document.querySelectorAll('.line.user .said')]
    .some(el => el.textContent.includes('I can have the dashboard ready by friday')), { timeout: 8000 });
  check('offline voice turn sends the live text', true);
  await sleep(1200);
  screen('voice-sent');

  // Silence: one clear "didn't hear" message, back to idle, not stuck listening.
  await idle();
  await page.click('.mic-big');
  await page.waitForFunction(() => document.querySelector('.mic-big')?.classList.contains('on'), { timeout: 8000 });
  await sleep(1200);
  await page.click('.mic-big');
  await idle();
  check('silent turn returns to idle', true);
  await page.evaluate(() => document.querySelectorAll('.toast-close').forEach(el => el.click()));

  // A start failure must not leave the button listening.
  await page.evaluate(() => { window.__parleySpeechStartError = true; });
  const backToVoice = await page.$('button[aria-label="回到语音"]');
  if (backToVoice) await backToVoice.click();
  await page.waitForSelector('.mic-big', { timeout: 5000 });
  await page.click('.mic-big');
  await sleep(1500);
  const afterFail = await page.evaluate(() => ({
    listening: !!document.querySelector('.mic-big.on'),
    told: !!document.querySelector('[data-sonner-toast]'),
  }));
  check('recogniser start failure is reported', !afterFail.listening && afterFail.told, JSON.stringify(afterFail));
  await page.evaluate(() => { window.__parleySpeechStartError = false; });

  const keyboardBtn = await page.$('button[aria-label*="打字"], button[aria-label*="键盘"]');
  if (keyboardBtn) await keyboardBtn.click();
  await page.waitForSelector('textarea', { timeout: 10000 });
  await page.focus('textarea');
  await sleep(800);
  screen('keyboard-open');
  const toastClear = await page.evaluate(() => {
    const toast = document.querySelector('[data-sonner-toast]');
    const composer = document.querySelector('.composer-box');
    if (!toast || !composer) return true;
    const a = toast.getBoundingClientRect();
    const b = composer.getBoundingClientRect();
    return a.bottom <= b.top || a.top >= b.bottom;
  });
  check('toast does not cover the composer', toastClear);
  await page.type('textarea', 'Yesterday I go to the office and I am agree with the plan.');
  await page.keyboard.press('Enter');
  await page.waitForFunction(() => document.querySelectorAll('.line.partner').length >= 2, { timeout: 20000 });
  await sleep(2500);
  screen('scene-reply');
  check('streamed reply in the real app', true);

  // Android back button: the first press closes the keyboard (system behaviour), the next leaves the scene.
  const keyboardShown = () => /mInputShown=true|isInputViewShown=true/.test(adb('shell', 'dumpsys', 'input_method'));
  if (keyboardShown()) {
    adb('shell', 'input', 'keyevent', 'KEYCODE_BACK');
    await sleep(800);
    check('first back press closes the keyboard', !keyboardShown());
  }
  adb('shell', 'input', 'keyevent', 'KEYCODE_BACK');
  await sleep(1200);
  const afterBack = await page.evaluate(() => location.hash);
  check('back button leaves the scene', !afterBack.startsWith('#scene'), afterBack);

  r = await api(page, `/api/conversations/${conv.id}/finish`, {});
  check('debrief written', r.status === 200 && r.data.status === 'done');
  for (const tab of [`debrief/${conv.id}`, 'review', 'notebook', 'grammar', 'insights', 'settings/voice', 'settings/data']) {
    await page.evaluate(t => { location.hash = '#' + t; }, tab);
    await sleep(1600);
    screen(tab.replace(/\//g, '-'));
    if (tab === 'settings/voice') {
      const setup = await page.evaluate(() => ({
        first: document.querySelector('.settings-card h3')?.textContent.trim(),
        offline: document.querySelector('.settings-card')?.textContent.includes('离线'),
      }));
      check('voice settings start with speech recognition', setup.first === '语音识别' && setup.offline, JSON.stringify(setup));
    }
  }

  // Native dark theme: system bars follow the page.
  await api(page, '/api/settings', { theme: 'ink' });
  await page.evaluate(() => location.reload());
  browser.disconnect();
  ({ browser, page } = await launch());
  await sleep(1800);
  screen('dark-theme');
  await api(page, '/api/settings', { theme: 'paper' });

  // Backup goes to the share sheet.
  await page.evaluate(() => { location.hash = '#settings/data'; });
  await sleep(1200);
  const exportBtn = await page.$$('button');
  for (const b of exportBtn) {
    if ((await b.evaluate(el => el.textContent)).includes('导出数据备份')) { await b.click(); break; }
  }
  await sleep(2500);
  screen('share-backup');
  adb('shell', 'input', 'keyevent', 'KEYCODE_BACK');
  await sleep(800);

  // Data survives killing the app.
  const before = (await api(page, '/api/history')).data.conversations.length;
  browser.disconnect();
  ({ browser, page } = await launch());
  const after = (await api(page, '/api/history')).data.conversations.length;
  check('data kept after the app is killed', after === before && after > 0, `${before} -> ${after}`);
  const mem = adb('shell', 'dumpsys', 'meminfo', APP).match(/TOTAL PSS:\s+(\d+)/)?.[1] || adb('shell', 'dumpsys', 'meminfo', APP).match(/TOTAL\s+(\d+)/)?.[1];
  check('memory', true, mem ? `${Math.round(Number(mem) / 1024)} MB PSS` : 'n/a');
  browser.disconnect();
} catch (err) {
  check('run', false, err.stack || String(err));
}
const relevant = errors.filter(e => !/favicon/i.test(e));
check('no errors in the WebView console', relevant.length === 0, relevant.slice(0, 5).join(' | '));
const failed = results.filter(r => !r.ok);
console.log(failed.length ? `\n${failed.length} check(s) failed` : '\nall device checks passed');
process.exit(failed.length ? 1 : 0);
