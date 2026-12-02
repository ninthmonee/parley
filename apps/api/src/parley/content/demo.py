"""Canned responses for demo mode (no API key). Good enough to explore the app."""
import json
import re

SCENARIOS = [
    {
        'category': 'work', 'title': 'Pushing back on a rushed deadline', 'title_zh': '对仓促的截止日期提出异议',
        'setting_zh': '周一上午的 1:1。你的经理 Dana 刚告诉你，客户希望把新功能提前一周上线。你知道测试还没做完，提前上线有风险。',
        'your_role_zh': '负责该功能的工程师',
        'partner': {'name': 'Dana', 'gender': 'female', 'voice': 'Late 30s, warm but visibly stretched thin, talks a little fast, friendly American accent.', 'role': 'your engineering manager', 'persona_zh': '友善但压力很大，习惯先答应客户再想办法'},
        'goal_zh': '说明风险，并争取到一个双方都能接受的方案（如分阶段上线或砍掉部分范围）',
        'success_criteria_zh': ['清楚说出至少一个具体风险', '提出一个替代方案', '和经理确认下一步'],
        'twist_zh': 'Dana 说客户已经在公开场合宣布了日期，很难改。',
        'functions': ['polite disagreement', 'negotiating'], 'functions_zh': ['委婉表达不同意', '谈判'],
        'grammar_focus_zh': '用 If we..., we would/might... 说明后果',
        'key_phrases': [{'en': "I hear you, but I'm worried that...", 'zh': '我理解，但我担心……'},
                        {'en': 'What if we shipped a smaller version first?', 'zh': '要不我们先上一个精简版？'},
                        {'en': "I'd rather flag it now than later.", 'zh': '我宁愿现在就提出来。'}],
        'difficulty': 2, 'minutes': 8,
        'opening_line': "Hey, thanks for jumping on. So, quick heads-up: the client wants the new dashboard live by next Friday instead of the 20th. Doable?",
    },
    {
        'category': 'work', 'title': 'Small talk before a client call', 'title_zh': '客户会议前的寒暄',
        'setting_zh': '视频会议开始前两分钟，只有你和客户方的 Marcus 在线。你们第一次见面。',
        'your_role_zh': '项目的技术负责人',
        'partner': {'name': 'Marcus', 'gender': 'male', 'voice': 'Early 40s, outgoing and upbeat, big easy laugh, relaxed Midwestern American accent.', 'role': 'a product director at the client company', 'persona_zh': '外向健谈，喜欢聊周末和运动'},
        'goal_zh': '自然地寒暄几轮，并顺势建立一点私人联系',
        'success_criteria_zh': ['回答问题时多说一句而不是只答 yes/no', '主动反问一次', '自然过渡到正式会议'],
        'twist_zh': 'Marcus 问你一个你完全不懂的话题（比如橄榄球比赛）。',
        'functions': ['small talk', 'building rapport'], 'functions_zh': ['寒暄', '建立关系'],
        'grammar_focus_zh': '现在完成时：Have you ever...? / I have been...',
        'key_phrases': [{'en': "I can't say I follow it, but...", 'zh': '我不太关注，不过……'},
                        {'en': 'How about you?', 'zh': '你呢？'}, {'en': 'Shall we get started?', 'zh': '我们开始吧？'}],
        'difficulty': 1, 'minutes': 5,
        'opening_line': "Hi there! Looks like we're the early birds. How's your week going so far?",
    },
    {
        'category': 'work', 'title': 'Explaining a production bug', 'title_zh': '向非技术同事解释线上故障',
        'setting_zh': '昨晚线上出了故障，部分用户无法登录。市场部的 Priya 来问发生了什么，她需要给用户发一封说明邮件。',
        'your_role_zh': '值班工程师',
        'partner': {'name': 'Priya', 'gender': 'female', 'voice': 'Early 30s, anxious and rushed today, clipped sentences, neutral American accent.', 'role': 'a marketing manager', 'persona_zh': '着急、不懂技术，想要一句话就能对外说的结论'},
        'goal_zh': '用非技术语言讲清原因、影响范围和是否已修复',
        'success_criteria_zh': ['讲清影响了谁', '讲清现在的状态', '给出一句可以对外说的话'],
        'twist_zh': 'Priya 追问“会不会再发生”，并希望你给保证。',
        'functions': ['explaining', 'managing expectations'], 'functions_zh': ['解释', '管理预期'],
        'grammar_focus_zh': '过去时与被动语态：was caused by / were affected',
        'key_phrases': [{'en': 'In plain terms,...', 'zh': '简单来说……'},
                        {'en': "I can't promise it will never happen, but...", 'zh': '我不能保证永远不会发生，但……'}],
        'difficulty': 3, 'minutes': 8,
        'opening_line': "Hi, sorry to bother you. I'm getting a ton of emails from users who couldn't log in last night. What actually happened?",
    },
    {
        'category': 'life', 'title': 'Returning a faulty monitor', 'title_zh': '退换有坏点的显示器',
        'setting_zh': '你上周在电子产品店买的显示器有坏点。你带着小票来到客服台。',
        'your_role_zh': '顾客',
        'partner': {'name': 'Jordan', 'gender': 'male', 'voice': 'Mid 20s, polite retail customer-service voice, cheerful but scripted, American accent.', 'role': 'a customer service associate', 'persona_zh': '礼貌但照章办事，会先推荐店铺积分'},
        'goal_zh': '换到一台新的显示器，而不是只拿店铺积分',
        'success_criteria_zh': ['说清楚问题', '拒绝积分方案并坚持换货', '确认换货方式和时间'],
        'twist_zh': '店里同款缺货，需要等一周或调货。',
        'functions': ['complaining', 'insisting politely'], 'functions_zh': ['投诉', '礼貌地坚持'],
        'grammar_focus_zh': '用 would prefer to / I\'d rather 表达偏好',
        'key_phrases': [{'en': "I'd prefer an exchange, if possible.", 'zh': '如果可以，我更想换货。'},
                        {'en': 'Is there any way you could...?', 'zh': '有没有办法……？'}],
        'difficulty': 2, 'minutes': 6,
        'opening_line': "Hi, welcome in! What can I help you with today?",
    },
    {
        'category': 'life', 'title': 'Booking a doctor appointment', 'title_zh': '打电话预约看医生',
        'setting_zh': '你喉咙痛了三天，打电话到诊所预约。前台需要了解症状、保险和你方便的时间。',
        'your_role_zh': '病人',
        'partner': {'name': 'Linda', 'gender': 'female', 'voice': '50s, brisk and efficient clinic receptionist, kind but fast, American accent.', 'role': 'a clinic receptionist', 'persona_zh': '语速快、流程熟练，会连续问几个问题'},
        'goal_zh': '约到最近两天内的门诊时间，并确认需要带什么',
        'success_criteria_zh': ['描述症状和持续时间', '提供保险信息', '确认时间和需要携带的材料'],
        'twist_zh': '最近的时间是下周，你需要问有没有更早的办法。',
        'functions': ['describing a problem', 'asking for alternatives'], 'functions_zh': ['描述问题', '询问替代方案'],
        'grammar_focus_zh': '现在完成进行时：I\'ve been having...',
        'key_phrases': [{'en': "I've had a sore throat for three days.", 'zh': '我喉咙痛三天了。'},
                        {'en': 'Is there anything sooner?', 'zh': '有更早的吗？'}],
        'difficulty': 2, 'minutes': 6,
        'opening_line': "Good morning, Riverside Family Clinic, this is Linda. How can I help you?",
    },
    {
        'category': 'life', 'title': 'Meeting a neighbour in the elevator', 'title_zh': '电梯里遇到新邻居',
        'setting_zh': '你搬进新公寓一周，在电梯里遇到住在楼上的邻居 Sam，他手里抱着一只狗。',
        'your_role_zh': '新搬来的住户',
        'partner': {'name': 'Sam', 'gender': 'male', 'voice': 'Late 20s, laid-back and funny, warm casual New York accent.', 'role': 'your upstairs neighbour', 'persona_zh': '随和幽默，喜欢给新人推荐附近的店'},
        'goal_zh': '自我介绍，并请他推荐一家附近的咖啡店',
        'success_criteria_zh': ['做简短自我介绍', '问到一个具体推荐', '友好地结束对话'],
        'twist_zh': 'Sam 顺口问你周末要不要来参加楼里的聚会。',
        'functions': ['introducing yourself', 'accepting or declining an invitation'], 'functions_zh': ['自我介绍', '接受或婉拒邀请'],
        'grammar_focus_zh': '一般现在时与现在进行时的区别',
        'key_phrases': [{'en': "I just moved into 4B.", 'zh': '我刚搬进 4B。'},
                        {'en': 'Any good coffee spots around here?', 'zh': '附近有好的咖啡店吗？'},
                        {'en': 'I might swing by.', 'zh': '我可能会过去看看。'}],
        'difficulty': 1, 'minutes': 5,
        'opening_line': "Oh hey, hold the door! Thanks. Haven't seen you around before. Are you new in the building?",
    },
]

PARTNER_LINES = [
    "Okay, got it. Can you walk me through that a bit more?",
    "Hmm, I see where you're coming from. But here's the thing, it's not really up to me.",
    "Right. So what would you suggest we do instead?",
    "That could work. What would you need from me to make that happen?",
    "Alright, let's go with that. Thanks for being upfront about it. [[END]]",
]

RULES = [
    (r"\bI very like\b", 'I really like', 'word_order', 'very 不能直接修饰动词，用 really like 或 like ... very much。'),
    (r"\b(he|she|it) don't\b", None, 'agreement', '第三人称单数要用 doesn\'t。'),
    (r"\bdiscuss about\b", 'discuss', 'collocation', 'discuss 是及物动词，后面不加 about。'),
    (r"\binformations\b", 'information', 'plural', 'information 是不可数名词，没有复数形式。'),
    (r"\bexplain me\b", 'explain to me', 'preposition', 'explain 后接对象时要加 to：explain something to someone。'),
    (r"\byesterday I go\b", 'yesterday I went', 'tense', '说过去发生的事要用过去时。'),
    (r"\bI am agree\b", 'I agree', 'verb_form', 'agree 本身是动词，不需要 am。'),
]


def _find_errors(text):
    found = []
    for pattern, fix, kind, why in RULES:
        m = re.search(pattern, text, flags=re.I)
        if m:
            original = m.group(0)
            corrected = fix or original.replace("don't", "doesn't")
            sentence = re.split(r'(?<=[.!?])\s+', text)
            clause = next((s for s in sentence if original in s), text)
            found.append((clause, clause.replace(original, corrected), kind, why))
    return found


def _users(messages):
    return [m['content'] for m in messages if m['role'] == 'user' and not m['content'].startswith('[')]


def respond(task, messages):
    last = messages[-1]['content'] if messages else ''
    if task == 'scenarios':
        m = re.search(r'exactly (\d+) "work" scenarios and (\d+) "life"', last)
        work, life = (int(m.group(1)), int(m.group(2))) if m else (3, 3)
        picks = [s for s in SCENARIOS if s['category'] == 'work'][:work] + [s for s in SCENARIOS if s['category'] == 'life'][:life]
        return json.dumps({'scenarios': picks}, ensure_ascii=False)
    if task == 'scenario_custom':
        return json.dumps({'scenarios': [SCENARIOS[3]]}, ensure_ascii=False)
    if task == 'roleplay':
        n = len([m for m in messages if m['role'] == 'user']) - 2
        return PARTNER_LINES[max(0, min(n, len(PARTNER_LINES) - 1))]
    if task == 'check':
        sentence = re.search(r'The learner replied: (.*)', last)
        sentence = sentence.group(1) if sentence else ''
        errs = _find_errors(sentence)
        if errs:
            _, fixed, _, why = errs[0]
            return json.dumps({'ok': False, 'corrected': sentence.replace(errs[0][0], fixed), 'natural': sentence.replace(errs[0][0], fixed), 'note_zh': why}, ensure_ascii=False)
        return json.dumps({'ok': True, 'corrected': sentence, 'natural': sentence, 'note_zh': ''})
    if task == 'hint':
        return json.dumps({'tip_zh': '先表示理解对方，再具体说出你的顾虑，最后给一个替代方案。', 'options': [
            {'style': '直接', 'en': "I don't think that's realistic.", 'zh': '我觉得这不太现实。'},
            {'style': '礼貌', 'en': "I understand the pressure, but I'm worried we'd be cutting corners on testing.", 'zh': '我理解压力，但我担心我们会在测试上偷工减料。'},
            {'style': '地道口语', 'en': "Honestly, that's a stretch. Can we talk about scope?", 'zh': '说实话有点勉强。我们能聊聊范围吗？'}]}, ensure_ascii=False)
    if task == 'context_summary':
        turns = re.findall(r'\[(?:Learner|Partner)\] (.*)', last)
        kept = ' / '.join(turns[-6:])[:700]
        return f'- Earlier conversation: {kept or "The conversation had just started."}\n- Continue from the last unresolved point.'
    if task == 'debrief':
        transcript = last.split('Transcript:', 1)[-1].split('Review only', 1)[0]
        lines = re.findall(r'\[Learner turn (\d+)\] (.*)', transcript)
        before = re.findall(r'\[Learner turn \d+\] (.*)', last.split("previous attempt:", 1)[-1].split('Issues found', 1)[0]) if 'previous attempt:' in last else []
        corrections = []
        for turn, text in lines:
            for clause, fixed, kind, why in _find_errors(text):
                corrections.append({'turn': int(turn), 'original': clause, 'corrected': fixed, 'type': kind, 'explanation_zh': why,
                                    'practice': {'prompt_zh': '我们下周再讨论这个问题吧。', 'answer': "Let's discuss this next week."}})
        if not corrections and lines:
            turn, text = lines[0]
            corrections.append({'turn': int(turn), 'original': text, 'corrected': text.rstrip('.') + '.', 'type': 'other',
                                'explanation_zh': '演示模式：这里会显示真实批改。配置 API 后会逐句分析你的语法。',
                                'practice': {'prompt_zh': '如果我们早点开始，就能按时完成。', 'answer': 'If we had started earlier, we could have finished on time.'}})
        upgrades = []
        if lines:
            upgrades.append({'turn': int(lines[-1][0]), 'original': lines[-1][1], 'better': "Would it work if we split it into two phases?",
                             'why_zh': '用疑问句提方案比直接下结论更容易让对方接受。'})
        n = len(lines)
        return json.dumps({
            'task': {'achieved': 'partial' if n < 4 else 'yes', 'summary_zh': '你说明了顾虑，也提出了方案，但没有明确确认下一步。',
                     'criteria': [{'text_zh': '清楚说出至少一个具体风险', 'met': True, 'note_zh': '提到了测试不足。'},
                                  {'text_zh': '提出一个替代方案', 'met': n >= 2, 'note_zh': '建议分阶段上线。'},
                                  {'text_zh': '和经理确认下一步', 'met': n >= 4, 'note_zh': '结尾没有明确谁做什么。'}]},
            'scores': {'task': min(90, 40 + n * 10), 'grammar': 72, 'naturalness': 64, 'tone': 80},
            'overall_zh': '整体沟通清楚，态度得体。主要问题是句子偏直白，少了缓冲语。最优先的一件事：提异议前先加一句表示理解的话。',
            'corrections': corrections[:10], 'upgrades': upgrades,
            'tone': [{'turn': 1, 'note_zh': '一开口就说 No 显得生硬，对上级可以先缓冲。', 'alternative': "I see why they want that, but I have a concern."}] if n else [],
            'expressions': [
                {'en': "I'd rather flag it now than later.", 'zh': '我宁愿现在就把问题提出来。', 'usage_zh': '提前预警风险时', 'example': "I'd rather flag it now than later — testing isn't done."},
                {'en': "What if we...?", 'zh': '要不我们……？', 'usage_zh': '用提问的方式给出方案，更委婉', 'example': 'What if we shipped the core features first?'},
                {'en': 'Can we align on next steps?', 'zh': '我们确认一下下一步？', 'usage_zh': '会议或讨论收尾时', 'example': 'Before we hop off, can we align on next steps?'}],
            'listening': [
                {'quote': "Can you walk me through that a bit more?", 'question_zh': '对方这句话想让你做什么？',
                 'options_zh': ['详细解释一下你的意思', '带他在公司里走一圈', '把文件发给他'], 'answer': 0,
                 'explain_zh': 'walk someone through something 是“一步步讲给某人听”。'},
                {'quote': "it's not really up to me", 'question_zh': '对方说 "it\'s not really up to me" 是什么意思？',
                 'options_zh': ['他不同意你', '这件事不由他决定', '他现在没空'], 'answer': 1,
                 'explain_zh': 'up to someone 表示“由某人决定”，not up to me 就是“我做不了主”。'},
            ],
            'next_focus_zh': '表达不同意之前，先用一句话承认对方的立场。',
            'recap_en': 'You told your manager the testing was not finished and suggested shipping a smaller version first. She agreed to take it to the client.',
            **({'progress': {
                'summary_zh': '这次一开口就先承认了对方的立场，语气好了很多；冠词问题还在。',
                'fixed': [{'before': before[0] if before else '', 'after': lines[0][1] if lines else '', 'note_zh': '先缓冲再提异议，更容易被接受。'}],
                'still': [{'issue_zh': '可数名词前漏冠词', 'example': lines[-1][1] if lines else ''}],
            }} if 'This is a retry of the same scenario' in last else {}),
        }, ensure_ascii=False)
    if task == 'review_check':
        ans = re.search(r'Learner\'s answer: "(.*)"', last)
        ref = re.search(r'Reference: "(.*?)"', last) or re.search(r'Target expression: "(.*?)"', last)
        a = (ans.group(1) if ans else '').lower().strip(' .!?')
        r = (ref.group(1) if ref else '').lower().strip(' .!?')
        verdict = 'correct' if a and (a == r or r in a) else ('close' if a else 'wrong')
        return json.dumps({'verdict': verdict, 'feedback_zh': '演示模式：配置 API 后会给出真实批改。', 'better': ref.group(1) if ref else ''}, ensure_ascii=False)
    if task == 'translate':
        return json.dumps({'zh': '（演示）好的，明白了。你能再详细说说吗？', 'note_zh': 'walk me through 是“给我讲讲、带我过一遍”的意思。'}, ensure_ascii=False)
    if task == 'lookup':
        w = re.search(r'Word or phrase: (.*)', last)
        w = w.group(1).strip() if w else ''
        return json.dumps({'headword': w.lower(), 'ipa': '/demo/', 'pos': 'verb', 'meaning_zh': f'（演示）“{w}”在这句里的意思。接入模型后会结合上下文解释。',
                           'usage_zh': '演示模式下的示例用法。',
                           'example': f'He used “{w.lower()}” naturally in the conversation.',
                           'example_zh': f'他在对话里自然地用了“{w}”。'}, ensure_ascii=False)
    if task == 'theme':
        return json.dumps({'name_zh': '暖沙纸页', 'description_zh': '低饱和暖色纸张，适合长时间阅读与对话。',
                           'colors': {'paper': '#F6F0E6', 'sheet': '#FFFDF8', 'ink': '#2B2721', 'muted': '#7D7568',
                                      'accent': '#8B5E3C', 'rule': '#E4D9C8', 'gold': '#A87945',
                                      'wrong': '#A6523C', 'right': '#55745A'}}, ensure_ascii=False)
    if task == 'series':
        return json.dumps(SERIES, ensure_ascii=False)
    if task == 'episode':
        m = re.search(r'The learner talks with (\w+)', last)
        name = m.group(1) if m else 'Dana'
        sc = next((x for x in SCENARIOS if x['partner']['name'] == name), SCENARIOS[0])
        return json.dumps({'scenarios': [sc]}, ensure_ascii=False)
    if task == 'grammar_lesson':
        return json.dumps(GRAMMAR_LESSON, ensure_ascii=False)
    if task == 'grammar_drill':
        keys = re.findall(r'(\w+) = ', last)
        items = [dict(i, topic=keys[n % len(keys)] if keys else 'present_perfect') for n, i in enumerate(GRAMMAR_ITEMS)]
        return json.dumps({'story': {'title_zh': '忙乱的周一', 'setup_zh': '你在一家科技公司工作。这个周一，客户、同事和经理轮番找你，你得用英文一一应对。'}, 'items': items}, ensure_ascii=False)
    if task == 'grammar_check':
        ans = re.search(r'Learner\'s answer: "(.*)"', last)
        refs = re.search(r'Reference answers: (\[.*\])', last)
        a = (ans.group(1) if ans else '').lower().strip(' .!?')
        refs = json.loads(refs.group(1)) if refs else ['']
        verdict = 'correct' if any(a == r.lower().strip(' .!?') for r in refs) else ('close' if any(w in a for w in ('have', 'has')) else 'wrong')
        return json.dumps({'verdict': verdict, 'feedback_zh': '演示模式：配置模型后会给出逐词批改。', 'better': refs[0]}, ensure_ascii=False)
    return 'OK'


GRAMMAR_LESSON = {
    'summary_zh': '现在完成时把“过去发生的事”和“现在”连起来：事情发生在过去，但你关心的是它对现在的影响。汇报进度、谈经历、说一件事持续到现在，都要用它。',
    'rules': [
        {'title_zh': '结果影响现在', 'pattern': 'have / has + past participle',
         'explain_zh': '中文说“我做完了”不分时态；英文如果强调“现在已经完成”，用现在完成时，而不是过去时。',
         'examples': [{'en': "I've finished the report, so you can review it now.", 'zh': '我已经写完报告了，你现在可以看了。'},
                      {'en': "She's left the office.", 'zh': '她已经离开办公室了（现在不在）。'}]},
        {'title_zh': '从过去持续到现在', 'pattern': 'have been + doing / have + p.p. + for / since',
         'explain_zh': '“我在这家公司工作三年了”，事情还在继续，用 for 加一段时间、since 加起点。',
         'examples': [{'en': "I've worked here for three years.", 'zh': '我在这儿工作三年了。'},
                      {'en': "We've been waiting since 9.", 'zh': '我们从九点就开始等了。'}]},
        {'title_zh': '人生经历', 'pattern': 'Have you ever + p.p.?',
         'explain_zh': '问或说“有没有做过”，不说具体时间。一旦说了具体时间（yesterday、in 2020），就要改用过去时。',
         'examples': [{'en': 'Have you ever been to Chicago?', 'zh': '你去过芝加哥吗？'},
                      {'en': "I've never tried it, but I'd love to.", 'zh': '我从没试过，但很想试试。'}]},
    ],
    'pitfalls': [
        {'wrong': 'I have finished it yesterday.', 'right': 'I finished it yesterday.', 'why_zh': '有具体过去时间就用一般过去时。'},
        {'wrong': 'I work here since 2021.', 'right': "I've worked here since 2021.", 'why_zh': 'since 表示持续到现在，要用完成时。'},
        {'wrong': 'Did you finish? — Yes, I finished just now.', 'right': "Have you finished? — Yes, I've just finished.", 'why_zh': '“刚刚”用 just + 完成时更自然。'},
    ],
    'speaking_tips_zh': ['口语里几乎总是缩写：I\'ve、she\'s、we\'ve。', '汇报进度用 "I\'ve already…" 和 "I haven\'t … yet"，比 "I did / I didn\'t" 更像母语者。'],
    'contrast': {'title_zh': '过去时还是完成时', 'a': 'I lost my keys.', 'b': "I've lost my keys.", 'explain_zh': 'A 只是陈述过去；B 暗示“现在还没找到”。'},
}

GRAMMAR_ITEMS = [
    {'context_zh': '周一早上，客户 Mia 催要合同文件，你刚发过去。', 'type': 'translate', 'instruction_zh': '翻译成英文', 'prompt': '我已经把文件发给你了，你看一下。', 'hint': 'send',
     'answers': ["I've sent you the file. Can you take a look?", 'I have sent you the file, please take a look.'], 'explanation_zh': '强调现在已经完成、对方现在可以看，用现在完成时。'},
    {'context_zh': 'Mia 寒暄，问你在这座城市住了多久。', 'type': 'translate', 'instruction_zh': '翻译成英文', 'prompt': '我在纽约住了两年了。', 'hint': 'for',
     'answers': ["I've lived in New York for two years.", "I've been living in New York for two years."], 'explanation_zh': '持续到现在的状态，用 have lived / have been living + for。'},
    {'context_zh': '她提到要用一个新的项目管理工具。', 'type': 'translate', 'instruction_zh': '翻译成英文', 'prompt': '你以前用过这个工具吗？', 'hint': 'ever',
     'answers': ['Have you ever used this tool before?', 'Have you used this tool before?'], 'explanation_zh': '问经历用 Have you ever…?'},
    {'context_zh': '会后同事 Leo 问你看没看他的邮件。', 'type': 'fill', 'instruction_zh': '用括号里的词填空', 'prompt': "Sorry, I ___ the email yet. I'll check it after lunch.", 'hint': 'not read',
     'answers': ["haven't read", 'have not read'], 'explanation_zh': 'yet 用在否定句的现在完成时里。'},
    {'context_zh': '你向 Leo 介绍新来的设计师 Ana。', 'type': 'fill', 'instruction_zh': '用括号里的词填空', 'prompt': 'She ___ at the company since March.', 'hint': 'work',
     'answers': ['has worked', 'has been working'], 'explanation_zh': 'since 表示从某时起持续到现在。'},
    {'context_zh': '你发现自己的周报写错了时间。', 'type': 'fix', 'instruction_zh': '找出并改正错误，写出整句', 'prompt': 'I have finished the slides yesterday.', 'hint': '',
     'answers': ['I finished the slides yesterday.'], 'explanation_zh': 'yesterday 是具体过去时间，要用一般过去时。'},
    {'context_zh': '十分钟前的会刚开完，经理问会议情况。', 'type': 'transform', 'instruction_zh': '用 just 改写，表示“刚刚”', 'prompt': 'The meeting ended a minute ago.', 'hint': 'just',
     'answers': ['The meeting has just ended.', "The meeting's just ended."], 'explanation_zh': 'just 放在 have/has 和过去分词之间。'},
    {'context_zh': '下班前，经理问新功能做到哪了。', 'type': 'situation', 'instruction_zh': '用英文说出你会怎么说', 'prompt': '经理问你新功能的进度。你已经写完代码，但还没测试。', 'hint': 'already … yet',
     'answers': ["I've already finished the code, but I haven't tested it yet."], 'explanation_zh': 'already 和 yet 配合完成时汇报进度。'},
]


SERIES = {
    'title': 'First Month at Northwind', 'title_zh': '入职第一个月',
    'premise_zh': '你刚加入纽约一家中型科技公司。这个月你要在新团队站稳脚跟、搞定第一个客户，同时适应新公寓和邻居。',
    'your_role_zh': '刚入职的软件工程师', 'setting_zh': '纽约，布鲁克林的一间公寓和曼哈顿的 Northwind 办公室',
    'cast': [
        {'name': 'Dana', 'gender': 'female', 'role': 'your engineering manager', 'relation_zh': '直属经理', 'persona_zh': '热情但压力很大，习惯先答应客户', 'voice': 'Late 30s, warm but rushed, American accent.'},
        {'name': 'Marcus', 'gender': 'male', 'role': 'a product director at your client', 'relation_zh': '最重要的客户', 'persona_zh': '外向健谈，但对交付要求很高', 'voice': 'Early 40s, upbeat, Midwestern accent.'},
        {'name': 'Priya', 'gender': 'female', 'role': 'a marketing manager', 'relation_zh': '跨部门同事', 'persona_zh': '着急、不懂技术，但很讲义气', 'voice': 'Early 30s, fast, clipped.'},
        {'name': 'Sam', 'gender': 'male', 'role': 'your upstairs neighbour', 'relation_zh': '楼上邻居，后来成了朋友', 'persona_zh': '随和幽默，什么都知道一点', 'voice': 'Late 20s, laid-back New York accent.'},
    ],
    'episodes': [
        {'no': 1, 'title': 'The Deadline', 'title_zh': '提前的截止日期', 'category': 'work', 'partner': 'Dana', 'beat_zh': 'Dana 告诉你客户要求提前上线，你要说明风险并争取替代方案。'},
        {'no': 2, 'title': 'Hold the Door', 'title_zh': '电梯里的邻居', 'category': 'life', 'partner': 'Sam', 'beat_zh': '第一次见到楼上的 Sam，介绍自己并问附近哪里好。'},
        {'no': 3, 'title': 'Small Talk', 'title_zh': '会前寒暄', 'category': 'work', 'partner': 'Marcus', 'beat_zh': '和客户 Marcus 第一次见面，先寒暄建立关系。'},
        {'no': 4, 'title': 'What Happened Last Night', 'title_zh': '昨晚的故障', 'category': 'work', 'partner': 'Priya', 'beat_zh': '线上出了故障，Priya 需要一句能对外说的话。'},
        {'no': 5, 'title': 'The Party Upstairs', 'title_zh': '楼上的聚会', 'category': 'life', 'partner': 'Sam', 'beat_zh': 'Sam 邀请你参加聚会，你要接受或得体地婉拒。'},
        {'no': 6, 'title': 'One-on-One', 'title_zh': '一对一', 'category': 'work', 'partner': 'Dana', 'beat_zh': '月中一对一，Dana 给你反馈，你也要提出自己的需要。'},
        {'no': 7, 'title': 'Scope Creep', 'title_zh': '需求又变了', 'category': 'work', 'partner': 'Marcus', 'beat_zh': 'Marcus 想在不改期限的情况下加功能，你要谈判。'},
        {'no': 8, 'title': 'Launch Day', 'title_zh': '上线日', 'category': 'work', 'partner': 'Dana', 'beat_zh': '上线成功，和 Dana 复盘这一个月，争取接下来想做的工作。'},
    ],
}
