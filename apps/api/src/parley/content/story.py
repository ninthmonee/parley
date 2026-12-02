"""Series (a season of connected episodes with recurring characters) and challenge levels."""
import json

from .prompts import SCENARIO_SCHEMA, LEVELS, _profile_text, _text, _list

EPISODES = 8

PREMISES = [
    ('new_job', '新工作的第一个月', 'Your first month at a new job at a mid-sized tech company in an English-speaking city: onboarding, a demanding manager, a friendly colleague, a tricky client, and life outside work.'),
    ('new_city', '搬到一座新城市', 'You have just moved to a new city in the US: finding your feet with a landlord, neighbours, a new gym, a doctor, and making your first real friends.'),
    ('team_lead', '第一次带团队做项目', 'You have just been made lead of a small team shipping an important project: a skeptical stakeholder, a struggling teammate, a deadline, and a launch.'),
    ('freelance', '独立接项目、和客户打交道', 'You have gone independent and are working with your first English-speaking clients and brand partners: pitching, negotiating rates, handling scope creep, and getting paid.'),
]

SERIES_SCHEMA = '''{
  "title": "English season title, max 6 words",
  "title_zh": "中文剧名",
  "premise_zh": "两三句：这一季讲什么",
  "your_role_zh": "学习者在剧中的身份",
  "setting_zh": "故事发生的城市、公司或社区",
  "cast": [
    {"name": "first name", "gender": "female" | "male", "role": "English job/relationship",
     "relation_zh": "和你的关系", "persona_zh": "性格与说话方式", "voice": "how they sound, in English, for a voice actor"}
  ],
  "episodes": [
    {"no": 1, "title": "English episode title", "title_zh": "中文标题", "category": "work" | "life",
     "partner": "name of the cast member you talk to", "beat_zh": "这一集发生什么、你要达成什么，一两句"}
  ]
}'''


def series_messages(profile, level, premise):
    system = ('You are the showrunner of a short slice-of-life drama used for English speaking practice. The learner is the '
              'main character and every episode is one spoken conversation between the learner and one cast member. '
              'Write grounded, warm, a little funny, with real stakes. Reply with JSON only.')
    user = f'''Create season one.
Premise: {premise}
Learner profile:
{_profile_text(profile)}
- English level: {level}

Requirements:
- 4-5 recurring cast members with distinct personalities, mixed genders. At least one ally and one difficult person.
- Exactly {EPISODES} episodes, about half "work" and half "life". Stakes rise; later episodes call back to earlier ones
  (promises made, problems left open, relationships that changed). Episode {EPISODES} is a satisfying finale.
- Each episode needs a clear goal the learner must reach by talking (ask, explain, negotiate, apologise, persuade, comfort, celebrate…).
- Vary which cast member each episode is with; the main characters appear several times.
Return JSON exactly in this shape:
{SERIES_SCHEMA}'''
    return [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}]


def clean_series(raw):
    cast = []
    for c in _list(raw.get('cast'), 6):
        if isinstance(c, dict) and _text(c.get('name')):
            cast.append({'name': _text(c.get('name'), 40), 'gender': c.get('gender') if c.get('gender') in ('female', 'male') else '',
                         'role': _text(c.get('role'), 80), 'relation_zh': _text(c.get('relation_zh'), 80),
                         'persona_zh': _text(c.get('persona_zh'), 300), 'voice': _text(c.get('voice'), 300)})
    names = {c['name'].lower() for c in cast}
    episodes = []
    for i, e in enumerate(_list(raw.get('episodes'), EPISODES)):
        if not isinstance(e, dict) or not _text(e.get('beat_zh')):
            continue
        partner = _text(e.get('partner'), 40)
        if partner.lower() not in names and cast:
            partner = cast[i % len(cast)]['name']
        episodes.append({'no': len(episodes) + 1, 'title': _text(e.get('title'), 120), 'title_zh': _text(e.get('title_zh'), 120),
                         'category': 'life' if e.get('category') == 'life' else 'work', 'partner': partner,
                         'beat_zh': _text(e.get('beat_zh'), 500)})
    out = {'title': _text(raw.get('title'), 120), 'title_zh': _text(raw.get('title_zh'), 120),
           'premise_zh': _text(raw.get('premise_zh'), 800), 'your_role_zh': _text(raw.get('your_role_zh'), 200),
           'setting_zh': _text(raw.get('setting_zh'), 300), 'cast': cast, 'episodes': episodes}
    if len(cast) < 2 or len(episodes) < 3 or not out['title']:
        raise ValueError('incomplete series')
    return out


def cast_member(series, name):
    for c in series['cast']:
        if c['name'].lower() == (name or '').lower():
            return c
    return series['cast'][0]


def episode_messages(series, ep, recaps, level, weak):
    partner = cast_member(series, ep['partner'])
    history = '\n'.join(f'- Episode {n}: {r}' for n, r in recaps) or '- (this is the first episode)'
    system = ('You turn one episode outline of a drama into a speaking-practice scenario for a Chinese learner of English. '
              'Keep continuity with what already happened. Reply with JSON only.')
    user = f'''Season: {series['title']} / {series['title_zh']}
Premise: {series['premise_zh']}
Setting: {series['setting_zh']}
Learner plays: {series['your_role_zh']}
Cast: {json.dumps(series['cast'], ensure_ascii=False)}

What has happened so far (from the learner's actual conversations):
{history}

Now write Episode {ep['no']}: {ep['title']} / {ep['title_zh']} ({ep['category']})
Outline: {ep['beat_zh']}
The learner talks with {partner['name']} ({partner['role']}). Use exactly that cast member as "partner", with the same gender, persona and voice.
Adjust the outline if earlier episodes went differently than planned; refer back to earlier events where natural, especially in the opening line.
Learner level: {level}. Grammar areas to give natural chances to practise: {', '.join(weak) if weak else 'none'}.
Return JSON {{"scenarios": [one scenario]}} where the scenario has this shape:
{SCENARIO_SCHEMA}'''
    return [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}]


# key, title_zh, description used to generate the scenario, conversations with task score >= 70 needed to unlock
CHALLENGES = [
    ('refund', '拿回不该收的钱', 'You were charged twice for a subscription. Call support and get a full refund for the duplicate charge, not credit.', 1),
    ('no_to_boss', '拒绝不合理的需求', 'Your manager asks you to take on a big extra project this week when you are already overloaded. Say no without damaging the relationship and agree a realistic alternative.', 2),
    ('deposit', '要回押金', 'You moved out and your landlord is keeping most of your security deposit for "damage" that was already there. Get it back.', 3),
    ('angry_client', '安抚愤怒的客户', 'A client is furious because a release broke their workflow. Calm them down, take responsibility appropriately, and agree on a fix and timeline.', 5),
    ('interview', '面试里的压力问题', 'A job interview where the interviewer asks tough questions: a failure, a gap, why you left, and a conflict with a colleague.', 7),
    ('medical_bill', '医疗账单争议', 'You received a surprise medical bill. Call the billing office, understand the charges, and get it reduced or put on a payment plan.', 9),
    ('disagree_meeting', '在会上公开反对', 'In a meeting, a senior colleague proposes a plan you think will fail. Disagree in front of others, persuasively and respectfully.', 12),
    ('raise', '谈加薪', 'Your annual review. Ask for a raise, back it with your achievements, handle the pushback, and get a concrete commitment.', 15),
]


def challenge_request(desc):
    return (f'{desc} This is a boss-level challenge: difficulty 3, the partner is realistic but tough and does not give in easily; '
            'the goal must be concrete and the success criteria demanding.')
