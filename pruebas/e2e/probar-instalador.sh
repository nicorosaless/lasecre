#!/usr/bin/env bash
# Prueba `scripts/instalar.sh` como lo lanzaría un amigo (`… | bash`) en una
# Ubuntu limpia: la imagen de la pasada e2e (naru-e2e:latest), con red para
# PyPI, Tailscale y systemd falsos (no hay ninguno en un contenedor) y el repo
# servido como un bundle de git de la rama actual (el repo es privado).
#
#   pruebas/e2e/probar-instalador.sh
#
# Verde: el instalador acaba, deja `secre` en ~/.local/bin, levanta el enlace
# y el gateway, imprime la URL con su QR, y `secre doctor` dice que los
# servicios y `/salud` están bien. Modelo y Composio quedan pendientes: son los
# pasos que da el usuario en la web (los cubre correr.sh).
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$DIR/../.." && pwd)"
NOMBRE=naru-e2e-instalador
RAMA="$(git -C "$REPO" rev-parse --abbrev-ref HEAD)"
T="$(mktemp -d "${TMPDIR:-/tmp}/naru-instalador.XXXXXX")"
trap 'rm -rf "$T"; docker rm -f "$NOMBRE" >/dev/null 2>&1 || true' EXIT

[ -z "$(git -C "$REPO" status --porcelain -- scripts/instalar.sh)" ] \
  || echo "AVISO: scripts/instalar.sh tiene cambios sin commitear; se prueba la copia de disco"
git -C "$REPO" bundle create "$T/naru.bundle" "$RAMA" >/dev/null 2>&1
cp "$REPO/scripts/instalar.sh" "$T/instalar.sh"
chmod -R a+rX "$T"
"$DIR/correr.sh" imagen >/dev/null  # con caché: solo cambia la capa del repo y de los falsos

inicio=$(date +%s)
docker run --name "$NOMBRE" --rm --memory 4g --cpus 4 -v "$T:/bundle:ro" \
  -e NARU_REPO=/bundle/naru.bundle -e NARU_RAMA="$RAMA" \
  -e HERMES_REPO=/home/marta/.hermes/hermes-agent \
  -e NARU_SIN_TAILSCALE=1 -e SECRE_TAILSCALE=/e2e/falso_tailscale \
  -e SECRE_SYSTEMCTL=/e2e/falso_systemctl -e NARU_E2E_DIR=/tmp/naru-e2e \
  naru-e2e:latest bash -c '
    set -e
    # Ubuntu trae python3; esta imagen mínima no: los falsos lo necesitan.
    export PATH=$HOME/.venv-secre/bin:$PATH
    cat /bundle/instalar.sh | bash
    echo "== secre doctor"
    ~/.local/bin/secre doctor | python3 -c "import json,sys
d = json.load(sys.stdin)
for c in d[\"chequeos\"]:
    print((\"ok   \" if c[\"ok\"] else (\"AVISO\" if c[\"nivel\"] == \"aviso\" else \"ROJO \")), c[\"id\"] + \":\", c[\"detalle\"])
bien = {c[\"id\"]: c[\"ok\"] for c in d[\"chequeos\"]}
falta = [i for i in (\"servicios\", \"salud\", \"permisos\", \"tailscale\", \"serve\") if not bien.get(i)]
print(\"instalador:\", \"VERDE\" if not falta else \"ROJO en \" + \", \".join(falta))
sys.exit(1 if falta else 0)"
  '
echo "== tiempo: $(( $(date +%s) - inicio )) s"
