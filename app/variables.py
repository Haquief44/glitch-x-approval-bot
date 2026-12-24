from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

IST = timezone(timedelta(hours=5, minutes=30))

_VAR_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")

VARIABLES_HELP_HTML = (
    "<b>Dynamic Variables (Welcome &amp; Broadcast):</b>\n"
    "• <code>{first_name}</code> / <code>{name}</code> — First name\n"
    "• <code>{last_name}</code> — Last name\n"
    "• <code>{full_name}</code> — Full name\n"
    "• <code>{username}</code> — @username (or first name)\n"
    "• <code>{user_handle}</code> — @username (or 'No username')\n"
    "• <code>{user_id}</code> / <code>{id}</code> — Telegram ID\n"
    "• <code>{mention}</code> — Clickable user mention\n"
    "• <code>{channel}</code> — Channel title\n"
    "• <code>{member_no}</code> — Approved member number\n"
    "• <code>{date}</code> · <code>{time}</code> · <code>{datetime}</code> — IST date/time\n"
    "• <code>{status}</code> — VERIFIED MEMBER"
)


def _utf16_len(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


def format_ist_now(now_utc: datetime | None = None) -> tuple[str, str, str]:
    dt = (now_utc or datetime.now(timezone.utc)).astimezone(IST)
    date_s = dt.strftime("%d-%m-%Y")
    time_s = dt.strftime("%I:%M %p")
    return date_s, time_s, f"{date_s} {time_s} IST"


def build_user_vars(
    *,
    user_id: int,
    first_name: str = "Member",
    last_name: str = "",
    username: str = "",
    channel_title: str = "GLITCH X SHOT",
    member_no: int | str | None = None,
    status_label: str = "VERIFIED MEMBER",
) -> dict[str, str]:
    clean_first = (first_name or "").strip() or "Member"
    clean_last = (last_name or "").strip()
    full_name = f"{clean_first} {clean_last}".strip()
    clean_user = (username or "").strip().lstrip("@")
    date_s, time_s, dt_s = format_ist_now()

    return {
        "first_name": clean_first,
        "name": clean_first,
        "last_name": clean_last,
        "full_name": full_name,
        "username": f"@{clean_user}" if clean_user else clean_first,
        "user_handle": f"@{clean_user}" if clean_user else "No username",
        "user_id": str(user_id),
        "id": str(user_id),
        "mention": f"@{clean_user}" if clean_user else full_name,
        "channel": (channel_title or "GLITCH X SHOT").strip(),
        "member_no": f"#{member_no}" if member_no is not None and str(member_no) != "" else "",
        "date": date_s,
        "time": time_s,
        "datetime": dt_s,
        "status": status_label,
    }


def apply_template_variables(
    text: str | None,
    entities: list[dict[str, Any]] | None,
    variables: dict[str, str] | None,
    *,
    mention_user_id: int | None = None,
) -> tuple[str | None, list[dict[str, Any]]]:
    """
    Replace {var} placeholders in text/caption while accurately shifting all
    UTF-16 MessageEntity offsets (preserving bold, italic, links & custom_emoji).
    Also attaches a clickable text_link entity when {mention} is used.
    """
    src_entities = [dict(e) for e in (entities or []) if isinstance(e, dict)]
    if not text or not variables or "{" not in text:
        return text, src_entities

    matches = list(_VAR_RE.finditer(text))
    if not matches:
        return text, src_entities

    out_parts: list[str] = []
    out_u16 = 0
    cursor = 0
    working_entities = src_entities
    extra_entities: list[dict[str, Any]] = []

    for m in matches:
        key = m.group(1).lower()
        if key not in variables:
            continue
        replacement = str(variables[key])

        before_chunk = text[cursor : m.start()]
        out_parts.append(before_chunk)
        out_u16 += _utf16_len(before_chunk)

        orig_u16_len = _utf16_len(m.group(0))
        rep_u16_len = _utf16_len(replacement)
        delta = rep_u16_len - orig_u16_len
        rep_start = out_u16
        rep_end = rep_start + orig_u16_len

        if delta != 0:
            for ent in working_entities:
                e_off = int(ent.get("offset", 0))
                e_len = int(ent.get("length", 0))
                e_end = e_off + e_len
                if e_off >= rep_end:
                    ent["offset"] = e_off + delta
                elif e_off <= rep_start and e_end >= rep_end:
                    ent["length"] = max(0, e_len + delta)
                elif rep_start < e_off < rep_end:
                    ent["offset"] = rep_start + rep_u16_len
            for ent in extra_entities:
                e_off = int(ent.get("offset", 0))
                if e_off >= rep_end:
                    ent["offset"] = e_off + delta

        if key == "mention" and mention_user_id and rep_u16_len > 0:
            extra_entities.append(
                {
                    "type": "text_link",
                    "offset": rep_start,
                    "length": rep_u16_len,
                    "url": f"tg://user?id={int(mention_user_id)}",
                }
            )

        out_parts.append(replacement)
        out_u16 += rep_u16_len
        cursor = m.end()

    out_parts.append(text[cursor:])
    final_text = "".join(out_parts)
    total_u16 = _utf16_len(final_text)

    valid_entities: list[dict[str, Any]] = []
    for ent in working_entities + extra_entities:
        e_off = int(ent.get("offset", 0))
        e_len = int(ent.get("length", 0))
        if e_off >= 0 and e_len > 0 and e_off + e_len <= total_u16:
            valid_entities.append(ent)
    valid_entities.sort(key=lambda x: (int(x["offset"]), -int(x["length"])))
    return final_text, valid_entities
