from __future__ import annotations

import json
import logging
import ssl as _ssl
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
        self.schema = schema.strip()
        self._pool: asyncpg.Pool | None = None

    def t(self, table: str) -> str:
        """Return strictly schema-qualified SQL table name so poolers never fall back to public."""
        if self.schema:
            return f'"{self.schema}"."{table}"'
        return f'"{table}"'

    async def connect(self) -> None:
        use_ssl = _should_use_ssl(self.database_url)
        dsn = self.database_url
        ssl_opt: Any = "require" if use_ssl else False
        if use_ssl and ".supabase." in dsn.lower():
            ctx = _ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = _ssl.CERT_NONE
            ssl_opt = ctx

        self._pool = await asyncpg.create_pool(
            dsn=dsn,
            ssl=ssl_opt,
            min_size=1,
            max_size=10,
            command_timeout=30,
        )
        await self.init_schema()
        logger.info("PostgreSQL connected (schema=%s, qualified=True)", self.schema or "public")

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
        u = self.t("users")
        c = self.t("channels")
        w = self.t("welcome_messages")
        a = self.t("admin_states")
        j = self.t("join_events")
        b = self.t("broadcasts")
        bi = self.t("broadcast_items")
        d = self.t("delivery_logs")
        s = self.t("security_events")
        bs = self.t("bot_settings")

        async with self.pool.acquire() as conn:
            if self.schema:
                await conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{self.schema}"')

            await conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {u} (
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

                CREATE TABLE IF NOT EXISTS {c} (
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

                CREATE TABLE IF NOT EXISTS {w} (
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
                    ON {w} (is_active, position);

                CREATE TABLE IF NOT EXISTS {a} (
                    admin_id BIGINT PRIMARY KEY,
                    state TEXT NOT NULL,
                    data_json JSONB NOT NULL DEFAULT '{{}}'::jsonb,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );

                CREATE TABLE IF NOT EXISTS {j} (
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
                    ON {j} (channel_id, user_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS {b} (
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

                CREATE TABLE IF NOT EXISTS {bi} (
                    id SERIAL PRIMARY KEY,
                    broadcast_id INTEGER NOT NULL REFERENCES {b}(id) ON DELETE CASCADE,
                    position INTEGER NOT NULL,
                    msg_type TEXT NOT NULL,
                    file_id TEXT NULL,
                    text_content TEXT NULL,
                    entities_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                    buttons_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                    src_chat_id BIGINT NULL,
                    src_message_id BIGINT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                CREATE INDEX IF NOT EXISTS idx_broadcast_items_pos
                    ON {bi} (broadcast_id, position);

                CREATE TABLE IF NOT EXISTS {d} (
                    id SERIAL PRIMARY KEY,
                    broadcast_id INTEGER NOT NULL REFERENCES {b}(id) ON DELETE CASCADE,
                    user_id BIGINT NOT NULL,
                    status TEXT NOT NULL,
                    error_message TEXT NOT NULL DEFAULT '',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                CREATE INDEX IF NOT EXISTS idx_delivery_logs_bc
                    ON {d} (broadcast_id, status);

                CREATE TABLE IF NOT EXISTS {s} (
                    id SERIAL PRIMARY KEY,
                    event_type TEXT NOT NULL,
                    actor_id BIGINT NULL,
                    chat_id BIGINT NULL,
                    chat_title TEXT NOT NULL DEFAULT '',
                    details TEXT NOT NULL DEFAULT '',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );

                CREATE TABLE IF NOT EXISTS {bs} (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    auto_approve_global BOOLEAN NOT NULL DEFAULT TRUE,
                    welcome_global BOOLEAN NOT NULL DEFAULT TRUE,
                    premium_emojis BOOLEAN NOT NULL DEFAULT TRUE,
                    admin_join_alerts BOOLEAN NOT NULL DEFAULT TRUE,
                    welcome_delay_sec DOUBLE PRECISION NOT NULL DEFAULT 0.35,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );

                ALTER TABLE {bs} ADD COLUMN IF NOT EXISTS admin_join_alerts BOOLEAN NOT NULL DEFAULT TRUE;

                INSERT INTO {bs} (id) VALUES (1) ON CONFLICT (id) DO NOTHING;
                """
            )

    # ---------- Settings ----------
    async def get_settings(self) -> dict[str, Any]:
        row = await self.pool.fetchrow(f"SELECT * FROM {self.t('bot_settings')} WHERE id = 1")
        return dict(row) if row else {
            "auto_approve_global": True,
            "welcome_global": True,
            "premium_emojis": True,
            "admin_join_alerts": True,
            "welcome_delay_sec": 0.35,
        }

    async def toggle_setting(self, key: str) -> dict[str, Any]:
        if key not in {"auto_approve_global", "welcome_global", "premium_emojis", "admin_join_alerts"}:
            raise ValueError(f"Unsupported setting: {key}")
        row = await self.pool.fetchrow(
            f"""
            UPDATE {self.t('bot_settings')}
            SET {key} = NOT {key}, updated_at = NOW()
            WHERE id = 1
            RETURNING *
            """
        )
        return dict(row)

    # ---------- Admin Persistent State ----------
    async def get_admin_state(self, admin_id: int) -> tuple[str, dict[str, Any]] | None:
        row = await self.pool.fetchrow(
            f"SELECT state, data_json FROM {self.t('admin_states')} WHERE admin_id = $1",
            admin_id,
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
            f"""
            INSERT INTO {self.t('admin_states')} (admin_id, state, data_json, updated_at)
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
        await self.pool.execute(f"DELETE FROM {self.t('admin_states')} WHERE admin_id = $1", admin_id)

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
        u = self.t("users")
        await self.pool.execute(
            f"""
            INSERT INTO {u} (user_id, username, first_name, last_name, source, opted_out, is_blocked, dm_reachable)
            VALUES ($1, $2, $3, $4, $5, FALSE, FALSE, COALESCE($7, TRUE))
            ON CONFLICT (user_id) DO UPDATE SET
                username = CASE WHEN EXCLUDED.username <> '' THEN EXCLUDED.username ELSE {u}.username END,
                first_name = CASE WHEN EXCLUDED.first_name <> '' THEN EXCLUDED.first_name ELSE {u}.first_name END,
                last_name = CASE WHEN EXCLUDED.last_name <> '' THEN EXCLUDED.last_name ELSE {u}.last_name END,
                opted_out = CASE WHEN $6::boolean IS TRUE THEN FALSE ELSE {u}.opted_out END,
                is_blocked = CASE WHEN $6::boolean IS TRUE THEN FALSE ELSE {u}.is_blocked END,
                dm_reachable = COALESCE($7::boolean, {u}.dm_reachable),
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
            f"UPDATE {self.t('users')} SET opted_out = $2, updated_at = NOW() WHERE user_id = $1",
            user_id,
            opted_out,
        )

    async def mark_user_blocked(self, user_id: int, blocked: bool = True) -> None:
        await self.pool.execute(
            f"UPDATE {self.t('users')} SET is_blocked = $2, dm_reachable = NOT $2, updated_at = NOW() WHERE user_id = $1",
            user_id,
            blocked,
        )

    async def mark_user_dm_unreachable(self, user_id: int) -> None:
        await self.pool.execute(
            f"UPDATE {self.t('users')} SET dm_reachable = FALSE, updated_at = NOW() WHERE user_id = $1",
            user_id,
        )

    async def get_broadcast_recipients_full(self) -> list[dict[str, Any]]:
        rows = await self.pool.fetch(
            f"""
            SELECT user_id, username, first_name, last_name FROM {self.t('users')}
            WHERE opted_out = FALSE AND is_blocked = FALSE AND dm_reachable = TRUE
            ORDER BY created_at ASC
            """
        )
        return [dict(r) for r in rows]

    async def get_broadcast_recipients(self) -> list[int]:
        rows = await self.pool.fetch(
            f"""
            SELECT user_id FROM {self.t('users')}
            WHERE opted_out = FALSE AND is_blocked = FALSE AND dm_reachable = TRUE
            ORDER BY created_at ASC
            """
        )
        return [int(r["user_id"]) for r in rows]

    async def count_eligible_recipients(self) -> int:
        val = await self.pool.fetchval(
            f"""
            SELECT COUNT(*)::int FROM {self.t('users')}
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
        c = self.t("channels")
        row = await self.pool.fetchrow(
            f"""
            INSERT INTO {c} (channel_id, title, username, invite_link, added_by, auto_approve, welcome_enabled, is_active)
            VALUES ($1, $2, $3, $4, $5, TRUE, TRUE, TRUE)
            ON CONFLICT (channel_id) DO UPDATE SET
                title = EXCLUDED.title,
                username = EXCLUDED.username,
                invite_link = CASE WHEN EXCLUDED.invite_link <> '' THEN EXCLUDED.invite_link ELSE {c}.invite_link END,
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

    async def toggle_channel_flag(self, channel_id: int, column: str) -> None:
        if column not in {"auto_approve", "welcome_enabled"}:
            raise ValueError(f"Unsupported channel flag: {column}")
        await self.pool.execute(
            f"UPDATE {self.t('channels')} SET {column} = NOT {column}, updated_at = NOW() WHERE channel_id = $1",
            channel_id,
        )

    async def remove_channel(self, channel_id: int) -> bool:
        res = await self.pool.execute(
            f"DELETE FROM {self.t('channels')} WHERE channel_id = $1", channel_id
        )
        return res.endswith(" 1")

    async def get_channel(self, channel_id: int) -> dict[str, Any] | None:
        row = await self.pool.fetchrow(
            f"SELECT * FROM {self.t('channels')} WHERE channel_id = $1", channel_id
        )
        return dict(row) if row else None

    async def list_channels(self) -> list[dict[str, Any]]:
        rows = await self.pool.fetch(
            f"SELECT * FROM {self.t('channels')} ORDER BY registered_at DESC"
        )
        return [dict(r) for r in rows]

    async def increment_channel_approved(self, channel_id: int) -> int:
        val = await self.pool.fetchval(
            f"UPDATE {self.t('channels')} SET approved_count = approved_count + 1, updated_at = NOW() WHERE channel_id = $1 RETURNING approved_count",
            channel_id,
        )
        return int(val or 0)

    # ---------- Join Events (Idempotent Dedupe) ----------
    async def claim_join_event(
        self,
        *,
        channel_id: int,
        user_id: int,
        user_chat_id: int | None,
        dedupe_seconds: int = 120,
    ) -> int | None:
        j = self.t("join_events")
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                raw_key = ((channel_id & 0xFFFFFFFF) << 32) ^ (user_id & 0xFFFFFFFF)
                lock_key = raw_key - (1 << 64) if raw_key >= (1 << 63) else raw_key
                await conn.execute("SELECT pg_advisory_xact_lock($1::bigint)", lock_key)
                recent = await conn.fetchval(
                    f"""
                    SELECT id FROM {j}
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
                    f"""
                    INSERT INTO {j} (channel_id, user_id, user_chat_id, approval_status, welcome_status)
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
            f"""
            UPDATE {self.t('join_events')} SET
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
    async def clear_welcome_drafts(self) -> None:
        await self.pool.execute(f"DELETE FROM {self.t('welcome_messages')} WHERE is_active = FALSE")

    async def start_welcome_draft(self, admin_id: int) -> None:
        await self.clear_welcome_drafts()
        await self.set_admin_state(
            admin_id,
            "welcome_builder",
            {"started_at": datetime.now(timezone.utc).isoformat()},
        )

    async def add_welcome_draft_item(self, payload: dict[str, Any], created_by: int) -> tuple[int, int]:
        w = self.t("welcome_messages")
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute("SELECT pg_advisory_xact_lock(7711223344::bigint)")
                pos = int(
                    (await conn.fetchval(f"SELECT COALESCE(MAX(position), 0) + 1 FROM {w} WHERE is_active = FALSE"))
                    or 1
                )
                msg_id = await conn.fetchval(
                    f"""
                    INSERT INTO {w} (
                        channel_id, position, is_active, msg_type, file_id, text_content,
                        entities_json, buttons_json, src_chat_id, src_message_id, created_by
                    ) VALUES (
                        NULL, $1, FALSE, $2, $3, $4,
                        $5::jsonb, $9::jsonb, $6, $7, $8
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
                    json.dumps(payload.get("buttons") or [], ensure_ascii=False),
                )
                return int(msg_id), pos

    async def append_button_to_last_draft(self, row_buttons: list[dict[str, str]]) -> int | None:
        w = self.t("welcome_messages")
        row = await self.pool.fetchrow(
            f"""
            SELECT id, position, buttons_json FROM {w}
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
            f"UPDATE {w} SET buttons_json = $2::jsonb WHERE id = $1",
            row["id"],
            json.dumps(buttons, ensure_ascii=False),
        )
        return int(row["position"])

    async def activate_welcome_draft(self, admin_id: int) -> int:
        w = self.t("welcome_messages")
        a = self.t("admin_states")
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                cnt = int(
                    (await conn.fetchval(f"SELECT COUNT(*)::int FROM {w} WHERE is_active = FALSE"))
                    or 0
                )
                if cnt == 0:
                    return 0
                await conn.execute(f"DELETE FROM {w} WHERE is_active = TRUE")
                await conn.execute(f"UPDATE {w} SET is_active = TRUE WHERE is_active = FALSE")
                await conn.execute(f"DELETE FROM {a} WHERE admin_id = $1", admin_id)
                return cnt

    async def clear_welcome_sequence(self, *, active_only: bool = True) -> int:
        w = self.t("welcome_messages")
        if active_only:
            res = await self.pool.execute(f"DELETE FROM {w} WHERE is_active = TRUE")
        else:
            res = await self.pool.execute(f"DELETE FROM {w}")
        try:
            return int(res.split()[-1])
        except Exception:
            return 0

    async def get_welcome_messages(self, *, active: bool = True) -> list[dict[str, Any]]:
        rows = await self.pool.fetch(
            f"""
            SELECT * FROM {self.t('welcome_messages')}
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

    # ---------- Broadcasts (Single & Multi-Item / Album Combinations) ----------
    async def create_broadcast_draft(self, code: str, admin_id: int, payload: dict[str, Any]) -> int:
        b = self.t("broadcasts")
        bi = self.t("broadcast_items")
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                bid = await conn.fetchval(
                    f"""
                    INSERT INTO {b} (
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
                await conn.execute(
                    f"""
                    INSERT INTO {bi} (
                        broadcast_id, position, msg_type, file_id, text_content,
                        entities_json, buttons_json, src_chat_id, src_message_id
                    ) VALUES (
                        $1, 1, $2, $3, $4,
                        $5::jsonb, $6::jsonb, $7, $8
                    )
                    """,
                    int(bid),
                    payload["msg_type"],
                    payload.get("file_id"),
                    payload.get("text_content"),
                    json.dumps(payload.get("entities") or [], ensure_ascii=False),
                    json.dumps(payload.get("buttons") or [], ensure_ascii=False),
                    payload.get("src_chat_id"),
                    payload.get("src_message_id"),
                )
                return int(bid)

    async def add_broadcast_item(self, broadcast_id: int, payload: dict[str, Any]) -> int:
        bi = self.t("broadcast_items")
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute("SELECT pg_advisory_xact_lock($1::bigint)", 8811220000 + int(broadcast_id))
                pos = int(
                    (await conn.fetchval(f"SELECT COALESCE(MAX(position), 0) + 1 FROM {bi} WHERE broadcast_id = $1", broadcast_id))
                    or 1
                )
                await conn.execute(
                    f"""
                    INSERT INTO {bi} (
                        broadcast_id, position, msg_type, file_id, text_content,
                        entities_json, buttons_json, src_chat_id, src_message_id
                    ) VALUES (
                        $1, $2, $3, $4, $5,
                        $6::jsonb, $7::jsonb, $8, $9
                    )
                    """,
                    int(broadcast_id),
                    pos,
                    payload["msg_type"],
                    payload.get("file_id"),
                    payload.get("text_content"),
                    json.dumps(payload.get("entities") or [], ensure_ascii=False),
                    json.dumps(payload.get("buttons") or [], ensure_ascii=False),
                    payload.get("src_chat_id"),
                    payload.get("src_message_id"),
                )
                return pos

    async def get_broadcast_items(self, broadcast_id: int) -> list[dict[str, Any]]:
        rows = await self.pool.fetch(
            f"""
            SELECT * FROM {self.t('broadcast_items')}
            WHERE broadcast_id = $1
            ORDER BY position ASC, id ASC
            """,
            broadcast_id,
        )
        if not rows:
            bc = await self.get_broadcast(broadcast_id)
            return [bc] if bc else []
        out: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            for k in ("entities_json", "buttons_json"):
                if isinstance(d.get(k), str):
                    d[k] = json.loads(d[k])
            out.append(d)
        return out

    async def append_button_to_broadcast(self, broadcast_id: int, row_buttons: list[dict[str, str]]) -> bool:
        b = self.t("broadcasts")
        bi = self.t("broadcast_items")
        bc_row = await self.pool.fetchrow(
            f"SELECT id, buttons_json FROM {b} WHERE id = $1 AND status = 'draft'",
            broadcast_id,
        )
        if not bc_row:
            return False
        item_row = await self.pool.fetchrow(
            f"""
            SELECT id, position, buttons_json FROM {bi}
            WHERE broadcast_id = $1
            ORDER BY position DESC LIMIT 1
            """,
            broadcast_id,
        )
        if item_row:
            existing = item_row["buttons_json"]
            if isinstance(existing, str):
                existing = json.loads(existing)
            buttons = list(existing or [])
            buttons.append(row_buttons)
            await self.pool.execute(
                f"UPDATE {bi} SET buttons_json = $2::jsonb WHERE id = $1",
                item_row["id"],
                json.dumps(buttons, ensure_ascii=False),
            )
            if int(item_row["position"]) == 1:
                await self.pool.execute(
                    f"UPDATE {b} SET buttons_json = $2::jsonb WHERE id = $1",
                    broadcast_id,
                    json.dumps(buttons, ensure_ascii=False),
                )
            return True
        existing = bc_row["buttons_json"]
        if isinstance(existing, str):
            existing = json.loads(existing)
        buttons = list(existing or [])
        buttons.append(row_buttons)
        await self.pool.execute(
            f"UPDATE {b} SET buttons_json = $2::jsonb WHERE id = $1",
            broadcast_id,
            json.dumps(buttons, ensure_ascii=False),
        )
        return True

    async def cancel_broadcast(self, broadcast_id: int) -> None:
        await self.pool.execute(
            f"UPDATE {self.t('broadcasts')} SET status = 'cancelled' WHERE id = $1 AND status = 'draft'",
            broadcast_id,
        )

    async def mark_broadcast_running(self, broadcast_id: int, total: int) -> None:
        await self.pool.execute(
            f"UPDATE {self.t('broadcasts')} SET status = 'running', total_recipients = $2 WHERE id = $1",
            broadcast_id,
            total,
        )

    async def get_broadcast(self, broadcast_id: int) -> dict[str, Any] | None:
        row = await self.pool.fetchrow(
            f"SELECT * FROM {self.t('broadcasts')} WHERE id = $1", broadcast_id
        )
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
            f"""
            UPDATE {self.t('broadcasts')} SET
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
            f"""
            INSERT INTO {self.t('delivery_logs')} (broadcast_id, user_id, status, error_message)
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
            f"""
            INSERT INTO {self.t('security_events')} (event_type, actor_id, chat_id, chat_title, details)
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
        u = self.t("users")
        c = self.t("channels")
        j = self.t("join_events")
        w = self.t("welcome_messages")
        b = self.t("broadcasts")
        row = await self.pool.fetchrow(
            f"""
            SELECT
                (SELECT COUNT(*)::int FROM {u}) AS total_users,
                (SELECT COUNT(*)::int FROM {u} WHERE opted_out = FALSE AND is_blocked = FALSE AND dm_reachable = TRUE) AS eligible_users,
                (SELECT COUNT(*)::int FROM {u} WHERE opted_out = TRUE) AS opted_out_users,
                (SELECT COUNT(*)::int FROM {u} WHERE is_blocked = TRUE) AS blocked_users,
                (SELECT COUNT(*)::int FROM {c} WHERE is_active = TRUE) AS total_channels,
                (SELECT COUNT(*)::int FROM {j} WHERE approval_status = 'approved') AS approved_joins,
                (SELECT COUNT(*)::int FROM {j} WHERE welcome_status = 'delivered') AS welcomes_delivered,
                (SELECT COUNT(*)::int FROM {j} WHERE welcome_status = 'dm_unavailable') AS welcomes_unreachable,
                (SELECT COUNT(*)::int FROM {w} WHERE is_active = TRUE) AS welcome_count,
                (SELECT COUNT(*)::int FROM {b} WHERE status = 'completed') AS total_broadcasts,
                (SELECT COALESCE(SUM(sent_count), 0)::int FROM {b}) AS bc_sent,
                (SELECT COALESCE(SUM(failed_count), 0)::int FROM {b}) AS bc_failed,
                (SELECT COALESCE(SUM(blocked_count), 0)::int FROM {b}) AS bc_blocked
            """
        )
        return dict(row)
