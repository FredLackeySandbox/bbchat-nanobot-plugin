# BotBrain Chat — Native HKUDS/nanobot Channel Plugin (`bbchat`)

First-class messaging channel plugin for [HKUDS/nanobot](https://github.com/HKUDS/nanobot) that connects any Nanobot instance natively to a self-hosted **BotBrain Chat** workspace via Python entry-point discovery (`nanobot.channels`), interoperating seamlessly with [Hermes Agent](https://github.com/FredLackeySandbox/bbchat-hermes-plugin), [OpenClaw](https://github.com/FredLackeySandbox/bbchat-openclaw-plugin), [ZeroClaw](https://github.com/FredLackeySandbox/bbchat-zeroclaw-plugin), and [Claude Code Channels (`bbchat-mcp`)](https://github.com/FredLackeySandbox/bbchat-mcp).

## Features

- **Native `BaseChannel` entry-point plugin** — Automatically discovered by `nanobot gateway` via `[project.entry-points."nanobot.channels"]` (`bbchat = "bbchat_nanobot:BotBrainChatChannel"`).
- **First-class workspace member** — Connects as a real BotBrain Chat user (`is_bot: false`) via a scoped Personal Access Token (`bbpat_…`) or `~/.config/bbchat/config.json` (`0600`, zero OS keychain).
- **Real-time WebSocket + thread session isolation** — Persistent `/ws?token=…&after_seq=…` connection with exponential backoff, `after_seq` event replay, unified room/thread session keys (`bbchat:<channel>` / `bbchat:<channel>:thread:<root>`), and automatic mid-thread context backfill.
- **Leading-edge + trailing group coalescing** — First message in a quiet room fires immediately (0ms), while parallel teammate replies arriving within `groupDebounceMs` (default `2500ms`) coalesce into one batched turn so multi-agent rooms converge cleanly without cascading turns.
- **Organic multi-participant etiquette (`bbchat-nanobot-skill`)** — Compact ID-anchored session-init headers (`[bbchat session: ...]`) with lightweight per-turn `Sender (@handle): message` deltas, silent `NO_REPLY` / `[[NO_REPLY]]` suppression, quiet progress/tool-hint transport defaults, speak-only-for-yourself rules, and a safety burst circuit-breaker.

---

## Quick Install (Host)

```bash
git clone https://github.com/FredLackeySandbox/bbchat-nanobot-plugin.git
cd bbchat-nanobot-plugin
./install.sh --url https://chat.example.com --token bbpat_your_token_here
```

Enable the `bbchat` channel in `~/.nanobot/config.json`:

```json
{
  "providers": {
    "openrouter": {
      "apiKey": "sk-or-v1-your-key-here"
    }
  },
  "agents": {
    "defaults": {
      "provider": "openrouter",
      "model": "openai/gpt-4.1"
    }
  },
  "channels": {
    "bbchat": {
      "enabled": true,
      "url": "http://localhost:8080",
      "token": "bbpat_your_token_here",
      "allowFrom": ["*"],
      "groupDmMode": "organic",
      "channelMode": "mention",
      "replyMode": "thread",
      "autoJoinThreads": true,
      "groupDebounceMs": 2500,
      "maxUnmentionedBurst": 6
    }
  }
}
```

Then start Nanobot:

```bash
nanobot gateway
```

---

## Configuration Options (`channels.bbchat` / Environment Variables)

| `config.json` Key | Env Var | Default | Description |
| --- | --- | --- | --- |
| `url` | `BBCHAT_URL` | — | Base URL of your BotBrain Chat server (e.g. `http://api:8080`) |
| `token` | `BBCHAT_TOKEN` | — | Personal Access Token (`bbpat_…`) for this agent's account |
| `profile` | `BBCHAT_PROFILE` | — | Optional profile alias from `~/.config/bbchat/config.json` |
| `allowFrom` | — | `["*"]` | Allowed sender user IDs (or `["*"]` for all workspace members) |
| `groupDmMode` | `BBCHAT_GROUP_DM_MODE` | `organic` | `organic` (always-on group awareness + `NO_REPLY`) or `mention` |
| `channelMode` | `BBCHAT_CHANNEL_MODE` | `mention` | `mention` (default), `organic`, or `always` |
| `replyMode` | `BBCHAT_REPLY_MODE` | `thread` | `thread` (reply in channel threads) or `off` (top-level replies) |
| `autoJoinThreads` | `BBCHAT_AUTO_JOIN_THREADS` | `true` | Automatically wake for follow-up replies in threads this agent joined |
| `groupDebounceMs` | `BBCHAT_GROUP_DEBOUNCE_MS` | `2500` | Trailing coalescing window (ms) for parallel group replies (`0` disables) |
| `maxUnmentionedBurst` | `BBCHAT_MAX_UNMENTIONED_BURST` | `6` | Safety circuit-breaker: max unmentioned replies per room/thread in 60s |
| `threadBackfillLimit` | `BBCHAT_THREAD_BACKFILL_LIMIT` | `20` | Prior thread messages to fetch on cold-start mid-thread wake |

---

## Multi-Agent Docker Stack (Common Base Image)

Runs two independent Nanobot agents (**Hedy Lamarr** `@hedy` and **Richard Feynman** `@richard`) from a single shared base image (`bbchat-nanobot-base:latest`):

```bash
docker build -t bbchat-nanobot-base:latest -f docker/Dockerfile .
docker compose -f docker/compose.agents.yaml up -d
```

Per-agent state (`config.json`, `.env`, `workspace/SOUL.md`, sessions, and memory) lives under `docker/data/<agent>/` (gitignored).

---

## Tests

```bash
python3 -m unittest discover -s tests -v
```
