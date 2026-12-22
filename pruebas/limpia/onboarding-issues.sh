#!/usr/bin/env bash
# Hitos 5 y 6 de docs/lasecre/plan-instalar.md, en una Ubuntu limpia con systemd de verdad:
# el onboarding del lado ordenador (contratos-app §2) y los issues automáticos (§7).
#
#   pruebas/limpia/onboarding-issues.sh [--conservar]
#
# La app la hace pruebas/limpia/cliente_onboarding.py (con el token de un dispositivo emparejado).
# Composio es el falso de pruebas/e2e, que empieza sin Gmail ni Calendar; `gh` es un falso que
# apunta lo que publicaría. La aprobación la da el cliente como la daría el dueño desde el iPhone
# (POST /api/aprobaciones/<id>): es la prueba, no la secre aprobándose sola.
#
#   5. GET /api/onboarding, PUT perfil (quiz), conectar el correo (enlace de Google), el SSE manda
#      `conexion` cuando Composio dice que ya está, github sin gh da 409, fin.
#   6. una actualización rota vuelve atrás y deja un borrador sin datos personales, con su aviso en
#      la Bandeja; sin aprobación no se publica nada; con el sí, `gh issue create` una sola vez.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

C=lasecre-limpia-onboarding
CONSERVAR="${1:-}"
T="$(mktemp -d "${TMPDIR:-/tmp}/lasecre-limpia-ob.XXXXXX")"
fin() {
  rm -rf "$T"
  [ "$CONSERVAR" = "--conservar" ] || borrar "$C"
}
trap fin EXIT
inicio=$(date +%s)
SRV="$T/srv"
PUB="$SRV/versiones"
mkdir -p "$PUB"

titulo "preparo"
ssh-keygen -q -t ed25519 -N "" -C lasecre-prueba -f "$T/clave"
"$LIMPIA_REPO/scripts/lasecre-publicar" firmante "$T/clave.pub" >"$SRV/firmantes"
mkdir -p "$T/base"
git -C "$LIMPIA_REPO" ls-files -co --exclude-standard -z \
  | grep -zv -E '^(movil|mac|voz|ios|docs|evals|rl|web|config/instancia)/' \
  | (cd "$LIMPIA_REPO" && xargs -0 tar -cf - --no-recursion 2>/dev/null) | tar -xf - -C "$T/base"
# El repo de destino de los issues (aún no existe el público): en la prueba, uno inventado.
printf '{"repo": "lasecre/lasecre"}\n' >"$T/base/config/lasecre/issues.json"
publicar() { # publicar <arbol> <versión> <secuencia>
  "$LIMPIA_REPO/scripts/lasecre-publicar" --canal estable --clave "$T/clave" --salida "$PUB" \
    --arbol "$1" --version "$2" --secuencia "$3" --commit "$(printf '%040d' "$3")" >/dev/null
  chmod -R a+rX "$SRV"
}
publicar "$T/base" 0.9.1 1
cp "$LIMPIA_REPO/scripts/instalar.sh" "$LIMPIA_REPO/pruebas/e2e/falso_tailscale" \
   "$LIMPIA_REPO/pruebas/e2e/falso_composio.py" "$LIMPIA_REPO/pruebas/limpia/cliente_onboarding.py" "$SRV/"
cat >"$SRV/falso_gh" <<'EOF'
#!/usr/bin/env bash
# gh falso: sesión iniciada, ningún issue abierto, y apunta lo que crearía.
d=/tmp/falso-gh; mkdir -p "$d"
case "$1 $2" in
  "auth status") echo "Logged in to github.com account prueba"; exit 0 ;;
  "issue list") echo "[]" ;;
  "issue create") printf '%s\n' "$@" >"$d/args"; cat >"$d/cuerpo"; echo "create" >>"$d/llamadas"
                  echo "https://github.com/lasecre/lasecre/issues/1" ;;
  *) echo "falso_gh: $*" >&2; exit 1 ;;
esac
EOF
chmod -R a+rX "$SRV"; chmod a+x "$SRV/falso_gh"
imagen
borrar "$C"
arrancar "$C" "$SRV"
docker exec "$C" systemd-run --quiet --unit srv-versiones python3 -m http.server --bind 127.0.0.1 --directory /srv 8000
ENV_PRUEBA="SECRE_TAILSCALE=/srv/falso_tailscale NARU_E2E_DIR=/home/marta/.cache/falso-tailscale SECRE_COMPOSIO_URL=http://127.0.0.1:8598 LASECRE_GH=/srv/falso_gh"
marta "$C" "mkdir -p ~/.cache/falso-tailscale; curl -fsSL http://127.0.0.1:8000/instalar.sh | \
  env LASECRE_FUENTE=http://127.0.0.1:8000/versiones/ LASECRE_CANAL=estable LASECRE_FIRMANTES=/srv/firmantes \
  LASECRE_SIN_TAILSCALE=1 $ENV_PRUEBA bash" >"$T/instalar.log" 2>&1 || { tail -20 "$T/instalar.log"; exit 1; }
marta "$C" "systemd-run --user --quiet --unit falso-composio --setenv=FALSO_COMPOSIO_SIN=gmail,googlecalendar \
  python3 /srv/falso_composio.py 8598
for u in lasecre-enlace lasecre-actualizar; do
  mkdir -p ~/.config/systemd/user/\$u.service.d
  printf '[Service]\nEnvironment=$ENV_PRUEBA\nEnvironment=LASECRE_ARRANQUE_S=30 LASECRE_VENTANA_S=15\n' \
    > ~/.config/systemd/user/\$u.service.d/prueba.conf
done
systemctl --user daemon-reload && systemctl --user restart lasecre-enlace
sleep 2
printf 'clave-falsa-composio\n' | env $ENV_PRUEBA secre setup composio --clave-stdin >/dev/null"
CODIGO="$(marta "$C" "env $ENV_PRUEBA secre setup emparejar --nombre prueba" | python3 -c 'import sys,re
m = re.search(r"[?&]c=([^&\"\\\\]+)", sys.stdin.read()); print(m.group(1) if m else "")')"
TOKEN="$(marta "$C" "python3 /srv/cliente_onboarding.py emparejar '$CODIGO'" | python3 -c 'import json,sys
print(json.load(sys.stdin)["datos"].get("token", ""))')"
[ -n "$TOKEN" ] && ok "emparejado un dispositivo de prueba" || { rojo "no empareja"; exit 1; }
app() { marta "$C" "LASECRE_TOKEN='$TOKEN' python3 /srv/cliente_onboarding.py $*"; }
q() { python3 -c "import json,sys
d = json.loads(sys.stdin.read())
for k in sys.argv[1:]:
    d = d[int(k)] if isinstance(d, list) else (d or {}).get(k)
print(json.dumps(d, ensure_ascii=False) if isinstance(d, (dict, list)) else d)" "$@"; }

titulo "5. onboarding"
r="$(app get /api/onboarding)"
[ "$(echo "$r" | q codigo)" = 200 ] && ok "GET /api/onboarding" || rojo "GET: $r"
nodos="$(echo "$r" | python3 -c 'import json,sys;d=json.load(sys.stdin)["datos"];print(" ".join(f"{n["id"]}={n["estado"]}" for n in d["nodos"]))')"
[ "$nodos" = "ordenador=encendido modelo=apagado correo=apagado calendario=apagado" ] \
  && ok "nodos de verdad: $nodos" || rojo "nodos: $nodos"
r="$(app put /api/onboarding/perfil "'{\"nombre\": \"Marta\", \"dedicacion\": \"estudio\", \"primero\": \"plazos\", \"tecnico\": true}'")"
[ "$(echo "$r" | q datos perfil dedicacion)" = estudio ] && ok "PUT perfil (quiz)" || rojo "perfil: $r"
ids_nodos() { app get /api/onboarding | python3 -c 'import json,sys;print(" ".join(n["id"] for n in json.load(sys.stdin)["datos"]["nodos"]))'; }
# El nodo de la UPC solo sale con el módulo activo en instancia.toml ([modulos]).
ids="$(ids_nodos)"
[ "$ids" = "ordenador modelo correo calendario github" ] && ok "con estudios y técnico, sin módulo upc: $ids" || rojo "ids: $ids"
marta "$C" "env $ENV_PRUEBA secre setup modulos --activar upc" >/dev/null
ids="$(ids_nodos)"
case " $ids " in *" upc "*) ok "con el módulo upc activo sale su nodo: $ids" ;; *) rojo "sin nodo upc: $ids" ;; esac
r="$(app get /api/onboarding | python3 -c 'import json,sys;print(next(n["estado"] for n in json.load(sys.stdin)["datos"]["nodos"] if n["id"] == "upc"))')"
[ "$r" != encendido ] && ok "upc sin credenciales no está encendido ($r)" || rojo "upc encendido sin credenciales"
r="$(app post /api/onboarding/nodos/correo/conectar "'{\"volver\": \"lasecre://onboarding\"}'")"
[ "$(echo "$r" | q datos url)" = "https://connect.composio.invalid/link/e2e" ] \
  && ok "conectar correo da el enlace de Google (Composio)" || rojo "conectar: $r"
[ "$(app get /api/onboarding | q datos nodos 2 estado)" = conectando ] && ok "correo: conectando" || rojo "no queda conectando"
r="$(app sse-espera conexion 20 curl -fsS -X POST -H x-api-key:clave-falsa-composio http://127.0.0.1:8598/e2e/conectar/gmail)"
[ "$(echo "$r" | q datos nodo estado)" = encendido ] && [ "$(echo "$r" | q datos nodo id)" = correo ] \
  && ok "el SSE manda conexion: correo encendido ($(echo "$r" | q datos nodo detalle)) a los $(echo "$r" | q segundos) s, sin pedirlo" \
  || rojo "SSE: $r"
r="$(app post /api/onboarding/nodos/github/conectar)"
[ "$(echo "$r" | q codigo)" = 409 ] && ok "github sin gh en el ordenador: 409 «$(echo "$r" | q datos error)»" || rojo "github: $r"
r="$(app post /api/onboarding/fin)"
[ "$(echo "$r" | q codigo)" = 409 ] && ok "sin modelo no se acaba (409)" || rojo "fin sin modelo: $r"
app put /api/onboarding/modelo "'{\"proveedor\": \"custom\", \"modelo\": \"falso\", \"api\": \"http://127.0.0.1:8599/v1\"}'" >/dev/null
app post /api/onboarding/fin >/dev/null
[ "$(app get /api/onboarding | q datos hecho)" = True ] && ok "fin: hecho" || rojo "fin"

titulo "6. issues"
v2="$T/v2"; cp -a "$T/base" "$v2"
sed -i '/^from __future__ import/a import sys; sys.exit(3)  # prueba: versión rota' "$v2/scripts/secre-enlace-t3"
publicar "$v2" 0.9.2 2
marta "$C" 'systemctl --user start lasecre-actualizar.service' >/dev/null 2>&1 || true
r="$(app get /api/issues)"
n="$(echo "$r" | python3 -c 'import json,sys;print(len(json.load(sys.stdin)["datos"]["borradores"]))')"
[ "$n" = 1 ] && ok "la vuelta atrás deja 1 borrador" || rojo "borradores: $n ($r)"
echo "$r" | q datos borradores 0 cuerpo >"$T/cuerpo.md"
echo "$r" | q datos borradores 0 titulo >"$T/titulo.txt"
sed 's/^/       │ /' "$T/titulo.txt" "$T/cuerpo.md"
fugas=""
for trozo in Marta marta example.com tail0000 100.64 /home/ "$TOKEN"; do
  grep -qiF -- "$trozo" "$T/cuerpo.md" "$T/titulo.txt" && fugas+=" $trozo"
done
[ -z "$fugas" ] && ok "sin datos personales (ni dueño, ni login, ni máquina, ni IP, ni casa, ni token)" || rojo "aparece:$fugas"
[ "$(echo "$r" | q datos gh)" = True ] && ok "gh con sesión: se puede publicar" || rojo "gh: $(echo "$r" | q datos gh)"
echo "$r" | q datos borradores 0 abrir_en_github | grep -q '^https://github.com/lasecre/lasecre/issues/new?title=' \
  && ok "«Abrir en GitHub» listo" || rojo "sin abrir_en_github"
marta "$C" "python3 - <<'EOF'
import sqlite3
f = sqlite3.connect('/home/marta/.local/state/lasecre/eventos.sqlite3').execute(
    \"select count(*) from eventos where titulo like 'He preparado un informe%'\").fetchone()
print('aviso', f[0])
EOF" | grep -q 'aviso 1' && ok "aviso en la Bandeja" || rojo "sin aviso en la Bandeja"
ID="$(echo "$r" | q datos borradores 0 id)"

# Sin aprobación: rechazada desde el «iPhone».
r="$(app post /api/issues/$ID/publicar)"
[ "$(echo "$r" | q codigo)" = 202 ] && ok "publicar: 202, espera el sí" || rojo "publicar: $r"
solicitud=""
for i in $(seq 1 20); do
  solicitud="$(app get '/api/chat/historial?limite=50' | python3 -c 'import json,sys
d = json.load(sys.stdin)["datos"]
items = d.get("mensajes") or d.get("items") or d.get("eventos") or []
ids = [(x.get("payload") or {}).get("solicitud_id") for x in items if isinstance(x, dict)]
ids = [i for i in ids if i]
print(ids[-1] if ids else "")' 2>/dev/null || true)"
  [ -n "$solicitud" ] && break; sleep 1
done
[ -n "$solicitud" ] && ok "la tarjeta de aprobación llega al chat de la app ($solicitud)" || rojo "no llega la tarjeta"
app post "/api/aprobaciones/$solicitud" "'{\"decision\": \"rechazar\"}'" >/dev/null
for i in $(seq 1 20); do
  e="$(app get /api/issues | q datos borradores 0 estado)"; [ "$e" = borrador ] && break; sleep 1
done
[ "$e" = borrador ] && ok "rechazada: sigue como borrador" || rojo "estado tras rechazar: $e"
marta "$C" 'test ! -e /tmp/falso-gh/llamadas' && ok "sin sí, gh no publica nada" || rojo "gh publicó sin sí"

# Con el sí.
app post /api/issues/$ID/publicar >/dev/null
solicitud2=""
for i in $(seq 1 20); do
  solicitud2="$(app get '/api/chat/historial?limite=50' | python3 -c 'import json,sys
d = json.load(sys.stdin)["datos"]
items = d.get("mensajes") or d.get("items") or d.get("eventos") or []
ids = [(x.get("payload") or {}).get("solicitud_id") for x in items if isinstance(x, dict)]
ids = [i for i in ids if i]
print(ids[-1] if ids else "")' 2>/dev/null || true)"
  [ -n "$solicitud2" ] && [ "$solicitud2" != "$solicitud" ] && break; sleep 1
done
# Lo irreversible lo confirma la app tras Face ID: manda `confirmacion` con el id (como el iPhone).
r="$(app post "/api/aprobaciones/$solicitud2" "'{\"decision\": \"aprobar\", \"confirmacion\": \"$solicitud2\"}'")"
[ "$(echo "$r" | q codigo)" = 202 ] && ok "el sí desde el «iPhone»: 202, con 10 s para deshacer" || rojo "aprobar: $r"
for i in $(seq 1 60); do
  e="$(app get /api/issues | q datos borradores 0 estado)"; [ "$e" = publicado ] && break; sleep 1
done
[ "$e" = publicado ] && ok "con el sí: publicado ($(app get /api/issues | q datos borradores 0 url))" || rojo "estado: $e"
[ "$(marta "$C" 'wc -l < /tmp/falso-gh/llamadas' 2>/dev/null)" = 1 ] && ok "gh issue create, una sola vez" || rojo "llamadas a gh"
# (el borrador guardado lleva el salto de línea final del print; lo publicado, no)
[ "$(marta "$C" 'cat /tmp/falso-gh/cuerpo')" = "$(cat "$T/cuerpo.md")" ] \
  && ok "lo publicado es exactamente el borrador aprobado" || rojo "el cuerpo publicado no es el aprobado"

titulo "resultado"
echo "  tiempo total: $(( $(date +%s) - inicio )) s; fallos: $FALLOS"
[ "$FALLOS" -eq 0 ] && echo "  onboarding e issues: VERDE" || echo "  onboarding e issues: ROJO"
exit "$FALLOS"
