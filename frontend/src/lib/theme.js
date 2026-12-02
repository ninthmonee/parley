export const THEME_PRESETS = {
  paper: { label: '纸白', note: '明亮、克制，默认主题', colors: ['#F8F7F4', '#FFFFFF', '#1B1B1A', '#9A7B4F'] },
  warm: { label: '暖沙', note: '偏暖的纸张与棕色强调', colors: ['#F6F0E6', '#FFFDF8', '#2B2721', '#8B5E3C'] },
  ink: { label: '墨夜', note: '低亮度、低干扰', colors: ['#121211', '#191918', '#EDEBE6', '#C9A877'] },
  contrast: { label: '高对比', note: '更强的文字与边框对比', colors: ['#FFFFFF', '#FFFFFF', '#111111', '#005FCC'] },
};

export const THEME_MODES = [
  { value: 'paper', label: '纸白' },
  { value: 'warm', label: '暖沙' },
  { value: 'ink', label: '墨夜' },
  { value: 'contrast', label: '高对比' },
  { value: 'system', label: '跟随系统' },
  { value: 'custom', label: 'AI 自定义' },
];

const VARS = {
  paper: '--paper', sheet: '--sheet', sheet2: '--sheet-2', ink: '--ink', ink2: '--ink-2',
  muted: '--muted', rule: '--rule', rule2: '--rule-2', accent: '--accent', accentSoft: '--accent-soft',
  gold: '--gold', wrong: '--wrong', wrongSoft: '--wrong-soft', right: '--right', rightSoft: '--right-soft',
  stage: '--stage', stage2: '--stage-2', stage3: '--stage-3', stageInk: '--stage-ink', stageInk2: '--stage-ink-2',
  stageMuted: '--stage-muted', stageLine: '--stage-line', wave: '--wave',
};

const dark = () => typeof window !== 'undefined' && window.matchMedia?.('(prefers-color-scheme: dark)').matches;
const root = () => document.documentElement;

export function resolveTheme(mode) {
  return mode === 'system' ? (dark() ? 'ink' : 'paper') : (mode || 'paper');
}

export function applyTheme(mode = 'paper', custom = null) {
  if (typeof document === 'undefined') return;
  const resolved = resolveTheme(mode);
  const el = root();
  el.dataset.theme = resolved;
  Object.values(VARS).forEach(name => el.style.removeProperty(name));
  if (mode === 'custom' && custom?.tokens) {
    for (const [key, css] of Object.entries(VARS)) {
      if (custom.tokens[key]) el.style.setProperty(css, custom.tokens[key]);
    }
    el.style.setProperty('--work', custom.tokens.ink2 || custom.tokens.ink);
    el.style.setProperty('--life', custom.tokens.ink2 || custom.tokens.ink);
    el.style.setProperty('--life-soft', custom.tokens.accentSoft || custom.tokens.sheet2);
  }
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) {
    const bg = custom?.tokens?.paper || (resolved === 'ink' ? '#121211' : resolved === 'warm' ? '#F6F0E6' : resolved === 'contrast' ? '#FFFFFF' : '#F8F7F4');
    meta.setAttribute('content', bg);
  }
  try {
    localStorage.setItem('parley.theme', JSON.stringify({ mode, resolved, tokens: mode === 'custom' ? custom?.tokens : null }));
  } catch { /* storage unavailable */ }
}

export function bootTheme() {
  if (typeof window === 'undefined') return;
  let saved = null;
  try { saved = JSON.parse(localStorage.getItem('parley.theme') || 'null'); } catch { /* ignore */ }
  if (!saved) return;
  applyTheme(saved.mode, saved.tokens ? { tokens: saved.tokens } : null);
  if (saved.mode === 'system') {
    window.matchMedia?.('(prefers-color-scheme: dark)').addEventListener?.('change', () => applyTheme('system', null));
  }
}
