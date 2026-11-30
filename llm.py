"""Model access for Parley.

Every provider is reached through the OpenAI-compatible Chat Completions
format (POST {base_url}/chat/completions), which DeepSeek, OpenAI, Qwen,
Kimi, GLM, OpenRouter, SiliconFlow, Ollama and many others support.
Only the Python standard library is used.

The special provider "demo" returns canned content so the app can be
explored (and tested) without an API key.
"""
import json
import re
import ssl
import urllib.error
import urllib.request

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


class LLMError(Exception):
    pass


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
        return urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context())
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
    if cfg.get('provider', 'demo') == 'demo':
        import demo
        return demo.respond(task, messages)
    body = _body(cfg, messages, json_mode, False, temperature, model)
    try:
        with _request(cfg, body, timeout) as resp:
            payload = json.loads(resp.read().decode('utf-8'))
    except ValueError:
        raise LLMError('模型服务返回的不是 JSON。')
    except LLMError as err:
        # Some providers reject response_format; retry once without it.
        if json_mode and 'response_format' in body and ('400' in str(err) or '422' in str(err)):
            body.pop('response_format', None)
            with _request(cfg, body, timeout) as resp:
                payload = json.loads(resp.read().decode('utf-8'))
        else:
            raise
    try:
        return payload['choices'][0]['message'].get('content') or ''
    except (KeyError, IndexError, TypeError):
        raise LLMError('模型服务返回格式无法识别：' + json.dumps(payload)[:300])


def stream(cfg, messages, *, temperature=0.8, task='', model=None, timeout=120):
    """Yield text deltas of one streamed completion."""
    if cfg.get('provider', 'demo') == 'demo':
        import demo
        text = demo.respond(task, messages)
        for piece in re.findall(r'\S+\s*', text):
            yield piece
        return
    body = _body(cfg, messages, False, True, temperature, model)
    with _request(cfg, body, timeout) as resp:
        ctype = resp.headers.get('Content-Type', '')
        if 'event-stream' not in ctype and 'json' in ctype:
            # Provider ignored stream=true.
            payload = json.loads(resp.read().decode('utf-8'))
            yield payload['choices'][0]['message'].get('content') or ''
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
                delta = chunk['choices'][0].get('delta') or {}
            except (ValueError, KeyError, IndexError):
                continue
            if delta.get('content'):
                yield delta['content']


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
