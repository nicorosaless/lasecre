#!/usr/bin/env bash
# Dentro del contenedor de la demo (lo llama pruebas/e2e/demo.sh con `docker exec`):
#
#   demo-dentro.sh codigo [nombre]      una oferta de emparejamiento nueva (enlace, código, QR)
#   demo-dentro.sh historial [args…]    precargar_historial.py contra el estado de la demo
#
# El entorno es el de correr-dentro.sh (mismo perfil, estado y falsos).
set -euo pipefail
export HOME=/home/marta
REPO=$HOME/src/secretaria-upc
E2E=/e2e
PY=$HOME/.venv-secre/bin/python
export PATH=$HOME/.venv-secre/bin:$PATH PYTHONPATH=$REPO
export SECRE_PERFIL=$HOME/.hermes/profiles/secre
export SECRETARIA_RAIZ_ESTADO=$HOME/.local/state/secre
export SECRE_TAILSCALE=$E2E/falso_tailscale SECRE_SYSTEMCTL=$E2E/falso_systemctl
export SECRE_COMPOSIO_URL=http://127.0.0.1:8598 SECRE_HERMES=$HOME/.hermes/hermes-agent/venv
export SECRE_PUERTO_ENLACE=8649 NARU_E2E_DIR=/tmp/naru-e2e

case "${1:-}" in
  codigo)
    "$PY" -m lasecre.cli setup emparejar --nombre "${2:-iPhone (simulador)}" 2>&1 | tail -1 | "$PY" -c '
import json, sys
d = json.loads(sys.stdin.read())
if not d.get("enlace"):
    print("no hay oferta:", json.dumps(d, ensure_ascii=False)[:400]); sys.exit(1)
print("dueño:  ", sys.argv[1])
print("url:    ", d.get("url"))
print("enlace: ", d.get("enlace"))
print("código: ", d.get("codigo_corto"), "(caduca", str(d.get("caduca")) + ")")
print(d.get("qr") or "")' "${NARU_DEMO_DUENO:-}"
    ;;
  historial)
    shift
    "$PY" "$E2E/precargar_historial.py" "$@"
    ;;
  *)
    sed -n '2,6p' "$0"; exit 2 ;;
esac
