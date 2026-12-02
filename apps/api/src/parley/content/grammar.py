"""Grammar topics: a lesson for each point, then mixed exercises graded by the model.

Topics are chosen for spoken communication, not exam grammar. Each maps to the error types the
debrief uses, so mistakes made in conversations recommend the topic that fixes them.
"""
import json

from .prompts import ERROR_TYPES, LEVELS, _profile_text, _text, _list

GROUPS = ['时态与动词', '名词与限定', '句子结构', '沟通中的语气']

# key, group, title_zh, title_en, one-line why, related error types
TOPICS = [
    ('present_simple_continuous', '时态与动词', '一般现在时与现在进行时', 'Present simple vs. continuous', '说习惯、事实，还是此刻正在发生的事', ['tense']),
    ('past_simple', '时态与动词', '一般过去时', 'Past simple', '讲经历、复述发生过的事，最常漏的就是动词变过去式', ['tense', 'verb_form']),
    ('present_perfect', '时态与动词', '现在完成时', 'Present perfect', '“已经”“刚刚”“一直到现在”，汇报进度离不开它', ['tense']),
    ('future_forms', '时态与动词', '将来的几种说法', 'will, be going to, present continuous', '临时决定、早有计划、已经安排好，用法不同', ['tense']),
    ('gerund_infinitive', '时态与动词', '动名词还是不定式', 'Gerunds and infinitives', 'enjoy doing、decide to do、stop doing / to do', ['verb_form']),
    ('passive', '时态与动词', '被动语态', 'The passive voice', '解释问题原因、汇报结果时更客观', ['verb_form', 'sentence']),
    ('agreement', '时态与动词', '主谓一致', 'Subject–verb agreement', 'he doesn\'t、the team is、one of the … is', ['agreement']),
    ('articles', '名词与限定', '冠词', 'a, an, the and no article', '中文没有冠词，是最常见也最显眼的错误', ['article']),
    ('countable', '名词与限定', '可数与不可数', 'Countable and uncountable nouns', 'information、advice、feedback 都不能加 s', ['plural']),
    ('prepositions_time_place', '名词与限定', '时间与地点介词', 'in, on, at', 'on Monday、in the morning、at the office', ['preposition']),
    ('verb_prep', '名词与限定', '动词与介词的搭配', 'Verb + preposition collocations', 'discuss 不加 about，depend on，reply to', ['preposition', 'collocation']),
    ('pronouns', '名词与限定', '代词与指代', 'Pronouns and reference', 'he / she 不分、it 指代不清、one 和 ones', ['pronoun']),
    ('questions', '句子结构', '疑问句与间接疑问句', 'Direct and indirect questions', 'Could you tell me where it is? 语序不倒装', ['word_order']),
    ('adverb_order', '句子结构', '副词与修饰语的位置', 'Word order of adverbs', 'I really like it，不说 I very like it', ['word_order']),
    ('relative_clauses', '句子结构', '定语从句', 'Relative clauses', '把两句话合成一句：the person who…, the tool that…', ['sentence']),
    ('noun_clauses', '句子结构', '名词性从句', 'that, what, whether clauses', 'I\'m not sure whether…、What I mean is…', ['sentence']),
    ('linking', '句子结构', '连接词与逻辑', 'Linking: because, although, so, however', '中文“虽然…但是”英文只能用一个', ['sentence']),
    ('comparisons', '句子结构', '比较的说法', 'Comparatives and superlatives', 'much better、not as … as、the more…the more', ['other', 'word_choice']),
    ('reported_speech', '句子结构', '转述别人的话', 'Reported speech', 'She said she would…，复述会议和沟通时必用', ['tense', 'sentence']),
    ('modals_polite', '沟通中的语气', '情态动词与委婉请求', 'Modals for polite requests', 'Could you…? Would it be possible…? 让请求不生硬', ['modal']),
    ('conditionals', '沟通中的语气', '条件句', 'Conditionals', 'If we ship now, we\'ll…；谈判和讲后果的核心', ['conditional']),
    ('unreal', '沟通中的语气', '虚拟语气', 'Wishes, regrets and unreal situations', 'If I were you…、I should have…、I wish…', ['conditional', 'modal']),
    ('hedging', '沟通中的语气', '缓冲与委婉表达', 'Hedging and softening', 'I\'m not sure that…、It seems…、a bit，表达不同意时必备', ['word_choice']),
    ('used_to', '沟通中的语气', 'used to 的三种用法', 'used to, be used to, get used to', '过去常常、已经习惯、逐渐适应', ['verb_form']),
    # --- added: narrative tenses, quantity, emphasis and the small words that make speech sound natural
    ('narrative_tenses', '时态与动词', '过去进行时与过去完成时', 'Past continuous and past perfect', '讲故事、复述经过：I was… when…；by the time I…, it had…', ['tense']),
    ('future_perfect', '时态与动词', '将来进行时与将来完成时', 'Future continuous and future perfect', 'By Friday I\'ll have finished…，承诺交付时间', ['tense']),
    ('stative_verbs', '时态与动词', '状态动词', 'Stative verbs', '为什么不说 I\'m knowing、I\'m needing', ['tense', 'verb_form']),
    ('causative', '时态与动词', '使役结构', 'have / get something done, make, let', 'I got my car fixed、Let me check、They made me wait', ['verb_form']),
    ('quantifiers', '名词与限定', '数量的说法', 'some / any, much / many, a few / a little', 'a lot of feedback、a few questions、hardly any time', ['plural', 'word_choice']),
    ('adjectives', '名词与限定', '形容词的 -ed / -ing 与介词', '-ed / -ing adjectives, adjective + preposition', 'I\'m bored 还是 I\'m boring；good at、interested in', ['word_choice', 'preposition']),
    ('there_it', '句子结构', 'There be 与形式主语 it', 'There is… / It is… to…', '中文的“有”和“…很重要”，英文怎么起句', ['sentence']),
    ('degree', '句子结构', '程度的表达', 'so / such, too / enough', 'too busy to、not big enough、such a good idea', ['word_order', 'word_choice']),
    ('emphasis', '句子结构', '强调与焦点', 'Cleft sentences and emphasis', 'What I need is…、It\'s the deadline that worries me', ['sentence']),
    ('question_tags', '沟通中的语气', '反义疑问句与回答', 'Question tags and answering them', 'It\'s fine, isn\'t it? 以及“不是的”英文怎么答', ['word_order', 'other']),
    ('short_responses', '沟通中的语气', '简短回应与省略', 'So do I, Me neither, I think so', '对话里不用重复整句，回应要快', ['sentence', 'other']),
    ('discourse_markers', '沟通中的语气', '话语标记', 'Discourse markers: actually, anyway, to be honest', '让说话有转折、有节奏，像母语者一样接话', ['word_choice']),
    ('phrasal_verbs', '沟通中的语气', '常用短语动词', 'Everyday phrasal verbs', 'follow up、figure out、run into，母语者天天在说', ['collocation', 'word_choice']),
]
TOPIC = {t[0]: {'key': t[0], 'group': t[1], 'title_zh': t[2], 'title_en': t[3], 'why_zh': t[4], 'error_types': t[5]} for t in TOPICS}

EX_TYPES = {
    'translate': '中译英', 'fill': '填空', 'fix': '改错', 'transform': '句型转换', 'situation': '情境表达',
}


def lesson_messages(topic, profile, level):
    system = ('You are an excellent English grammar teacher for adult Chinese speakers who need English for real conversations '
              'at work and in daily life. You explain clearly in Simplified Chinese, focus on what matters when speaking, and use '
              'natural, modern example sentences from work and everyday life. Reply with JSON only.')
    user = f'''Write a compact lesson on: {topic['title_en']} ({topic['title_zh']}).
Learner level: {level}. Learner profile:
{_profile_text(profile)}

Return JSON:
{{
  "summary_zh": "两三句话：这个语法点是什么、什么时候用",
  "rules": [
    {{"title_zh": "规则名", "pattern": "a short formula, e.g. have/has + past participle",
      "explain_zh": "一两句解释，讲清楚和中文思维的差别",
      "examples": [{{"en": "natural example", "zh": "中文"}}]}}
  ],
  "pitfalls": [{{"wrong": "typical mistake a Chinese speaker makes", "right": "corrected", "why_zh": "原因"}}],
  "speaking_tips_zh": ["在真实对话里怎么用、听起来更自然的小建议"],
  "contrast": {{"title_zh": "最容易混淆的对比（没有则为空字符串）", "a": "sentence A", "b": "sentence B", "explain_zh": "区别"}}
}}
3-5 rules with 2-3 examples each, 3-5 pitfalls, 2-3 tips. Keep it practical, not academic.'''
    return [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}]


def clean_lesson(raw):
    contrast = raw.get('contrast') if isinstance(raw.get('contrast'), dict) else {}
    out = {
        'summary_zh': _text(raw.get('summary_zh'), 800),
        'rules': [],
        'pitfalls': [{'wrong': _text(p.get('wrong'), 300), 'right': _text(p.get('right'), 300), 'why_zh': _text(p.get('why_zh'), 400)}
                     for p in _list(raw.get('pitfalls'), 6) if isinstance(p, dict) and _text(p.get('wrong')) and _text(p.get('right'))],
        'speaking_tips_zh': [_text(t, 300) for t in _list(raw.get('speaking_tips_zh'), 4) if _text(t)],
        'contrast': {'title_zh': _text(contrast.get('title_zh'), 120), 'a': _text(contrast.get('a'), 300),
                     'b': _text(contrast.get('b'), 300), 'explain_zh': _text(contrast.get('explain_zh'), 500)},
    }
    for r in _list(raw.get('rules'), 6):
        if not isinstance(r, dict) or not _text(r.get('title_zh')):
            continue
        out['rules'].append({
            'title_zh': _text(r.get('title_zh'), 120), 'pattern': _text(r.get('pattern'), 200), 'explain_zh': _text(r.get('explain_zh'), 600),
            'examples': [{'en': _text(e.get('en'), 300), 'zh': _text(e.get('zh'), 300)}
                         for e in _list(r.get('examples'), 4) if isinstance(e, dict) and _text(e.get('en'))],
        })
    if not out['rules']:
        raise ValueError('lesson has no rules')
    return out


EXERCISE_SCHEMA = '''{
  "story": {"title_zh": "小故事的标题", "setup_zh": "两三句：主角是谁、发生了什么事（主角就是学习者，用“你”）"},
  "items": [
    {"type": "translate" | "fill" | "fix" | "transform" | "situation",
     "topic": "topic key this item practises",
     "context_zh": "故事此刻发生了什么，一句，承接上一题",
     "instruction_zh": "这道题要做什么，一句",
     "prompt": "the question text (see rules per type)",
     "hint": "optional short hint, e.g. the base verb for a blank, or empty",
     "answers": ["best answer", "other fully acceptable answers"],
     "explanation_zh": "为什么这样说，一两句"}
  ]
}'''


def exercise_messages(topics, profile, level, recent_prompts, count=8):
    names = '; '.join(f"{t['key']} = {t['title_en']} ({t['title_zh']})" for t in topics)
    mixed = len(topics) > 1
    system = ('You write grammar exercises for an adult Chinese speaker learning English for real conversations at work and in '
              'daily life. Every sentence must sound like something people actually say. Reply with JSON only.')
    user = f'''Grammar point{'s' if mixed else ''}: {names}
Learner level: {level}. Learner profile:
{_profile_text(profile)}

Write exactly {count} exercises{' spread across these points' if mixed else ''}, in this mix:
- 3 x "translate": prompt = a natural Chinese sentence (Simplified) that needs the grammar point in English.
- 2 x "fill": prompt = an English sentence with one blank written as ___ ; hint = base word or options; answers = only what fills the blank.
- 1 x "fix": prompt = an English sentence with exactly one typical Chinese-speaker error on this point; answers = the corrected full sentence.
- 1 x "transform": instruction_zh says how to rewrite (e.g. 改成被动语态、合成一句、改成更委婉的说法); prompt = the English sentence to rewrite.
- 1 x "situation": prompt = a short situation in Chinese (who, where, what you need); the learner answers with what they would say in English using the point.
All {count} items tell ONE short story in order, like scenes of a mini drama with a beginning, a complication and an ending
(e.g. a client demo goes wrong and you fix it; a weekend trip where everything is late; your first week with a new flatmate).
The learner is the main character ("你"). Each item's context_zh moves the story forward, and each sentence is something
said or thought at that moment. Pick a story setting that is different from the recent prompts below; alternate between
work and daily-life stories across sessions.
Avoid repeating these recent prompts: {'; '.join(recent_prompts[:30]) or 'none'}
Return JSON exactly in this shape:
{EXERCISE_SCHEMA}'''
    return [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}]


def clean_items(raw, topic_keys):
    items = []
    for it in _list(raw.get('items'), 12):
        if not isinstance(it, dict):
            continue
        kind = it.get('type') if it.get('type') in EX_TYPES else None
        answers = [_text(a, 400) for a in _list(it.get('answers'), 5) if _text(a)]
        if not kind or not _text(it.get('prompt')) or not answers:
            continue
        items.append({
            'type': kind, 'topic': it.get('topic') if it.get('topic') in topic_keys else topic_keys[0],
            'context_zh': _text(it.get('context_zh'), 200),
            'instruction_zh': _text(it.get('instruction_zh'), 200) or EX_TYPES[kind], 'prompt': _text(it.get('prompt'), 600),
            'hint': _text(it.get('hint'), 200), 'answers': answers, 'explanation_zh': _text(it.get('explanation_zh'), 500),
        })
    if len(items) < 3:
        raise ValueError('too few exercises')
    return items


def clean_story(raw):
    st = raw.get('story') if isinstance(raw.get('story'), dict) else {}
    return {'title_zh': _text(st.get('title_zh'), 80), 'setup_zh': _text(st.get('setup_zh'), 400)}


def check_messages(item, answer):
    topic = TOPIC.get(item['topic'], {})
    system = 'You grade one answer from a Chinese learner of English. Be fair, specific and encouraging. Reply with JSON only.'
    user = f'''Grammar point: {topic.get('title_en', '')} ({topic.get('title_zh', '')})
Exercise type: {item['type']} ({EX_TYPES[item['type']]})
Instruction: {item['instruction_zh']}
Story moment: {item.get('context_zh') or '-'}
Prompt: {item['prompt']}
Hint: {item['hint'] or '-'}
Reference answers: {json.dumps(item['answers'], ensure_ascii=False)}
Learner's answer: "{answer}"

Judge mainly whether the learner used the grammar point correctly, and whether the sentence is grammatical and natural.
Accept any natural answer with the right meaning; it does not have to match the reference. Ignore capitalisation and final punctuation.
Return {{"verdict": "correct" | "close" | "wrong",
         "feedback_zh": "一两句：对在哪里或错在哪里，指出具体的词",
         "better": "the learner's answer corrected with minimal changes (or the reference if it is far off)"}}'''
    return [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}]


def normalize(s):
    return ' '.join((s or '').lower().replace('’', "'").strip(' .!?').split())


def quick_verdict(item, answer):
    """Exact matches need no model call."""
    a = normalize(answer)
    if any(a == normalize(x) for x in item['answers']):
        return 'correct'
    return None
