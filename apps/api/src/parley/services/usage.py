"""Model and speech usage events, attribution and summaries."""
import json
import re
import sqlite3
import threading
from contextlib import contextmanager
from datetime import timedelta

from parley.core.errors import SpendGuard
from parley.core.observability import fields, log, request_id
from parley.core.settings import load_config
from parley.db.connection import connect, init_db, now, today
from parley.providers import llm, pricing

USAGE_LOCK = threading.Lock()

_PRICED = 'priced=1 AND cost IS NOT NULL'
_LLM = "COALESCE(kind,'llm')<>'tts'"
_TTS = "COALESCE(kind,'llm')='tts'"
_METRIC_SQL = f'''
    COUNT(*) AS calls,
    COALESCE(SUM(prompt_tokens),0) AS prompt_tokens,
    COALESCE(SUM(cached_tokens),0) AS cached_tokens,
    COALESCE(SUM(completion_tokens),0) AS completion_tokens,
    COALESCE(SUM(total_tokens),0) AS total_tokens,
    COALESCE(SUM(chars),0) AS chars,
    COALESCE(SUM(CASE WHEN {_PRICED} THEN cost ELSE 0 END),0) AS cost,
    COALESCE(SUM(CASE WHEN {_PRICED} AND {_LLM} THEN cost ELSE 0 END),0) AS llm_cost,
    COALESCE(SUM(CASE WHEN {_PRICED} AND {_TTS} THEN cost ELSE 0 END),0) AS tts_cost,
    COALESCE(SUM(CASE WHEN {_PRICED} THEN 1 ELSE 0 END),0) AS priced_calls,
    COALESCE(SUM(CASE WHEN {_PRICED} AND {_LLM} THEN 1 ELSE 0 END),0) AS llm_priced_calls,
    COALESCE(SUM(CASE WHEN {_PRICED} AND {_TTS} THEN 1 ELSE 0 END),0) AS tts_priced_calls,
    COALESCE(SUM(CASE WHEN estimated=1 THEN 1 ELSE 0 END),0) AS estimated_calls,
    COALESCE(SUM(CASE WHEN {_TTS} THEN 1 ELSE 0 END),0) AS tts_calls,
    COALESCE(SUM(CASE WHEN {_LLM} THEN 1 ELSE 0 END),0) AS llm_calls,
    COALESCE(SUM(CASE WHEN COALESCE(status,'ok')='error' THEN 1 ELSE 0 END),0) AS errors,
    COALESCE(SUM(CASE WHEN COALESCE(status,'ok')<>'error' THEN 1 ELSE 0 END),0) AS success_calls,
    COALESCE(SUM(latency_ms),0) AS total_latency_ms,
    COALESCE(MAX(latency_ms),0) AS max_latency_ms,
    COALESCE(SUM(attempts),0) AS attempts
'''
_METRIC_KEYS = (
    'calls', 'prompt_tokens', 'cached_tokens', 'completion_tokens', 'total_tokens',
    'chars', 'cost', 'llm_cost', 'tts_cost', 'priced_calls', 'llm_priced_calls',
    'tts_priced_calls', 'estimated_calls', 'tts_calls', 'llm_calls', 'errors',
    'success_calls', 'total_latency_ms', 'max_latency_ms', 'attempts',
)
_TOKEN_KEYS = ('prompt_tokens', 'cached_tokens', 'completion_tokens', 'total_tokens', 'chars')


def record_usage(event, conversation_id=None, job_id=None):
    """Persist one provider-reported (or estimated) model call."""
    try:
        init_db()
        cfg = load_config()
        prompt = int(event.get('prompt_tokens') or 0)
        completion = int(event.get('completion_tokens') or 0)
        total = int(event.get('total_tokens') or prompt + completion)
        cached = int(event.get('cached_tokens') or 0)
        chars = int(event.get('chars') or 0)
        latency_ms = max(0, int(event.get('latency_ms') or 0))
        status = str(event.get('status') or 'ok').strip().lower()[:20] or 'ok'
        attempts = max(1, int(event.get('attempts') or 1))
        kind = 'tts' if event.get('kind') == 'tts' else 'llm'
        if kind == 'tts':
            amount, price = pricing.tts_cost(cfg, event.get('provider'), event.get('model'), chars)
        else:
            amount, price = pricing.cost(cfg, event.get('provider'), event.get('model'), prompt, completion)
        priced = 1 if price.get('priced') and amount is not None else 0
        with USAGE_LOCK:
            with connect() as db:
                db.execute(
                    '''INSERT INTO usage_events(kind, task, conversation_id, job_id, provider, model,
                       prompt_tokens, cached_tokens, completion_tokens, total_tokens, chars, cost, priced,
                       estimated, latency_ms, status, attempts, request_id, created_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                    (kind, str(event.get('task') or '')[:80], conversation_id, job_id,
                     str(event.get('provider') or '')[:60], str(event.get('model') or '')[:160],
                     prompt, cached, completion, total, chars, amount if priced else None, priced,
                     1 if event.get('estimated') else 0, latency_ms, status, attempts,
                     request_id(), now()),
                )
    except Exception:
        # Never fail the user's request over bookkeeping, but do not lose it silently.
        log.exception('usage not recorded ' + fields(id=request_id(), task=event.get('task')))


@contextmanager
def capture_request_usage(path, job_id=None):
    """Record every model call made while handling one request."""
    conversation_id = request_conversation_id(path)
    with llm.capture_usage(lambda event: record_usage(event, conversation_id, job_id)):
        yield


def request_conversation_id(path, data=None):
    """Best-effort attribution of one API request to a conversation."""
    m = re.match(r'^/api/conversations/(\d+)(?:/|$)', path or '')
    if m:
        return int(m.group(1))
    m = re.match(r'^/api/messages/(\d+)(?:/|$)', path or '')
    if m:
        try:
            with connect() as db:
                row = db.execute(
                    'SELECT conversation_id FROM messages WHERE id=?', (int(m.group(1)),)
                ).fetchone()
                return row['conversation_id'] if row else None
        except sqlite3.Error:
            return None
    return None


def usage_totals(rows):
    """Aggregate an already-fetched sequence of events.

    The summary endpoints use SQL aggregation; this helper stays for small
    per-conversation callers and older imports.
    """
    agg = {key: 0 for key in _METRIC_KEYS}
    for r in rows:
        agg['calls'] += 1
        for key in _TOKEN_KEYS:
            agg[key] += int(r[key] or 0)
        kind = str(r['kind'] or 'llm')
        if kind == 'tts':
            agg['tts_calls'] += 1
        else:
            agg['llm_calls'] += 1
        if r['priced'] and r['cost'] is not None:
            amount = float(r['cost'] or 0)
            agg['priced_calls'] += 1
            agg['cost'] += amount
            if kind == 'tts':
                agg['tts_priced_calls'] += 1
                agg['tts_cost'] += amount
            else:
                agg['llm_priced_calls'] += 1
                agg['llm_cost'] += amount
        agg['estimated_calls'] += int(r['estimated'] or 0)
        status = str(_row_value(r, 'status', 'ok') or 'ok')
        latency = int(_row_value(r, 'latency_ms', 0) or 0)
        agg['errors'] += 1 if status == 'error' else 0
        agg['success_calls'] += 0 if status == 'error' else 1
        agg['total_latency_ms'] += latency
        agg['max_latency_ms'] = max(agg['max_latency_ms'], latency)
        agg['attempts'] += int(_row_value(r, 'attempts', 1) or 1)
    return _finalize_totals(agg)


def _row_value(row, key, default=0):
    try:
        value = row[key]
    except (KeyError, IndexError, TypeError):
        return default
    return default if value is None else value


def _cost_value(total, priced_calls, calls):
    """Return None when every call is unpriced, never a pretend zero."""
    if priced_calls:
        return round(float(total or 0), 6)
    return None if calls else 0.0


def _finalize_totals(row):
    calls = int(_row_value(row, 'calls'))
    priced = int(_row_value(row, 'priced_calls'))
    llm_calls = int(_row_value(row, 'llm_calls'))
    tts_calls = int(_row_value(row, 'tts_calls'))
    llm_priced = int(_row_value(row, 'llm_priced_calls'))
    tts_priced = int(_row_value(row, 'tts_priced_calls'))
    errors = int(_row_value(row, 'errors'))
    success_calls = int(_row_value(row, 'success_calls', max(0, calls - errors)))
    total_latency = int(_row_value(row, 'total_latency_ms'))
    max_latency = int(_row_value(row, 'max_latency_ms'))
    attempts = int(_row_value(row, 'attempts', calls))
    out = {key: int(_row_value(row, key)) for key in _TOKEN_KEYS}
    out.update({
        'calls': calls,
        'cost': _cost_value(row['cost'], priced, calls),
        'llm_cost': _cost_value(row['llm_cost'], llm_priced, llm_calls),
        'tts_cost': _cost_value(row['tts_cost'], tts_priced, tts_calls),
        'priced_calls': priced,
        'unpriced_calls': calls - priced,
        'unpriced': calls - priced,
        'estimated_calls': int(row['estimated_calls'] or 0),
        'llm_calls': llm_calls,
        'tts_calls': tts_calls,
        'llm_priced_calls': llm_priced,
        'tts_priced_calls': tts_priced,
        'errors': errors,
        'success_calls': success_calls,
        'success_rate': round(success_calls / calls, 3) if calls else 1.0,
        'total_latency_ms': total_latency,
        'avg_latency_ms': round(total_latency / calls) if calls else 0,
        'max_latency_ms': max_latency,
        'attempts': attempts,
    })
    return out


def _empty_day(day):
    return {
        'date': day, 'calls': 0, 'prompt_tokens': 0, 'cached_tokens': 0,
        'completion_tokens': 0, 'total_tokens': 0, 'chars': 0, 'cost': 0.0,
        'llm_cost': 0.0, 'tts_cost': 0.0, 'priced_calls': 0, 'unpriced_calls': 0,
        'unpriced': 0, 'estimated_calls': 0, 'llm_calls': 0, 'tts_calls': 0,
        'llm_priced_calls': 0, 'tts_priced_calls': 0, 'errors': 0, 'success_calls': 0,
        'success_rate': 1.0, 'total_latency_ms': 0, 'avg_latency_ms': 0,
        'max_latency_ms': 0, 'attempts': 0,
    }


def conversation_usage(db, cid):
    where, args = 'WHERE conversation_id=?', (cid,)
    out = _finalize_totals(db.execute(
        f'SELECT {_METRIC_SQL} FROM usage_events {where}', args
    ).fetchone())
    models = []
    for r in db.execute(
        f'''SELECT provider, model, {_METRIC_SQL} FROM usage_events {where}
            GROUP BY provider, model
            ORDER BY (COALESCE(SUM(total_tokens),0)+COALESCE(SUM(chars),0)) DESC''',
        args,
    ):
        item = {'provider': r['provider'] or '', 'model': r['model'] or ''}
        item.update(_finalize_totals(r))
        models.append(item)
    tasks = []
    for r in db.execute(
        f'''SELECT COALESCE(NULLIF(task,''),'other') AS task, {_METRIC_SQL}
            FROM usage_events {where}
            GROUP BY COALESCE(NULLIF(task,''),'other')
            ORDER BY (COALESCE(SUM(total_tokens),0)+COALESCE(SUM(chars),0)) DESC''',
        args,
    ):
        item = {'task': r['task'] or 'other'}
        item.update(_finalize_totals(r))
        tasks.append(item)
    out['models'] = models
    out['tasks'] = tasks
    out['price_note'] = pricing.PRICE_NOTE + ' ' + pricing.TTS_PRICE_NOTE
    return out


def budget_refusal(cfg, kind):
    """Why a paid call must not be made now, or None (see core.errors.SpendGuard).

    Only applies when the user switched on ``budget_hard_stop``. Unpriced
    calls cost nothing here, so a custom model without prices never trips it.
    """
    if not cfg.get('budget_hard_stop'):
        return None
    try:
        with connect() as db:
            budget = _budget_summary(db, cfg)
    except sqlite3.Error:
        return None  # never block practice because the ledger could not be read
    what = '模型' if kind == 'llm' else '语音'
    if budget['daily_over']:
        return (f"今天的花费已达到每日预算（{budget['daily_spend']:.2f} / {budget['daily_limit']:.2f} 元），"
                f"已暂停调用付费{what}。明天会自动恢复；也可以在设置里调高预算或关闭“超出预算后停止”。")
    if budget['monthly_over']:
        return (f"本月花费已达到每月预算（{budget['monthly_spend']:.2f} / {budget['monthly_limit']:.2f} 元），"
                f"已暂停调用付费{what}。下个月会自动恢复；也可以在设置里调高预算或关闭“超出预算后停止”。")
    return None


SpendGuard.check = budget_refusal


def _budget_summary(db, cfg=None):
    cfg = cfg if isinstance(cfg, dict) else load_config()
    day = today()
    month_start = day.replace(day=1)
    day_start = day.isoformat()
    month_since = month_start.isoformat()

    def spend(since):
        row = db.execute(
            f'''SELECT COALESCE(SUM(CASE WHEN {_PRICED} THEN cost ELSE 0 END),0) AS cost,
                       COUNT(*) AS calls
                FROM usage_events WHERE created_at>=?''',
            (since,),
        ).fetchone()
        return round(float(row['cost'] or 0), 6), int(row['calls'] or 0)

    daily_spend, daily_calls = spend(day_start)
    monthly_spend, monthly_calls = spend(month_since)
    try:
        daily_limit = max(0.0, float(cfg.get('budget_daily') or 0))
    except (TypeError, ValueError):
        daily_limit = 0.0
    try:
        monthly_limit = max(0.0, float(cfg.get('budget_monthly') or 0))
    except (TypeError, ValueError):
        monthly_limit = 0.0
    try:
        alert_pct = max(50, min(100, int(cfg.get('budget_alert_pct') or 80)))
    except (TypeError, ValueError):
        alert_pct = 80

    import calendar

    days_in_month = calendar.monthrange(day.year, day.month)[1]
    projected_month = round(monthly_spend / max(1, day.day) * days_in_month, 6)

    def pct(value, limit):
        return round(value / limit * 100, 1) if limit > 0 else None

    daily_pct = pct(daily_spend, daily_limit)
    monthly_pct = pct(monthly_spend, monthly_limit)
    return {
        'configured': daily_limit > 0 or monthly_limit > 0,
        'daily_limit': daily_limit,
        'monthly_limit': monthly_limit,
        'alert_pct': alert_pct,
        'daily_spend': daily_spend,
        'monthly_spend': monthly_spend,
        'daily_calls': daily_calls,
        'monthly_calls': monthly_calls,
        'daily_pct': daily_pct,
        'monthly_pct': monthly_pct,
        'daily_over': daily_limit > 0 and daily_spend >= daily_limit,
        'monthly_over': monthly_limit > 0 and monthly_spend >= monthly_limit,
        'hard_stop': bool(cfg.get('budget_hard_stop')),
        'daily_alert': daily_pct is not None and daily_pct >= alert_pct,
        'monthly_alert': monthly_pct is not None and monthly_pct >= alert_pct,
        'projected_month': projected_month,
        'projected_over': monthly_limit > 0 and projected_month >= monthly_limit,
    }


def usage_summary(db, days=30, cfg=None):
    since = '' if not days else (today() - timedelta(days=max(0, days - 1))).isoformat()
    where, args = ('WHERE created_at>=?', (since,)) if since else ('', ())
    totals = _finalize_totals(db.execute(
        f'SELECT {_METRIC_SQL} FROM usage_events {where}', args
    ).fetchone())

    models = []
    for r in db.execute(
        f'''SELECT provider, model, {_METRIC_SQL} FROM usage_events {where}
            GROUP BY provider, model
            ORDER BY (COALESCE(SUM(total_tokens),0)+COALESCE(SUM(chars),0)) DESC''',
        args,
    ):
        item = {'provider': r['provider'] or '', 'model': r['model'] or ''}
        item.update(_finalize_totals(r))
        models.append(item)

    tasks = []
    for r in db.execute(
        f'''SELECT COALESCE(NULLIF(task,''),'other') AS task, {_METRIC_SQL}
            FROM usage_events {where}
            GROUP BY COALESCE(NULLIF(task,''),'other')
            ORDER BY (COALESCE(SUM(total_tokens),0)+COALESCE(SUM(chars),0)) DESC''',
        args,
    ):
        item = {'task': r['task'] or 'other'}
        item.update(_finalize_totals(r))
        tasks.append(item)

    daily = {}
    for r in db.execute(
        f'''SELECT substr(created_at,1,10) AS day, {_METRIC_SQL}
            FROM usage_events {where}
            GROUP BY substr(created_at,1,10)''',
        args,
    ):
        item = _empty_day(r['day'] or '')
        item.update(_finalize_totals(r))
        item['date'] = r['day'] or ''
        daily[item['date']] = item
    by_day = []
    if days:
        start = today() - timedelta(days=max(0, days - 1))
        for i in range(days):
            key = (start + timedelta(days=i)).isoformat()
            by_day.append(daily.get(key, _empty_day(key)))
    else:
        by_day = [daily[k] for k in sorted(daily)]

    recent = []
    for r in db.execute(f'SELECT * FROM usage_events {where} ORDER BY id DESC LIMIT 20', args):
        recent.append({
            'id': r['id'], 'task': r['task'], 'conversation_id': r['conversation_id'],
            'job_id': r['job_id'],
            'provider': r['provider'], 'model': r['model'], 'prompt_tokens': r['prompt_tokens'],
            'completion_tokens': r['completion_tokens'], 'total_tokens': r['total_tokens'],
            'chars': r['chars'], 'kind': r['kind'],
            'cost': (float(r['cost']) if r['priced'] and r['cost'] is not None else None),
            'priced': bool(r['priced']), 'estimated': bool(r['estimated']), 'created_at': r['created_at'],
            'latency_ms': int(r['latency_ms'] or 0), 'status': r['status'] or 'ok',
            'attempts': int(r['attempts'] or 1),
        })
    titles = {}
    cids = [r['conversation_id'] for r in recent if r['conversation_id']]
    if cids:
        marks = ','.join('?' * len(cids))
        for r in db.execute(
            f'''SELECT c.id, s.data FROM conversations c JOIN scenarios s ON s.id=c.scenario_id
                WHERE c.id IN ({marks})''', cids
        ):
            sc = json.loads(r['data'])
            titles[r['id']] = {'title': sc.get('title'), 'title_zh': sc.get('title_zh')}
    for r in recent:
        r.update(titles.get(r['conversation_id']) or {})

    conv_where = where + ' AND conversation_id IS NOT NULL' if where else 'WHERE conversation_id IS NOT NULL'
    top = []
    for r in db.execute(
        f'''SELECT conversation_id, {_METRIC_SQL} FROM usage_events {conv_where}
            GROUP BY conversation_id
            ORDER BY COALESCE(SUM(CASE WHEN {_PRICED} THEN cost ELSE 0 END),0) DESC,
                     (COALESCE(SUM(total_tokens),0)+COALESCE(SUM(chars),0)) DESC
            LIMIT 8''',
        args,
    ):
        item = {'conversation_id': r['conversation_id']}
        item.update(_finalize_totals(r))
        top.append(item)
    if top:
        marks = ','.join('?' * len(top))
        info = {r['id']: r for r in db.execute(
            f'''SELECT c.id, c.day, c.status, s.data FROM conversations c
                JOIN scenarios s ON s.id=c.scenario_id WHERE c.id IN ({marks})''',
            [c['conversation_id'] for c in top],
        )}
        for c in top:
            row = info.get(c['conversation_id'])
            if row:
                sc = json.loads(row['data'])
                c.update(title=sc.get('title'), title_zh=sc.get('title_zh'),
                         day=row['day'], status=row['status'])
    return {
        'days': days, 'since': since, 'currency': 'CNY', 'totals': totals, 'by_model': models,
        'by_task': tasks, 'by_day': by_day, 'recent': recent, 'top_conversations': top,
        'budget': _budget_summary(db, cfg),
        'price_note': pricing.PRICE_NOTE + ' ' + pricing.TTS_PRICE_NOTE,
    }
