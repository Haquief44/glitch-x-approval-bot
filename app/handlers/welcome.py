from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, F, Router
from aiogram.filters import BaseFilter, Command
from aiogram.types import CallbackQuery, Message

from app.config import Config
from app.database import Database
from app.handlers.channels import handle_await_addchannel_message
from app.keyboards import (
    parse_button_row,
    welcome_clear_confirm_kb,
    welcome_menu_kb,
)
from app.media import extract_message_payload, send_payload_to_chat
from app.security import deny_unauthorized, is_admin
from app.services import send_rich_html
from app.variables import VARIABLES_HELP_HTML, build_user_vars

logger = logging.getLogger(__name__)
router = Router(name="welcome")


class InDbStateFilter(BaseFilter):
    def __init__(self, expected_state: str) -> None:
        self.expected_state = expected_state

    async def __call__(self, message: Message, db: Database, config: Config) -> bool:
        if not message.from_user or not is_admin(message.from_user.id, config):
            return False
        if (message.text or "").startswith("/"):
            return False
        st = await db.get_admin_state(message.from_user.id)
        return bool(st and st[0] == self.expected_state)


async def show_welcome_menu(bot: Bot, db: Database, chat_id: int) -> None:
    settings = await db.get_settings()
    welcomes = await db.get_welcome_messages(active=True)
    drafts = await db.get_welcome_messages(active=False)
    await send_rich_html(
        bot,
        chat_id,
        f"{{{{em:chat}}}} <b>UNLIMITED WELCOME MESSAGE BUILDER</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"• <b>Active Sequence:</b> <b>{len(welcomes)}</b> messages\n"
        f"• <b>Current Draft:</b> <b>{len(drafts)}</b> messages\n\n"
        f"<b>Workflow:</b>\n"
        f"1️⃣ <code>/setwelcome</code> — Start/rebuild unlimited sequence\n"
        f"2️⃣ Send/forward any text, photo, video, GIF, PDF, audio, voice, sticker\n"
        f"3️⃣ <code>/button TEXT | https://link</code> — Attach button (use <code>||</code> for same row)\n"
        f"4️⃣ <code>/done</code> — Save &amp; activate sequence",
        use_premium=bool(settings.get("premium_emojis", True)),
        reply_markup=welcome_menu_kb(),
    )


@router.message(Command("setwelcome"), F.chat.type == "private")
async def cmd_setwelcome(message: Message, bot: Bot, db: Database, config: Config) -> None:
    if not message.from_user or not is_admin(message.from_user.id, config):
        await deny_unauthorized(message)
        return
    await db.start_welcome_draft(message.from_user.id)
    settings = await db.get_settings()
    await send_rich_html(
        bot,
        message.chat.id,
        "{{em:spark}} <b>WELCOME BUILDER MODE ACTIVE</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        "ഇനി എത്ര welcome messages വേണമെങ്കിലും അയക്കുകയോ <b>forward</b> ചെയ്യുകയോ ചെയ്യാം (No limit!).\n\n"
        "• Supported: Text, Bold/Italic, Premium Emojis, Photo, Video, Video Note, GIF, Document/PDF, Audio, Voice, Sticker\n"
        "• Add button to latest msg: <code>/button JOIN | https://t.me/...</code>\n"
        "• Multiple buttons same row: <code>/button A | https://a.com || B | https://b.com</code>\n"
        "• Save &amp; activate: <code>/done</code> | Cancel: <code>/cancel</code>\n\n"
        f"{VARIABLES_HELP_HTML}",
        use_premium=bool(settings.get("premium_emojis", True)),
    )


@router.message(Command("button"), F.chat.type == "private")
async def cmd_button(message: Message, bot: Bot, db: Database, config: Config) -> None:
    if not message.from_user or not is_admin(message.from_user.id, config):
        await deny_unauthorized(message)
        return
    settings = await db.get_settings()
    use_premium = bool(settings.get("premium_emojis", True))
    parts = (message.text or "").split(maxsplit=1)
    row, err = parse_button_row(parts[1] if len(parts) > 1 else "")
    if err or not row:
        await send_rich_html(
            bot,
            message.chat.id,
            f"{{{{em:warn}}}} {err or 'Invalid button'}\nExample: <code>/button JOIN CHANNEL | https://t.me/yourchannel</code>",
            use_premium=use_premium,
        )
        return

    st = await db.get_admin_state(message.from_user.id)
    if st and st[0] == "broadcast_confirm":
        bid = int(st[1].get("broadcast_id", 0))
        ok = await db.append_button_to_broadcast(bid, row)
        if not ok:
            await send_rich_html(bot, message.chat.id, "{{em:warn}} Active broadcast draft കണ്ടെത്താനായില്ല.", use_premium=use_premium)
            return
        from app.handlers.broadcast import send_broadcast_confirm_card
        await send_broadcast_confirm_card(bot, db, message.chat.id, bid)
        return

    if not st or st[0] != "welcome_builder":
        await send_rich_html(
            bot,
            message.chat.id,
            "{{em:warn}} ആദ്യം <code>/setwelcome</code> (അല്ലെങ്കിൽ <code>/broadcast</code>) start ചെയ്യൂ.",
            use_premium=use_premium,
        )
        return

    pos = await db.append_button_to_last_draft(row)
    if pos is None:
        await send_rich_html(
            bot,
            message.chat.id,
            "{{em:warn}} Button attach ചെയ്യാൻ ആദ്യം Welcome Message 1 അയക്കൂ!",
            use_premium=use_premium,
        )
        return

    labels = " | ".join(b["text"] for b in row)
    await send_rich_html(
        bot,
        message.chat.id,
        f"{{{{em:check}}}} Button row added to <b>Welcome Message #{pos}</b>: <code>{labels}</code>\n"
        f"കൂടുതൽ buttons add ചെയ്യാൻ വീണ്ടും <code>/button</code> അയക്കാം, അടുത്ത message അയക്കാം, അല്ലെങ്കിൽ <code>/done</code>.",
        use_premium=use_premium,
    )


@router.message(Command("done"), F.chat.type == "private")
async def cmd_done(message: Message, bot: Bot, db: Database, config: Config) -> None:
    if not message.from_user or not is_admin(message.from_user.id, config):
        await deny_unauthorized(message)
        return
    settings = await db.get_settings()
    use_premium = bool(settings.get("premium_emojis", True))
    count = await db.activate_welcome_draft(message.from_user.id)
    if count == 0:
        await send_rich_html(
            bot,
            message.chat.id,
            "{{em:warn}} Draft-ൽ messages ഒന്നും ഇല്ല. ആദ്യം <code>/setwelcome</code> അയച്ച് messages add ചെയ്യൂ.",
            use_premium=use_premium,
        )
        return
    await send_rich_html(
        bot,
        message.chat.id,
        f"{{{{em:party}}}} <b>WELCOME SEQUENCE SAVED &amp; ACTIVATED!</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"{{{{em:check}}}} Total Active Messages: <b>{count}</b>\n"
        f"PostgreSQL-ൽ permanently saved ആണ് (Render restart ആയാലും നഷ്ടപ്പെടില്ല).\n"
        f"Preview കാണാൻ: <code>/previewwelcome</code>",
        use_premium=use_premium,
    )


@router.message(Command("cancel"), F.chat.type == "private")
async def cmd_cancel(message: Message, bot: Bot, db: Database, config: Config) -> None:
    if not message.from_user or not is_admin(message.from_user.id, config):
        await deny_unauthorized(message)
        return
    await db.clear_admin_state(message.from_user.id)
    await db.clear_welcome_drafts()
    settings = await db.get_settings()
    await send_rich_html(
        bot,
        message.chat.id,
        "{{em:check}} Current builder / pending action cancelled.",
        use_premium=bool(settings.get("premium_emojis", True)),
    )


@router.message(Command("clearwelcome"), F.chat.type == "private")
async def cmd_clearwelcome(message: Message, bot: Bot, db: Database, config: Config) -> None:
    if not message.from_user or not is_admin(message.from_user.id, config):
        await deny_unauthorized(message)
        return
    settings = await db.get_settings()
    deleted = await db.clear_welcome_sequence(active_only=True)
    await send_rich_html(
        bot,
        message.chat.id,
        f"{{{{em:check}}}} Cleared <b>{deleted}</b> active welcome messages.",
        use_premium=bool(settings.get("premium_emojis", True)),
    )


@router.message(Command("welcomeinfo"), F.chat.type == "private")
async def cmd_welcomeinfo(message: Message, bot: Bot, db: Database, config: Config) -> None:
    if not message.from_user or not is_admin(message.from_user.id, config):
        await deny_unauthorized(message)
        return
    await _send_welcome_info(bot, db, message.chat.id)


async def _send_welcome_info(bot: Bot, db: Database, chat_id: int) -> None:
    settings = await db.get_settings()
    items = await db.get_welcome_messages(active=True)
    if not items:
        await send_rich_html(
            bot,
            chat_id,
            "{{em:warn}} Active welcome sequence ഇല്ല. Create ചെയ്യാൻ: <code>/setwelcome</code>",
            use_premium=bool(settings.get("premium_emojis", True)),
        )
        return
    lines = [f"{{{{em:chat}}}} <b>WELCOME SEQUENCE ({len(items)} messages)</b>\n━━━━━━━━━━━━━━━━━━━━━"]
    for item in items:
        btn_cnt = sum(len(r) for r in (item.get("buttons_json") or []))
        lines.append(
            f"• <b>#{item['position']}</b> — <code>{item['msg_type']}</code> | Buttons: <b>{btn_cnt}</b>"
        )
    await send_rich_html(bot, chat_id, "\n".join(lines), use_premium=bool(settings.get("premium_emojis", True)))


@router.message(Command("previewwelcome"), F.chat.type == "private")
async def cmd_previewwelcome(message: Message, bot: Bot, db: Database, config: Config) -> None:
    if not message.from_user or not is_admin(message.from_user.id, config):
        await deny_unauthorized(message)
        return
    await _send_welcome_preview(bot, db, message.chat.id, preview_user=message.from_user)


async def _send_welcome_preview(bot: Bot, db: Database, chat_id: int, preview_user: Any = None) -> None:
    settings = await db.get_settings()
    use_premium = bool(settings.get("premium_emojis", True))
    items = await db.get_welcome_messages(active=True)
    if not items:
        await send_rich_html(
            bot,
            chat_id,
            "{{em:warn}} Preview ചെയ്യാൻ active welcome messages ഇല്ല.",
            use_premium=use_premium,
        )
        return
    preview_vars = build_user_vars(
        user_id=getattr(preview_user, "id", chat_id),
        first_name=getattr(preview_user, "first_name", "Member") or "Member",
        last_name=getattr(preview_user, "last_name", "") or "",
        username=getattr(preview_user, "username", "") or "",
        channel_title="GLITCH X SHOT",
        member_no=1,
        status_label="VERIFIED MEMBER",
    )
    await send_rich_html(
        bot,
        chat_id,
        f"{{{{em:eye}}}} <b>PREVIEW: {len(items)} sequential welcome messages</b> (variables filled with your profile)",
        use_premium=use_premium,
    )
    for item in items:
        await send_payload_to_chat(
            bot,
            chat_id,
            item,
            use_premium_emoji=use_premium,
            variables=preview_vars,
            mention_user_id=getattr(preview_user, "id", chat_id),
        )
        await asyncio.sleep(0.3)


@router.callback_query(F.data.startswith("wel:"))
async def cb_welcome_actions(query: CallbackQuery, bot: Bot, db: Database, config: Config) -> None:
    if not query.from_user or not is_admin(query.from_user.id, config):
        await deny_unauthorized(query)
        return
    await query.answer()
    action = (query.data or "").split(":", 1)[1]
    settings = await db.get_settings()
    use_premium = bool(settings.get("premium_emojis", True))

    if action == "start":
        await db.start_welcome_draft(query.from_user.id)
        await send_rich_html(
            bot,
            query.message.chat.id,
            "{{em:spark}} <b>Welcome Builder Mode Started!</b>\nSend or forward unlimited messages, attach buttons via <code>/button TEXT | URL</code>, then send <code>/done</code>.",
            use_premium=use_premium,
        )
    elif action == "preview":
        await _send_welcome_preview(bot, db, query.message.chat.id, preview_user=query.from_user)
    elif action == "info":
        await _send_welcome_info(bot, db, query.message.chat.id)
    elif action == "clear_ask":
        await send_rich_html(
            bot,
            query.message.chat.id,
            "{{em:warn}} Active welcome sequence മുഴുവനും delete ചെയ്യണോ?",
            use_premium=use_premium,
            reply_markup=welcome_clear_confirm_kb(),
        )
    elif action == "clear_yes":
        deleted = await db.clear_welcome_sequence(active_only=True)
        await send_rich_html(
            bot,
            query.message.chat.id,
            f"{{{{em:check}}}} Cleared <b>{deleted}</b> welcome messages.",
            use_premium=use_premium,
        )


@router.message(F.chat.type == "private", InDbStateFilter("await_addchannel"))
async def capture_addchannel_msg(message: Message, bot: Bot, db: Database, config: Config) -> None:
    await handle_await_addchannel_message(message, bot, db, config)


@router.message(F.chat.type == "private", InDbStateFilter("welcome_builder"))
async def capture_welcome_msg(message: Message, bot: Bot, db: Database, config: Config) -> None:
    payload = extract_message_payload(message)
    _, pos = await db.add_welcome_draft_item(payload, message.from_user.id)
    settings = await db.get_settings()
    await send_rich_html(
        bot,
        message.chat.id,
        f"{{{{em:check}}}} Saved as <b>Welcome Message #{pos}</b> (<code>{payload['msg_type']}</code>)\n"
        f"• Add button: <code>/button LABEL | https://...</code>\n"
        f"• Next message അയക്കാം, അല്ലെങ്കിൽ finish ചെയ്യാൻ <code>/done</code>.",
        use_premium=bool(settings.get("premium_emojis", True)),
    )
