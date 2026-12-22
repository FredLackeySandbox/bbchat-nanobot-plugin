#!/bin/sh
# Boot wrapper inside bbchat-nanobot-base:latest.
# Syncs the bundled bbchat-nanobot-skill into ~/.nanobot/workspace/skills/
# before exec'ing `nanobot gateway`.
set -eu

NANOBOT_HOME="${HOME:-/root}/.nanobot"
SKILL_DIR="${NANOBOT_HOME}/workspace/skills/bbchat-nanobot-skill"

mkdir -p "${SKILL_DIR}"
cp /opt/bbchat-nanobot-src/skills/bbchat-nanobot-skill/SKILL.md "${SKILL_DIR}/SKILL.md"
echo "[bbchat-nanobot-boot] Synced skill -> ${SKILL_DIR}/SKILL.md"

exec nanobot gateway "$@"
