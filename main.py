from __future__ import annotations

import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.types import BotCommand
from aiohttp import web

from app.config import load_config
from app.database import Database
from app.handlers import register_all_routers


def setup_logging(level_name: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level_name, logging.INFO),
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        stream=sys.stdout,
    )


async def start_optional_health_server(port: int, db: Database) -> web.AppRunner:
    """Only runs if PORT env var is set (e.g. Render Free Web Service mode)."""
    app = web.Application()

    async def health(_req: web.Request) -> web.Response:
        try:
            await db.pool.fetchval("SELECT 1")
            return web.json_response({"ok": True, "service": "glitch-x-approval-bot"})
        except Exception:
            return web.json_response({"ok": False, "error": "db_unavailable"}, status=503)

    app.router.add_get("/health", health)
    app.router.add_get("/", health)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    logging.getLogger(__name__).info("Optional health server listening on port %d", port)
    return runner


async def main() -> None:
    config = load_config(require_token=True, require_db=True)
    setup_logging(config.log_level)
    logger = logging.getLogger("main")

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

    health_runner = None
    if config.health_port:
        health_runner = await start_optional_health_server(config.health_port, db)

    try:
        me = await bot.get_me()
        logger.info("Glitch X Approval Bot online: @%s (ID %s)", me.username, me.id)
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
        await bot.delete_webhook(drop_pending_updates=False)
        await dp.start_polling(
            bot,
            allowed_updates=["message", "callback_query", "chat_join_request", "my_chat_member"],
        )
    finally:
        if health_runner:
            await health_runner.cleanup()
        await bot.session.close()
        await db.close()
        logger.info("Shutdown complete.")


if __name__ == "__main__":
    asyncio.run(main())
