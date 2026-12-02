"""Small, conservative synonym groups for deterministic answer comparison.

This is deliberately not a general thesaurus.  It only covers common spoken
replacements whose meaning is close enough that treating them as equivalent
will not turn a genuinely different answer into a correct one.
"""
from __future__ import annotations

GROUPS = (
    ('buy', 'purchase'),
    ('start', 'begin', 'commence'),
    ('end', 'finish', 'complete'),
    ('help', 'assist'),
    ('need', 'require'),
    ('choose', 'pick', 'select'),
    ('ask', 'request'),
    ('fix', 'repair', 'mend'),
    ('show', 'demonstrate'),
    ('tell', 'inform'),
    ('get', 'receive', 'obtain'),
    ('big', 'large'),
    ('small', 'little'),
    ('quick', 'fast', 'rapid'),
    ('difficult', 'hard', 'tough'),
    ('important', 'key', 'crucial'),
    ('maybe', 'perhaps', 'possibly'),
    ('because', 'since'),
    ('but', 'however'),
    ('problem', 'issue'),
    ('usually', 'normally'),
    ('a lot of', 'lots of', 'plenty of'),
    ('want to', 'would like to'),
    ('find out', 'discover'),
    ('look into', 'investigate'),
    ('set up', 'arrange'),
    ('go over', 'review'),
    ('come up with', 'think of'),
)


def _build_phrase_map():
    mapping = {}
    for group in GROUPS:
        canonical = group[0].replace(' ', '_')
        for phrase in group:
            mapping[tuple(phrase.split())] = canonical
    return mapping


PHRASE_MAP = _build_phrase_map()
MAX_PHRASE = max(len(key) for key in PHRASE_MAP)


def canonical_tokens(tokens):
    """Replace known synonym words and phrases with one canonical token."""
    out = []
    index = 0
    while index < len(tokens):
        matched = None
        for size in range(min(MAX_PHRASE, len(tokens) - index), 0, -1):
            key = tuple(tokens[index:index + size])
            if key in PHRASE_MAP:
                matched = (PHRASE_MAP[key], size)
                break
        if matched:
            out.append(matched[0])
            index += matched[1]
        else:
            out.append(tokens[index])
            index += 1
    return out
