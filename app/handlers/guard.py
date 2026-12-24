from __future__ import annotations

import logging

from aiogram import Bot, Router
from aiogram.types import ChatMemberUpdated, InlineKeyboardButton, InlineKeyboardMarkup

from app.config import Config
from app.database import Database
from app.emojis import esc
from app.security import is_admin
from app.services import send_rich_html

logger = logging.getLogger(__name__)
router = Router(name="guard")

_ACTIVE_BOT_STATUSES = {"member", "administrator"}
_INACTIVE_BOT_STATUSES = {"left", "kicked"}


@router.my_chat_member()
async def on_bot_membership_changed(
    event: ChatMemberUpdated,
    bot: Bot,
    db: Database,
    config: Config,
) -> None:
    """
    Unauthorized Bot Addition Protection:
    - If a non-admin adds this bot to any channel/group, IMMEDIATELY leave it,
      log security_events, and alert BOTH predefined admins.
    - If an authorized admin adds it, stay and offer 1-tap registration.
    """
    chat = event.chat
    if chat.type not in {"channel", "group", "supergroup"}:
        return

    old_st = event.old_chat_member.status
    new_st = event.new_chat_member.status
    actor = event.from_user

    if new_st in _ACTIVE_BOT_STATUSES and old_st in _INACTIVE_BOT_STATUSES:
        actor_id = actor.id if actor else None
        if not is_admin(actor_id, config):
            logger.warning(
                "SECURITY: Unauthorized add by %s to %s (%s) — leaving immediately",
                actor_id,
                chat.title,
                chat.id,
            )
            await db.log_security_event(
                event_type="unauthorized_bot_add",
                actor_id=actor_id,
                chat_id=chat.id,
                chat_title=chat.title or "",
                details=f"status={new_st}, username=@{actor.username if actor and actor.username else 'none'}",
            )
            try:
                await bot.leave_chat(chat.id)
            except Exception as exc:
                logger.error("Failed leaving unauthorized chat %s: %s", chat.id, exc)

            settings = await db.get_settings()
            use_premium = bool(settings.get("premium_emojis", True))
            alert_tpl = (
                f"{{{{em:siren}}}} <b>SECURITY ALERT — UNAUTHORIZED BOT ADD</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"ഒരു unauthorized user ഈ bot-നെ ഒരു channel/group-ലേക്ക് add ചെയ്തു.\n\n"
                f"• <b>Chat:</b> {esc(chat.title or 'Unknown')} (<code>{chat.id}</code>)\n"
                f"• <b>Type:</b> <code>{esc(chat.type)}</code>\n"
                f"• <b>Added By:</b> <code>{actor_id}</code>"
                f"{f' (@{esc(actor.username)})' if actor and actor.username else ''}\n\n"
                f"{{{{em:check}}}} <b>Action:</b> Bot ഉടനെ തന്നെ leave ചെയ്തു. ഒരു feature-ഉം activate ചെയ്തിട്ടില്ല."
            )
            for adm_id in config.admin_ids:
                try:
                    await send_rich_html(bot, adm_id, alert_tpl, use_premium=use_premium)
                except Exception:
                    pass
            return

        # Authorized admin added the bot
        await db.log_security_event(
            event_type="authorized_bot_add",
            actor_id=actor_id,
            chat_id=chat.id,
            chat_title=chat.title or "",
            details=f"status={new_st}",
        )
        if chat.type == "channel" and actor_id:
            settings = await db.get_settings()
            kb = InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text=f"✅ Register {chat.title or 'Channel'}",
                            callback_data=f"ch:reg:{chat.id}",
                        )
                    ]
                ]
            )
            try:
                await send_rich_html(
                    bot,
                    actor_id,
                    f"{{{{em:shield}}}} <b>Bot Added to Channel!</b>\n"
                    f"━━━━━━━━━━━━━━━━━━━━━\n"
                    f"<b>Channel:</b> {esc(chat.title or 'Channel')}\n"
                    f"<b>ID:</b> <code>{chat.id}</code>\n"
                    f"<b>Status:</b> <code>{esc(new_st)}</code>\n\n"
                    f"Auto-Approval active ആക്കാൻ താഴെയുള്ള ബട്ടൺ അമർത്തുക (അല്ലെങ്കിൽ <code>/addchannel {chat.id}</code>).",
                    use_premium=bool(settings.get("premium_emojis", True)),
                    reply_markup=kb,
                )
            except Exception:
                pass
