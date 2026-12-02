"""Explainable learner profile used to personalise scenario generation.

This module deliberately does not call a model.  It turns the learner's recent
practice records into a small, bounded set of signals that can be shown in the
UI and inserted into the scenario prompt.
"""
from __future__ import annotations

import json
from datetime import timedelta

from parley.content import grammar as grammar_content
from parley.content.prompts import ERROR_TYPES
from parley.db.connection import now, today
from parley.services import grammar as grammar_service
from parley.services.stats import transfer_stats

DIFFICULTY_LABEL = {1: '轻松', 2: '适中', 3: '有压力'}

# The scenario generator uses English function names; these keywords let us
# map them back to a stable, user-facing coverage model without another model.
FUNCTIONS = (
    ('request', '提出请求', 'request', ('request', 'ask for', 'asking')),
    ('refuse', '拒绝', 'refusing', ('refus', 'declin', 'say no', 'push back')),
    ('complain', '投诉 / 抱怨', 'complaining', ('complain', 'complaint')),
    ('negotiate', '协商', 'negotiating', ('negotiat', 'deadline', 'bargain')),
    ('clarify', '澄清', 'clarifying', ('clarif', 'confirm understanding', 'what do you mean')),
    ('apologise', '道歉', 'apologising', ('apolog', 'sorry')),
    ('persuade', '说服', 'persuading', ('persuad', 'convince')),
    ('small_talk', '闲聊', 'small talk', ('small talk', 'chat', 'party', 'networking')),
    ('feedback', '给反馈', 'giving feedback', ('feedback', 'critique', 'review')),
    ('misunderstanding', '处理误会', 'handling a misunderstanding',
     ('misunderstand', 'miscommunication', 'wrong')),
)


def _json(value, fallback):
    try:
        parsed = json.loads(value or '')
        return parsed if isinstance(parsed, type(fallback)) else fallback
    except (TypeError, ValueError):
        return fallback


def _limited(items, limit=3):
    return items[:limit]


def _function_counts(db):
    since = (today() - timedelta(days=30)).isoformat()
    counts = {key: 0 for key, _, _, _ in FUNCTIONS}
    labels = {}
    for row in db.execute(
        '''SELECT data FROM scenarios
           WHERE created_at>=? AND custom=0
           ORDER BY id DESC LIMIT 80''', (since,)
    ):
        data = _json(row['data'], {})
        functions = data.get('functions') if isinstance(data.get('functions'), list) else []
        functions_zh = data.get('functions_zh') if isinstance(data.get('functions_zh'), list) else []
        for index, value in enumerate(functions):
            text = str(value or '').lower()
            if not text:
                continue
            label = str(functions_zh[index] or '') if index < len(functions_zh) else ''
            for key, default_label, _, words in FUNCTIONS:
                if any(word in text for word in words):
                    counts[key] += 1
                    labels[key] = label or default_label
                    break
    details = [
        {
            'key': key,
            'label': labels.get(key, default_label),
            'label_en': default_en,
            'count': counts[key],
        }
        for key, default_label, default_en, _ in FUNCTIONS
    ]
    recent = [item for item in details if item['count']]
    recent.sort(key=lambda item: (-item['count'], item['key']))
    uncovered = [item for item in details if not item['count']]
    # When everything has been covered, rotate through the least-practised
    # functions instead of claiming that there are no gaps.
    rotation = sorted(details, key=lambda item: (item['count'], item['key']))
    return _limited(recent, 5), (uncovered or rotation)[:3]


def _recent_scores(db, limit=5):
    rows = db.execute(
        '''SELECT d.data FROM debriefs d
           JOIN conversations c ON c.id=d.conversation_id
           ORDER BY d.created_at DESC, d.id DESC LIMIT ?''', (limit,)
    ).fetchall()
    values = {'task': [], 'grammar': [], 'naturalness': [], 'tone': []}
    sessions = 0
    for row in rows:
        data = _json(row['data'], {})
        scores = data.get('scores') if isinstance(data.get('scores'), dict) else {}
        scored = False
        for key in values:
            try:
                values[key].append(float(scores.get(key)))
                scored = True
            except (TypeError, ValueError):
                pass
        sessions += 1 if scored else 0
    averages = {
        key: round(sum(items) / len(items), 1) if items else None
        for key, items in values.items()
    }
    return (averages if sessions else None), sessions


def _difficulty(level, scores):
    base = {'A2': 1, 'B1': 1, 'B2': 2, 'C1': 3}.get(level, 2)
    task = scores.get('task') if isinstance(scores, dict) else None
    if task is None:
        return base
    if task < 60:
        return max(1, base - 1)
    if task >= 85:
        return min(3, base + 1)
    return base


def _profile_summary(profile, level):
    parts = [level]
    for key in ('name', 'job', 'city'):
        if profile.get(key):
            parts.append(profile[key])
    if profile.get('goals'):
        parts.append('目标：' + profile['goals'])
    if profile.get('interests'):
        parts.append('兴趣：' + profile['interests'])
    return ' · '.join(parts)[:200]


def build_profile(db, cfg):
    """Return a bounded learner model for the dashboard and scenario prompt."""
    level = cfg.get('level', 'B1')
    profile = {
        key: str((cfg.get('profile') or {}).get(key) or '')[:120]
        for key in ('name', 'job', 'city', 'goals', 'interests')
    }
    transfer = transfer_stats(db)
    error_counts = {
        row['error_type']: row['n'] for row in db.execute(
            '''SELECT error_type, COUNT(*) n FROM items
               WHERE kind='mistake' AND deleted=0 AND created_at>=?
                 AND error_type IS NOT NULL AND error_type<>''
               GROUP BY error_type ORDER BY n DESC LIMIT 6''',
            ((today() - timedelta(days=30)).isoformat(),),
        )
    }
    transfer_by_type = {row['type']: row for row in transfer.get('by_type', [])}
    focus_types = []
    for error_type, count in error_counts.items():
        info = transfer_by_type.get(error_type, {})
        focus_types.append({
            'type': error_type,
            'label': ERROR_TYPES.get(error_type, error_type),
            'count': count,
            'recurrence_rate': info.get('rate', 0),
            'appearances': info.get('appearances', 0),
            'status': info.get('status', 'observing'),
        })
    focus_types.sort(key=lambda item: (-item['count'], -item['recurrence_rate'], item['type']))
    focus_types = focus_types[:3]

    recent_functions, gap_functions = _function_counts(db)
    gap_labels = list(dict.fromkeys(item['label'] for item in gap_functions))
    studying = grammar_service.studying_topics(db)
    recommended = grammar_service.recommended_topics(db)
    grammar_focus = []
    for key, reason in [(key, 'studying') for key in studying[:2]] + [
        (key, 'errors') for key in recommended[:2]
    ]:
        topic = grammar_content.TOPIC.get(key)
        if topic and all(item['key'] != key for item in grammar_focus):
            grammar_focus.append({
                'key': key, 'title_zh': topic['title_zh'], 'title_en': topic['title_en'],
                'reason': reason,
            })
    grammar_focus = grammar_focus[:2]

    scores, recent_session_count = _recent_scores(db)
    difficulty = _difficulty(level, scores)
    due = db.execute(
        '''SELECT COUNT(*) FROM items WHERE deleted=0 AND saved=1
           AND suspended=0 AND due<=?''', (now(),)
    ).fetchone()[0]

    summary_parts = []
    if focus_types:
        summary_parts.append(
            '最近最需要盯住的是' + '、'.join(item['label'] for item in focus_types[:2])
        )
    if gap_labels:
        summary_parts.append(
            '接下来会补练' + '、'.join(gap_labels[:2])
        )
    if due:
        summary_parts.append(f'有 {due} 条复习到期，先热身再练新场景')
    summary_parts.append(f'建议难度：{DIFFICULTY_LABEL[difficulty]}')

    reasons = []
    if focus_types:
        top = focus_types[0]
        recurrence = (
            f"，复发率 {top['recurrence_rate']:.0%}"
            if isinstance(top.get('recurrence_rate'), (int, float)) else ''
        )
        reasons.append(
            f"最近 30 天「{top['label']}」出现 {top['count']} 次{recurrence}，新场景会创造自然使用的机会"
        )
    if gap_labels:
        reasons.append('最近没有覆盖到的沟通功能：' + '、'.join(gap_labels))
    if scores and scores.get('task') is not None:
        reasons.append(
            f"最近 {recent_session_count} 场任务分均值 {scores['task']:.0f}，"
            f"因此推荐{DIFFICULTY_LABEL[difficulty]}难度"
        )
    if grammar_focus:
        reasons.append(
            '语法编排会照顾：' + '、'.join(item['title_zh'] for item in grammar_focus)
        )
    if due:
        reasons.append(f'今天有 {due} 条复习到期，先复习再练新场景')
    if not reasons:
        reasons.append('练习记录还少，先用多样化的场景建立基线')

    return {
        'level': level,
        'profile': profile,
        'profile_summary_zh': _profile_summary(profile, level),
        'focus_types': focus_types,
        'recent_functions': recent_functions,
        'gap_functions': gap_labels,
        'gap_function_details': gap_functions,
        'grammar_focus': grammar_focus,
        'recent_scores': scores,
        'recent_average': scores,
        'recent_session_count': recent_session_count,
        'recommended_difficulty': difficulty,
        'review_due': int(due or 0),
        'summary_zh': '；'.join(summary_parts) + '。',
        'reasons': reasons[:4],
    }


def prompt_text(profile):
    """Render a compact, model-friendly version of ``build_profile``."""
    if not isinstance(profile, dict):
        return ''
    lines = [f"- Level: {profile.get('level', 'B1')}"]
    learner = profile.get('profile') if isinstance(profile.get('profile'), dict) else {}
    for key, label in (('job', 'Occupation'), ('goals', 'Goals'), ('interests', 'Interests'), ('city', 'City')):
        if learner.get(key):
            lines.append(f'- {label}: {learner[key]}')
    focus = profile.get('focus_types') or []
    if focus:
        rendered = []
        for item in focus:
            rate = item.get('recurrence_rate')
            rate_text = f", recurrence {rate:.0%}" if isinstance(rate, (int, float)) else ''
            rendered.append(
                f"{item.get('type', 'other')} ({item.get('label', '')}, "
                f"observed {item.get('count', 0)} times{rate_text})"
            )
        lines.append('- Recurring errors / weakest skills: ' + '; '.join(rendered))
    gaps = profile.get('gap_function_details') or []
    if gaps:
        lines.append('- Uncovered communication functions to rotate in: ' + '; '.join(
            f"{item.get('label_en') or item.get('key', '')} ({item.get('label', '')})"
            for item in gaps if isinstance(item, dict)
        ))
    elif profile.get('gap_functions'):
        lines.append('- Communication functions to practise: ' + '; '.join(
            str(item) for item in profile['gap_functions']
        ))
    grammar = profile.get('grammar_focus') or []
    if grammar:
        lines.append('- Grammar opportunities: ' + '; '.join(
            item.get('title_en') or item.get('title_zh') or item.get('key', '')
            for item in grammar
        ))
    lines.append(f"- Recommended difficulty: {profile.get('recommended_difficulty', 2)}/3")
    if profile.get('review_due'):
        lines.append(f"- Review items due now: {profile['review_due']}")
    return '\n'.join(lines)
