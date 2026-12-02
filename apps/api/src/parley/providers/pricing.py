"""Reference prices for model usage.

All amounts are CNY per one million tokens. Providers change prices often, so
these are deliberately only defaults: the settings page can override the input
and output price for the currently selected model. Unknown models are reported
as "unpriced" instead of pretending they cost zero.
"""

PRICE_NOTE = '费用按公开参考价估算（人民币 / 百万 token），不含缓存折扣；可在设置里改单价。'
TTS_PRICE_NOTE = '语音费用按公开参考价估算（人民币 / 百万字符），只统计实际合成、命中缓存的播放不计费。'

# CNY per one million characters, matched by model substring.
_TTS_PRICES = {
    'doubao': [
        ('doubao-seed-tts-3.0', 133.4),   # USD 20 / 1M chars, converted at ~6.67
        ('3.0', 133.4),
        ('2.0', 300.0),                   # CNY 3 / 10k chars
        ('', 300.0),
    ],
    'elevenlabs': [
        ('', 1310.0),                     # Creator plan: USD 22 / 121k credits, ~CNY 7.2/USD
    ],
}

# (model substring, input CNY / 1M, output CNY / 1M)
_PRICES = {
    'demo': [('', 0.0, 0.0)],
    'deepseek': [
        ('reasoner', 4.0, 16.0),
        ('', 2.0, 3.0),
    ],
    'openai': [
        ('gpt-4o-mini', 1.08, 4.32),
        ('gpt-4.1-nano', 0.72, 2.88),
        ('gpt-4.1-mini', 2.88, 11.52),
        ('gpt-4.1', 14.4, 57.6),
        ('gpt-4o', 18.0, 72.0),
        ('o3-mini', 7.92, 31.68),
        ('o1', 108.0, 432.0),
        ('', 18.0, 72.0),
    ],
    'qwen': [
        ('qwen-turbo', 0.3, 0.6),
        ('qwen-plus', 0.8, 2.0),
        ('qwen-max', 2.4, 9.6),
        ('', 0.8, 2.0),
    ],
    'moonshot': [
        ('kimi-k2', 4.0, 16.0),
        ('', 8.0, 8.0),
    ],
    'zhipu': [
        ('glm-4-flash', 0.0, 0.0),
        ('glm-4-air', 0.5, 0.5),
        ('glm-4-plus', 5.0, 5.0),
        ('', 5.0, 5.0),
    ],
    'siliconflow': [
        ('deepseek', 2.0, 8.0),
        ('qwen', 0.7, 2.8),
        ('', 2.0, 8.0),
    ],
    'openrouter': [
        ('deepseek', 1.94, 7.92),
        ('', 14.4, 57.6),
    ],
}


def _custom(cfg):
    try:
        inp = float(str(cfg.get('price_input') or '').strip())
        out = float(str(cfg.get('price_output') or '').strip())
    except (TypeError, ValueError):
        return None
    if inp < 0 or out < 0:
        return None
    return inp, out


def resolve(cfg, provider, model):
    """Return {input, output, priced, source} for one provider/model pair."""
    custom = _custom(cfg)
    if custom:
        return {'input': custom[0], 'output': custom[1], 'priced': True, 'source': '自定义单价'}
    provider = (provider or '').lower()
    name = (model or '').lower()
    for needle, inp, out in _PRICES.get(provider, []):
        if needle in name:
            return {'input': inp, 'output': out, 'priced': True, 'source': '内置参考价'}
    return {'input': None, 'output': None, 'priced': False, 'source': '未定价'}


def cost(cfg, provider, model, prompt_tokens, completion_tokens):
    """Return (cost in CNY or None, price info)."""
    price = resolve(cfg, provider, model)
    if not price['priced']:
        return None, price
    amount = (int(prompt_tokens or 0) / 1_000_000) * price['input'] \
        + (int(completion_tokens or 0) / 1_000_000) * price['output']
    return round(amount, 8), price


def tts_cost(cfg, provider, model, chars):
    """Return (cost in CNY or None, price info) for one speech synthesis call."""
    provider = (provider or '').lower()
    name = (model or '').lower()
    for needle, rate in _TTS_PRICES.get(provider, []):
        if needle in name:
            amount = (int(chars or 0) / 1_000_000) * rate
            return round(amount, 8), {'rate': rate, 'priced': True, 'source': '内置参考价'}
    return None, {'rate': None, 'priced': False, 'source': '未定价'}
