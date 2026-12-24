from __future__ import annotations

import asyncio

from aiogram import Bot, Router
from aiogram.types import ChatJoinRequest

from app.config import Config
from app.database import Database
from app.services.approvals import process_join_request

router = Router(name="join_request")


@router.chat_join_request()
async def on_join_request(
    event: ChatJoinRequest,
    bot: Bot,
    db: Database,
    config: Config,
) -> None:
    """Process channel join requests concurrently without blocking the polling loop."""
    asyncio.create_task(process_join_request(event, bot, db, config))
