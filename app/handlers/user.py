from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message

from app.config import Config
from app.database import Database
from app.emojis import esc
from app.security import is_admin
from app.services import send_rich_html

router = Router(name="user")


@router.message(CommandStart(), F.chat.type == "private")
async def cmd_start(message: Message, bot: Bot, db: Database, config: Config) -> None:
    user = message.from_user
    if not user:
        return
    await db.upsert_user(
        user_id=user.id,
        username=user.username or "",
        first_name=user.first_name or "User",
        last_name=user.last_name or "",
        source="start",
        opt_in=True,
        dm_reachable=True,
    )
    settings = await db.get_settings()
    use_premium = bool(settings.get("premium_emojis", True))

    kb_rows: list[list[InlineKeyboardButton]] = []
    if config.default_channel_link:
        kb_rows.append(
            [InlineKeyboardButton(text="📢 Join Official Channel", url=config.default_channel_link)]
        )
    if is_admin(user.id, config):
        kb_rows.append([InlineKeyboardButton(text="🛠️ Open Admin Panel", callback_data="adm:home")])

    await send_rich_html(
        bot,
        message.chat.id,
        f"{{{{em:crown}}}} <b>GLITCH X APPROVAL BOT</b> {{{{em:spark}}}}\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"ഹലോ <b>{esc(user.first_name)}</b>!\n\n"
        f"{{{{em:check}}}} നിങ്ങളുടെ bot notification &amp; welcome updates ഇപ്പോൾ <b>ACTIVE</b> ആണ്.\n"
        f"{{{{em:arrow}}}} ഞങ്ങളുടെ official channel join request instant ആയി approve ആകും, private welcome messages ഇവിടെ തന്നെ ലഭിക്കും.\n\n"
        f"{{{{em:bell}}}} Updates നിർത്താൻ: <code>/stop</code>\n"
        f"{{{{em:rocket}}}} വീണ്ടും activate ചെയ്യാൻ: <code>/start</code>",
        use_premium=use_premium,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_rows) if kb_rows else None,
    )


@router.message(Command("stop"), F.chat.type == "private")
async def cmd_stop(message: Message, bot: Bot, db: Database) -> None:
    user = message.from_user
    if not user:
        return
    await db.upsert_user(
        user_id=user.id,
        username=user.username or "",
        first_name=user.first_name or "User",
        last_name=user.last_name or "",
        source="stop",
    )
    await db.set_user_opt_out(user.id, True)
    settings = await db.get_settings()
    await send_rich_html(
        bot,
        message.chat.id,
        "{{em:stop}} <b>Broadcast Unsubscribed</b>\n"
        "നിങ്ങൾക്ക് ഇനി broadcast messages അയക്കില്ല.\n"
        "വീണ്ടും join ചെയ്യാൻ എപ്പോൾ വേണമെങ്കിലും <code>/start</code> അയക്കാം.",
        use_premium=bool(settings.get("premium_emojis", True)),
    )


@router.message(Command("help"), F.chat.type == "private")
async def cmd_help(message: Message, bot: Bot, db: Database, config: Config) -> None:
    user = message.from_user
    settings = await db.get_settings()
    use_premium = bool(settings.get("premium_emojis", True))
    if user and is_admin(user.id, config):
        tpl = (
            "{{em:crown}} <b>GLITCH X APPROVAL BOT — ADMIN COMMANDS</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━\n"
            "• <code>/admin</code> — Full Admin Dashboard\n"
            "• <code>/addchannel &lt;-100...|@user&gt;</code> — Register channel\n"
            "• <code>/removechannel &lt;-100...&gt;</code> — Remove channel\n"
            "• <code>/channels</code> — List registered channels\n"
            "• <code>/channelinfo &lt;-100...&gt;</code> — Channel status &amp; stats\n"
            "• <code>/setwelcome</code> — Start unlimited welcome builder\n"
            "• <code>/button LABEL | URL</code> — Add button (use <code>||</code> for row)\n"
            "• <code>/done</code> — Save &amp; activate welcome sequence\n"
            "• <code>/previewwelcome</code> — Preview saved sequence\n"
            "• <code>/welcomeinfo</code> — Count &amp; details\n"
            "• <code>/clearwelcome</code> — Clear active sequence\n"
            "• <code>/broadcast</code> — Send/forward bulk broadcast\n"
            "• <code>/bcbutton LABEL | URL</code> — Add broadcast button\n"
            "• <code>/cancel</code> — Cancel current builder mode"
        )
    else:
        tpl = (
            "{{em:spark}} <b>GLITCH X APPROVAL BOT — HELP</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━\n"
            "• <code>/start</code> — Activate DM updates &amp; welcome delivery\n"
            "• <code>/stop</code> — Unsubscribe from broadcast messages"
        )
    await send_rich_html(bot, message.chat.id, tpl, use_premium=use_premium)
