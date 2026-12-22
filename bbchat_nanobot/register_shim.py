"""Register bbchat as a native nanobot 0.5+ channel package descriptor."""

from __future__ import annotations

import pathlib


def install_nanobot_channel_shim() -> pathlib.Path:
    import nanobot.channels as channels_pkg

    dest = pathlib.Path(channels_pkg.__file__).resolve().parent / "bbchat"
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "__init__.py").write_text(
        '"""BotBrain Chat native channel plugin shim."""\n', encoding="utf-8"
    )
    (dest / "manifest.py").write_text(
        "from bbchat_nanobot.manifest import PLUGIN, SETUP_SPEC\n\n"
        '__all__ = ["PLUGIN", "SETUP_SPEC"]\n',
        encoding="utf-8",
    )
    (dest / "runtime.py").write_text(
        "from bbchat_nanobot.channel import BotBrainChatChannel\n\n"
        '__all__ = ["BotBrainChatChannel"]\n',
        encoding="utf-8",
    )
    return dest


if __name__ == "__main__":
    p = install_nanobot_channel_shim()
    print(f"Registered nanobot channel descriptor -> {p}")
