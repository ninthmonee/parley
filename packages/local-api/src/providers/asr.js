/** Speech-to-text through an OpenAI-compatible /audio/transcriptions endpoint (mirror of providers/asr.py). */
import { SpendGuard, UpstreamError } from '../core/errors.js';
import { slice } from '../core/py.js';
import { rt } from '../core/runtime.js';

export const PRESETS = {
  browser: { label: '系统自带语音识别', base_url: '', model: '' },
  siliconflow: { label: '硅基流动 SenseVoice（国内可用）', base_url: 'https://api.siliconflow.cn/v1', model: 'FunAudioLLM/SenseVoiceSmall' },
  openai: { label: 'OpenAI Whisper', base_url: 'https://api.openai.com/v1', model: 'whisper-1' },
  custom: { label: '其他 OpenAI 兼容接口', base_url: '', model: '' },
};

export const VERBATIM_PROMPT = 'Transcribe exactly what the speaker says, keeping any grammar mistakes, e.g. "I am agree, he go there yesterday."';
const EXTENSIONS = {
  'audio/webm': 'webm', 'audio/ogg': 'ogg', 'audio/mp4': 'm4a', 'audio/mpeg': 'mp3',
  'audio/wav': 'wav', 'audio/x-wav': 'wav', 'audio/aac': 'aac',
};
const TAGS = /<\|[^|>]*\|>/g; // SenseVoice language/emotion/event markers

export class ASRError extends UpstreamError {
  constructor(message) { super(message); this.name = 'ASRError'; }
}
export class ASRBudgetExceeded extends ASRError {
  get status() { return 402; }
  get code() { return 'budget_exceeded'; }
}

export const enabled = cfg => !['', 'browser'].includes(cfg.asr_provider ?? 'browser');

export function endpoint(cfg) {
  const preset = PRESETS[cfg.asr_provider] || {};
  const base = String(cfg.asr_base_url || preset.base_url || '').trim().replace(/\/+$/, '');
  if (!base) throw new ASRError('还没有填写语音识别服务的 API 地址。');
  return base + '/audio/transcriptions';
}

export function modelName(cfg) {
  const preset = PRESETS[cfg.asr_provider] || {};
  return String(cfg.asr_model || preset.model || '').trim();
}

function randomHex(n) {
  const bytes = new Uint8Array(n);
  globalThis.crypto.getRandomValues(bytes);
  return [...bytes].map(b => b.toString(16).padStart(2, '0')).join('');
}

export function multipart(fields, audio, mime) {
  const boundary = 'parley' + randomHex(16);
  const enc = new TextEncoder();
  const parts = [];
  for (const [name, value] of Object.entries(fields)) {
    parts.push(enc.encode(`--${boundary}\r\nContent-Disposition: form-data; name="${name}"\r\n\r\n${value}\r\n`));
  }
  const filename = 'speech.' + (EXTENSIONS[mime] || 'webm');
  parts.push(enc.encode(`--${boundary}\r\nContent-Disposition: form-data; name="file"; filename="${filename}"\r\nContent-Type: ${mime}\r\n\r\n`));
  parts.push(audio, enc.encode('\r\n'), enc.encode(`--${boundary}--\r\n`));
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
  let offset = 0;
  for (const p of parts) { out.set(p, offset); offset += p.length; }
  return [out, `multipart/form-data; boundary=${boundary}`];
}

export const cleanText = textValue => String(textValue ?? '').replace(TAGS, '').replace(/\s+/g, ' ').trim();

/** [text, latencyMs] for one recorded turn; audio is a Uint8Array. */
export async function transcribe(cfg, audio, mime, timeout = 60, signal = null) {
  if (!enabled(cfg)) throw new ASRError('当前使用系统自带的语音识别。');
  const key = String(cfg.asr_api_key || '').trim();
  if (!key) throw new ASRError('还没有填写语音识别服务的 API key。');
  const message = await SpendGuard.refusal(cfg, 'tts');
  if (message) throw new ASRBudgetExceeded(message);
  const fields = { model: modelName(cfg), response_format: 'json' };
  if (['openai', 'custom'].includes(cfg.asr_provider)) Object.assign(fields, { language: 'en', prompt: VERBATIM_PROMPT });
  const [body, contentType] = multipart(fields, audio, mime);
  const url = endpoint(cfg);
  const started = Date.now();
  let res;
  try {
    res = await rt.http.request(url, {
      method: 'POST', headers: { Authorization: `Bearer ${key}`, 'Content-Type': contentType }, body, timeout: timeout * 1000, signal,
    });
  } catch (err) {
    if (signal?.aborted) throw err;
    throw new ASRError(`连不上语音识别服务：${err?.name === 'AbortError' ? '超时' : (err?.message || err)}`);
  }
  const raw = new TextDecoder().decode(res.body);
  if (res.status >= 400) {
    if (res.status === 401 || res.status === 403) throw new ASRError('语音识别服务拒绝了 API key，请检查设置。');
    throw new ASRError(`语音识别失败（${res.status}）：${slice(raw, 0, 200)}`);
  }
  let payload;
  try { payload = JSON.parse(raw || '{}'); } catch { throw new ASRError('语音识别服务返回了无法解析的结果。'); }
  return [cleanText(payload?.text), Date.now() - started];
}
