"""Configuration & multi-profile credential resolution for bbchat-nanobot-plugin.

Zero OS keychain dependency: resolves credentials from nanobot config.json
(`channels.bbchat`), environment variables (`BBCHAT_URL` / `BBCHAT_TOKEN`), or
the shared `~/.config/bbchat/config.json` (`0600`) profile store.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def _get_field(cfg: Any, *names: str, default: Any = None) -> Any:
    if isinstance(cfg, dict):
        for n in names:
            if n in cfg and cfg[n] not in (None, ""):
                return cfg[n]
        return default
    for n in names:
        val = getattr(cfg, n, None)
        if val not in (None, ""):
            return val
    return default


def _parse_bool(val: Any, default: bool) -> bool:
    if val is None or val == "":
        return default
    if isinstance(val, bool):
        return val
    return str(val).strip().lower() in {"1", "true", "yes", "on"}


def _parse_csv_set(val: Any) -> set[str]:
    if not val:
        return set()
    items = val if isinstance(val, (list, tuple, set)) else str(val).split(",")
    return {str(x).strip().lstrip("#").lower() for x in items if str(x).strip()}


def _read_cli_profile(profile_alias: str = "", config_path: str = "") -> tuple[str, str]:
    chosen = (
        config_path
        or os.environ.get("BBCHAT_CONFIG_PATH", "").strip()
        or (
            str(Path(os.environ["XDG_CONFIG_HOME"]) / "bbchat" / "config.json")
            if os.environ.get("XDG_CONFIG_HOME", "").strip()
            else str(Path.home() / ".config" / "bbchat" / "config.json")
        )
    )
    p = Path(chosen)
    if not p.exists():
        return "", ""
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return "", ""
    profiles = data.get("profiles") or []
    wanted = (profile_alias or data.get("default_profile") or "").strip().lower()
    match = next(
        (x for x in profiles if wanted and str(x.get("alias", "")).lower() == wanted),
        None,
    )
    if match is None and len(profiles) == 1:
        match = profiles[0]
    if isinstance(match, dict):
        url = str(match.get("server_url") or match.get("url") or "").strip().rstrip("/")
        tok = str(match.get("token") or "").strip()
        return url, tok
    return "", ""


@dataclass
class BbchatNanobotSettings:
    url: str
    token: str
    group_dm_mode: str = "organic"
    channel_mode: str = "mention"
    reply_mode: str = "thread"
    auto_join_threads: bool = True
    free_response_channels: set[str] = field(default_factory=set)
    allowed_channels: set[str] = field(default_factory=set)
    thread_backfill_limit: int = 20
    group_debounce_ms: int = 2500
    typing_hold_max_ms: int = 20000
    typing_step_ms: int = 4000
    stagger_min_ms: int = 2000
    stagger_max_ms: int = 10000
    group_jitter_ms: int = 600
    max_unmentioned_burst: int = 6
    installation_id: str | None = None

    @classmethod
    def resolve(cls, raw_cfg: Any) -> "BbchatNanobotSettings":
        url = str(
            _get_field(raw_cfg, "url", "baseUrl", "base_url", default="")
            or os.environ.get("BBCHAT_URL", "")
        ).strip().rstrip("/")
        token = str(
            _get_field(raw_cfg, "token", "pat", default="")
            or os.environ.get("BBCHAT_TOKEN", "")
        ).strip()

        if not url or not token:
            prof = str(
                _get_field(raw_cfg, "profile", default="")
                or os.environ.get("BBCHAT_PROFILE", "")
            ).strip()
            cpath = str(
                _get_field(raw_cfg, "configPath", "config_path", default="")
                or os.environ.get("BBCHAT_CONFIG_PATH", "")
            ).strip()
            cli_url, cli_tok = _read_cli_profile(prof, cpath)
            url = url or cli_url
            token = token or cli_tok

        def _int(val: Any, fallback: int) -> int:
            try:
                v = int(val)
                return v if v >= 0 else fallback
            except (TypeError, ValueError):
                return fallback

        return cls(
            url=url,
            token=token,
            group_dm_mode=str(
                _get_field(raw_cfg, "groupDmMode", "group_dm_mode", default="")
                or os.environ.get("BBCHAT_GROUP_DM_MODE", "organic")
            ).strip().lower(),
            channel_mode=str(
                _get_field(raw_cfg, "channelMode", "channel_mode", default="")
                or os.environ.get("BBCHAT_CHANNEL_MODE", "mention")
            ).strip().lower(),
            reply_mode=str(
                _get_field(raw_cfg, "replyMode", "reply_mode", default="")
                or os.environ.get("BBCHAT_REPLY_MODE", "thread")
            ).strip().lower(),
            auto_join_threads=_parse_bool(
                _get_field(raw_cfg, "autoJoinThreads", "auto_join_threads", default=None)
                if _get_field(raw_cfg, "autoJoinThreads", "auto_join_threads", default=None) is not None
                else os.environ.get("BBCHAT_AUTO_JOIN_THREADS"),
                True,
            ),
            free_response_channels=_parse_csv_set(
                _get_field(raw_cfg, "freeResponseChannels", "free_response_channels", default="")
                or os.environ.get("BBCHAT_FREE_RESPONSE_CHANNELS", "")
            ),
            allowed_channels=_parse_csv_set(
                _get_field(raw_cfg, "allowedChannels", "allowed_channels", default="")
                or os.environ.get("BBCHAT_ALLOWED_CHANNELS", "")
            ),
            thread_backfill_limit=_int(
                _get_field(raw_cfg, "threadBackfillLimit", "thread_backfill_limit", default=None)
                or os.environ.get("BBCHAT_THREAD_BACKFILL_LIMIT", "20"),
                20,
            ),
            group_debounce_ms=_int(
                _get_field(raw_cfg, "groupDebounceMs", "group_debounce_ms", default=None)
                or os.environ.get("BBCHAT_GROUP_DEBOUNCE_MS", "2500"),
                2500,
            ),
            typing_hold_max_ms=_int(
                _get_field(raw_cfg, "typingHoldMaxMs", "typing_hold_max_ms", default=None)
                or os.environ.get("BBCHAT_TYPING_HOLD_MAX_MS", "20000"),
                20000,
            ),
            typing_step_ms=_int(
                _get_field(raw_cfg, "typingStepMs", "typing_step_ms", default=None)
                or os.environ.get("BBCHAT_TYPING_STEP_MS", "4000"),
                4000,
            ),
            stagger_min_ms=_int(
                _get_field(raw_cfg, "staggerMinMs", "stagger_min_ms", default=None)
                or os.environ.get("BBCHAT_STAGGER_MIN_MS", "2000"),
                2000,
            ),
            stagger_max_ms=_int(
                _get_field(raw_cfg, "staggerMaxMs", "stagger_max_ms", default=None)
                or os.environ.get("BBCHAT_STAGGER_MAX_MS", "10000"),
                10000,
            ),
            group_jitter_ms=_int(
                _get_field(raw_cfg, "groupJitterMs", "group_jitter_ms", default=None)
                or os.environ.get("BBCHAT_GROUP_JITTER_MS", "600"),
                600,
            ),
            max_unmentioned_burst=_int(
                _get_field(raw_cfg, "maxUnmentionedBurst", "max_unmentioned_burst", default=None)
                or os.environ.get("BBCHAT_MAX_UNMENTIONED_BURST", "6"),
                6,
            ),
            installation_id=(
                str(
                    _get_field(raw_cfg, "installationId", "installation_id", default="")
                    or os.environ.get("BBCHAT_INSTALLATION_ID", "")
                ).strip()
                or None
            ),
        )
