"""Deterministic answer comparison: normalisation, token diffs and similarity."""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from difflib import SequenceMatcher

from parley.content.synonyms import canonical_tokens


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
