#!/bin/sh
# Boot wrapper inside bbchat-nanobot-base:latest.
# Syncs the bundled bbchat-nanobot-skill into ~/.nanobot/workspace/skills/
# before exec'ing `nanobot gateway`.
set -eu

NANOBOT_HOME="${HOME:-/root}/.nanobot"

for SKILL_NAME in bbchat-nanobot-skill bbchat-etiquette; do
  if [ -f "/opt/bbchat-nanobot-src/skills/${SKILL_NAME}/SKILL.md" ]; then
    SKILL_DIR="${NANOBOT_HOME}/workspace/skills/${SKILL_NAME}"
    mkdir -p "${SKILL_DIR}"
    cp "/opt/bbchat-nanobot-src/skills/${SKILL_NAME}/SKILL.md" "${SKILL_DIR}/SKILL.md"
    echo "[bbchat-nanobot-boot] Synced skill -> ${SKILL_DIR}/SKILL.md"
  fi
done

exec nanobot gateway "$@"
