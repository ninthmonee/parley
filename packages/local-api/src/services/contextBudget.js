/** Token budgets and rolling summaries for long conversations (mirror of services/context_budget.py). */
import * as prompts from '../content/prompts.js';
import { int, slice } from '../core/py.js';
import { rt } from '../core/runtime.js';
import * as llm from '../providers/llm.js';

export const LIMITS = {
  roleplay: { max: 3600, keep: 2600, min_keep: 12 },
  debrief: { max: 6200, keep: 4200, min_keep: 16 },
  hint: { max: 2600, keep: 2200, min_keep: 10 },
};
export const CLIP_CHARS = 1000;

function clip(message) {
  const content = message.content || '';
  if (Array.from(content).length <= CLIP_CHARS) return message;
  return { ...message, content: slice(content, 0, CLIP_CHARS).trimEnd() + '…' };
}

export const messageTokens = message => llm.estimateTokens(message.content || '') + 6;
const sumTokens = list => list.reduce((n, m) => n + messageTokens(m), 0);

export function trimHistory(messages, maxTokens, keepTokens, minKeep) {
  messages = messages.map(clip);
  const total = sumTokens(messages);
  if (total <= maxTokens) return [[...messages], 0];
  let kept = 0;
  let tokensSoFar = 0;
  let split = messages.length;
  for (let index = messages.length - 1; index >= 0; index -= 1) {
    const size = messageTokens(messages[index]);
    if (kept >= minKeep && tokensSoFar + size > keepTokens) break;
    tokensSoFar += size;
    kept += 1;
    split = index;
  }
  return [messages.slice(split), messages.length - kept];
}

/** [recent messages, summary|null, info]. */
export async function prepareHistory(cfg, cid, conv, messages, purpose = 'roleplay', summarize = true) {
  const limits = LIMITS[purpose] ?? LIMITS.roleplay;
  const total = sumTokens(messages);
  if (total <= limits.max) {
    return [[...messages], null, {
      purpose, budget: limits.max, estimated_before: total, estimated_after: total, dropped: 0, summary_updated: false,
    }];
  }
  const [recent, dropped] = trimHistory(messages, limits.max, limits.keep, limits.min_keep);
  const older = messages.slice(0, dropped);
  let summary = String(conv.summary || '').trim();
  const upto = int(conv.summary_upto || 0);
  const fresh = older.filter(m => int(m.id || 0) > upto);
  let summaryUpdated = false;
  let summaryError = '';
  if (summarize && fresh.length) {
    try {
      summary = slice((await llm.complete(cfg, prompts.summaryMessages(summary, fresh), {
        temperature: 0.2, task: 'context_summary', model: cfg.analysis_model || null, timeout: 90,
        usage: { conversationId: cid },
      })).trim(), 0, 1400);
      if (summary) {
        await rt.db.run('UPDATE conversations SET summary=?, summary_upto=? WHERE id=?', [summary, int(older[older.length - 1].id), cid]);
        summaryUpdated = true;
      }
    } catch (err) {
      if (!(err instanceof llm.LLMError)) throw err;
      summaryError = err.message;
    }
  }
  return [recent, summary || null, {
    purpose, budget: limits.max, estimated_before: total, estimated_after: sumTokens(recent),
    dropped: older.length, summary_updated: summaryUpdated, summary_error: summaryError,
  }];
}
