import unittest

from bbchat_nanobot.channel import is_internal_notice, is_silent_no_reply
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


if __name__ == "__main__":
    unittest.main()
