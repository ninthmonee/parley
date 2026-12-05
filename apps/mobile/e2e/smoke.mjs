/**
 * End-to-end check of the phone build in desktop Chrome: a phone-sized,
 * touch-enabled window, the real OPFS database, demo model, no server.
 *
 *   npm run build:web -w @parley/mobile && npm run e2e -w @parley/mobile
 *
 * Screenshots go to e2e/shots/. Set CHROME to another browser binary if needed.
 */
import { mkdirSync } from 'node:fs';
import { spawn } from 'node:child_process';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import puppeteer from 'puppeteer-core';

const here = dirname(fileURLToPath(import.meta.url));
const web = join(here, '..', '..', 'web');
const shots = join(here, 'shots');
mkdirSync(shots, { recursive: true });
const PORT = 4174;
const CHROME = process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';

const server = spawn('npx', ['vite', 'preview', '--mode', 'mobile', '--outDir', 'dist-mobile', '--port', String(PORT), '--strictPort', '--host', '127.0.0.1'], { cwd: web, stdio: 'pipe' });
await new Promise((resolve, reject) => {
  server.stdout.on('data', d => { if (String(d).includes(String(PORT))) resolve(); });
  server.on('exit', code => reject(new Error('preview exited ' + code)));
  setTimeout(resolve, 6000);
});

const browser = await puppeteer.launch({
  executablePath: CHROME, headless: true,
  args: ['--no-first-run', '--no-default-browser-check', '--lang=zh-CN', '--use-fake-ui-for-media-stream'],
});
const errors = [];
const results = [];
const check = (name, ok, detail = '') => { results.push({ name, ok, detail }); console.log(ok ? '✓' : '✗', name, detail); };
let step = 0;
const shot = async (page, name) => { step += 1; await page.screenshot({ path: join(shots, `${String(step).padStart(2, '0')}-${name}.png`) }); };

try {
  const page = await browser.newPage();
  await page.emulate({
    viewport: { width: 412, height: 892, deviceScaleFactor: 2, isMobile: true, hasTouch: true },
    userAgent: 'Mozilla/5.0 (Linux; Android 15; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/145.0.0.0 Mobile Safari/537.36',
  });
  page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
  page.on('pageerror', e => errors.push(String(e)));
  const api = (path, body) => page.evaluate(async (path, body) => {
    const res = await fetch(path, body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    const type = res.headers.get('content-type') || '';
    return { status: res.status, data: type.includes('json') ? await res.json() : await res.text() };
  }, path, body);

  const started = Date.now();
  await page.goto(`http://127.0.0.1:${PORT}/#today`, { waitUntil: 'domcontentloaded' });
  await page.waitForFunction(() => window.__parleyLocal, { timeout: 30000 });
  const info = await page.evaluate(() => window.__parleyLocal.info);
  check('local back end starts', true, `${Date.now() - started} ms, sqlite ${info.sqlite}, persistent=${info.persistent}`);
  check('database is persistent (OPFS)', info.persistent);
  await page.waitForSelector('.boot, [role="dialog"], .masthead', { timeout: 20000 });
  await new Promise(r => setTimeout(r, 800));
  await shot(page, 'first-run');
  check('phone layout skips the desktop tour', !(await page.$('.tour-card')));

  let r = await api('/api/settings', { onboarded: true, listening_mode: 'off', profile: { name: 'Tian', job: 'software engineer' } });
  check('settings save', r.status === 200, String(r.status));
  r = await api('/api/today/generate', {});
  check('scenarios generated (demo model)', r.status === 200 && r.data.created > 0, JSON.stringify(r.data));
  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.waitForSelector('.masthead', { timeout: 20000 });
  await new Promise(r => setTimeout(r, 1200));
  await shot(page, 'today');
  const today = (await api('/api/today')).data;
  check('today page has scenarios after reload', today.scenarios?.length > 0, String(today.scenarios?.length));

  const conv = (await api('/api/conversations', { scenario_id: today.scenarios[0].id })).data;
  await page.evaluate(id => { location.hash = '#scene/' + id; }, conv.id);
  await page.waitForSelector('.dock, .stage-top', { timeout: 20000 });
  await new Promise(r => setTimeout(r, 1000));
  await shot(page, 'scene');
  // Type a turn through the real UI (keyboard mode), see the streamed reply.
  const keyboardBtn = await page.$('button[aria-label*="打字"], button[aria-label*="键盘"]');
  if (keyboardBtn) await keyboardBtn.click();
  await page.waitForSelector('textarea', { timeout: 10000 });
  await page.type('textarea', 'Yesterday I go to the office and I am agree with the plan.');
  await page.keyboard.press('Enter');
  await page.waitForFunction(() => document.querySelectorAll('.line.partner').length >= 2, { timeout: 20000 });
  await new Promise(r => setTimeout(r, 1500));
  await shot(page, 'scene-reply');
  check('streamed reply shown in the scene', true);

  r = await api(`/api/conversations/${conv.id}/finish`, {});
  check('debrief written', r.status === 200 && r.data.status === 'done', String(r.status));
  await page.evaluate(id => { location.hash = '#debrief/' + id; }, conv.id);
  await new Promise(r => setTimeout(r, 1500));
  await shot(page, 'debrief');

  for (const tab of ['review', 'notebook', 'grammar', 'insights', 'history', 'settings/data']) {
    await page.evaluate(t => { location.hash = '#' + t; }, tab);
    await new Promise(r => setTimeout(r, 1300));
    await shot(page, tab.replace('/', '-'));
  }

  // Everything survives closing the app.
  const before = (await api('/api/history')).data.conversations.length;
  await page.close();
  const again = await browser.newPage();
  again.on('pageerror', e => errors.push(String(e)));
  await again.emulate({ viewport: { width: 412, height: 892, deviceScaleFactor: 2, isMobile: true, hasTouch: true }, userAgent: 'Mozilla/5.0 (Linux; Android 15) Mobile' });
  await again.goto(`http://127.0.0.1:${PORT}/#history`, { waitUntil: 'domcontentloaded' });
  await again.waitForFunction(() => window.__parleyLocal, { timeout: 30000 });
  const after = await again.evaluate(async () => (await (await fetch('/api/history')).json()).conversations.length);
  check('data kept after reopening', after === before && after > 0, `${before} -> ${after}`);
  const backup = await again.evaluate(async () => {
    const res = await fetch('/api/backup');
    const bytes = new Uint8Array(await res.arrayBuffer());
    const restored = await fetch('/api/backup/restore', { method: 'POST', body: bytes });
    return { size: bytes.length, head: new TextDecoder().decode(bytes.slice(0, 15)), restore: restored.status, body: await restored.json() };
  });
  check('backup is a SQLite file and restores', backup.head === 'SQLite format 3' && backup.restore === 200, JSON.stringify({ size: backup.size, tables: backup.body.tables }));
  await again.close();
} catch (err) {
  check('run', false, err.stack || String(err));
} finally {
  await browser.close();
  server.kill();
}
const relevant = errors.filter(e => !/favicon|manifest/i.test(e));
check('no errors in the console', relevant.length === 0, relevant.slice(0, 5).join(' | '));
const failed = results.filter(r => !r.ok);
console.log(failed.length ? `\n${failed.length} check(s) failed` : '\nall checks passed');
process.exit(failed.length ? 1 : 0);
