from __future__ import annotations

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.config import Config, load_config, parse_admin_ids
from app.emojis import CUSTOM_EMOJIS, render_rich, strip_custom_emoji_html


class TestApprovalBotCore(unittest.TestCase):
    def test_parse_admin_ids_strict(self) -> None:
        self.assertEqual(parse_admin_ids("8321201239, 9046596502"), frozenset({8321201239, 9046596502}))
        with self.assertRaises(ValueError):
            parse_admin_ids("@username")
        with self.assertRaises(ValueError):
            parse_admin_ids("")
        with self.assertRaises(ValueError):
            parse_admin_ids("-100123")

    def test_config_schema_injection_blocked(self) -> None:
        old_tok = os.environ.get("BOT_TOKEN")
        old_db = os.environ.get("DATABASE_URL")
        old_sch = os.environ.get("DB_SCHEMA")
        try:
            os.environ["BOT_TOKEN"] = "123:abc"
            os.environ["DATABASE_URL"] = "postgresql://u:p@h:5432/d"
            os.environ["DB_SCHEMA"] = 'bad"; DROP TABLE users;--'
            with self.assertRaises(ValueError):
                load_config()
            os.environ["DB_SCHEMA"] = "approval_bot"
            cfg = load_config()
            self.assertEqual(cfg.db_schema, "approval_bot")
            self.assertEqual(cfg.admin_ids, frozenset({8321201239, 9046596502}))
        finally:
            for k, v in (("BOT_TOKEN", old_tok), ("DATABASE_URL", old_db), ("DB_SCHEMA", old_sch)):
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_emojis_zerox_660_and_fallback(self) -> None:
        self.assertGreaterEqual(len(CUSTOM_EMOJIS), 30)
        # All IDs must be numeric strings from ZEROX_660_by_TgEmodziBot
        for k, v in CUSTOM_EMOJIS.items():
            self.assertTrue(v.isdigit() and (v.startswith("626") or v.startswith("628")), f"{k}: {v}")
        rich = render_rich("{{em:crown}} Hello {{em:check}}", use_premium=True)
        self.assertIn('<tg-emoji emoji-id="6266995104687330978">👑</tg-emoji>', rich)
        plain = strip_custom_emoji_html(rich)
        self.assertEqual(plain, "👑 Hello ✅")
        self.assertEqual(render_rich("{{em:crown}} Test", use_premium=False), "👑 Test")

    def test_signed_int64_lock_key_bounds(self) -> None:
        min_i64 = -(1 << 63)
        max_i64 = (1 << 63) - 1
        for cid in (-1002283009308, -1001999999999, 0xFFFFFFFF, -1):
            for uid in (8321201239, 9046596502, 0xFFFFFFFF, 1):
                raw_key = ((cid & 0xFFFFFFFF) << 32) ^ (uid & 0xFFFFFFFF)
                lock_key = raw_key - (1 << 64) if raw_key >= (1 << 63) else raw_key
                self.assertGreaterEqual(lock_key, min_i64)
                self.assertLessEqual(lock_key, max_i64)

    def test_security_and_keyboards_if_aiogram_available(self) -> None:
        try:
            import aiogram  # noqa: F401
        except ImportError:
            self.skipTest("aiogram not installed in local Windows Python (installed on Render)")
        from app.keyboards import build_url_keyboard, parse_button_row, validate_url
        from app.security import is_admin

        cfg = Config(
            bot_token="x",
            admin_ids=frozenset({8321201239, 9046596502}),
            database_url="postgresql://x",
            db_schema="",
            default_channel_link="",
            log_level="INFO",
            broadcast_delay_sec=0.04,
            approval_dedupe_seconds=120,
            health_port=None,
        )
        self.assertTrue(is_admin(8321201239, cfg))
        self.assertTrue(is_admin(9046596502, cfg))
        self.assertFalse(is_admin(1703151951, cfg))
        self.assertFalse(is_admin(None, cfg))

        self.assertIsNotNone(validate_url("https://t.me/+aJnsst1rTM03NDc1"))
        self.assertIsNotNone(validate_url("tg://resolve?domain=telegram"))
        self.assertIsNone(validate_url("javascript:alert(1)"))
        self.assertIsNone(validate_url("not-a-url"))

        row, err = parse_button_row("JOIN | https://t.me/test || BUY | https://example.com")
        self.assertIsNone(err)
        self.assertEqual(len(row or []), 2)
        kb = build_url_keyboard([row or []])
        self.assertIsNotNone(kb)
        self.assertEqual(len(kb.inline_keyboard[0]), 2)

    def test_template_variables_utf16_entity_offsets(self) -> None:
        from app.variables import apply_template_variables, build_user_vars

        def u16_slice(s: str, off: int, length: int) -> str:
            raw = s.encode("utf-16-le")
            return raw[off * 2 : (off + length) * 2].decode("utf-16-le")

        def u16_len(s: str) -> int:
            return len(s.encode("utf-16-le")) // 2

        text = "👑 Hi {full_name} ({username}) — ID {user_id} | {mention}"
        ent_crown = {"type": "custom_emoji", "offset": 0, "length": 2, "custom_emoji_id": "6266995104687330978"}
        hi_part = "Hi {full_name}"
        ent_bold = {"type": "bold", "offset": u16_len("👑 "), "length": u16_len(hi_part)}
        id_off = u16_len(text[: text.index("ID {user_id}")])
        ent_code = {"type": "code", "offset": id_off, "length": u16_len("ID {user_id}")}

        v = build_user_vars(
            user_id=987654321,
            first_name="Arjun",
            last_name="Nair",
            username="arjun_vip",
            channel_title="GLITCH X SHOT",
            member_no=42,
        )
        out_text, out_ents = apply_template_variables(
            text, [ent_crown, ent_bold, ent_code], v, mention_user_id=987654321
        )
        self.assertEqual(out_text, "👑 Hi Arjun Nair (@arjun_vip) — ID 987654321 | @arjun_vip")
        by_type = {e["type"]: e for e in out_ents}
        self.assertEqual(u16_slice(out_text, by_type["custom_emoji"]["offset"], by_type["custom_emoji"]["length"]), "👑")
        self.assertEqual(u16_slice(out_text, by_type["bold"]["offset"], by_type["bold"]["length"]), "Hi Arjun Nair")
        self.assertEqual(u16_slice(out_text, by_type["code"]["offset"], by_type["code"]["length"]), "ID 987654321")
        self.assertEqual(u16_slice(out_text, by_type["text_link"]["offset"], by_type["text_link"]["length"]), "@arjun_vip")
        self.assertEqual(by_type["text_link"]["url"], "tg://user?id=987654321")


if __name__ == "__main__":
    unittest.main()
