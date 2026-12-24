from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from app.config import Config
from app.database import Database
from app.handlers.channels import show_channels_list
from app.handlers.welcome import show_welcome_menu
from app.keyboards import admin_home_kb, back_admin_kb, settings_kb
from app.security import deny_unauthorized, is_admin
from app.services import send_rich_html

router = Router(name="admin")


async def send_admin_dashboard(bot: Bot, db: Database, chat_id: int) -> None:
    stats = await db.get_stats()
    settings = await db.get_settings()
    use_premium = bool(settings.get("premium_emojis", True))
    await send_rich_html(
        bot,
        chat_id,
        f"{{{{em:crown}}}} <b>GLITCH X APPROVAL BOT — ADMIN PANEL</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"• <b>Registered Users:</b> <b>{stats['total_users']}</b> (Reachable: <b>{stats['eligible_users']}</b>)\n"
        f"• <b>Approved Join Requests:</b> <b>{stats['approved_joins']}</b>\n"
        f"• <b>Registered Channels:</b> <b>{stats['total_channels']}</b>\n"
        f"• <b>Welcome Messages:</b> <b>{stats['welcome_count']}</b>\n"
        f"• <b>Broadcasts Sent:</b> <b>{stats['total_broadcasts']}</b> "
        f"(✅ {stats['bc_sent']} | ❌ {stats['bc_failed']})\n\n"
        f"താഴെയുള്ള മെനു ഉപയോഗിച്ച് manage ചെയ്യാം:",
        use_premium=use_premium,
        reply_markup=admin_home_kb(),
    )


@router.message(Command("admin"), F.chat.type == "private")
async def cmd_admin(message: Message, bot: Bot, db: Database, config: Config) -> None:
    if not message.from_user or not is_admin(message.from_user.id, config):
        await deny_unauthorized(message)
        return
    await send_admin_dashboard(bot, db, message.chat.id)


@router.callback_query(F.data.startswith("adm:"))
async def cb_admin_nav(query: CallbackQuery, bot: Bot, db: Database, config: Config) -> None:
    if not query.from_user or not is_admin(query.from_user.id, config):
        await deny_unauthorized(query)
        return
    await query.answer()
    section = (query.data or "").split(":", 1)[1]
    chat_id = query.message.chat.id
    settings = await db.get_settings()
    use_premium = bool(settings.get("premium_emojis", True))

    if section == "home":
        await send_admin_dashboard(bot, db, chat_id)
    elif section == "stats":
        st = await db.get_stats()
        await send_rich_html(
            bot,
            chat_id,
            f"{{{{em:chart}}}} <b>BOT LIVE STATISTICS</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"• <b>Total Users:</b> <b>{st['total_users']}</b>\n"
            f"• <b>Broadcast Eligible:</b> <b>{st['eligible_users']}</b>\n"
            f"• <b>Opted Out (/stop):</b> <b>{st['opted_out_users']}</b>\n"
            f"• <b>Blocked Bot:</b> <b>{st['blocked_users']}</b>\n"
            f"• <b>Registered Channels:</b> <b>{st['total_channels']}</b>\n"
            f"• <b>Approved Join Requests:</b> <b>{st['approved_joins']}</b>\n"
            f"• <b>Welcome DMs Delivered:</b> <b>{st['welcomes_delivered']}</b>\n"
            f"• <b>Welcome DMs Unreachable:</b> <b>{st['welcomes_unreachable']}</b>\n"
            f"• <b>Total Broadcasts:</b> <b>{st['total_broadcasts']}</b>\n"
            f"• <b>BC Delivered:</b> <b>{st['bc_sent']}</b> | <b>Blocked:</b> <b>{st['bc_blocked']}</b> | <b>Failed:</b> <b>{st['bc_failed']}</b>",
            use_premium=use_premium,
            reply_markup=back_admin_kb(),
        )
    elif section == "users":
        st = await db.get_stats()
        await send_rich_html(
            bot,
            chat_id,
            f"{{{{em:user}}}} <b>USER STATISTICS</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"• <b>Total Registered:</b> <b>{st['total_users']}</b>\n"
            f"• <b>Active Opted-In:</b> <b>{st['eligible_users']}</b>\n"
            f"• <b>Unsubscribed (/stop):</b> <b>{st['opted_out_users']}</b>\n"
            f"• <b>Blocked / Deactivated:</b> <b>{st['blocked_users']}</b>\n\n"
            f"<i>Telegram Bot API rule:</i> ഒരാൾ bot-നെ <code>/start</code> ചെയ്യാതെ bot-ന് ആദ്യം private DM അയക്കാൻ കഴിയില്ല.",
            use_premium=use_premium,
            reply_markup=back_admin_kb(),
        )
    elif section == "broadcast":
        await db.set_admin_state(query.from_user.id, "broadcast_builder", {})
        eligible = await db.count_eligible_recipients()
        await send_rich_html(
            bot,
            chat_id,
            f"{{{{em:announce}}}} <b>BROADCAST MODE READY</b>\n"
            f"Eligible Users: <b>{eligible}</b>\n"
            f"Send or forward ANY message/media now (or <code>/cancel</code>).",
            use_premium=use_premium,
        )
    elif section == "welcome":
        await show_welcome_menu(bot, db, chat_id)
    elif section == "channels":
        await show_channels_list(bot, db, chat_id)
    elif section == "settings":
        await send_rich_html(
            bot,
            chat_id,
            "{{em:gear}} <b>BOT SETTINGS</b>\n━━━━━━━━━━━━━━━━━━━━━\nTap to toggle global modules:",
            use_premium=use_premium,
            reply_markup=settings_kb(
                auto_approve=bool(settings.get("auto_approve_global", True)),
                welcome_on=bool(settings.get("welcome_global", True)),
                premium_emoji=bool(settings.get("premium_emojis", True)),
                admin_join_alerts=bool(settings.get("admin_join_alerts", True)),
            ),
        )
    elif section == "info":
        admins_txt = "\n".join(f"• <code>{aid}</code>" for aid in sorted(config.admin_ids))
        await send_rich_html(
            bot,
            chat_id,
            f"{{{{em:shield}}}} <b>AUTHORIZED ADMINISTRATORS</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"{admins_txt}\n\n"
            f"• Authorization: <b>Strict Numeric ID Only</b> (no username auth)\n"
            f"• Unauthorized Add Guard: <b>Auto Leave + Alert ON ✅</b>\n"
            f"• DB Schema: <code>{config.db_schema or 'public'}</code>",
            use_premium=use_premium,
            reply_markup=back_admin_kb(),
        )


@router.callback_query(F.data.startswith("set:toggle:"))
async def cb_toggle_setting(query: CallbackQuery, bot: Bot, db: Database, config: Config) -> None:
    if not query.from_user or not is_admin(query.from_user.id, config):
        await deny_unauthorized(query)
        return
    await query.answer("Updated!")
    key = (query.data or "").split(":", 2)[2]
    if key not in {"auto_approve_global", "welcome_global", "premium_emojis", "admin_join_alerts"}:
        return
    updated = await db.toggle_setting(key)
    await send_rich_html(
        bot,
        query.message.chat.id,
        "{{em:check}} Settings updated!",
        use_premium=bool(updated.get("premium_emojis", True)),
        reply_markup=settings_kb(
            auto_approve=bool(updated.get("auto_approve_global", True)),
            welcome_on=bool(updated.get("welcome_global", True)),
            premium_emoji=bool(updated.get("premium_emojis", True)),
            admin_join_alerts=bool(updated.get("admin_join_alerts", True)),
        ),
    )
