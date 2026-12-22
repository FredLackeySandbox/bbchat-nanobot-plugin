# Common base image for HKUDS/nanobot + native BotBrain Chat channel plugin (`bbchat`)
FROM python:3.12-slim

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONUNBUFFERED=1

RUN pip install --no-cache-dir nanobot-ai

WORKDIR /opt/bbchat-nanobot-src
COPY pyproject.toml README.md ./
COPY bbchat_nanobot ./bbchat_nanobot
COPY skills ./skills
COPY docker/boot-with-bbchat.sh /usr/local/bin/boot-with-bbchat.sh

RUN pip install --no-cache-dir --no-deps . && \
    python3 -m bbchat_nanobot.register_shim && \
    chmod +x /usr/local/bin/boot-with-bbchat.sh

ENTRYPOINT ["/usr/local/bin/boot-with-bbchat.sh"]
