/** Custom theme validation and colour utilities (mirror of services/themes.py). */
import { themeMessages } from '../content/prompts.js';
import { ApiError } from '../core/errors.js';
import { isDict, round, slice, str } from '../core/py.js';
import * as llm from '../providers/llm.js';

export const THEME_COLORS = {
  paper: '#F8F7F4', sheet: '#FFFFFF', ink: '#1B1B1A', muted: '#8E8C86',
  accent: '#1B1B1A', rule: '#E6E4DF', gold: '#9A7B4F', wrong: '#B0533E', right: '#4E7559',
};

export function hexColor(value, fallback) {
  const v = str(value || '').trim();
  return /^#[0-9a-fA-F]{6}$/.test(v) ? v.toUpperCase() : fallback;
}

export const rgb = hex => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16));

export function mix(a, b, ratio) {
  const [ar, ag, ab] = rgb(a);
  const [br, bg, bb] = rgb(b);
  const h = v => round(v).toString(16).toUpperCase().padStart(2, '0');
  return `#${h(ar * ratio + br * (1 - ratio))}${h(ag * ratio + bg * (1 - ratio))}${h(ab * ratio + bb * (1 - ratio))}`;
}

export function luminance(hex) {
  const parts = rgb(hex).map(v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
  return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2];
}

export function contrast(a, b) {
  const la = luminance(a);
  const lb = luminance(b);
  return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
}

export function cleanTheme(raw) {
  const colors = isDict(raw.colors) ? raw.colors : {};
  const c = Object.fromEntries(Object.entries(THEME_COLORS).map(([k, v]) => [k, hexColor(colors[k], v)]));
  if (contrast(c.ink, c.paper) < 4.5 || contrast(c.ink, c.sheet) < 4.5) throw new ApiError('生成的主题正文对比度不足，请换一种描述再试。', 502);
  if (contrast(c.muted, c.paper) < 2.8) throw new ApiError('生成的主题弱化文字太浅，请换一种描述再试。', 502);
  const sheet2 = mix(c.sheet, c.paper, 0.55);
  const ink2 = mix(c.ink, c.paper, 0.78);
  const rule2 = mix(c.rule, c.paper, 0.55);
  return {
    name_zh: slice(str(raw.name_zh || '自定义主题'), 0, 40),
    description_zh: slice(str(raw.description_zh || ''), 0, 160),
    tokens: {
      paper: c.paper, sheet: c.sheet, sheet2, ink: c.ink, ink2, muted: c.muted, rule: c.rule, rule2,
      accent: c.accent, accentSoft: mix(c.accent, c.paper, 0.12), gold: c.gold,
      wrong: c.wrong, wrongSoft: mix(c.wrong, c.paper, 0.14), right: c.right, rightSoft: mix(c.right, c.paper, 0.14),
      stage: c.paper, stage2: c.sheet, stage3: sheet2, stageInk: c.ink, stageInk2: ink2, stageMuted: c.muted,
      stageLine: c.rule, wave: c.ink,
    },
  };
}

export async function generate(cfg, prompt) {
  prompt = String(prompt || '').trim();
  if (!prompt) throw new ApiError('先描述一下想要的主题。');
  const raw = await llm.completeJson(cfg, themeMessages(slice(prompt, 0, 500)), { temperature: 0.7, task: 'theme', timeout: 60 });
  return { theme: cleanTheme(raw) };
}
