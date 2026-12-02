"""Model access for Parley.

Every provider is reached through the OpenAI-compatible Chat Completions
format (POST {base_url}/chat/completions), which DeepSeek, OpenAI, Qwen,
Kimi, GLM, OpenRouter, SiliconFlow, Ollama and many others support.
Only the Python standard library is used.

The special provider "demo" returns canned content so the app can be
explored (and tested) without an API key.
"""
import json
import random
import re
import ssl
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from contextvars import ContextVar

from parley.core.errors import SpendGuard, UpstreamError

try:
    import certifi
except ImportError:
    certifi = None

PRESETS = {
    'demo': {'label': '演示模式（无需 API）', 'base_url': '', 'model': 'demo'},
    'deepseek': {'label': 'DeepSeek', 'base_url': 'https://api.deepseek.com', 'model': 'deepseek-flash'},
    'openai': {'label': 'OpenAI', 'base_url': 'https://api.openai.com/v1', 'model': 'gpt-4o-mini'},
    'qwen': {'label': '通义千问 DashScope', 'base_url': 'https://dashscope.aliyuncs.com/compatible-mode/v1', 'model': 'qwen-plus'},
    'moonshot': {'label': 'Kimi / Moonshot', 'base_url': 'https://api.moonshot.cn/v1', 'model': 'kimi-latest'},
    'zhipu': {'label': '智谱 GLM', 'base_url': 'https://open.bigmodel.cn/api/paas/v4', 'model': 'glm-4-flash'},
    'siliconflow': {'label': '硅基流动 SiliconFlow', 'base_url': 'https://api.siliconflow.cn/v1', 'model': 'deepseek-ai/DeepSeek-V3'},
    'openrouter': {'label': 'OpenRouter', 'base_url': 'https://openrouter.ai/api/v1', 'model': 'deepseek/deepseek-chat'},
    'ollama': {'label': 'Ollama（本机模型）', 'base_url': 'http://localhost:11434/v1', 'model': 'qwen2.5:14b'},
    'custom': {'label': '其他 OpenAI 兼容服务', 'base_url': '', 'model': ''},
}


class LLMError(UpstreamError):
    pass


class LLMBudgetExceeded(LLMError):
    """Refused before calling the provider: the account's budget is used up."""

    status = 402
    code = 'budget_exceeded'


def _check_budget(cfg):
    message = SpendGuard.refusal(cfg, 'llm')
    if message:
        raise LLMBudgetExceeded(message)


MAX_ATTEMPTS = 3
_RETRYABLE_STATUS = {408, 409, 425, 429, 500, 502, 503, 504}


def _elapsed_ms(started):
    return max(0, int((time.monotonic() - started) * 1000))


def _retryable(err):
    """Whether a failed request is safe to send again."""
    text = str(err or '')
    match = re.search(r'返回\s*(\d{3})', text)
    if match:
        return int(match.group(1)) in _RETRYABLE_STATUS
    lowered = text.lower()
    return any(marker in lowered for marker in (
        '连不上', '超时', 'timeout', 'timed out', 'connection', 'network',
        'temporarily unavailable', 'temporary failure',
    ))


def _backoff(attempt):
    """Exponential backoff with bounded jitter, in seconds."""
    base = 0.8
    return min(8.0, base * (2 ** max(0, attempt - 1)) + random.uniform(0, base * 0.4))


def _zero_usage():
    return {'prompt_tokens': 0, 'completion_tokens': 0, 'total_tokens': 0}


_usage_sink = ContextVar('parley_usage_sink', default=None)


@contextmanager
def capture_usage(sink):
    """Call ``sink(event)`` for every billable request made in this context."""
    token = _usage_sink.set(sink)
    try:
        yield
    finally:
        _usage_sink.reset(token)


def estimate_tokens(text):
    """Rough token count used only when a provider omits its usage object."""
    text = text or ''
    cjk = sum(1 for ch in text if ord(ch) > 0x2E80)
    words = len(re.findall(r"[A-Za-z0-9']+", text))
    punct = sum(1 for ch in text if ch in '.,!?;:()[]{}"“”‘’—-')
    return max(1, cjk + int(words * 1.3) + punct // 2)


def _tokens_from(usage):
    usage = usage if isinstance(usage, dict) else {}
    prompt = usage.get('prompt_tokens', usage.get('input_tokens'))
    completion = usage.get('completion_tokens', usage.get('output_tokens'))
    total = usage.get('total_tokens')
    try:
        prompt = int(prompt or 0)
    except (TypeError, ValueError):
        prompt = 0
    try:
        completion = int(completion or 0)
    except (TypeError, ValueError):
        completion = 0
    try:
        total = int(total or 0)
    except (TypeError, ValueError):
        total = 0
    details = usage.get('prompt_tokens_details') if isinstance(usage.get('prompt_tokens_details'), dict) else {}
    cached = usage.get('prompt_cache_hit_tokens', details.get('cached_tokens'))
    try:
        cached = int(cached or 0)
    except (TypeError, ValueError):
        cached = 0
    return prompt, completion, total or prompt + completion, cached


def _report(cfg, task, model, *, usage=None, prompt_text='', completion_text='', estimated=False,
            latency_ms=0, status='ok', attempts=1):
    sink = _usage_sink.get()
    if not sink:
        return
    if usage:
        prompt, completion, total, cached = _tokens_from(usage)
    else:
        prompt = estimate_tokens(prompt_text)
        completion = estimate_tokens(completion_text)
        total, cached, estimated = prompt + completion, 0, True
    try:
        sink({'provider': cfg.get('provider') or '', 'model': model or '', 'task': task or '',
              'prompt_tokens': prompt, 'completion_tokens': completion, 'total_tokens': total,
              'cached_tokens': cached, 'estimated': bool(estimated),
              'latency_ms': max(0, int(latency_ms or 0)),
              'status': str(status or 'ok')[:20], 'attempts': max(1, int(attempts or 1))})
    except Exception:
        # Usage bookkeeping must never break an otherwise successful model call.
        pass


def _prompt_text(messages):
    return '\n'.join(str(m.get('content') or '') for m in (messages or []) if isinstance(m, dict))


def ssl_context():
    """Use certifi's root store when available.

    Some Python installs (notably pyenv on macOS) leave OpenSSL without a usable
    system root store, so api.deepseek.com fails with CERTIFICATE_VERIFY_FAILED
    even though curl and browsers connect fine.
    """
    if certifi:
        return ssl.create_default_context(cafile=certifi.where())
    return ssl.create_default_context()


def _endpoint(base_url):
    base = (base_url or '').strip().rstrip('/')
    if not base:
        raise LLMError('还没有填写 API 地址。请在“设置”里选择服务商。')
    if base.endswith('/chat/completions'):
        return base
    return base + '/chat/completions'


def _body(cfg, messages, json_mode, stream, temperature, model):
    body = {
        'model': model or cfg.get('model') or '',
        'messages': messages,
        'temperature': temperature,
        'stream': stream,
    }
    if json_mode and cfg.get('json_mode', True):
        body['response_format'] = {'type': 'json_object'}
    extra = (cfg.get('extra') or '').strip()
    if extra:
        try:
            body.update(json.loads(extra))
        except ValueError:
            raise LLMError('“额外请求参数”不是有效的 JSON。')
    return body


def _request(cfg, body, timeout):
    data = json.dumps(body).encode('utf-8')
    req = urllib.request.Request(_endpoint(cfg.get('base_url')), data=data, method='POST')
    req.add_header('Content-Type', 'application/json')
    req.add_header('Accept', 'text/event-stream' if body.get('stream') else 'application/json')
    key = (cfg.get('api_key') or '').strip()
    if key:
        req.add_header('Authorization', 'Bearer ' + key)
    if 'openrouter.ai' in (cfg.get('base_url') or ''):
        req.add_header('X-Title', 'Parley')
    try:
        return urllib.request.urlopen(req, timeout=timeout, context=ssl_context())
    except urllib.error.HTTPError as err:
        detail = err.read().decode('utf-8', 'replace')[:400]
        hint = {401: 'API key 无效或已过期。', 402: '账户余额不足。', 403: '没有权限调用这个模型。',
                404: '地址或模型名不对。', 429: '请求太频繁或额度用尽，稍后再试。'}.get(err.code, '')
        raise LLMError(f'模型服务返回 {err.code}。{hint} {detail}'.strip())
    except urllib.error.URLError as err:
        raise LLMError(f'连不上模型服务：{err.reason}。请检查网络或 API 地址。')
    except TimeoutError:
        raise LLMError('模型服务响应超时。')


def complete(cfg, messages, *, json_mode=False, temperature=0.7, task='', model=None, timeout=120):
    """Return the full text of one completion."""
    started = time.monotonic()
    if cfg.get('provider', 'demo') == 'demo':
        from ..content import demo
        text = demo.respond(task, messages)
        _report(cfg, task, model or cfg.get('model') or 'demo', prompt_text=_prompt_text(messages),
                completion_text=text, latency_ms=_elapsed_ms(started))
        return text
    _check_budget(cfg)
    body = _body(cfg, messages, json_mode, False, temperature, model)
    attempts = 0
    last = None
    payload = None
    while attempts < MAX_ATTEMPTS:
        attempts += 1
        try:
            with _request(cfg, body, timeout) as resp:
                payload = json.loads(resp.read().decode('utf-8'))
            break
        except ValueError:
            _report(cfg, task, body.get('model'), usage=_zero_usage(), status='error',
                    attempts=attempts, latency_ms=_elapsed_ms(started))
            raise LLMError('模型服务返回的不是 JSON。')
        except LLMError as err:
            last = err
            text = str(err)
            # Some providers reject response_format; retry once without it.
            if (json_mode and 'response_format' in body and attempts < MAX_ATTEMPTS
                    and ('400' in text or '422' in text)):
                body.pop('response_format', None)
                time.sleep(_backoff(attempts))
                continue
            if attempts < MAX_ATTEMPTS and _retryable(err):
                time.sleep(_backoff(attempts))
                continue
            _report(cfg, task, body.get('model'), usage=_zero_usage(), status='error',
                    attempts=attempts, latency_ms=_elapsed_ms(started))
            raise
    if payload is None:
        _report(cfg, task, body.get('model'), usage=_zero_usage(), status='error',
                attempts=attempts, latency_ms=_elapsed_ms(started))
        raise last or LLMError('模型服务暂时不可用。')
    try:
        text = payload['choices'][0]['message'].get('content') or ''
    except (KeyError, IndexError, TypeError):
        _report(cfg, task, body.get('model'), usage=payload.get('usage') or _zero_usage(),
                status='error', attempts=attempts, latency_ms=_elapsed_ms(started))
        raise LLMError('模型服务返回格式无法识别：' + json.dumps(payload)[:300])
    _report(cfg, task, body.get('model'), usage=payload.get('usage'),
            prompt_text=_prompt_text(messages), completion_text=text,
            attempts=attempts, latency_ms=_elapsed_ms(started))
    return text


def stream(cfg, messages, *, temperature=0.8, task='', model=None, timeout=120):
    """Yield text deltas of one streamed completion."""
    started = time.monotonic()
    if cfg.get('provider', 'demo') == 'demo':
        from ..content import demo
        text = demo.respond(task, messages)
        for piece in re.findall(r'\S+\s*', text):
            yield piece
        _report(cfg, task, model or cfg.get('model') or 'demo', prompt_text=_prompt_text(messages),
                completion_text=text, latency_ms=_elapsed_ms(started))
        return
    _check_budget(cfg)
    body = _body(cfg, messages, False, True, temperature, model)
    stream_options = body.get('stream_options') if isinstance(body.get('stream_options'), dict) else {}
    stream_options.setdefault('include_usage', True)
    body['stream_options'] = stream_options
    attempts = 0
    resp = None
    while attempts < MAX_ATTEMPTS:
        attempts += 1
        try:
            resp = _request(cfg, body, timeout)
            break
        except LLMError as err:
            text = str(err)
            if ('stream_options' in text or 'include_usage' in text) and attempts < MAX_ATTEMPTS:
                body.pop('stream_options', None)
                time.sleep(_backoff(attempts))
                continue
            if attempts < MAX_ATTEMPTS and _retryable(err):
                time.sleep(_backoff(attempts))
                continue
            _report(cfg, task, body.get('model'), usage=_zero_usage(), status='error',
                    attempts=attempts, latency_ms=_elapsed_ms(started))
            raise
    status = 'ok'
    usage = None
    parts = []
    try:
        with resp:
            ctype = resp.headers.get('Content-Type', '')
            if 'event-stream' not in ctype and 'json' in ctype:
                # Provider ignored stream=true.
                payload = json.loads(resp.read().decode('utf-8'))
                text = payload['choices'][0]['message'].get('content') or ''
                parts.append(text)
                usage = payload.get('usage')
                yield text
                return
            for raw in resp:
                line = raw.decode('utf-8', 'replace').strip()
                if not line.startswith('data:'):
                    continue
                data = line[5:].strip()
                if data == '[DONE]':
                    break
                try:
                    chunk = json.loads(data)
                except ValueError:
                    continue
                if chunk.get('usage'):
                    usage = chunk['usage']
                choices = chunk.get('choices') or []
                if not choices:
                    continue
                delta = choices[0].get('delta') or {}
                if delta.get('content'):
                    parts.append(delta['content'])
                    yield delta['content']
    except Exception:
        status = 'error'
        raise
    finally:
        # Also runs when the caller stops early (the learner left the page): the tokens were still billed.
        failed_before_output = status == 'error' and not parts and not usage
        _report(cfg, task, body.get('model'),
                usage=_zero_usage() if failed_before_output else usage,
                prompt_text=_prompt_text(messages), completion_text=''.join(parts),
                status=status, attempts=attempts, latency_ms=_elapsed_ms(started))


def complete_json(cfg, messages, *, temperature=0.6, task='', model=None, timeout=180):
    """Return a parsed JSON object, retrying once if the model's output is not valid JSON."""
    text = complete(cfg, messages, json_mode=True, temperature=temperature, task=task, model=model, timeout=timeout)
    try:
        return extract_json(text)
    except ValueError:
        retry = messages + [
            {'role': 'assistant', 'content': text[:4000]},
            {'role': 'user', 'content': 'That was not valid JSON. Reply again with only the JSON object, no prose, no code fences.'},
        ]
        text = complete(cfg, retry, json_mode=True, temperature=0.2, task=task, model=model, timeout=timeout)
        try:
            return extract_json(text)
        except ValueError:
            raise LLMError('模型没有按要求返回 JSON，请重试或换一个模型。')


def extract_json(text):
    text = (text or '').strip()
    text = re.sub(r'^<think>.*?</think>', '', text, flags=re.S).strip()
    fence = re.search(r'```(?:json)?\s*(.*?)```', text, flags=re.S)
    if fence:
        text = fence.group(1).strip()
    try:
        value = json.loads(text)
    except ValueError:
        start, end = text.find('{'), text.rfind('}')
        if start < 0 or end <= start:
            raise ValueError('no json')
        value = json.loads(text[start:end + 1])
    if not isinstance(value, dict):
        raise ValueError('not an object')
    return value
