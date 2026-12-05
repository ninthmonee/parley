/** Private speech recordings and speaking stats (mirror of services/speech.py). */
import { ApiError } from '../core/errors.js';
import { base64ToBytes } from '../core/hash.js';
import { floatOr, int, intOr, isDict, round, slice } from '../core/py.js';
import { rt } from '../core/runtime.js';
import { addSeconds, now } from '../core/time.js';
import * as asr from '../providers/asr.js';
import { loadConfig } from './settings.js';
import { recordUsage } from './usage.js';

export const MAX_AUDIO_BYTES = 8 * 1024 * 1024;
export const MAX_TRANSCRIPT = 4000;
export const AUDIO_TYPES = {
  'audio/webm': '.webm', 'audio/ogg': '.ogg', 'audio/mp4': '.m4a', 'audio/mpeg': '.mp3',
  'audio/wav': '.wav', 'audio/x-wav': '.wav', 'audio/aac': '.aac',
};
const FILLER_RE = /\b(?:um+|uh+|erm?|hmm+|you know|i mean|sort of|kind of)\b/gi;
export const SPEECH_DIR = 'speech';

const clampInt = (value, lo, hi, fallback = 0) => { try { return Math.max(lo, Math.min(hi, int(value))); } catch { return fallback; } };
const cleanText = (value, limit = MAX_TRANSCRIPT) => slice(String(value ?? '').trim(), 0, limit);

export function normaliseMime(value) {
  const mime = cleanText(value, 80).toLowerCase().split(';', 1)[0];
  if (!(mime in AUDIO_TYPES)) throw new ApiError('不支持的录音格式');
  return mime;
}

export function decodeAudio(value) {
  if (typeof value !== 'string' || !value.trim()) throw new ApiError('录音不能为空');
  if (!/^[A-Za-z0-9+/]*={0,2}$/.test(value) || value.length % 4 !== 0) throw new ApiError('录音数据无效');
  let audio;
  try { audio = base64ToBytes(value); } catch { throw new ApiError('录音数据无效'); }
  if (!audio.length) throw new ApiError('录音不能为空');
  if (audio.length > MAX_AUDIO_BYTES) throw new ApiError('录音太大，请控制在 8MB 以内');
  return audio;
}

export function speechView(row) {
  if (!row) return null;
  return {
    id: row.id, message_id: row.message_id, conversation_id: row.conversation_id,
    duration_ms: int(row.duration_ms || 0), transcript: row.transcript || '',
    words: int(row.words || 0), wpm: round(floatOr(row.wpm || 0, 0), 1),
    pauses: int(row.pauses || 0), fillers: int(row.fillers || 0), created_at: row.created_at,
    audio_url: row.audio_path ? `/api/speech/${row.id}/audio` : null,
  };
}

function randomHex(n) {
  const bytes = new Uint8Array(n);
  globalThis.crypto.getRandomValues(bytes);
  return [...bytes].map(b => b.toString(16).padStart(2, '0')).join('');
}

export async function saveSpeech(messageId, payload) {
  payload = isDict(payload) ? payload : {};
  const mime = normaliseMime(payload.mime || 'audio/webm');
  const audio = decodeAudio(payload.audio_base64);
  const durationMs = clampInt(payload.duration_ms, 300, 600000, 0);
  if (!durationMs) throw new ApiError('录音时长无效');
  const transcript = cleanText(payload.transcript);
  const words = (transcript.match(/[A-Za-z']+/g) || []).length;
  let wpm = durationMs && words ? round(words * 60000 / durationMs, 1) : 0;
  wpm = Math.max(0, Math.min(400, wpm));
  const pauses = clampInt(payload.pauses, 0, 200, 0);
  const fillers = (transcript.match(FILLER_RE) || []).length;
  const mid = intOr(messageId || 0, 0);
  const message = await rt.db.get('SELECT id, role, conversation_id FROM messages WHERE id=?', [mid]);
  if (!message || message.role !== 'user') throw new ApiError('消息不存在', 404);
  const old = await rt.db.get('SELECT audio_path FROM speech_attempts WHERE message_id=?', [messageId]);
  const filename = randomHex(16) + AUDIO_TYPES[mime];
  await rt.files.write(`${SPEECH_DIR}/${filename}`, audio);
  try {
    await rt.db.run(
      `INSERT OR REPLACE INTO speech_attempts(message_id, conversation_id, audio_path, mime, duration_ms,
       transcript, words, wpm, pauses, fillers, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)`,
      [messageId, message.conversation_id, filename, mime, durationMs, transcript, words, wpm, pauses, fillers, now()],
    );
  } catch (err) {
    await rt.files.remove(`${SPEECH_DIR}/${filename}`);
    throw err;
  }
  if (old && old.audio_path && old.audio_path !== filename) await rt.files.remove(`${SPEECH_DIR}/${old.audio_path}`);
  const view = speechView(await rt.db.get('SELECT * FROM speech_attempts WHERE message_id=?', [messageId]));
  await purgeExpired();
  return view;
}

const safeName = name => /^[0-9a-f]+\.[a-z0-9]+$/.test(String(name || ''));

/** {path, mime} of one recording in the file store. */
export async function audioFile(speechId) {
  const row = await rt.db.get('SELECT * FROM speech_attempts WHERE id=?', [intOr(speechId || 0, 0)]);
  if (!row) throw new ApiError('录音不存在', 404);
  if (!row.audio_path) throw new ApiError('这条录音已删除', 404);
  const path = `${SPEECH_DIR}/${row.audio_path}`;
  if (!safeName(row.audio_path) || !(await rt.files.exists(path))) throw new ApiError('录音不存在', 404);
  return { path, mime: row.mime };
}

async function removeAudio(rows) {
  let removed = 0;
  for (const row of rows) {
    if (row.audio_path) {
      if (safeName(row.audio_path)) {
        await rt.files.remove(`${SPEECH_DIR}/${row.audio_path}`);
        removed += 1;
      }
    }
    await rt.db.run("UPDATE speech_attempts SET audio_path='' WHERE id=?", [row.id]);
  }
  return removed;
}

export async function recordingsSummary() {
  const cfg = await loadConfig();
  const rows = await rt.db.all("SELECT audio_path FROM speech_attempts WHERE audio_path<>''");
  let size = 0;
  for (const row of rows) {
    try { size += await rt.files.size(`${SPEECH_DIR}/${row.audio_path}`); } catch { /* missing file */ }
  }
  return { count: rows.length, bytes: size, retention_days: int(cfg.recording_retention_days || 0) };
}

export async function deleteRecording(speechId) {
  const row = await rt.db.get('SELECT id, audio_path FROM speech_attempts WHERE id=?', [intOr(speechId || 0, 0)]);
  if (!row) throw new ApiError('录音不存在', 404);
  await removeAudio([row]);
  return { deleted: true };
}

export async function clearRecordings() {
  const rows = await rt.db.all("SELECT id, audio_path FROM speech_attempts WHERE audio_path<>''");
  const removed = await removeAudio(rows);
  const exts = new Set([...Object.values(AUDIO_TYPES), '.tmp']);
  for (const f of await rt.files.list(SPEECH_DIR).catch(() => [])) {
    const dot = f.name.lastIndexOf('.');
    if (dot >= 0 && exts.has(f.name.slice(dot))) await rt.files.remove(`${SPEECH_DIR}/${f.name}`);
  }
  return { deleted: removed };
}

export async function purgeExpired(retentionDays = null) {
  if (retentionDays === null) retentionDays = int((await loadConfig()).recording_retention_days || 0);
  if (retentionDays <= 0) return 0;
  const cutoff = addSeconds(now(), -retentionDays * 86400);
  const rows = await rt.db.all("SELECT id, audio_path FROM speech_attempts WHERE audio_path<>'' AND created_at<?", [cutoff]);
  return removeAudio(rows);
}

/** Text of one recorded turn via the configured transcription service. */
export async function transcribe(payload, { signal = null } = {}) {
  payload = isDict(payload) ? payload : {};
  const mime = normaliseMime(payload.mime || 'audio/webm');
  const audio = decodeAudio(payload.audio_base64);
  const cfg = await loadConfig();
  let status = 'ok';
  let latency = 0;
  let textValue;
  try {
    [textValue, latency] = await asr.transcribe(cfg, audio, mime, 60, signal);
  } catch (err) {
    status = signal?.aborted ? null : (err instanceof asr.ASRBudgetExceeded ? null : (err instanceof asr.ASRError ? 'error' : 'ok'));
    throw err;
  } finally {
    if (status && asr.enabled(cfg)) {
      await recordUsage({
        kind: 'llm', task: 'asr', provider: cfg.asr_provider, model: asr.modelName(cfg),
        latency_ms: latency, status, estimated: true,
      });
    }
  }
  if (!textValue) throw new ApiError('没有听清，请再说一次。', 422);
  return { text: textValue };
}
