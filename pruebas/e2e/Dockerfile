# Una máquina Linux limpia para la pasada e2e de Naru (pruebas/e2e/correr.sh).
# El contexto lo prepara correr.sh: hermes/ (Hermes en 802c0e3d), repo/ (este
# worktree), e2e/ (los falsos y el cliente) y el binario de uv.
FROM ubuntu:24.04
LABEL naru-e2e=1
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
 && apt-get install -y --no-install-recommends git curl ca-certificates tzdata \
 && rm -rf /var/lib/apt/lists/*
COPY uv /usr/local/bin/uv
RUN useradd -m -s /bin/bash marta
USER marta
ENV HOME=/home/marta UV_CACHE_DIR=/tmp/uv-cache UV_PYTHON_PREFERENCE=only-managed
RUN mkdir -p /home/marta/.hermes /home/marta/src
# Hermes primero: es lo lento y no cambia entre pasadas.
COPY --chown=marta:marta hermes /home/marta/.hermes/hermes-agent
RUN cd /home/marta/.hermes/hermes-agent \
 && uv venv -q --python 3.11 venv \
 && uv pip install -q --python venv/bin/python -e '.[mcp]' 'aiohttp==3.14.1' \
 && uv venv -q --python 3.11 /home/marta/.venv-secre \
 && rm -rf /tmp/uv-cache
COPY --chown=marta:marta repo /home/marta/src/secretaria-upc
COPY --chown=marta:marta e2e /e2e
CMD ["/e2e/correr-dentro.sh"]
