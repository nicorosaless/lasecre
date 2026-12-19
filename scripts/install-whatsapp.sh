#!/usr/bin/env bash
# Compila mcp-whatsapp (lector de WhatsApp de la secre) en ~/.local/opt.
# Idempotente y sin sudo: instala Go en ~/.local/opt/go si falta, clona la
# versión fijada y compila. Lo llama install-profile.sh si falta el binario.
set -euo pipefail

VERSION="${MCP_WHATSAPP_VERSION:-v0.4.0}"
OPT="$HOME/.local/opt"
DESTINO="$OPT/mcp-whatsapp"
GO="$OPT/go/bin/go"

if [[ -x "$DESTINO/bin/whatsapp-mcp" ]] && [[ "$(git -C "$DESTINO" describe --tags 2>/dev/null)" == "$VERSION" ]]; then
  echo "mcp-whatsapp $VERSION ya está compilado"
  exit 0
fi

if [[ ! -x "$GO" ]]; then
  version_go="$(curl -sf "https://go.dev/VERSION?m=text" | head -1)"
  descarga="$(mktemp -d)"
  trap 'rm -rf "$descarga"' EXIT
  curl -sfL -o "$descarga/go.tgz" "https://go.dev/dl/$version_go.linux-amd64.tar.gz"
  esperado="$(curl -sf "https://go.dev/dl/?mode=json" | python3 -I -c "
import json, sys
for r in json.load(sys.stdin):
    for f in r['files']:
        if f['filename'] == sys.argv[1]:
            print(f['sha256'])" "$version_go.linux-amd64.tar.gz")"
  echo "$esperado  $descarga/go.tgz" | sha256sum -c - >/dev/null
  mkdir -p "$OPT"
  tar -C "$OPT" -xzf "$descarga/go.tgz"
fi

rm -rf "$DESTINO"
git clone -q --depth 1 --branch "$VERSION" https://github.com/Sealjay/mcp-whatsapp.git "$DESTINO"
PATH="$OPT/go/bin:$PATH" GOPATH="$HOME/.cache/go" make -C "$DESTINO" build >/dev/null
echo "mcp-whatsapp $VERSION compilado en $DESTINO/bin/whatsapp-mcp"
