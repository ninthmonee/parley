"""Token budgets and rolling summaries for long conversations."""

from parley.content import prompts
from parley.db.connection import connect
from parley.providers import llm
from parley.services.usage import record_usage

LIMITS = {
    'roleplay': {'max': 3600, 'keep': 2600, 'min_keep': 12},
    'debrief': {'max': 6200, 'keep': 4200, 'min_keep': 16},
    'hint': {'max': 2600, 'keep': 2200, 'min_keep': 10},
}
CLIP_CHARS = 1000


def _clip(message):
    content = message.get('content') or ''
    if len(content) <= CLIP_CHARS:
        return message
    return {**message, 'content': content[:CLIP_CHARS].rstrip() + '…'}


def message_tokens(message):
    return llm.estimate_tokens(message.get('content') or '') + 6


def trim_history(messages, max_tokens, keep_tokens, min_keep):
    """Return the newest messages that fit while retaining at least ``min_keep``."""
    messages = [_clip(message) for message in messages]
    total = sum(message_tokens(message) for message in messages)
    if total <= max_tokens:
        return list(messages), 0
    kept, tokens, split = 0, 0, len(messages)
    for index in range(len(messages) - 1, -1, -1):
        size = message_tokens(messages[index])
        if kept >= min_keep and tokens + size > keep_tokens:
            break
        tokens += size
        kept += 1
        split = index
    return list(messages[split:]), len(messages) - kept


def prepare_history(cfg, cid, conv, messages, purpose='roleplay', summarize=True):
    """Fit conversation history into a token budget, updating a cached summary."""
    limits = LIMITS.get(purpose, LIMITS['roleplay'])
    total = sum(message_tokens(message) for message in messages)
    if total <= limits['max']:
        return list(messages), None, {
            'purpose': purpose, 'budget': limits['max'], 'estimated_before': total,
            'estimated_after': total, 'dropped': 0, 'summary_updated': False,
        }

    recent, dropped = trim_history(
        messages, limits['max'], limits['keep'], limits['min_keep']
    )
    older = messages[:dropped]
    summary = (conv.get('summary') or '').strip()
    upto = int(conv.get('summary_upto') or 0)
    fresh = [message for message in older if int(message.get('id') or 0) > upto]
    summary_updated = False
    summary_error = ''
    if summarize and fresh:
        try:
            with llm.capture_usage(lambda event: record_usage(event, cid)):
                summary = llm.complete(
                    cfg,
                    prompts.summary_messages(summary, fresh),
                    temperature=0.2,
                    task='context_summary',
                    model=cfg.get('analysis_model') or None,
                    timeout=90,
                ).strip()[:1400]
            if summary:
                with connect() as db:
                    db.execute(
                        'UPDATE conversations SET summary=?, summary_upto=? WHERE id=?',
                        (summary, int(older[-1]['id']), cid),
                    )
                summary_updated = True
        except (llm.LLMError, OSError, ValueError) as err:
            summary_error = str(err)

    after = sum(message_tokens(message) for message in recent)
    return recent, summary or None, {
        'purpose': purpose,
        'budget': limits['max'],
        'estimated_before': total,
        'estimated_after': after,
        'dropped': len(older),
        'summary_updated': summary_updated,
        'summary_error': summary_error,
    }
