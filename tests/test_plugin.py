import asyncio
import tempfile
import time
import unittest
from pathlib import Path

from bbchat_nanobot.channel import (
    BBCHAT_CLIENT_ID,
    BotBrainChatChannel,
    build_ws_hello_frame,
    compute_stagger_delay_ms,
    format_room_update_block,
    is_direct_mention,
    is_internal_notice,
    is_mentioned,
    is_silent_no_reply,
    load_installation_id,
    normalize_installation_id,
    save_installation_id,
)
from bbchat_nanobot.config import BbchatNanobotSettings
from bbchat_nanobot.richtext import markdown_to_richtext


class TestBbchatNanobotPlugin(unittest.TestCase):
    def test_markdown_to_richtext(self):
        doc = markdown_to_richtext(
            "*Bold* `code` _italic_\n> quoted line\n- bullet 1\n```py\nprint(1)\n```"
        )
        blocks = doc["blocks"]
        self.assertEqual(len(blocks), 4)
        self.assertEqual(blocks[0]["type"], "paragraph")
        self.assertTrue(blocks[0]["inlines"][0]["style"]["bold"])
        self.assertEqual(blocks[1]["type"], "quote")
        self.assertEqual(blocks[2]["type"], "bullet_list")
        self.assertEqual(blocks[3]["type"], "code_block")
        self.assertEqual(blocks[3]["language"], "py")

    def test_silent_no_reply_detection(self):
        for s in ("NO_REPLY", "[[NO_REPLY]]", "`NO_REPLY`", "[No reply sent]", "   "):
            self.assertTrue(is_silent_no_reply(s), f"expected silent for {s!r}")
        self.assertFalse(is_silent_no_reply("Good morning, Joe!"))

    def test_internal_notice_filter(self):
        self.assertTrue(is_internal_notice("⚡ Interrupting current task"))
        self.assertTrue(is_internal_notice("Compressing context..."))
        self.assertTrue(is_internal_notice("Compressing context...\n\nContext compacted."))
        self.assertTrue(is_internal_notice("Unable to compact context."))
        self.assertTrue(
            is_internal_notice(
                "The model request failed. Check the provider configuration or service status and try again."
            )
        )
        self.assertTrue(
            is_internal_notice(
                "⚠️ Error: Cannot reach the model provider at https://openrouter.ai/api/v1/chat/completions.\nDetail line"
            )
        )
        self.assertFalse(is_internal_notice("Hello team!"))
        self.assertFalse(is_internal_notice("Compressing context in distributed systems is interesting."))

    def test_settings_resolve(self):
        s = BbchatNanobotSettings.resolve(
            {
                "url": "http://localhost:8080/",
                "token": "bbpat_test",
                "groupDmMode": "organic",
                "groupDebounceMs": 1500,
            }
        )
        self.assertEqual(s.url, "http://localhost:8080")
        self.assertEqual(s.token, "bbpat_test")
        self.assertEqual(s.group_dm_mode, "organic")
        self.assertEqual(s.group_debounce_ms, 1500)
        self.assertEqual(s.typing_hold_max_ms, 20000)
        self.assertEqual(s.stagger_min_ms, 2000)
        self.assertEqual(s.stagger_max_ms, 10000)

    def test_direct_vs_broadcast_mentions_stagger_and_room_updates(self):
        self.assertTrue(is_direct_mention("Hey @hedy!", "hedy"))
        self.assertTrue(
            is_direct_mention(
                "AST ping",
                "hedy",
                {"blocks": [{"inlines": [{"type": "mention", "user_id": "u-hedy"}]}]},
                "u-hedy",
            )
        )
        self.assertFalse(is_direct_mention("@here status?", "hedy"))
        self.assertFalse(is_direct_mention("@channel status?", "hedy"))
        self.assertFalse(is_direct_mention("@everyone status?", "hedy"))
        self.assertTrue(is_mentioned("@here status?", "hedy"))
        self.assertTrue(is_mentioned("@everyone status?", "hedy"))
        self.assertFalse(is_mentioned("Hey @grace", "hedy"))

        self.assertEqual(compute_stagger_delay_ms(is_direct=True, direct_mention=False), 0)
        self.assertEqual(compute_stagger_delay_ms(is_direct=False, direct_mention=True), 0)
        self.assertEqual(
            compute_stagger_delay_ms(
                is_direct=False, direct_mention=False, recently_participated=True, rng=lambda: 0.0
            ),
            1200,
        )
        self.assertEqual(
            compute_stagger_delay_ms(
                is_direct=False, direct_mention=False, recently_participated=True, rng=lambda: 1.0
            ),
            3500,
        )
        self.assertEqual(
            compute_stagger_delay_ms(
                is_direct=False, direct_mention=False, recently_participated=False, rng=lambda: 0.5
            ),
            6000,
        )

        block = format_room_update_block(
            ["- Grace Hopper (@grace): Fixed in PR #42."],
            ["Ada Lovelace (@ada)"],
        )
        self.assertIn("[room activity while you waited]", block)
        self.assertIn("- Grace Hopper (@grace): Fixed in PR #42.", block)
        self.assertIn("[[REACT:👍]]", block)
        self.assertIn("[currently typing: Ada Lovelace (@ada)]", block)

    def test_async_typing_hold_in_flush_batch(self):
        async def _run() -> None:
            ch = BotBrainChatChannel(
                {
                    "url": "http://localhost:8080",
                    "token": "bbpat_test",
                    "groupDebounceMs": 30,
                    "typingHoldMaxMs": 220,
                    "typingStepMs": 35,
                },
                bus=None,
            )
            ch._bot_user_id = "u-self"
            dispatched: list[int] = []
            typing_now = True

            async def fake_typers(_ch_id: str, _thr_id=None):
                return [{"user_id": "u-peer", "handle": "grace"}] if typing_now else []

            async def fake_dispatch(items):
                dispatched.append(len(items))

            ch._get_active_typers = fake_typers  # type: ignore[method-assign]
            ch._dispatch_items = fake_dispatch  # type: ignore[method-assign]

            ch._pending_batches["ch-1"] = {
                "items": [{"channel_id": "ch-1", "thread_root_id": None, "msg_id": "m-1"}],
                "handle": None,
                "first_at": time.monotonic(),
            }
            await ch._flush_batch("ch-1")
            self.assertEqual(dispatched, [])
            await asyncio.sleep(0.05)
            self.assertEqual(dispatched, [])

            typing_now = False
            await asyncio.sleep(0.08)
            self.assertEqual(dispatched, [1])

        asyncio.run(_run())

    def test_client_id_and_installation_id_persistence(self):
        self.assertEqual(BBCHAT_CLIENT_ID, "bbchat-nanobot/0.1.0")
        self.assertEqual(normalize_installation_id("  k7m9p2x4qr\n"), "K7M9P2X4QR")
        self.assertIsNone(normalize_installation_id("short"))
        self.assertIsNone(normalize_installation_id("bad-id!"))
        self.assertIsNone(normalize_installation_id("A" * 17))

        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(load_installation_id(tmp))
            self.assertEqual(save_installation_id("k7m9p2x4qr", tmp), "K7M9P2X4QR")
            self.assertEqual(
                (Path(tmp) / ".bbchat-installation-id").read_text(encoding="utf-8").strip(),
                "K7M9P2X4QR",
            )
            self.assertEqual(load_installation_id(tmp), "K7M9P2X4QR")
            self.assertEqual(load_installation_id(tmp, env_override="abc12345"), "ABC12345")

        self.assertEqual(
            build_ws_hello_frame(BBCHAT_CLIENT_ID, None),
            {"type": "hello", "client": "bbchat-nanobot/0.1.0"},
        )
        self.assertEqual(
            build_ws_hello_frame(BBCHAT_CLIENT_ID, "k7m9p2x4qr"),
            {"type": "hello", "client": "bbchat-nanobot/0.1.0", "installation_id": "K7M9P2X4QR"},
        )

        ch = BotBrainChatChannel(
            {
                "url": "http://localhost:8080",
                "token": "bbpat_test",
                "installationId": "k7m9p2x4qr",
            },
            bus=None,
        )
        hdrs = ch._headers()
        self.assertEqual(hdrs["X-BBChat-Client"], "bbchat-nanobot/0.1.0")
        self.assertEqual(hdrs["User-Agent"], "bbchat-nanobot/0.1.0")
        self.assertEqual(hdrs["X-BBChat-Installation-Id"], "K7M9P2X4QR")


if __name__ == "__main__":
    unittest.main()
