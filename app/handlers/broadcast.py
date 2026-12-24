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
from app.variables import VARIABLES_HELP_HTML, build_user_vars

router = Router(name="broadcast")

_bc_locks: dict[int, asyncio.Lock] = {}


def _get_lock(admin_id: int) -> asyncio.Lock:
    lk = _bc_locks.get(admin_id)
    if lk is None:
        lk = asyncio.Lock()
        _bc_locks[admin_id] = lk
    return lk


async def send_broadcast_confirm_card(
    bot: Bot, db: Database, chat_id: int, broadcast_id: int, preview_user=None
) -> None:
    bc = await db.get_broadcast(broadcast_id)
    if not bc:
        return
    items = await db.get_broadcast_items(broadcast_id)
    eligible = await db.count_eligible_recipients()
    settings = await db.get_settings()
    use_premium = bool(settings.get("premium_emojis", True))
    types_summary = ", ".join(it.get("msg_type", "text") for it in items)
    btn_cnt = sum(sum(len(r) for r in (it.get("buttons_json") or [])) for it in items)
    preview_vars = build_user_vars(
        user_id=getattr(preview_user, "id", chat_id),
        first_name=getattr(preview_user, "first_name", "Member") or "Member",
        last_name=getattr(preview_user, "last_name", "") or "",
        username=getattr(preview_user, "username", "") or "",
        channel_title="GLITCH X SHOT",
        status_label="VERIFIED MEMBER",
    )

    for it in items:
        await send_payload_to_chat(
            bot,
            chat_id,
            it,
            use_premium_emoji=use_premium,
            variables=preview_vars,
            mention_user_id=getattr(preview_user, "id", chat_id),
        )
        if len(items) > 1:
            await asyncio.sleep(0.25)

    await send_rich_html(
        bot,
        chat_id,
        f"{{{{em:announce}}}} <b>CONFIRM BROADCAST — <code>{bc['code']}</code></b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"• <b>Total Items:</b> <b>{len(items)}</b> (<code>{types_summary}</code>)\n"
        f"• <b>Inline Buttons:</b> <b>{btn_cnt}</b>\n"
        f"• <b>Total Eligible Users:</b> <b>{eligible}</b>\n\n"
        f"• Button on latest item: <code>/button LABEL | https://...</code>\n"
        f"• Combine media/APK/files/text: tap <b>➕ Add Another Media / File / Text</b>\n"
        f"Confirm ചെയ്താൽ opted-in users-ന് sequence ആയി send ചെയ്യും.",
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
        f"Send or forward ANY single item, album, or combination:\n"
        f"• Media alone (Photo, Video, Video Note, GIF, Audio, Voice, Sticker)\n"
        f"• Files alone (APK, PDF, ZIP, Documents)\n"
        f"• Or combine text + media + APK + buttons in one broadcast!\n\n"
        f"{VARIABLES_HELP_HTML}\n\n"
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
        await send_rich_html(
            bot,
            message.chat.id,
            "{{em:warn}} ആദ്യം <code>/broadcast</code> അയച്ച് message select ചെയ്യൂ.",
            use_premium=use_premium,
        )
        return
    parts = (message.text or "").split(maxsplit=1)
    row, err = parse_button_row(parts[1] if len(parts) > 1 else "")
    if err or not row:
        await send_rich_html(bot, message.chat.id, f"{{{{em:warn}}}} {err}", use_premium=use_premium)
        return
    bid = int(st[1].get("broadcast_id", 0))
    await db.append_button_to_broadcast(bid, row)
    await send_broadcast_confirm_card(bot, db, message.chat.id, bid, preview_user=message.from_user)


@router.message(F.chat.type == "private", InDbStateFilter("broadcast_builder"))
async def capture_broadcast_msg(message: Message, bot: Bot, db: Database, config: Config) -> None:
    admin_id = message.from_user.id
    mgid = message.media_group_id
    need_album_flush = False
    bid = 0

    async with _get_lock(admin_id):
        payload = extract_message_payload(message)
        st = await db.get_admin_state(admin_id)
        data = st[1] if st else {}
        existing_bid = data.get("broadcast_id")

        if existing_bid:
            bid = int(existing_bid)
            pos = await db.add_broadcast_item(bid, payload)
        else:
            code = f"BC-{secrets.token_hex(3).upper()}"
            bid = await db.create_broadcast_draft(code, admin_id, payload)
            pos = 1

        if mgid:
            await db.set_admin_state(
                admin_id,
                "broadcast_builder",
                {"broadcast_id": bid, "media_group_id": mgid},
            )
            need_album_flush = (pos == 1) or (data.get("media_group_id") != mgid)
        else:
            await db.set_admin_state(admin_id, "broadcast_confirm", {"broadcast_id": bid})

    if mgid:
        if need_album_flush:
            await asyncio.sleep(1.0)
            async with _get_lock(admin_id):
                cur_st = await db.get_admin_state(admin_id)
                if cur_st and cur_st[0] == "broadcast_builder" and cur_st[1].get("broadcast_id") == bid:
                    await db.set_admin_state(admin_id, "broadcast_confirm", {"broadcast_id": bid})
                    await send_broadcast_confirm_card(bot, db, message.chat.id, bid, preview_user=message.from_user)
        return

    await send_broadcast_confirm_card(bot, db, message.chat.id, bid, preview_user=message.from_user)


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

    if action == "add":
        await db.set_admin_state(query.from_user.id, "broadcast_builder", {"broadcast_id": bid})
        await send_rich_html(
            bot,
            query.message.chat.id,
            "{{em:spark}} <b>Send the next item</b> (text, photo, video, APK, PDF, audio, voice, sticker, GIF, or album) to append to this broadcast — or <code>/cancel</code>.",
            use_premium=use_premium,
        )
        return

    if action == "cancel":
        await db.cancel_broadcast(bid)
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
