from __future__ import annotations

import asyncio
import logging

from aiogram import Bot
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramRetryAfter,
)
from aiogram.types import ChatJoinRequest

from app.config import Config
from app.database import Database
from app.media import send_payload_to_chat

logger = logging.getLogger(__name__)


async def process_join_request(
    event: ChatJoinRequest,
    bot: Bot,
    db: Database,
    config: Config,
) -> None:
    """
    Production channel join-request pipeline:
    1. Verify channel is registered & active in PostgreSQL (and global auto_approve is ON).
    2. Atomically claim (channel_id, user_id) via advisory lock to prevent duplicates.
    3. Approve join request (handles flood limits & already-participant cleanly).
    4. Record user accurately (do NOT falsely mark dm_reachable=True on rejection).
    5. Sequentially deliver unlimited configured welcome messages with per-message buttons.
    """
    channel_id = event.chat.id
    user = event.from_user
    user_id = user.id
    user_chat_id = event.user_chat_id or user_id

    channel = await db.get_channel(channel_id)
    if not channel or not channel.get("is_active") or not channel.get("auto_approve"):
        logger.info("Ignoring join request for unregistered/disabled channel %s", channel_id)
        return

    settings = await db.get_settings()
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
        return

    await db.increment_channel_approved(channel_id)
    await db.update_join_event(event_id, approval_status="approved", error_message=approval_err)
    logger.info("Approved join request: channel=%s user=%s", channel_id, user_id)

    # 2. Check if welcome sequence should run
    if not settings.get("welcome_global", True) or not channel.get("welcome_enabled", True):
        await db.upsert_user(
            user_id=user_id,
            username=user.username or "",
            first_name=user.first_name or "User",
            last_name=user.last_name or "",
            source=f"channel:{channel_id}",
            dm_reachable=False,
        )
        await db.update_join_event(event_id, welcome_status="disabled")
        return

    welcomes = await db.get_welcome_messages(active=True)
    if not welcomes:
        await db.upsert_user(
            user_id=user_id,
            username=user.username or "",
            first_name=user.first_name or "User",
            last_name=user.last_name or "",
            source=f"channel:{channel_id}",
            dm_reachable=False,
        )
        await db.update_join_event(event_id, welcome_status="no_sequence")
        return

    use_premium = bool(settings.get("premium_emojis", True))
    delay_s = max(0.15, float(settings.get("welcome_delay_sec", 0.35)))

    sent_count = 0
    dm_status = "delivered"
    dm_err = ""

    for idx, item in enumerate(welcomes):
        status, err = await send_payload_to_chat(
            bot,
            user_chat_id,
            item,
            use_premium_emoji=use_premium,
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

    # Record honest reachability (never falsely mark DM delivered!)
    await db.upsert_user(
        user_id=user_id,
        username=user.username or "",
        first_name=user.first_name or "User",
        last_name=user.last_name or "",
        source=f"channel:{channel_id}",
        dm_reachable=(dm_status == "delivered" or sent_count > 0),
    )
    if dm_status == "dm_unavailable" and sent_count == 0:
        await db.mark_user_blocked(user_id, False)
        await db.pool.execute(
            "UPDATE users SET dm_reachable = FALSE, updated_at = NOW() WHERE user_id = $1",
            user_id,
        )

    await db.update_join_event(
        event_id,
        welcome_status=dm_status,
        welcome_sent_count=sent_count,
        error_message=dm_err or approval_err,
    )
