from __future__ import annotations

import asyncio
import secrets

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from app.config import Config
from app.database import Database
from app.handlers.welcome import InDbStateFilter
from app.keyboards import broadcast_confirm_kb, parse_button_row
from app.media import extract_message_payload, send_payload_to_chat
from app.security import deny_unauthorized, is_admin
from app.services import send_rich_html
from app.services.broadcaster import run_broadcast

router = Router(name="broadcast")


async def send_broadcast_confirm_card(bot: Bot, db: Database, chat_id: int, broadcast_id: int) -> None:
    bc = await db.get_broadcast(broadcast_id)
    if not bc:
        return
    eligible = await db.count_eligible_recipients()
    settings = await db.get_settings()
    use_premium = bool(settings.get("premium_emojis", True))
    btn_cnt = sum(len(r) for r in (bc.get("buttons_json") or []))

    await send_payload_to_chat(bot, chat_id, bc, use_premium_emoji=use_premium)
    await send_rich_html(
        bot,
        chat_id,
        f"{{{{em:announce}}}} <b>CONFIRM BROADCAST — <code>{bc['code']}</code></b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"• <b>Message Type:</b> <code>{bc['msg_type']}</code>\n"
        f"• <b>Inline Buttons:</b> <b>{btn_cnt}</b>\n"
        f"• <b>Total Eligible Users:</b> <b>{eligible}</b>\n\n"
        f"Optional: button add ചെയ്യാൻ <code>/button LABEL | https://...</code> (അല്ലെങ്കിൽ <code>/bcbutton</code>).\n"
        f"Confirm ചെയ്താൽ opted-in users-ന് എല്ലാം send ചെയ്യും.",
        use_premium=use_premium,
        reply_markup=broadcast_confirm_kb(broadcast_id),
    )


@router.message(Command("broadcast"), F.chat.type == "private")
async def cmd_broadcast(message: Message, bot: Bot, db: Database, config: Config) -> None:
    if not message.from_user or not is_admin(message.from_user.id, config):
        await deny_unauthorized(message)
        return
    await db.set_admin_state(message.from_user.id, "broadcast_builder", {})
    settings = await db.get_settings()
    eligible = await db.count_eligible_recipients()
    await send_rich_html(
        bot,
        message.chat.id,
        f"{{{{em:announce}}}} <b>ADVANCED BROADCAST STUDIO</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"• <b>Eligible Users:</b> <b>{eligible}</b>\n\n"
        f"Broadcast ചെയ്യേണ്ട message അയക്കുകയോ <b>forward</b> ചെയ്യുകയോ ചെയ്യൂ:\n"
        f"Text, Premium Emojis, Photo, Video, GIF, PDF/Document, Audio, Voice, Sticker.\n\n"
        f"Cancel ചെയ്യാൻ: <code>/cancel</code>",
        use_premium=bool(settings.get("premium_emojis", True)),
    )


@router.message(Command("bcbutton"), F.chat.type == "private")
async def cmd_bcbutton(message: Message, bot: Bot, db: Database, config: Config) -> None:
    if not message.from_user or not is_admin(message.from_user.id, config):
        await deny_unauthorized(message)
        return
    settings = await db.get_settings()
    use_premium = bool(settings.get("premium_emojis", True))
    st = await db.get_admin_state(message.from_user.id)
    if not st or st[0] != "broadcast_confirm":
        await send_rich_html(bot, message.chat.id, "{{em:warn}} ആദ്യം <code>/broadcast</code> അയച്ച് message select ചെയ്യൂ.", use_premium=use_premium)
        return
    parts = (message.text or "").split(maxsplit=1)
    row, err = parse_button_row(parts[1] if len(parts) > 1 else "")
    if err or not row:
        await send_rich_html(bot, message.chat.id, f"{{{{em:warn}}}} {err}", use_premium=use_premium)
        return
    bid = int(st[1].get("broadcast_id", 0))
    await db.append_button_to_broadcast(bid, row)
    await send_broadcast_confirm_card(bot, db, message.chat.id, bid)


@router.message(F.chat.type == "private", InDbStateFilter("broadcast_builder"))
async def capture_broadcast_msg(message: Message, bot: Bot, db: Database, config: Config) -> None:
    payload = extract_message_payload(message)
    code = f"BC-{secrets.token_hex(3).upper()}"
    bid = await db.create_broadcast_draft(code, message.from_user.id, payload)
    await db.set_admin_state(message.from_user.id, "broadcast_confirm", {"broadcast_id": bid})
    await send_broadcast_confirm_card(bot, db, message.chat.id, bid)


@router.callback_query(F.data.startswith("bc:"))
async def cb_broadcast_actions(query: CallbackQuery, bot: Bot, db: Database, config: Config) -> None:
    if not query.from_user or not is_admin(query.from_user.id, config):
        await deny_unauthorized(query)
        return
    await query.answer()
    parts = (query.data or "").split(":")
    if len(parts) < 3 or not parts[2].isdigit():
        return
    action, bid = parts[1], int(parts[2])
    settings = await db.get_settings()
    use_premium = bool(settings.get("premium_emojis", True))

    if action == "cancel":
        await db.pool.execute("UPDATE broadcasts SET status = 'cancelled' WHERE id = $1 AND status = 'draft'", bid)
        await db.clear_admin_state(query.from_user.id)
        await send_rich_html(bot, query.message.chat.id, "{{em:check}} Broadcast cancelled.", use_premium=use_premium)
        return

    if action == "go":
        await db.clear_admin_state(query.from_user.id)
        prog = await send_rich_html(
            bot,
            query.message.chat.id,
            "{{em:hourglass}} <b>Starting broadcast...</b>",
            use_premium=use_premium,
        )
        if not prog:
            return
        asyncio.create_task(
            run_broadcast(
                bot=bot,
                db=db,
                config=config,
                broadcast_id=bid,
                admin_chat_id=query.message.chat.id,
                progress_message_id=prog.message_id,
            )
        )
