from __future__ import annotations

import asyncio
import logging

from aiogram import Bot
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramRetryAfter,
)
from aiogram.types import ChatJoinRequest, InlineKeyboardButton, InlineKeyboardMarkup

from app.config import Config
from app.database import Database
from app.emojis import esc
from app.media import send_payload_to_chat
from app.services import send_rich_html
from app.variables import build_user_vars, format_ist_now

logger = logging.getLogger(__name__)


async def _notify_admins_join(
    bot: Bot,
    config: Config,
    *,
    use_premium: bool,
    template: str,
    reply_markup: InlineKeyboardMarkup | None = None,
) -> None:
    for adm_id in config.admin_ids:
        try:
            await send_rich_html(
                bot,
                adm_id,
                template,
                use_premium=use_premium,
                reply_markup=reply_markup,
            )
        except Exception as exc:
            logger.warning("Failed sending admin join alert to %s: %s", adm_id, exc)


async def process_join_request(
    event: ChatJoinRequest,
    bot: Bot,
    db: Database,
    config: Config,
) -> None:
    """
    Production channel join-request pipeline:
    1. Verify channel is registered & active in PostgreSQL (and global auto_approve is ON).
       If unregistered, alert BOTH admins immediately with a 1-tap Register button.
    2. Atomically claim (channel_id, user_id) via advisory lock to prevent duplicates.
    3. Approve join request (handles flood limits & already-participant cleanly).
    4. Sequentially deliver unlimited personalized welcome messages ({full_name}, {username}, {user_id}, etc.).
    5. Notify BOTH admins with full user details, channel, member #, timestamp & DM delivery status.
    """
    channel_id = event.chat.id
    channel_title = event.chat.title or str(channel_id)
    user = event.from_user
    user_id = user.id
    user_chat_id = event.user_chat_id or user_id
    full_name = " ".join(filter(None, [user.first_name or "", user.last_name or ""])).strip() or "Member"
    handle_txt = f"@{esc(user.username)}" if user.username else "No username"
    _, _, ist_ts = format_ist_now()

    settings = await db.get_settings()
    use_premium = bool(settings.get("premium_emojis", True))
    send_alerts = bool(settings.get("admin_join_alerts", True))

    channel = await db.get_channel(channel_id)
    if not channel or not channel.get("is_active") or not channel.get("auto_approve"):
        logger.warning("Join request from unregistered/disabled channel %s (%s)", channel_title, channel_id)
        if send_alerts and (not channel or not channel.get("is_active")):
            kb = InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text=f"✅ Register {channel_title[:24]}",
                            callback_data=f"ch:reg:{channel_id}",
                        )
                    ]
                ]
            )
            await _notify_admins_join(
                bot,
                config,
                use_premium=use_premium,
                template=(
                    f"{{{{em:warn}}}} <b>JOIN REQUEST — UNREGISTERED CHANNEL</b>\n"
                    f"━━━━━━━━━━━━━━━━━━━━━\n"
                    f"• <b>Channel:</b> {esc(channel_title)} (<code>{channel_id}</code>)\n"
                    f"• <b>User:</b> <a href=\"tg://user?id={user_id}\">{esc(full_name)}</a> ({handle_txt})\n"
                    f"• <b>User ID:</b> <code>{user_id}</code>\n"
                    f"• <b>Time:</b> {esc(ist_ts)}\n\n"
                    f"Auto-approval start ചെയ്യാൻ താഴെയുള്ള ബട്ടൺ അമർത്തുക."
                ),
                reply_markup=kb,
            )
        return

    if not settings.get("auto_approve_global", True):
        logger.info("Global auto_approve is OFF — skipping join request %s in %s", user_id, channel_id)
        return

    event_id = await db.claim_join_event(
        channel_id=channel_id,
        user_id=user_id,
        user_chat_id=user_chat_id,
        dedupe_seconds=config.approval_dedupe_seconds,
    )
    if event_id is None:
        logger.info("Duplicate join request ignored (channel=%s, user=%s)", channel_id, user_id)
        return

    # 1. Approve join request with flood-limit handling
    approved = False
    approval_err = ""
    for attempt in range(3):
        try:
            await bot.approve_chat_join_request(chat_id=channel_id, user_id=user_id)
            approved = True
            break
        except TelegramRetryAfter as exc:
            wait_s = max(1.0, float(exc.retry_after) + 0.5)
            logger.warning("Flood limit approving %s in %s — sleep %.1fs", user_id, channel_id, wait_s)
            await asyncio.sleep(wait_s)
        except TelegramBadRequest as exc:
            txt = str(exc).lower()
            if "user_already_participant" in txt or "hide_requester_missing" in txt:
                approved = True
                approval_err = str(exc)
                break
            approval_err = str(exc)
            logger.warning("Join approve rejected (channel=%s, user=%s): %s", channel_id, user_id, exc)
            break
        except TelegramForbiddenError as exc:
            approval_err = str(exc)
            logger.error("Bot lacks permission to approve in %s: %s", channel_id, exc)
            break
        except Exception as exc:
            approval_err = str(exc)
            if attempt + 1 >= 3:
                logger.exception("Unexpected error approving %s in %s", user_id, channel_id)
                break
            await asyncio.sleep(0.8)

    if not approved:
        await db.update_join_event(
            event_id,
            approval_status="failed",
            welcome_status="skipped",
            error_message=approval_err,
        )
        if send_alerts:
            await _notify_admins_join(
                bot,
                config,
                use_premium=use_premium,
                template=(
                    f"{{{{em:ban}}}} <b>JOIN APPROVAL FAILED</b>\n"
                    f"━━━━━━━━━━━━━━━━━━━━━\n"
                    f"• <b>Channel:</b> {esc(channel_title)} (<code>{channel_id}</code>)\n"
                    f"• <b>User:</b> <a href=\"tg://user?id={user_id}\">{esc(full_name)}</a> ({handle_txt})\n"
                    f"• <b>User ID:</b> <code>{user_id}</code>\n"
                    f"• <b>Reason:</b> <code>{esc(approval_err[:220])}</code>\n"
                    f"• <b>Time:</b> {esc(ist_ts)}"
                ),
            )
        return

    member_no = await db.increment_channel_approved(channel_id)
    await db.update_join_event(event_id, approval_status="approved", error_message=approval_err)
    logger.info("Approved join request: channel=%s user=%s (#%s)", channel_id, user_id, member_no)

    # 2. Deliver personalized welcome sequence (with dynamic user variables!)
    welcomes = (
        await db.get_welcome_messages(active=True)
        if settings.get("welcome_global", True) and channel.get("welcome_enabled", True)
        else []
    )

    user_vars = build_user_vars(
        user_id=user_id,
        first_name=user.first_name or "Member",
        last_name=user.last_name or "",
        username=user.username or "",
        channel_title=channel.get("title") or channel_title,
        member_no=member_no,
        status_label="VERIFIED MEMBER",
    )

    sent_count = 0
    dm_status = "no_sequence"
    dm_err = ""

    if not settings.get("welcome_global", True) or not channel.get("welcome_enabled", True):
        dm_status = "disabled"
    elif welcomes:
        delay_s = max(0.15, float(settings.get("welcome_delay_sec", 0.35)))
        dm_status = "delivered"
        for idx, item in enumerate(welcomes):
            status, err = await send_payload_to_chat(
                bot,
                user_chat_id,
                item,
                use_premium_emoji=use_premium,
                variables=user_vars,
                mention_user_id=user_id,
            )
            if status == "sent":
                sent_count += 1
                if idx + 1 < len(welcomes):
                    await asyncio.sleep(delay_s)
            elif status == "blocked":
                dm_status = "dm_unavailable"
                dm_err = err or "User has not started bot or blocked DMs"
                logger.info("Welcome DM unavailable for user %s: %s", user_id, dm_err)
                break
            else:
                dm_status = "partial_failed" if sent_count > 0 else "failed"
                dm_err = err or "Unknown delivery error"
                logger.warning("Welcome msg #%s failed for user %s: %s", item.get("position"), user_id, dm_err)
                break

    await db.upsert_user(
        user_id=user_id,
        username=user.username or "",
        first_name=user.first_name or "User",
        last_name=user.last_name or "",
        source=f"channel:{channel_id}",
        dm_reachable=(dm_status == "delivered" or sent_count > 0),
    )
    if dm_status in {"dm_unavailable", "no_sequence", "disabled"} and sent_count == 0:
        await db.mark_user_blocked(user_id, False)
        await db.mark_user_dm_unreachable(user_id)

    await db.update_join_event(
        event_id,
        welcome_status=dm_status,
        welcome_sent_count=sent_count,
        error_message=dm_err or approval_err,
    )

    # 3. Real-time Admin Notification with full user details
    if send_alerts:
        if dm_status == "delivered":
            welcome_label = f"DELIVERED ({sent_count}/{len(welcomes)}) ✅"
        elif dm_status == "dm_unavailable":
            welcome_label = "DM UNAVAILABLE (not started / blocked)"
        elif dm_status == "no_sequence":
            welcome_label = "NOT SET (use /setwelcome)"
        elif dm_status == "disabled":
            welcome_label = "DISABLED"
        else:
            welcome_label = f"{dm_status.upper()} ({sent_count}/{len(welcomes)})"

        await _notify_admins_join(
            bot,
            config,
            use_premium=use_premium,
            template=(
                f"{{{{em:green_ok}}}} <b>NEW MEMBER APPROVED (#{member_no})</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"• <b>Name:</b> <a href=\"tg://user?id={user_id}\">{esc(full_name)}</a>\n"
                f"• <b>Username:</b> {handle_txt}\n"
                f"• <b>User ID:</b> <code>{user_id}</code>\n"
                f"• <b>Channel:</b> {esc(channel.get('title') or channel_title)}\n"
                f"• <b>Welcome DM:</b> <b>{esc(welcome_label)}</b>\n"
                f"• <b>Time:</b> {esc(ist_ts)}"
            ),
        )
