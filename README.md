# Glitch X Approval Bot — Auto-Approval & Broadcasting Engine

Production-ready **Python 3.12+ / aiogram 3.x / PostgreSQL** Telegram bot built for **Glitch X** with instant channel join-request auto-approval, unlimited sequential welcome messages, advanced media broadcasting, `ZEROX_660_by_TgEmodziBot` custom emojis (with automatic Unicode fallback), and strict two-admin protection.

## Features
- **Strict 2-Admin Security:** Predefined numeric IDs only (`8321201239`, `9046596502`) — never authorizes by username.
- **Unauthorized Add Protection:** Detects non-admin additions via `my_chat_member`, immediately leaves the chat (`leave_chat`), logs to `security_events`, and alerts both admins.
- **Multiple Channels:** `/addchannel`, `/removechannel`, `/channels`, `/channelinfo` — verifies bot is admin with invite/join-request permissions and requesting admin is also a channel admin/owner.
- **Instant Auto-Approval:** Uses PostgreSQL advisory locks (`claim_join_event`) to prevent duplicate approvals/welcomes under concurrent join requests and handles flood limits (`TelegramRetryAfter`).
- **Unlimited Welcome Builder:** `/setwelcome`, `/button LABEL | URL` (supports `||` for multi-button rows), `/done`, `/clearwelcome`, `/previewwelcome`, `/welcomeinfo`. Supports text, formatting, premium `custom_emoji` entities, photo, video, video note, GIF, document/PDF, audio, voice, sticker, and forwarded messages. All drafts & sequences persist in PostgreSQL.
- **Advanced Broadcasting:** `/broadcast`, `/bcbutton LABEL | URL`, confirm/cancel card with eligible count, async rate-limited dispatch, blocked/opt-out handling, live progress edits, and per-user `delivery_logs`.
- **Natural Malayalam + English UI** with `ZEROX_660_by_TgEmodziBot` premium custom emojis and safe fallback.

## Project Structure
```
Approval Bot/
├── main.py
├── requirements.txt
├── render.yaml
├── .env.example
├── .gitignore
├── tests/test_unit.py
└── app/
    ├── config.py
    ├── database.py
    ├── emojis.py
    ├── keyboards.py
    ├── media.py
    ├── security.py
    ├── services/
    │   ├── __init__.py
    │   ├── approvals.py
    │   └── broadcaster.py
    └── handlers/
        ├── __init__.py
        ├── admin.py
        ├── broadcast.py
        ├── channels.py
        ├── guard.py
        ├── join_request.py
        ├── user.py
        └── welcome.py
```

## Quick Setup (GitHub + Render)
1. Push this `Approval Bot/` folder to a new GitHub repository (never commit `.env` or tokens).
2. Create a **Background Worker** on Render (or use `render.yaml` Blueprint):
   - Build Command: `pip install -r requirements.txt`
   - Start Command: `python main.py`
3. Set Environment Variables on Render:
   - `BOT_TOKEN` — token from `@BotFather`
   - `ADMIN_IDS=8321201239,9046596502`
   - `DATABASE_URL` — PostgreSQL connection string
   - `DB_SCHEMA` — leave blank for dedicated DB, or `approval_bot` if sharing Supabase
   - `DEFAULT_CHANNEL_LINK=https://t.me/+aJnsst1rTM03NDc1`
   - `LOG_LEVEL=INFO`
4. Promote the bot to **Administrator** inside your Telegram channel with **Manage Join Requests / Invite Users via Link** enabled.
5. Open the bot and run `/addchannel -1002283009308` (or forward a channel message).

> Note on Render Free Tier: `render.yaml` ships as a Background Worker (`type: worker`, paid plan). If running on a Render **Free Web Service**, set `PORT=10000` (auto-provided by Render) — `main.py` automatically serves `/health` alongside Telegram polling.

## Telegram DM Limitation
Bots cannot initiate private DMs to users who have blocked the bot or never started it. Rejected welcome DMs are accurately recorded as `dm_unavailable` (never falsely reported as delivered).
