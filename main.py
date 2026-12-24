from __future__ import annotations

import asyncio
import hmac
import logging
import signal
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.types import BotCommand, Update
from aiohttp import web

from app.config import load_config
from app.database import Database
from app.handlers import register_all_routers

ALLOWED_UPDATES = ["message", "callback_query", "chat_join_request", "my_chat_member"]


def setup_logging(level_name: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level_name, logging.INFO),
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        stream=sys.stdout,
    )


async def start_http_server(
    port: int,
    db: Database,
    bot: Bot,
    dp: Dispatcher,
    *,
    webhook_secret: str = "",
    ready_event: asyncio.Event | None = None,
) -> web.AppRunner:
    """Serve /health and (when WEBHOOK_SECRET is set) auto-waking POST /webhook/{secret}."""
    logger = logging.getLogger("http")
    app = web.Application(client_max_size=10 * 1024 * 1024)
    bg_tasks: set[asyncio.Task] = set()

    async def health(_req: web.Request) -> web.Response:
        try:
            await db.pool.fetchval("SELECT 1")
            return web.json_response(
                {
                    "ok": True,
                    "service": "glitch-x-approval-bot",
                    "mode": "webhook" if webhook_secret else "polling",
                }
            )
        except Exception:
            return web.json_response({"ok": False, "error": "db_unavailable"}, status=503)

    app.router.add_get("/health", health)
    app.router.add_get("/", health)

    if webhook_secret:
        async def handle_webhook(req: web.Request) -> web.Response:
            got = req.match_info.get("secret", "")
            if not hmac.compare_digest(got, webhook_secret):
                return web.Response(status=403, text="forbidden")
            if ready_event is not None and not ready_event.is_set():
                try:
                    await asyncio.wait_for(ready_event.wait(), timeout=15.0)
                except asyncio.TimeoutError:
                    return web.Response(status=503, text="starting")
            try:
                data = await req.json()
                update = Update.model_validate(data, context={"bot": bot})
            except Exception as exc:
                logger.warning("Invalid webhook payload: %s", exc)
                return web.json_response({"ok": False, "error": "bad_payload"}, status=400)

            async def _run_update() -> None:
                try:
                    await dp.feed_update(bot, update)
                except Exception:
                    logger.exception("Error processing update %s", update.update_id)

            task = asyncio.create_task(_run_update())
            bg_tasks.add(task)
            task.add_done_callback(bg_tasks.discard)
            return web.json_response({"ok": True})

        app.router.add_post("/webhook/{secret}", handle_webhook)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    logger.info(
        "HTTP server listening on port %d (webhook=%s)",
        port,
        "enabled" if webhook_secret else "disabled",
    )
    return runner


async def main() -> None:
    config = load_config(require_token=True, require_db=True)
    setup_logging(config.log_level)
    logger = logging.getLogger("main")

    use_webhook = bool(
        config.health_port
        and config.webhook_secret
        and config.public_base_url.startswith("https://")
    )

    db = Database(config.database_url, schema=config.db_schema)
    await db.connect()

    bot = Bot(
        token=config.bot_token,
        default=DefaultBotProperties(parse_mode=None),
    )
    dp = Dispatcher()
    dp["db"] = db
    dp["config"] = config
    register_all_routers(dp)

    ready_event = asyncio.Event()
    http_runner = None
    if config.health_port:
        http_runner = await start_http_server(
            config.health_port,
            db,
            bot,
            dp,
            webhook_secret=config.webhook_secret if use_webhook else "",
            ready_event=ready_event,
        )

    try:
        me = await bot.get_me()
        logger.info(
            "Glitch X Approval Bot online: @%s (ID %s) mode=%s",
            me.username,
            me.id,
            "webhook" if use_webhook else "polling",
        )
        await bot.set_my_commands(
            [
                BotCommand(command="start", description="Start bot & enable updates"),
                BotCommand(command="stop", description="Unsubscribe from broadcasts"),
                BotCommand(command="admin", description="Open Admin Panel"),
                BotCommand(command="addchannel", description="Register channel for auto-approve"),
                BotCommand(command="channels", description="Manage registered channels"),
                BotCommand(command="setwelcome", description="Build unlimited welcome sequence"),
                BotCommand(command="done", description="Activate welcome sequence"),
                BotCommand(command="previewwelcome", description="Preview welcome messages"),
                BotCommand(command="broadcast", description="Send bulk broadcast"),
            ]
        )
        if config.auto_register_channel_id:
            try:
                ch = await bot.get_chat(config.auto_register_channel_id)
                bm = await bot.get_chat_member(ch.id, me.id)
                if bm.status in {"administrator", "creator"} and (
                    bm.status == "creator" or getattr(bm, "can_invite_users", False)
                ):
                    await db.register_channel(
                        channel_id=ch.id,
                        title=ch.title or config.auto_register_channel_title,
                        username=ch.username or "",
                        invite_link=config.default_channel_link or "",
                        added_by=min(config.admin_ids),
                    )
                    logger.info(
                        "Primary channel ensured registered: %s (%s)",
                        ch.title,
                        ch.id,
                    )
                else:
                    logger.warning(
                        "Primary channel %s not auto-registered (bot status=%s)",
                        ch.id,
                        bm.status,
                    )
            except Exception as exc:
                logger.warning("Primary channel auto-register check failed: %s", exc)

        ready_event.set()

        if use_webhook:
            hook_url = f"{config.public_base_url}/webhook/{config.webhook_secret}"
            await bot.set_webhook(
                url=hook_url,
                allowed_updates=ALLOWED_UPDATES,
                drop_pending_updates=False,
            )
            logger.info("Telegram Webhook active: %s/webhook/[REDACTED]", config.public_base_url)

            stop_event = asyncio.Event()
            loop = asyncio.get_running_loop()
            for sig in (signal.SIGINT, signal.SIGTERM):
                try:
                    loop.add_signal_handler(sig, stop_event.set)
                except NotImplementedError:
                    pass
            await stop_event.wait()
        else:
            await bot.delete_webhook(drop_pending_updates=False)
            await dp.start_polling(bot, allowed_updates=ALLOWED_UPDATES)
    finally:
        if http_runner:
            await http_runner.cleanup()
        await bot.session.close()
        await db.close()
        logger.info("Shutdown complete.")


if __name__ == "__main__":
    asyncio.run(main())
