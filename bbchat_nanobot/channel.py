"""Native BotBrain Chat WebSocket/REST channel plugin for HKUDS/nanobot.

Discovered automatically via `[project.entry-points."nanobot.channels"]`:
    bbchat = "bbchat_nanobot:BotBrainChatChannel"
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import re
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

BBCHAT_CLIENT_ID = "bbchat-nanobot/0.1.0"
INSTALLATION_ID_FILENAME = ".bbchat-installation-id"
_INSTALLATION_ID_RE = re.compile(r"^[A-Za-z0-9]{6,16}$")


def normalize_installation_id(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = str(raw).strip().upper()
    return cleaned if _INSTALLATION_ID_RE.match(cleaned) else None


def resolve_nanobot_home() -> Path:
    raw = os.environ.get("NANOBOT_HOME", "").strip()
    return Path(raw) if raw else (Path.home() / ".nanobot")


def load_installation_id(
    state_dir: str | Path | None = None,
    env_override: str | None = None,
) -> str | None:
    for candidate in (env_override, os.environ.get("BBCHAT_INSTALLATION_ID")):
        norm = normalize_installation_id(candidate)
        if norm:
            return norm
    try:
        root = Path(state_dir) if state_dir else resolve_nanobot_home()
        path = root / INSTALLATION_ID_FILENAME
        if path.is_file():
            return normalize_installation_id(path.read_text(encoding="utf-8"))
    except Exception:
        pass
    return None


def save_installation_id(
    raw: str | None,
    state_dir: str | Path | None = None,
) -> str | None:
    norm = normalize_installation_id(raw)
    if not norm:
        return None
    try:
        root = Path(state_dir) if state_dir else resolve_nanobot_home()
        root.mkdir(parents=True, exist_ok=True)
        (root / INSTALLATION_ID_FILENAME).write_text(f"{norm}\n", encoding="utf-8")
    except Exception:
        pass
    return norm


def build_ws_hello_frame(
    client_id: str = BBCHAT_CLIENT_ID,
    installation_id: str | None = None,
) -> dict[str, str]:
    frame: dict[str, str] = {"type": "hello", "client": client_id}
    norm = normalize_installation_id(installation_id)
    if norm:
        frame["installation_id"] = norm
    return frame

try:
    import aiohttp
except ImportError:  # Allows running pure-Python unit tests without aiohttp installed
    aiohttp = None  # type: ignore[assignment]

from .config import BbchatNanobotSettings
from .richtext import markdown_to_richtext

try:
    from nanobot.bus.events import OutboundMessage
    from nanobot.channels.base import BaseChannel
except ImportError:  # Allows standalone unit testing without nanobot installed
    class BaseChannel:  # type: ignore[no-redef]
        name: str = "base"
        display_name: str = "Base"
        send_progress: bool = False
        send_tool_hints: bool = False
        show_reasoning: bool = False

        def __init__(self, config: Any, bus: Any, *, network: Any = None):
            self.config = config
            self.bus = bus
            self._running = False

    class OutboundMessage:  # type: ignore[no-redef]
        def __init__(
            self,
            channel: str,
            chat_id: str,
            content: str,
            reply_to: str | None = None,
            metadata: dict[str, Any] | None = None,
        ):
            self.channel = channel
            self.chat_id = chat_id
            self.content = content
            self.reply_to = reply_to
            self.metadata = metadata or {}


_NO_REPLY_RE = re.compile(
    r"^\s*(?:[`*_~]*)(?:"
    r"\[\[\s*NO_REPLY\s*\]\]"
    r"|\[\s*NO_REPLY\s*\]"
    r"|NO_REPLY"
    r"|<\s*no_reply\s*/?>"
    r"|\[\s*no\s+reply(?:\s+sent|\s+needed)?\s*\]"
    r"|\(\s*no\s+reply(?:\s+sent|\s+needed)?\s*\)"
    r"|no\s+reply\s+needed\.?"
    r")(?:[`*_~]*)\s*$",
    flags=re.IGNORECASE,
)

_REACT_DIRECTIVE_RE = re.compile(r"\[\[\s*REACT\s*:\s*([^\]]+?)\s*\]\]", flags=re.IGNORECASE)

_EMOJI_TO_SHORTCODE: dict[str, str] = {
    "👍": "thumbsup",
    "👎": "thumbsdown",
    "✅": "white_check_mark",
    "🔥": "fire",
    "🎉": "tada",
    "❤️": "heart",
    "❤": "heart",
    "👀": "eyes",
    "🚀": "rocket",
    "🙌": "raised_hands",
    "💡": "bulb",
    "👏": "clap",
    "😄": "smile",
    "🤔": "thinking_face",
}
_SHORTCODE_TO_EMOJI: dict[str, str] = {v: k for k, v in _EMOJI_TO_SHORTCODE.items()}


def extract_reaction_directive(text: str | None) -> tuple[tuple[str, str] | None, str]:
    """Extract optional `[[REACT:👍]]` directive and strip it so raw tags never leak."""
    raw = str(text or "").strip()
    if not raw:
        return None, ""
    reaction: tuple[str, str] | None = None

    def _repl(match: re.Match[str]) -> str:
        nonlocal reaction
        if reaction is None:
            token = match.group(1).strip().strip(":")
            if token:
                if token in _EMOJI_TO_SHORTCODE:
                    reaction = (token, _EMOJI_TO_SHORTCODE[token])
                else:
                    sc = re.sub(r"\s+", "_", token.lower())
                    reaction = (_SHORTCODE_TO_EMOJI.get(sc, "👍"), sc)
        return ""

    remaining = _REACT_DIRECTIVE_RE.sub(_repl, raw).strip()
    remaining = re.sub(r"^`+\s*`+$", "", remaining).strip()
    return reaction, remaining

_EXACT_STATUS_PHRASES = (
    "compressing context",
    "context compacted",
    "context compressed",
    "unable to compact context",
    "failed to compact context",
    "compacting context",
    "compacting conversation",
    "compacting history",
    "compacting session",
    "compacting memory",
    "conversation compacted",
    "session compacted",
    "summarizing context",
    "summarizing conversation",
)

_INTERNAL_NOTICE_PREFIXES = (
    "⚡ interrupting current task",
    "↪ redirected current run",
    "[interrupt:",
    "stopped before this turn started.",
    "operation interrupted: retrying empty response",
    "💾 self-improvement review",
    "⚠️ hermes is shutting down",
    "⚠ hermes is shutting down",
    "hermes is shutting down",
    "♻️ gateway online",
    "♻ gateway online",
    "gateway online —",
    "gateway online -",
    "gateway restarting",
    "gateway shutting down",
)


def is_silent_no_reply(text: str | None) -> bool:
    """Return True if the model intentionally requested silence via NO_REPLY."""
    if not text or not str(text).strip():
        return True
    return bool(_NO_REPLY_RE.match(str(text).strip()))


def _line_is_internal_notice(line: str) -> bool:
    s = line.strip().lower()
    if not s:
        return True
    if any(s.startswith(p) for p in _INTERNAL_NOTICE_PREFIXES):
        return True
    if any(s.startswith(p) for p in _PROVIDER_ERROR_PREFIXES):
        return True
    for phrase in _EXACT_STATUS_PHRASES:
        if s == phrase or (s.startswith(phrase) and s[len(phrase)] in ".!:([—-"):
            return True
    return False


_PROVIDER_ERROR_PREFIXES = (
    "⚠️ error:",
    "⚠ error:",
    "❌ error:",
    "the model request failed.",
    "cannot reach the model provider",
    "failed to reach model provider",
    "model provider error",
    "provider error:",
    "upstream provider error",
    "llm request failed",
    "api request failed",
)


def is_internal_notice(text: str | None) -> bool:
    """Return True if *text* is a harness compaction/health/provider-error notice."""
    stripped = str(text or "").strip()
    if not stripped:
        return False
    lines = [ln.strip() for ln in stripped.splitlines() if ln.strip()]
    if not lines:
        return False
    first_lower = lines[0].lower()
    if any(first_lower.startswith(p) for p in _PROVIDER_ERROR_PREFIXES):
        return True
    # Suppress single-line notices and multi-line status bursts (e.g. "Compressing context...\n\nContext compacted.")
    return all(_line_is_internal_notice(ln) for ln in lines)


def is_direct_mention(
    plain_text: str | None,
    handle: str,
    body: Any = None,
    user_id: str = "",
) -> bool:
    """Return True when plain_text or RichText AST directly mentions handle or user_id."""
    text = str(plain_text or "")
    if handle:
        pat = rf"(?:^|[^A-Za-z0-9_])@{re.escape(handle)}(?:[^A-Za-z0-9_]|$)"
        if re.search(pat, text, flags=re.IGNORECASE):
            return True
    if user_id and body is not None:
        try:
            if f'"user_id":"{user_id}"' in json.dumps(body, separators=(",", ":")):
                return True
        except Exception:
            pass
    return False


def is_mentioned(
    plain_text: str | None,
    handle: str,
    body: Any = None,
    user_id: str = "",
) -> bool:
    """Return True when plain_text or RichText AST mentions handle directly or via broadcast."""
    if is_direct_mention(plain_text, handle, body, user_id):
        return True
    text = str(plain_text or "")
    return bool(
        re.search(
            r"(?:^|[^A-Za-z0-9_])@(?:channel|here|everyone)(?:[^A-Za-z0-9_]|$)",
            text,
            flags=re.IGNORECASE,
        )
    )


def _mentions_handle(plain_text: str, body: Any, handle: str, user_id: str) -> bool:
    return is_mentioned(plain_text, handle, body, user_id)


def compute_stagger_delay_ms(
    *,
    is_direct: bool,
    direct_mention: bool,
    recently_participated: bool = False,
    min_ms: int = 2000,
    max_ms: int = 10_000,
    recent_min_ms: int = 1200,
    recent_max_ms: int = 3500,
    rng: Any = None,
) -> int:
    if is_direct or direct_mention:
        return 0
    r = (rng or random.random)()
    if recently_participated:
        lo = max(0, recent_min_ms)
        hi = max(lo, recent_max_ms)
        return int(round(lo + r * (hi - lo)))
    lo = max(0, min_ms)
    hi = max(lo, max_ms)
    return int(round(lo + r * (hi - lo)))


def format_room_update_block(
    room_update_lines: list[str] | None = None,
    active_typers: list[str] | None = None,
) -> str:
    """Format pre-LLM live room activity and active typers block."""
    lines: list[str] = []
    if room_update_lines:
        lines.append("[room activity while you waited]")
        lines.extend(room_update_lines)
        lines.append(
            "[etiquette check: if a teammate already covered this, react with [[REACT:👍]] or output NO_REPLY instead of repeating them.]"
        )
    if active_typers:
        lines.append(f"[currently typing: {', '.join(active_typers)}]")
    return ("\n" + "\n".join(lines)) if lines else ""


def _extract_all_mentions(plain_text: str) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for m in re.finditer(r"(?:^|[^A-Za-z0-9_])@([A-Za-z0-9_.-]+)", plain_text):
        h = m.group(1).lower()
        if h not in seen:
            seen.add(h)
            out.append(f"@{h}")
    return out


def _strip_my_mention(plain_text: str, my_handle: str) -> str:
    if not my_handle:
        return plain_text.strip()
    cleaned = re.sub(
        rf"(?:^|(?<=\s))@{re.escape(my_handle)}\b[:,]?\s*",
        "",
        plain_text,
        flags=re.IGNORECASE,
    ).strip()
    return cleaned or plain_text.strip()


class BotBrainChatChannel(BaseChannel):
    """First-class HKUDS/nanobot channel plugin for self-hosted BotBrain Chat."""

    name = "bbchat"
    display_name = "BotBrain Chat"
    send_progress = False
    send_tool_hints = False
    show_reasoning = False
    show_compaction_notices = False

    def __init__(self, config: Any, bus: Any, *, network: Any = None):
        super().__init__(config, bus, network=network)
        self.settings = BbchatNanobotSettings.resolve(config)
        self._session: Any = None
        self._ws: Any = None
        self._stop_event = asyncio.Event()

        self._bot_user_id = ""
        self._bot_handle = ""
        self._bot_display_name = ""
        self._state_dir = resolve_nanobot_home()
        self._installation_id: str | None = load_installation_id(
            self._state_dir, self.settings.installation_id
        )
        self._last_event_seq: int | None = None

        self._channels_cache: dict[str, dict[str, Any]] = {}
        self._users_cache: dict[str, dict[str, Any]] = {}
        self._dedup_set: set[str] = set()
        self._dedup_order: deque[str] = deque()
        self._participated_threads: set[str] = set()
        self._last_spoke_at: dict[str, float] = {}
        self._backfilled_threads: set[str] = set()
        self._initialized_sessions: dict[str, str] = {}
        self._unmentioned_reply_times: dict[str, list[float]] = {}

        # Leading-edge + trailing-coalesce debounce with peer typing awareness
        self._last_room_activity: dict[str, float] = {}
        self._pending_batches: dict[str, dict[str, Any]] = {}
        self._peer_typing: dict[str, dict[str, float]] = {}
        self._typing_tasks: dict[str, asyncio.Task] = {}
        self._last_inbound_msg_id: dict[str, str] = {}

    @classmethod
    def default_config(cls) -> dict[str, Any]:
        return {
            "enabled": False,
            "url": "",
            "token": "",
            "allowFrom": ["*"],
            "groupDmMode": "organic",
            "channelMode": "mention",
            "replyMode": "thread",
            "autoJoinThreads": True,
            "groupDebounceMs": 2500,
            "typingHoldMaxMs": 20000,
            "staggerMinMs": 2000,
            "staggerMaxMs": 10000,
            "maxUnmentionedBurst": 6,
            "threadBackfillLimit": 20,
        }

    def progress_transport_defaults(self) -> tuple[bool, bool] | None:
        return (False, False)

    # --- HTTP helpers ---

    def _capture_installation_id(self, raw: str | None) -> None:
        if self._installation_id is not None:
            return
        norm = save_installation_id(raw, self._state_dir)
        if norm:
            self._installation_id = norm

    def _headers(self) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.settings.token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
            "X-BBChat-Client": BBCHAT_CLIENT_ID,
            "User-Agent": BBCHAT_CLIENT_ID,
        }
        if self._installation_id:
            headers["X-BBChat-Installation-Id"] = self._installation_id
        return headers

    def _ws_headers(self) -> dict[str, str]:
        headers = {
            "X-BBChat-Client": BBCHAT_CLIENT_ID,
            "User-Agent": BBCHAT_CLIENT_ID,
        }
        if self._installation_id:
            headers["X-BBChat-Installation-Id"] = self._installation_id
        return headers

    async def _api(
        self, method: str, path: str, payload: dict[str, Any] | None = None
    ) -> Any:
        if not self._session:
            return None
        url = f"{self.settings.url}{path}"
        try:
            async with self._session.request(
                method, url, headers=self._headers(), json=payload
            ) as resp:
                self._capture_installation_id(resp.headers.get("X-BBChat-Installation-Id"))
                if resp.status >= 400:
                    body = await resp.text()
                    self.logger.warning(
                        "BotBrain Chat {} {} -> HTTP {}: {}",
                        method,
                        path,
                        resp.status,
                        body[:300],
                    )
                    return None
                if resp.status == 204:
                    return {"ok": True}
                return await resp.json()
        except Exception as exc:
            self.logger.warning("BotBrain Chat {} {} failed: {}", method, path, exc)
            return None

    async def _refresh_caches(self) -> None:
        chans = await self._api("GET", "/v1/channels?limit=200")
        if isinstance(chans, dict):
            chans = chans.get("channels") or []
        if isinstance(chans, list):
            for ch in chans:
                cid = ch.get("id")
                if cid:
                    self._channels_cache[str(cid)] = ch

        users = await self._api("GET", "/v1/users?limit=200")
        if isinstance(users, dict):
            users = users.get("users") or []
        if isinstance(users, list):
            for u in users:
                uid = u.get("id")
                if uid:
                    self._users_cache[str(uid)] = u

    async def _get_channel(self, channel_id: str) -> dict[str, Any]:
        ch = self._channels_cache.get(channel_id)
        if ch:
            return ch
        await self._refresh_caches()
        return self._channels_cache.get(
            channel_id, {"id": channel_id, "name": channel_id, "kind": "public", "member_ids": []}
        )

    async def _get_user(self, user_id: str) -> dict[str, Any]:
        u = self._users_cache.get(user_id)
        if u:
            return u
        await self._refresh_caches()
        return self._users_cache.get(
            user_id, {"id": user_id, "handle": user_id, "display_name": user_id}
        )

    def _build_ws_url(self) -> str:
        ws_base = re.sub(r"^http", "ws", self.settings.url, count=1, flags=re.IGNORECASE)
        params: dict[str, str] = {"token": self.settings.token}
        if self._last_event_seq is not None and self._last_event_seq > 0:
            params["after_seq"] = str(self._last_event_seq)
        return f"{ws_base}/ws?{urlencode(params)}"

    async def _fetch_thread_backfill(self, root_id: str, current_msg_id: str) -> str:
        if root_id in self._backfilled_threads or self.settings.thread_backfill_limit <= 0:
            return ""
        self._backfilled_threads.add(root_id)
        data = await self._api("GET", f"/v1/messages/{root_id}?include_thread=true")
        if not isinstance(data, dict):
            return ""
        prior: list[dict[str, Any]] = []
        root_msg = data.get("message")
        if isinstance(root_msg, dict) and str(root_msg.get("id", "")) != current_msg_id:
            prior.append(root_msg)
        for rep in data.get("replies") or []:
            if isinstance(rep, dict) and str(rep.get("id", "")) != current_msg_id:
                prior.append(rep)
        if not prior:
            return ""
        lines = ["[Thread context — prior messages in this thread:]"]
        for m in prior[-self.settings.thread_backfill_limit :]:
            a = await self._get_user(str(m.get("author_id", "")))
            who = a.get("display_name") or a.get("handle") or "Member"
            lines.append(f"- {who} (@{a.get('handle', '')}): {str(m.get('plain_text') or '').strip()}")
        lines.append("[Latest message:]")
        return "\n".join(lines) + "\n"

    async def _build_room_context_header(
        self,
        ch: dict[str, Any],
        author: dict[str, Any],
        msg_id: str,
        explicit_mentions: list[str],
        thread_root_id: str | None,
        batch_count: int = 1,
    ) -> str:
        ch_kind = str(ch.get("kind", "public"))
        ch_name = str(ch.get("name", ""))
        ch_id = str(ch.get("id", ""))
        ch_name = str(ch.get("name", "")).lstrip("#").strip()
        if ch_kind == "direct":
            room_label = f"dm id={ch_id}" if ch_id else "dm"
        elif ch_kind == "group_direct":
            room_label = f"group_dm id={ch_id}" if ch_id else "group_dm"
        elif ch_kind == "private":
            base = f"private:#{ch_name}" if ch_name else "private"
            room_label = f"{base} id={ch_id}" if ch_id else base
        else:
            base = f"#{ch_name}" if ch_name else ch_kind
            room_label = f"{base} id={ch_id}" if ch_id else base

        member_ids = ch.get("member_ids") or []
        if len(member_ids) > 20:
            members_str = f"{len(member_ids)} members"
        else:
            member_labels: list[str] = []
            for uid in member_ids:
                u = await self._get_user(str(uid))
                dn = u.get("display_name")
                h = u.get("handle")
                if dn and h:
                    member_labels.append(f"{dn} (@{h})")
                elif h:
                    member_labels.append(f"@{h}")
            members_str = ", ".join(sorted(set(member_labels))) if member_labels else "unknown"

        sender_name = author.get("display_name") or author.get("handle") or "Member"
        sender_handle = author.get("handle") or ""
        sender_str = f"{sender_name} (@{sender_handle})" if sender_handle else sender_name

        if self._bot_display_name and self._bot_handle:
            my_tag = f"{self._bot_display_name} (@{self._bot_handle})"
        elif self._bot_handle:
            my_tag = f"@{self._bot_handle}"
        else:
            my_tag = "me"

        session_key = f"{ch_id}:thread:{thread_root_id}" if thread_root_id else ch_id
        prev_sig = self._initialized_sessions.get(session_key)
        self._initialized_sessions[session_key] = members_str

        lines: list[str] = []
        if prev_sig is None:
            thread_part = f" | thread={thread_root_id}" if thread_root_id else ""
            lines.append(
                f"[bbchat session: you={my_tag} | room={room_label} | members={members_str}{thread_part}]"
            )
        elif prev_sig != members_str:
            lines.append(f"[bbchat members: {members_str}]")

        if explicit_mentions:
            lines.append(f"[mentions: {', '.join(explicit_mentions)}]")

        prefix = "\n".join(lines) + "\n" if lines else ""
        if batch_count > 1:
            return prefix
        return f"{prefix}{sender_str}: "

    # --- Typing awareness helpers ---

    async def _send_typing(self, channel_id: str, thread_root_id: str | None = None) -> None:
        if self._ws is not None and not self._ws.closed:
            try:
                await self._ws.send_json({
                    "type": "typing",
                    "channel_id": channel_id,
                    "thread_root_id": thread_root_id,
                })
                return
            except Exception:
                pass
        try:
            await self._api(
                "POST",
                f"/v1/channels/{channel_id}/typing",
                {"thread_root_id": thread_root_id},
            )
        except Exception:
            pass

    async def _get_active_typers(
        self, channel_id: str, thread_root_id: str | None = None
    ) -> list[dict[str, Any]]:
        try:
            qs = f"?thread_root_id={thread_root_id}" if thread_root_id else ""
            raw = await self._api("GET", f"/v1/channels/{channel_id}/typing{qs}")
            if isinstance(raw, dict) and isinstance(raw.get("typers"), list):
                return raw["typers"]
        except Exception:
            pass
        return []

    def _start_typing_loop(self, bucket: str, channel_id: str, thread_root_id: str | None) -> None:
        self._stop_typing_loop(bucket)

        async def _loop() -> None:
            try:
                for _ in range(7):
                    await self._send_typing(channel_id, thread_root_id)
                    await asyncio.sleep(4.0)
            except asyncio.CancelledError:
                pass

        self._typing_tasks[bucket] = asyncio.create_task(_loop())

    def _stop_typing_loop(self, bucket: str) -> None:
        task = self._typing_tasks.pop(bucket, None)
        if task and not task.done():
            task.cancel()

    def _record_peer_typing(self, channel_id: str, thread_root_id: str | None, user_id: str) -> None:
        if not channel_id or not user_id or user_id == self._bot_user_id:
            return
        bucket = str(thread_root_id or channel_id)
        self._peer_typing.setdefault(bucket, {})[user_id] = time.monotonic() + 5.5

    def _clear_peer_typing(self, bucket: str, user_id: str) -> None:
        peers = self._peer_typing.get(bucket)
        if not peers:
            return
        peers.pop(user_id, None)
        if not peers:
            self._peer_typing.pop(bucket, None)

    async def _is_peer_typing(
        self,
        bucket: str,
        channel_id: str = "",
        thread_root_id: str | None = None,
    ) -> bool:
        peers = self._peer_typing.get(bucket)
        if peers:
            now = time.monotonic()
            expired = [uid for uid, exp in peers.items() if exp <= now]
            for uid in expired:
                peers.pop(uid, None)
            if peers:
                return True
            self._peer_typing.pop(bucket, None)
        if channel_id:
            typers = await self._get_active_typers(channel_id, thread_root_id)
            if any(str(t.get("user_id") or "") != self._bot_user_id for t in typers):
                return True
        return False

    async def _fetch_live_room_snapshot(
        self,
        channel_id: str,
        thread_root_id: str | None,
        items: list[dict[str, Any]],
    ) -> tuple[list[str], list[str]]:
        item_ids = {str(it.get("msg_id") or "") for it in items}
        created_dates = sorted(
            str(it.get("created_at") or "") for it in items if it.get("created_at")
        )
        oldest_ts = created_dates[0] if created_dates else ""
        room_update_lines: list[str] = []
        active_typers: list[str] = []
        try:
            msgs: list[dict[str, Any]] = []
            if thread_root_id:
                data = await self._api("GET", f"/v1/messages/{thread_root_id}?include_thread=true")
                if isinstance(data, dict):
                    if isinstance(data.get("message"), dict):
                        msgs.append(data["message"])
                    if isinstance(data.get("replies"), list):
                        msgs.extend(data["replies"])
            else:
                raw = await self._api("GET", f"/v1/channels/{channel_id}/messages?limit=15")
                if isinstance(raw, list):
                    msgs = raw
                elif isinstance(raw, dict) and isinstance(raw.get("messages"), list):
                    msgs = raw["messages"]
            typers = await self._get_active_typers(channel_id, thread_root_id)
            filtered = [
                m
                for m in msgs
                if isinstance(m, dict)
                and m.get("id")
                and str(m["id"]) not in item_ids
                and (not oldest_ts or not m.get("created_at") or str(m["created_at"]) >= oldest_ts)
            ]
            filtered.sort(key=lambda m: str(m.get("created_at") or ""))
            for m in filtered[-8:]:
                aid = str(m.get("author_id") or m.get("sender_id") or "")
                txt = str(m.get("plain_text") or m.get("text") or "").strip()
                if txt and not is_internal_notice(txt):
                    u = await self._get_user(aid)
                    dn = u.get("display_name") or u.get("handle") or aid
                    h = u.get("handle") or aid
                    room_update_lines.append(f"- {dn} (@{h}): {txt}")
            for t in typers:
                if str(t.get("user_id") or "") != self._bot_user_id:
                    h = str(t.get("handle") or "")
                    dn = str(t.get("display_name") or h)
                    active_typers.append(f"{dn} (@{h})")
        except Exception:
            pass
        return room_update_lines, active_typers

    # --- Inbound pipeline with staggered jitter & peer typing awareness ---

    async def _dispatch_items(self, items: list[dict[str, Any]]) -> None:
        if not items:
            return
        latest = items[-1]
        ch = latest["ch"]
        channel_id = latest["channel_id"]
        is_direct_1on1 = latest["is_direct_1on1"]
        is_any_dm = latest["is_any_dm"]
        thread_root_id = latest["thread_root_id"]
        effective_thread_id = latest["effective_thread_id"]
        author = latest["author"]
        author_id = latest["author_id"]
        msg_id = latest["msg_id"]

        room_update_lines: list[str] = []
        active_typers: list[str] = []
        is_slash = len(items) == 1 and latest["clean_text"].startswith("/")
        if not is_direct_1on1 and not is_slash:
            room_update_lines, active_typers = await self._fetch_live_room_snapshot(
                channel_id, thread_root_id, items
            )

        if len(items) == 1:
            clean_text = latest["clean_text"]
            if not clean_text.startswith("/") and not is_direct_1on1:
                header = await self._build_room_context_header(
                    ch, author, msg_id, latest["explicit_mentions"], thread_root_id, 1
                )
                content = header + clean_text
            else:
                content = clean_text
        else:
            all_mentions = list(
                dict.fromkeys(m for it in items for m in it["explicit_mentions"])
            )
            lines = []
            for it in items:
                a = it["author"]
                dn = a.get("display_name") or a.get("handle") or "Member"
                h = a.get("handle") or ""
                who = f"{dn} (@{h})" if h else dn
                lines.append(f"- {who}: {it['clean_text']}")
            header = await self._build_room_context_header(
                ch, author, msg_id, all_mentions, thread_root_id, len(items)
            )
            content = header + "\n".join(lines)

        if not is_direct_1on1 and not is_slash:
            if room_update_lines:
                room_update_lines = [ln for ln in room_update_lines if ln not in content]
            update_block = format_room_update_block(room_update_lines, active_typers)
            if update_block:
                content = content + update_block

        # Unified room/thread session key so all Group DM participants share context
        session_key = (
            f"bbchat:{channel_id}:thread:{effective_thread_id}"
            if effective_thread_id
            else f"bbchat:{channel_id}"
        )

        target_thread = thread_root_id if is_any_dm else effective_thread_id
        bucket = str(target_thread or channel_id)
        self._last_inbound_msg_id[bucket] = msg_id
        self._start_typing_loop(bucket, channel_id, target_thread)
        metadata = {
            "message_id": msg_id,
            "channel_id": channel_id,
            "channel_kind": str(ch.get("kind", "public")),
            "channel_name": str(ch.get("name", "")),
            "thread_root_id": target_thread,
            "sender_handle": str(author.get("handle") or ""),
            "sender_name": str(author.get("display_name") or ""),
        }

        await self._handle_message(
            sender_id=author_id,
            chat_id=channel_id,
            content=content,
            metadata=metadata,
            session_key=session_key,
            is_dm=is_direct_1on1,
        )

    async def _flush_batch(self, bucket: str) -> None:
        entry = self._pending_batches.get(bucket)
        if not entry:
            return
        now = time.monotonic()
        max_hold_sec = max(self.settings.group_debounce_ms, self.settings.typing_hold_max_ms) / 1000.0
        waited = now - entry.get("first_at", now)
        latest = entry["items"][-1] if entry.get("items") else {}
        ch_id = str(latest.get("channel_id") or "")
        thr_id = str(latest["thread_root_id"]) if latest.get("thread_root_id") else None
        if await self._is_peer_typing(bucket, ch_id, thr_id) and waited < max_hold_sec:
            step_base = max(0.025, self.settings.typing_step_ms / 1000.0)
            jittered = step_base * (0.85 + random.random() * 0.4)
            remaining = max(0.025, min(jittered, max_hold_sec - waited))
            loop = asyncio.get_running_loop()
            entry["handle"] = loop.call_later(
                remaining, lambda b=bucket: asyncio.create_task(self._flush_batch(b))
            )
            return
        self._pending_batches.pop(bucket, None)
        self._last_room_activity[bucket] = now
        try:
            await self._dispatch_items(entry["items"])
        except Exception as exc:
            self.logger.error("Coalesced inbound dispatch error in {}: {}", bucket, exc)

    async def _handle_inbound_message(self, msg: dict[str, Any]) -> None:
        msg_id = str(msg.get("id") or "")
        author_id = str(msg.get("author_id") or "")
        channel_id = str(msg.get("channel_id") or "")
        if not msg_id or not channel_id or author_id == self._bot_user_id:
            return

        if msg_id in self._dedup_set:
            return
        self._dedup_set.add(msg_id)
        self._dedup_order.append(msg_id)
        while len(self._dedup_order) > 4000:
            self._dedup_set.discard(self._dedup_order.popleft())

        plain_text = str(msg.get("plain_text") or "").strip()
        if not plain_text or is_internal_notice(plain_text):
            return

        ch = await self._get_channel(channel_id)
        ch_kind = str(ch.get("kind", "public"))
        ch_name = str(ch.get("name", channel_id))
        is_direct_1on1 = ch_kind == "direct"
        is_group_dm = ch_kind == "group_direct"
        is_any_dm = is_direct_1on1 or is_group_dm
        thread_root_id = str(msg["thread_root_id"]) if msg.get("thread_root_id") else None

        if self.settings.allowed_channels and not is_any_dm:
            if (
                channel_id.lower() not in self.settings.allowed_channels
                and ch_name.lower() not in self.settings.allowed_channels
            ):
                return

        direct_mention = is_direct_mention(
            plain_text, self._bot_handle, msg.get("body"), self._bot_user_id
        )
        has_mention = direct_mention or is_mentioned(
            plain_text, self._bot_handle, msg.get("body"), self._bot_user_id
        )
        all_mentions = _extract_all_mentions(plain_text)
        in_participated_thread = bool(
            self.settings.auto_join_threads
            and thread_root_id
            and thread_root_id in self._participated_threads
        )

        member_ids = [str(uid) for uid in (ch.get("member_ids") or [])]
        if self._bot_user_id and member_ids and self._bot_user_id not in member_ids:
            return

        if is_group_dm:
            if self.settings.group_dm_mode == "mention" and not has_mention and not in_participated_thread:
                return
        elif not is_direct_1on1:
            is_free = (
                channel_id.lower() in self.settings.free_response_channels
                or ch_name.lower() in self.settings.free_response_channels
            )
            if (
                self.settings.channel_mode == "mention"
                and not is_free
                and not has_mention
                and not in_participated_thread
            ):
                return

        bucket = thread_root_id or channel_id
        self._clear_peer_typing(bucket, author_id)
        if has_mention:
            self._unmentioned_reply_times.pop(bucket, None)
        elif not is_direct_1on1 and self.settings.max_unmentioned_burst > 0:
            now = time.monotonic()
            recent = [t for t in self._unmentioned_reply_times.get(bucket, []) if now - t < 60.0]
            self._unmentioned_reply_times[bucket] = recent
            if len(recent) >= self.settings.max_unmentioned_burst:
                self.logger.info(
                    "Circuit-breaker pausing unmentioned wake in {} ({} replies/60s)",
                    bucket,
                    len(recent),
                )
                return

        clean_text = _strip_my_mention(plain_text, self._bot_handle) if has_mention else plain_text
        if not clean_text:
            return

        effective_thread_id = thread_root_id
        if not effective_thread_id and not is_any_dm and self.settings.reply_mode == "thread":
            effective_thread_id = msg_id

        if thread_root_id:
            prefix = await self._fetch_thread_backfill(thread_root_id, msg_id)
            if prefix:
                clean_text = prefix + clean_text
            self._participated_threads.add(thread_root_id)
        elif effective_thread_id:
            self._participated_threads.add(effective_thread_id)
            self._backfilled_threads.add(effective_thread_id)

        author = await self._get_user(author_id)
        item = {
            "msg": msg,
            "msg_id": msg_id,
            "author_id": author_id,
            "channel_id": channel_id,
            "ch": ch,
            "is_direct_1on1": is_direct_1on1,
            "is_any_dm": is_any_dm,
            "thread_root_id": thread_root_id,
            "effective_thread_id": effective_thread_id,
            "explicit_mentions": all_mentions,
            "author": author,
            "clean_text": clean_text,
            "direct_mention": direct_mention,
            "created_at": str(msg.get("created_at") or ""),
        }

        if is_direct_1on1 or clean_text.startswith("/"):
            await self._dispatch_items([item])
            return

        debounce_sec = self.settings.group_debounce_ms / 1000.0
        now_mono = time.monotonic()
        in_flight = bucket in self._typing_tasks and not self._typing_tasks[bucket].done()
        recently_participated = (now_mono - self._last_spoke_at.get(bucket, 0.0)) < 300.0
        delay_ms = compute_stagger_delay_ms(
            is_direct=False,
            direct_mention=direct_mention,
            recently_participated=recently_participated,
            min_ms=self.settings.stagger_min_ms,
            max_ms=self.settings.stagger_max_ms,
        )
        self._last_room_activity[bucket] = now_mono

        # Direct @self_handle mention (or explicit 0ms stagger + 0ms debounce) dispatches immediately when idle
        if not in_flight and bucket not in self._pending_batches and (
            direct_mention or (delay_ms == 0 and debounce_sec == 0)
        ):
            await self._dispatch_items([item])
            return

        # Always buffer & stagger non-direct shared-room/broadcast messages so peers spread out organically
        delay_sec = min(0.25, debounce_sec) if direct_mention else max(0.0, delay_ms / 1000.0)
        loop = asyncio.get_running_loop()
        existing = self._pending_batches.get(bucket)
        if existing:
            existing["handle"].cancel()
            existing["items"].append(item)
            existing["handle"] = loop.call_later(
                delay_sec, lambda b=bucket: asyncio.create_task(self._flush_batch(b))
            )
        else:
            handle = loop.call_later(
                delay_sec, lambda b=bucket: asyncio.create_task(self._flush_batch(b))
            )
            self._pending_batches[bucket] = {"items": [item], "handle": handle, "first_at": now_mono}

    # --- BaseChannel required lifecycle & outbound delivery ---

    async def start(self) -> None:
        if not self.settings.url or not self.settings.token:
            raise RuntimeError(
                "BotBrain Chat channel requires url & token in config (or BBCHAT_URL & BBCHAT_TOKEN)"
            )

        self._running = True
        self._stop_event.clear()
        self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30))

        whoami = await self._api("GET", "/v1/auth/whoami")
        if isinstance(whoami, dict):
            self._capture_installation_id(whoami.get("installation_id"))
        if not isinstance(whoami, dict) or not whoami.get("user"):
            await self._session.close()
            self._session = None
            raise RuntimeError(f"BotBrain Chat auth failed at {self.settings.url}")

        user = whoami["user"]
        self._bot_user_id = str(user.get("id", ""))
        self._bot_handle = str(user.get("handle", "")).strip()
        self._bot_display_name = str(user.get("display_name", "")).strip() or self._bot_handle
        await self._refresh_caches()

        boot = await self._api("GET", "/v1/bootstrap")
        if isinstance(boot, dict) and boot.get("latest_event_seq") is not None:
            try:
                self._last_event_seq = int(boot["latest_event_seq"])
            except (TypeError, ValueError):
                pass

        self.logger.info(
            "BotBrain Chat authenticated as @{} ({}) on {} (seq={})",
            self._bot_handle,
            self._bot_display_name,
            self.settings.url,
            self._last_event_seq,
        )

        delay = 2.0
        while self._running and not self._stop_event.is_set():
            try:
                ws_url = self._build_ws_url()
                async with self._session.ws_connect(ws_url, headers=self._ws_headers(), heartbeat=25.0) as ws:
                    self._ws = ws
                    delay = 2.0
                    await ws.send_json(build_ws_hello_frame(BBCHAT_CLIENT_ID, self._installation_id))
                    self.logger.info("BotBrain Chat WebSocket live for @{}", self._bot_handle)
                    async for raw_msg in ws:
                        if not self._running:
                            break
                        if raw_msg.type == aiohttp.WSMsgType.TEXT:
                            try:
                                frame = json.loads(raw_msg.data)
                            except Exception:
                                continue
                            if frame.get("type") != "event":
                                continue
                            seq = frame.get("seq")
                            if isinstance(seq, int) and seq > 0:
                                self._last_event_seq = max(self._last_event_seq or 0, seq)
                            et = frame.get("event_type")
                            payload = frame.get("payload") or {}
                            if et == "channel_upserted" and isinstance(payload.get("channel"), dict):
                                ch = payload["channel"]
                                if ch.get("id"):
                                    self._channels_cache[str(ch["id"])] = ch
                            elif et == "user_updated" and isinstance(payload.get("user"), dict):
                                u = payload["user"]
                                if u.get("id"):
                                    self._users_cache[str(u["id"])] = u
                            elif et == "typing_started" and payload.get("channel_id") and payload.get("user_id"):
                                self._record_peer_typing(
                                    str(payload["channel_id"]),
                                    str(payload["thread_root_id"]) if payload.get("thread_root_id") else None,
                                    str(payload["user_id"]),
                                )
                            elif et == "message_created" and isinstance(payload.get("message"), dict):
                                asyncio.create_task(
                                    self._handle_inbound_message(payload["message"])
                                )
                        elif raw_msg.type in (
                            aiohttp.WSMsgType.CLOSE,
                            aiohttp.WSMsgType.CLOSED,
                            aiohttp.WSMsgType.ERROR,
                        ):
                            break
            except asyncio.CancelledError:
                break
            except Exception as exc:
                if not self._running:
                    break
                self.logger.warning(
                    "BotBrain Chat WS disconnected ({}) — reconnecting in {:.1f}s", exc, delay
                )
            finally:
                self._ws = None

            if not self._running:
                break
            jitter = random.uniform(0, 0.5)
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=delay + jitter)
            except asyncio.TimeoutError:
                pass
            delay = min(delay * 2.0, 60.0)

    async def stop(self) -> None:
        self._running = False
        self._stop_event.set()
        for entry in self._pending_batches.values():
            entry["handle"].cancel()
        self._pending_batches.clear()
        for task in self._typing_tasks.values():
            task.cancel()
        self._typing_tasks.clear()
        if self._ws is not None and not self._ws.closed:
            await self._ws.close()
        if self._session is not None and not self._session.closed:
            await self._session.close()
            self._session = None

    async def send(self, msg: OutboundMessage) -> None:
        meta = msg.metadata or {}
        thread_root_id = meta.get("thread_root_id") or None
        bucket = str(thread_root_id) if thread_root_id else str(msg.chat_id)
        self._stop_typing_loop(bucket)

        text = str(msg.content or "")
        reaction, remaining = extract_reaction_directive(text)
        if reaction:
            emoji, shortcode = reaction
            target_msg_id = str(meta.get("message_id") or self._last_inbound_msg_id.get(bucket) or "")
            if target_msg_id:
                await self._api(
                    "POST",
                    f"/v1/messages/{target_msg_id}/reactions",
                    {"emoji": emoji, "shortcode": shortcode},
                )
                self.logger.info(
                    "BotBrain Chat delivered reaction {} -> {} (msg_id={})",
                    emoji,
                    msg.chat_id,
                    target_msg_id,
                )
            if not remaining or is_silent_no_reply(remaining):
                return
            text = remaining

        if is_silent_no_reply(text):
            self.logger.debug("BotBrain Chat suppressing silent NO_REPLY in {}", msg.chat_id)
            return

        if is_internal_notice(text):
            self.logger.warning(
                "BotBrain Chat suppressing internal health/provider notice in {}: {}",
                msg.chat_id,
                text.strip().splitlines()[0][:140],
            )
            return

        payload = {
            "body": markdown_to_richtext(text),
            "thread_root_id": str(thread_root_id) if thread_root_id else None,
            "broadcast_to_channel": False,
            "client_mutation_id": str(uuid.uuid4()),
            "attachments": [],
        }
        saved = await self._api("POST", f"/v1/channels/{msg.chat_id}/messages", payload)
        if isinstance(saved, dict) and saved.get("id"):
            bucket = str(thread_root_id) if thread_root_id else str(msg.chat_id)
            now = time.monotonic()
            recent = [t for t in self._unmentioned_reply_times.get(bucket, []) if now - t < 60.0]
            recent.append(now)
            self._unmentioned_reply_times[bucket] = recent
            self._last_room_activity[bucket] = now
            self._last_spoke_at[bucket] = now
            if thread_root_id:
                self._participated_threads.add(str(thread_root_id))
            self.logger.info(
                "BotBrain Chat delivered reply -> {} (msg_id={})", msg.chat_id, saved["id"]
            )
