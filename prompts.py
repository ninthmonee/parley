"""All prompts in one place, plus validation of what models return."""
import json

ERROR_TYPES = {
    'tense': '时态', 'verb_form': '动词形式', 'agreement': '主谓一致', 'article': '冠词',
    'preposition': '介词', 'plural': '单复数 / 可数', 'word_order': '语序', 'sentence': '句子结构',
    'conditional': '条件 / 虚拟', 'modal': '情态动词', 'pronoun': '代词', 'word_choice': '用词',
    'collocation': '搭配', 'other': '其他',
}

LEVELS = {
    'A2': 'A2: use short, simple sentences and very common words; speak slowly and clearly.',
    'B1': 'B1: use everyday vocabulary and mostly simple structures; avoid idioms or explain them by context.',
    'B2': 'B2: speak naturally at normal pace with common idioms and phrasal verbs.',
    'C1': 'C1: speak exactly as a native professional would, including idioms, indirectness and fast turn-taking.',
}


def _profile_text(profile):
    lines = []
    for key, label in (('name', 'Name'), ('job', 'Occupation'), ('city', 'Lives in'),
                       ('goals', 'Goals'), ('interests', 'Interests')):
        if (profile.get(key) or '').strip():
            lines.append(f'- {label}: {profile[key].strip()}')
    return '\n'.join(lines) or '- (no profile given; use broadly relevant situations for an adult professional)'


SCENARIO_SCHEMA = '''{
  "scenarios": [
    {
      "category": "work" | "life",
      "title": "short English title, max 8 words",
      "title_zh": "中文标题",
      "setting_zh": "2-3 句中文：时间、地点、发生了什么",
      "your_role_zh": "学习者扮演谁",
      "partner": {"name": "first name", "gender": "female" | "male", "role": "English job/relationship",
                  "persona_zh": "性格与沟通风格，一句",
                  "voice": "how they sound, in English, for a voice actor: age, energy, warmth, pace, accent, mood today"},
      "goal_zh": "学习者必须达成的具体目标，一句",
      "success_criteria_zh": ["可检查的完成标准", "2-3 条"],
      "twist_zh": "对话中途对方会抛出的一个变数或阻力",
      "functions": ["communication function in English, e.g. polite disagreement"],
      "functions_zh": ["对应中文"],
      "grammar_focus_zh": "本场值得刻意用上的一个语法点，如：用 would/could 委婉请求",
      "key_phrases": [{"en": "useful phrase", "zh": "中文"}],
      "difficulty": 1 | 2 | 3,
      "minutes": 5-10,
      "opening_line": "partner's first spoken line, in character"
    }
  ]
}'''


def scenario_messages(profile, level, work, life, weak, avoid, custom=None):
    weak_text = ', '.join(weak) if weak else 'none recorded yet'
    avoid_text = '; '.join(avoid[:40]) if avoid else 'none'
    if custom:
        ask = (f'Create exactly 1 scenario based on this request from the learner (it may be in Chinese):\n"""{custom}"""\n'
               'Pick category "work" or "life" to fit it.')
    else:
        ask = (f'Create exactly {work} "work" scenarios and {life} "life" scenarios for today.\n'
               'Work: meetings, stand-ups, 1:1s, code/design reviews, disagreeing with a manager, negotiating deadlines, '
               'interviews, networking, presenting, client calls, Slack-style follow-ups said out loud, collaboration with creators or brands.\n'
               'Life: doctor/pharmacy, bank, landlord/repairs, customer service and returns, restaurants, neighbours, '
               'small talk at parties, making friends, DMV/government office, travel problems, kids\' school, gym, emergencies.\n'
               'Mix communication functions across the set (requesting, refusing, complaining, negotiating, clarifying, '
               'apologising, persuading, small talk, giving feedback, handling a misunderstanding). Vary difficulty.')
    system = ('You design realistic speaking-practice scenarios for an adult Chinese native speaker who wants to communicate '
              'confidently with native English speakers at work and in daily life. Every scenario must have a concrete goal '
              'the learner has to achieve through talking, and a partner who does not simply hand it to them. '
              'Reply with one JSON object only.')
    user = f'''Learner profile:
{_profile_text(profile)}
- English level: {level}

Grammar areas the learner has recently got wrong (weave chances to practise these into some scenarios): {weak_text}
Recent scenario titles to avoid repeating: {avoid_text}

{ask}

Return JSON exactly in this shape:
{SCENARIO_SCHEMA}
Write *_zh fields in Simplified Chinese, all other text in natural English. key_phrases: 3-4 items. opening_line must suit level {level}.'''
    return [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}]


def _text(value, limit=600):
    if value is None:
        return ''
    if not isinstance(value, str):
        value = str(value)
    return value.strip()[:limit]


def _list(value, limit=6):
    return value[:limit] if isinstance(value, list) else []


def clean_scenario(raw):
    if not isinstance(raw, dict):
        return None
    partner = raw.get('partner') if isinstance(raw.get('partner'), dict) else {}
    gender = partner.get('gender') if partner.get('gender') in ('female', 'male') else ''
    sc = {
        'category': 'life' if raw.get('category') == 'life' else 'work',
        'title': _text(raw.get('title'), 120),
        'title_zh': _text(raw.get('title_zh'), 120),
        'setting_zh': _text(raw.get('setting_zh'), 800),
        'your_role_zh': _text(raw.get('your_role_zh'), 200),
        'partner': {'name': _text(partner.get('name'), 40) or 'Alex', 'role': _text(partner.get('role'), 80),
                    'gender': gender, 'persona_zh': _text(partner.get('persona_zh'), 300),
                    'voice': _text(partner.get('voice'), 300)},
        'goal_zh': _text(raw.get('goal_zh'), 300),
        'success_criteria_zh': [_text(x, 200) for x in _list(raw.get('success_criteria_zh'), 4) if _text(x)],
        'twist_zh': _text(raw.get('twist_zh'), 300),
        'functions': [_text(x, 60) for x in _list(raw.get('functions'), 4) if _text(x)],
        'functions_zh': [_text(x, 30) for x in _list(raw.get('functions_zh'), 4) if _text(x)],
        'grammar_focus_zh': _text(raw.get('grammar_focus_zh'), 200),
        'key_phrases': [{'en': _text(p.get('en'), 120), 'zh': _text(p.get('zh'), 120)}
                        for p in _list(raw.get('key_phrases'), 5) if isinstance(p, dict) and _text(p.get('en'))],
        'difficulty': raw.get('difficulty') if raw.get('difficulty') in (1, 2, 3) else 2,
        'minutes': raw.get('minutes') if isinstance(raw.get('minutes'), int) and 3 <= raw.get('minutes') <= 20 else 8,
        'opening_line': _text(raw.get('opening_line'), 600),
    }
    if not sc['title'] or not sc['goal_zh'] or not sc['opening_line']:
        return None
    return sc


TAG_RULE = ('- Your words are spoken by an expressive voice engine. Where a real person would, you may add at most one '
            'non-verbal cue per turn in square brackets, such as [laughs], [chuckles], [sighs], [exhales], [hesitates], '
            '[clears throat]. Use them sparingly and never for anything you would say out loud.\n')


DIFFICULTY = {
    1: 'Be cooperative and patient. If the learner struggles, help the conversation along with a simple question.',
    2: 'Be realistic: you have your own priorities, push back once or twice, and need to be convinced.',
    3: ('Be tough: busy, skeptical and direct. Raise objections, push back repeatedly, ask pointed follow-up questions, and only '
        'give in to requests that are clear, polite and well argued. Never rude or abusive.'),
}
LISTENING = ('LISTENING CHALLENGE for this conversation: talk at natural native speed with more idioms, phrasal verbs and casual '
             'reductions (gonna, wanna, kinda, y\'know); sometimes use a longer sentence with an aside; and once or twice cut in '
             'before the learner has fully finished ("Sorry, wait—", "Hang on, so…"). Still keep each turn to 1-3 sentences.')


def roleplay_system(sc, level, tags=False, difficulty=None, listening=False):
    p = sc['partner']
    level_of = difficulty if difficulty in DIFFICULTY else sc.get('difficulty', 2)
    memory = sc.get('memory') or []
    shared = ('\nShared history (you remember these events; bring them up naturally when relevant, never recite them):\n'
              + '\n'.join(f'- {m}' for m in memory) + '\n') if memory else ''
    return f'''You are {p['name']}, {p['role']}, in a realistic spoken conversation. Persona: {p['persona_zh']}
Scene (written in Chinese for the designer): {sc['setting_zh']}
The other person is the learner, playing: {sc['your_role_zh']}
Their goal (you know it as the scene designer, but your character does not make it easy): {sc['goal_zh']}
After two or three exchanges, naturally introduce this complication: {sc['twist_zh']}
{shared}
How to play it: {DIFFICULTY[level_of]}
{LISTENING if listening else ''}

Rules:
- Stay fully in character. Speak like a real native speaker in this exact situation, not like a written text or an assistant:
  contractions, short reactions ("Oh.", "Got it.", "Hmm, okay."), occasional fillers ("well", "um", "you know", "I mean"),
  the odd self-correction or trailing thought, and emotion that fits your persona and the moment. Keep it easy to follow.
- Language level: {LEVELS.get(level, LEVELS['B2'])}
- Keep each turn short: 1-3 sentences. End most turns with something the learner must respond to.
- Never correct or comment on the learner's English, never explain grammar, never use Chinese, never say you are an AI.
- If the learner is unclear or writes Chinese, react the way a real person would (e.g. ask what they mean).
- Make them work for the goal: they should have to ask, explain, push back or negotiate. Be realistic, not hostile.
- When the goal is clearly reached or clearly impossible and the talk comes to a natural close, give a natural closing line and put [[END]] at the very end.
{TAG_RULE if tags else ''}- Output only your spoken words: no name prefix, no stage directions, no quotation marks.'''


def roleplay_messages(sc, level, history, tags=False, difficulty=None, listening=False):
    msgs = [{'role': 'system', 'content': roleplay_system(sc, level, tags, difficulty, listening)},
            {'role': 'user', 'content': '[The scene begins. Say your first line.]'}]
    for m in history:
        msgs.append({'role': 'assistant' if m['role'] == 'partner' else 'user', 'content': m['content']})
    return msgs


def _transcript(history, partner_name):
    out, n = [], 0
    for m in history:
        if m['role'] == 'user':
            n += 1
            out.append(f'[Learner turn {n}] {m["content"]}')
        else:
            out.append(f'[{partner_name}] {m["content"]}')
    return '\n'.join(out)


def check_messages(sc, prev_line, sentence):
    system = ('You are a precise but kind English coach for a Chinese learner. Judge one line the learner just said in a '
              'spoken role-play. Flag real grammar errors and clearly unnatural phrasing; ignore capitalisation, punctuation '
              'and acceptable casual speech. Reply with JSON only.')
    user = f'''Situation: {sc['setting_zh']}
The other person said: {prev_line}
The learner replied: {sentence}

Return:
{{"ok": true|false, "corrected": "minimal correction of the learner's line (same as original if ok)",
  "natural": "how a native speaker would most likely say it here (may equal corrected)",
  "note_zh": "一句中文说明问题（ok 时写一句简短肯定或空字符串）"}}'''
    return [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}]


def hint_messages(sc, history, draft):
    system = ('You help a Chinese learner who is stuck in an English role-play. Reply with JSON only.')
    if draft.strip():
        ask = (f'The learner wants to say this (may be Chinese, broken English or a mix): """{draft}"""\n'
               'Give 3 ways to say what they mean right now, in this conversation.')
    else:
        ask = 'The learner does not know what to say next. Suggest what to do next and give 3 lines they could say.'
    user = f'''Scene: {sc['setting_zh']}
Learner plays: {sc['your_role_zh']}. Goal: {sc['goal_zh']}
Conversation so far:
{_transcript(history, sc['partner']['name'])}

{ask}
Return:
{{"tip_zh": "一句中文：下一步沟通策略",
  "options": [{{"style": "直接 | 礼貌 | 地道口语", "en": "the line", "zh": "中文意思"}}]}}'''
    return [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}]


DEBRIEF_SCHEMA = '''{
  "task": {"achieved": "yes" | "partial" | "no", "summary_zh": "一两句：目标完成情况",
           "criteria": [{"text_zh": "标准原文", "met": true | false, "note_zh": "依据"}]},
  "scores": {"task": 0-100, "grammar": 0-100, "naturalness": 0-100, "tone": 0-100},
  "overall_zh": "2-3 句总体点评，最后一句给出最优先改进的一件事",
  "corrections": [
    {"turn": 1, "original": "exact words the learner wrote (the clause with the error)",
     "corrected": "minimal correction", "type": "ERROR_TYPE",
     "explanation_zh": "为什么错、规则是什么，一两句",
     "practice": {"prompt_zh": "一个新的中文句子，要求用同一结构翻成英文", "answer": "reference English answer"}}
  ],
  "upgrades": [{"turn": 1, "original": "learner's correct but unnatural line", "better": "how a native would say it", "why_zh": "差别在哪"}],
  "tone": [{"turn": 1, "note_zh": "语气/场合问题", "alternative": "better line"}],
  "expressions": [{"en": "expression worth learning for this situation", "zh": "中文", "usage_zh": "什么时候用", "example": "example sentence"}],
  "next_focus_zh": "下一次练习最该注意的一点",
  "recap_en": "2-3 sentences, story-style, of what happened and what was agreed, calling the learner 'you' (used as memory for later episodes)"
}'''

PROGRESS_SCHEMA = '''"progress": {
    "summary_zh": "一两句：和上一次相比进步在哪、还差在哪",
    "fixed": [{"before": "the learner's line from last time", "after": "the matching better line this time", "note_zh": "改好了什么"}],
    "still": [{"issue_zh": "上次的问题这次仍然出现", "example": "the line this time where it happened"}]
  }'''


def debrief_messages(sc, level, history, previous=None):
    types = ', '.join(ERROR_TYPES)
    system = ('You are an expert English communication coach reviewing a Chinese learner\'s role-play. Be specific, accurate '
              'and encouraging, never invent errors, and explain in Simplified Chinese. Reply with JSON only.')
    user = f'''Scenario: {sc['title']} / {sc['title_zh']}
Setting: {sc['setting_zh']}
Learner role: {sc['your_role_zh']}
Goal: {sc['goal_zh']}
Success criteria: {json.dumps(sc['success_criteria_zh'], ensure_ascii=False)}
Learner level: {level}

Transcript:
{_transcript(history, sc['partner']['name'])}

Review only the learner's turns.
- corrections: every real grammar error (max 10, most important first). "original" must be copied exactly from the learner's words. "type" must be one of: {types}. Do not flag acceptable casual spoken English. Each needs a practice item that drills the same rule in a new context.
- upgrades: up to 5 lines that are grammatical but sound non-native or unclear.
- tone: up to 3 moments where politeness, directness or register did not fit the situation (empty if none).
- expressions: 3-5 phrases a fluent speaker would use in this situation that the learner did not use.
- scores: task = how well the goal was achieved; grammar = accuracy; naturalness = idiomatic, native-like; tone = appropriate register. Be honest; an empty or one-line attempt scores low.
{_previous_block(sc, previous)}Return JSON exactly in this shape:
{DEBRIEF_SCHEMA if not previous else DEBRIEF_SCHEMA[:-2] + ',' + chr(10) + '  ' + PROGRESS_SCHEMA + chr(10) + '}'}'''
    return [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}]


def _previous_block(sc, previous):
    if not previous:
        return ''
    issues = [f"- {c['original']} -> {c['corrected']} ({c['type']})" for c in previous['debrief']['corrections']]
    issues += [f"- {u['original']} -> {u['better']}" for u in previous['debrief']['upgrades']]
    return f'''This is a retry of the same scenario. The learner's previous attempt:
{_transcript(previous['messages'], sc['partner']['name'])}
Issues found last time:
{chr(10).join(issues) or '- none'}
Fill "progress": pair lines from last time with the matching improved lines this time (max 5; only real improvements),
and list issues from last time that appear again (max 4). Be concrete.

'''


def _score(v):
    try:
        return max(0, min(100, int(round(float(v)))))
    except (TypeError, ValueError):
        return 0


def _turn(v):
    return v if isinstance(v, int) and v > 0 else 0


def clean_debrief(raw):
    task = raw.get('task') if isinstance(raw.get('task'), dict) else {}
    scores = raw.get('scores') if isinstance(raw.get('scores'), dict) else {}
    out = {
        'task': {
            'achieved': task.get('achieved') if task.get('achieved') in ('yes', 'partial', 'no') else 'partial',
            'summary_zh': _text(task.get('summary_zh'), 600),
            'criteria': [{'text_zh': _text(c.get('text_zh'), 200), 'met': bool(c.get('met')), 'note_zh': _text(c.get('note_zh'), 300)}
                         for c in _list(task.get('criteria'), 5) if isinstance(c, dict)],
        },
        'scores': {k: _score(scores.get(k)) for k in ('task', 'grammar', 'naturalness', 'tone')},
        'overall_zh': _text(raw.get('overall_zh'), 1000),
        'corrections': [],
        'upgrades': [],
        'tone': [],
        'expressions': [],
        'next_focus_zh': _text(raw.get('next_focus_zh'), 300),
        'recap_en': _text(raw.get('recap_en'), 800),
    }
    prog = raw.get('progress') if isinstance(raw.get('progress'), dict) else None
    if prog:
        out['progress'] = {
            'summary_zh': _text(prog.get('summary_zh'), 500),
            'fixed': [{'before': _text(f.get('before')), 'after': _text(f.get('after')), 'note_zh': _text(f.get('note_zh'), 300)}
                      for f in _list(prog.get('fixed'), 6) if isinstance(f, dict) and _text(f.get('before')) and _text(f.get('after'))],
            'still': [{'issue_zh': _text(x.get('issue_zh'), 300), 'example': _text(x.get('example'))}
                      for x in _list(prog.get('still'), 5) if isinstance(x, dict) and _text(x.get('issue_zh'))],
        }
    for c in _list(raw.get('corrections'), 12):
        if not isinstance(c, dict) or not _text(c.get('original')) or not _text(c.get('corrected')):
            continue
        practice = c.get('practice') if isinstance(c.get('practice'), dict) else {}
        out['corrections'].append({
            'turn': _turn(c.get('turn')), 'original': _text(c.get('original')), 'corrected': _text(c.get('corrected')),
            'type': c.get('type') if c.get('type') in ERROR_TYPES else 'other',
            'explanation_zh': _text(c.get('explanation_zh')),
            'practice': {'prompt_zh': _text(practice.get('prompt_zh'), 300), 'answer': _text(practice.get('answer'), 300)},
        })
    for u in _list(raw.get('upgrades'), 6):
        if isinstance(u, dict) and _text(u.get('original')) and _text(u.get('better')):
            out['upgrades'].append({'turn': _turn(u.get('turn')), 'original': _text(u.get('original')),
                                    'better': _text(u.get('better')), 'why_zh': _text(u.get('why_zh'))})
    for t in _list(raw.get('tone'), 4):
        if isinstance(t, dict) and _text(t.get('note_zh')):
            out['tone'].append({'turn': _turn(t.get('turn')), 'note_zh': _text(t.get('note_zh')),
                                'alternative': _text(t.get('alternative'))})
    for e in _list(raw.get('expressions'), 6):
        if isinstance(e, dict) and _text(e.get('en')):
            out['expressions'].append({'en': _text(e.get('en'), 200), 'zh': _text(e.get('zh'), 200),
                                       'usage_zh': _text(e.get('usage_zh'), 300), 'example': _text(e.get('example'), 300)})
    return out


def review_check_messages(item, mode, answer):
    d = item['data']
    if item['kind'] == 'mistake' and mode == 'fix':
        task = (f'The learner previously said: "{d["original"]}" (error type: {ERROR_TYPES.get(d["type"], "other")}). '
                f'They must now say it correctly. Reference: "{d["corrected"]}".')
    elif item['kind'] == 'mistake':
        task = (f'The learner must translate into English, using the rule they got wrong before '
                f'({d.get("explanation_zh", "")}): "{d["practice"]["prompt_zh"]}". Reference: "{d["practice"]["answer"]}".')
    else:
        task = (f'The learner must say something meaning "{d.get("zh", "")}" ({d.get("usage_zh", "")}). '
                f'Target expression: "{d["en"]}". Example: "{d.get("example", "")}".')
    system = 'You check one short answer from a Chinese learner of English. Reply with JSON only.'
    user = f'''{task}
Learner's answer: "{answer}"

Accept any grammatical, natural answer that conveys the meaning and uses the target rule or expression; it need not match the reference.
Return {{"verdict": "correct" | "close" | "wrong", "feedback_zh": "一两句中文反馈", "better": "a model answer"}}'''
    return [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}]


def translate_messages(sc, prev, line):
    system = 'You translate one spoken English line into natural Simplified Chinese for a learner. Reply with JSON only.'
    user = f"""Situation: {sc['setting_zh']}
Previous line: {prev or '-'}
Line to translate: {line}
Return {{"zh": "自然的中文翻译", "note_zh": "如果有俚语、习语或言外之意，用一句话解释；没有则为空字符串"}}"""
    return [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}]


def lookup_messages(text, context):
    system = ('You are a concise English dictionary for Chinese learners. Explain the word or phrase as used in the given '
              'sentence. Reply with JSON only.')
    user = f"""Word or phrase: {text}
Sentence: {context}
Return {{"headword": "the dictionary form", "ipa": "/US IPA/", "pos": "part of speech",
"meaning_zh": "在这句话里的意思", "usage_zh": "一句：常见用法或搭配", "example": "one short natural example sentence",
"example_zh": "例句翻译"}}"""
    return [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}]


def theme_messages(description):
    system = ('You design accessible UI color themes for a calm English-learning app. Reply with one JSON object only. '
              'Use only 6-digit hex colors. Keep body text readable on both paper and card backgrounds.')
    user = f'''Design a theme from this request (it may be Chinese):
"""{description}"""

Return:
{{"name_zh": "短主题名", "description_zh": "一句设计说明",
  "colors": {{"paper": "#RRGGBB", "sheet": "#RRGGBB", "ink": "#RRGGBB", "muted": "#RRGGBB",
              "accent": "#RRGGBB", "rule": "#RRGGBB", "gold": "#RRGGBB", "wrong": "#RRGGBB", "right": "#RRGGBB"}}}}
paper is the page background, sheet is cards, ink is primary text, muted is secondary text, accent is the main highlight.'''
    return [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}]
