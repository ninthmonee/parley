"""Prompts used to fill missing practice fields on older notebook cards."""
from __future__ import annotations

import re
import unicodedata

from parley.content.prompts import ERROR_TYPES


ENRICH_SCHEMA = '''{
  "prompt_zh": "a new Chinese sentence that asks the learner to use the same rule",
  "answer": "the primary natural English answer",
  "answers": ["primary answer", "another natural answer"],
  "situation_zh": "a concrete Chinese situation that asks for the same rule without revealing the answer"
}'''


def _text(value, limit=400):
    return value.strip()[:limit] if isinstance(value, str) else ''


def _primary_text(data, entry_type):
    if not isinstance(data, dict):
        return ''
    if entry_type == 'word':
        keys = ('headword', 'word', 'en', 'term', 'answer', 'corrected', 'text', 'original')
    else:
        keys = ('corrected', 'answer', 'en', 'text', 'original', 'word')
    for key in keys:
        value = _text(data.get(key))
        if value:
            return value
    return ''


def enrich_messages(item):
    """Build a single prompt that fills only the missing practice fields."""
    data = item.get('data') if isinstance(item.get('data'), dict) else {}
    entry_type = item.get('entry_type') or ('word' if data.get('word') else 'sentence')
    original = _text(data.get('original'))
    corrected = _text(data.get('corrected')) or _primary_text(data, entry_type)
    explanation = _text(data.get('explanation_zh') or data.get('explanation'))
    error_type = data.get('type') or ''
    type_zh = ERROR_TYPES.get(error_type, '')

    if entry_type == 'word':
        target = _primary_text(data, 'word')
        task = (
            f'English word: "{target}". '
            f'Chinese meaning: "{_text(data.get("meaning_zh") or data.get("zh"))}".'
        )
        instruction = (
            'Write one Chinese prompt that asks the learner to produce this word, '
            '2-3 accepted English forms of the word, and one concrete Chinese situation '
            'where the learner would need to say it.'
        )
    else:
        task = (
            f'The learner previously wrote: "{original}".\n'
            f'The corrected version is: "{corrected}".\n'
            f'Error type: {type_zh or error_type or "grammar"}.\n'
            f'Explanation: "{explanation}".'
        )
        instruction = (
            'Write one NEW Chinese sentence that requires the same corrected grammar or usage. '
            'Write 2-3 distinct natural English answers (the primary one first). '
            'Write one concrete Chinese situation that asks the learner to say something '
            'using the same rule. The situation must not contain or reveal any English answer.'
        )

    system = (
        'You create short retrieval-practice cards for a Chinese learner of English. '
        'Return JSON only, with exactly the requested keys. Do not add prose or code fences.'
    )
    user = f'''{task}

{instruction}

Schema:
{ENRICH_SCHEMA}'''
    return [
        {'role': 'system', 'content': system},
        {'role': 'user', 'content': user},
    ]


def _normalize(value):
    text = value if isinstance(value, str) else ''
    text = unicodedata.normalize('NFKC', text)
    text = text.replace('\u2019', "'").replace('\u2018', "'").replace('`', "'")
    value = ' '.join(text.split()).lower()
    return re.sub(r"[^a-z0-9']+", ' ', value).strip()


def clean_enrich(raw):
    """Keep the safe, expected fields from a model response."""
    raw = raw if isinstance(raw, dict) else {}
    answers = []
    seen = set()
    candidates = raw.get('answers')
    if isinstance(candidates, str):
        candidates = [candidates]
    candidates = candidates if isinstance(candidates, (list, tuple)) else []
    for value in list(candidates) + [raw.get('answer')]:
        text = _text(value, 300)
        key = _normalize(text)
        if text and key and key not in seen:
            seen.add(key)
            answers.append(text)
    return {
        'prompt_zh': _text(raw.get('prompt_zh'), 300),
        'answer': answers[0] if answers else '',
        'answers': answers[:3],
        'situation_zh': _text(raw.get('situation_zh'), 300),
    }
