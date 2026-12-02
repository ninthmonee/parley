"""Custom theme token validation and colour utilities."""
import re

from parley.core.errors import ApiError

THEME_COLORS = {
    'paper': '#F8F7F4', 'sheet': '#FFFFFF', 'ink': '#1B1B1A', 'muted': '#8E8C86',
    'accent': '#1B1B1A', 'rule': '#E6E4DF', 'gold': '#9A7B4F', 'wrong': '#B0533E', 'right': '#4E7559',
}


def hex_color(value, fallback):
    value = str(value or '').strip()
    if re.fullmatch(r'#[0-9a-fA-F]{6}', value):
        return value.upper()
    return fallback


def rgb(hex_color_value):
    return tuple(int(hex_color_value[i:i + 2], 16) for i in (1, 3, 5))


def mix(a, b, ratio):
    ar, ag, ab = rgb(a)
    br, bg, bb = rgb(b)
    return '#%02X%02X%02X' % (
        round(ar * ratio + br * (1 - ratio)),
        round(ag * ratio + bg * (1 - ratio)),
        round(ab * ratio + bb * (1 - ratio)),
    )


def luminance(hex_color_value):
    parts = []
    for value in rgb(hex_color_value):
        value /= 255
        parts.append(value / 12.92 if value <= .03928 else ((value + .055) / 1.055) ** 2.4)
    return .2126 * parts[0] + .7152 * parts[1] + .0722 * parts[2]


def contrast(a, b):
    la, lb = luminance(a), luminance(b)
    return (max(la, lb) + .05) / (min(la, lb) + .05)


def clean_theme(raw):
    colors = raw.get('colors') if isinstance(raw.get('colors'), dict) else {}
    c = {k: hex_color(colors.get(k), v) for k, v in THEME_COLORS.items()}
    if contrast(c['ink'], c['paper']) < 4.5 or contrast(c['ink'], c['sheet']) < 4.5:
        raise ApiError('生成的主题正文对比度不足，请换一种描述再试。', 502)
    if contrast(c['muted'], c['paper']) < 2.8:
        raise ApiError('生成的主题弱化文字太浅，请换一种描述再试。', 502)
    sheet2 = mix(c['sheet'], c['paper'], .55)
    ink2 = mix(c['ink'], c['paper'], .78)
    rule2 = mix(c['rule'], c['paper'], .55)
    tokens = {
        'paper': c['paper'], 'sheet': c['sheet'], 'sheet2': sheet2,
        'ink': c['ink'], 'ink2': ink2, 'muted': c['muted'],
        'rule': c['rule'], 'rule2': rule2, 'accent': c['accent'],
        'accentSoft': mix(c['accent'], c['paper'], .12), 'gold': c['gold'],
        'wrong': c['wrong'], 'wrongSoft': mix(c['wrong'], c['paper'], .14),
        'right': c['right'], 'rightSoft': mix(c['right'], c['paper'], .14),
        'stage': c['paper'], 'stage2': c['sheet'], 'stage3': sheet2,
        'stageInk': c['ink'], 'stageInk2': ink2, 'stageMuted': c['muted'],
        'stageLine': c['rule'], 'wave': c['ink'],
    }
    return {
        'name_zh': str(raw.get('name_zh') or '自定义主题')[:40],
        'description_zh': str(raw.get('description_zh') or '')[:160],
        'tokens': tokens,
    }


def generate(cfg, prompt):
    """Ask the model for a themed palette and validate it for readability."""
    from parley.content import prompts
    from parley.providers import llm

    prompt = (prompt or '').strip()
    if not prompt:
        raise ApiError('先描述一下想要的主题。')
    raw = llm.complete_json(cfg, prompts.theme_messages(prompt[:500]), temperature=0.7,
                            task='theme', timeout=60)
    return {'theme': clean_theme(raw)}


# Legacy/private aliases used by older callers and tests.
_hex = hex_color
_rgb = rgb
_mix = mix
_luminance = luminance
_contrast = contrast
