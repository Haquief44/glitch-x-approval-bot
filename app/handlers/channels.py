from __future__ import annotations

import logging

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from app.config import Config
from app.database import Database
from app.emojis import esc
from app.security import deny_unauthorized, is_admin
from app.services import send_rich_html

logger = logging.getLogger(__name__)
router = Router(name="channels")


async def _verify_and_register_channel(
    bot: Bot,
    db: Database,
    raw_ref: int | str,
    admin_id: int,
) -> tuple[bool, str, dict | None]:
    """
    Strictly verify before registering:
    1. Bot is administrator/creator in the channel.
    2. Bot has can_invite_users permission (for join-request approval).
    3. Requesting admin is also administrator/creator of that channel.
    """
    try:
        chat = await bot.get_chat(raw_ref)
    except (TelegramBadRequest, TelegramForbiddenError) as exc:
        return False, f"Channel കണ്ടെത്താനായില്ല: <code>{esc(exc)}</code>", None

    if chat.type != "channel":
        return False, f"ഇത് ഒരു Telegram Channel അല്ല (<code>{esc(chat.type)}</code>).", None

    me = await bot.get_me()
    try:
        bot_member = await bot.get_chat_member(chat.id, me.id)
    except Exception as exc:
        return False, f"Bot status verify ചെയ്യാനായില്ല: <code>{esc(exc)}</code>", None

    if bot_member.status not in {"administrator", "creator"}:
        return False, "ആദ്യം ഈ bot-നെ channel-ൽ <b>Administrator</b> ആയി add ചെയ്യൂ.", None

    if bot_member.status == "administrator" and not getattr(bot_member, "can_invite_users", False):
        return (
            False,
            "Bot-ന് <b>Invite Users via Link / Manage Join Requests</b> permission ഇല്ല. ദയവായി permission ON ചെയ്യൂ.",
            None,
        )

    try:
        adm_member = await bot.get_chat_member(chat.id, admin_id)
    except Exception as exc:
        return False, f"നിങ്ങളുടെ channel admin status check ചെയ്യാനായില്ല: <code>{esc(exc)}</code>", None

    if adm_member.status not in {"administrator", "creator"}:
        return False, "നിങ്ങൾ ഈ channel-ന്റെ <b>Admin / Owner</b> ആയതിനാൽ മാത്രമേ register ചെയ്യാൻ കഴിയൂ.", None

    invite_link = ""
    try:
        if chat.invite_link:
            invite_link = chat.invite_link
        else:
            created = await bot.create_chat_invite_link(
                chat.id, name="GlitchX Approval", creates_join_request=True
            )
            invite_link = created.invite_link
    except Exception:
        invite_link = f"https://t.me/{chat.username}" if chat.username else ""

    rec = await db.register_channel(
        channel_id=chat.id,
        title=chat.title or str(chat.id),
        username=chat.username or "",
        invite_link=invite_link,
        added_by=admin_id,
    )
    return True, "OK", rec


@router.message(Command("addchannel"), F.chat.type == "private")
async def cmd_addchannel(message: Message, bot: Bot, db: Database, config: Config) -> None:
    if not message.from_user or not is_admin(message.from_user.id, config):
        await deny_unauthorized(message)
        return

    settings = await db.get_settings()
    use_premium = bool(settings.get("premium_emojis", True))
    parts = (message.text or "").split(maxsplit=1)

    if len(parts) < 2:
        await db.set_admin_state(message.from_user.id, "await_addchannel", {})
        await send_rich_html(
            bot,
            message.chat.id,
            "{{em:pin}} <b>Register New Channel</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━\n"
            "Channel-ന്റെ numeric ID (<code>-100...</code>), <code>@username</code>, "
            "അല്ലെങ്കിൽ ആ channel-ൽ നിന്ന് ഒരു message <b>forward</b> ചെയ്യൂ.\n"
            "Cancel ചെയ്യാൻ: <code>/cancel</code>",
            use_premium=use_premium,
        )
        return

    raw = parts[1].strip()
    ref: int | str = int(raw) if raw.lstrip("-").isdigit() else raw
    ok, err, rec = await _verify_and_register_channel(bot, db, ref, message.from_user.id)
    if not ok or not rec:
        await send_rich_html(bot, message.chat.id, f"{{{{em:warn}}}} {err}", use_premium=use_premium)
        return

    await db.clear_admin_state(message.from_user.id)
    await send_rich_html(
        bot,
        message.chat.id,
        f"{{{{em:check}}}} <b>Channel Registered &amp; Active!</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"• <b>Title:</b> {esc(rec['title'])}\n"
        f"• <b>ID:</b> <code>{rec['channel_id']}</code>\n"
        f"• <b>Auto Approve:</b> ON ✅\n"
        f"• <b>Welcome Sequence:</b> ON ✅"
        + (f"\n• <b>Join Request Link:</b> <code>{esc(rec['invite_link'])}</code>" if rec.get("invite_link") else ""),
        use_premium=use_premium,
    )


@router.message(Command("removechannel"), F.chat.type == "private")
async def cmd_removechannel(message: Message, bot: Bot, db: Database, config: Config) -> None:
    if not message.from_user or not is_admin(message.from_user.id, config):
        await deny_unauthorized(message)
        return
    settings = await db.get_settings()
    use_premium = bool(settings.get("premium_emojis", True))
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip().lstrip("-").isdigit():
        await send_rich_html(
            bot,
            message.chat.id,
            "{{em:warn}} Usage: <code>/removechannel -100xxxxxxxxxx</code>",
            use_premium=use_premium,
        )
        return
    cid = int(parts[1].strip())
    removed = await db.remove_channel(cid)
    if removed:
        await send_rich_html(
            bot,
            message.chat.id,
            f"{{{{em:check}}}} Channel <code>{cid}</code> removed. Auto-approval ഇനി ഇവിടെ run ചെയ്യില്ല.",
            use_premium=use_premium,
        )
    else:
        await send_rich_html(
            bot,
            message.chat.id,
            f"{{{{em:warn}}}} Channel <code>{cid}</code> database-ൽ ഇല്ല.",
            use_premium=use_premium,
        )


@router.message(Command("channels"), F.chat.type == "private")
async def cmd_channels(message: Message, bot: Bot, db: Database, config: Config) -> None:
    if not message.from_user or not is_admin(message.from_user.id, config):
        await deny_unauthorized(message)
        return
    await show_channels_list(bot, db, message.chat.id)


async def show_channels_list(bot: Bot, db: Database, chat_id: int) -> None:
    settings = await db.get_settings()
    use_premium = bool(settings.get("premium_emojis", True))
    rows = await db.list_channels()
    if not rows:
        await send_rich_html(
            bot,
            chat_id,
            "{{em:announce}} <b>No Channels Registered</b>\n"
            "ഒരു channel add ചെയ്യാൻ <code>/addchannel -100...</code> അല്ലെങ്കിൽ ഒരു message forward ചെയ്യൂ.",
            use_premium=use_premium,
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[[InlineKeyboardButton(text="⬅️ Admin Panel", callback_data="adm:home")]]
            ),
        )
        return

    lines = ["{{em:announce}} <b>REGISTERED CHANNELS</b>\n━━━━━━━━━━━━━━━━━━━━━"]
    kb_rows: list[list[InlineKeyboardButton]] = []
    for ch in rows:
        st = "ON ✅" if ch["auto_approve"] else "OFF ⛔"
        lines.append(
            f"\n• <b>{esc(ch['title'])}</b>\n"
            f"  ID: <code>{ch['channel_id']}</code> | Approve: <b>{st}</b> | Joined: <b>{ch['approved_count']}</b>"
        )
        kb_rows.append(
            [
                InlineKeyboardButton(
                    text=f"ℹ️ {ch['title'][:18]}",
                    callback_data=f"ch:info:{ch['channel_id']}",
                ),
                InlineKeyboardButton(
                    text=f"{'⏸ Pause' if ch['auto_approve'] else '▶️ Resume'}",
                    callback_data=f"ch:toggle:{ch['channel_id']}",
                ),
            ]
        )
    kb_rows.append([InlineKeyboardButton(text="⬅️ Admin Panel", callback_data="adm:home")])
    await send_rich_html(
        bot,
        chat_id,
        "\n".join(lines),
        use_premium=use_premium,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_rows),
    )


@router.message(Command("channelinfo"), F.chat.type == "private")
async def cmd_channelinfo(message: Message, bot: Bot, db: Database, config: Config) -> None:
    if not message.from_user or not is_admin(message.from_user.id, config):
        await deny_unauthorized(message)
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip().lstrip("-").isdigit():
        await message.answer("Usage: /channelinfo -100xxxxxxxxxx")
        return
    await _send_channel_info(bot, db, message.chat.id, int(parts[1].strip()))


async def _send_channel_info(bot: Bot, db: Database, chat_id: int, cid: int) -> None:
    settings = await db.get_settings()
    use_premium = bool(settings.get("premium_emojis", True))
    ch = await db.get_channel(cid)
    if not ch:
        await send_rich_html(bot, chat_id, f"{{{{em:warn}}}} Channel <code>{cid}</code> registered അല്ല.", use_premium=use_premium)
        return
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"Auto Approve: {'ON ✅' if ch['auto_approve'] else 'OFF ⛔'}",
                    callback_data=f"ch:toggle:{cid}",
                ),
                InlineKeyboardButton(
                    text=f"Welcome: {'ON ✅' if ch['welcome_enabled'] else 'OFF ⛔'}",
                    callback_data=f"ch:wtoggle:{cid}",
                ),
            ],
            [InlineKeyboardButton(text="🗑️ Remove Channel", callback_data=f"ch:rm:{cid}")],
            [InlineKeyboardButton(text="⬅️ All Channels", callback_data="adm:channels")],
        ]
    )
    await send_rich_html(
        bot,
        chat_id,
        f"{{{{em:pin}}}} <b>{esc(ch['title'])}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"• <b>Channel ID:</b> <code>{ch['channel_id']}</code>\n"
        f"• <b>Username:</b> {'@' + esc(ch['username']) if ch.get('username') else 'Private'}\n"
        f"• <b>Total Approved Joins:</b> <b>{ch['approved_count']}</b>\n"
        f"• <b>Added By Admin:</b> <code>{ch['added_by']}</code>\n"
        f"• <b>Invite Link:</b> <code>{esc(ch.get('invite_link') or 'N/A')}</code>",
        use_premium=use_premium,
        reply_markup=kb,
    )


@router.callback_query(F.data.startswith("ch:"))
async def cb_channel_actions(query: CallbackQuery, bot: Bot, db: Database, config: Config) -> None:
    if not query.from_user or not is_admin(query.from_user.id, config):
        await deny_unauthorized(query)
        return
    await query.answer()
    parts = (query.data or "").split(":")
    if len(parts) < 3:
        return
    action, raw_cid = parts[1], parts[2]
    if not raw_cid.lstrip("-").isdigit():
        return
    cid = int(raw_cid)
    settings = await db.get_settings()
    use_premium = bool(settings.get("premium_emojis", True))

    if action == "reg":
        ok, err, rec = await _verify_and_register_channel(bot, db, cid, query.from_user.id)
        if not ok or not rec:
            await send_rich_html(bot, query.message.chat.id, f"{{{{em:warn}}}} {err}", use_premium=use_premium)
            return
        await send_rich_html(
            bot,
            query.message.chat.id,
            f"{{{{em:check}}}} <b>{esc(rec['title'])}</b> (<code>{cid}</code>) registered! Auto-Approval now ACTIVE.",
            use_premium=use_premium,
        )
    elif action == "info":
        await _send_channel_info(bot, db, query.message.chat.id, cid)
    elif action == "toggle":
        await db.pool.execute(
            "UPDATE channels SET auto_approve = NOT auto_approve, updated_at = NOW() WHERE channel_id = $1",
            cid,
        )
        await _send_channel_info(bot, db, query.message.chat.id, cid)
    elif action == "wtoggle":
        await db.pool.execute(
            "UPDATE channels SET welcome_enabled = NOT welcome_enabled, updated_at = NOW() WHERE channel_id = $1",
            cid,
        )
        await _send_channel_info(bot, db, query.message.chat.id, cid)
    elif action == "rm":
        await db.remove_channel(cid)
        await show_channels_list(bot, db, query.message.chat.id)


async def handle_await_addchannel_message(
    message: Message, bot: Bot, db: Database, config: Config
) -> bool:
    """Capture forwarded channel message, -100 ID, or @username during /addchannel flow."""
    if not message.from_user or not is_admin(message.from_user.id, config):
        return False
    ref: int | str | None = None
    fwd_chat = getattr(message, "forward_from_chat", None)
    if fwd_chat and fwd_chat.type == "channel":
        ref = fwd_chat.id
    elif message.text:
        raw = message.text.strip()
        if raw.lstrip("-").isdigit():
            ref = int(raw)
        elif raw.startswith("@") and len(raw) >= 4:
            ref = raw
    settings = await db.get_settings()
    use_premium = bool(settings.get("premium_emojis", True))
    if ref is None:
        await send_rich_html(
            bot,
            message.chat.id,
            "{{em:warn}} Channel-ന്റെ <code>-100...</code> ID, <code>@username</code>, അല്ലെങ്കിൽ ഒരു channel message <b>forward</b> ചെയ്യൂ (അല്ലെങ്കിൽ <code>/cancel</code>).",
            use_premium=use_premium,
        )
        return True

    ok, err, rec = await _verify_and_register_channel(bot, db, ref, message.from_user.id)
    if not ok or not rec:
        await send_rich_html(bot, message.chat.id, f"{{{{em:warn}}}} {err}", use_premium=use_premium)
        return True

    await db.clear_admin_state(message.from_user.id)
    await send_rich_html(
        bot,
        message.chat.id,
        f"{{{{em:check}}}} <b>Channel Registered &amp; Active!</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"• <b>Title:</b> {esc(rec['title'])}\n"
        f"• <b>ID:</b> <code>{rec['channel_id']}</code>\n"
        f"• <b>Auto Approve:</b> ON ✅\n"
        f"• <b>Welcome Sequence:</b> ON ✅",
        use_premium=use_premium,
    )
    return True
