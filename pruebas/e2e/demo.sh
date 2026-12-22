#!/usr/bin/env bash
# Una instancia de demo para el simulador: la misma imagen que la pasada e2e
# (modelo y Composio falsos), pero con red, sin borrarse al acabar y con el
# enlace publicado solo en 127.0.0.1:${NARU_DEMO_PUERTO:-18649} del host.
#
#   NARU_DEMO_DUENO=<login de Tailscale> [NARU_DEMO_URL=https://…] [NARU_DEMO_HISTORIAL=400] \
#     pruebas/e2e/demo.sh
#   pruebas/e2e/demo.sh codigo [nombre]     otra oferta de emparejamiento (10 min, un uso)
#   pruebas/e2e/demo.sh historial [--mensajes N] [--borrar]   precarga (o quita) un chat largo
#   pruebas/e2e/demo.sh logs                los logs de dentro (gateway, enlace, modelo)
#   pruebas/e2e/demo.sh parar
#
# Cómo publicarlo y emparejar el simulador: pruebas/e2e/README.md.
#
# El dueño de `instancia.toml` es NARU_DEMO_DUENO: lo que llegue por
# `tailscale serve` con ese login pasa; con otro, 403. Este script no toca
# `tailscale serve`: lo publica quien conduce la demo (ver la línea final).
set -euo pipefail

NOMBRE=naru-e2e-demo
PUERTO="${NARU_DEMO_PUERTO:-18649}"
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

case "${1:-}" in
  parar)
    docker rm -f "$NOMBRE" >/dev/null 2>&1 && echo "demo parada ($NOMBRE borrado)" \
      || echo "no había demo en marcha"
    exit 0 ;;
  codigo|historial)
    docker ps --format '{{.Names}}' | grep -qx "$NOMBRE" \
      || { echo "no hay demo en marcha ($NOMBRE)" >&2; exit 1; }
    exec docker exec "$NOMBRE" bash /e2e/demo-dentro.sh "$@" ;;
  logs)
    exec docker exec "$NOMBRE" bash -c 'tail -n 40 /tmp/naru-e2e/*.log' ;;
  "") ;;
  *) sed -n '2,13p' "$0"; exit 2 ;;
esac
if [[ -z "${NARU_DEMO_DUENO:-}" ]]; then
  echo "falta NARU_DEMO_DUENO (el login de Tailscale del dueño)" >&2; exit 2
fi
if docker ps -a --format '{{.Names}}' | grep -qx "$NOMBRE"; then
  echo "ya hay una demo ($NOMBRE): pruebas/e2e/demo.sh parar" >&2; exit 1
fi
# Solo cuenta 127.0.0.1 o comodín: `tailscale serve --https=$PUERTO` escucha en la IP
# del tailnet con el mismo número y puede seguir publicado entre demos.
if ss -ltnH "sport = :$PUERTO" | awk '{print $4}' | grep -qE '^(127\.0\.0\.1|0\.0\.0\.0|\*|\[::\]|\[::1\]):'; then
  echo "el puerto $PUERTO del host ya está ocupado (NARU_DEMO_PUERTO=…)" >&2; exit 1
fi
if [[ -z "${NARU_DEMO_URL:-}" ]]; then
  dns="$(tailscale status --json 2>/dev/null | python3 -c \
    'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))' 2>/dev/null || true)"
  NARU_DEMO_URL="https://${dns:-localhost}:$PUERTO"
fi

"$DIR/correr.sh" imagen
echo "== arrancando $NOMBRE (127.0.0.1:$PUERTO → enlace)"
# --init: el último proceso del contenedor es `sleep infinity`, que no recoge a los
# hijos muertos; sin un init, un gateway reiniciado se queda zombi y no vuelve.
docker run -d --init --name "$NOMBRE" --memory 4g --cpus 4 \
  -p "127.0.0.1:$PUERTO:8650" \
  -e NARU_E2E_MODO=demo -e NARU_DEMO_DUENO -e NARU_DEMO_URL="$NARU_DEMO_URL" \
  -e NARU_DEMO_HISTORIAL="${NARU_DEMO_HISTORIAL:-}" \
  naru-e2e:latest >/dev/null

for _ in $(seq 1 240); do
  docker logs "$NOMBRE" 2>&1 | grep -q '^== demo lista ==' && break
  docker ps --format '{{.Names}}' | grep -qx "$NOMBRE" || break
  sleep 0.5
done
if ! docker logs "$NOMBRE" 2>&1 | grep -q '^== demo lista =='; then
  docker logs "$NOMBRE" 2>&1 | tail -30
  echo "la demo no llegó a la oferta; pruebas/e2e/demo.sh parar" >&2; exit 1
fi
docker logs "$NOMBRE" 2>&1 | sed -n '/^== secre doctor ==/,/^== demo lista ==/p'
echo
echo "salud: $(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PUERTO/salud") (GET /salud por 127.0.0.1:$PUERTO)"
echo "para publicarlo en el tailnet (no lo hace este script):"
echo "  tailscale serve --bg --https=$PUERTO http://127.0.0.1:$PUERTO"
echo "código nuevo:   pruebas/e2e/demo.sh codigo"
echo "chat largo:     pruebas/e2e/demo.sh historial --mensajes 400"
echo "para pararlo:   pruebas/e2e/demo.sh parar"
