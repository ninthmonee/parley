/**
 * Draws the app icon and splash images (assets/*.png) from the Parley mark:
 * an italic serif "P" on the brand blue, the same as the web favicon.
 * Then `npm run assets` turns them into every Android density.
 */
import { mkdirSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import puppeteer from 'puppeteer-core';

const here = dirname(fileURLToPath(import.meta.url));
const out = join(here, '..', 'assets');
mkdirSync(out, { recursive: true });
const font = readFileSync(join(here, '..', '..', 'web', 'src', 'fonts', 'lora-italic.woff')).toString('base64');
const CHROME = process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const BLUE = '#23408E';
const PAPER = '#F3F4F1';
const INK = '#11151D';

const page = (size, body, bg = 'transparent') => `<!doctype html><html><head><style>
@font-face { font-family: Lora; font-style: italic; src: url(data:font/woff;base64,${font}) format('woff'); }
html, body { margin: 0; width: ${size}px; height: ${size}px; background: ${bg}; }
body { display: grid; place-items: center; }
.p { font: italic 400 ${Math.round(size * 0.62)}px/1 Lora, Georgia, serif; color: ${PAPER}; transform: translate(-1.5%, -2%); }
.small .p { font-size: ${Math.round(size * 0.40)}px; }
.word { font: italic 400 ${Math.round(size * 0.075)}px/1 Lora, Georgia, serif; letter-spacing: -0.01em; }
</style></head><body>${body}</body></html>`;

const jobs = [
  ['icon-only.png', 1024, page(1024, '<span class="p">P</span>', BLUE)],
  ['icon-foreground.png', 1024, page(1024, '<div class="small"><span class="p">P</span></div>')],
  ['icon-background.png', 1024, page(1024, '', BLUE)],
  ['splash.png', 2732, page(2732, `<span class="word" style="color:${INK}">Parley</span>`, PAPER)],
  ['splash-dark.png', 2732, page(2732, `<span class="word" style="color:${PAPER}">Parley</span>`, INK)],
];

const browser = await puppeteer.launch({ executablePath: CHROME, headless: true });
try {
  for (const [name, size, html] of jobs) {
    const tab = await browser.newPage();
    await tab.setViewport({ width: size, height: size, deviceScaleFactor: 1 });
    await tab.setContent(html, { waitUntil: 'load' });
    await tab.evaluate(() => document.fonts.ready);
    await tab.screenshot({ path: join(out, name), omitBackground: true });
    await tab.close();
    console.log('wrote', name);
  }
} finally {
  await browser.close();
}
