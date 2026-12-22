#!/usr/bin/env bash
# El recorrido entero de un amigo con un VPS nuevo (docs/lasecre/onboarding-v2.md), en una
# Ubuntu limpia con systemd de verdad: entra como root, sin sudo, con un terminal, Tailscale
# sin sesión y un tailnet sin HTTPS. Del `curl … | bash` a que la secre le cuenta lo que ha
# encontrado y le contesta en el chat.
#
#   pruebas/limpia/recorrido.sh [--conservar]
#
# La app la hace cliente_onboarding.py; Composio y el modelo son los falsos de pruebas/e2e.
# Rojo si algo falla o si pasa de 5 minutos hasta que cuenta lo que ha encontrado.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

C=lasecre-limpia-recorrido
CONSERVAR="${1:-}"
META_S=300
T="$(mktemp -d "${TMPDIR:-/tmp}/lasecre-recorrido.XXXXXX")"
fin() { rm -rf "$T"; [ "$CONSERVAR" = "--conservar" ] || borrar "$C"; }
trap fin EXIT

root() { # como root en una sesión de SSH
  docker exec -i -w /root -e HOME=/root -e XDG_RUNTIME_DIR=/run/user/0 \
    -e DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/0/bus -e UV_CACHE_DIR=/var/cache/uv/root \
    -e PATH=/root/.local/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin -e LANG=C.UTF-8 "$C" bash -c "$*"
}
campo() { python3 -c 'import json,sys
d = json.loads(sys.stdin.read())
for k in sys.argv[1:]: d = d[int(k)] if isinstance(d, list) else (d or {}).get(k)
print(d if d is not None else "")' "$@"; }

titulo "un VPS recién creado"
imagen
RAMA="$(bundle "$T/lasecre.bundle")"
cp "$LIMPIA_REPO/scripts/instalar.sh" "$LIMPIA_REPO/pruebas/e2e/"{falso_tailscale,falso_composio.py,falso_modelo.py} \
   "$LIMPIA_DIR/"{cliente_onboarding.py,amigo.py,falso_tailscale_nuevo} "$T/"
openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out "$T/AuthKey_PRUEBA0001.p8" 2>/dev/null
chmod -R a+rX "$T"
borrar "$C"
arrancar "$C" "$T"
docker exec "$C" bash -c 'loginctl enable-linger root; install -m 755 /srv/falso_tailscale_nuevo /usr/local/bin/tailscale
  mkdir -p /var/cache/uv/root; for i in $(seq 1 15); do systemctl is-active --quiet user@0 && break; sleep 1; done
  loginctl disable-linger root; systemctl start user@0'
docker exec "$C" sh -c '! command -v sudo' >/dev/null && ok "root, sin sudo" || rojo "la imagen trae sudo"
docker exec "$C" systemd-run --quiet --unit srv python3 -m http.server --bind 127.0.0.1 --directory /srv 8000
docker exec "$C" systemd-run --quiet --unit modelo python3 /srv/falso_modelo.py 8599
docker exec "$C" systemd-run --quiet --unit composio --setenv=FALSO_COMPOSIO_SIN=gmail,googlecalendar python3 /srv/falso_composio.py 8598
root 'for u in enlace gateway lector; do d=~/.config/systemd/user/lasecre-$u.service.d; mkdir -p $d
  printf "[Service]\nEnvironment=SECRE_COMPOSIO_URL=http://127.0.0.1:8598\n" >$d/prueba.conf; done'

titulo "1. el comando"
inicio=$(date +%s)
root "python3 /srv/amigo.py 'curl -fsSL http://127.0.0.1:8000/instalar.sh | env LASECRE_FUENTE= LASECRE_REPO=/srv/lasecre.bundle \
  LASECRE_REF=$RAMA LASECRE_APNS_EQUIPO=TEAMPRUEBA SECRE_COMPOSIO_URL=http://127.0.0.1:8598 bash' \
  /srv/AuthKey_PRUEBA0001.p8 clave-que-no-vale /root/pantalla.txt" >"$T/amigo.json" || true
[ "$(campo codigo <"$T/amigo.json")" = 0 ] && ok "el instalador acaba en $(campo segundos <"$T/amigo.json") s" || {
  rojo "el instalador falla o se queda esperando: $(cat "$T/amigo.json")"; root 'tail -30 /root/pantalla.txt' | sed 's/^/       /'; exit 1; }
[ "$(campo faltan <"$T/amigo.json")" = "[]" ] && ok "ha visto los dos enlaces de Tailscale y las dos preguntas" || rojo "no ha visto: $(campo faltan <"$T/amigo.json")"
[ "$(campo se_ve_la_clave <"$T/amigo.json")" = False ] && ok "ninguna clave se ve en la pantalla" || rojo "una clave se ve en la pantalla"
root 'grep -c "█" /root/pantalla.txt' >/dev/null && ok "acaba con el QR de emparejar" || rojo "sin QR"
CORTO="$(campo corto <"$T/amigo.json")"

titulo "2. la app"
TOKEN="$(root "python3 /srv/cliente_onboarding.py emparejar '$CORTO'" | campo datos token)"
[ -n "$TOKEN" ] && ok "empareja con el código $CORTO" || { rojo "no empareja con «$CORTO»"; exit 1; }
app() { root "LASECRE_TOKEN='$TOKEN' python3 /srv/cliente_onboarding.py $*"; }
r="$(app get /api/onboarding)"
[ "$(echo "$r" | campo datos paso)" = cerebro ] && [ "$(echo "$r" | campo datos composio)" = False ] \
  && ok "empieza en «cerebro», sin clave de Composio" || rojo "estado: $r"
r="$(app post /api/onboarding/cerebro "'{\"opcion\": \"local\", \"api\": \"http://127.0.0.1:8599/v1\"}'")"
[ "$(echo "$r" | campo datos estado)" = encendido ] && ok "cerebro: $(echo "$r" | campo datos modelo)" || rojo "cerebro: $r"
r="$(app post /api/onboarding/fin)"
[ "$(echo "$r" | campo codigo)" = 409 ] && ok "sin nada que leer no se acaba: «$(echo "$r" | campo datos error)»" || rojo "fin: $r"
r="$(app post /api/onboarding/herramientas/google/conectar)"
[ "$(echo "$r" | campo datos falta)" = composio ] && ok "conectar Google pide antes la clave de Composio" || rojo "google sin clave: $r"
[ "$(app put /api/onboarding/composio "'{\"clave\": \"clave-falsa-composio\"}'" | campo datos ok)" = True ] && ok "la clave, desde la app" || rojo "composio"
# El MCP de la secre recibe un entorno mínimo: el Composio falso se le dice en el perfil.
root 'sed -i "s|^\( *\)COMPOSIO_API_KEY: .*|&\n\1SECRE_COMPOSIO_URL: \"http://127.0.0.1:8598\"|" ~/.hermes/profiles/lasecre/config.yaml'
for a in gmail googlecalendar; do
  r="$(app post /api/onboarding/herramientas/google/conectar "'{\"volver\": \"secre://onboarding\"}'")"
  [ "$(echo "$r" | campo datos tipo)" = web ] || rojo "conectar $a: $r"
  root "curl -fsS -o /dev/null -X POST -H x-api-key:clave-falsa-composio http://127.0.0.1:8598/e2e/conectar/$a"
done
r="$(app get /api/onboarding)"
[ "$(echo "$r" | campo datos puede_seguir)" = True ] && ok "Google: $(echo "$r" | campo datos herramientas 0 detalle)" || rojo "google: $r"
[ "$(app post /api/onboarding/fin | campo datos ok)" = True ] && ok "fin" || rojo "fin"

titulo "3. el chat"
textos() { app get '"/api/chat/historial?limite=50"' | python3 -c 'import json,sys
for e in json.load(sys.stdin)["datos"]["eventos"]:
    if e["tipo"] in ("final", "sistema"): print(json.dumps(e.get("texto") or (e.get("payload") or {}).get("texto") or "", ensure_ascii=False))'; }
hasta() { # hasta <segundos> <trozo>
  local i; for i in $(seq 1 "$1"); do textos >"$T/chat"; grep -q "$2" "$T/chat" && return 0; sleep 1; done; return 1; }
hasta 5 "Soy tu secre" && ok "se presenta al momento" || rojo "no se presenta: $(cat "$T/chat")"
if hasta 120 "Ya he leído"; then
  s=$(( $(date +%s) - inicio ))
  [ "$s" -le "$META_S" ] && ok "cuenta lo que ha encontrado a los $s s del curl" || rojo "tarda $s s (meta: $META_S)"
  grep "Ya he leído" "$T/chat" | sed 's/\\n/\n/g; s/^/       /'
else
  rojo "no cuenta lo que ha encontrado"; root 'journalctl --user -u lasecre-lector --no-pager -n 15' | cut -c1-300 | sed 's/^/       /'
fi
app post /api/chat/mensajes "'{\"uid\": \"11111111-1111-4111-8111-111111111111\", \"texto\": \"¿Qué tengo hoy?\"}'" >"$T/envio"
hasta 90 "Dentista" && ok "contesta con lo del calendario: $(tail -1 "$T/chat" | cut -c1-120)" \
  || rojo "no contesta: $(cat "$T/envio") $(tail -2 "$T/chat")"

titulo "4. salud"
root 'env SECRE_COMPOSIO_URL=http://127.0.0.1:8598 secre doctor' >"$T/doctor" || true
malos="$(python3 -c 'import json,sys;print("; ".join(c["id"]+": "+c["detalle"] for c in json.load(open(sys.argv[1]))["chequeos"] if not c["ok"] and c["nivel"]=="error"))' "$T/doctor")"
[ -z "$malos" ] && ok "secre doctor sin errores" || rojo "doctor: $malos"

echo; [ "$FALLOS" = 0 ] && echo "RECORRIDO VERDE ($(( $(date +%s) - inicio )) s)" || { echo "RECORRIDO ROJO: $FALLOS"; exit 1; }
