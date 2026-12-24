from __future__ import annotations

import os
import re
from dataclasses import dataclass

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

_SAFE_SCHEMA_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,62}$")


def parse_admin_ids(raw: str) -> frozenset[int]:
    ids: set[int] = set()
    for part in (raw or "").split(","):
        s = part.strip()
        if not s:
            continue
        if not s.isdigit():
            raise ValueError(f"Invalid numeric admin ID in ADMIN_IDS: {s!r}")
        val = int(s)
        if val <= 0:
            raise ValueError(f"Admin ID must be positive: {val}")
        ids.add(val)
    if not ids:
        raise ValueError("ADMIN_IDS must contain at least one numeric Telegram user ID")
    return frozenset(ids)


@dataclass(frozen=True, slots=True)
class Config:
    bot_token: str
    admin_ids: frozenset[int]
    database_url: str
    db_schema: str
    default_channel_link: str
    log_level: str
    broadcast_delay_sec: float
    approval_dedupe_seconds: int
    health_port: int | None
    webhook_secret: str
    public_base_url: str
    auto_register_channel_id: int | None
    auto_register_channel_title: str


def load_config(*, require_token: bool = True, require_db: bool = True) -> Config:
    bot_token = os.getenv("BOT_TOKEN", "").strip()
    if require_token and not bot_token:
        raise RuntimeError("BOT_TOKEN environment variable is required")

    raw_admins = os.getenv("ADMIN_IDS", "8321201239,9046596502").strip()
    admin_ids = parse_admin_ids(raw_admins)

    database_url = os.getenv("DATABASE_URL", "").strip()
    if require_db and not database_url:
        raise RuntimeError("DATABASE_URL environment variable is required")

    db_schema = os.getenv("DB_SCHEMA", "").strip()
    if db_schema and not _SAFE_SCHEMA_RE.match(db_schema):
        raise ValueError(f"Unsafe DB_SCHEMA identifier: {db_schema!r}")

    default_channel_link = os.getenv(
        "DEFAULT_CHANNEL_LINK", "https://t.me/+aJnsst1rTM03NDc1"
    ).strip()

    log_level = os.getenv("LOG_LEVEL", "INFO").strip().upper() or "INFO"

    try:
        broadcast_delay_sec = max(0.01, float(os.getenv("BROADCAST_DELAY_SEC", "0.04")))
    except ValueError:
        broadcast_delay_sec = 0.04

    try:
        approval_dedupe_seconds = max(5, int(os.getenv("APPROVAL_DEDUPE_SECONDS", "120")))
    except ValueError:
        approval_dedupe_seconds = 120

    port_raw = os.getenv("PORT", "").strip()
    health_port = int(port_raw) if port_raw.isdigit() and int(port_raw) > 0 else None

    webhook_secret = os.getenv("WEBHOOK_SECRET", "").strip()
    public_base_url = (
        os.getenv("PUBLIC_BASE_URL", "").strip()
        or os.getenv("RENDER_EXTERNAL_URL", "").strip()
    ).rstrip("/")

    raw_auto_ch = os.getenv("AUTO_REGISTER_CHANNEL_ID", "").strip()
    auto_register_channel_id = int(raw_auto_ch) if raw_auto_ch.lstrip("-").isdigit() else None
    auto_register_channel_title = os.getenv("AUTO_REGISTER_CHANNEL_TITLE", "GLITCH X SHOT").strip()

    return Config(
        bot_token=bot_token,
        admin_ids=admin_ids,
        database_url=database_url,
        db_schema=db_schema,
        default_channel_link=default_channel_link,
        log_level=log_level,
        broadcast_delay_sec=broadcast_delay_sec,
        approval_dedupe_seconds=approval_dedupe_seconds,
        health_port=health_port,
        webhook_secret=webhook_secret,
        public_base_url=public_base_url,
        auto_register_channel_id=auto_register_channel_id,
        auto_register_channel_title=auto_register_channel_title,
    )
