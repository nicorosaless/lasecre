#!/usr/bin/env bash
# La pasada e2e de Naru en un contenedor desechable: build → arrancar (sin
# red) → `secre setup …` con los falsos → `secre doctor` → cliente_app.py →
# resultado y limpieza. Deja la imagen `naru-e2e:latest`.
# `correr.sh imagen`: solo el build (lo usa demo.sh).
#
# Hermes sale de ~/.hermes/hermes-agent (clon local, sin depender de GitHub) en
# el commit fijado; las dependencias de Python y el CPython 3.11 de uv se bajan
# solo en el build. La pasada corre con `--network none`.
set -euo pipefail

COMMIT_HERMES=802c0e3d
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
HERMES_ORIGEN="${HERMES_ORIGEN:-$HOME/.hermes/hermes-agent}"
NOMBRE=naru-e2e-pasada
inicio=$(date +%s)
ctx="$(mktemp -d /tmp/naru-e2e-ctx.XXXXXX)"
limpiar() {
  docker rm -f "$NOMBRE" >/dev/null 2>&1 || true
  rm -rf "$ctx"
  # Solo las capas colgadas de pasadas anteriores de esta imagen.
  docker image prune -f --filter label=naru-e2e=1 >/dev/null 2>&1 || true
}
trap limpiar EXIT

echo "== contexto ($ctx)"
git clone -q --no-hardlinks --depth 1 "file://$HERMES_ORIGEN" "$ctx/hermes" 2>/dev/null \
  || git clone -q --no-hardlinks "$HERMES_ORIGEN" "$ctx/hermes"
git -C "$ctx/hermes" rev-parse --short=8 HEAD | grep -q "^$COMMIT_HERMES" \
  || git -C "$ctx/hermes" checkout -q "$COMMIT_HERMES"
echo "hermes en $(git -C "$ctx/hermes" rev-parse --short=8 HEAD)"
mkdir -p "$ctx/repo"
# El worktree tal cual (también lo no commiteado de otros agentes), sin lo pesado
# ni la capa de la instancia del autor (config/instancia: WhatsApp, crons y unidades
# de su caja). Un ordenador de prueba es una instancia nueva, como el árbol público
# que instala pruebas/limpia/escaner.sh.
git -C "$REPO" ls-files -co --exclude-standard -z \
  | grep -zv -E '^(movil|mac|voz|ios|docs|config/instancia)/' \
  | (cd "$REPO" && xargs -0 tar -cf - --no-recursion 2>/dev/null) | tar -xf - -C "$ctx/repo"
cp -r "$REPO/pruebas/e2e" "$ctx/e2e"
cp "$(command -v uv)" "$ctx/uv"

echo "== build"
nice -n 15 docker build -q -t naru-e2e:latest -f "$REPO/pruebas/e2e/Dockerfile" "$ctx" >/dev/null
echo "imagen naru-e2e:latest ($(docker image inspect -f '{{.Size}}' naru-e2e:latest | awk '{printf "%.0f MB", $1/1e6}'))"
build=$(( $(date +%s) - inicio ))
[[ "${1:-}" == imagen ]] && exit 0

echo "== pasada (sin red, 4 GB, 4 CPU)"
set +e
docker run --init --name "$NOMBRE" --rm --network none --memory 4g --cpus 4 naru-e2e:latest
rc=$?
set -e
total=$(( $(date +%s) - inicio ))
echo "== tiempo: build ${build} s, total ${total} s; salida $rc"
exit $rc
