#!/usr/bin/env bash
# Hito 2 de docs/lasecre/plan-instalar.md: el instalador en una Ubuntu limpia
# con systemd de verdad.
#
#   pruebas/limpia/instalador.sh [--conservar]
#
# 1. `curl … | bash` desde 0, como un amigo, con la ruta de una .p8 de usar y
#    tirar (generada dentro del contenedor). El repo va como bundle de git del
#    worktree (también lo no commiteado); Hermes sale de GitHub en su commit
#    fijado. Tailscale es el falso de pruebas/e2e: uno de verdad necesita cuenta.
# 2. `secre doctor`: verde en servicios, salud, permisos, tailscale, serve y apns
#    (modelo y Composio quedan pendientes: los pone el usuario luego).
# 3. Segunda pasada: no cambia nada (mismas unidades, misma versión, mismos PID).
# 4. Reinicio del contenedor: los servicios vuelven solos y /salud responde.
# 5. La clave no aparece en ningún log, journal ni fichero fuera de su sitio.
#
# Sale con 0 solo si todo está verde. Borra el contenedor al acabar, salvo
# con --conservar (para mirar dentro; luego: docker rm -f lasecre-limpia-instalador).
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

# LIMPIA_CONTENEDOR: otro nombre, para que dos pasadas a la vez no se pisen.
C="${LIMPIA_CONTENEDOR:-lasecre-limpia-instalador}"
CONSERVAR="${1:-}"
T="$(mktemp -d "${TMPDIR:-/tmp}/lasecre-limpia.XXXXXX")"
fin() {
  rm -rf "$T"
  [ "$CONSERVAR" = "--conservar" ] || borrar "$C"
}
trap fin EXIT
inicio=$(date +%s)

titulo "preparo (imagen, bundle del worktree, contenedor)"
imagen
RAMA="$(bundle "$T/lasecre.bundle")"
cp "$LIMPIA_REPO/scripts/instalar.sh" "$LIMPIA_REPO/pruebas/e2e/falso_tailscale" "$T/"
chmod -R a+rX "$T"
borrar "$C"
arrancar "$C" "$T"
docker exec "$C" systemd-run --quiet --unit srv-instalador \
  python3 -m http.server --bind 127.0.0.1 --directory /srv 8000
marta "$C" 'openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out ~/AuthKey_PRUEBA0001.p8 2>/dev/null && chmod 600 ~/AuthKey_PRUEBA0001.p8'
# Un trozo del cuerpo de la clave: lo que no puede salir en ningún sitio.
TROZO="$(marta "$C" 'sed -n 2p ~/AuthKey_PRUEBA0001.p8 | cut -c5-28')"
[ "${#TROZO}" -ge 20 ] || { echo "no he podido generar la clave de prueba"; exit 1; }

ENTORNO="LASECRE_FUENTE= LASECRE_REPO=/srv/lasecre.bundle LASECRE_REF=$RAMA LASECRE_SIN_TAILSCALE=1 \
SECRE_TAILSCALE=/srv/falso_tailscale NARU_E2E_DIR=/home/marta/.cache/falso-tailscale \
LASECRE_APNS_EQUIPO=TEAMPRUEBA"
mkdir_falso='mkdir -p ~/.cache/falso-tailscale'

titulo "1. curl | bash desde 0"
t0=$(date +%s)
if marta "$C" "$mkdir_falso; curl -fsSL http://127.0.0.1:8000/instalar.sh | env $ENTORNO LASECRE_APNS_P8=\$HOME/AuthKey_PRUEBA0001.p8 bash" \
    >"$T/instalar-1.log" 2>&1; then
  ok "el instalador acaba ($(( $(date +%s) - t0 )) s)"
else
  rojo "el instalador falla; últimas líneas:"
  tail -25 "$T/instalar-1.log" | sed 's/^/       /'
  exit 1
fi
sed 's/^/       /' "$T/instalar-1.log" | grep -E '→|lasecre git-|Clave APNs|https://' || true

doctor() { # doctor <etiqueta>
  marta "$C" "env SECRE_TAILSCALE=/srv/falso_tailscale NARU_E2E_DIR=/home/marta/.cache/falso-tailscale secre doctor" \
    >"$T/doctor-$1.json" || true
  python3 - "$T/doctor-$1.json" <<'EOF'
import json, sys
d = json.load(open(sys.argv[1]))
bien = {}
for c in d["chequeos"]:
    marca = "ok   " if c["ok"] else ("aviso" if c.get("nivel") == "aviso" else "ROJO ")
    print(f"       {marca} {c['id']}: {c['detalle']}")
    bien[c["id"]] = c["ok"]
falta = [i for i in ("servicios", "salud", "permisos", "tailscale", "serve", "apns") if not bien.get(i)]
print("FALTA " + " ".join(falta) if falta else "VERDE")
EOF
}

titulo "2. secre doctor"
r="$(doctor 1)"; echo "$r" | grep -v '^VERDE\|^FALTA'
case "$(echo "$r" | tail -1)" in VERDE) ok "doctor verde en lo que da el instalador" ;; *) rojo "doctor: $(echo "$r" | tail -1)" ;; esac
for u in lasecre-gateway lasecre-enlace; do
  estado="$(marta "$C" "systemctl --user is-active $u.service" || true)"
  [ "$estado" = active ] && ok "$u: active (systemd de verdad)" || rojo "$u: $estado"
done
VERSION="$(marta "$C" 'readlink ~/.local/share/lasecre/actual')"
case "$VERSION" in versiones/git-*) ok "actual → $VERSION" ;; *) rojo "actual → '$VERSION'" ;; esac
marta "$C" 'touch ~/.local/share/lasecre/actual/lasecre/x 2>/dev/null' \
  && rojo "la versión instalada se puede escribir" || ok "la versión instalada es de solo lectura"
unidades="$(marta "$C" 'cd ~/.config/systemd/user && ls lasecre-* 2>/dev/null | tr "\n" " "')"
[ "$unidades" = "lasecre-actualizar.service lasecre-actualizar.timer lasecre-enlace.service lasecre-gateway.service " ] \
  && ok "unidades: $unidades" || rojo "unidades: $unidades"
[ "$(marta "$C" 'systemctl --user is-active lasecre-actualizar.timer' || true)" = active ] \
  && ok "el timer de actualizar está puesto" || rojo "el timer de actualizar no está activo"

titulo "2b. elegir el modelo desde la web no rompe el gateway (el 203/EXEC)"
# El enlace reescribe el perfil y la unidad del gateway; antes la escribía con el
# venv de ~/.hermes/hermes-agent, que aquí no existe, y el gateway moría con 203/EXEC.
# El enlace corre por systemd: el Tailscale falso le llega por un drop-in.
marta "$C" 'mkdir -p ~/.config/systemd/user/lasecre-enlace.service.d && printf "[Service]\nEnvironment=SECRE_TAILSCALE=/srv/falso_tailscale NARU_E2E_DIR=/home/marta/.cache/falso-tailscale\n" \
  >~/.config/systemd/user/lasecre-enlace.service.d/prueba.conf && systemctl --user daemon-reload && systemctl --user restart lasecre-enlace.service'
for i in $(seq 1 15); do marta "$C" 'curl -fsS http://127.0.0.1:8649/salud' >/dev/null 2>&1 && break; sleep 1; done
r="$(marta "$C" "curl -fsS -X POST -H 'Content-Type: application/json' \
  -d '{\"proveedor\": \"custom\", \"modelo\": \"falso\", \"api\": \"http://127.0.0.1:8599/v1\"}' \
  http://127.0.0.1:8649/api/setup/modelo" || true)"
case "$r" in *'"estado": "hecho"'*) ok "POST /api/setup/modelo: hecho" ;; *) rojo "POST /api/setup/modelo: $r" ;; esac
exe="$(marta "$C" 'sed -n "s/^ExecStart=\([^ ]*\).*/\1/p" ~/.config/systemd/user/lasecre-gateway.service')"
marta "$C" "test -x '$exe'" && ok "ExecStart del gateway existe: $exe" || rojo "ExecStart del gateway no existe: $exe"
sleep 5
estado="$(marta "$C" 'systemctl --user is-active lasecre-gateway.service' || true)"
[ "$estado" = active ] && ok "lasecre-gateway sigue active tras cambiar el modelo" \
  || rojo "lasecre-gateway: $estado ($(marta "$C" 'systemctl --user show -p ExecMainStatus --value lasecre-gateway' || true))"

foto() { marta "$C" 'cd ~ && { sha256sum .config/systemd/user/lasecre-*.service .config/lasecre/apns/* .local/bin/secre;
  ls ~/.local/share/lasecre ~/.local/share/lasecre/versiones ~/.local/share/lasecre/hermes;
  readlink ~/.local/share/lasecre/actual; systemctl --user show -p MainPID lasecre-gateway lasecre-enlace; }'; }

titulo "3. segunda pasada (idempotente)"
foto >"$T/foto-1"
t0=$(date +%s)
if marta "$C" "curl -fsSL http://127.0.0.1:8000/instalar.sh | env $ENTORNO bash" >"$T/instalar-2.log" 2>&1; then
  ok "acaba otra vez ($(( $(date +%s) - t0 )) s)"
else
  rojo "la segunda pasada falla"; tail -15 "$T/instalar-2.log" | sed 's/^/       /'
fi
foto >"$T/foto-2"
if diff -u "$T/foto-1" "$T/foto-2" >"$T/foto.diff"; then
  ok "nada cambia: unidades, clave, versión, comando y PID de los servicios"
else
  rojo "la segunda pasada cambia cosas:"; sed 's/^/       /' "$T/foto.diff"
fi
grep -q "Ya está puesta" "$T/instalar-2.log" && ok "no vuelve a pedir la clave" || rojo "vuelve a pedir la clave"

titulo "4. reinicio de la máquina"
reiniciar "$C"
docker exec "$C" systemd-run --quiet --unit srv-instalador \
  python3 -m http.server --bind 127.0.0.1 --directory /srv 8000 || true
vivo=""
for i in $(seq 1 30); do
  if marta "$C" 'curl -fsS http://127.0.0.1:8649/salud' >/dev/null 2>&1; then vivo=1; break; fi
  sleep 1
done
[ -n "$vivo" ] && ok "/salud responde tras el reinicio (${i} s)" || rojo "/salud no responde tras el reinicio"
r="$(doctor 2)"
case "$(echo "$r" | tail -1)" in VERDE) ok "doctor verde tras el reinicio" ;; *) rojo "doctor tras reiniciar: $(echo "$r" | tail -1)"; echo "$r" ;; esac

titulo "5. la clave no sale de su sitio"
fugas="$(marta "$C" "grep -rlF -- '$TROZO' ~ /tmp /var/tmp 2>/dev/null | grep -vE '^/home/marta/(AuthKey_PRUEBA0001\.p8|\.config/lasecre/apns/AuthKey_PRUEBA0001\.p8)$' || true")"
fugas+="$(docker exec "$C" bash -c "grep -rlF -- '$TROZO' /var/log 2>/dev/null || true")"
docker exec "$C" journalctl --no-pager -o cat 2>/dev/null | grep -qF -- "$TROZO" && fugas+=" journal-sistema"
marta "$C" 'journalctl --user --no-pager -o cat 2>/dev/null' | grep -qF -- "$TROZO" && fugas+=" journal-marta"
grep -lF -- "$TROZO" "$T"/instalar-*.log "$T"/doctor-*.json 2>/dev/null && fugas+=" salida-del-instalador"
[ -z "$fugas" ] && ok "0 apariciones fuera de ~/AuthKey_PRUEBA0001.p8 y ~/.config/lasecre/apns/" \
  || rojo "la clave aparece en: $fugas"
modo="$(marta "$C" 'stat -c %a ~/.config/lasecre/apns/AuthKey_PRUEBA0001.p8 ~/.config/lasecre/apns' | tr '\n' ' ')"
[ "$modo" = "600 700 " ] && ok "permisos 600 (clave) y 700 (carpeta)" || rojo "permisos: $modo"

titulo "resultado"
echo "  tiempo total: $(( $(date +%s) - inicio )) s; fallos: $FALLOS"
[ "$FALLOS" -eq 0 ] && echo "  instalador: VERDE" || echo "  instalador: ROJO"
exit "$FALLOS"
