from __future__ import annotations

from urllib.parse import urlparse
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

_ALLOWED_SCHEMES = {"http", "https", "tg"}


def validate_url(raw_url: str) -> str | None:
    u = (raw_url or "").strip()
    if not u or len(u) > 2048:
        return None
    if any(ch.isspace() for ch in u):
        return None
    parsed = urlparse(u)
    if parsed.scheme.lower() not in _ALLOWED_SCHEMES:
        return None
    if parsed.scheme.lower() in {"http", "https"} and not parsed.netloc:
        return None
    if parsed.scheme.lower() == "tg" and not (parsed.netloc or parsed.path):
        return None
    return u


def parse_button_row(raw_args: str) -> tuple[list[dict[str, str]] | None, str | None]:
    """
    Parse one button row:
      LABEL | https://example.com
    Or multiple buttons on one row separated by '||':
      JOIN | https://t.me/chan || BUY NOW | https://example.com
    """
    raw = (raw_args or "").strip()
    if not raw:
        return None, "Usage: /button LABEL | https://example.com"

    chunks = [c.strip() for c in raw.split("||") if c.strip()]
    if not chunks:
        return None, "Usage: /button LABEL | https://example.com"
    if len(chunks) > 8:
        return None, "Maximum 8 buttons per row."

    row: list[dict[str, str]] = []
    for chunk in chunks:
        if "|" not in chunk:
            return None, f"Invalid button format: {chunk!r}\nUse: LABEL | https://example.com"
        label, url = chunk.split("|", 1)
        clean_label = label.strip()
        clean_url = validate_url(url)
        if not clean_label or len(clean_label) > 64:
            return None, f"Invalid button label (1–64 chars): {clean_label!r}"
        if not clean_url:
            return None, f"Invalid URL (use https://, http://, or tg://): {url.strip()!r}"
        row.append({"text": clean_label, "url": clean_url})
    return row, None


def build_url_keyboard(buttons_rows: list[list[dict[str, str]]] | None) -> InlineKeyboardMarkup | None:
    if not buttons_rows:
        return None
    markup_rows: list[list[InlineKeyboardButton]] = []
    for row in buttons_rows:
        if not isinstance(row, list):
            continue
        btn_row: list[InlineKeyboardButton] = []
        for item in row:
            if not isinstance(item, dict):
                continue
            label = str(item.get("text", "")).strip()
            url = validate_url(str(item.get("url", "")))
            if label and url:
                btn_row.append(InlineKeyboardButton(text=label, url=url))
        if btn_row:
            markup_rows.append(btn_row)
    return InlineKeyboardMarkup(inline_keyboard=markup_rows) if markup_rows else None


def admin_home_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📊 Bot Statistics", callback_data="adm:stats"),
                InlineKeyboardButton(text="📢 Broadcast", callback_data="adm:broadcast"),
            ],
            [
                InlineKeyboardButton(text="💬 Welcome Builder", callback_data="adm:welcome"),
                InlineKeyboardButton(text="📡 Channels", callback_data="adm:channels"),
            ],
            [
                InlineKeyboardButton(text="👥 User Statistics", callback_data="adm:users"),
                InlineKeyboardButton(text="⚙️ Settings", callback_data="adm:settings"),
            ],
            [
                InlineKeyboardButton(text="🛡️ Admin Info", callback_data="adm:info"),
                InlineKeyboardButton(text="🔄 Refresh", callback_data="adm:home"),
            ],
        ]
    )


def back_admin_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="⬅️ Admin Panel", callback_data="adm:home")]]
    )


def welcome_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="➕ Start / Rebuild", callback_data="wel:start"),
                InlineKeyboardButton(text="👀 Preview", callback_data="wel:preview"),
            ],
            [
                InlineKeyboardButton(text="ℹ️ Info", callback_data="wel:info"),
                InlineKeyboardButton(text="🗑️ Clear All", callback_data="wel:clear_ask"),
            ],
            [InlineKeyboardButton(text="⬅️ Admin Panel", callback_data="adm:home")],
        ]
    )


def welcome_clear_confirm_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Yes, Clear Sequence", callback_data="wel:clear_yes"),
                InlineKeyboardButton(text="❌ Cancel", callback_data="adm:welcome"),
            ]
        ]
    )


def broadcast_confirm_kb(draft_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="➕ Add Another Media / File / Text", callback_data=f"bc:add:{draft_id}"),
            ],
            [
                InlineKeyboardButton(text="✅ Send Broadcast Now", callback_data=f"bc:go:{draft_id}"),
                InlineKeyboardButton(text="❌ Cancel", callback_data=f"bc:cancel:{draft_id}"),
            ],
        ]
    )


def settings_kb(
    *,
    auto_approve: bool,
    welcome_on: bool,
    premium_emoji: bool,
    admin_join_alerts: bool = True,
) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"Auto Approve: {'ON ✅' if auto_approve else 'OFF ⛔'}",
                    callback_data="set:toggle:auto_approve_global",
                )
            ],
            [
                InlineKeyboardButton(
                    text=f"Welcome Sequence: {'ON ✅' if welcome_on else 'OFF ⛔'}",
                    callback_data="set:toggle:welcome_global",
                )
            ],
            [
                InlineKeyboardButton(
                    text=f"Admin Join Alerts: {'ON ✅' if admin_join_alerts else 'OFF ⛔'}",
                    callback_data="set:toggle:admin_join_alerts",
                )
            ],
            [
                InlineKeyboardButton(
                    text=f"Premium Emojis: {'ON ✅' if premium_emoji else 'OFF (Unicode)'}",
                    callback_data="set:toggle:premium_emojis",
                )
            ],
            [InlineKeyboardButton(text="⬅️ Admin Panel", callback_data="adm:home")],
        ]
    )
