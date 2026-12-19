#!/usr/bin/env bash
# Hito 3 de docs/lasecre/plan-instalar.md: actualizar a prueba, volver atrás
# solo y canales, en una Ubuntu limpia con systemd de verdad.
#
#   pruebas/limpia/actualizar.sh [--conservar]
#
# En el host se publican versiones con scripts/lasecre-publicar y una clave
# ed25519 de usar y tirar (se borra al acabar); el contenedor las ve en
# http://127.0.0.1:8000/versiones/ como si fueran las releases.
#
#   A. instalar desde el canal estable (0.9.1), firmado; el timer queda puesto
#   B. 0.9.2 sana: el timer la instala y el enlace corre desde ella
#   C. 0.9.3 con el enlace que no arranca: vuelve sola a 0.9.2 y la marca mala
#   D. 0.9.4 con el enlace que se cae a los 15 s: igual
#   E. 0.9.5 con esquema 1, su migración y el enlace roto: vuelve y restaura el estado
#   F. canal nightly desde el «Actualizar» del iPhone (--en-segundo-plano); de
#      vuelta a estable no baja de versión; solo quedan actual y anterior
#   G. secre actualizar --volver
#   H. reinicio de la máquina: todo vuelve con la versión de `actual`
#   I. una firma falsa no instala nada
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

C=lasecre-limpia-actualizar
CONSERVAR="${1:-}"
T="$(mktemp -d "${TMPDIR:-/tmp}/lasecre-limpia-act.XXXXXX")"
fin() {
  rm -rf "$T"
  [ "$CONSERVAR" = "--conservar" ] || borrar "$C"
}
trap fin EXIT
inicio=$(date +%s)
SRV="$T/srv"
PUB="$SRV/versiones"
mkdir -p "$PUB"

titulo "preparo (clave de usar y tirar, árboles, contenedor)"
ssh-keygen -q -t ed25519 -N "" -C lasecre-prueba -f "$T/clave"
"$LIMPIA_REPO/scripts/lasecre-publicar" firmante "$T/clave.pub" >"$SRV/firmantes"
# El worktree tal cual (también lo no commiteado), sin lo pesado que no se instala.
mkdir -p "$T/base"
git -C "$LIMPIA_REPO" ls-files -co --exclude-standard -z \
  | grep -zv -E '^(movil|mac|voz|ios|docs|evals|rl|web)/' \
  | (cd "$LIMPIA_REPO" && xargs -0 tar -cf - --no-recursion 2>/dev/null) | tar -xf - -C "$T/base"

arbol() { # arbol <nombre> → copia de base en $T/<nombre>
  rm -rf "${T:?}/$1"
  cp -a "$T/base" "$T/$1"
  echo "$T/$1"
}
# Los parches van justo después de `from __future__`: antes sería un SyntaxError
# y la prueba no probaría lo que dice.
enlace_roto() { # el enlace sale con 3 nada más arrancar
  sed -i '/^from __future__ import/a import sys; sys.exit(3)  # prueba: versión rota' "$1/scripts/secre-enlace-t3"
  grep -q 'sys.exit(3)  # prueba' "$1/scripts/secre-enlace-t3"
}
enlace_que_se_cae() { # arranca bien, responde, y se cae con 4 a los 15 s
  sed -i '/^from __future__ import/a import os, threading; threading.Timer(15, lambda: os._exit(4)).start()  # prueba' \
    "$1/scripts/secre-enlace-t3"
  grep -q 'os._exit(4)).start()  # prueba' "$1/scripts/secre-enlace-t3"
}
publicar() { # publicar <arbol> <versión> <secuencia> [canal]
  "$LIMPIA_REPO/scripts/lasecre-publicar" --canal "${4:-estable}" --clave "$T/clave" --salida "$PUB" \
    --arbol "$1" --version "$2" --secuencia "$3" --commit "$(printf '%040d' "$3")" >/dev/null
  chmod -R a+rX "$SRV"
}

cp "$LIMPIA_REPO/scripts/instalar.sh" "$LIMPIA_REPO/pruebas/e2e/falso_tailscale" "$SRV/"
v1="$(arbol v1)"; publicar "$v1" 0.9.1 1
chmod -R a+rX "$SRV"
imagen
borrar "$C"
arrancar "$C" "$SRV"
docker exec "$C" systemd-run --quiet --unit srv-versiones \
  python3 -m http.server --bind 127.0.0.1 --directory /srv 8000

S="env SECRE_TAILSCALE=/srv/falso_tailscale NARU_E2E_DIR=/home/marta/.cache/falso-tailscale"
secre() { marta "$C" "$S secre $*"; }
campo() { python3 -c 'import json,sys
d = json.loads(sys.stdin.read().strip().splitlines()[-1])
for k in sys.argv[1:]:
    d = d.get(k) if isinstance(d, dict) else None
print("" if d is None else d)' "$@"; }
actual() { marta "$C" 'readlink ~/.local/share/lasecre/actual'; }
cwd_enlace() { marta "$C" 'readlink /proc/$(systemctl --user show -p MainPID --value lasecre-enlace)/cwd'; }
salud() { marta "$C" 'curl -fsS http://127.0.0.1:8649/salud' >/dev/null 2>&1; }
timer() { # lo que haría el timer esta noche
  marta "$C" 'systemctl --user start lasecre-actualizar.service' >/dev/null 2>&1 || true
}
espera_unidad() { # hasta que la unidad de actualizar acabe (la lanzó el iPhone)
  local i
  for i in $(seq 1 600); do
    case "$(marta "$C" 'systemctl --user is-active lasecre-actualizar.service' || true)" in
      activating|active) sleep 1 ;;
      *) return 0 ;;
    esac
  done
}
comprobar_en() { # comprobar_en <versión> <qué>
  [ "$(actual)" = "versiones/$1" ] && ok "$2: actual → $1" || rojo "$2: actual → $(actual), esperaba $1"
  case "$(cwd_enlace)" in */versiones/"$1") ok "$2: el enlace corre desde $1" ;;
    *) rojo "$2: el enlace corre desde $(cwd_enlace)" ;; esac
  salud && ok "$2: /salud responde" || rojo "$2: /salud no responde"
}

titulo "A. instalar desde el canal estable, firmado"
t0=$(date +%s)
if marta "$C" "mkdir -p ~/.cache/falso-tailscale; curl -fsSL http://127.0.0.1:8000/instalar.sh | \
    env LASECRE_FUENTE=http://127.0.0.1:8000/versiones/ LASECRE_CANAL=estable LASECRE_FIRMANTES=/srv/firmantes \
    LASECRE_SIN_TAILSCALE=1 SECRE_TAILSCALE=/srv/falso_tailscale NARU_E2E_DIR=/home/marta/.cache/falso-tailscale bash" \
    >"$T/instalar.log" 2>&1; then
  ok "instalada desde el canal ($(( $(date +%s) - t0 )) s)"
else
  rojo "el instalador falla"; tail -20 "$T/instalar.log" | sed 's/^/       /'; exit 1
fi
comprobar_en 0.9.1 A
marta "$C" 'systemctl --user list-timers --all lasecre-actualizar.timer --no-pager' | grep -q lasecre-actualizar.timer \
  && ok "A: el timer de la noche está puesto ($(marta "$C" 'systemctl --user show -p TimersCalendar --value lasecre-actualizar.timer' | grep -o 'OnCalendar=[^;]*' | head -1))" \
  || rojo "A: no hay timer"
[ "$(secre actualizar | campo canal)" = estable ] && ok "A: canal estable" || rojo "A: canal"
# Lo de la prueba: la unidad tiene que encontrar el tailscale falso y no esperar 2 min.
marta "$C" 'mkdir -p ~/.config/systemd/user/lasecre-actualizar.service.d && cat > ~/.config/systemd/user/lasecre-actualizar.service.d/prueba.conf <<EOF
[Service]
Environment=SECRE_TAILSCALE=/srv/falso_tailscale NARU_E2E_DIR=/home/marta/.cache/falso-tailscale
Environment=LASECRE_ARRANQUE_S=45 LASECRE_VENTANA_S=25
EOF
systemctl --user daemon-reload'

titulo "B. 0.9.2 sana, por el timer"
v2="$(arbol v2)"; echo "0.9.2" >"$v2/MARCA-PRUEBA"; publicar "$v2" 0.9.2 2
t0=$(date +%s); timer
comprobar_en 0.9.2 "B ($(( $(date +%s) - t0 )) s)"
[ "$(marta "$C" 'readlink ~/.local/share/lasecre/anterior')" = versiones/0.9.1 ] && ok "B: anterior → 0.9.1" || rojo "B: anterior"
[ "$(secre actualizar | campo ultimo resultado)" = hecho ] && ok "B: resultado hecho" || rojo "B: resultado"

for caso in "C 0.9.3 3 enlace_roto no.arranca" "D 0.9.4 4 enlace_que_se_cae se.reinicia.sola"; do
  set -- $caso
  titulo "$1. $2 rota ($4)"
  v="$(arbol "v$3")"; "$4" "$v"; publicar "$v" "$2" "$3"
  t0=$(date +%s); timer
  r="$(secre actualizar)"
  comprobar_en 0.9.2 "$1 ($(( $(date +%s) - t0 )) s)"
  [ "$(echo "$r" | campo ultimo resultado)" = vuelta_atras ] \
    && ok "$1: vuelta atrás sola — $(echo "$r" | campo ultimo motivo)" || rojo "$1: $(echo "$r" | campo ultimo)"
  echo "$r" | campo ultimo motivo | grep -q "$5" && ok "$1: el motivo es el esperado ($5)" \
    || rojo "$1: motivo «$(echo "$r" | campo ultimo motivo)», esperaba $5"
  salida="$(marta "$C" "journalctl --user -u lasecre-enlace --no-pager -o cat | grep -o 'status=[0-9]*' | sort | uniq -c | tr '\n' ' '")"
  echo "       salidas del enlace en el journal: $salida"
  echo "$r" | campo malas | grep -q "$2" && ok "$1: $2 marcada como mala" || rojo "$1: no la marca"
  timer
  [ "$(secre actualizar | campo fase)" = al_dia ] && ok "$1: no la reintenta" || rojo "$1: la reintenta"
done

titulo "E. 0.9.5 con esquema 1, migración y enlace roto"
v5="$(arbol v5)"
sed -i 's/^ESQUEMA = 0$/ESQUEMA = 1/; s/^MIGRACIONES: dict\[int, Callable\[\[Path\], None\]\] = {}$/MIGRACIONES: dict[int, Callable[[Path], None]] = {1: lambda r: (r \/ "migrado-0.9.5").write_text("x")}/' \
  "$v5/lasecre/migrar.py"
grep -q 'migrado-0.9.5' "$v5/lasecre/migrar.py" || { rojo "E: no he podido preparar la migración"; }
enlace_roto "$v5"; publicar "$v5" 0.9.5 5
marta "$C" 'echo antes > ~/.local/state/lasecre/dato-prueba'
t0=$(date +%s); timer
r="$(secre actualizar)"
comprobar_en 0.9.2 "E ($(( $(date +%s) - t0 )) s)"
[ "$(echo "$r" | campo ultimo resultado)" = vuelta_atras ] && ok "E: vuelta atrás" || rojo "E: $(echo "$r" | campo ultimo)"
marta "$C" 'test ! -e ~/.local/state/lasecre/migrado-0.9.5 && test ! -e ~/.local/state/lasecre/esquema' \
  && ok "E: la migración se deshizo (estado restaurado de la instantánea)" || rojo "E: la migración se quedó"
[ "$(marta "$C" 'cat ~/.local/state/lasecre/dato-prueba')" = antes ] && ok "E: los datos de antes siguen" || rojo "E: datos"

titulo "F. canal nightly desde el iPhone, y de vuelta a estable"
secre actualizar --canal nightly >/dev/null
vn="$(arbol vn)"; publicar "$vn" 0.9.6-nightly.1 6 nightly
r="$(secre actualizar --en-segundo-plano)"
[ "$(echo "$r" | campo ok)" = True ] && ok "F: «Actualizar» lanza la unidad" || rojo "F: $r"
t0=$(date +%s); espera_unidad
comprobar_en 0.9.6-nightly.1 "F ($(( $(date +%s) - t0 )) s)"
secre actualizar --canal estable >/dev/null
timer
[ "$(actual)" = versiones/0.9.6-nightly.1 ] && ok "F: de vuelta a estable no baja a 0.9.2" || rojo "F: ha bajado a $(actual)"
quedan="$(marta "$C" 'ls ~/.local/share/lasecre/versiones | tr "\n" " "')"
[ "$quedan" = "0.9.2 0.9.6-nightly.1 " ] && ok "F: solo quedan actual y anterior ($quedan)" || rojo "F: quedan $quedan"

titulo "G. volver a mano"
r="$(secre actualizar --volver)"
comprobar_en 0.9.2 G

titulo "H. reinicio de la máquina"
reiniciar "$C"
docker exec "$C" systemd-run --quiet --unit srv-versiones \
  python3 -m http.server --bind 127.0.0.1 --directory /srv 8000 || true
for i in $(seq 1 30); do salud && break; sleep 1; done
comprobar_en 0.9.2 H
marta "$C" 'systemctl --user is-active lasecre-actualizar.timer' | grep -q '^active$' \
  && ok "H: el timer sigue puesto" || rojo "H: timer"

titulo "I. una firma falsa no instala nada"
ssh-keygen -q -t ed25519 -N "" -C intrusa -f "$T/intrusa"
v7="$(arbol v7)"
"$LIMPIA_REPO/scripts/lasecre-publicar" --canal estable --clave "$T/intrusa" --salida "$PUB" \
  --arbol "$v7" --version 0.9.7 --secuencia 7 >/dev/null
chmod -R a+rX "$SRV"
timer
r="$(secre actualizar)"
[ "$(actual)" = versiones/0.9.2 ] && ok "I: sigue en 0.9.2" || rojo "I: actual → $(actual)"
marta "$C" 'test ! -e ~/.local/share/lasecre/versiones/0.9.7' && ok "I: 0.9.7 ni se baja" || rojo "I: la ha bajado"
[ "$(echo "$r" | campo fase)" = error ] && ok "I: la fase dice error (firma)" || rojo "I: fase $(echo "$r" | campo fase)"

titulo "resultado"
echo "  tiempo total: $(( $(date +%s) - inicio )) s; fallos: $FALLOS"
[ "$FALLOS" -eq 0 ] && echo "  actualizar: VERDE" || echo "  actualizar: ROJO"
exit "$FALLOS"
