"""What a review card asks: entry types, word and sentence modes, prompts and cloze."""
from __future__ import annotations

import random
import re
import unicodedata
from difflib import SequenceMatcher

from parley.db.connection import today

from .fsrs import fsrs_info, preview_ratings
from .matching import (
    _STOPWORDS,
    _levenshtein,
    _looks_like_word,
    _result,
    _text,
    _tokens,
    normalize_text,
)


def _primary_text(data, entry_type='sentence'):
    if not isinstance(data, dict):
        return ''
    if entry_type == 'word':
        keys = ('headword', 'word', 'en', 'term', 'answer', 'corrected', 'text', 'original')
    else:
        keys = ('corrected', 'answer', 'en', 'text', 'original', 'word')
    practice = data.get('practice')
    for key in keys:
        value = _text(data.get(key))
        if value:
            return value
    if isinstance(practice, dict):
        for key in ('answer', 'corrected', 'en', 'word'):
            value = _text(practice.get(key))
            if value:
                return value
    return ''


def infer_entry_type(data, explicit=None):
    """Infer ``word`` vs ``sentence`` when a caller does not supply a type."""
    if explicit in ('word', 'sentence'):
        return explicit
    if not isinstance(data, dict):
        return 'sentence'
    if data.get('entry_type') in ('word', 'sentence'):
        return data['entry_type']
    for key in ('word', 'headword', 'term'):
        value = _text(data.get(key))
        if value and len(normalize_text(value).split()) <= 4:
            return 'word'
    text = _primary_text(data, 'sentence')
    return 'word' if _looks_like_word(text) else 'sentence'


def _word_form(data):
    return _primary_text(data, 'word')


def _meaning_zh(data):
    if not isinstance(data, dict):
        return ''
    for key in ('meaning_zh', 'zh', 'meaning', 'definition_zh', 'definition',
                'prompt_zh', 'example_zh', 'usage_zh', 'explanation_zh'):
        value = _text(data.get(key))
        if value:
            return value
    return ''


def _meaning_values(data):
    values = []
    primary = _meaning_zh(data)
    if primary:
        values.append(primary)
        values.extend(re.split(r'[；;、,，/|]+', primary))
    practice = data.get('practice') if isinstance(data, dict) else None
    if isinstance(practice, dict):
        for key in ('prompt_zh', 'meaning_zh'):
            value = _text(practice.get(key))
            if value:
                values.append(value)
    seen = set()
    out = []
    for value in values:
        value = _text(value)
        key = _meaning_norm(value) or value
        if key and key not in seen:
            seen.add(key)
            out.append(value)
    return out


def _word_example(data):
    if not isinstance(data, dict):
        return ''
    for key in ('example', 'example_en', 'context', 'sentence'):
        value = _text(data.get(key))
        if value:
            return value
    return ''


def _word_fill(data):
    """Return (sentence with the headword blanked, target word)."""
    headword = _word_form(data)
    example = _word_example(data)
    if not headword or not example:
        return '', ''
    pattern = re.compile(
        r'(?<![A-Za-z])' + re.escape(headword) + r'(?![A-Za-z])', re.IGNORECASE,
    )
    if not pattern.search(example):
        return '', ''
    return pattern.sub('_____', example, count=1), headword


def _word_mode(item):
    data = item.get('data') if isinstance(item.get('data'), dict) else {}
    reps = max(0, int(item.get('reps') or 0))
    if reps <= 0:
        return 'produce'
    if reps == 1:
        return 'recognize'
    if reps == 2 and _word_fill(data)[1]:
        return 'fill'
    if reps >= 4 and _word_example(data):
        return 'use'
    return 'produce'


def _word_meta(item):
    data = item.get('data') if isinstance(item.get('data'), dict) else {}
    headword = _word_form(data)
    meaning = _meaning_zh(data)
    pos = _text(data.get('pos'))
    ipa = _text(data.get('ipa'))
    mode = _word_mode(item)
    if mode == 'recognize' and meaning:
        return {
            'mode': 'recognize',
            'ask': '看英文，回忆中文意思：',
            'prompt': headword,
            'reference': meaning,
            'hint_zh': ' · '.join(value for value in (ipa, pos) if value),
            'placeholder': '写下中文意思…',
            'speak': headword,
        }
    if mode == 'fill':
        prompt, target = _word_fill(data)
        if prompt and target:
            return {
                'mode': 'fill',
                'ask': '补全例句里遮住的词：',
                'prompt': prompt,
                'reference': target,
                'hint_zh': _text(data.get('example_zh')) or meaning,
                'placeholder': '补上遮住的词…',
                'speak': target,
            }
    if mode == 'use' and headword:
        example = _word_example(data)
        return {
            'mode': 'use',
            'ask': '用这个词造一个英文句子：',
            'prompt': ' · '.join(value for value in (headword, meaning) if value),
            'reference': example or headword,
            'hint_zh': '本地只检查目标词和句子长度，不判断整句语法。',
            'placeholder': '用这个词写一个英文句子…',
            'speak': example or headword,
        }
    return {
        'mode': 'produce',
        'ask': '看中文释义，回忆英文词形：',
        'prompt': meaning or _text(data.get('example_zh')) or _text(data.get('context')) or '生词',
        'reference': headword,
        'hint_zh': ' · '.join(value for value in (ipa, pos, _text(data.get('usage_zh'))) if value),
        'placeholder': '写下对应的英文生词…',
        'speak': headword,
    }


def _meaning_norm(value):
    text = unicodedata.normalize('NFKC', str(value or ''))
    return re.sub(r'[^0-9a-z\u4e00-\u9fff]+', '', text.lower())


def _meaning_result(answer, reference):
    answer_norm = _meaning_norm(answer)
    reference_norm = _meaning_norm(reference)
    if not answer_norm:
        return _result('wrong', '还没有作答。', reference, [], [], [], 0.0)
    if not reference_norm:
        return _result('wrong', '这条生词缺少中文释义。', reference, [], [], [], 0.0)
    if answer_norm == reference_norm or (
            len(answer_norm) >= 2 and answer_norm in reference_norm):
        return _result('correct', '中文意思正确。', reference, [reference], [], [], 1.0)
    ratio = SequenceMatcher(None, reference_norm, answer_norm).ratio()
    if ratio >= 0.72:
        return _result('close', '意思接近，再精确一点。', reference, [], [], [], round(ratio, 3))
    return _result('wrong', f'参考意思是：{reference}', reference, [], [], [], round(ratio * 0.5, 3))


def _best_meaning_result(answer, references):
    rank = {'correct': 3, 'close': 2, 'wrong': 1}
    best = None
    for reference in references:
        candidate = _meaning_result(answer, reference)
        if best is None or (rank[candidate['verdict']], candidate['score']) > (
                rank[best['verdict']], best['score']):
            best = candidate
    return best or _result('wrong', '这条生词缺少中文释义。', '', [], [], [], 0.0)


def _word_use_result(answer, item):
    data = item.get('data') if isinstance(item.get('data'), dict) else {}
    headword = _word_form(data)
    tokens = _tokens(answer)
    target_tokens = _tokens(headword)
    better = _word_example(data) or headword
    if not tokens:
        return _result('wrong', '还没有作答。', better, [], [headword], [], 0.0)
    used = bool(target_tokens) and any(
        tokens[index:index + len(target_tokens)] == target_tokens
        for index in range(max(1, len(tokens) - len(target_tokens) + 1))
    )
    if not used:
        return _result('wrong', f'句子里还没有用上 {headword}。', better,
                       [], [headword], tokens, 0.2)
    if len(tokens) < 4:
        return _result('close', '目标词用上了，但句子太短，再扩展一点。', better,
                       [headword], [], tokens[1:], 0.7)
    return _result('correct', '目标词已经用进完整句子；本地不判断整句语法。', better,
                   [headword], [], [], 0.9)


def _translation_prompt(data):
    if not isinstance(data, dict):
        return ''
    practice = data.get('practice')
    if isinstance(practice, dict):
        value = _text(practice.get('prompt_zh'))
        if value:
            return value
    for key in ('zh', 'prompt_zh', 'meaning_zh'):
        value = _text(data.get(key))
        if value:
            return value
    return ''


def _situation_prompt(data):
    if not isinstance(data, dict):
        return ''
    practice = data.get('practice')
    if isinstance(practice, dict):
        for key in ('situation_zh', 'scenario_zh', 'prompt_scene_zh'):
            value = _text(practice.get(key))
            if value:
                return value
    for key in ('situation_zh', 'scenario_zh', 'prompt_scene_zh'):
        value = _text(data.get(key))
        if value:
            return value
    return ''


def _sentence_reference(item, mode):
    data = item.get('data') if isinstance(item.get('data'), dict) else {}
    if item.get('kind') == 'mistake':
        if mode == 'fix':
            return _text(data.get('corrected')) or _primary_text(data, 'sentence')
        practice = data.get('practice')
        if isinstance(practice, dict):
            value = _text(practice.get('answer')) or _text(practice.get('corrected'))
            if value:
                return value
        return _text(data.get('corrected')) or _primary_text(data, 'sentence')
    return _text(data.get('en')) or _primary_text(data, 'sentence')


def _accepted_values(data, include_practice=True):
    if not isinstance(data, dict):
        return []
    values = []
    practice = data.get('practice')
    if include_practice and isinstance(practice, dict):
        for key in ('answers', 'accepted', 'alternatives'):
            value = practice.get(key)
            if isinstance(value, str):
                values.append(value)
            elif isinstance(value, (list, tuple)):
                values.extend(value)
    for key in ('answers', 'accepted', 'accepted_answers', 'alternatives'):
        value = data.get(key)
        if isinstance(value, str):
            values.append(value)
        elif isinstance(value, (list, tuple)):
            values.extend(value)
    return [_text(value) for value in values if _text(value)]


def _sentence_answers(item, mode):
    """All references that are valid for this card, primary answer first."""
    references = [_sentence_reference(item, mode)]
    data = item.get('data') if isinstance(item.get('data'), dict) else {}
    references.extend(_accepted_values(data, include_practice=mode != 'fix'))
    seen = set()
    out = []
    for value in references:
        key = normalize_text(value)
        if key and key not in seen:
            seen.add(key)
            out.append(value)
    return out


def _mistake_phase(item):
    """fix -> translate -> context/cloze, with graceful fallbacks for old items."""
    data = item.get('data') if isinstance(item.get('data'), dict) else {}
    stage = max(0, int(item.get('stage') or 0))
    original = _text(data.get('original'))
    if stage <= 0:
        return 'fix' if original else ('translate' if _translation_prompt(data) else 'cloze')
    if stage == 1:
        return 'translate' if _translation_prompt(data) else 'cloze'
    candidates = ['cloze']
    if _situation_prompt(data):
        candidates.append('situation')
    if _translation_prompt(data) or _situation_prompt(data):
        candidates.append('speak')
    if len(candidates) == 1:
        return candidates[0]
    seed = f"{item.get('id')}:{stage}:{today()}"
    return random.Random(seed).choice(candidates)


def _sentence_prompt(item, mode):
    data = item.get('data') if isinstance(item.get('data'), dict) else {}
    if item.get('kind') == 'mistake':
        if mode == 'fix':
            return _text(data.get('original'))
        if mode == 'translate':
            return _translation_prompt(data) or _cloze(_sentence_reference(item, 'fix'))[0]
        if mode == 'situation':
            return _situation_prompt(data) or _translation_prompt(data)
        if mode == 'speak':
            return _situation_prompt(data) or _translation_prompt(data) or _text(data.get('example'))
        if mode == 'cloze':
            return _cloze(_sentence_reference(item, 'fix'))[0]
    return _text(data.get('zh')) or _meaning_zh(data)


def _cloze(reference):
    """Hide one substantial word in a sentence for a local cloze review."""
    tokens = _tokens(reference)
    candidates = [token for token in tokens if token not in _STOPWORDS and len(token) >= 3]
    if not candidates:
        return reference, ''
    target = max(candidates, key=lambda token: (len(token), -tokens.index(token)))
    prompt = re.sub(
        rf'\b{re.escape(target)}\b', '_____', reference, count=1, flags=re.IGNORECASE,
    )
    return prompt, target


def _cloze_result(answer, reference, target):
    answer_norm = normalize_text(answer)
    target_norm = normalize_text(target)
    if not answer_norm:
        return _result('wrong', '还没有作答。', reference, [], [target], [], 0.0)
    if not target_norm or target_norm in set(_tokens(answer)) or answer_norm == normalize_text(reference):
        return _result('correct', '补全正确。', reference, [target], [], [], 1.0)
    if _levenshtein(answer_norm, target_norm) <= 1 and len(target_norm) >= 4:
        return _result('close', '拼写很接近，注意缺失的字母。', reference,
                       [], [target], [answer_norm], 0.75)
    if SequenceMatcher(None, answer_norm, normalize_text(reference)).ratio() >= 0.88:
        return _result('close', '句子很接近，但遮住的词还不完全对。', reference,
                       [], [target], [], 0.7)
    return _result(
        'wrong', f'遮住的词是 {target}。', reference, [], [target], _tokens(answer), 0.2,
    )


def review_meta(item, target=0.9):
    """The prompt/reference hints and rating previews used by the review UI."""
    data = item.get('data') if isinstance(item.get('data'), dict) else {}
    entry_type = item.get('entry_type') or infer_entry_type(data)
    phase = None
    phase_index = None
    ask = ''
    placeholder = ''
    speak = ''
    if entry_type == 'word':
        word = _word_meta(item)
        mode = word['mode']
        prompt = word['prompt']
        reference = word['reference']
        hint = word['hint_zh']
        ask = word['ask']
        placeholder = word['placeholder']
        speak = word['speak']
    elif item.get('kind') == 'mistake':
        phase = _mistake_phase(item)
        mode = phase
        if phase == 'cloze':
            reference = _sentence_reference(item, 'fix')
            prompt, _ = _cloze(reference)
            hint = '先回忆正确说法，再补全遮住的词。'
        else:
            prompt = _sentence_prompt(item, phase)
            reference = _sentence_reference(item, phase)
            hint = _text(data.get('explanation_zh')) or '先自己说一遍，再看对比。'
            if not prompt:
                mode = 'cloze'
                phase = 'cloze'
                prompt, _ = _cloze(reference)
        phase_index = {'fix': 1, 'translate': 2, 'situation': 3, 'speak': 3, 'cloze': 3}[phase]
    else:
        mode = 'produce'
        reference = _sentence_reference(item, mode)
        prompt = _sentence_prompt(item, mode)
        hint = _text(data.get('usage_zh'))
        if not prompt:
            mode = 'cloze'
            prompt, _ = _cloze(reference)
            hint = '补全遮住的词，也可以写出完整句子'

    preview = preview_ratings(item, target=target)
    return {
        'entry_type': entry_type,
        'kind': item.get('kind'),
        'mode': mode,
        'ask': ask,
        'placeholder': placeholder,
        'speak': speak,
        'prompt': prompt,
        'prompt_zh': prompt,
        'reference': reference,
        'better': reference,
        'hint_zh': hint,
        'phase': phase,
        'phase_index': phase_index,
        'phase_label': {
            'fix': '第 1 步 · 改错',
            'translate': '第 2 步 · 中译英',
            'situation': '第 3 步 · 情境输出',
            'speak': '第 3 步 · 口头输出',
            'cloze': '第 3 步 · 去提示',
        }.get(phase),
        'preview': preview,
    }


def attach_review(item, target=0.9):
    """Add what the client needs to show and rate one card, each exactly once.

    ``review``: the card itself (mode, prompt, reference, hints); ``preview``:
    the next due date for each of the four ratings; ``fsrs``: the scheduling
    state. These used to be repeated in four nested copies, which made every
    item about 11 KB instead of 3 KB.
    """
    meta = review_meta(item, target=target)
    item['preview'] = meta.pop('preview')
    item['review'] = meta
    info = fsrs_info(item)
    info.pop('preview', None)
    item['fsrs'] = info
    item['interval_days'] = info['interval_days']
    return item


def _with_target(item, target):
    """Recompute previews with the active FSRS target retention."""
    return attach_review(item, target)
