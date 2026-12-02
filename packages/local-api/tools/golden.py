"""Write golden outputs of the Python back end for the JavaScript port to match.

Run from the repository root (any Python 3.11+, FastAPI not needed):

    python3 packages/local-api/tools/golden.py

Each case is (python module, function, positional args). The JavaScript tests
(test/golden.test.js) call the same function in the port with the same
arguments and require an identical result.
"""
import importlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'apps' / 'api' / 'src'))
OUT = Path(__file__).resolve().parents[1] / 'test' / 'golden'

SC = {
    'title': 'Pushing back on a rushed deadline', 'title_zh': '推迟仓促的截止日期',
    'setting_zh': '周一早会后，经理要求周五上线。', 'your_role_zh': '后端工程师',
    'goal_zh': '争取到下周三上线', 'success_criteria_zh': ['说出风险', '提出替代方案'],
    'twist_zh': '经理说客户已经知道日期了', 'difficulty': 2,
    'partner': {'name': 'Dana', 'role': 'engineering manager', 'gender': 'female',
                'persona_zh': '直接、忙碌', 'voice': 'Brisk, mid-40s.'},
    'memory': ['You agreed to a demo last week.'],
}
HISTORY = [
    {'role': 'partner', 'content': "Morning! So, can we ship on Friday?"},
    {'role': 'user', 'content': 'I am agree with the plan but testing is not finish.',
     'feedback': {'ok': False, 'corrected': 'I agree with the plan, but testing is not finished.', 'note_zh': 'agree 是动词'}},
    {'role': 'partner', 'content': "Hmm. It's not really up to me, to be honest."},
    {'role': 'user', 'content': 'Could we ship it next Wednesday?', 'feedback': {'ok': True, 'corrected': '', 'note_zh': ''}},
]
RAW_DEBRIEF = {
    'task': {'achieved': 'yes', 'summary_zh': '基本完成', 'criteria': [
        {'text_zh': '说出风险', 'met': True, 'note_zh': 'ok'}, {'text_zh': '提出方案', 'met': False}, 'junk']},
    'scores': {'task': '88.5', 'grammar': 95, 'naturalness': 77.5, 'tone': None},
    'score_evidence': {'task': 'Could we ship it next Wednesday?', 'grammar': ''},
    'score_confidence': '4', 'overall_zh': '  好 ', 'next_focus_zh': 'x', 'recap_en': 'You asked for Wednesday.',
    'corrections': [
        {'turn': 1, 'original': 'I am agree', 'corrected': 'I agree', 'type': 'verb_form', 'explanation_zh': '…',
         'practice': {'prompt_zh': '我同意', 'answers': ['I agree.', 'i agree.', 'Agreed.', '', 'x', 'y'], 'situation_zh': 's'}},
        {'turn': True, 'original': '', 'corrected': 'x'},
        {'turn': -2, 'original': 'testing is not finish', 'corrected': 'testing is not finished', 'type': 'nope'},
    ],
    'upgrades': [{'turn': 2, 'original': 'Could we ship it next Wednesday?', 'better': 'Any chance we could push to Wednesday?', 'why_zh': '更自然'}],
    'tone': [{'turn': 1, 'note_zh': '太直接', 'alternative': 'I see your point, but…'}, {'note_zh': ''}],
    'expressions': [{'en': 'push back', 'zh': '推迟'}, {'en': ''}],
    'listening': [
        {'quote': "It's not really up to me", 'question_zh': '意思？', 'options_zh': ['A', 'B', 'C'], 'answer': 1, 'explain_zh': 'e'},
        {'quote': 'never said', 'question_zh': 'q', 'options_zh': ['A', 'B'], 'answer': 0},
        {'quote': 'Morning', 'question_zh': 'q', 'options_zh': ['A', 'B'], 'answer': 2},
    ],
    'progress': {'summary_zh': 'p', 'fixed': [{'before': 'a', 'after': 'b'}, {'before': 'a'}], 'still': [{'issue_zh': 'i'}]},
}
LEARNER = {'profile_summary_zh': '经常漏冠词', 'focus_types': [{'type': 'article', 'label': '冠词', 'count': 4, 'recurrence_rate': 0.625}, 'x'],
           'recent_functions': [{'label': '拒绝'}], 'gap_function_details': [{'label_en': 'complaining', 'label': '投诉'}],
           'grammar_focus': [{'title_en': 'Articles'}], 'recommended_difficulty': 2, 'review_due': 5, 'reasons': ['a', 'b', 'c', 'd']}
PREVIOUS = {'debrief': {'corrections': [{'original': 'I am agree', 'corrected': 'I agree', 'type': 'verb_form'}],
                        'upgrades': [{'original': 'ok', 'better': 'sounds good'}]},
            'messages': HISTORY[:2], 'context_summary': 'They argued.'}
ITEM = {'kind': 'mistake', 'data': {'original': 'I am agree', 'type': 'verb_form', 'corrected': 'I agree',
                                     'explanation_zh': 'agree 是动词', 'practice': {'prompt_zh': '我同意', 'answer': 'I agree.'}}}

def demo_respond(task, messages):
    """demo.respond, parsed when it is JSON (the two languages space JSON differently)."""
    from parley.content import demo
    out = demo.respond(task, messages)
    try:
        return json.loads(out)
    except ValueError:
        return out


def prompt_of(builder, *args):
    """Messages from a prompt builder, ready to feed the demo model."""
    from parley.content import prompts
    return getattr(prompts, builder)(*args)


GOLDEN = '__golden__'
SERIES_RAW = {'title': 'Season', 'title_zh': '剧', 'cast': [{'name': 'Dana', 'gender': 'female', 'role': 'manager'},
              {'name': 'Sam', 'gender': 'x'}, {'role': 'no name'}],
              'episodes': [{'beat_zh': 'b1', 'partner': 'dana'}, {'beat_zh': 'b2', 'partner': 'Nobody', 'category': 'life'},
                           {'beat_zh': ''}, {'beat_zh': 'b4', 'partner': 'Sam'}]}
GRAMMAR_ITEM = {'type': 'fill', 'topic': 'present_perfect', 'instruction_zh': '填空', 'context_zh': '', 'prompt': 'I ___ finished.',
                'hint': 'have', 'answers': ['have', "'ve"]}

CASES = {
    'prompts': [
        ('parley.content.prompts', 'scenario_messages', [{'name': 'Tian', 'job': 'engineer'}, 'B1', 2, 1, ['article'], ['A', 'B'], None, LEARNER]),
        ('parley.content.prompts', 'scenario_messages', [{}, 'B2', 1, 1, [], [], '我想练习退货', None]),
        ('parley.content.prompts', 'roleplay_messages', [SC, 'B1', HISTORY, True, 3, True, 'They met before.']),
        ('parley.content.prompts', 'roleplay_messages', [dict(SC, memory=[]), 'Z9', [], False, None, False, None]),
        ('parley.content.prompts', 'check_messages', [SC, 'Hi', 'I am agree', [{'original': 'a', 'corrected': 'b'}]]),
        ('parley.content.prompts', 'hint_messages', [SC, HISTORY, '我想说推迟', 'sum']),
        ('parley.content.prompts', 'hint_messages', [SC, HISTORY, '  ', None]),
        ('parley.content.prompts', 'summary_messages', ['old', HISTORY]),
        ('parley.content.prompts', 'debrief_messages', [SC, 'B1', HISTORY, None, None, None]),
        ('parley.content.prompts', 'debrief_messages', [SC, 'B1', HISTORY, PREVIOUS, 'summary', [{'original': 'x', 'corrected': 'y'}]]),
        ('parley.content.prompts', 'clean_debrief', [RAW_DEBRIEF, HISTORY]),
        ('parley.content.prompts', 'clean_debrief', [{}, []]),
        ('parley.content.prompts', 'clean_debrief', [dict(RAW_DEBRIEF, task={'achieved': 'no'}), HISTORY]),
        ('parley.content.prompts', 'clean_debrief', [RAW_DEBRIEF, None]),
        ('parley.content.prompts', 'clean_scenario', [{'title': ' T ', 'goal_zh': 'g', 'opening_line': 'Hi', 'difficulty': 3, 'minutes': 25,
                                                        'partner': {'gender': 'x'}, 'key_phrases': [{'en': 'a', 'zh': 'b'}, {'zh': 'c'}],
                                                        'success_criteria_zh': ['a', '', 'b', 'c', 'd', 'e'], 'category': 'life'}]),
        ('parley.content.prompts', 'clean_scenario', [{'title': 'x'}]),
        ('parley.content.prompts', 'review_check_messages', [ITEM, 'fix', 'I agree']),
        ('parley.content.prompts', 'review_check_messages', [ITEM, 'translate', 'I agree']),
        ('parley.content.prompts', 'review_check_messages', [{'kind': 'expression', 'data': {'en': 'push back', 'zh': '推迟'}}, 'x', 'a']),
        ('parley.content.prompts', 'translate_messages', [SC, '', 'Hello']),
        ('parley.content.prompts', 'lookup_messages', ['walk through', 'Walk me through it.']),
        ('parley.content.prompts', 'theme_messages', ['森林']),
    ],
    'content': [
        ('parley.content.synonyms', 'canonical_tokens', [['i', 'would', 'like', 'to', 'buy', 'a', 'lot', 'of', 'big', 'things']]),
        ('parley.content.synonyms', 'canonical_tokens', [[]]),
        ('parley.content.review_prompts', 'enrich_messages', [{'entry_type': 'word', 'data': {'headword': 'deadline', 'meaning_zh': '截止日期'}}]),
        ('parley.content.review_prompts', 'enrich_messages', [{'data': {'original': 'I am agree', 'corrected': 'I agree', 'type': 'verb_form'}}]),
        ('parley.content.review_prompts', 'clean_enrich', [{'answers': ['I agree.', 'i agree', '  ', 'Agreed!'], 'answer': 'I agree', 'prompt_zh': ' p '}]),
        ('parley.content.review_prompts', 'clean_enrich', [{'answers': 'Only one', 'situation_zh': 's'}]),
        ('parley.content.grammar', 'lesson_messages', [{'title_en': 'Articles', 'title_zh': '冠词'}, {'job': 'dev'}, 'B1']),
        ('parley.content.grammar', 'clean_lesson', [{'summary_zh': 's', 'rules': [{'title_zh': 'r', 'examples': [{'en': 'e'}, {'zh': 'x'}]}, {'x': 1}],
                                                     'pitfalls': [{'wrong': 'a', 'right': 'b'}, {'wrong': 'c'}], 'speaking_tips_zh': ['t', '']}]),
        ('parley.content.grammar', 'clean_lesson', [{'rules': []}]),
        ('parley.content.grammar', 'exercise_messages', [[{'key': 'articles', 'title_en': 'Articles', 'title_zh': '冠词'},
                                                          {'key': 'passive', 'title_en': 'Passive', 'title_zh': '被动'}], {}, 'B2', ['a', 'b'], 8]),
        ('parley.content.grammar', 'clean_items', [{'items': [GRAMMAR_ITEM, dict(GRAMMAR_ITEM, topic='zzz', instruction_zh=''),
                                                             dict(GRAMMAR_ITEM, type='bad'), dict(GRAMMAR_ITEM, answers=[''])]}, ['articles']]),
        ('parley.content.grammar', 'clean_items', [{'items': [GRAMMAR_ITEM]}, ['articles']]),
        ('parley.content.grammar', 'check_messages', [GRAMMAR_ITEM, 'have']),
        ('parley.content.grammar', 'quick_verdict', [GRAMMAR_ITEM, ' Have. ']),
        ('parley.content.grammar', 'quick_verdict', [GRAMMAR_ITEM, 'has']),
        ('parley.content.story', 'series_messages', [{'name': 'T'}, 'B1', 'A startup in Shanghai']),
        ('parley.content.story', 'clean_series', [SERIES_RAW]),
        ('parley.content.story', 'clean_series', [{'title': 'x', 'cast': []}]),
        ('parley.content.story', 'episode_messages', [{'title': 'S', 'title_zh': '剧', 'premise_zh': 'p', 'setting_zh': 's', 'your_role_zh': 'r',
                                                        'cast': [{'name': 'Dana', 'role': 'manager'}]},
                                                       {'no': 2, 'title': 'E', 'title_zh': '集', 'category': 'work', 'partner': 'dana', 'beat_zh': 'b'},
                                                       [[1, 'You met Dana.']], 'B1', ['article']]),
        ('parley.content.story', 'challenge_request', ['Get a refund.']),
        (GOLDEN, 'demo_respond', ['scenarios', prompt_of('scenario_messages', {}, 'B1', 2, 1, [], [], None, None)]),
        (GOLDEN, 'demo_respond', ['roleplay', [{'role': 'user', 'content': 'a'}] * 4]),
        (GOLDEN, 'demo_respond', ['check', prompt_of('check_messages', SC, 'Hi', 'Yesterday I go there. I am agree with you.', None)]),
        (GOLDEN, 'demo_respond', ['check', prompt_of('check_messages', SC, 'Hi', 'All good here.', None)]),
        (GOLDEN, 'demo_respond', ['context_summary', prompt_of('summary_messages', '', HISTORY)]),
        (GOLDEN, 'demo_respond', ['debrief', prompt_of('debrief_messages', SC, 'B1', HISTORY, None, None, None)]),
        (GOLDEN, 'demo_respond', ['debrief', prompt_of('debrief_messages', SC, 'B1', HISTORY, PREVIOUS, None, None)]),
        (GOLDEN, 'demo_respond', ['debrief', prompt_of('debrief_messages', SC, 'B1', [{'role': 'user', 'content': 'Fine.'}], None, None, None)]),
        (GOLDEN, 'demo_respond', ['review_check', prompt_of('review_check_messages', ITEM, 'fix', 'I agree.')]),
        (GOLDEN, 'demo_respond', ['lookup', prompt_of('lookup_messages', 'Walk Through', 'x')]),
        (GOLDEN, 'demo_respond', ['episode', [{'role': 'user', 'content': 'The learner talks with Sam (x)'}]]),
        (GOLDEN, 'demo_respond', ['grammar_drill', [{'role': 'user', 'content': 'articles = A; passive = B'}]]),
        (GOLDEN, 'demo_respond', ['grammar_check', [{'role': 'user', 'content': 'Reference answers: ["have", "has"]\nLearner\'s answer: "Have."'}]]),
        (GOLDEN, 'demo_respond', ['unknown', []]),
    ],
    'providers': [
        ('parley.providers.pricing', 'resolve', [{}, 'OpenAI', 'gpt-4o-mini-2024']),
        ('parley.providers.pricing', 'resolve', [{'price_input': ' 1.5 ', 'price_output': '3'}, 'x', 'y']),
        ('parley.providers.pricing', 'resolve', [{'price_input': '-1', 'price_output': '3'}, 'nobody', 'y']),
        ('parley.providers.pricing', 'cost', [{}, 'deepseek', 'deepseek-flash', 123457, 98765]),
        ('parley.providers.pricing', 'cost', [{}, 'unknown', 'm', 1, 1]),
        ('parley.providers.pricing', 'tts_cost', [{}, 'doubao', 'doubao-seed-tts-2.0', 4321]),
        ('parley.providers.pricing', 'tts_cost', [{}, 'openai', 'x', 10]),
        ('parley.providers.asr', 'clean_text', ['<|en|><|NEUTRAL|>  I am   agree <|Speech|>']),
        ('parley.providers.asr', 'endpoint', [{'asr_provider': 'siliconflow'}]),
        ('parley.providers.asr', 'model_name', [{'asr_provider': 'openai', 'asr_model': ' '}]),
        ('parley.providers.tts', 'strip_tags', ['[sighs] Well, [laughs softly] fine. [x]']),
        ('parley.providers.tts', 'guess_gender', [' Dana ']),
        ('parley.providers.tts', 'pick_voice', [{'tts_female': 'a, b ,c', 'tts_male': 'm1,m2'}, {'name': 'Dana'}]),
        ('parley.providers.tts', 'pick_voice', [{'tts_female': 'a,b,c', 'tts_male': 'm1,m2,m3'}, {'name': 'Marcus', 'gender': 'x'}]),
        ('parley.providers.tts', 'pick_voice', [{'tts_female': 'a,b,c'}, {'name': 'Marcus'}]),
        ('parley.providers.tts', 'pick_voice', [{'tts_female': 'f1,f2,f3,f4'}, {'kind': 'coach'}]),
        ('parley.providers.tts', 'pick_voice', [{}, {'name': 'x'}]),
        ('parley.providers.tts', 'instructions', [{'name': 'Dana', 'role': 'PM', 'voice': 'Brisk.'}]),
        ('parley.providers.tts', 'instructions', [{}]),
        ('parley.providers.tts', 'instructions', [{'kind': 'coach'}]),
        ('parley.providers.llm', 'estimate_tokens', ['Hello, world! 你好世界。 It\'s fine.']),
        ('parley.providers.llm', 'estimate_tokens', ['']),
        ('parley.providers.llm', 'extract_json', ['<think>hm</think>```json\n{"a": [1, 2]}\n```']),
        ('parley.providers.llm', 'extract_json', ['nope']),
        ('parley.providers.llm', '_tokens_from', [{'input_tokens': '7', 'output_tokens': 3, 'prompt_tokens_details': {'cached_tokens': 2}}]),
        ('parley.providers.llm', '_retryable', ['模型服务返回 503。']),
        ('parley.providers.llm', '_retryable', ['模型服务返回 401。']),
        ('parley.providers.llm', '_retryable', ['Connection reset']),
        ('parley.providers.llm', '_endpoint', ['https://api.x.com/v1/']),
    ],
}


def main(groups=None):
    OUT.mkdir(parents=True, exist_ok=True)
    for group, cases in CASES.items():
        if groups and group not in groups:
            continue
        rows = []
        for module, name, args in cases:
            fn = globals()[name] if module == GOLDEN else getattr(importlib.import_module(module), name)
            try:
                result = {'ok': json.loads(json.dumps(fn(*json.loads(json.dumps(args))), ensure_ascii=False))}
            except Exception as err:  # the port must fail the same way
                result = {'error': type(err).__name__}
            rows.append({'module': module, 'function': name, 'args': args, **result})
        (OUT / f'{group}.json').write_text(json.dumps(rows, ensure_ascii=False, indent=1), 'utf-8')
        print(group, len(rows))


if __name__ == '__main__':
    main(sys.argv[1:])
