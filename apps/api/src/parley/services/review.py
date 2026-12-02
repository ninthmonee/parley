"""Spaced-review scheduling, deterministic answer checks and notebook mutations.

The scheduler is a dependency-free implementation of FSRS v5.  Answer checking is
also fully local and deterministic: no provider call is made and no usage is
recorded while checking an answer.
"""
from __future__ import annotations

import json
import math
import random
import re
import unicodedata
from collections import Counter
from datetime import datetime, timedelta
from difflib import SequenceMatcher

from parley.content import review_prompts
from parley.content.synonyms import canonical_tokens
from parley.core.errors import ApiError
from parley.db.connection import connect, now, today
from parley.providers import llm
from parley.services.catalog import item_row

INTERVALS = [1, 3, 7, 14, 30, 60]
RATINGS = ('again', 'hard', 'good', 'easy')
RATING_VALUE = {'again': 1, 'hard': 2, 'good': 3, 'easy': 4}

# FSRS-5 default parameters.  Keeping them in code makes scheduling deterministic
# and avoids adding an optional dependency just for four rating buttons.
FSRS_WEIGHTS = (
    0.40255, 1.18385, 3.173, 15.69105, 7.1949,
    0.5345, 1.4604, 0.0046, 1.54575, 0.1192,
    1.01925, 1.9395, 0.11, 0.29605, 2.2698,
    0.2315, 2.9898, 0.51655, 0.6621,
)
FSRS_DECAY = -0.5
FSRS_FACTOR = 19 / 81
AGAIN_MINUTES = 10
MAX_INTERVAL = 36500
MIN_STABILITY = 0.1
LEECH_THRESHOLD = 8

_STOPWORDS = {
    'a', 'an', 'the', 'to', 'of', 'in', 'on', 'at', 'for', 'from', 'and', 'or',
    'but', 'is', 'are', 'was', 'were', 'be', 'been', 'being', 'am',
}
_ARTICLES = {'a', 'an', 'the'}


def _clamp(value, lo, hi):
    return max(lo, min(hi, value))


def _text(value):
    return value.strip() if isinstance(value, str) else ''


def _expand_contractions(text):
    text = re.sub(r"\bwon't\b", 'will not', text)
    text = re.sub(r"\bcan't\b", 'cannot', text)
    text = re.sub(r"\bshan't\b", 'shall not', text)
    text = re.sub(r"n't\b", ' not', text)
    text = re.sub(r"'re\b", ' are', text)
    text = re.sub(r"'ve\b", ' have', text)
    text = re.sub(r"'ll\b", ' will', text)
    text = re.sub(r"'d\b", ' would', text)
    text = re.sub(r"'m\b", ' am', text)
    return text


_SPOKEN_VARIANTS = {
    'cannot': 'can not',
    'gonna': 'going to',
    'wanna': 'want to',
    'gotta': 'got to',
    'kinda': 'kind of',
    'sorta': 'sort of',
    'outta': 'out of',
    'lemme': 'let me',
    'gimme': 'give me',
    'dunno': 'do not know',
    'okay': 'ok',
    'towards': 'toward',
    'whilst': 'while',
    'amongst': 'among',
    'learnt': 'learned',
    'spelt': 'spelled',
}


def _expand_variants(text):
    """Canonicalise common spoken and spelling variants before comparison."""
    return re.sub(
        r"\b(?:%s)\b" % '|'.join(re.escape(k) for k in _SPOKEN_VARIANTS),
        lambda match: _SPOKEN_VARIANTS[match.group(0)],
        text,
    )


def normalize_text(value):
    """Lower-case, normalise punctuation/contractions and collapse whitespace."""
    text = unicodedata.normalize('NFKC', str(value or ''))
    text = text.replace('\u2019', "'").replace('\u2018', "'").replace('`', "'")
    text = text.lower()
    text = re.sub(r"[^a-z0-9']+", ' ', text)
    text = re.sub(r'\s+', ' ', text).strip()
    return _expand_variants(_expand_contractions(text))


def _tokens(value):
    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?", normalize_text(value))


def _levenshtein(a, b):
    """Small, dependency-free edit distance (insert/delete/substitute)."""
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(
                previous[j] + 1,
                current[j - 1] + 1,
                previous[j - 1] + (ca != cb),
            ))
        previous = current
    return previous[-1]


def _multiset_diff(reference_tokens, answer_tokens):
    ref_counts = Counter(reference_tokens)
    matched_counts = ref_counts & Counter(answer_tokens)
    matched = []
    for token in reference_tokens:
        if matched_counts[token] > 0:
            matched.append(token)
            matched_counts[token] -= 1
    missing = list((Counter(reference_tokens) - Counter(answer_tokens)).elements())
    extra = list((Counter(answer_tokens) - Counter(reference_tokens)).elements())
    return matched, missing, extra


def _word_result(answer, reference):
    answer_norm, reference_norm = normalize_text(answer), normalize_text(reference)
    answer_tokens, reference_tokens = _tokens(answer), _tokens(reference)
    if not answer_norm:
        return _result('wrong', '还没有作答。', reference, [], reference_tokens, [], 0.0)
    if not reference_norm:
        return _result('wrong', '这条内容缺少参考答案。', reference, [], [], [], 0.0)
    if answer_norm == reference_norm:
        return _result('correct', '词形正确。', reference, reference_tokens, [], [], 1.0)

    distance = _levenshtein(answer_norm, reference_norm)
    ratio = SequenceMatcher(None, reference_norm, answer_norm).ratio()
    matched, missing, extra = _multiset_diff(reference_tokens, answer_tokens)
    if not matched:
        matched, missing, extra = [], [reference_norm], [answer_norm]

    if distance <= 1 and (len(reference_norm) >= 4 or ratio >= 0.6):
        score = round(max(0.68, ratio * 0.9), 3)
        return _result('close', '词形很接近，注意拼写。', reference, matched, missing, extra, score)
    if distance <= 2 and ratio >= 0.7:
        score = round(max(0.55, ratio * 0.85), 3)
        return _result('close', '词形接近，但还有字母不同。', reference, matched, missing, extra, score)
    score = round(min(0.45, ratio * 0.5), 3)
    return _result('wrong', f'词形不匹配，参考答案是 {reference}。', reference,
                   matched, missing, extra, score)


def _sentence_result(answer, reference):
    answer_norm, reference_norm = normalize_text(answer), normalize_text(reference)
    answer_tokens, reference_tokens = _tokens(answer), _tokens(reference)
    if not answer_norm:
        return _result('wrong', '还没有作答。', reference, [], reference_tokens, [], 0.0)
    if not reference_norm:
        return _result('wrong', '这条内容缺少参考答案。', reference, [], [], [], 0.0)
    if answer_norm == reference_norm or answer_tokens == reference_tokens:
        return _result('correct', '和参考答案一致，表达正确。', reference,
                       reference_tokens, [], [], 1.0)

    canonical_ref = canonical_tokens(reference_tokens)
    canonical_answer = canonical_tokens(answer_tokens)
    if canonical_ref and canonical_ref == canonical_answer:
        return _result('correct', '同义表达，意思和句子功能都对。', reference,
                       reference_tokens, [], [], 1.0)

    matched, missing, extra = _multiset_diff(reference_tokens, answer_tokens)
    canonical_matched, _, _ = _multiset_diff(canonical_ref, canonical_answer)
    coverage = len(matched) / max(1, len(reference_tokens))
    canonical_coverage = len(canonical_matched) / max(1, len(canonical_ref))
    sequence = SequenceMatcher(None, reference_tokens, answer_tokens).ratio()
    char_ratio = SequenceMatcher(None, reference_norm, answer_norm).ratio()
    content_ref = [t for t in reference_tokens if t not in _STOPWORDS]
    content_answer = [t for t in answer_tokens if t not in _STOPWORDS]
    content_matched, _, _ = _multiset_diff(content_ref, content_answer)
    content_coverage = len(content_matched) / max(1, len(content_ref))
    significant_missing = [t for t in missing if t not in _ARTICLES]
    significant_extra = [t for t in extra if t not in _ARTICLES]
    score = round(
        0.4 * content_coverage + 0.2 * coverage + 0.2 * canonical_coverage
        + 0.1 * sequence + 0.1 * char_ratio,
        3,
    )

    if score >= 0.88 and not significant_missing and not significant_extra:
        return _result('correct', '意思和句子结构都对。', reference,
                       matched, missing, extra, score)
    if score >= 0.62:
        feedback = '很接近了'
        if missing:
            feedback += '，还缺少：' + ', '.join(missing[:6])
        if extra:
            feedback += '；多了：' + ', '.join(extra[:6])
        return _result('close', feedback + '。', reference, matched, missing, extra, score)
    return _result('wrong', '和参考答案差距较大，再试一次。', reference,
                   matched, missing, extra, score)


def _best_sentence_result(answer, references):
    """Pick the best verdict across the primary answer and accepted variants."""
    rank = {'correct': 3, 'close': 2, 'wrong': 1}
    best = None
    for reference in references:
        candidate = _sentence_result(answer, reference)
        if best is None or (rank[candidate['verdict']], candidate['score']) > (
                rank[best['verdict']], best['score']):
            best = candidate
    return best or _result('wrong', '这条内容缺少参考答案。', '', [], [], [], 0.0)


def _result(verdict, feedback, better, matched, missing, extra, score):
    return {
        'verdict': verdict,
        'feedback_zh': feedback,
        'better': better,
        'matched': matched,
        'missing': missing,
        'extra': extra,
        'score': score,
    }


def _looks_like_word(text):
    text = _text(text)
    if not text or re.search(r'[.!?,;:]', text):
        return False
    core = text.strip()
    if len(core.split()) != 1:
        return False
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9'’\-]{0,59}", core))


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


def _parse_dt(value):
    if not value:
        return None
    text = str(value).strip().replace('Z', '+00:00')
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed.replace(tzinfo=None) if parsed.tzinfo else parsed


def _now_dt():
    return _parse_dt(now()) or datetime.now()


def _initial_difficulty(rating_value):
    return _clamp(
        FSRS_WEIGHTS[4] - math.exp(FSRS_WEIGHTS[5] * (rating_value - 1)) + 1,
        1.0, 10.0,
    )


def _next_difficulty(difficulty, rating_value):
    difficulty = difficulty - FSRS_WEIGHTS[6] * (rating_value - 3)
    d0_easy = _initial_difficulty(4)
    difficulty = FSRS_WEIGHTS[7] * d0_easy + (1 - FSRS_WEIGHTS[7]) * difficulty
    return _clamp(difficulty, 1.0, 10.0)


def _retrievability(elapsed_days, stability):
    if stability <= 0:
        return 0.0
    return (1 + FSRS_FACTOR * max(0, elapsed_days) / stability) ** FSRS_DECAY


def _short_term_stability(stability, rating_value):
    return max(
        MIN_STABILITY,
        stability * math.exp(FSRS_WEIGHTS[17] * (rating_value - 3 + FSRS_WEIGHTS[18])),
    )


def _next_stability(stability, difficulty, elapsed_days, rating_value, state):
    if rating_value == 1:
        if elapsed_days <= 0 and state in ('learning', 'relearning'):
            return _short_term_stability(stability, rating_value)
        retrievability = _retrievability(elapsed_days, stability)
        value = (
            FSRS_WEIGHTS[11]
            * difficulty ** (-FSRS_WEIGHTS[12])
            * ((stability + 1) ** FSRS_WEIGHTS[13] - 1)
            * math.exp(FSRS_WEIGHTS[14] * (1 - retrievability))
        )
        return max(MIN_STABILITY, value)
    if elapsed_days <= 0 and state in ('learning', 'relearning'):
        return _short_term_stability(stability, rating_value)

    retrievability = _retrievability(elapsed_days, stability)
    hard_penalty = FSRS_WEIGHTS[15] if rating_value == 2 else 1.0
    easy_bonus = FSRS_WEIGHTS[16] if rating_value == 4 else 1.0
    value = stability * (
        1
        + math.exp(FSRS_WEIGHTS[8])
        * (11 - difficulty)
        * stability ** (-FSRS_WEIGHTS[9])
        * (math.exp(FSRS_WEIGHTS[10] * (1 - retrievability)) - 1)
        * hard_penalty
        * easy_bonus
    )
    return max(MIN_STABILITY, value)


def _elapsed_days(item, review_dt):
    last = _parse_dt(item.get('last_review'))
    if not last:
        return 0
    return max(0, (review_dt.date() - last.date()).days)


def _next_state(state, rating):
    if rating == 'again':
        return 'relearning' if state in ('review', 'relearning') else 'learning'
    return 'review'


def _retention_factor(target):
    """Scale intervals so higher desired retention means shorter intervals."""
    try:
        target = _clamp(float(target), 0.8, 0.97)
    except (TypeError, ValueError):
        target = 0.9
    base = 0.9 ** (1 / FSRS_DECAY) - 1
    return (target ** (1 / FSRS_DECAY) - 1) / base


def target_retention(cfg=None):
    try:
        return _clamp(float((cfg or {}).get('fsrs_target_retention', 0.9)), 0.8, 0.97)
    except (TypeError, ValueError):
        return 0.9


def _fsrs_next(item, rating, review_dt=None, target=0.9):
    """Compute one FSRS transition without mutating the database."""
    review_dt = review_dt or _now_dt()
    rating_value = RATING_VALUE[rating]
    state_before = str(item.get('fsrs_state') or 'new')
    stability_before = float(item.get('stability') or 0)
    difficulty_before = float(item.get('difficulty') or 5)
    reps_before = int(item.get('reps') or 0)
    lapses_before = int(item.get('lapses') or 0)
    elapsed = _elapsed_days(item, review_dt)

    if state_before == 'new' or stability_before <= 0:
        stability_after = FSRS_WEIGHTS[rating_value - 1]
        difficulty_after = _initial_difficulty(rating_value)
    else:
        stability_after = _next_stability(
            stability_before, difficulty_before, elapsed, rating_value, state_before,
        )
        difficulty_after = _next_difficulty(difficulty_before, rating_value)

    stability_after = max(MIN_STABILITY, stability_after)
    difficulty_after = _clamp(difficulty_after, 1.0, 10.0)
    state_after = _next_state(state_before, rating)
    if rating == 'again':
        interval_days = 0
        due = (review_dt + timedelta(minutes=AGAIN_MINUTES)).isoformat(timespec='seconds')
    else:
        interval_days = _clamp(
            int(round(stability_after * _retention_factor(target))), 1, MAX_INTERVAL,
        )
        due = (review_dt + timedelta(days=interval_days)).date().isoformat()

    lapses_after = lapses_before + (1 if rating == 'again' and state_before == 'review' else 0)
    return {
        'rating': rating,
        'state_before': state_before,
        'state': state_after,
        'state_after': state_after,
        'stability_before': round(stability_before, 6),
        'stability': round(stability_after, 6),
        'stability_after': round(stability_after, 6),
        'difficulty_before': round(difficulty_before, 6),
        'difficulty': round(difficulty_after, 6),
        'difficulty_after': round(difficulty_after, 6),
        'elapsed_days': elapsed,
        'scheduled_days': interval_days,
        'interval_days': interval_days,
        'due': due,
        'reps': reps_before + 1,
        'lapses': lapses_after,
    }


def preview_ratings(item, review_dt=None, target=0.9):
    """Return the interval/state a card would get for all four ratings."""
    review_dt = review_dt or _now_dt()
    return {rating: _fsrs_next(item, rating, review_dt, target) for rating in RATINGS}


def fsrs_info(item):
    state = str(item.get('fsrs_state') or 'new')
    stability = float(item.get('stability') or 0)
    elapsed = int(item.get('elapsed_days') or 0)
    scheduled = int(item.get('scheduled_days') or 0)
    current_elapsed = _elapsed_days(item, _now_dt()) if item.get('last_review') else elapsed
    return {
        'state': state,
        'stability': round(stability, 6),
        'difficulty': round(float(item.get('difficulty') or 5), 6),
        'reps': int(item.get('reps') or 0),
        'lapses': int(item.get('lapses') or 0),
        'last_review': item.get('last_review'),
        'elapsed_days': elapsed,
        'scheduled_days': scheduled,
        'interval_days': scheduled,
        'due': item.get('due'),
        'retrievability': (
            round(_retrievability(current_elapsed, stability), 4) if stability else 0.0
        ),
    }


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
        'ratings': preview,
    }


def schedule(stage, result):
    """Legacy stage helper kept for existing callers and old tests."""
    if result in ('good', 'easy'):
        new_stage = min(stage + 1, len(INTERVALS))
        days = INTERVALS[min(stage, len(INTERVALS) - 1)]
    elif result == 'hard':
        new_stage, days = max(stage - 1, 0), 1
    else:
        new_stage, days = 0, 1
    return new_stage, (today() + timedelta(days=days)).isoformat()


def _with_target(item, target):
    """Recompute previews with the active FSRS target retention."""
    meta = review_meta(item, target=target)
    item['review'] = meta
    item['review_preview'] = {**meta, **meta['preview']}
    item['preview'] = meta['preview']
    info = fsrs_info(item)
    info['preview'] = meta['preview']
    item['fsrs'] = info
    item['interval_days'] = info['interval_days']
    return item


def review_limits(db, cfg=None):
    """Daily new/review budgets and how much of each has already been used."""
    cfg = cfg if isinstance(cfg, dict) else {}

    def _limit(key, default):
        try:
            return max(0, min(500, int(cfg.get(key, default))))
        except (TypeError, ValueError):
            return default

    new_limit = _limit('review_new_limit', 20)
    review_limit = _limit('review_daily_limit', 50)
    start = today().isoformat()
    end = (today() + timedelta(days=1)).isoformat()
    row = db.execute(
        '''SELECT
             SUM(CASE WHEN COALESCE(state_before,'new')='new' THEN 1 ELSE 0 END) new_done,
             SUM(CASE WHEN COALESCE(state_before,'new')<>'new' THEN 1 ELSE 0 END) review_done
           FROM reviews WHERE reviewed_at>=? AND reviewed_at<?''',
        (start, end),
    ).fetchone()
    new_done = int(row['new_done'] or 0)
    review_done = int(row['review_done'] or 0)
    now_value = now()
    due = db.execute(
        '''SELECT
             SUM(CASE WHEN reps=0 THEN 1 ELSE 0 END) new_due,
             SUM(CASE WHEN reps>0 THEN 1 ELSE 0 END) review_due
           FROM items WHERE deleted=0 AND saved=1 AND suspended=0 AND due<=?''',
        (now_value,),
    ).fetchone()
    new_due = int(due['new_due'] or 0)
    review_due = int(due['review_due'] or 0)
    return {
        'new_limit': new_limit,
        'review_limit': review_limit,
        'new_done_today': new_done,
        'review_done_today': review_done,
        'new_remaining': max(0, new_limit - new_done) if new_limit else None,
        'review_remaining': max(0, review_limit - review_done) if review_limit else None,
        'new_due': new_due,
        'review_due': review_due,
    }


def due_items(db, limit=30, entry_type=None, new_limit=None, review_limit=None,
              target=0.9):
    sql = 'SELECT * FROM items WHERE deleted=0 AND saved=1 AND suspended=0 AND due<=?'
    params = [now()]
    if entry_type in ('word', 'sentence'):
        sql += ' AND entry_type=?'
        params.append(entry_type)
    sql += ' ORDER BY due, id LIMIT ?'
    fetch = int(limit)
    if new_limit is not None or review_limit is not None:
        fetch = max(fetch, 1000)
    params.append(fetch)
    rows = [item_row(r) for r in db.execute(sql, params)]
    if new_limit is not None or review_limit is not None:
        fresh = [item for item in rows if int(item.get('reps') or 0) == 0]
        review = [item for item in rows if int(item.get('reps') or 0) > 0]
        if new_limit is not None:
            fresh = fresh[:max(0, int(new_limit))]
        if review_limit is not None:
            review = review[:max(0, int(review_limit))]
        rows = sorted(fresh + review, key=lambda item: (item.get('due') or '', item.get('id') or 0))
        rows = rows[:int(limit)]
    return [_with_target(item, target) for item in rows]


def calibration(db, current_target=0.9, days=90):
    """Observe recent retention and suggest a small target-retention adjustment."""
    since = (today() - timedelta(days=days)).isoformat()
    rows = db.execute(
        '''SELECT result FROM reviews
           WHERE reviewed_at>=? AND COALESCE(state_before,'new')<>'new'
           ORDER BY reviewed_at DESC LIMIT 500''',
        (since,),
    ).fetchall()
    samples = len(rows)
    retained = sum(1 for row in rows if row['result'] in ('hard', 'good', 'easy'))
    observed = round(retained / samples, 3) if samples else 0.0
    current = target_retention({'fsrs_target_retention': current_target})
    suggested = current
    note = f'还需要更多复习记录才能校准，目前保持 {round(current * 100)}% 目标保留率。'
    if samples >= 10:
        if observed < 0.8:
            suggested = min(0.95, round(current + 0.02, 2))
            note = f'最近复习保留率约 {round(observed * 100)}%，偏低，建议把目标提高到 {round(suggested * 100)}%。'
        elif observed > 0.95:
            suggested = max(0.8, round(current - 0.02, 2))
            note = f'最近复习保留率约 {round(observed * 100)}%，偏高，可以把目标降到 {round(suggested * 100)}% 以减少复习量。'
        else:
            note = f'最近复习保留率约 {round(observed * 100)}%，当前 {round(current * 100)}% 目标合适。'
    return {
        'samples': samples,
        'observed_rate': observed,
        'current_target': current,
        'suggested_target': suggested,
        'note_zh': note,
    }


def rate_item(db, item_id, result, target=0.9):
    if result not in RATINGS:
        raise ApiError('result 必须是 again / hard / good / easy')
    row = db.execute('SELECT * FROM items WHERE id=? AND deleted=0', (item_id,)).fetchone()
    if not row:
        raise ApiError('条目不存在', 404)

    review_dt = _now_dt()
    reviewed_at = review_dt.isoformat(timespec='seconds')
    item = dict(row)
    transition = _fsrs_next(item, result, review_dt, target)
    stage, _ = schedule(int(row['stage'] or 0), result)
    db.execute(
        '''UPDATE items SET stage=?, due=?, stability=?, difficulty=?, reps=?, lapses=?,
           fsrs_state=?, last_review=?, elapsed_days=?, scheduled_days=?, suspended=? WHERE id=?''',
        (stage, transition['due'], transition['stability'], transition['difficulty'],
         transition['reps'], transition['lapses'], transition['state'], reviewed_at,
         transition['elapsed_days'], transition['scheduled_days'],
         1 if transition['lapses'] >= LEECH_THRESHOLD and result == 'again' else row['suspended'],
         row['id']),
    )
    db.execute(
        '''INSERT INTO reviews(item_id, result, reviewed_at, next_due, elapsed_days,
           scheduled_days, stability_before, stability_after, difficulty_before,
           difficulty_after, state_before, state_after)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)''',
        (row['id'], result, reviewed_at, transition['due'], transition['elapsed_days'],
         transition['scheduled_days'], transition['stability_before'],
         transition['stability'], transition['difficulty_before'],
         transition['difficulty'], transition['state_before'], transition['state']),
    )
    updated = db.execute('SELECT * FROM items WHERE id=?', (row['id'],)).fetchone()
    updated_item = dict(updated)
    preview = preview_ratings(updated_item, review_dt, target)
    info = fsrs_info(updated_item)
    info['preview'] = preview
    return {
        'id': row['id'],
        'result': result,
        'stage': stage,
        'due': transition['due'],
        'interval_days': transition['interval_days'],
        'state': transition['state'],
        'fsrs_state': transition['state'],
        'stability': transition['stability'],
        'difficulty': transition['difficulty'],
        'reps': transition['reps'],
        'lapses': transition['lapses'],
        'suspended': bool(
            transition['lapses'] >= LEECH_THRESHOLD and result == 'again'
            or row['suspended']
        ),
        'elapsed_days': transition['elapsed_days'],
        'scheduled_days': transition['scheduled_days'],
        'fsrs': info,
        'preview': preview,
    }


def _nonempty(value):
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple, dict)):
        return bool(value)
    return True


def _unique_values(values, limit=6):
    out, seen = [], set()
    for value in values:
        text = _text(value)
        key = normalize_text(text) or text.lower()
        if text and key and key not in seen:
            seen.add(key)
            out.append(text)
            if limit and len(out) >= limit:
                break
    return out


def _practice_payload(data):
    practice = data.get('practice') if isinstance(data, dict) else None
    return practice if isinstance(practice, dict) else {}


def _practice_answer_values(practice):
    values = []
    if isinstance(practice, dict):
        for key in ('answers', 'accepted', 'alternatives'):
            value = practice.get(key)
            if isinstance(value, str):
                values.append(value)
            elif isinstance(value, (list, tuple)):
                values.extend(value)
        value = _text(practice.get('answer'))
        if value:
            values.append(value)
    return _unique_values(values, limit=6)


def _practice_complete(data):
    practice = _practice_payload(data)
    has_answers = bool(_practice_answer_values(practice))
    return bool(
        _text(practice.get('prompt_zh'))
        and has_answers
        and _text(practice.get('situation_zh'))
    )


def _merge_practice(existing, generated):
    """Preserve an old card's fields and add only what is missing."""
    practice = dict(existing) if isinstance(existing, dict) else {}
    generated = generated if isinstance(generated, dict) else {}
    for key in ('prompt_zh', 'situation_zh'):
        value = _text(generated.get(key))
        if value and not _text(practice.get(key)):
            practice[key] = value
    answers = _unique_values(
        _practice_answer_values(practice) + _practice_answer_values(generated),
        limit=3,
    )
    if answers:
        practice['answers'] = answers
        if not _text(practice.get('answer')):
            practice['answer'] = answers[0]
    return practice


def enrich_item(db, item_id, cfg=None):
    """Fill missing practice fields once for one old card."""
    row = db.execute('SELECT * FROM items WHERE id=? AND deleted=0', (item_id,)).fetchone()
    if not row:
        raise ApiError('条目不存在', 404)
    item = item_row(row)
    data = item.get('data') if isinstance(item.get('data'), dict) else {}
    if _practice_complete(data):
        return item

    cfg = cfg if isinstance(cfg, dict) else {}
    try:
        raw = llm.complete_json(
            cfg,
            review_prompts.enrich_messages(item),
            temperature=0.4,
            task='review_enrich',
            model=cfg.get('analysis_model') or None,
        )
    except llm.LLMError as err:
        raise ApiError(str(err) or '复习卡补齐失败，请稍后重试。', 502)

    generated = review_prompts.clean_enrich(raw)
    if not any(generated.get(key) for key in ('prompt_zh', 'answers', 'situation_zh')):
        raise ApiError('模型没有返回可用的复习卡内容，请重试。', 502)
    updated = dict(data)
    updated['practice'] = _merge_practice(updated.get('practice'), generated)
    db.execute(
        'UPDATE items SET data=? WHERE id=?',
        (json.dumps(updated, ensure_ascii=False), row['id']),
    )
    return item_row(db.execute('SELECT * FROM items WHERE id=?', (row['id'],)).fetchone())


def _item_data(row):
    try:
        value = json.loads(row['data'] or '{}')
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _item_completeness(data):
    if not isinstance(data, dict):
        return 0
    score = sum(1 for value in data.values() if _nonempty(value))
    practice = _practice_payload(data)
    score += sum(1 for key in ('prompt_zh', 'situation_zh') if _text(practice.get(key)))
    score += min(len(_practice_answer_values(practice)), 3)
    return score


_ANSWER_KEYS = ('answers', 'accepted', 'accepted_answers', 'alternatives')


def _collect_answer_values(data):
    values = []
    if isinstance(data, dict):
        for key in _ANSWER_KEYS:
            value = data.get(key)
            if isinstance(value, str):
                values.append(value)
            elif isinstance(value, (list, tuple)):
                values.extend(value)
    return values


def _merge_item_data(base, extra):
    """Merge non-empty fields and accepted answers without overwriting the survivor."""
    out = dict(base) if isinstance(base, dict) else {}
    extra = extra if isinstance(extra, dict) else {}
    for key, value in extra.items():
        if key == 'practice' or key in _ANSWER_KEYS:
            continue
        if not _nonempty(out.get(key)) and _nonempty(value):
            out[key] = value

    answers = _unique_values(
        _collect_answer_values(out) + _collect_answer_values(extra),
        limit=6,
    )
    if answers:
        out['answers'] = answers

    base_practice = _practice_payload(out)
    extra_practice = _practice_payload(extra)
    if base_practice or extra_practice:
        practice = dict(base_practice)
        for key, value in extra_practice.items():
            if key in _ANSWER_KEYS or key == 'answer':
                continue
            if not _nonempty(practice.get(key)) and _nonempty(value):
                practice[key] = value
        practice_answers = _unique_values(
            _practice_answer_values(base_practice) + _practice_answer_values(extra_practice),
            limit=6,
        )
        if practice_answers:
            practice['answers'] = practice_answers
            if not _text(practice.get('answer')):
                practice['answer'] = practice_answers[0]
        out['practice'] = practice
    return out


def _review_counts(db):
    return {
        row['item_id']: int(row['total'] or 0)
        for row in db.execute(
            'SELECT item_id, COUNT(*) AS total FROM reviews GROUP BY item_id'
        )
    }


def _survivor_rank(entry, counts):
    row, data = entry
    return (
        bool(counts.get(row['id'], 0)),
        bool(row['saved']),
        _item_completeness(data),
        -int(row['id']),
    )


def dedupe_items(db):
    """Merge safe duplicates and return how many rows disappeared."""
    rows = db.execute('SELECT * FROM items WHERE deleted=0 ORDER BY id').fetchall()
    counts = _review_counts(db)
    groups = {}
    for row in rows:
        data = _item_data(row)
        entry_type = row['entry_type'] or infer_entry_type(data)
        text = normalize_text(_primary_text(data, entry_type))
        if not text:
            continue
        groups.setdefault((entry_type, row['kind'], text), []).append((row, data))

    removed = 0
    for entries in groups.values():
        if len(entries) < 2:
            continue
        survivor_row, survivor_data = max(entries, key=lambda entry: _survivor_rank(entry, counts))
        changed = False
        saved = int(survivor_row['saved'] or 0)
        origin = survivor_row['origin']
        conversation_id = survivor_row['conversation_id']
        error_type = survivor_row['error_type']
        due = survivor_row['due']
        for row, data in entries:
            if row['id'] == survivor_row['id']:
                continue
            # A reviewed card cannot be folded into another card without losing its history.
            if counts.get(row['id'], 0):
                continue
            survivor_data = _merge_item_data(survivor_data, data)
            if not saved and int(row['saved'] or 0):
                saved = 1
                due = row['due'] or due
            if row['origin'] == 'user' or int(row['saved'] or 0):
                origin = 'user'
            conversation_id = conversation_id or row['conversation_id']
            error_type = error_type or row['error_type']
            db.execute('UPDATE items SET deleted=1 WHERE id=?', (row['id'],))
            removed += 1
            changed = True
        if changed:
            db.execute(
                '''UPDATE items SET data=?, saved=?, origin=?, conversation_id=?,
                   error_type=?, due=? WHERE id=?''',
                (json.dumps(survivor_data, ensure_ascii=False), saved, origin,
                 conversation_id, error_type, due, survivor_row['id']),
            )

    remaining = db.execute('SELECT COUNT(*) FROM items WHERE deleted=0').fetchone()[0]
    return {'removed': removed, 'remaining': int(remaining)}


def _dedupe_key(entry_type, data, kind=''):
    return entry_type, kind, normalize_text(_primary_text(data, entry_type))


def _infer_kind(data):
    if isinstance(data, dict):
        if data.get('original') or data.get('corrected') or data.get('practice'):
            return 'mistake'
    return 'expression'


def _canonical_row(db, entry_type, kind, data):
    wanted = _dedupe_key(entry_type, data, kind)
    if not wanted[2]:
        return None
    matches = []
    for row in db.execute(
        'SELECT * FROM items WHERE deleted=0 AND entry_type=? AND kind=? ORDER BY id',
        (entry_type, kind),
    ):
        if _dedupe_key(entry_type, _item_data(row), row['kind']) == wanted:
            matches.append((row, _item_data(row)))
    if not matches:
        return None
    counts = _review_counts(db)
    return max(matches, key=lambda entry: _survivor_rank(entry, counts))[0]


def create_item(db, payload):
    data = payload.get('data')
    if not isinstance(data, dict):
        raise ApiError('data 必须是对象')
    entry_type = payload.get('entry_type')
    if entry_type and entry_type not in ('word', 'sentence'):
        raise ApiError('entry_type 必须是 word / sentence')
    entry_type = infer_entry_type(data, entry_type)
    kind = payload.get('kind') or _infer_kind(data)
    if kind not in ('mistake', 'expression'):
        raise ApiError('kind 必须是 mistake / expression')
    saved_value = payload.get('saved')
    saved = 0 if saved_value is False else 1

    conversation_id = payload.get('conversation_id')
    if conversation_id is not None:
        found = db.execute('SELECT id FROM conversations WHERE id=?', (conversation_id,)).fetchone()
        if not found:
            raise ApiError('对话不存在', 404)

    due = (today() + timedelta(days=1)).isoformat()
    wanted = _dedupe_key(entry_type, data, kind)
    if wanted[2]:
        for row in db.execute(
            'SELECT * FROM items WHERE deleted=0 AND entry_type=? AND kind=? ORDER BY id',
            (entry_type, kind),
        ):
            existing = _item_data(row)
            if _dedupe_key(entry_type, existing, row['kind']) != wanted:
                continue
            merged = _merge_item_data(existing, data)
            if saved and not row['saved']:
                row_due = due
            else:
                row_due = row['due']
            db.execute(
                '''UPDATE items SET data=?, saved=?, due=?, origin=?, conversation_id=?,
                   error_type=? WHERE id=?''',
                (json.dumps(merged, ensure_ascii=False), max(saved, int(row['saved'] or 0)),
                 row_due, 'user' if saved or row['origin'] == 'user' else row['origin'],
                 row['conversation_id'] or conversation_id,
                 row['error_type'] or (data.get('type') if kind == 'mistake' else None),
                 row['id']),
            )
            dedupe_items(db)
            canonical = _canonical_row(db, entry_type, kind, merged)
            return item_row(canonical or db.execute(
                'SELECT * FROM items WHERE id=?', (row['id'],)
            ).fetchone())

    error_type = data.get('type') if kind == 'mistake' else None
    db.execute(
        '''INSERT INTO items(kind, entry_type, conversation_id, data, error_type, saved,
           due, created_at, origin) VALUES (?,?,?,?,?,?,?,?, 'user')''',
        (kind, entry_type, conversation_id, json.dumps(data, ensure_ascii=False),
         error_type, saved, due, now()),
    )
    dedupe_items(db)
    canonical = _canonical_row(db, entry_type, kind, data)
    if canonical:
        return item_row(canonical)
    return item_row(db.execute(
        'SELECT * FROM items WHERE deleted=0 AND entry_type=? AND kind=? ORDER BY id DESC LIMIT 1',
        (entry_type, kind),
    ).fetchone())


def update_item(db, item_id, data):
    row = db.execute('SELECT * FROM items WHERE id=?', (item_id,)).fetchone()
    if not row:
        raise ApiError('条目不存在', 404)
    if 'saved' in data and data['saved'] is not None:
        saved = 1 if data['saved'] else 0
        due = row['due']
        if saved and (not row['saved'] or row['suspended']):
            due = (today() + timedelta(days=1)).isoformat()
        # A deliberate save is user-owned data: later re-debriefs must never
        # replace it, even if the item originally came from an automatic debrief.
        origin = 'user' if saved else row['origin']
        db.execute(
            'UPDATE items SET saved=?, due=?, origin=?, suspended=0 WHERE id=?',
            (saved, due, origin, row['id']),
        )
    if 'deleted' in data and data['deleted'] is not None:
        db.execute('UPDATE items SET deleted=? WHERE id=?', (1 if data['deleted'] else 0, row['id']))
    return item_row(db.execute('SELECT * FROM items WHERE id=?', (row['id'],)).fetchone())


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
