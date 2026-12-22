#!/usr/bin/env bash
# El escáner de «cualquiera puede instalar y usar la secre»: instala el árbol PÚBLICO
# (el que sale de scripts/lasecre-exportar, no este worktree) en máquinas limpias de
# varias distros, con un usuario normal que no tiene nada del autor, y recorre lo que
# haría un amigo. Sale en rojo, con la causa, si algo depende de la máquina o de los
# datos del autor.
#
#   pruebas/limpia/escaner.sh [--publico DIR] [--distros "ubuntu:24.04 debian:12"]
#                             [--paralelo 1|2] [--conservar] [--limpiar]
#
#   --publico DIR   un árbol ya exportado (con su commit); sin él, exporta HEAD con
#                   `scripts/lasecre-exportar --exportar` (pasa su puerta: unos minutos).
#   --distros       por defecto: ubuntu:24.04 ubuntu:22.04 debian:12 fedora:41 archlinux:latest.
#   --paralelo      contenedores a la vez (4 GB cada uno; Docker tiene 10 GB): 1 o 2.
#   --conservar     no borra los contenedores (lasecre-escaner-<distro>).
#   --limpiar       al acabar, borra también las imágenes y las cachés de uv del escáner.
#   --github        instala lo publicado, como un amigo: el instalar.sh de la rama main
#                   de GitHub y, con su fuente por defecto, la última estable firmada de
#                   la rama versiones. No exporta nada local.
#
# Por distro y paso (cada uno verde, rojo con la causa, «no soportada» o «saltado»):
#   limpio       el usuario no trae ~/.config/agents, pw ni ~/.hermes;
#   instalar     `curl … | bash` desde 0 (si el instalador dice «no soporta», la distro
#                queda «no soportada» y no se sigue);
#   doctor       `secre doctor` en verde (servicios, salud, permisos, tailscale, serve, apns);
#   emparejar    `secre setup emparejar` + `POST /api/emparejar` da un token;
#   api          GET /api/{instancia,onboarding,conexiones,actualizacion,issues}: 200 y JSON;
#   onboarding   sin el módulo upc, el onboarding no enseña su nodo («universidad»);
#   apns         `POST /api/dispositivo` + `POST /api/prueba` llegan a un APNs falso local
#                firmados con la clave de la instancia (kid y equipo de instancia.toml);
#   reinicio     `docker restart`: los servicios vuelven solos y /salud responde;
#   modelo       `POST /api/setup/modelo` con cada proveedor (claves falsas): después, las
#                unidades siguen con un ExecStart que existe y activas;
#   tras-modelo  otro reinicio después de elegir el modelo: todo vuelve;
#   restos       nada se escribe con el nombre de la instancia del autor ni en ~/.hermes/hermes-agent.
#
# Tailscale es el falso de pruebas/e2e (uno de verdad necesita cuenta) y APNs, un falso
# local (pruebas/limpia/falso_apns.py). Sale con 0 solo si todo lo soportado está verde.
set -uo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

PUBLICO=""
DISTROS="ubuntu:24.04 ubuntu:22.04 debian:12 fedora:41 archlinux:latest"
PARALELO=1
CONSERVAR=""
LIMPIAR=""
GITHUB=""
URL_INSTALAR="https://raw.githubusercontent.com/nicorosaless/lasecre/main/scripts/instalar.sh"
while [ $# -gt 0 ]; do
  case "$1" in
    --publico) PUBLICO="$2"; shift 2 ;;
    --distros) DISTROS="$2"; shift 2 ;;
    --paralelo) PARALELO="$2"; shift 2 ;;
    --conservar) CONSERVAR=1; shift ;;
    --limpiar) LIMPIAR=1; shift ;;
    --github) GITHUB=1; shift ;;
    *) sed -n '2,30p' "$0"; exit 2 ;;
  esac
done
case "$PARALELO" in 1|2) ;; *) echo "--paralelo es 1 o 2 (Docker tiene 10 GB y cada máquina usa 4)" >&2; exit 2 ;; esac

T="$(mktemp -d "${TMPDIR:-/tmp}/lasecre-escaner.XXXXXX")"
SRV="$T/srv"; RES="$T/res"; mkdir -p "$SRV" "$RES"
slug() { echo "$1" | tr ':/.' '---'; }
contenedor() { echo "lasecre-escaner-$(slug "$1")"; }
fin() {
  if [ -z "$CONSERVAR" ]; then
    for d in $DISTROS; do borrar "$(contenedor "$d")"; done
  fi
  if [ -n "$LIMPIAR" ]; then
    for d in $DISTROS; do
      docker image rm "lasecre-limpia-$(slug "$d")" >/dev/null 2>&1 || true
      docker volume rm "lasecre-limpia-uv-$(slug "$d")" >/dev/null 2>&1 || true
    done
  fi
  rm -rf "$T"
}
trap fin EXIT
inicio=$(date +%s)

# --- el árbol público --------------------------------------------------------------

titulo "árbol público"
if [ -n "$GITHUB" ]; then
  ok "instalo lo publicado: $URL_INSTALAR (fuente de versiones por defecto)"
  cp "$LIMPIA_REPO/pruebas/e2e/falso_tailscale" "$LIMPIA_DIR/cliente_onboarding.py" "$LIMPIA_DIR/falso_apns.py" "$SRV/"
  chmod -R a+rX "$T"
elif [ -z "$PUBLICO" ]; then
  PUBLICO="$T/publico"
  if "$LIMPIA_REPO/scripts/lasecre-exportar" --exportar "$PUBLICO" >"$T/exportar.log" 2>&1; then
    ok "exportado con su puerta: $(tail -1 "$T/exportar.log")"
  else
    rojo "scripts/lasecre-exportar no exporta (su puerta falla); últimas líneas:"
    tail -20 "$T/exportar.log" | sed 's/^/       /'
    exit 1
  fi
fi
if [ -z "$GITHUB" ]; then
RAMA="$(git -C "$PUBLICO" rev-parse --abbrev-ref HEAD 2>/dev/null)" || { echo "$PUBLICO no es un repo con commit" >&2; exit 2; }
git -C "$PUBLICO" bundle create "$SRV/lasecre.bundle" "$RAMA" >/dev/null 2>&1 \
  || { echo "no puedo hacer el bundle de $PUBLICO" >&2; exit 2; }
ok "instalo $(git -C "$PUBLICO" rev-parse --short HEAD) de $PUBLICO (rama $RAMA)"
# Lo que se prueba sale del árbol público; el arnés (clientes y falsos), de aquí.
cp "$PUBLICO/scripts/instalar.sh" "$SRV/"
cp "$LIMPIA_REPO/pruebas/e2e/falso_tailscale" "$LIMPIA_DIR/cliente_onboarding.py" "$LIMPIA_DIR/falso_apns.py" "$SRV/"
chmod -R a+rX "$T"
fi

ENV_PRUEBA="SECRE_TAILSCALE=/srv/falso_tailscale NARU_E2E_DIR=/home/marta/.cache/falso-tailscale LASECRE_APNS_URL=http://127.0.0.1:8443"
ENTORNO="LASECRE_FUENTE= LASECRE_REPO=/srv/lasecre.bundle LASECRE_REF=${RAMA:-} LASECRE_SIN_TAILSCALE=1 LASECRE_APNS_EQUIPO=TEAMPRUEBA $ENV_PRUEBA"
ORIGEN="http://127.0.0.1:8000/instalar.sh"
if [ -n "$GITHUB" ]; then
  ENTORNO="LASECRE_SIN_TAILSCALE=1 LASECRE_APNS_EQUIPO=TEAMPRUEBA $ENV_PRUEBA"
  ORIGEN="$URL_INSTALAR"
fi
PROVEEDORES="anthropic gemini openrouter deepseek openai-api xai zai kimi-coding minimax alibaba nvidia huggingface lmstudio ai-gateway custom openai-codex"
TOKEN_APNS="$(printf 'ab%.0s' $(seq 1 32))"

# --- una pasada por distro ---------------------------------------------------------

pasada() { # pasada <distro>: escribe $RES/<slug>.tsv (paso, estado, causa) y el log
  local d="$1" s c r f
  s="$(slug "$d")"; c="$(contenedor "$d")"; r="$RES/$s.tsv"; f="$RES/$s"
  mkdir -p "$f"; : >"$r"
  apunta() { printf '%s\t%s\t%s\n' "$1" "$2" "${3:-}" >>"$r"; }
  m() { marta "$c" "$@"; }
  app() { m "LASECRE_TOKEN='${TOKEN:-}' python3 /srv/cliente_onboarding.py $*"; }
  campo() { python3 -c 'import json,sys
d = json.loads(sys.stdin.read() or "null")
for k in sys.argv[1:]:
    d = d[int(k)] if isinstance(d, list) else (d or {}).get(k)
print(json.dumps(d, ensure_ascii=False) if isinstance(d, (dict, list)) else ("" if d is None else d))' "$@" 2>/dev/null; }
  salta() { local p; for p in "$@"; do apunta "$p" saltado "${MOTIVO:-}"; done; }
  local TOKEN="" MOTIVO=""

  # Imagen y máquina.
  local LIMPIA_IMAGEN="lasecre-limpia-$s" LIMPIA_VOLUMEN="lasecre-limpia-uv-$s"
  if ! ( flock 9; nice -n 10 docker build -q --build-arg BASE="$d" -t "$LIMPIA_IMAGEN" \
           -f "$LIMPIA_DIR/Dockerfile.distro" "$LIMPIA_DIR" >"$f/imagen.log" 2>&1 ) \
         9>"${TMPDIR:-/tmp}/lasecre-limpia-imagen.lock"; then
    apunta imagen rojo "no se construye la imagen de $d: $(tail -1 "$f/imagen.log")"
    MOTIVO="sin imagen"; salta limpio instalar doctor emparejar api onboarding apns reinicio modelo tras-modelo restos
    return
  fi
  borrar "$c"
  if ! arrancar "$c" "$SRV" >"$f/arrancar.log" 2>&1; then
    apunta imagen rojo "systemd no arranca en el contenedor de $d: $(tail -1 "$f/arrancar.log")"
    MOTIVO="sin máquina"; salta limpio instalar doctor emparejar api onboarding apns reinicio modelo tras-modelo restos
    return
  fi
  servidores() {
    docker exec "$c" systemd-run --quiet --unit srv-escaner \
      python3 -m http.server --bind 127.0.0.1 --directory /srv 8000 2>/dev/null || true
    m "systemd-run --user --quiet --unit falso-apns python3 /srv/falso_apns.py 8443 /home/marta/apns.jsonl" 2>/dev/null || true
  }
  servidores

  # limpio
  local sucio
  sucio="$(m 'for p in ~/.config/agents ~/.hermes ~/.local/state/secretaria-upc ~/.config/secretaria-upc; do [ -e "$p" ] && echo "$p"; done; command -v pw')"
  [ -z "$sucio" ] && apunta limpio verde "usuario nuevo sin nada del autor" || apunta limpio rojo "ya trae: $(echo $sucio)"

  # instalar
  m 'mkdir -p ~/.cache/falso-tailscale; openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out ~/AuthKey_PRUEBA0001.p8 2>/dev/null && chmod 600 ~/AuthKey_PRUEBA0001.p8'
  local t0=$(date +%s)
  if m "curl -fsSL $ORIGEN | env $ENTORNO LASECRE_APNS_P8=\$HOME/AuthKey_PRUEBA0001.p8 bash" >"$f/instalar.log" 2>&1; then
    apunta instalar verde "$(( $(date +%s) - t0 )) s"
  else
    local causa
    causa="$(grep -a '✗' "$f/instalar.log" | tail -1 | sed 's/\x1b\[[0-9;]*m//g; s/^✗ *//')"
    causa="${causa:-$(tail -1 "$f/instalar.log")}"
    if echo "$causa" | grep -q "no soporta"; then
      apunta instalar no-soportada "$causa"; MOTIVO="distro no soportada"
    else
      apunta instalar rojo "$causa"; MOTIVO="no instala"
    fi
    salta doctor emparejar api onboarding apns reinicio modelo tras-modelo restos
    return
  fi

  # El enlace y el gateway hablan con el APNs y el Tailscale falsos.
  m "for u in lasecre-enlace lasecre-gateway; do mkdir -p ~/.config/systemd/user/\$u.service.d
     printf '[Service]\nEnvironment=$ENV_PRUEBA\n' >~/.config/systemd/user/\$u.service.d/escaner.conf; done
     systemctl --user daemon-reload && systemctl --user restart lasecre-enlace lasecre-gateway" >/dev/null 2>&1
  salud() { local i; for i in $(seq 1 40); do m 'curl -fsS http://127.0.0.1:8649/salud' >/dev/null 2>&1 && return 0; sleep 1; done; return 1; }
  salud || true

  # doctor
  doctor() { # doctor <fichero> → "VERDE" o "FALTA …"
    m "env $ENV_PRUEBA secre doctor" >"$1" 2>/dev/null
    python3 - "$1" <<'EOF'
import json, sys
try:
    d = json.load(open(sys.argv[1]))
except ValueError:
    print("FALTA doctor no da JSON"); sys.exit()
bien = {c["id"]: c for c in d.get("chequeos", [])}
falta = [f"{i} ({(bien.get(i) or {}).get('detalle', 'no está')})" for i in
         ("servicios", "salud", "permisos", "tailscale", "serve", "apns") if not (bien.get(i) or {}).get("ok")]
print("FALTA " + "; ".join(falta) if falta else "VERDE")
EOF
  }
  local v
  v="$(doctor "$f/doctor-1.json")"
  [ "$v" = VERDE ] && apunta doctor verde "servicios, salud, permisos, tailscale, serve y apns" || apunta doctor rojo "${v#FALTA }"

  # emparejar
  local codigo
  codigo="$(m "env $ENV_PRUEBA secre setup emparejar --nombre escaner" | python3 -c 'import sys,re
m = re.search(r"[?&]c=([^&\"\\\\]+)", sys.stdin.read()); print(m.group(1) if m else "")')"
  TOKEN="$(m "python3 /srv/cliente_onboarding.py emparejar '$codigo'" | campo datos token)"
  if [ -n "$TOKEN" ]; then apunta emparejar verde "token de dispositivo"
  else apunta emparejar rojo "sin token (código «$codigo»)"; MOTIVO="sin emparejar"; salta api onboarding apns; fi

  if [ -n "$TOKEN" ]; then
    # api
    local malos="" ruta res
    for ruta in /api/instancia /api/onboarding /api/conexiones /api/actualizacion /api/issues; do
      res="$(app get "$ruta")"
      echo "$res" >"$f/get-$(basename "$ruta").json"
      [ "$(echo "$res" | campo codigo)" = 200 ] && echo "$res" | python3 -c 'import json,sys
d = json.load(sys.stdin)["datos"]; sys.exit(0 if isinstance(d, (dict, list)) else 1)' 2>/dev/null \
        || malos+=" $ruta→$(echo "$res" | campo codigo)"
    done
    [ -z "$malos" ] && apunta api verde "las cinco dan 200 con JSON" || apunta api rojo "fallan:$malos"

    # onboarding: sin el módulo upc, su nodo no sale (ni antes ni después del quiz de estudiante)
    local activos ids1 ids2
    activos="$(m "env $ENV_PRUEBA secre setup modulos" | campo activos)"
    ids1="$(app get /api/onboarding | python3 -c 'import json,sys
print(" ".join(f"{n["id"]}={n["estado"]}" for n in json.load(sys.stdin)["datos"]["nodos"]))' 2>/dev/null)"
    app put /api/onboarding/perfil "'{\"nombre\": \"Ana\", \"dedicacion\": \"estudio\", \"primero\": \"plazos\", \"tecnico\": false}'" >/dev/null
    ids2="$(app get /api/onboarding | python3 -c 'import json,sys
print(" ".join(f"{n["id"]}={n["estado"]}" for n in json.load(sys.stdin)["datos"]["nodos"]))' 2>/dev/null)"
    # Los nodos del núcleo; cualquier otro es de un módulo y solo sale si está activo.
    local de_modulos
    de_modulos="$(for n in $ids1 $ids2; do echo "${n%%=*}"; done | sort -u \
      | grep -vxE 'ordenador|modelo|correo|calendario|github' \
      | while read -r id; do echo "$activos" | grep -q "\"$id\"" || echo "$id"; done | tr '\n' ' ')"
    if echo "$activos" | grep -q '"upc"'; then
      apunta onboarding rojo "el módulo upc viene activado de serie: $activos"
    elif [ -n "$de_modulos" ]; then
      apunta onboarding rojo "enseña nodos de módulos no activados (${de_modulos% }): antes del quiz «$ids1»; estudiante «$ids2»"
    elif [ -z "$ids1" ]; then
      apunta onboarding rojo "GET /api/onboarding no da nodos"
    else
      apunta onboarding verde "módulos «${activos:-[]}»; nodos: $ids2"
    fi

    # apns
    local reg prueba linea
    reg="$(app post /api/dispositivo "'{\"app\": \"com.nicorosales.naru\", \"apns\": \"$TOKEN_APNS\", \"entorno\": \"produccion\", \"nombre\": \"iPhone del escáner\"}'")"
    prueba="$(app post /api/prueba "'{\"grupo\": \"correo\", \"urgencia\": \"alta\"}'")"
    sleep 1
    linea="$(m 'tail -1 ~/apns.jsonl 2>/dev/null')"
    echo "$reg" >"$f/apns-registro.json"; echo "$prueba" >"$f/apns-prueba.json"; echo "$linea" >"$f/apns-llegada.json"
    if [ -z "$linea" ]; then
      apunta apns rojo "al APNs falso no llega nada (registro: $(echo "$reg" | campo codigo) $(echo "$reg" | campo datos error); prueba: $(echo "$prueba" | campo codigo) $(echo "$prueba" | campo datos error))"
    else
      local kid iss cif tok
      kid="$(echo "$linea" | campo jwt_cabecera kid)"; iss="$(echo "$linea" | campo jwt_datos iss)"
      cif="$(echo "$linea" | campo cifrado)"; tok="$(echo "$linea" | campo token)"
      if [ "$kid" = PRUEBA0001 ] && [ "$iss" = TEAMPRUEBA ] && [ "$cif" = True ] && [ "$tok" = "$TOKEN_APNS" ]; then
        apunta apns verde "llega cifrado al dispositivo, JWT con kid $kid y equipo $iss (los de instancia.toml)"
      else
        apunta apns rojo "llega pero mal: kid=$kid iss=$iss cifrado=$cif token=${tok:0:8}…"
      fi
    fi
  fi

  # reinicio
  reinicio() { # reinicio <paso>
    if ! reiniciar "$c" >>"$f/reinicio.log" 2>&1; then apunta "$1" rojo "el contenedor no vuelve"; return; fi
    servidores
    local caidas="" u
    salud || caidas+=" /salud"
    for u in lasecre-gateway lasecre-enlace lasecre-actualizar.timer; do
      [ "$(m "systemctl --user is-active $u" 2>/dev/null)" = active ] || caidas+=" $u"
    done
    [ -z "$caidas" ] && apunta "$1" verde "los servicios vuelven solos y /salud responde" \
      || apunta "$1" rojo "tras reiniciar no vuelve:$caidas"
  }
  reinicio reinicio

  # modelo: cada proveedor con clave falsa; las unidades tienen que seguir sanas
  local rotos="" p cuerpo res est
  unidades_sanas() { # → "" si bien; si no, la causa
    local u exe malas=""
    for u in lasecre-gateway lasecre-enlace; do
      exe="$(m "systemctl --user show -p ExecStart --value $u" | sed -n 's/.*path=\([^ ;]*\).*/\1/p' | head -1)"
      if [ -z "$exe" ] || ! m "test -x '$exe'"; then malas+=" $u: ExecStart «${exe:-vacío}» no existe;"; continue; fi
      local i est=""
      for i in $(seq 1 20); do
        est="$(m "systemctl --user is-active $u" 2>/dev/null)"
        [ "$est" = active ] && break; sleep 1
      done
      [ "$est" = active ] || malas+=" $u: $est ($(m "systemctl --user show -p Result --value $u"));"
    done
    echo "$malas"
  }
  for p in $PROVEEDORES; do
    case "$p" in
      openai-codex) cuerpo="{\"proveedor\": \"$p\"}" ;;
      custom) cuerpo="{\"proveedor\": \"$p\", \"modelo\": \"modelo-x\", \"api\": \"http://127.0.0.1:9/v1\", \"clave\": \"falsa-escaner\"}" ;;
      *) cuerpo="{\"proveedor\": \"$p\", \"modelo\": \"modelo-x\", \"clave\": \"falsa-escaner\"}" ;;
    esac
    res="$(m "curl -sS -m 90 -X POST -H 'Content-Type: application/json' --data '$cuerpo' http://127.0.0.1:8649/api/setup/modelo")"
    echo "$p $res" >>"$f/modelo.log"
    est="$(unidades_sanas)"
    if [ -n "$est" ]; then
      printf '%s\t%s\n' "$p" "${est# }" >>"$f/modelo-rotos.tsv"
      rotos+=" $p"
      # Lo deja como lo dejaría el instalador para que el siguiente proveedor parta de sano.
      m "env $ENTORNO secre setup servicios" >/dev/null 2>&1 || true
    fi
  done
  if [ -z "$rotos" ]; then
    apunta modelo verde "$(echo $PROVEEDORES | wc -w) proveedores; las unidades siguen sanas"
  else
    # Una línea por causa, con los proveedores que la dan.
    apunta modelo rojo "$(python3 - "$f/modelo-rotos.tsv" "$(echo $PROVEEDORES | wc -w)" <<'EOF2'
import sys
causas = {}
for linea in open(sys.argv[1], encoding="utf-8"):
    p, causa = linea.rstrip("\n").split("\t", 1)
    causas.setdefault(causa.rstrip(";"), []).append(p)
print(" | ".join(f"{c} ({len(ps)} de {sys.argv[2]} proveedores: {', '.join(ps)})" for c, ps in causas.items()))
EOF2
)"
  fi
  reinicio tras-modelo

  # restos: nada con el nombre de la instancia del autor ni el Hermes de su caja
  local restos
  restos="$(m 'find ~ -xdev \( -name "*secretaria-upc*" -o -path "*/.hermes/hermes-agent" -o -path "*/.config/agents" \) 2>/dev/null | grep -v "^/home/marta/.local/share/lasecre/versiones/" | head -5')"
  [ -z "$restos" ] && apunta restos verde "ni ~/.hermes/hermes-agent ni rutas «secretaria-upc»" \
    || apunta restos rojo "crea: $(echo $restos)"

  m 'journalctl --user --no-pager -o cat -n 400' >"$f/journal.txt" 2>/dev/null || true
  [ -n "$CONSERVAR" ] || borrar "$c"
}

# --- correr ------------------------------------------------------------------------

titulo "distros: $DISTROS (de $PARALELO en $PARALELO)"
corriendo=0
for d in $DISTROS; do
  ( pasada "$d" ) >"$RES/$(slug "$d").salida" 2>&1 &
  corriendo=$((corriendo + 1))
  if [ "$corriendo" -ge "$PARALELO" ]; then wait -n; corriendo=$((corriendo - 1)); fi
done
wait

# --- informe -----------------------------------------------------------------------

PASOS="imagen limpio instalar doctor emparejar api onboarding apns reinicio modelo tras-modelo restos"
python3 - "$RES" "$PASOS" $DISTROS <<'EOF'
import sys
from pathlib import Path
res, pasos, distros = Path(sys.argv[1]), sys.argv[2].split(), sys.argv[3:]
marca = {"verde": "verde", "rojo": "ROJO", "no-soportada": "no soportada", "saltado": "—"}
tabla, causas, rojos = {}, [], 0
for d in distros:
    f = res / (d.replace(":", "-").replace("/", "-").replace(".", "-") + ".tsv")
    filas = {}
    for linea in (f.read_text(encoding="utf-8").splitlines() if f.exists() else []):
        paso, estado, causa = (linea.split("\t") + ["", ""])[:3]
        filas[paso] = (estado, causa)
    filas.setdefault("imagen", ("verde", "") if filas else ("rojo", "la pasada no dejó resultado"))
    tabla[d] = filas
    for paso in pasos:
        estado, causa = filas.get(paso, ("saltado", ""))
        if estado == "rojo":
            rojos += 1
        if estado in ("rojo", "no-soportada"):
            causas.append(f"- **{d} · {paso}** ({marca[estado]}): {causa}")
print("\n| paso | " + " | ".join(distros) + " |")
print("|---|" + "---|" * len(distros))
for paso in pasos:
    print(f"| {paso} | " + " | ".join(marca.get(tabla[d].get(paso, ('saltado',))[0], "?") for d in distros) + " |")
if causas:
    print("\nCausas:\n" + "\n".join(causas))
(res / "rojos").write_text(str(rojos))
EOF
rojos="$(cat "$RES/rojos" 2>/dev/null || echo 1)"
echo
echo "  tiempo total: $(( $(date +%s) - inicio )) s; rojos: $rojos"
if [ -n "$CONSERVAR" ]; then
  cp -r "$RES" "${TMPDIR:-/tmp}/lasecre-escaner-ultimo" 2>/dev/null && echo "  detalles en ${TMPDIR:-/tmp}/lasecre-escaner-ultimo"
fi
[ "$rojos" = 0 ] && echo "  escáner: VERDE" || echo "  escáner: ROJO"
[ "$rojos" = 0 ]
