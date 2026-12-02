"""Speech-to-text through an OpenAI-compatible ``/audio/transcriptions`` endpoint.

The default is still the browser's own recognition (Web Speech API). It works
in Chrome only when Google's servers are reachable, so it usually fails on
networks in mainland China, and it tends to "tidy up" what was said, which
hides grammar mistakes from the coach. A transcription service gets the
recorded clip of the turn and returns what was said, so the same feedback works
everywhere.
"""
import json
import re
import time
import urllib.error
import urllib.request
import uuid

from parley.core.errors import SpendGuard, UpstreamError

from .llm import ssl_context

PRESETS = {
    'browser': {'label': '浏览器自带（Chrome 需能访问 Google）', 'base_url': '', 'model': ''},
    'siliconflow': {'label': '硅基流动 SenseVoice（国内可用）', 'base_url': 'https://api.siliconflow.cn/v1',
                    'model': 'FunAudioLLM/SenseVoiceSmall'},
    'openai': {'label': 'OpenAI Whisper', 'base_url': 'https://api.openai.com/v1', 'model': 'whisper-1'},
    'custom': {'label': '其他 OpenAI 兼容接口', 'base_url': '', 'model': ''},
}

# Whisper-style models read this as a style hint: keep the learner's own words.
VERBATIM_PROMPT = 'Transcribe exactly what the speaker says, keeping any grammar mistakes, e.g. "I am agree, he go there yesterday."'
_EXTENSIONS = {'audio/webm': 'webm', 'audio/ogg': 'ogg', 'audio/mp4': 'm4a', 'audio/mpeg': 'mp3',
               'audio/wav': 'wav', 'audio/x-wav': 'wav', 'audio/aac': 'aac'}
_TAGS = re.compile(r'<\|[^|>]*\|>')  # SenseVoice language/emotion/event markers


class ASRError(UpstreamError):
    pass


class ASRBudgetExceeded(ASRError):
    status = 402
    code = 'budget_exceeded'


def enabled(cfg):
    return cfg.get('asr_provider', 'browser') not in ('', 'browser')


def endpoint(cfg):
    preset = PRESETS.get(cfg.get('asr_provider'), {})
    base = (cfg.get('asr_base_url') or preset.get('base_url') or '').strip().rstrip('/')
    if not base:
        raise ASRError('还没有填写语音识别服务的 API 地址。')
    return base + '/audio/transcriptions'


def model_name(cfg):
    preset = PRESETS.get(cfg.get('asr_provider'), {})
    return (cfg.get('asr_model') or preset.get('model') or '').strip()


def _multipart(fields, audio, mime):
    boundary = 'parley' + uuid.uuid4().hex
    parts = []
    for name, value in fields.items():
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode('utf-8'))
    filename = 'speech.' + _EXTENSIONS.get(mime, 'webm')
    parts.append(
        (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
         f'Content-Type: {mime}\r\n\r\n').encode('utf-8') + audio + b'\r\n')
    parts.append(f'--{boundary}--\r\n'.encode('utf-8'))
    return b''.join(parts), f'multipart/form-data; boundary={boundary}'


def clean_text(text):
    return re.sub(r'\s+', ' ', _TAGS.sub('', str(text or ''))).strip()


def transcribe(cfg, audio, mime, timeout=60):
    """Return ``(text, latency_ms)`` for one recorded turn."""
    if not enabled(cfg):
        raise ASRError('当前使用浏览器自带的语音识别。')
    key = (cfg.get('asr_api_key') or '').strip()
    if not key:
        raise ASRError('还没有填写语音识别服务的 API key。')
    message = SpendGuard.refusal(cfg, 'tts')
    if message:
        raise ASRBudgetExceeded(message)
    fields = {'model': model_name(cfg), 'response_format': 'json'}
    if cfg.get('asr_provider') in ('openai', 'custom'):
        fields.update({'language': 'en', 'prompt': VERBATIM_PROMPT})
    body, content_type = _multipart(fields, audio, mime)
    request = urllib.request.Request(endpoint(cfg), data=body, method='POST', headers={
        'Authorization': f'Bearer {key}', 'Content-Type': content_type,
    })
    started = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=ssl_context()) as response:
            payload = json.loads(response.read().decode('utf-8') or '{}')
    except urllib.error.HTTPError as err:
        detail = err.read().decode('utf-8', 'replace')[:200]
        if err.code in (401, 403):
            raise ASRError('语音识别服务拒绝了 API key，请检查设置。')
        raise ASRError(f'语音识别失败（{err.code}）：{detail}')
    except (urllib.error.URLError, TimeoutError, OSError) as err:
        raise ASRError(f'连不上语音识别服务：{getattr(err, "reason", err)}')
    except ValueError:
        raise ASRError('语音识别服务返回了无法解析的结果。')
    return clean_text(payload.get('text')), int((time.monotonic() - started) * 1000)
