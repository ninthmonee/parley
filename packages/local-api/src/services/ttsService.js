/** Speech synthesis with the cache and usage attribution (mirror of services/tts_service.py). */
import { ApiError } from '../core/errors.js';
import { int, slice } from '../core/py.js';
import { rt } from '../core/runtime.js';
import * as tts from '../providers/tts.js';
import { speakerFor } from './catalog.js';
import { loadConfig } from './settings.js';

function bodyText(data, key, limit = 1500) {
  const value = data[key] ?? '';
  if (typeof value !== 'string') throw new ApiError(`${key} 必须是文本`);
  const v = value.trim();
  if (!v) throw new ApiError(`${key} 不能为空`);
  return slice(v, 0, limit);
}

/** {path, mime, conversationId}. */
export async function synthesize(data, preview = false) {
  const cfg = await loadConfig();
  const text = bodyText(data, 'text', 1500);
  let cid = null;
  let speaker;
  if (preview) {
    const gender = data.gender === 'male' ? 'male' : 'female';
    speaker = { kind: 'partner', name: 'preview-' + gender, gender, role: 'a colleague', voice: 'Friendly, natural, mid-30s.' };
  } else if (data.conversation_id) {
    try { cid = int(data.conversation_id); } catch { throw new ApiError('conversation_id 不对'); }
    speaker = await speakerFor(rt.db, cid);
  } else {
    speaker = { kind: 'coach' };
  }
  const out = await tts.cached(cfg, text, speaker, { conversationId: cid });
  return { ...out, conversationId: cid };
}

export async function listVoices(cfg = null) {
  return tts.listVoices(cfg || await loadConfig());
}
