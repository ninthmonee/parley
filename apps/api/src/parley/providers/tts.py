"""Human-sounding speech for Parley.

Backends:
- "browser": the browser's built-in voices (handled entirely in the front end)
- "elevenlabs": ElevenLabs Text to Speech (most human-like; v3 supports audio tags such as [sighs])
- "openai" / "siliconflow" / "custom": any OpenAI-compatible POST {base}/audio/speech

Each character gets a stable voice: picked from the female or male pool by a hash of their name,
so Dana always sounds like Dana and Marcus never sounds like Dana.
Audio is cached on disk, so replaying a line costs nothing.
"""
import base64
import hashlib
import json
import os
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
import zlib
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from parley.core.errors import SpendGuard, UpstreamError

from .llm import ssl_context

PRESETS = {
    'browser': {'label': '浏览器自带（免费，机械感较强）', 'base_url': '', 'model': '', 'female': '', 'male': '', 'coach': ''},
    'elevenlabs': {
        'label': 'ElevenLabs（最像真人，推荐）', 'base_url': 'https://api.elevenlabs.io', 'model': 'eleven_v3',
        # Premade voices. "从账户加载音色" in settings replaces these with the voices in your own account.
        'female': 'EXAVITQu4vr4xnSDxMaL,FGY2WhTYpPnrIDTdsKH5,cgSgspJ2msm6clMCkdW9,XrExE9yKIg1WjnnlVkGX',
        'male': 'JBFqnCBsd6RMkjVDRZzb,nPczCjzI2devNBz1zQrb,iP95p4xoKVk53GoZ742B,cjVigY5qzO86Huf0OWal',
        'coach': 'EXAVITQu4vr4xnSDxMaL',
    },
    'deepseek': {
        'label': 'DeepSeek（和对话共用 key，便宜，只有一男一女）', 'base_url': 'https://api.deepseek.com', 'model': '',
        'female': 'stella', 'male': 'tide', 'coach': 'stella',
    },
    'openai': {
        'label': 'OpenAI（可用指令控制语气，2027-01-06 停用）', 'base_url': 'https://api.openai.com/v1', 'model': 'gpt-4o-mini-tts',
        'female': 'marin,coral,sage,shimmer', 'male': 'cedar,ash,ballad,verse', 'coach': 'marin',
    },
    'siliconflow': {
        'label': '硅基流动 CosyVoice', 'base_url': 'https://api.siliconflow.cn/v1', 'model': 'FunAudioLLM/CosyVoice2-0.5B',
        'female': 'anna,bella,claire,diana', 'male': 'alex,benjamin,charles,david', 'coach': 'anna',
    },
    'doubao': {
        'label': '豆包语音 3.0（国内直连，表现力强）', 'base_url': 'https://voice.cn-beijing.volces.com',
        'model': 'doubao-seed-tts-3.0',
        'female': 'multi_female_jenny_v3_uranus_bigtts,multi_female_sarah_v3_uranus_bigtts,multi_female_lisa_v3_uranus_bigtts,multi_female_rachel_p1_v3_uranus_bigtts',
        'male': 'multi_male_jamie_v3_uranus_bigtts,multi_male_michael_v3_uranus_bigtts,multi_male_marcus_v3_uranus_bigtts,multi_male_tim_v3_uranus_bigtts',
        'coach': 'multi_female_jenny_v3_uranus_bigtts',
    },
    'custom': {'label': '其他 OpenAI 兼容语音服务', 'base_url': '', 'model': '', 'female': '', 'male': '', 'coach': ''},
}

FEMALE_NAMES = set('''anna amy alice ashley beth bella chloe claire dana diana elena emily emma grace hannah jenny jess jessica
julia karen kate laura lily linda lisa maria mary megan mia nancy natalie nina olivia priya rachel rose sara sarah sophie
susan taylor tina valerie vanessa zoe hailey kim nicole monica michelle angela'''.split())

TAG = re.compile(r'\[(?:[a-z][a-z \-]{1,24})\]\s*', re.I)


class TTSError(UpstreamError):
    pass


class TTSBudgetExceeded(TTSError):
    """Refused before calling the provider: the account's budget is used up."""

    status = 402
    code = 'budget_exceeded'


_usage_sink = ContextVar('parley_tts_usage_sink', default=None)


@contextmanager
def capture_usage(sink):
    """Call ``sink(event)`` for speech that is actually synthesized."""
    token = _usage_sink.set(sink)
    try:
        yield
    finally:
        _usage_sink.reset(token)


def _report(cfg, text):
    sink = _usage_sink.get()
    if not sink:
        return
    try:
        sink({'kind': 'tts', 'task': 'tts', 'provider': cfg.get('tts_provider') or '',
              'model': cfg.get('tts_model') or '', 'chars': len(strip_tags(text))})
    except Exception:
        pass


_CACHE_LOCK = threading.Lock()


def strip_tags(text):
    return TAG.sub('', text or '').strip()


def guess_gender(name):
    return 'female' if (name or '').strip().lower() in FEMALE_NAMES else 'male'


def _pool(cfg, gender):
    key = 'tts_female' if gender == 'female' else 'tts_male'
    voices = [v.strip() for v in (cfg.get(key) or '').split(',') if v.strip()]
    if not voices:
        voices = [v.strip() for v in (cfg.get('tts_female') or cfg.get('tts_male') or '').split(',') if v.strip()]
    return voices


def pick_voice(cfg, speaker):
    """speaker: {'kind': 'partner', 'name', 'gender', ...} or {'kind': 'coach'}."""
    if speaker.get('kind') == 'coach':
        coach = (cfg.get('tts_coach') or '').strip()
        if coach:
            return coach
        speaker = {'name': 'coach', 'gender': 'female'}
    gender = speaker.get('gender') if speaker.get('gender') in ('female', 'male') else guess_gender(speaker.get('name'))
    pool = _pool(cfg, gender)
    if not pool:
        raise TTSError('还没有配置音色。请在设置的“语音”里填写或加载音色。')
    return pool[zlib.crc32((speaker.get('name') or '').lower().encode()) % len(pool)]


def instructions(speaker):
    if speaker.get('kind') == 'coach':
        return ('Speak like a friendly American English teacher modelling a phrase for a learner: clear, warm, '
                'natural intonation, normal conversational pace, no exaggeration.')
    desc = speaker.get('voice') or ''
    return (f'You are {speaker.get("name", "someone")}, {speaker.get("role", "")}, talking in a real, unscripted conversation. '
            f'{desc} Sound like a real person, not a narrator or an assistant: natural rhythm, small pauses, '
            'relaxed contractions, intonation that follows the meaning and emotion of the words. '
            'Native American English accent unless the description says otherwise.')


def _http(url, body, headers, timeout=60):
    req = urllib.request.Request(url, data=json.dumps(body).encode('utf-8'), method='POST')
    req.add_header('Content-Type', 'application/json')
    for k, v in headers.items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ssl_context()) as resp:
            return resp.read(), resp.headers.get('Content-Type', 'audio/mpeg')
    except urllib.error.HTTPError as err:
        detail = err.read().decode('utf-8', 'replace')[:300]
        hint = {401: 'API key 无效。', 402: '余额不足。', 404: '地址、模型或音色不存在。', 422: '参数不被接受（检查模型和音色）。',
                429: '请求太频繁或额度用尽。'}.get(err.code, '')
        raise TTSError(f'语音服务返回 {err.code}。{hint} {detail}'.strip())
    except urllib.error.URLError as err:
        raise TTSError(f'连不上语音服务：{err.reason}')
    except TimeoutError:
        raise TTSError('语音服务响应超时。')


def _key(cfg):
    key = (cfg.get('tts_api_key') or '').strip()
    if not key:
        # Reuse the chat key when both point at the same service (e.g. OpenAI for chat and speech).
        chat_host = urllib.parse.urlparse(cfg.get('base_url') or '').hostname
        tts_host = urllib.parse.urlparse(cfg.get('tts_base_url') or '').hostname
        if chat_host and chat_host == tts_host:
            key = (cfg.get('api_key') or '').strip()
    if not key:
        raise TTSError('还没有填写语音服务的 API key。')
    return key


def synthesize(cfg, text, speaker):
    provider = cfg.get('tts_provider', 'browser')
    if provider == 'browser':
        raise TTSError('当前使用浏览器自带语音。')
    message = SpendGuard.refusal(cfg, 'tts')
    if message:
        raise TTSBudgetExceeded(message)
    rate = float(cfg.get('rate') or 1.0)
    model = (cfg.get('tts_model') or '').strip()
    voice = pick_voice(cfg, speaker)
    if provider == 'elevenlabs':
        if not cfg.get('tts_tags'):
            text = strip_tags(text)
        base = (cfg.get('tts_base_url') or 'https://api.elevenlabs.io').rstrip('/')
        body = {'text': text, 'model_id': model or 'eleven_v3'}
        if 'v3' in body['model_id']:
            body['voice_settings'] = {'stability': 0.5}
        else:
            body['voice_settings'] = {'stability': 0.4, 'similarity_boost': 0.75, 'style': 0.25, 'use_speaker_boost': True,
                                      'speed': max(0.7, min(1.2, rate))}
        return _http(f'{base}/v1/text-to-speech/{voice}?output_format=mp3_44100_128', body, {'xi-api-key': _key(cfg)})
    text = strip_tags(text)
    if provider == 'deepseek':
        base = (cfg.get('tts_base_url') or 'https://api.deepseek.com').rstrip('/')
        return _http(f'{base}/v1/tools/tts', {'text': text, 'voice_id': voice, 'format': 'wav', 'filter_markdown': False},
                     {'Authorization': 'Bearer ' + _key(cfg)})
    if provider == 'doubao':
        return _doubao(cfg, text, speaker, voice, model, rate)
    base = (cfg.get('tts_base_url') or '').strip().rstrip('/')
    if not base:
        raise TTSError('还没有填写语音服务的 API 地址。')
    url = base if base.endswith('/audio/speech') else base + '/audio/speech'
    if ':' not in voice and provider == 'siliconflow':
        voice = f'{model}:{voice}'
    body = {'model': model, 'input': text, 'voice': voice, 'response_format': 'mp3'}
    if 'gpt-4o' in model and 'tts' in model:
        body['instructions'] = instructions(speaker)
    if abs(rate - 1.0) > 0.01:
        body['speed'] = rate
    return _http(url, body, {'Authorization': 'Bearer ' + _key(cfg)})


def _doubao(cfg, text, speaker, voice, model, rate):
    """Doubao Seed TTS 3.0 streams newline-delimited JSON events with base64 audio chunks."""
    base = (cfg.get('tts_base_url') or 'https://voice.cn-beijing.volces.com').rstrip('/')
    url = f'{base}/api/v3/text-to-speech/{urllib.parse.quote(voice, safe="")}/streaming'
    body = {'text': text, 'model_id': model or 'doubao-seed-tts-3.0', 'enable_subtitle': False}
    settings = {'speed': max(0.5, min(2.0, rate))}
    instruction = instructions(speaker)
    if instruction:
        settings['instructions'] = [instruction[:600]]
    body['voice_settings'] = settings
    req = urllib.request.Request(url, data=json.dumps(body).encode('utf-8'), method='POST')
    req.add_header('Content-Type', 'application/json')
    req.add_header('X-Api-Key', _key(cfg))
    try:
        with urllib.request.urlopen(req, timeout=90, context=ssl_context()) as resp:
            mime = resp.headers.get('Content-Type', 'audio/mpeg')
            raw = resp.read()
    except urllib.error.HTTPError as err:
        detail = err.read().decode('utf-8', 'replace')[:400]
        hint = {401: 'API key 无效或未开通豆包语音。', 403: '没有权限使用这个音色或模型。',
                404: '音色 ID 或地址不对。', 429: '请求太频繁或额度用尽。'}.get(err.code, '')
        raise TTSError(f'豆包语音返回 {err.code}。{hint} {detail}'.strip())
    except urllib.error.URLError as err:
        raise TTSError(f'连不上豆包语音服务：{err.reason}')
    except TimeoutError:
        raise TTSError('豆包语音响应超时。')
    if mime.startswith('audio/'):
        return raw, mime
    audio = bytearray()
    for line in raw.splitlines():
        if not line.strip():
            continue
        try:
            frame = json.loads(line.decode('utf-8', 'replace'))
        except ValueError:
            continue
        event = frame.get('event')
        if event == 'audio' and frame.get('audio'):
            audio.extend(base64.b64decode(frame['audio']))
        elif event == 'error':
            raise TTSError('豆包语音合成失败：' + str(frame.get('error') or frame)[:300])
    if not audio:
        raise TTSError('豆包语音没有返回音频，请检查音色 ID 和账号权限。')
    return bytes(audio), 'audio/mpeg'


def cached(cfg, text, speaker, cache_dir: Path):
    """Return (audio bytes, mime). Identical requests are served from disk."""
    voice = pick_voice(cfg, speaker)
    model = cfg.get('tts_model') or ''
    ident = json.dumps([cfg.get('tts_provider'), cfg.get('tts_base_url'), model, voice, cfg.get('rate'),
                        bool(cfg.get('tts_tags')), instructions(speaker) if (cfg.get('tts_provider') == 'doubao' or 'gpt-4o' in model) else '', text],
                       ensure_ascii=False)
    stem = hashlib.sha256(ident.encode()).hexdigest()[:32]
    for ext, kind in (('.mp3', 'audio/mpeg'), ('.wav', 'audio/wav')):
        if (cache_dir / (stem + ext)).exists():
            return (cache_dir / (stem + ext)).read_bytes(), kind
    audio, mime = synthesize(cfg, text, speaker)
    _report(cfg, text)
    path = cache_dir / (stem + ('.wav' if 'wav' in mime else '.mp3'))
    if not audio:
        raise TTSError('语音服务返回了空音频。')
    if not mime.startswith('audio/'):
        raise TTSError('语音服务返回的不是音频：' + audio[:200].decode('utf-8', 'replace'))
    cache_dir.mkdir(parents=True, exist_ok=True)
    with _CACHE_LOCK:
        tmp = path.with_suffix(path.suffix + '.tmp')
        tmp.write_bytes(audio)
        os.replace(tmp, path)
        try:
            files = sorted(list(cache_dir.glob('*.mp3')) + list(cache_dir.glob('*.wav')),
                           key=lambda p: p.stat().st_mtime, reverse=True)
            for old in files[500:]:
                old.unlink(missing_ok=True)
        except OSError:
            pass
    return audio, mime


def list_voices(cfg):
    """List voices in the user's ElevenLabs account, split by gender."""
    if cfg.get('tts_provider') != 'elevenlabs':
        preset = PRESETS.get(cfg.get('tts_provider'), {})
        return {'female': preset.get('female', ''), 'male': preset.get('male', ''), 'voices': []}
    base = (cfg.get('tts_base_url') or 'https://api.elevenlabs.io').rstrip('/')
    req = urllib.request.Request(base + '/v1/voices', headers={'xi-api-key': _key(cfg)})
    try:
        with urllib.request.urlopen(req, timeout=30, context=ssl_context()) as resp:
            data = json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as err:
        raise TTSError(f'读取音色失败（{err.code}）：{err.read().decode("utf-8", "replace")[:200]}')
    except (urllib.error.URLError, ValueError) as err:
        raise TTSError(f'读取音色失败：{err}')
    voices = []
    for v in data.get('voices') or []:
        labels = v.get('labels') or {}
        voices.append({'id': v.get('voice_id'), 'name': v.get('name'), 'gender': (labels.get('gender') or '').lower(),
                       'accent': labels.get('accent') or '', 'age': labels.get('age') or '',
                       'description': labels.get('description') or labels.get('descriptive') or ''})
    english = [v for v in voices if 'american' in v['accent'].lower() or 'british' in v['accent'].lower() or not v['accent']] or voices
    female = [v['id'] for v in english if v['gender'] == 'female'][:8]
    male = [v['id'] for v in english if v['gender'] == 'male'][:8]
    return {'female': ','.join(female), 'male': ','.join(male), 'voices': voices}
