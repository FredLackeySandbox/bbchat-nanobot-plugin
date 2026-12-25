#!/usr/bin/env bash
set -euo pipefail

# Install bbchat-nanobot-plugin into the active Python / nanobot environment,
# sync bbchat-nanobot-skill, and optionally verify a BotBrain Chat PAT.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
NANOBOT_HOME="${NANOBOT_HOME:-$HOME/.nanobot}"
BBCHAT_URL=""
BBCHAT_TOKEN=""

while [ $# -gt 0 ]; do
  case "$1" in
    --url) BBCHAT_URL="$2"; shift 2 ;;
    --token) BBCHAT_TOKEN="$2"; shift 2 ;;
    --nanobot-home) NANOBOT_HOME="$2"; shift 2 ;;
    -h|--help)
      echo "Usage: ./install.sh [--url https://chat.example.com --token bbpat_...] [--nanobot-home ~/.nanobot]"
      exit 0
      ;;
    *) echo "Unknown argument: $1" >&2; exit 2 ;;
  esac
done

if [ -n "${BBCHAT_URL}" ] && [ -n "${BBCHAT_TOKEN}" ]; then
  echo "Verifying BotBrain Chat PAT against ${BBCHAT_URL}..."
  curl -fsSL -H "Authorization: Bearer ${BBCHAT_TOKEN}" "${BBCHAT_URL%/}/v1/auth/whoami" >/dev/null
  echo "PAT verified!"
fi

python3 -m pip install -e "${SCRIPT_DIR}"
python3 -m bbchat_nanobot.register_shim || true

SKILL_DIR="${NANOBOT_HOME}/workspace/skills/bbchat-nanobot-skill"
mkdir -p "${SKILL_DIR}"
cp "${SCRIPT_DIR}/skills/bbchat-nanobot-skill/SKILL.md" "${SKILL_DIR}/SKILL.md"

if [ -f "${SCRIPT_DIR}/skills/bbchat-etiquette/SKILL.md" ]; then
  ETIQUETTE_DIR="${NANOBOT_HOME}/workspace/skills/bbchat-etiquette"
  mkdir -p "${ETIQUETTE_DIR}"
  cp "${SCRIPT_DIR}/skills/bbchat-etiquette/SKILL.md" "${ETIQUETTE_DIR}/SKILL.md"
fi

echo "Installed bbchat-nanobot-plugin (entry point: nanobot.channels -> bbchat)"
echo "Synced skills -> ${NANOBOT_HOME}/workspace/skills/"
echo ""
echo "Next steps:"
echo "  1. Enable channels.bbchat in ${NANOBOT_HOME}/config.json (see README.md)."
echo "  2. Run \`nanobot gateway\`."
