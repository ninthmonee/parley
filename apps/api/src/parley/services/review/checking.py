"""Checking one answer against a card, fully locally (no model calls)."""
from __future__ import annotations


from parley.core.errors import ApiError
from parley.db.connection import connect
from parley.services.catalog import item_row

from .cards import (
    _best_meaning_result,
    _cloze,
    _cloze_result,
    _meaning_values,
    _sentence_answers,
    _sentence_reference,
    _word_example,
    _word_fill,
    _word_form,
    _word_mode,
    _word_use_result,
    infer_entry_type,
)
from .matching import (
    _best_sentence_result,
    _result,
    _text,
    _tokens,
    _word_result,
    normalize_text,
)


def check(cfg=None, data=None):
    """Check one learner answer deterministically (no provider call)."""
    if data is None:
        data = cfg if isinstance(cfg, dict) else {}
    data = data or {}
    with connect() as db:
        row = db.execute(
            'SELECT * FROM items WHERE id=? AND deleted=0', (int(data.get('id') or 0),)
        ).fetchone()
    if not row:
        raise ApiError('条目不存在', 404)
    item = item_row(row)
    answer = data.get('answer', '')
    if not isinstance(answer, str):
        raise ApiError('answer 必须是文本')
    answer = answer.strip()[:600]
    if not answer:
        raise ApiError('answer 不能为空')

    entry_type = item.get('entry_type') or infer_entry_type(item.get('data'))
    if entry_type == 'word':
        data = item.get('data') if isinstance(item.get('data'), dict) else {}
        mode = str(data.get('mode') or '')
        if mode not in ('recognize', 'fill', 'produce', 'use'):
            mode = _word_mode(item)
        if mode == 'recognize':
            result = _best_meaning_result(answer, _meaning_values(data))
            reference = result['better']
            headword = _word_form(data)
            if normalize_text(answer) == normalize_text(headword):
                result = _result(
                    'wrong', '这是英文词形，试着说出中文意思。', reference,
                    [], [], [headword], 0.2,
                )
        elif mode == 'fill':
            prompt, target = _word_fill(data)
            if target:
                result = _cloze_result(answer, _word_example(data), target)
                reference = result['better']
            else:
                mode = 'produce'
                reference = _word_form(data)
                result = _word_result(answer, reference)
        elif mode == 'use':
            result = _word_use_result(answer, item)
            reference = result['better']
        else:
            mode = 'produce'
            reference = _word_form(data)
            result = _word_result(answer, reference)
    else:
        requested = str(data.get('mode') or '')
        if requested == 'cloze':
            mode = 'cloze'
            reference = _sentence_reference(item, 'fix')
            _, target = _cloze(reference)
            result = _cloze_result(answer, reference, target)
        else:
            mode = requested if requested in ('fix', 'translate', 'situation', 'speak', 'produce') else 'produce'
            result = _best_sentence_result(answer, _sentence_answers(item, mode))
            reference = result['better']
        original = _text((item.get('data') or {}).get('original'))
        if (mode == 'fix' and original
                and normalize_text(answer) == normalize_text(original)
                and normalize_text(original) != normalize_text(reference)):
            result = _result(
                'wrong', '这还是原来的错误版本，再看看正确说法。', reference,
                [], _tokens(reference), _tokens(answer),
                round(min(result['score'], 0.25), 3),
            )
    return {**result, 'mode': mode, 'entry_type': entry_type}
