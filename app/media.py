from __future__ import annotations

import asyncio
import logging
from typing import Any

from aiogram import Bot
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramRetryAfter,
)
from aiogram.types import Message, MessageEntity

from app.keyboards import build_url_keyboard
from app.variables import apply_template_variables

logger = logging.getLogger(__name__)


def _serialize_entities(entities: list[MessageEntity] | None) -> list[dict[str, Any]]:
    if not entities:
        return []
    return [e.model_dump(exclude_none=True) for e in entities]


def _deserialize_entities(raw: list[dict[str, Any]] | None) -> list[MessageEntity] | None:
    if not raw:
        return None
    out: list[MessageEntity] = []
    for item in raw:
        if isinstance(item, dict) and item.get("type"):
            try:
                out.append(MessageEntity(**item))
            except Exception:
                continue
    return out or None


def _strip_custom_emoji_entities(entities: list[MessageEntity] | None) -> list[MessageEntity] | None:
    if not entities:
        return None
    filtered = [e for e in entities if e.type != "custom_emoji"]
    return filtered or None


def extract_message_payload(message: Message) -> dict[str, Any]:
    """
    Serialize any supported Telegram message (including forwarded messages)
    preserving media file_id, captions/text, formatting & custom_emoji entities,
    plus inline URL buttons if present on the original message.
    """
    existing_buttons: list[list[dict[str, str]]] = []
    if message.reply_markup and message.reply_markup.inline_keyboard:
        for row in message.reply_markup.inline_keyboard:
            url_row = [
                {"text": b.text, "url": b.url}
                for b in row
                if b.text and b.url
            ]
            if url_row:
                existing_buttons.append(url_row)

    base = {
        "src_chat_id": message.chat.id if message.chat else None,
        "src_message_id": message.message_id,
        "buttons": existing_buttons,
    }

    if message.photo:
        return {
            **base,
            "msg_type": "photo",
            "file_id": message.photo[-1].file_id,
            "text_content": message.caption,
            "entities": _serialize_entities(message.caption_entities),
        }
    if message.video:
        return {
            **base,
            "msg_type": "video",
            "file_id": message.video.file_id,
            "text_content": message.caption,
            "entities": _serialize_entities(message.caption_entities),
        }
    if message.video_note:
        return {
            **base,
            "msg_type": "video_note",
            "file_id": message.video_note.file_id,
            "text_content": None,
            "entities": [],
        }
    if message.animation:
        return {
            **base,
            "msg_type": "animation",
            "file_id": message.animation.file_id,
            "text_content": message.caption,
            "entities": _serialize_entities(message.caption_entities),
        }
    if message.document:
        return {
            **base,
            "msg_type": "document",
            "file_id": message.document.file_id,
            "text_content": message.caption,
            "entities": _serialize_entities(message.caption_entities),
        }
    if message.audio:
        return {
            **base,
            "msg_type": "audio",
            "file_id": message.audio.file_id,
            "text_content": message.caption,
            "entities": _serialize_entities(message.caption_entities),
        }
    if message.voice:
        return {
            **base,
            "msg_type": "voice",
            "file_id": message.voice.file_id,
            "text_content": message.caption,
            "entities": _serialize_entities(message.caption_entities),
        }
    if message.sticker:
        return {
            **base,
            "msg_type": "sticker",
            "file_id": message.sticker.file_id,
            "text_content": None,
            "entities": [],
        }
    if message.text is not None:
        return {
            **base,
            "msg_type": "text",
            "file_id": None,
            "text_content": message.text,
            "entities": _serialize_entities(message.entities),
        }
    return {
        **base,
        "msg_type": "copy_only",
        "file_id": None,
        "text_content": message.caption,
        "entities": _serialize_entities(message.caption_entities),
    }


async def _dispatch_once(
    bot: Bot,
    chat_id: int,
    item: dict[str, Any],
    *,
    entities: list[MessageEntity] | None,
    reply_markup: Any,
) -> None:
    msg_type = item.get("msg_type", "text")
    file_id = item.get("file_id")
    text = item.get("text_content")

    if msg_type == "text":
        await bot.send_message(
            chat_id=chat_id,
            text=text or "",
            entities=entities,
            reply_markup=reply_markup,
            disable_web_page_preview=True,
        )
    elif msg_type == "photo":
        await bot.send_photo(
            chat_id=chat_id,
            photo=file_id,
            caption=text,
            caption_entities=entities,
            reply_markup=reply_markup,
        )
    elif msg_type == "video":
        await bot.send_video(
            chat_id=chat_id,
            video=file_id,
            caption=text,
            caption_entities=entities,
            reply_markup=reply_markup,
        )
    elif msg_type == "video_note":
        await bot.send_video_note(
            chat_id=chat_id,
            video_note=file_id,
            reply_markup=reply_markup,
        )
    elif msg_type == "animation":
        await bot.send_animation(
            chat_id=chat_id,
            animation=file_id,
            caption=text,
            caption_entities=entities,
            reply_markup=reply_markup,
        )
    elif msg_type == "document":
        await bot.send_document(
            chat_id=chat_id,
            document=file_id,
            caption=text,
            caption_entities=entities,
            reply_markup=reply_markup,
        )
    elif msg_type == "audio":
        await bot.send_audio(
            chat_id=chat_id,
            audio=file_id,
            caption=text,
            caption_entities=entities,
            reply_markup=reply_markup,
        )
    elif msg_type == "voice":
        await bot.send_voice(
            chat_id=chat_id,
            voice=file_id,
            caption=text,
            caption_entities=entities,
            reply_markup=reply_markup,
        )
    elif msg_type == "sticker":
        await bot.send_sticker(
            chat_id=chat_id,
            sticker=file_id,
            reply_markup=reply_markup,
        )
    else:
        src_chat = item.get("src_chat_id")
        src_msg = item.get("src_message_id")
        if src_chat and src_msg:
            await bot.copy_message(
                chat_id=chat_id,
                from_chat_id=int(src_chat),
                message_id=int(src_msg),
                reply_markup=reply_markup,
            )
        else:
            raise ValueError(f"Unsupported payload without copy source: {msg_type}")


async def send_payload_to_chat(
    bot: Bot,
    chat_id: int,
    item: dict[str, Any],
    *,
    buttons_rows: list[list[dict[str, str]]] | None = None,
    use_premium_emoji: bool = True,
    variables: dict[str, str] | None = None,
    mention_user_id: int | None = None,
    max_retries: int = 3,
) -> tuple[str, str | None]:
    """
    Send any saved welcome or broadcast payload reliably.
    Returns tuple: ("sent", None) | ("blocked", reason) | ("failed", reason)
    Supports dynamic {var} substitution with exact UTF-16 entity offset preservation.
    """
    raw_text = item.get("text_content")
    raw_entities = item.get("entities_json") if "entities_json" in item else item.get("entities")
    if variables and raw_text:
        resolved_text, resolved_raw_entities = apply_template_variables(
            raw_text,
            raw_entities,
            variables,
            mention_user_id=mention_user_id,
        )
        send_item = {**item, "text_content": resolved_text}
        entities = _deserialize_entities(resolved_raw_entities)
    else:
        send_item = item
        entities = _deserialize_entities(raw_entities)
    if not use_premium_emoji:
        entities = _strip_custom_emoji_entities(entities)

    btn_data = buttons_rows if buttons_rows is not None else item.get("buttons_json") or item.get("buttons")
    reply_markup = build_url_keyboard(btn_data)

    stripped_once = False
    for attempt in range(max_retries):
        try:
            await _dispatch_once(
                bot,
                chat_id,
                send_item,
                entities=entities,
                reply_markup=reply_markup,
            )
            return "sent", None
        except TelegramRetryAfter as exc:
            wait_s = max(1.0, float(exc.retry_after) + 0.5)
            logger.warning("Flood limit hit for chat %s — sleeping %.1fs", chat_id, wait_s)
            await asyncio.sleep(wait_s)
        except TelegramForbiddenError as exc:
            return "blocked", str(exc)
        except TelegramBadRequest as exc:
            err_txt = str(exc).lower()
            if (
                not stripped_once
                and entities
                and ("custom_emoji" in err_txt or "emoji" in err_txt or "document_invalid" in err_txt)
            ):
                stripped_once = True
                entities = _strip_custom_emoji_entities(entities)
                logger.warning("Custom emoji rejected for chat %s — retrying without custom_emoji", chat_id)
                continue
            if "chat not found" in err_txt or "bot was blocked" in err_txt or "user is deactivated" in err_txt:
                return "blocked", str(exc)
            return "failed", str(exc)
        except Exception as exc:
            if attempt + 1 >= max_retries:
                return "failed", str(exc)
            await asyncio.sleep(1.0)

    return "failed", "Max retries exceeded"
