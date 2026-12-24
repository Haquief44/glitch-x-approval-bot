from __future__ import annotations

from aiogram.filters import BaseFilter
from aiogram.types import CallbackQuery, Message, TelegramObject

from app.config import Config
from app.emojis import render_rich


def is_admin(user_id: int | None, config: Config) -> bool:
    """Strictly verify numeric Telegram user ID only — never authorize by username."""
    if user_id is None or not isinstance(user_id, int):
        return False
    return user_id in config.admin_ids


class AdminOnlyFilter(BaseFilter):
    def __init__(self, config: Config) -> None:
        self.config = config

    async def __call__(self, event: TelegramObject) -> bool:
        user = getattr(event, "from_user", None)
        return bool(user and is_admin(user.id, self.config))


async def deny_unauthorized(event: Message | CallbackQuery, *, use_premium: bool = True) -> None:
    text = render_rich(
        "{{em:ban}} <b>Access Denied</b>\n"
        "ഈ കമാൻഡ് authorized Glitch X Admins-നു മാത്രമാണ്.",
        use_premium=use_premium,
    )
    if isinstance(event, CallbackQuery):
        await event.answer("Unauthorized — Admin access required.", show_alert=True)
        return
    await event.answer(text, parse_mode="HTML")
