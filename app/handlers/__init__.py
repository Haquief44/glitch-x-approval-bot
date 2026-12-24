from __future__ import annotations

from aiogram import Dispatcher

from app.handlers.admin import router as admin_router
from app.handlers.broadcast import router as broadcast_router
from app.handlers.channels import router as channels_router
from app.handlers.guard import router as guard_router
from app.handlers.join_request import router as join_request_router
from app.handlers.user import router as user_router
from app.handlers.welcome import router as welcome_router


def register_all_routers(dp: Dispatcher) -> None:
    dp.include_router(guard_router)
    dp.include_router(join_request_router)
    dp.include_router(admin_router)
    dp.include_router(channels_router)
    dp.include_router(welcome_router)
    dp.include_router(broadcast_router)
    dp.include_router(user_router)
