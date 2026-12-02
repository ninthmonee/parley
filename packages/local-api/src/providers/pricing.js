/**
 * Reference prices for model usage (mirror of providers/pricing.py).
 * CNY per one million tokens; the settings page can override them.
 */
import { float, int, round, str } from '../core/py.js';

export const PRICE_NOTE = '费用按公开参考价估算（人民币 / 百万 token），不含缓存折扣；可在设置里改单价。';
export const TTS_PRICE_NOTE = '语音费用按公开参考价估算（人民币 / 百万字符），只统计实际合成、命中缓存的播放不计费。';

const TTS_PRICES = {
  doubao: [['doubao-seed-tts-3.0', 133.4], ['3.0', 133.4], ['2.0', 300.0], ['', 300.0]],
  elevenlabs: [['', 1310.0]],
};

const PRICES = {
  demo: [['', 0.0, 0.0]],
  deepseek: [['reasoner', 4.0, 16.0], ['', 2.0, 3.0]],
  openai: [
    ['gpt-4o-mini', 1.08, 4.32], ['gpt-4.1-nano', 0.72, 2.88], ['gpt-4.1-mini', 2.88, 11.52],
    ['gpt-4.1', 14.4, 57.6], ['gpt-4o', 18.0, 72.0], ['o3-mini', 7.92, 31.68], ['o1', 108.0, 432.0], ['', 18.0, 72.0],
  ],
  qwen: [['qwen-turbo', 0.3, 0.6], ['qwen-plus', 0.8, 2.0], ['qwen-max', 2.4, 9.6], ['', 0.8, 2.0]],
  moonshot: [['kimi-k2', 4.0, 16.0], ['', 8.0, 8.0]],
  zhipu: [['glm-4-flash', 0.0, 0.0], ['glm-4-air', 0.5, 0.5], ['glm-4-plus', 5.0, 5.0], ['', 5.0, 5.0]],
  siliconflow: [['deepseek', 2.0, 8.0], ['qwen', 0.7, 2.8], ['', 2.0, 8.0]],
  openrouter: [['deepseek', 1.94, 7.92], ['', 14.4, 57.6]],
};

function custom(cfg) {
  let inp; let out;
  try {
    inp = float(str(cfg.price_input || '').trim());
    out = float(str(cfg.price_output || '').trim());
  } catch {
    return null;
  }
  if (inp < 0 || out < 0) return null;
  return [inp, out];
}

/** {input, output, priced, source} for one provider/model pair. */
export function resolve(cfg, provider, model) {
  const c = custom(cfg);
  if (c) return { input: c[0], output: c[1], priced: true, source: '自定义单价' };
  const name = String(model || '').toLowerCase();
  for (const [needle, inp, out] of PRICES[String(provider || '').toLowerCase()] || []) {
    if (name.includes(needle)) return { input: inp, output: out, priced: true, source: '内置参考价' };
  }
  return { input: null, output: null, priced: false, source: '未定价' };
}

/** [cost in CNY or null, price info]. */
export function cost(cfg, provider, model, promptTokens, completionTokens) {
  const price = resolve(cfg, provider, model);
  if (!price.priced) return [null, price];
  const amount = (int(promptTokens || 0) / 1_000_000) * price.input + (int(completionTokens || 0) / 1_000_000) * price.output;
  return [round(amount, 8), price];
}

/** [cost in CNY or null, price info] for one speech synthesis call. */
export function ttsCost(cfg, provider, model, chars) {
  const name = String(model || '').toLowerCase();
  for (const [needle, rate] of TTS_PRICES[String(provider || '').toLowerCase()] || []) {
    if (name.includes(needle)) {
      return [round((int(chars || 0) / 1_000_000) * rate, 8), { rate, priced: true, source: '内置参考价' }];
    }
  }
  return [null, { rate: null, priced: false, source: '未定价' }];
}
