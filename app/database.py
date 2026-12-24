from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

import asyncpg

logger = logging.getLogger(__name__)


def _should_use_ssl(db_url: str) -> bool:
    low = db_url.lower()
    return any(
        hint in low
        for hint in (
            ".supabase.",
            ".render.com",
            ".neon.tech",
            ".proxy.rlwy.net",
            "sslmode=require",
        )
    )


class Database:
    def __init__(self, database_url: str, schema: str = "") -> None:
        self.database_url = database_url
        self.schema = schema
        self._pool: asyncpg.Pool | None = None

    async def connect(self) -> None:
        use_ssl = _should_use_ssl(self.database_url)
        # Strip sslmode query param if using Supabase pooler so explicit ssl='require' works safely
        dsn = self.database_url
        ssl_opt: Any = "require" if use_ssl else False
        if use_ssl and ".supabase." in dsn.lower():
            import ssl as _ssl
            ctx = _ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = _ssl.CERT_NONE
            ssl_opt = ctx

        async def _init_conn(conn: asyncpg.Connection) -> None:
            if self.schema:
                await conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{self.schema}"')
                await conn.execute(f'SET search_path TO "{self.schema}"')

        self._pool = await asyncpg.create_pool(
            dsn=dsn,
            ssl=ssl_opt,
            min_size=1,
            max_size=10,
            command_timeout=30,
            init=_init_conn if self.schema else None,
        )
        await self.init_schema()
        logger.info("PostgreSQL connected (schema=%s)", self.schema or "public")

    async def close(self) -> None:
        if self._pool:
            await self._pool.close()
            self._pool = None

    @property
    def pool(self) -> asyncpg.Pool:
        if not self._pool:
            raise RuntimeError("Database pool not initialized")
        return self._pool

    async def init_schema(self) -> None:
        async with self.pool.acquire() as conn:
            if self.schema:
                await conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{self.schema}"')
                await conn.execute(f'SET search_path TO "{self.schema}"')

            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id BIGINT PRIMARY KEY,
                    username TEXT NOT NULL DEFAULT '',
                    first_name TEXT NOT NULL DEFAULT 'User',
                    last_name TEXT NOT NULL DEFAULT '',
                    opted_out BOOLEAN NOT NULL DEFAULT FALSE,
                    is_blocked BOOLEAN NOT NULL DEFAULT FALSE,
                    dm_reachable BOOLEAN NOT NULL DEFAULT TRUE,
                    source TEXT NOT NULL DEFAULT 'start',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );

                CREATE TABLE IF NOT EXISTS channels (
                    channel_id BIGINT PRIMARY KEY,
                    title TEXT NOT NULL,
                    username TEXT NOT NULL DEFAULT '',
                    invite_link TEXT NOT NULL DEFAULT '',
                    added_by BIGINT NOT NULL,
                    auto_approve BOOLEAN NOT NULL DEFAULT TRUE,
                    welcome_enabled BOOLEAN NOT NULL DEFAULT TRUE,
                    is_active BOOLEAN NOT NULL DEFAULT TRUE,
                    approved_count INTEGER NOT NULL DEFAULT 0,
                    registered_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );

                CREATE TABLE IF NOT EXISTS welcome_messages (
                    id SERIAL PRIMARY KEY,
                    channel_id BIGINT NULL,
                    position INTEGER NOT NULL,
                    is_active BOOLEAN NOT NULL DEFAULT TRUE,
                    msg_type TEXT NOT NULL,
                    file_id TEXT NULL,
                    text_content TEXT NULL,
                    entities_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                    buttons_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                    src_chat_id BIGINT NULL,
                    src_message_id BIGINT NULL,
                    created_by BIGINT NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                CREATE INDEX IF NOT EXISTS idx_welcome_active_pos
                    ON welcome_messages (is_active, position);

                CREATE TABLE IF NOT EXISTS admin_states (
                    admin_id BIGINT PRIMARY KEY,
                    state TEXT NOT NULL,
                    data_json JSONB NOT NULL DEFAULT '{}'::jsonb,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );

                CREATE TABLE IF NOT EXISTS join_events (
                    id SERIAL PRIMARY KEY,
                    channel_id BIGINT NOT NULL,
                    user_id BIGINT NOT NULL,
                    user_chat_id BIGINT NULL,
                    approval_status TEXT NOT NULL DEFAULT 'pending',
                    welcome_status TEXT NOT NULL DEFAULT 'pending',
                    welcome_sent_count INTEGER NOT NULL DEFAULT 0,
                    error_message TEXT NOT NULL DEFAULT '',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    processed_at TIMESTAMPTZ NULL
                );
                CREATE INDEX IF NOT EXISTS idx_join_events_dedupe
                    ON join_events (channel_id, user_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS broadcasts (
                    id SERIAL PRIMARY KEY,
                    code TEXT UNIQUE NOT NULL,
                    created_by BIGINT NOT NULL,
                    msg_type TEXT NOT NULL,
                    file_id TEXT NULL,
                    text_content TEXT NULL,
                    entities_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                    buttons_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                    src_chat_id BIGINT NULL,
                    src_message_id BIGINT NULL,
                    total_recipients INTEGER NOT NULL DEFAULT 0,
                    sent_count INTEGER NOT NULL DEFAULT 0,
                    blocked_count INTEGER NOT NULL DEFAULT 0,
                    failed_count INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'draft',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    completed_at TIMESTAMPTZ NULL
                );

                CREATE TABLE IF NOT EXISTS delivery_logs (
                    id SERIAL PRIMARY KEY,
                    broadcast_id INTEGER NOT NULL REFERENCES broadcasts(id) ON DELETE CASCADE,
                    user_id BIGINT NOT NULL,
                    status TEXT NOT NULL,
                    error_message TEXT NOT NULL DEFAULT '',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                CREATE INDEX IF NOT EXISTS idx_delivery_logs_bc
                    ON delivery_logs (broadcast_id, status);

                CREATE TABLE IF NOT EXISTS security_events (
                    id SERIAL PRIMARY KEY,
                    event_type TEXT NOT NULL,
                    actor_id BIGINT NULL,
                    chat_id BIGINT NULL,
                    chat_title TEXT NOT NULL DEFAULT '',
                    details TEXT NOT NULL DEFAULT '',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );

                CREATE TABLE IF NOT EXISTS bot_settings (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    auto_approve_global BOOLEAN NOT NULL DEFAULT TRUE,
                    welcome_global BOOLEAN NOT NULL DEFAULT TRUE,
                    premium_emojis BOOLEAN NOT NULL DEFAULT TRUE,
                    welcome_delay_sec DOUBLE PRECISION NOT NULL DEFAULT 0.35,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );

                INSERT INTO bot_settings (id) VALUES (1) ON CONFLICT (id) DO NOTHING;
                """
            )

    # ---------- Settings ----------
    async def get_settings(self) -> dict[str, Any]:
        row = await self.pool.fetchrow("SELECT * FROM bot_settings WHERE id = 1")
        return dict(row) if row else {
            "auto_approve_global": True,
            "welcome_global": True,
            "premium_emojis": True,
            "welcome_delay_sec": 0.35,
        }

    async def toggle_setting(self, key: str) -> dict[str, Any]:
        if key not in {"auto_approve_global", "welcome_global", "premium_emojis"}:
            raise ValueError(f"Unsupported setting: {key}")
        row = await self.pool.fetchrow(
            f"""
            UPDATE bot_settings
            SET {key} = NOT {key}, updated_at = NOW()
            WHERE id = 1
            RETURNING *
            """
        )
        return dict(row)

    # ---------- Admin Persistent State ----------
    async def get_admin_state(self, admin_id: int) -> tuple[str, dict[str, Any]] | None:
        row = await self.pool.fetchrow(
            "SELECT state, data_json FROM admin_states WHERE admin_id = $1", admin_id
        )
        if not row:
            return None
        data = row["data_json"]
        if isinstance(data, str):
            data = json.loads(data)
        return row["state"], dict(data or {})

    async def set_admin_state(self, admin_id: int, state: str, data: dict[str, Any] | None = None) -> None:
        payload = json.dumps(data or {}, ensure_ascii=False)
        await self.pool.execute(
            """
            INSERT INTO admin_states (admin_id, state, data_json, updated_at)
            VALUES ($1, $2, $3::jsonb, NOW())
            ON CONFLICT (admin_id) DO UPDATE SET
                state = EXCLUDED.state,
                data_json = EXCLUDED.data_json,
                updated_at = NOW()
            """,
            admin_id,
            state,
            payload,
        )

    async def clear_admin_state(self, admin_id: int) -> None:
        await self.pool.execute("DELETE FROM admin_states WHERE admin_id = $1", admin_id)

    # ---------- Users ----------
    async def upsert_user(
        self,
        *,
        user_id: int,
        username: str = "",
        first_name: str = "User",
        last_name: str = "",
        source: str = "start",
        opt_in: bool | None = None,
        dm_reachable: bool | None = None,
    ) -> None:
        await self.pool.execute(
            """
            INSERT INTO users (user_id, username, first_name, last_name, source, opted_out, is_blocked, dm_reachable)
            VALUES ($1, $2, $3, $4, $5, FALSE, FALSE, COALESCE($7, TRUE))
            ON CONFLICT (user_id) DO UPDATE SET
                username = CASE WHEN EXCLUDED.username <> '' THEN EXCLUDED.username ELSE users.username END,
                first_name = CASE WHEN EXCLUDED.first_name <> '' THEN EXCLUDED.first_name ELSE users.first_name END,
                last_name = CASE WHEN EXCLUDED.last_name <> '' THEN EXCLUDED.last_name ELSE users.last_name END,
                opted_out = CASE WHEN $6::boolean IS TRUE THEN FALSE ELSE users.opted_out END,
                is_blocked = CASE WHEN $6::boolean IS TRUE THEN FALSE ELSE users.is_blocked END,
                dm_reachable = COALESCE($7::boolean, users.dm_reachable),
                updated_at = NOW()
            """,
            user_id,
            username or "",
            first_name or "User",
            last_name or "",
            source,
            opt_in,
            dm_reachable,
        )

    async def set_user_opt_out(self, user_id: int, opted_out: bool) -> None:
        await self.pool.execute(
            "UPDATE users SET opted_out = $2, updated_at = NOW() WHERE user_id = $1",
            user_id,
            opted_out,
        )

    async def mark_user_blocked(self, user_id: int, blocked: bool = True) -> None:
        await self.pool.execute(
            "UPDATE users SET is_blocked = $2, dm_reachable = NOT $2, updated_at = NOW() WHERE user_id = $1",
            user_id,
            blocked,
        )

    async def get_broadcast_recipients(self) -> list[int]:
        rows = await self.pool.fetch(
            """
            SELECT user_id FROM users
            WHERE opted_out = FALSE AND is_blocked = FALSE AND dm_reachable = TRUE
            ORDER BY created_at ASC
            """
        )
        return [int(r["user_id"]) for r in rows]

    async def count_eligible_recipients(self) -> int:
        val = await self.pool.fetchval(
            """
            SELECT COUNT(*)::int FROM users
            WHERE opted_out = FALSE AND is_blocked = FALSE AND dm_reachable = TRUE
            """
        )
        return int(val or 0)

    # ---------- Channels ----------
    async def register_channel(
        self,
        *,
        channel_id: int,
        title: str,
        username: str,
        invite_link: str,
        added_by: int,
    ) -> dict[str, Any]:
        row = await self.pool.fetchrow(
            """
            INSERT INTO channels (channel_id, title, username, invite_link, added_by, auto_approve, welcome_enabled, is_active)
            VALUES ($1, $2, $3, $4, $5, TRUE, TRUE, TRUE)
            ON CONFLICT (channel_id) DO UPDATE SET
                title = EXCLUDED.title,
                username = EXCLUDED.username,
                invite_link = CASE WHEN EXCLUDED.invite_link <> '' THEN EXCLUDED.invite_link ELSE channels.invite_link END,
                is_active = TRUE,
                updated_at = NOW()
            RETURNING *
            """,
            channel_id,
            title,
            username or "",
            invite_link or "",
            added_by,
        )
        return dict(row)

    async def remove_channel(self, channel_id: int) -> bool:
        res = await self.pool.execute("DELETE FROM channels WHERE channel_id = $1", channel_id)
        return res.endswith(" 1")

    async def get_channel(self, channel_id: int) -> dict[str, Any] | None:
        row = await self.pool.fetchrow("SELECT * FROM channels WHERE channel_id = $1", channel_id)
        return dict(row) if row else None

    async def list_channels(self) -> list[dict[str, Any]]:
        rows = await self.pool.fetch("SELECT * FROM channels ORDER BY registered_at DESC")
        return [dict(r) for r in rows]

    async def increment_channel_approved(self, channel_id: int) -> None:
        await self.pool.execute(
            "UPDATE channels SET approved_count = approved_count + 1, updated_at = NOW() WHERE channel_id = $1",
            channel_id,
        )

    # ---------- Join Events (Idempotent Dedupe) ----------
    async def claim_join_event(
        self,
        *,
        channel_id: int,
        user_id: int,
        user_chat_id: int | None,
        dedupe_seconds: int = 120,
    ) -> int | None:
        """
        Atomically check if (channel_id, user_id) was already claimed within dedupe_seconds.
        Returns new join_event.id or None if duplicate.
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                # Serialize concurrent requests for the same (channel, user) pair (signed int64 for Postgres)
                raw_key = ((channel_id & 0xFFFFFFFF) << 32) ^ (user_id & 0xFFFFFFFF)
                lock_key = raw_key - (1 << 64) if raw_key >= (1 << 63) else raw_key
                await conn.execute("SELECT pg_advisory_xact_lock($1::bigint)", lock_key)
                recent = await conn.fetchval(
                    """
                    SELECT id FROM join_events
                    WHERE channel_id = $1 AND user_id = $2
                      AND created_at >= NOW() - ($3::int * INTERVAL '1 second')
                      AND approval_status IN ('pending', 'approved')
                    LIMIT 1
                    """,
                    channel_id,
                    user_id,
                    dedupe_seconds,
                )
                if recent is not None:
                    return None
                new_id = await conn.fetchval(
                    """
                    INSERT INTO join_events (channel_id, user_id, user_chat_id, approval_status, welcome_status)
                    VALUES ($1, $2, $3, 'pending', 'pending')
                    RETURNING id
                    """,
                    channel_id,
                    user_id,
                    user_chat_id,
                )
                return int(new_id)

    async def update_join_event(
        self,
        event_id: int,
        *,
        approval_status: str | None = None,
        welcome_status: str | None = None,
        welcome_sent_count: int | None = None,
        error_message: str | None = None,
    ) -> None:
        await self.pool.execute(
            """
            UPDATE join_events SET
                approval_status = COALESCE($2, approval_status),
                welcome_status = COALESCE($3, welcome_status),
                welcome_sent_count = COALESCE($4, welcome_sent_count),
                error_message = COALESCE($5, error_message),
                processed_at = NOW()
            WHERE id = $1
            """,
            event_id,
            approval_status,
            welcome_status,
            welcome_sent_count,
            error_message,
        )

    # ---------- Unlimited Welcome Messages (Draft + Active in PostgreSQL) ----------
    async def start_welcome_draft(self, admin_id: int) -> None:
        await self.pool.execute("DELETE FROM welcome_messages WHERE is_active = FALSE")
        await self.set_admin_state(admin_id, "welcome_builder", {"started_at": datetime.now(timezone.utc).isoformat()})

    async def add_welcome_draft_item(self, payload: dict[str, Any], created_by: int) -> tuple[int, int]:
        pos = int(
            (await self.pool.fetchval("SELECT COALESCE(MAX(position), 0) + 1 FROM welcome_messages WHERE is_active = FALSE"))
            or 1
        )
        msg_id = await self.pool.fetchval(
            """
            INSERT INTO welcome_messages (
                channel_id, position, is_active, msg_type, file_id, text_content,
                entities_json, buttons_json, src_chat_id, src_message_id, created_by
            ) VALUES (
                NULL, $1, FALSE, $2, $3, $4,
                $5::jsonb, '[]'::jsonb, $6, $7, $8
            )
            RETURNING id
            """,
            pos,
            payload["msg_type"],
            payload.get("file_id"),
            payload.get("text_content"),
            json.dumps(payload.get("entities") or [], ensure_ascii=False),
            payload.get("src_chat_id"),
            payload.get("src_message_id"),
            created_by,
        )
        return int(msg_id), pos

    async def append_button_to_last_draft(self, row_buttons: list[dict[str, str]]) -> int | None:
        row = await self.pool.fetchrow(
            """
            SELECT id, position, buttons_json FROM welcome_messages
            WHERE is_active = FALSE
            ORDER BY position DESC LIMIT 1
            """
        )
        if not row:
            return None
        existing = row["buttons_json"]
        if isinstance(existing, str):
            existing = json.loads(existing)
        buttons = list(existing or [])
        buttons.append(row_buttons)
        await self.pool.execute(
            "UPDATE welcome_messages SET buttons_json = $2::jsonb WHERE id = $1",
            row["id"],
            json.dumps(buttons, ensure_ascii=False),
        )
        return int(row["position"])

    async def activate_welcome_draft(self, admin_id: int) -> int:
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                cnt = int(
                    (await conn.fetchval("SELECT COUNT(*)::int FROM welcome_messages WHERE is_active = FALSE"))
                    or 0
                )
                if cnt == 0:
                    return 0
                await conn.execute("DELETE FROM welcome_messages WHERE is_active = TRUE")
                await conn.execute("UPDATE welcome_messages SET is_active = TRUE WHERE is_active = FALSE")
                await conn.execute("DELETE FROM admin_states WHERE admin_id = $1", admin_id)
                return cnt

    async def clear_welcome_sequence(self, *, active_only: bool = True) -> int:
        if active_only:
            res = await self.pool.execute("DELETE FROM welcome_messages WHERE is_active = TRUE")
        else:
            res = await self.pool.execute("DELETE FROM welcome_messages")
        try:
            return int(res.split()[-1])
        except Exception:
            return 0

    async def get_welcome_messages(self, *, active: bool = True) -> list[dict[str, Any]]:
        rows = await self.pool.fetch(
            """
            SELECT * FROM welcome_messages
            WHERE is_active = $1
            ORDER BY position ASC, id ASC
            """,
            active,
        )
        out: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            for k in ("entities_json", "buttons_json"):
                if isinstance(d.get(k), str):
                    d[k] = json.loads(d[k])
            out.append(d)
        return out

    # ---------- Broadcasts ----------
    async def create_broadcast_draft(self, code: str, admin_id: int, payload: dict[str, Any]) -> int:
        bid = await self.pool.fetchval(
            """
            INSERT INTO broadcasts (
                code, created_by, msg_type, file_id, text_content,
                entities_json, buttons_json, src_chat_id, src_message_id, status
            ) VALUES (
                $1, $2, $3, $4, $5,
                $6::jsonb, $7::jsonb, $8, $9, 'draft'
            )
            RETURNING id
            """,
            code,
            admin_id,
            payload["msg_type"],
            payload.get("file_id"),
            payload.get("text_content"),
            json.dumps(payload.get("entities") or [], ensure_ascii=False),
            json.dumps(payload.get("buttons") or [], ensure_ascii=False),
            payload.get("src_chat_id"),
            payload.get("src_message_id"),
        )
        return int(bid)

    async def append_button_to_broadcast(self, broadcast_id: int, row_buttons: list[dict[str, str]]) -> bool:
        row = await self.pool.fetchrow(
            "SELECT buttons_json FROM broadcasts WHERE id = $1 AND status = 'draft'",
            broadcast_id,
        )
        if not row:
            return False
        existing = row["buttons_json"]
        if isinstance(existing, str):
            existing = json.loads(existing)
        buttons = list(existing or [])
        buttons.append(row_buttons)
        await self.pool.execute(
            "UPDATE broadcasts SET buttons_json = $2::jsonb WHERE id = $1",
            broadcast_id,
            json.dumps(buttons, ensure_ascii=False),
        )
        return True

    async def get_broadcast(self, broadcast_id: int) -> dict[str, Any] | None:
        row = await self.pool.fetchrow("SELECT * FROM broadcasts WHERE id = $1", broadcast_id)
        if not row:
            return None
        d = dict(row)
        for k in ("entities_json", "buttons_json"):
            if isinstance(d.get(k), str):
                d[k] = json.loads(d[k])
        return d

    async def finalize_broadcast(
        self,
        broadcast_id: int,
        *,
        status: str,
        total: int,
        sent: int,
        blocked: int,
        failed: int,
    ) -> None:
        await self.pool.execute(
            """
            UPDATE broadcasts SET
                status = $2,
                total_recipients = $3,
                sent_count = $4,
                blocked_count = $5,
                failed_count = $6,
                completed_at = NOW()
            WHERE id = $1
            """,
            broadcast_id,
            status,
            total,
            sent,
            blocked,
            failed,
        )

    async def log_delivery_batch(self, rows: list[tuple[int, int, str, str]]) -> None:
        if not rows:
            return
        await self.pool.executemany(
            """
            INSERT INTO delivery_logs (broadcast_id, user_id, status, error_message)
            VALUES ($1, $2, $3, $4)
            """,
            rows,
        )

    # ---------- Security Events ----------
    async def log_security_event(
        self,
        *,
        event_type: str,
        actor_id: int | None = None,
        chat_id: int | None = None,
        chat_title: str = "",
        details: str = "",
    ) -> None:
        await self.pool.execute(
            """
            INSERT INTO security_events (event_type, actor_id, chat_id, chat_title, details)
            VALUES ($1, $2, $3, $4, $5)
            """,
            event_type,
            actor_id,
            chat_id,
            chat_title or "",
            details or "",
        )

    # ---------- Live Statistics ----------
    async def get_stats(self) -> dict[str, int]:
        row = await self.pool.fetchrow(
            """
            SELECT
                (SELECT COUNT(*)::int FROM users) AS total_users,
                (SELECT COUNT(*)::int FROM users WHERE opted_out = FALSE AND is_blocked = FALSE AND dm_reachable = TRUE) AS eligible_users,
                (SELECT COUNT(*)::int FROM users WHERE opted_out = TRUE) AS opted_out_users,
                (SELECT COUNT(*)::int FROM users WHERE is_blocked = TRUE) AS blocked_users,
                (SELECT COUNT(*)::int FROM channels WHERE is_active = TRUE) AS total_channels,
                (SELECT COUNT(*)::int FROM join_events WHERE approval_status = 'approved') AS approved_joins,
                (SELECT COUNT(*)::int FROM join_events WHERE welcome_status = 'delivered') AS welcomes_delivered,
                (SELECT COUNT(*)::int FROM join_events WHERE welcome_status = 'dm_unavailable') AS welcomes_unreachable,
                (SELECT COUNT(*)::int FROM welcome_messages WHERE is_active = TRUE) AS welcome_count,
                (SELECT COUNT(*)::int FROM broadcasts WHERE status = 'completed') AS total_broadcasts,
                (SELECT COALESCE(SUM(sent_count), 0)::int FROM broadcasts) AS bc_sent,
                (SELECT COALESCE(SUM(failed_count), 0)::int FROM broadcasts) AS bc_failed,
                (SELECT COALESCE(SUM(blocked_count), 0)::int FROM broadcasts) AS bc_blocked
            """
        )
        return dict(row)
