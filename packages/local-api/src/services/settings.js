/**
 * Settings, the public settings shape and per-host API keys (mirror of core/settings.py).
 * The phone has one user and no environment variables: everything lives in rt.storage['config'].
 */
import { LEVELS, ERROR_TYPES } from '../content/prompts.js';
import * as config from '../core/config.js';
import { ApiError } from '../core/errors.js';
import { clone, float, int, isDict, round, slice, str } from '../core/py.js';
import { rt } from '../core/runtime.js';
import { Mutex } from '../db/database.js';
import * as asr from '../providers/asr.js';
import * as llm from '../providers/llm.js';
import * as tts from '../providers/tts.js';

export const STORAGE_KEY = 'config';
export const TTS_DEFAULT_VERSION = 2;
const lock = new Mutex();

/** Which saved key goes with a service address: its host name. */
export function keyScope(url) {
  try { return new URL(String(url ?? '')).hostname.toLowerCase(); } catch { return ''; }
}

export async function readSaved() {
  const saved = await rt.storage.get(STORAGE_KEY);
  return isDict(saved) ? saved : {};
}

/** Defaults merged with what was saved (pure, so it can be tested and reused by backup import). */
export function mergeConfig(saved) {
  const cfg = clone(config.DEFAULT_CONFIG);
  if (!saved || !Object.keys(saved).length) return cfg;
  const profile = { ...cfg.profile, ...(isDict(saved.profile) ? saved.profile : {}) };
  Object.assign(cfg, saved);
  cfg.profile = profile;
  if ((saved.tts_default ?? 1) < TTS_DEFAULT_VERSION) {
    if ((saved.tts_provider ?? 'browser') === 'browser') {
      for (const k of ['tts_provider', 'tts_base_url', 'tts_model', 'tts_female', 'tts_male', 'tts_coach']) {
        cfg[k] = config.DEFAULT_CONFIG[k];
      }
    }
    cfg.tts_default = TTS_DEFAULT_VERSION;
  }
  for (const [secret, [store, urlKey]] of Object.entries(config.KEY_STORES)) {
    let keys = saved[store];
    if (!isDict(keys)) {
      keys = {};
      const legacy = str(saved[secret] ?? '').trim();
      if (legacy) keys[keyScope(saved[urlKey] || config.DEFAULT_CONFIG[urlKey])] = legacy;
    }
    cfg[store] = Object.fromEntries(Object.entries(keys).filter(([, v]) => v).map(([k, v]) => [String(k), String(v)]));
    cfg[secret] = cfg[store][keyScope(cfg[urlKey])] ?? '';
  }
  return cfg;
}

export async function loadConfig() {
  return mergeConfig(await readSaved());
}

export async function saveConfig(cfg) {
  const out = Object.fromEntries(Object.entries(cfg).filter(([k]) => !config.SECRETS.includes(k)));
  await rt.storage.set(STORAGE_KEY, out);
}

/** True when the chosen AI voice can actually be called. */
export function ttsReady(cfg) {
  if (cfg.tts_provider === 'browser') return false;
  try { tts.apiKey(cfg); return true; } catch { return false; }
}

export function tagsActive(cfg) {
  const model = String(cfg.tts_model || '').toLowerCase();
  return cfg.tts_provider === 'elevenlabs' && Boolean(cfg.tts_tags) && (model.includes('v3') || model.includes('v4'));
}

export function publicConfig(cfg) {
  const out = Object.fromEntries(Object.entries(cfg).filter(([k]) => !config.SECRETS.includes(k) && !config.KEY_MAPS.has(k)));
  for (const name of config.SECRETS) {
    const key = cfg[name] || '';
    const chars = [...key];
    out[name + '_set'] = Boolean(key);
    out[name + '_hint'] = chars.length > 10 ? chars.slice(0, 3).join('') + '…' + chars.slice(-4).join('') : (key ? '已填写' : '');
    out[name + '_from_env'] = false;
  }
  out.presets = llm.PRESETS;
  out.tts_presets = tts.PRESETS;
  out.asr_presets = asr.PRESETS;
  out.asr_ready = asr.enabled(cfg) && Boolean(cfg.asr_api_key);
  out.tts_tags_active = tagsActive(cfg);
  out.tts_ready = ttsReady(cfg);
  out.error_types = ERROR_TYPES;
  return out;
}

const attempt = (fn, fallback) => { try { return fn(); } catch { return fallback; } };

/** Validate and normalise a settings dict in place (the body of update_config after merging). */
export function normalise(cfg, data) {
  if (!(cfg.provider in llm.PRESETS)) throw new ApiError('未知的服务商');
  if (!(cfg.tts_provider in tts.PRESETS)) throw new ApiError('未知的语音服务');
  if (!(cfg.asr_provider in asr.PRESETS)) throw new ApiError('未知的语音识别服务');
  if ('asr_provider' in data) {
    const preset = asr.PRESETS[cfg.asr_provider];
    if (!('asr_base_url' in data)) cfg.asr_base_url = preset.base_url;
    if (!('asr_model' in data)) cfg.asr_model = preset.model;
  }
  for (const [secret, [store, urlKey]] of Object.entries(config.KEY_STORES)) {
    const scope = keyScope(cfg[urlKey]);
    const keys = { ...(cfg[store] || {}) };
    const fresh = data[secret];
    if (typeof fresh === 'string' && fresh.trim()) keys[scope] = fresh.trim();
    if (data['clear_' + secret]) delete keys[scope];
    cfg[store] = keys;
    cfg[secret] = keys[scope] ?? '';
  }
  cfg.rate = attempt(() => Math.max(0.6, Math.min(1.4, float(cfg.rate || 1))), 1.0);
  for (const k of ['price_input', 'price_output']) {
    const raw = str(cfg[k] || '').trim();
    cfg[k] = raw ? attempt(() => Math.max(0.0, float(raw)), '') : '';
  }
  if (!['off', 'sometimes', 'always'].includes(cfg.listening_mode)) cfg.listening_mode = 'sometimes';
  if (!Object.hasOwn(LEVELS, cfg.level)) cfg.level = 'B1';
  if (!['paper', 'warm', 'ink', 'contrast', 'system', 'custom'].includes(cfg.theme)) cfg.theme = 'paper';
  for (const k of ['daily_work', 'daily_life']) cfg[k] = attempt(() => Math.max(0, Math.min(5, int(cfg[k]))), 3);
  cfg.plan_minutes = attempt(() => int(cfg.plan_minutes || 20), 20);
  if (![10, 20, 30].includes(cfg.plan_minutes)) cfg.plan_minutes = 20;
  for (const [key, fallback] of [['review_new_limit', 20], ['review_daily_limit', 50]]) {
    cfg[key] = attempt(() => Math.max(0, Math.min(500, int(cfg[key] ?? fallback))), fallback);
  }
  cfg.fsrs_target_retention = attempt(() => Math.max(0.75, Math.min(0.97, float(cfg.fsrs_target_retention ?? 0.9))), 0.9);
  cfg.budget_hard_stop = Boolean(cfg.budget_hard_stop);
  const days = attempt(() => int(cfg.recording_retention_days || 0), 0);
  cfg.recording_retention_days = config.RETENTION_CHOICES.includes(days) ? days : 0;
  for (const key of ['budget_daily', 'budget_monthly']) {
    const raw = str(cfg[key] || '').trim();
    cfg[key] = raw ? attempt(() => Math.max(0.0, round(float(raw), 2)), 0) : 0;
  }
  cfg.budget_alert_pct = attempt(() => Math.max(50, Math.min(100, int(cfg.budget_alert_pct ?? 80))), 80);
  if (cfg.daily_work + cfg.daily_life === 0) cfg.daily_work = 1;
  if (String(cfg.extra || '').trim()) {
    let ok = false;
    try { ok = isDict(JSON.parse(cfg.extra)); } catch { ok = false; }
    if (!ok) throw new ApiError('“额外请求参数”必须是 JSON 对象，例如 {"thinking": {"type": "disabled"}}');
  }
  return cfg;
}

/** Apply one settings POST, including per-host secrets, and return the public config. */
export async function updateConfig(data) {
  const release = await lock.lock();
  try {
    const cfg = await loadConfig();
    const allowed = new Set(Object.keys(config.DEFAULT_CONFIG));
    allowed.delete('profile');
    for (const s of config.SECRETS) allowed.delete(s);
    for (const m of config.KEY_MAPS) allowed.delete(m);
    for (const [k, v] of Object.entries(data || {})) {
      if (k === 'profile' && isDict(v)) {
        for (const [pk, pv] of Object.entries(v)) {
          if (pk in config.DEFAULT_CONFIG.profile) cfg.profile[pk] = slice(str(pv), 0, 300);
        }
      } else if (k === 'theme_custom' && isDict(v)) {
        cfg[k] = v;
      } else if (allowed.has(k)) {
        cfg[k] = v;
      }
    }
    normalise(cfg, data || {});
    await saveConfig(cfg);
    return publicConfig(await loadConfig());
  } finally {
    release();
  }
}

export async function testConnection(cfg) {
  const textValue = await llm.complete(cfg, [{ role: 'user', content: 'Reply with exactly: Ready.' }], {
    temperature: 0, task: 'test', timeout: 40,
  });
  return { ok: true, reply: slice(textValue.trim(), 0, 200), model: cfg.model };
}
