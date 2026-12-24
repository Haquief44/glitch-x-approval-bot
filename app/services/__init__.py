from __future__ import annotations

import logging
from typing import Any

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter
import asyncio

from app.emojis import render_rich, strip_custom_emoji_html

logger = logging.getLogger(__name__)


async def send_rich_html(
    bot: Bot,
    chat_id: int,
    template: str,
    *,
    use_premium: bool = True,
    reply_markup: Any = None,
    disable_web_page_preview: bool = True,
) -> Any:
    """Send HTML message with ZEROX_660 custom emojis, falling back to Unicode if rejected."""
    html_text = render_rich(template, use_premium=use_premium)
    for attempt in range(2):
        try:
            return await bot.send_message(
                chat_id=chat_id,
                text=html_text,
                parse_mode="HTML",
                reply_markup=reply_markup,
                disable_web_page_preview=disable_web_page_preview,
            )
        except TelegramRetryAfter as exc:
            await asyncio.sleep(float(exc.retry_after) + 0.5)
        except TelegramBadRequest as exc:
            if attempt == 0 and "<tg-emoji" in html_text:
                logger.warning("Custom emoji HTML rejected (%s) — falling back to Unicode", exc)
                html_text = strip_custom_emoji_html(html_text)
                continue
            raise
    return None
