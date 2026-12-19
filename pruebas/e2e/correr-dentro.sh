#!/usr/bin/env bash
# Dentro del contenedor (sin red): falsos → `secre setup …` → `secre doctor` →
# cliente_app.py. Lo que aún no existe se marca «FALTA [A1|A3]» y se hace a
# mano desde config/nucleo/ para llegar lo más lejos posible.
#
# Con `NARU_E2E_MODO=demo` (pruebas/e2e/demo.sh) no corre el cliente: el dueño
# es `NARU_DEMO_DUENO`, la URL de la oferta `NARU_DEMO_URL`, el enlace se abre
# en 0.0.0.0:8650 (reenviar.py), imprime la oferta y se queda vivo.
set -uo pipefail

export HOME=/home/marta
REPO=$HOME/src/secretaria-upc
E2E=/e2e
PY=$HOME/.venv-secre/bin/python
HV=$HOME/.hermes/hermes-agent/venv
# python3 de la máquina = el CPython 3.11 de uv (los falsos van con /usr/bin/env python3).
export PATH=$HOME/.venv-secre/bin:$PATH
export SECRE_PERFIL=$HOME/.hermes/profiles/secre
ESTADO=$HOME/.local/state/secre
export SECRETARIA_RAIZ_ESTADO=$ESTADO
export SECRE_TAILSCALE=$E2E/falso_tailscale SECRE_SYSTEMCTL=$E2E/falso_systemctl
export SECRE_COMPOSIO_URL=http://127.0.0.1:8598 SECRE_HERMES=$HV
export SECRE_PUERTO_ENLACE=8649 NARU_E2E_DIR=/tmp/naru-e2e
mkdir -p "$NARU_E2E_DIR"
faltan=()
secre() { PYTHONPATH=$REPO "$PY" -m lasecre.cli "$@"; }
titulo() { printf '\n== %s ==\n' "$*"; }

# Un paso de `secre`: su línea JSON, y si no es `ok`, a la lista de lo que falta.
paso() {
  local quien="$1"; shift
  local salida rc
  salida="$(printf '%s' "${ENTRADA:-}" | "$@" 2>&1)"; rc=$?
  printf '%s\n' "$salida" | tail -3 | cut -c1-400
  if [[ $rc -ne 0 ]] || ! printf '%s' "$salida" | tail -1 | grep -q '"ok": *true'; then
    faltan+=("$quien: $*")
    return 1
  fi
}

MODO="${NARU_E2E_MODO:-pasada}"
titulo "sin salida a internet"
if [[ "$MODO" == demo ]]; then
  echo "modo demo: con red (sin comprobar)"
elif curl -sS -m 3 -o /dev/null https://example.com 2>/dev/null; then
  echo "FALLO: el contenedor llega a internet"; exit 1
else
  echo "OK: example.com no responde (red none)"
fi

titulo "falsos"
"$PY" $E2E/falso_modelo.py 8599 >"$NARU_E2E_DIR/modelo.log" 2>&1 &
# Las cuentas del Composio falso no traen alias, como una recién conectada.
"$PY" $E2E/falso_composio.py 8598 >"$NARU_E2E_DIR/composio.log" 2>&1 &
sleep 0.5
curl -sf http://127.0.0.1:8599/v1/models >/dev/null && echo "modelo falso en :8599"
curl -sf -H 'x-api-key: clave-falsa-composio' http://127.0.0.1:8598/api/v3.1/auth_configs >/dev/null && echo "composio falso en :8598"  # gitleaks:allow (la clave del Composio falso)

titulo "secre setup"
if estado="$(secre setup estado 2>&1)"; then
  printf '%s\n' "$estado" | tail -1 | cut -c1-400
  if [[ -n "${NARU_DEMO_DUENO:-}" ]]; then
    paso A3 secre setup dueno --login "$NARU_DEMO_DUENO"
  else
    paso A3 secre setup dueno
  fi
  ENTRADA=clave-falsa-modelo paso A3 secre setup modelo --proveedor custom --api http://127.0.0.1:8599/v1 --modelo falso-1 --clave-stdin
  ENTRADA=clave-falsa-composio paso A3 secre setup composio --clave-stdin
  paso A3 secre setup apps
  paso A3 secre setup modulos
  paso A3 secre setup servicios || true
else
  printf '%s\n' "$estado" | tail -2 | cut -c1-300
  echo "FALTA [A3]: \`secre setup\` (lasecre/cli.py no tiene la orden)"
  faltan+=("A3: secre setup (orden de la CLI)")
fi

titulo "perfil desde config/nucleo (a mano si setup servicios no lo dejó listo)"
if ! "$SECRE_SYSTEMCTL" --user is-active lasecre-gateway.service lasecre-enlace.service >/dev/null 2>&1; then
  echo "AVISO [A3]: los servicios no están en marcha; renderizo config/nucleo/ con sus marcadores"
  mkdir -p "$SECRE_PERFIL/plugins" "$ESTADO" "$HOME/.config/systemd/user"
  chmod 700 "$SECRE_PERFIL" "$ESTADO"
  "$PY" - "$REPO" <<'PYEOF'
import json, os, re, secrets, sys
from pathlib import Path
repo = Path(sys.argv[1]); nucleo = repo / "config/nucleo"; casa = Path.home()
perfil = Path(os.environ["SECRE_PERFIL"])
v = {"REPO": str(repo), "PERFIL": str(perfil), "ESTADO": os.environ["SECRETARIA_RAIZ_ESTADO"],
     "PYTHON": str(casa / ".venv-secre/bin/python"), "HERMES_VENV": str(casa / ".hermes/hermes-agent/venv"),
     "MODELO_PROVEEDOR": "custom", "MODELO": "falso-1", "MODELO_URL": "http://127.0.0.1:8599/v1",
     "MODELO_CLAVE_ENV": "SECRE_MODELO_CLAVE", "DUENO_NOMBRE": "Marta", "ZONA": "Europe/Madrid",
     "PUERTO_ENLACE": os.environ["SECRE_PUERTO_ENLACE"],
     "SECRETO_CHAT_APP": secrets.token_urlsafe(32), "SECRETO_COMPARTIDO": secrets.token_urlsafe(32)}
r = lambda n: re.sub(r"@([A-Z][A-Z0-9_]*)@", lambda m: v[m.group(1)], (nucleo / n).read_text())
destinos = {"config.yaml.in": (perfil / "config.yaml", 0o600), "SOUL.md": (perfil / "SOUL.md", 0o644),
            "env.in": (perfil / ".env", 0o600),
            "webhook_subscriptions.json.in": (perfil / "webhook_subscriptions.json", 0o600),
            "systemd/lasecre-gateway.service.in": (casa / ".config/systemd/user/lasecre-gateway.service", 0o644),
            "systemd/lasecre-enlace.service.in": (casa / ".config/systemd/user/lasecre-enlace.service", 0o644)}
for nombre, (destino, modo) in destinos.items():
    texto = r(nombre)
    if nombre == "env.in":  # lo que harían `setup modelo` y `setup composio`
        texto = texto.replace("SECRE_MODELO_CLAVE=\n", "SECRE_MODELO_CLAVE=clave-falsa-modelo\n")
        texto = texto.replace("COMPOSIO_API_KEY=\n", "COMPOSIO_API_KEY=clave-falsa-composio\n")
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(texto); destino.chmod(modo)
    print(f"  {nombre} -> {destino}")
enlace = perfil / "plugins/lasecre"
if not enlace.exists():
    enlace.symlink_to(repo / "plugin/lasecre")
print(f"  plugin -> {enlace}")
PYEOF
  if ! grep -q SECRE_PERFIL "$REPO/scripts/secre-enlace-t3"; then
    echo "AVISO [A1]: secre-enlace-t3 aún lee ~/.hermes/profiles/secretaria-upc; symlink al perfil secre"
    ln -sfn secre "$HOME/.hermes/profiles/secretaria-upc"
    faltan+=("A1: secre-enlace-t3 con SECRE_PERFIL")
  fi
  "$SECRE_SYSTEMCTL" --user daemon-reload
  "$SECRE_SYSTEMCTL" --user enable --now lasecre-gateway.service lasecre-enlace.service
fi

titulo "solo e2e: entorno del MCP"
# Composio falso: SECRE_COMPOSIO_URL no va en la plantilla (sin ella, el de verdad).
# Ni propietario de Telegram ni calendarios.json: una instancia nueva no los tiene.
"$PY" - "$SECRE_PERFIL/config.yaml" <<'PYEOF'
import sys
from pathlib import Path
ruta = Path(sys.argv[1]); texto = ruta.read_text()
ancla = '      SECRETARIA_ENV_PERFIL: '
linea = next(l for l in texto.splitlines() if l.startswith(ancla))
extra = '      SECRE_COMPOSIO_URL: "http://127.0.0.1:8598"\n'
if 'SECRE_COMPOSIO_URL' not in texto:
    ruta.write_text(texto.replace(linea + "\n", linea + "\n" + extra, 1))
print("  config.yaml: SECRE_COMPOSIO_URL en el env del MCP")
PYEOF
for var in SECRETARIA_PROPIETARIO TELEGRAM_ALLOWED_USERS; do
  if grep -qE "^\s*$var[:=] *\"?[0-9]" "$SECRE_PERFIL/config.yaml" "$SECRE_PERFIL/.env"; then
    echo "FALLO: $var en el perfil de una instancia nueva"; faltan+=("perfil con $var")
  fi
done
[[ -f "$ESTADO/calendarios.json" ]] && { echo "FALLO: hay calendarios.json"; faltan+=("calendarios.json"); }
"$SECRE_SYSTEMCTL" --user restart lasecre-gateway.service

titulo "esperando al gateway (:8645) y al enlace (:8649)"
for i in $(seq 1 90); do
  g=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8645/health)
  e=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8649/salud)
  [[ "$g" == 200 && "$e" != 000 ]] && break
  sleep 1
done
echo "gateway /health: $g · enlace /salud: $e (tras ${i} s)"
[[ "$e" == 200 ]] || faltan+=("A1: GET /salud del enlace ($e)")
"$SECRE_SYSTEMCTL" --user is-active lasecre-gateway.service lasecre-enlace.service | paste -sd' '

titulo "secre doctor"
doctor="$(secre doctor 2>&1)"
rojos="$(printf '%s' "$doctor" | tail -1 | "$PY" -c '
import json, sys
try:
    d = json.loads(sys.stdin.read())
except ValueError:
    print("doctor: salida ilegible"); sys.exit()
for c in d.get("chequeos", []):
    estado = "ok   " if c.get("ok") else ("AVISO" if c.get("nivel") == "aviso" else "ROJO ")
    ident, detalle = c.get("id"), str(c.get("detalle"))[:110]
    print(f"  {estado} {ident}: {detalle}", file=sys.stderr)
    if not c.get("ok") and c.get("nivel") != "aviso":
        print(c.get("id"))')"
if [[ -n "$rojos" ]]; then
  faltan+=("doctor en rojo: $(echo $rojos)")
else
  echo "doctor: verde"
fi

if [[ "$MODO" == demo ]]; then
  titulo "demo: oferta de emparejamiento"
  if [[ -n "${NARU_DEMO_URL:-}" ]]; then
    PYTHONPATH=$REPO "$PY" -c 'import os, sys; from pathlib import Path
from lasecre import instancia
instancia.cambiar(Path(sys.argv[1]), url=sys.argv[2])' "$ESTADO" "$NARU_DEMO_URL"
  fi
  "$PY" $E2E/reenviar.py 8650 8649 >"$NARU_E2E_DIR/reenviar.log" 2>&1 &
  secre setup emparejar --nombre 'iPhone (simulador)' 2>&1 | tail -1 | "$PY" -c '
import json, sys
d = json.loads(sys.stdin.read())
print("dueño:  ", sys.argv[1])
print("url:    ", d.get("url"))
print("enlace: ", d.get("enlace"))
print("código: ", d.get("codigo_corto"), "(caduca", str(d.get("caduca")) + ")")
print(d.get("qr") or "")' "${NARU_DEMO_DUENO:-}"
  if (( ${#faltan[@]} )); then
    echo "AVISO: pasos que faltan o fallan:"; printf '  - %s\n' "${faltan[@]}"
  fi
  echo "== demo lista =="
  exec sleep infinity
fi

titulo "emparejar"
codigo=""
salida="$(secre setup emparejar --nombre 'iPhone de Marta' 2>&1)"
printf '%s\n' "$salida" | tail -1 | cut -c1-300
codigo="$(printf '%s' "$salida" | tail -1 | "$PY" -c '
import json, sys, urllib.parse as u
try:
    d = json.loads(sys.stdin.read())
    print(u.parse_qs(u.urlsplit(d["enlace"]).query)["c"][0])
except Exception:
    pass')"
if [[ -z "$codigo" ]]; then
  echo "FALTA [A3]: secre setup emparejar sin enlace (la instancia necesita URL: setup servicios)"
  faltan+=("A3: secre setup emparejar")
fi
args=()
if [[ -n "$codigo" ]] && [[ "$(curl -s -o /dev/null -w '%{http_code}' -X POST -d '{}' http://127.0.0.1:8649/api/emparejar)" == 400 ]]; then
  args=(--codigo "$codigo")
else
  echo "FALTA [A1]: POST /api/emparejar; uso el token del emparejamiento de apns"
  faltan+=("A1: POST /api/emparejar")
  token="$(PYTHONPATH=$REPO "$PY" -c 'from lasecre import apns; print(apns.emparejamiento().token)')"
  args=(--token "$token")
fi

titulo "cliente_app.py (lo que hará el iPhone)"
# El valor del secreto de prueba: solo por el entorno, nunca a la salida.
NARU_E2E_SECRETO="biblio-$("$PY" -c 'import secrets; print(secrets.token_hex(10))')"
export NARU_E2E_SECRETO
"$PY" $E2E/cliente_app.py "${args[@]}" --texto "¿Qué tengo hoy?" \
  --debe-decir Dentista --debe-decir "Cena con Ana" \
  --despues "¿Qué te dije antes?" --despues-dice "Antes me dijiste: «¿Qué tengo hoy?»" \
  --aprobar "crea un evento mañana a las 10" \
  --secreto "guarda la contraseña de la biblioteca" 2>&1 | tee "$NARU_E2E_DIR/cliente.salida"
rc=${PIPESTATUS[0]}

titulo "el secreto no se filtra"
# Ni en la salida del cliente, ni en los logs, ni en el diario del chat; sí en
# el fichero 0600 de la cajita (prueba de que llegó a su destino).
fugas="$(grep -rlF -- "$NARU_E2E_SECRETO" "$NARU_E2E_DIR" "$SECRE_PERFIL/logs" \
           "$ESTADO"/chat.sqlite3* 2>/dev/null)"
if [[ -n "$fugas" ]]; then
  echo "FALLO: el valor del secreto aparece en: $(echo $fugas)"; rc=1
else
  echo "OK    el valor no está en la salida, los logs ni chat.sqlite3"
fi
entregado="$(grep -rlF --exclude='chat.sqlite3*' -- "$NARU_E2E_SECRETO" "$ESTADO" 2>/dev/null | head -1)"
if [[ -n "$entregado" ]]; then
  echo "OK    el valor llegó a la cajita ($(stat -c %a "$entregado"))"
else
  echo "FALLO: el valor no llegó a ningún fichero de la cajita"; rc=1
fi
unset NARU_E2E_SECRETO

if [[ $rc -ne 0 ]]; then
  titulo "logs (cola)"
  for f in "$NARU_E2E_DIR"/lasecre-gateway.service.log "$NARU_E2E_DIR"/lasecre-enlace.service.log \
           "$SECRE_PERFIL"/logs/errors.log; do
    [[ -f "$f" ]] && { echo "--- $f"; tail -25 "$f" | cut -c1-300; }
  done
fi

titulo "resultado"
echo "chat, aprobación con deshacer y secreto de la app de punta a punta: $([[ $rc -eq 0 ]] && echo VERDE || echo ROJO)"
if (( ${#faltan[@]} )); then
  echo "pasos que faltan o fallan (de quién):"
  printf '  - %s\n' "${faltan[@]}"
fi
exit $rc
