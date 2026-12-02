/**
 * Human-sounding speech (mirror of providers/tts.py).
 *
 * Each character gets a stable voice picked by a CRC32 of their name, and
 * audio is cached in the file store under tts/, so replaying a line is free.
 */
import { SpendGuard, UpstreamError } from '../core/errors.js';
import { base64ToBytes, crc32, sha256Hex } from '../core/hash.js';
import { floatOr, pyJson, slice } from '../core/py.js';
import { rt } from '../core/runtime.js';

export const PRESETS = {
  browser: { label: '系统自带（免费，机械感较强）', base_url: '', model: '', female: '', male: '', coach: '' },
  elevenlabs: {
    label: 'ElevenLabs（最像真人，推荐）', base_url: 'https://api.elevenlabs.io', model: 'eleven_v3',
    female: 'EXAVITQu4vr4xnSDxMaL,FGY2WhTYpPnrIDTdsKH5,cgSgspJ2msm6clMCkdW9,XrExE9yKIg1WjnnlVkGX',
    male: 'JBFqnCBsd6RMkjVDRZzb,nPczCjzI2devNBz1zQrb,iP95p4xoKVk53GoZ742B,cjVigY5qzO86Huf0OWal',
    coach: 'EXAVITQu4vr4xnSDxMaL',
  },
  deepseek: {
    label: 'DeepSeek（和对话共用 key，便宜，只有一男一女）', base_url: 'https://api.deepseek.com', model: '',
    female: 'stella', male: 'tide', coach: 'stella',
  },
  openai: {
    label: 'OpenAI（可用指令控制语气，2027-01-06 停用）', base_url: 'https://api.openai.com/v1', model: 'gpt-4o-mini-tts',
    female: 'marin,coral,sage,shimmer', male: 'cedar,ash,ballad,verse', coach: 'marin',
  },
  siliconflow: {
    label: '硅基流动 CosyVoice', base_url: 'https://api.siliconflow.cn/v1', model: 'FunAudioLLM/CosyVoice2-0.5B',
    female: 'anna,bella,claire,diana', male: 'alex,benjamin,charles,david', coach: 'anna',
  },
  doubao: {
    label: '豆包语音 3.0（国内直连，表现力强）', base_url: 'https://voice.cn-beijing.volces.com',
    model: 'doubao-seed-tts-3.0',
    female: 'multi_female_jenny_v3_uranus_bigtts,multi_female_sarah_v3_uranus_bigtts,multi_female_lisa_v3_uranus_bigtts,multi_female_rachel_p1_v3_uranus_bigtts',
    male: 'multi_male_jamie_v3_uranus_bigtts,multi_male_michael_v3_uranus_bigtts,multi_male_marcus_v3_uranus_bigtts,multi_male_tim_v3_uranus_bigtts',
    coach: 'multi_female_jenny_v3_uranus_bigtts',
  },
  custom: { label: '其他 OpenAI 兼容语音服务', base_url: '', model: '', female: '', male: '', coach: '' },
};

export const FEMALE_NAMES = new Set(`anna amy alice ashley beth bella chloe claire dana diana elena emily emma grace hannah jenny jess jessica
julia karen kate laura lily linda lisa maria mary megan mia nancy natalie nina olivia priya rachel rose sara sarah sophie
susan taylor tina valerie vanessa zoe hailey kim nicole monica michelle angela`.split(/\s+/));

const TAG = /\[(?:[a-z][a-z \-]{1,24})\]\s*/gi;
export const CACHE_DIR = 'tts';
export const CACHE_LIMIT = 500;

export class TTSError extends UpstreamError {
  constructor(message) { super(message); this.name = 'TTSError'; }
}
export class TTSBudgetExceeded extends TTSError {
  get status() { return 402; }
  get code() { return 'budget_exceeded'; }
}

/** Usage recorder installed by services/usage.js: (event, meta) => Promise|void. */
export const usageRecorder = { record: null };

async function report(cfg, textValue, meta) {
  if (!usageRecorder.record) return;
  try {
    await usageRecorder.record({
      kind: 'tts', task: 'tts', provider: cfg.tts_provider || '', model: cfg.tts_model || '',
      chars: [...stripTags(textValue)].length,
    }, meta || {});
  } catch {
    // never break playback over bookkeeping
  }
}

export const stripTags = textValue => String(textValue || '').replace(TAG, '').trim();
export const guessGender = name => (FEMALE_NAMES.has(String(name || '').trim().toLowerCase()) ? 'female' : 'male');

const split = value => String(value || '').split(',').map(v => v.trim()).filter(Boolean);

function pool(cfg, gender) {
  const voices = split(gender === 'female' ? cfg.tts_female : cfg.tts_male);
  return voices.length ? voices : split(cfg.tts_female || cfg.tts_male);
}

/** speaker: {kind: 'partner', name, gender, ...} or {kind: 'coach'}. */
export function pickVoice(cfg, speaker) {
  if (speaker.kind === 'coach') {
    const coach = String(cfg.tts_coach || '').trim();
    if (coach) return coach;
    speaker = { name: 'coach', gender: 'female' };
  }
  const gender = ['female', 'male'].includes(speaker.gender) ? speaker.gender : guessGender(speaker.name);
  const voices = pool(cfg, gender);
  if (!voices.length) throw new TTSError('还没有配置音色。请在设置的“语音”里填写或加载音色。');
  return voices[crc32(String(speaker.name || '').toLowerCase()) % voices.length];
}

export function instructions(speaker) {
  if (speaker.kind === 'coach') {
    return 'Speak like a friendly American English teacher modelling a phrase for a learner: clear, warm, '
      + 'natural intonation, normal conversational pace, no exaggeration.';
  }
  const desc = speaker.voice || '';
  return `You are ${speaker.name ?? 'someone'}, ${speaker.role ?? ''}, talking in a real, unscripted conversation. `
    + `${desc} Sound like a real person, not a narrator or an assistant: natural rhythm, small pauses, `
    + 'relaxed contractions, intonation that follows the meaning and emotion of the words. '
    + 'Native American English accent unless the description says otherwise.';
}

const HINTS = {
  401: 'API key 无效。', 402: '余额不足。', 404: '地址、模型或音色不存在。', 422: '参数不被接受（检查模型和音色）。',
  429: '请求太频繁或额度用尽。',
};

async function post(url, body, headers, { timeout = 60, label = '语音服务', hints = HINTS } = {}) {
  let res;
  try {
    res = await rt.http.request(url, {
      method: 'POST', headers: { 'Content-Type': 'application/json', ...headers }, body: JSON.stringify(body), timeout: timeout * 1000,
    });
  } catch (err) {
    if (err?.name === 'AbortError') throw new TTSError(`${label}响应超时。`);
    throw new TTSError(`连不上${label}：${err?.message || err}`);
  }
  if (res.status >= 400) {
    const detail = slice(new TextDecoder().decode(res.body), 0, label === '语音服务' ? 300 : 400);
    throw new TTSError(`${label}返回 ${res.status}。${hints[res.status] ?? ''} ${detail}`.trim());
  }
  return [res.body, res.headers['content-type'] || 'audio/mpeg'];
}

function hostname(url) {
  try { return new URL(String(url || '')).hostname || null; } catch { return null; }
}

export function apiKey(cfg) {
  let key = String(cfg.tts_api_key || '').trim();
  if (!key) {
    // Reuse the chat key when both point at the same service.
    const chatHost = hostname(cfg.base_url);
    if (chatHost && chatHost === hostname(cfg.tts_base_url)) key = String(cfg.api_key || '').trim();
  }
  if (!key) throw new TTSError('还没有填写语音服务的 API key。');
  return key;
}

const rstripSlash = s => String(s).replace(/\/+$/, '');

/** [audio bytes, mime] straight from the provider. */
export async function synthesize(cfg, textValue, speaker) {
  const provider = cfg.tts_provider ?? 'browser';
  if (provider === 'browser') throw new TTSError('当前使用系统自带语音。');
  const message = await SpendGuard.refusal(cfg, 'tts');
  if (message) throw new TTSBudgetExceeded(message);
  const rate = floatOr(cfg.rate || 1.0, 1.0);
  const model = String(cfg.tts_model || '').trim();
  let voice = pickVoice(cfg, speaker);
  if (provider === 'elevenlabs') {
    if (!cfg.tts_tags) textValue = stripTags(textValue);
    const base = rstripSlash(cfg.tts_base_url || 'https://api.elevenlabs.io');
    const body = { text: textValue, model_id: model || 'eleven_v3' };
    body.voice_settings = body.model_id.includes('v3') ? { stability: 0.5 } : {
      stability: 0.4, similarity_boost: 0.75, style: 0.25, use_speaker_boost: true, speed: Math.max(0.7, Math.min(1.2, rate)),
    };
    return post(`${base}/v1/text-to-speech/${voice}?output_format=mp3_44100_128`, body, { 'xi-api-key': apiKey(cfg) });
  }
  textValue = stripTags(textValue);
  if (provider === 'deepseek') {
    const base = rstripSlash(cfg.tts_base_url || 'https://api.deepseek.com');
    return post(`${base}/v1/tools/tts`, { text: textValue, voice_id: voice, format: 'wav', filter_markdown: false },
      { Authorization: 'Bearer ' + apiKey(cfg) });
  }
  if (provider === 'doubao') return doubao(cfg, textValue, speaker, voice, model, rate);
  const base = rstripSlash(String(cfg.tts_base_url || '').trim());
  if (!base) throw new TTSError('还没有填写语音服务的 API 地址。');
  const url = base.endsWith('/audio/speech') ? base : base + '/audio/speech';
  if (!voice.includes(':') && provider === 'siliconflow') voice = `${model}:${voice}`;
  const body = { model, input: textValue, voice, response_format: 'mp3' };
  if (model.includes('gpt-4o') && model.includes('tts')) body.instructions = instructions(speaker);
  if (Math.abs(rate - 1.0) > 0.01) body.speed = rate;
  return post(url, body, { Authorization: 'Bearer ' + apiKey(cfg) });
}

const DOUBAO_HINTS = {
  401: 'API key 无效或未开通豆包语音。', 403: '没有权限使用这个音色或模型。',
  404: '音色 ID 或地址不对。', 429: '请求太频繁或额度用尽。',
};

/** Doubao Seed TTS 3.0 streams newline-delimited JSON events with base64 audio chunks. */
async function doubao(cfg, textValue, speaker, voice, model, rate) {
  const base = rstripSlash(cfg.tts_base_url || 'https://voice.cn-beijing.volces.com');
  const url = `${base}/api/v3/text-to-speech/${encodeURIComponent(voice)}/streaming`;
  const settings = { speed: Math.max(0.5, Math.min(2.0, rate)) };
  const instruction = instructions(speaker);
  if (instruction) settings.instructions = [slice(instruction, 0, 600)];
  const body = { text: textValue, model_id: model || 'doubao-seed-tts-3.0', enable_subtitle: false, voice_settings: settings };
  const [raw, mime] = await post(url, body, { 'X-Api-Key': apiKey(cfg) }, { timeout: 90, label: '豆包语音', hints: DOUBAO_HINTS });
  if (mime.startsWith('audio/')) return [raw, mime];
  const chunks = [];
  for (const line of new TextDecoder().decode(raw).split(/\r?\n/)) {
    if (!line.trim()) continue;
    let frame;
    try { frame = JSON.parse(line); } catch { continue; }
    if (frame.event === 'audio' && frame.audio) chunks.push(base64ToBytes(frame.audio));
    else if (frame.event === 'error') throw new TTSError('豆包语音合成失败：' + slice(String(JSON.stringify(frame.error || frame)), 0, 300));
  }
  if (!chunks.length) throw new TTSError('豆包语音没有返回音频，请检查音色 ID 和账号权限。');
  const out = new Uint8Array(chunks.reduce((n, c) => n + c.length, 0));
  let offset = 0;
  for (const c of chunks) { out.set(c, offset); offset += c.length; }
  return [out, 'audio/mpeg'];
}

/**
 * {path, mime, cached}: identical requests are served from the file store.
 * `meta` is passed to the usage recorder ({conversationId}).
 */
export async function cached(cfg, textValue, speaker, meta = null) {
  const voice = pickVoice(cfg, speaker);
  const model = cfg.tts_model || '';
  const ident = pyJson([cfg.tts_provider ?? null, cfg.tts_base_url ?? null, model, voice, cfg.rate ?? null,
    Boolean(cfg.tts_tags), (cfg.tts_provider === 'doubao' || model.includes('gpt-4o')) ? instructions(speaker) : '', textValue]);
  const stem = (await sha256Hex(ident)).slice(0, 32);
  for (const [ext, kind] of [['.mp3', 'audio/mpeg'], ['.wav', 'audio/wav']]) {
    const path = `${CACHE_DIR}/${stem}${ext}`;
    if (await rt.files.exists(path)) return { path, mime: kind, cached: true };
  }
  const [audio, mime] = await synthesize(cfg, textValue, speaker);
  await report(cfg, textValue, meta);
  if (!audio || !audio.length) throw new TTSError('语音服务返回了空音频。');
  if (!mime.startsWith('audio/')) throw new TTSError('语音服务返回的不是音频：' + new TextDecoder().decode(audio.subarray(0, 200)));
  const path = `${CACHE_DIR}/${stem}${mime.includes('wav') ? '.wav' : '.mp3'}`;
  await rt.files.write(path, audio);
  try {
    const files = (await rt.files.list(CACHE_DIR)).filter(f => /\.(mp3|wav)$/.test(f.name))
      .sort((a, b) => (b.mtime || 0) - (a.mtime || 0));
    for (const old of files.slice(CACHE_LIMIT)) await rt.files.remove(`${CACHE_DIR}/${old.name}`);
  } catch {
    // pruning is best effort
  }
  return { path, mime, cached: false };
}

/** Voices in the user's ElevenLabs account, split by gender. */
export async function listVoices(cfg) {
  if (cfg.tts_provider !== 'elevenlabs') {
    const preset = PRESETS[cfg.tts_provider] || {};
    return { female: preset.female ?? '', male: preset.male ?? '', voices: [] };
  }
  const base = rstripSlash(cfg.tts_base_url || 'https://api.elevenlabs.io');
  let res;
  try {
    res = await rt.http.request(base + '/v1/voices', { headers: { 'xi-api-key': apiKey(cfg) }, timeout: 30000 });
  } catch (err) {
    throw new TTSError(`读取音色失败：${err?.message || err}`);
  }
  const raw = new TextDecoder().decode(res.body);
  if (res.status >= 400) throw new TTSError(`读取音色失败（${res.status}）：${slice(raw, 0, 200)}`);
  let data;
  try { data = JSON.parse(raw); } catch (err) { throw new TTSError(`读取音色失败：${err.message}`); }
  const voices = (data.voices || []).map(v => {
    const labels = v.labels || {};
    return {
      id: v.voice_id, name: v.name, gender: String(labels.gender || '').toLowerCase(),
      accent: labels.accent || '', age: labels.age || '', description: labels.description || labels.descriptive || '',
    };
  });
  let english = voices.filter(v => v.accent.toLowerCase().includes('american') || v.accent.toLowerCase().includes('british') || !v.accent);
  if (!english.length) english = voices;
  const female = english.filter(v => v.gender === 'female').map(v => v.id).slice(0, 8);
  const male = english.filter(v => v.gender === 'male').map(v => v.id).slice(0, 8);
  return { female: female.join(','), male: male.join(','), voices };
}
