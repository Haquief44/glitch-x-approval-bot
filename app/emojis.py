from __future__ import annotations

import html
import re

# Curated animated custom emoji IDs verified directly from ZEROX_660_by_TgEmodziBot
CUSTOM_EMOJIS: dict[str, str] = {
    "rocket": "6267107057304868214",    # ⚡️
    "crown": "6266995104687330978",     # 👑
    "diamond": "6264791387032523779",   # 💎
    "check": "6267008582294705964",     # ✅
    "green_ok": "6282650728632687319",  # ✅
    "cross": "6264989883241076562",     # 🚫
    "warn": "6267039884016358504",      # ⚠️
    "siren": "6267144651153609853",     # 🚨
    "fire": "6264785189394717307",      # 🔥
    "flame": "6285289874366928559",     # 🔥
    "money": "6267068789146260253",     # 💰
    "clock": "6285240160120477644",     # ⏰
    "hourglass": "6267229004311303657", # ⌛
    "lock": "6282846669335702032",      # 🔒
    "spark": "6285088169817805553",     # ✨
    "ban": "6264989883241076562",       # 🚫
    "user": "6264546492292273861",      # 😎
    "pin": "6267172559851099903",       # 📌
    "bell": "6264510702329797113",      # 🔔
    "announce": "6267129592998270736",  # 📣
    "gift": "6269214795325510848",      # 🎁
    "gear": "6264989131621798851",      # 🎚
    "shield": "6266961380604123114",    # ⚜️
    "link": "6267115986541877538",      # ⛓
    "brain": "6282648430825182490",     # 🧠
    "star": "6266969287638913443",      # ⭐️
    "globe": "6285048454255220485",     # 🌐
    "chart": "6267192196441577181",     # 🔝
    "dragon": "6282889047778007721",    # 🐉
    "medal": "6266851803103499415",     # 🎖️
    "trophy": "6266973397922616654",    # 🏆
    "party": "6267117038808870117",     # 🎉
    "eye": "6267186570034419608",       # 👀
    "arrow": "6264699552041801361",     # ➡️
    "play": "6266829404849050968",      # ▶️
    "next": "6266866272848321043",      # 🔜
    "chat": "6266794310671275367",      # 💬
    "stop": "6267262260243076354",      # 🛑
}

UNICODE_FALLBACKS: dict[str, str] = {
    "rocket": "⚡",
    "crown": "👑",
    "diamond": "💎",
    "check": "✅",
    "green_ok": "✅",
    "cross": "❌",
    "warn": "⚠️",
    "siren": "🚨",
    "fire": "🔥",
    "flame": "🔥",
    "money": "💰",
    "clock": "⏰",
    "hourglass": "⌛",
    "lock": "🔒",
    "spark": "✨",
    "ban": "🚫",
    "user": "👤",
    "pin": "📌",
    "bell": "🔔",
    "announce": "📣",
    "gift": "🎁",
    "gear": "⚙️",
    "shield": "🛡️",
    "link": "🔗",
    "brain": "🧠",
    "star": "⭐",
    "globe": "🌐",
    "chart": "📊",
    "dragon": "🐉",
    "medal": "🏅",
    "trophy": "🏆",
    "party": "🎉",
    "eye": "👀",
    "arrow": "➡️",
    "play": "▶️",
    "next": "🔜",
    "chat": "💬",
    "stop": "🛑",
}

_TAG_RE = re.compile(r"\{\{em:([a-z0-9_]+)\}\}", re.IGNORECASE)
_TG_EMOJI_RE = re.compile(r'<tg-emoji\s+emoji-id="[^"]+">(.*?)</tg-emoji>', re.DOTALL)


def em(key: str, *, use_premium: bool = True) -> str:
    k = key.lower()
    fallback = UNICODE_FALLBACKS.get(k, "✨")
    if use_premium and k in CUSTOM_EMOJIS:
        return f'<tg-emoji emoji-id="{CUSTOM_EMOJIS[k]}">{fallback}</tg-emoji>'
    return fallback


def render_rich(template: str, *, use_premium: bool = True) -> str:
    """Replace {{em:name}} tokens with Telegram custom emoji HTML tags or Unicode."""
    return _TAG_RE.sub(lambda m: em(m.group(1), use_premium=use_premium), template)


def strip_custom_emoji_html(text: str) -> str:
    """Fallback HTML text with <tg-emoji> tags unwrapped to plain Unicode emojis."""
    return _TG_EMOJI_RE.sub(lambda m: m.group(1), text)


def esc(text: object) -> str:
    return html.escape(str(text if text is not None else ""))
