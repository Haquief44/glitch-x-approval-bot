from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter

from app.config import Config
from app.database import Database
from app.emojis import render_rich
from app.media import send_payload_to_chat
from app.variables import build_user_vars

logger = logging.getLogger(__name__)


async def _edit_progress_safe(
    bot: Bot,
    chat_id: int,
    message_id: int,
    text: str,
    *,
    use_premium: bool,
) -> None:
    try:
        await bot.edit_message_text(
            chat_id=chat_id,
            message_id=message_id,
            text=render_rich(text, use_premium=use_premium),
            parse_mode="HTML",
            disable_web_page_preview=True,
        )
    except TelegramRetryAfter as exc:
        await asyncio.sleep(float(exc.retry_after) + 0.5)
    except TelegramBadRequest:
        pass
    except Exception:
        pass


async def run_broadcast(
    *,
    bot: Bot,
    db: Database,
    config: Config,
    broadcast_id: int,
    admin_chat_id: int,
    progress_message_id: int,
) -> dict[str, Any]:
    """Execute async bulk broadcast (single item or multi-media/file/text sequence) with live progress & logs."""
    bc = await db.get_broadcast(broadcast_id)
    if not bc or bc.get("status") != "draft":
        return {"ok": False, "error": "Broadcast draft not found or already executed"}

    items = await db.get_broadcast_items(broadcast_id)
    if not items:
        return {"ok": False, "error": "Broadcast contains no items"}

    settings = await db.get_settings()
    use_premium = bool(settings.get("premium_emojis", True))
    recipients = await db.get_broadcast_recipients_full()
    total = len(recipients)

    await db.mark_broadcast_running(broadcast_id, total)

    if total == 0:
        await db.finalize_broadcast(
            broadcast_id, status="completed", total=0, sent=0, blocked=0, failed=0
        )
        await _edit_progress_safe(
            bot,
            admin_chat_id,
            progress_message_id,
            "{{em:warn}} <b>Broadcast Complete — 0 Eligible Users</b>\n"
            "Opted-in reachable users ഇല്ല.",
            use_premium=use_premium,
        )
        return {"ok": True, "total": 0, "sent": 0, "blocked": 0, "failed": 0}

    sent = 0
    blocked = 0
    failed = 0
    log_buffer: list[tuple[int, int, str, str]] = []
    last_edit = time.monotonic()
    started = time.monotonic()

    for idx, rec in enumerate(recipients, start=1):
        uid = int(rec["user_id"])
        user_vars = build_user_vars(
            user_id=uid,
            first_name=rec.get("first_name") or "Member",
            last_name=rec.get("last_name") or "",
            username=rec.get("username") or "",
            channel_title="GLITCH X SHOT",
            status_label="VERIFIED MEMBER",
        )
        user_status = "sent"
        last_err = ""
        for item_idx, item in enumerate(items):
            status, err = await send_payload_to_chat(
                bot,
                uid,
                item,
                use_premium_emoji=use_premium,
                variables=user_vars,
                mention_user_id=uid,
            )
            if status == "sent":
                if item_idx + 1 < len(items):
                    await asyncio.sleep(0.15)
            else:
                user_status = status
                last_err = err or ""
                break

        if user_status == "sent":
            sent += 1
            log_buffer.append((broadcast_id, uid, "sent", ""))
        elif user_status == "blocked":
            blocked += 1
            await db.mark_user_blocked(uid, True)
            log_buffer.append((broadcast_id, uid, "blocked", last_err[:300]))
        else:
            failed += 1
            log_buffer.append((broadcast_id, uid, "failed", last_err[:300]))

        if len(log_buffer) >= 50:
            await db.log_delivery_batch(log_buffer)
            log_buffer.clear()

        now = time.monotonic()
        if idx % 25 == 0 or (now - last_edit) >= 2.5:
            last_edit = now
            pct = int((idx / total) * 100)
            await _edit_progress_safe(
                bot,
                admin_chat_id,
                progress_message_id,
                f"{{{{em:announce}}}} <b>BROADCAST RUNNING... ({pct}%)</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"Items/User: <b>{len(items)}</b>  |  Progress: <b>{idx}/{total}</b>\n"
                f"{{{{em:check}}}} Sent: <b>{sent}</b>  |  {{{{em:ban}}}} Blocked: <b>{blocked}</b>  |  {{{{em:warn}}}} Failed: <b>{failed}</b>",
                use_premium=use_premium,
            )

        await asyncio.sleep(config.broadcast_delay_sec)

    if log_buffer:
        await db.log_delivery_batch(log_buffer)
        log_buffer.clear()

    elapsed = round(time.monotonic() - started, 1)
    await db.finalize_broadcast(
        broadcast_id,
        status="completed",
        total=total,
        sent=sent,
        blocked=blocked,
        failed=failed,
    )

    report = (
        f"{{{{em:trophy}}}} <b>BROADCAST COMPLETED — <code>{bc['code']}</code></b>\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"📦 Items per User: <b>{len(items)}</b>\n"
        f"👥 Total Recipients: <b>{total}</b>\n"
        f"{{{{em:green_ok}}}} Delivered: <b>{sent}</b>\n"
        f"{{{{em:ban}}}} Blocked / Unavailable: <b>{blocked}</b>\n"
        f"{{{{em:warn}}}} Failed: <b>{failed}</b>\n"
        f"{{{{em:clock}}}} Duration: <b>{elapsed}s</b>"
    )
    await _edit_progress_safe(
        bot,
        admin_chat_id,
        progress_message_id,
        report,
        use_premium=use_premium,
    )
    return {
        "ok": True,
        "code": bc["code"],
        "items": len(items),
        "total": total,
        "sent": sent,
        "blocked": blocked,
        "failed": failed,
        "elapsed": elapsed,
    }
