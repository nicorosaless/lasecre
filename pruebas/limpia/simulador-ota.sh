#!/usr/bin/env bash
# Hito 4 de docs/lasecre/plan-instalar.md: la app (build Release en el simulador del Mac, $IOS_MAC)
# contra un ordenador limpio, y su OTA. El simulador se maneja con agent-device desde el agente
# (`device_open`); esto prepara todo lo demás:
#
#   pruebas/limpia/simulador-ota.sh arrancar <dist de expo export> <huella>
#       - contenedor limpio con la secre instalada desde el canal estable: 0.9.1, API 1;
#       - un reenvío 127.0.0.1:18649 → su enlace, y túneles SSH inversos al Mac
#         (Mac:18649 → enlace; Mac:18777 → servidor OTA), así el simulador los ve en su
#         127.0.0.1 sin exponer nada fuera;
#       - el servidor OTA de prueba (pruebas/ota-local/servidor.py) con ese export;
#       - imprime el enlace de emparejar (secre://emparejar?u=http://127.0.0.1:18649&c=…).
#   pruebas/limpia/simulador-ota.sh api2
#       publica 0.9.2 con `version_api.API = 2` en el canal estable (lo que «Actualizar el
#       ordenador» instalará).
#   pruebas/limpia/simulador-ota.sh estado | log-ota | parar
#
# Estado y claves de usar y tirar en /tmp/lasecre-simota (se borra con `parar`).
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

C=lasecre-limpia-simulador
T=/tmp/lasecre-simota
SRV="$T/srv"
PUB="$SRV/versiones"
MAC="${IOS_MAC:-$(python3 -I -c 'import json,sys;print(json.load(open(sys.argv[1])).get("mac_ssh") or "")' \
  "$LIMPIA_REPO/config/legado-autor.json" 2>/dev/null || true)}"
orden="${1:-}"

publicar() { # publicar <arbol> <versión> <secuencia>
  "$LIMPIA_REPO/scripts/lasecre-publicar" --canal estable --clave "$T/clave" --salida "$PUB" \
    --arbol "$1" --version "$2" --secuencia "$3" --commit "$(printf '%040d' "$3")" >/dev/null
  chmod -R a+rX "$SRV"
}

case "$orden" in
arrancar)
  dist="${2:?falta el dist de expo export}"; huella="${3:?falta la huella}"
  rm -rf "$T"; mkdir -p "$PUB"
  ssh-keygen -q -t ed25519 -N "" -C lasecre-prueba -f "$T/clave"
  "$LIMPIA_REPO/scripts/lasecre-publicar" firmante "$T/clave.pub" >"$SRV/firmantes"
  mkdir -p "$T/base"
  git -C "$LIMPIA_REPO" ls-files -co --exclude-standard -z \
    | grep -zv -E '^(movil|mac|voz|ios|docs|evals|rl|web)/' \
    | (cd "$LIMPIA_REPO" && xargs -0 tar -cf - --no-recursion 2>/dev/null) | tar -xf - -C "$T/base"
  publicar "$T/base" 0.9.1 1
  cp "$LIMPIA_REPO/scripts/instalar.sh" "$LIMPIA_REPO/pruebas/e2e/falso_tailscale" "$SRV/"
  chmod -R a+rX "$SRV"
  imagen
  borrar "$C"
  LIMPIA_DOCKER_EXTRA="-p 127.0.0.1:18649:18649" arrancar "$C" "$SRV"
  docker exec "$C" systemd-run --quiet --unit srv-versiones python3 -m http.server --bind 127.0.0.1 --directory /srv 8000
  marta "$C" "mkdir -p ~/.cache/falso-tailscale; curl -fsSL http://127.0.0.1:8000/instalar.sh | \
    env LASECRE_FUENTE=http://127.0.0.1:8000/versiones/ LASECRE_CANAL=estable LASECRE_FIRMANTES=/srv/firmantes \
    LASECRE_SIN_TAILSCALE=1 SECRE_TAILSCALE=/srv/falso_tailscale NARU_E2E_DIR=/home/marta/.cache/falso-tailscale bash" \
    >"$T/instalar.log" 2>&1 || { tail -20 "$T/instalar.log"; exit 1; }
  marta "$C" 'mkdir -p ~/.config/systemd/user/lasecre-actualizar.service.d && cat > ~/.config/systemd/user/lasecre-actualizar.service.d/prueba.conf <<EOF
[Service]
Environment=SECRE_TAILSCALE=/srv/falso_tailscale NARU_E2E_DIR=/home/marta/.cache/falso-tailscale
Environment=LASECRE_ARRANQUE_S=45 LASECRE_VENTANA_S=20
EOF
systemctl --user daemon-reload'
  # El enlace escucha en 127.0.0.1 del contenedor: un reenvío en 0.0.0.0:18649 para el -p de docker.
  docker exec "$C" systemd-run --quiet --unit reenvio-enlace -p Restart=always python3 -c '
import socket, threading
s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(("0.0.0.0", 18649)); s.listen(64)
def bombear(a, b):
    try:
        while (d := a.recv(65536)): b.sendall(d)
    except OSError: pass
    finally:
        for x in (a, b):
            try: x.shutdown(socket.SHUT_RDWR)
            except OSError: pass
while True:
    c, _ = s.accept()
    try:
        e = socket.create_connection(("127.0.0.1", 8649), timeout=5)
    except OSError:  # el enlace se está reiniciando (una actualización): esta conexión no, las siguientes sí
        c.close()
        continue
    e.settimeout(None)
    threading.Thread(target=bombear, args=(c, e), daemon=True).start()
    threading.Thread(target=bombear, args=(e, c), daemon=True).start()'
  nohup python3 -I "$LIMPIA_REPO/pruebas/ota-local/servidor.py" --dist "$dist" --huella "$huella" \
    >"$T/ota.log" 2>&1 &
  echo $! >"$T/ota.pid"
  nohup ssh -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 \
    -R 127.0.0.1:18649:127.0.0.1:18649 -R 127.0.0.1:18777:127.0.0.1:18777 "${MAC:?pon IOS_MAC=<host ssh del Mac>}" >"$T/tunel.log" 2>&1 &
  echo $! >"$T/tunel.pid"
  sleep 3
  kill -0 "$(cat "$T/tunel.pid")" || { cat "$T/tunel.log"; exit 1; }
  curl -fsS http://127.0.0.1:18649/salud >/dev/null && echo "enlace: responde en 127.0.0.1:18649"
  codigo="$(marta "$C" 'env SECRE_TAILSCALE=/srv/falso_tailscale NARU_E2E_DIR=/home/marta/.cache/falso-tailscale secre setup emparejar --nombre simulador' \
    | python3 -c 'import json,sys,re
d = json.loads(sys.stdin.read().strip().splitlines()[-1])
t = json.dumps(d)
m = re.search(r"[?&]c=([^&\"]+)", t)
print(m.group(1) if m else "")')"
  echo "EMPAREJAR=secre://emparejar?u=http://127.0.0.1:18649&c=$codigo"
  ;;
api2)
  rm -rf "$T/v2"; cp -a "$T/base" "$T/v2"
  sed -i 's/^API = 1$/API = 2/' "$T/v2/lasecre/version_api.py"
  grep -q '^API = 2$' "$T/v2/lasecre/version_api.py"
  publicar "$T/v2" 0.9.2 2
  echo "publicada 0.9.2 (API 2) en estable"
  ;;
estado)
  curl -fsS http://127.0.0.1:18649/salud; echo
  marta "$C" 'readlink ~/.local/share/lasecre/actual; secre actualizar 2>/dev/null | tail -1' ;;
log-ota) cat "$T/ota.log" ;;
parar)
  for f in ota tunel; do [ -f "$T/$f.pid" ] && kill "$(cat "$T/$f.pid")" 2>/dev/null || true; done
  borrar "$C"
  rm -rf "$T"
  echo parado ;;
*) echo "uso: simulador-ota.sh arrancar <dist> <huella> | api2 | estado | log-ota | parar" >&2; exit 2 ;;
esac
