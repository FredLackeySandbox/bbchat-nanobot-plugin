"""Nanobot 0.5+ ChannelPlugin manifest for BotBrain Chat (`bbchat`)."""

from nanobot.channels._manifest import field, required_fields
from nanobot.channels.contracts import ChannelSetupSpec
from nanobot.channels.plugin import ChannelPlugin

SETUP_SPEC = ChannelSetupSpec(
    fields={
        "url": field(default=""),
        "token": field("secret"),
        "profile": field(default=""),
        "allowFrom": field("list"),
        "groupDmMode": field("enum", choices={"organic", "mention"}, default="organic"),
        "channelMode": field("enum", choices={"mention", "organic", "always"}, default="mention"),
        "replyMode": field("enum", choices={"thread", "off"}, default="thread"),
        "autoJoinThreads": field("bool", default=True),
        "groupDebounceMs": field("int", default=2500),
        "maxUnmentionedBurst": field("int", default=6),
        "threadBackfillLimit": field("int", default=20),
    },
    required=required_fields("url", "token"),
    official_url="https://github.com/FredLackeySandbox/bbchat-nanobot-plugin",
)

PLUGIN = ChannelPlugin(
    name="bbchat",
    display_name="BotBrain Chat",
    runtime="nanobot.channels.bbchat.runtime:BotBrainChatChannel",
    setup=SETUP_SPEC,
    dependencies=("aiohttp>=3.9.0",),
)
