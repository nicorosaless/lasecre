#!/usr/bin/env bash
# Instala lasecre (la secre) en tu propia máquina Linux o macOS, siempre encendida.
#
#   curl -fsSL <url-de-este-script> | bash
#
# Qué hace, en orden, y sin pisar nada que ya exista:
#   1. comprueba el sistema: Linux con systemd de usuario, o macOS con launchd
#      (y las herramientas de línea de órdenes de Xcode, que traen git); git y curl;
#   2. instala uv en ~/.local/bin si falta (uv baja Python 3.11 si no lo hay; sin sudo);
#   3. Tailscale: en Linux lo instala si falta (pide sudo una vez) y te deja su
#      enlace de login; en macOS usa la app (la de tailscale.com o la App Store);
#   4. baja lasecre y Hermes Agent en su versión fijada a ~/.local/share/lasecre:
#        versiones/<versión>/   el código de esa versión, solo lectura
#        hermes/<commit>/       Hermes y su venv, compartido entre versiones
#        actual, anterior       enlaces a la versión que corre y a la de antes
#      (docs/lasecre/plan-instalar.md §2.1; así se actualiza y se vuelve atrás);
#   5. deja el comando `secre` en ~/.local/bin;
#   6. te pide la RUTA de la clave de avisos (AuthKey_XXXXXXXXXX.p8), nunca su
#      contenido; se puede saltar y ponerla luego con `secre setup apns --p8 <ruta>`;
#   7. `secre setup dueno` y `secre setup servicios`: perfil, servicios y
#      timers (systemd de usuario en Linux, LaunchAgents en macOS: leer correo y
#      calendario cada 20 minutos, la memoria cada noche y las actualizaciones;
#      lasecre/unidades.py) y `tailscale serve` (solo dentro de tu tailnet);
#   8. te pide la clave de tu Composio (se puede saltar: la app la pide luego);
#   9. acaba con el QR para emparejar el iPhone. El resto se hace en la app.
#
# Volver a lanzarlo es seguro: lo que ya está igual no se toca.
# Funciona con el bash 3.2 de macOS y con las herramientas BSD (sin mapfile,
# arrays asociativos, `readlink -f`, `mv -T` ni `sha256sum`).
#
# Variables opcionales: LASECRE_DIR, LASECRE_REPO, LASECRE_REF (rama, etiqueta o
# commit), LASECRE_PERFIL, HERMES_REPO, LASECRE_APNS_P8 (ruta de la .p8, para no
# preguntar), LASECRE_APNS_EQUIPO (id del equipo de Apple, si el repo no lo trae),
# LASECRE_FUENTE (URL de las versiones publicadas: con ella se instala la última
# del canal, firmada, en vez de LASECRE_REF de git), LASECRE_CANAL (estable o
# nightly), LASECRE_FIRMANTES (fichero allowed_signers; por defecto, el de abajo),
# LASECRE_SIN_TAILSCALE=1 (no instala ni toca Tailscale; para pruebas) y, solo
# para las pruebas, SECRE_TAILSCALE, SECRE_SYSTEMCTL, SECRE_LAUNCHCTL y
# SECRE_LAUNCHD_PREFIJO (etiquetas de launchd de prueba).

set -euo pipefail
set +x  # la ruta de la clave no es secreta, pero nada de trazas aquí

LASECRE_DIR="${LASECRE_DIR:-$HOME/.local/share/lasecre}"
# El repo público (plan-nucleo §5).
LASECRE_REPO="${LASECRE_REPO:-https://github.com/nicorosaless/lasecre.git}"
LASECRE_REF="${LASECRE_REF:-main}"
LASECRE_PERFIL="${LASECRE_PERFIL:-$HOME/.hermes/profiles/lasecre}"
HERMES_REPO="${HERMES_REPO:-https://github.com/NousResearch/hermes-agent.git}"
# Solo si la versión no trae config/lasecre/hermes.commit (las viejas).
HERMES_COMMIT_DEFECTO="0957277f2f468bac22bbfcfa7c43029858c9597e"
HERMES_EXTRAS="${HERMES_EXTRAS:-messaging,mcp,anthropic,cli}"
# Las versiones firmadas del repo público (rama `versiones`). LASECRE_FUENTE=
# (vacía) instala desde git (LASECRE_REF), sin actualizaciones automáticas.
LASECRE_FUENTE="${LASECRE_FUENTE-https://raw.githubusercontent.com/nicorosaless/lasecre/versiones/}"
LASECRE_CANAL="${LASECRE_CANAL:-estable}"
# Las claves públicas que firman las versiones (igual que config/lasecre/firmantes).
# La del autor (la privada, en su `pw`). Para probar, LASECRE_FIRMANTES con una de usar y tirar.
FIRMANTES_DEFECTO='lasecre namespaces="lasecre-version" ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIDDP8Ze1IOnFVsEEbgu0D7L56YH+wLehEX0tl9UAcXTJ'

SO="$(uname -s)"
USUARIO="$(id -un)"   # $USER puede faltar (cron, contenedores, algunos `ssh orden`)
PUERTO_SERVE=8469     # el de lasecre/setup.py
BIN="$HOME/.local/bin"
APP_TAILSCALE="/Applications/Tailscale.app/Contents/MacOS/Tailscale"
APP_IPHONE="https://testflight.apple.com/join/sJ5nQHCr"
ESPEJO="$LASECRE_DIR/fuente.git"
MARCA="lasecre-instalar"

paso() { printf '\n\033[1m→ %s\033[0m\n' "$*"; }
nota() { printf '  %s\n' "$*"; }
falla() { printf '\n\033[31m✗ %s\033[0m\n' "$*" >&2; exit 1; }
hay_terminal() { { : </dev/tty; } 2>/dev/null; }

# En un VPS se entra como root y a veces no hay sudo. La entrada va del terminal
# (con `curl | bash`, la normal es este script).
como_root() {
  if [ "$(id -u)" = 0 ]; then "$@"
  elif ! command -v sudo >/dev/null; then return 1
  elif hay_terminal; then sudo "$@" </dev/tty
  else sudo -n "$@"
  fi
}

# La orden que instala paquetes en esta distro, para los mensajes.
orden_paquetes() { # orden_paquetes <paquete…>
  local g
  for g in apt-get dnf zypper pacman apk; do
    command -v "$g" >/dev/null || continue
    case "$g" in
      apt-get) echo "sudo apt install $*" ;;
      dnf) echo "sudo dnf install $*" ;;
      zypper) echo "sudo zypper install $*" ;;
      pacman) echo "sudo pacman -S $*" ;;
      apk) echo "sudo apk add $*" ;;
    esac
    return
  done
  echo "instala $* con el gestor de paquetes de tu sistema"
}

# La ruta real de un directorio (o de un enlace a uno), sin `readlink -f`.
real() { (cd -P "$1" 2>/dev/null && pwd -P); }

sha256() { # sha256 [fichero...] → el hash (de la entrada si no hay ficheros)
  if command -v sha256sum >/dev/null; then sha256sum "$@" | cut -d' ' -f1; else shasum -a 256 "$@" | cut -d' ' -f1; fi
}

comprobar_sistema() {
  paso "Compruebo la máquina"
  case "$SO" in
    Linux) comprobar_linux ;;
    Darwin) comprobar_mac ;;
    *) falla "lasecre no soporta esta máquina ($SO): necesita Linux o macOS." ;;
  esac
}

comprobar_mac() {
  # /usr/bin/git es un aviso para instalar las herramientas de Xcode si faltan.
  if ! git --version >/dev/null 2>&1; then
    xcode-select --install >/dev/null 2>&1 || true
    falla "Faltan las herramientas de línea de órdenes de Xcode (traen git). Acepta la ventana que acaba de salir (o lanza 'xcode-select --install') y vuelve a lanzar esto."
  fi
  for orden in curl tar launchctl; do
    command -v "$orden" >/dev/null || falla "Falta '$orden'."
  done
  if ! "${SECRE_LAUNCHCTL:-launchctl}" print "gui/$(id -u)" >/dev/null 2>&1; then
    nota "No hay sesión gráfica abierta: los servicios irán al dominio de usuario y se pararán al cerrar sesión."
    nota "Entra en el Mac con tu usuario (y activa el inicio de sesión automático) para que la secre siga encendida."
  fi
  local reposo
  reposo="$(pmset -g 2>/dev/null | awk '$1 == "sleep" {print $2; exit}')"
  if [ -n "$reposo" ] && [ "$reposo" != "0" ]; then
    nota "Este Mac se duerme a los $reposo min sin uso, y dormida la secre no contesta. Para evitarlo:"
    nota "  Ajustes del Sistema › Energía (o Batería › Opciones): «Evitar que el Mac entre en reposo automáticamente»."
  fi
  nota "macOS con launchd: bien. Los servicios irán a ~/Library/LaunchAgents y sus logs a ~/Library/Logs/lasecre."
}

comprobar_linux() {
  local distro
  distro="$( (. /etc/os-release 2>/dev/null && echo "${PRETTY_NAME:-${ID:-}}") || true)"
  distro="${distro:-Linux}"
  # Sin systemd (Alpine, Void, contenedores sin init…) no hay servicios de usuario.
  if [ -z "${SECRE_SYSTEMCTL:-}" ] && [ ! -d /run/systemd/system ]; then
    falla "lasecre no soporta esta máquina ($distro): necesita systemd para dejar la secre encendida."
  fi
  for orden in git curl tar; do
    command -v "$orden" >/dev/null || falla "Falta '$orden'. Instálalo ($(orden_paquetes "$orden")) y vuelve a lanzar esto."
  done
  if ! "${SECRE_SYSTEMCTL:-systemctl}" --user show-environment >/dev/null 2>&1; then
    falla "No hay systemd de usuario en esta sesión. Entra por SSH o en una sesión normal."
  fi
  if command -v loginctl >/dev/null && [ "$(loginctl show-user "$USUARIO" -p Linger --value 2>/dev/null)" != "yes" ]; then
    nota "Para que la secre siga encendida sin sesión abierta hace falta 'linger':"
    nota "  sudo loginctl enable-linger $USUARIO"
    como_root loginctl enable-linger "$USUARIO" || nota "No lo he podido activar; hazlo luego a mano."
  fi
  nota "$distro con systemd de usuario: bien."
  if compgen -G "/sys/class/power_supply/BAT*" >/dev/null; then
    nota "Es un portátil: si se suspende o lo cierras, la secre no contesta hasta que vuelva. Déjalo enchufado y abierto."
  fi
}

# La CLI de Tailscale: `tailscale` en el PATH o, en macOS, la de la app.
cli_tailscale() {
  if [ -n "${SECRE_TAILSCALE:-}" ]; then printf '%s\n' "$SECRE_TAILSCALE"
  elif command -v tailscale >/dev/null; then command -v tailscale
  elif [ "$SO" = "Darwin" ] && [ -x "$APP_TAILSCALE" ]; then printf '%s\n' "$APP_TAILSCALE"
  fi
}

instalar_uv() {
  export SECRE_PATH_ORIGINAL="$PATH"   # el de tu terminal: `secre emparejar` mira si ya se encuentra ahí
  export PATH="$BIN:$PATH"
  if command -v uv >/dev/null; then
    nota "uv ya está ($(uv --version))."
    return
  fi
  paso "Instalo uv (gestor de Python) en ~/.local/bin"
  curl -LsSf https://astral.sh/uv/install.sh | env UV_NO_MODIFY_PATH=1 sh >/dev/null
  command -v uv >/dev/null || falla "No he podido instalar uv."
}

instalar_tailscale() {
  if [ "${LASECRE_SIN_TAILSCALE:-}" = "1" ]; then
    nota "Tailscale: saltado (LASECRE_SIN_TAILSCALE=1)."
    return
  fi
  paso "Tailscale (la red privada entre tu iPhone y esta máquina)"
  if [ "$SO" = "Darwin" ]; then
    tailscale_mac
    return
  fi
  if ! command -v tailscale >/dev/null; then
    nota "No está instalado. Lo instalo con el script oficial (puede pedir tu contraseña de sudo)."
    curl -fsSL https://tailscale.com/install.sh | sh
  fi
  # Instalado pero parado (unas distros no arrancan lo que instalan).
  if [ -d /run/systemd/system ] && ! systemctl is-active --quiet tailscaled 2>/dev/null; then
    como_root systemctl enable --now tailscaled >/dev/null 2>&1 || nota "No he podido arrancar tailscaled: sudo systemctl enable --now tailscaled"
  fi
  # Sin operador, `tailscale serve` y `tailscale up` piden root cada vez.
  [ "$(id -u)" = 0 ] || como_root tailscale set --operator="$USUARIO" 2>/dev/null || true
  if ! tailscale status >/dev/null 2>&1; then
    entrar_tailscale || falla "Tailscale sigue sin sesión. Lanza 'sudo tailscale up --operator=$USUARIO' y repite esto."
  fi
  nota "Tailscale conectado."
}

# El enlace y el QR salen por la salida de errores de `tailscale up`: no se tapa nunca.
entrar_tailscale() {
  # Con sesión pero apagado (`tailscale down`): encenderlo tal como estaba, sin tocar su configuración.
  case "$(tailscale status 2>&1 || true)" in
    *"is stopped"*) tailscale up </dev/null >/dev/null 2>&1 || como_root tailscale up >/dev/null 2>&1
                    tailscale status >/dev/null 2>&1 && return 0 ;;
  esac
  nota "Escanea este QR con el iPhone (o abre el enlace) y entra con tu cuenta de Tailscale."
  nota "Que sea personal (Gmail, GitHub, Apple). Con la de la uni o el trabajo compartirías red con toda su gente."
  nota "En el iPhone, usa esa misma cuenta en la app de Tailscale."
  local qr=() ayuda
  ayuda="$(tailscale up --help 2>&1 || true)"
  case "$ayuda" in *--qr*) qr=(--qr) ;; esac
  # Si ya estaba configurado (Omarchy lo deja con --accept-routes), `up` exige repetir cada opción.
  # Se le repite la única que pone un instalador conocido.
  case "$(como_root tailscale debug prefs 2>/dev/null || true)" in *'"RouteAll": true'*) qr+=(--accept-routes) ;; esac
  if [ "$(id -u)" = 0 ]; then tailscale up ${qr[@]+"${qr[@]}"} </dev/null
  else tailscale up --operator="$USUARIO" ${qr[@]+"${qr[@]}"} </dev/null \
    || como_root tailscale up --operator="$USUARIO" ${qr[@]+"${qr[@]}"}
  fi
}

# Un tailnet nuevo no tiene HTTPS: `tailscale serve` da un enlace para activarlo y espera. Se
# lanza aquí, a la vista, porque `secre setup servicios` se queda con su salida.
publicar_en_tailnet() {
  [ "${LASECRE_SIN_TAILSCALE:-}" = "1" ] && return 0
  local ts puesto
  ts="$(cli_tailscale)"
  [ -n "$ts" ] || return 0
  puesto="$("$ts" serve status --json 2>/dev/null || true)"
  case "$puesto" in *"\"$PUERTO_SERVE\""*) return 0 ;; esac
  paso "Publico la secre dentro de tu Tailscale (solo la ven tus aparatos)"
  nota "Si Tailscale te da un enlace para activar HTTPS, ábrelo, acéptalo y espera aquí."
  "$ts" serve --bg "--https=$PUERTO_SERVE" "http://127.0.0.1:${SECRE_PUERTO_ENLACE:-8649}" </dev/null \
    || falla "Tailscale no ha publicado la secre. Activa HTTPS en https://login.tailscale.com/admin/dns y vuelve a lanzar esto."
}

# En macOS no se instala nada con sudo: la app de Tailscale la pone la persona.
tailscale_mac() {
  local ts
  ts="$(cli_tailscale)"
  if [ -z "$ts" ]; then
    nota "Falta la app de Tailscale. Bájala de https://tailscale.com/download/mac (o de la App Store),"
    nota "ábrela, entra con tu cuenta (la misma que pondrás en el iPhone) y vuelve a lanzar esto."
    open "https://tailscale.com/download/mac" >/dev/null 2>&1 || true
    falla "Sin Tailscale no hay forma de llegar a la secre desde el iPhone."
  fi
  export SECRE_TAILSCALE="$ts"
  if ! "$ts" status >/dev/null 2>&1; then
    nota "Tailscale no tiene la sesión abierta. Abro la app: entra con tu cuenta."
    open -a Tailscale >/dev/null 2>&1 || true
    "$ts" up 2>/dev/null || true
    "$ts" status >/dev/null 2>&1 || falla "Tailscale sigue sin sesión. Entra en la app y vuelve a lanzar esto."
  fi
  nota "Tailscale conectado ($ts)."
}

# Deja el enlace `nombre` apuntando a `destino` de una vez (rename atómico).
enlazar() { # enlazar <destino relativo> <enlace>
  ln -sfn "$1" "$2.tmp.$$"
  if [ "$SO" = "Darwin" ]; then
    mv -fh "$2.tmp.$$" "$2"  # BSD: -h no entra en el directorio al que apunta el enlace
  else
    mv -Tf "$2.tmp.$$" "$2"
  fi
}

bajar_fuente() {
  if [ -d "$ESPEJO" ]; then
    git -C "$ESPEJO" remote set-url origin "$LASECRE_REPO"
    git -C "$ESPEJO" fetch --quiet --prune --tags origin '+refs/heads/*:refs/heads/*'
  else
    mkdir -p "$LASECRE_DIR"
    git clone --quiet --bare "$LASECRE_REPO" "$ESPEJO.tmp.$$"
    mv "$ESPEJO.tmp.$$" "$ESPEJO"
  fi
}

instalar_version() { # → VERSION, VDIR
  local sha
  sha="$(git -C "$ESPEJO" rev-parse --verify --quiet "$LASECRE_REF^{commit}")" \
    || falla "No encuentro '$LASECRE_REF' en $LASECRE_REPO."
  VERSION="git-${sha:0:12}"
  VDIR="$LASECRE_DIR/versiones/$VERSION"
  if [ -f "$VDIR/VERSION.json" ]; then
    nota "La versión $VERSION ya está bajada."
    return
  fi
  local tmp="$VDIR.tmp.$$"
  rm -rf "$tmp"
  mkdir -p "$tmp"
  git -C "$ESPEJO" archive "$sha" | tar -x -C "$tmp"
  printf '{"version": "%s", "commit": "%s", "origen": "git"}\n' "$VERSION" "$sha" >"$tmp/VERSION.json"
  chmod -R a-w "$tmp"
  chmod u+w "$tmp"  # para poder añadir el enlace .hermes
  mv "$tmp" "$VDIR"
}

# Hermes se fija a un commit de NousResearch/hermes-agent más los parches de la
# versión (config/lasecre/hermes-parches/*.patch). Cada combinación va en su
# carpeta, hermes/<commit>[-<hash de los parches>], y la comparten las versiones.
hermes_id() { # hermes_id <commit> <dir de parches>
  local lista=("$2"/*.patch)
  if [ -e "${lista[0]}" ]; then
    printf '%s-%s\n' "$1" "$(cat "${lista[@]}" | sha256 | cut -c1-8)"
  else
    printf '%s\n' "$1"
  fi
}

# Lo que va al venv de Hermes además de sus extras: config/lasecre/dependencias-extra.txt
# de la versión (la misma lista que usa lasecre/actualizar.py). Sin fichero, las de siempre.
dependencias_extra() { # <dir config/lasecre> → un paquete por línea
  if [ -f "$1/dependencias-extra.txt" ]; then
    sed -e 's/#.*//' -e 's/[[:space:]]//g' "$1/dependencias-extra.txt" | grep -v '^$' || true
  else
    printf '%s\n' ddgs trafilatura readability-lxml
  fi
}

# Buscar y leer en internet sin claves ni nube (`secre-local`,
# lasecre/busqueda_local.py). No van en los extras de Hermes. `.extras` guarda la
# lista instalada: si la versión trae otra, se instala aunque Hermes ya estuviera.
instalar_dependencias_extra() { # <dir de hermes> <dir config/lasecre>
  local dir="$1" lista
  lista="$(dependencias_extra "$2")"
  [ -n "$lista" ] || return 0
  [ "$(cat "$dir/.extras" 2>/dev/null)" = "$lista" ] && return 0
  # shellcheck disable=SC2086
  if VIRTUAL_ENV="$dir/venv" UV_NO_CONFIG=1 uv pip install --quiet $lista; then
    printf '%s\n' "$lista" >"$dir/.extras"
  else
    nota "No he podido instalar $(printf '%s' "$lista" | tr '\n' ' '): la secre buscará peor o no buscará en internet hasta que los instales (mira: secre doctor)."
  fi
}

instalar_hermes() { # <commit> <id> <dir de parches> → HERMES_VENV
  local commit="$1" dir="$LASECRE_DIR/hermes/$2" parches="$3"
  HERMES_VENV="$dir/venv"
  if [ -f "$dir/.listo" ] && [ -x "$HERMES_VENV/bin/python" ]; then
    nota "Hermes $2 ya está."
    instalar_dependencias_extra "$dir" "$(dirname "$parches")"
    return
  fi
  mkdir -p "$dir"
  if [ ! -d "$dir/.git" ]; then
    git -C "$dir" init --quiet
    git -C "$dir" remote add origin "$HERMES_REPO"
  fi
  git -C "$dir" fetch --quiet --depth 1 origin "$commit" \
    || falla "No he podido bajar Hermes ${commit:0:7} de $HERMES_REPO."
  git -C "$dir" -c advice.detachedHead=false checkout --quiet --force FETCH_HEAD
  git -C "$dir" clean -fdq -e venv
  [ "$(git -C "$dir" rev-parse HEAD)" = "$commit" ] || falla "Hermes no está en la versión fijada."
  local p
  for p in "$parches"/*.patch; do
    [ -e "$p" ] || continue
    git -C "$dir" apply "$p" || falla "No he podido aplicar a Hermes el parche $(basename "$p")."
  done
  [ -x "$HERMES_VENV/bin/python" ] || (cd "$dir" && UV_NO_CONFIG=1 uv venv --quiet venv --python 3.11)
  (cd "$dir" && VIRTUAL_ENV="$HERMES_VENV" UV_NO_CONFIG=1 uv pip install --quiet -e ".[$HERMES_EXTRAS]") \
    || falla "No he podido instalar Hermes."
  touch "$dir/.listo"
  instalar_dependencias_extra "$dir" "$(dirname "$parches")"
}

json_campo() { # json_campo <campo> [subcampo] < json
  python3 -c 'import json,sys
d = json.load(sys.stdin)
for k in sys.argv[1:]: d = d[k]
print(d)' "$@"
}

instalar_version_canal() { # → VERSION, VDIR (la última del canal, firmada)
  local base="${LASECRE_FUENTE%/}/" t firmantes indice manifiesto sha url
  command -v python3 >/dev/null || falla "Falta python3 para leer las versiones publicadas."
  command -v ssh-keygen >/dev/null || falla "Falta ssh-keygen para comprobar la firma ($(orden_paquetes openssh-client))."
  t="$(mktemp -d)"
  firmantes="${LASECRE_FIRMANTES:-$t/firmantes}"
  [ -n "${LASECRE_FIRMANTES:-}" ] || printf '%s\n' "$FIRMANTES_DEFECTO" >"$firmantes"
  grep -q 'ssh-' "$firmantes" || { rm -rf "$t"; falla "Este instalador no trae la clave pública de publicación."; }
  curl -fsSL "${base}canales/$LASECRE_CANAL.json" -o "$t/indice.json" \
    || { rm -rf "$t"; falla "No encuentro el canal $LASECRE_CANAL en $LASECRE_FUENTE."; }
  indice="$(json_campo manifiesto <"$t/indice.json")"
  manifiesto="$(python3 -c 'import sys, urllib.parse as u; print(u.urljoin(sys.argv[1], sys.argv[2]))' \
    "${base}canales/$LASECRE_CANAL.json" "$indice")"
  curl -fsSL "$manifiesto" -o "$t/m.json" && curl -fsSL "$manifiesto.sig" -o "$t/m.json.sig" \
    || { rm -rf "$t"; falla "No puedo bajar el manifiesto de $LASECRE_CANAL."; }
  ssh-keygen -Y verify -f "$firmantes" -I lasecre -n lasecre-version -s "$t/m.json.sig" <"$t/m.json" >/dev/null 2>&1 \
    || { rm -rf "$t"; falla "La firma de la versión publicada no es válida. No instalo nada."; }
  [ "$(json_campo canal <"$t/m.json")" = "$LASECRE_CANAL" ] || { rm -rf "$t"; falla "El índice mezcla canales."; }
  VERSION="$(json_campo version <"$t/m.json")"
  case "$VERSION" in ''|.*|*/*) rm -rf "$t"; falla "Versión publicada no válida." ;; esac
  VDIR="$LASECRE_DIR/versiones/$VERSION"
  if [ -f "$VDIR/VERSION.json" ]; then
    nota "La versión $VERSION ya está bajada."
    rm -rf "$t"
    return
  fi
  sha="$(json_campo tarball sha256 <"$t/m.json")"
  url="$(python3 -c 'import sys, urllib.parse as u; print(u.urljoin(sys.argv[1], sys.argv[2]))' \
    "$manifiesto" "$(json_campo tarball url <"$t/m.json")")"
  curl -fsSL "$url" -o "$t/v.tar.gz" || { rm -rf "$t"; falla "No puedo bajar $url."; }
  [ "$(sha256 "$t/v.tar.gz")" = "$sha" ] || { rm -rf "$t"; falla "El código bajado no coincide con su firma."; }
  local tmp="$VDIR.tmp.$$"
  rm -rf "$tmp"
  mkdir -p "$tmp"
  tar -xzf "$t/v.tar.gz" -C "$tmp" --no-same-owner
  python3 -c 'import json,sys
m = json.load(open(sys.argv[1]))
info = {"version": m["version"], "commit": m["commit"], "canal": m["canal"], "secuencia": m["secuencia"],
        "esquema": m.get("esquema", 0), "hermes": m["hermes"], "app_minima": m.get("app_minima", ""), "origen": "canal"}
json.dump(info, open(sys.argv[2], "w"), indent=2)' "$t/m.json" "$tmp/VERSION.json"
  rm -rf "$t"
  chmod -R a-w "$tmp"
  chmod u+w "$tmp"
  mv "$tmp" "$VDIR"
}

instalar_codigo() {
  paso "Bajo lasecre y Hermes Agent a $LASECRE_DIR"
  if [ -n "$LASECRE_FUENTE" ]; then
    instalar_version_canal
  else
    bajar_fuente || falla "No he podido bajar lasecre de $LASECRE_REPO. ¿Tienes acceso al repositorio?"
    instalar_version
  fi
  local hermes id
  hermes="$(tr -d '[:space:]' <"$VDIR/config/lasecre/hermes.commit" 2>/dev/null || true)"
  hermes="${hermes:-$HERMES_COMMIT_DEFECTO}"
  id="$(hermes_id "$hermes" "$VDIR/config/lasecre/hermes-parches")"
  instalar_hermes "$hermes" "$id" "$VDIR/config/lasecre/hermes-parches"
  [ "$(readlink "$VDIR/.hermes" 2>/dev/null)" = "../../hermes/$id/venv" ] \
    || enlazar "../../hermes/$id/venv" "$VDIR/.hermes"
  local antes
  antes="$(readlink "$LASECRE_DIR/actual" 2>/dev/null || true)"
  if [ "$antes" != "versiones/$VERSION" ]; then
    [ -n "$antes" ] && enlazar "$antes" "$LASECRE_DIR/anterior"
    enlazar "versiones/$VERSION" "$LASECRE_DIR/actual"
  fi
  nota "lasecre $VERSION, Hermes $id."
}

instalar_orden() {
  paso "Dejo el comando 'secre' en ~/.local/bin"
  mkdir -p "$BIN"
  local destino="$BIN/secre"
  if [ -e "$destino" ] && ! grep -qE "$MARCA|naru-instalar" "$destino" 2>/dev/null; then
    destino="$BIN/lasecre"
    nota "Ya tienes otro 'secre'; este se llama 'lasecre'."
  fi
  cat >"$destino.tmp.$$" <<EOF
#!/usr/bin/env bash
# $MARCA: lo escribe scripts/instalar.sh. Se regenera en cada pasada.
# Corre la versión a la que apunta $LASECRE_DIR/actual.
set -e
V="\$(cd -P "$LASECRE_DIR/actual" 2>/dev/null && pwd -P)" || { echo "lasecre no está instalada en $LASECRE_DIR" >&2; exit 1; }
export SECRE_PERFIL="\${SECRE_PERFIL:-$LASECRE_PERFIL}"
export SECRE_HERMES="\${SECRE_HERMES:-\$(cd -P "\$V/.hermes" && pwd -P)}"
export PYTHONPATH="\$V\${PYTHONPATH:+:\$PYTHONPATH}"
exec "\$SECRE_HERMES/bin/python" -m lasecre.cli "\$@"
EOF
  chmod 0755 "$destino.tmp.$$"
  mv -f "$destino.tmp.$$" "$destino"
  SECRE="$destino"
}

detalle() { # lee el `detalle` del JSON de una orden `secre`, sin el resto
  "$HERMES_VENV/bin/python" -c 'import json,sys
try: print(json.load(sys.stdin).get("detalle", ""))
except ValueError: print("")'
}

# La clave se escribe a ciegas y va por la entrada de `secre`: ni en argv ni en el entorno.
clave_composio() {
  paso "Composio (con esto leo tu correo y tu calendario)"
  local clave salida intento
  salida="$("$SECRE" setup composio 2>/dev/null || true)"
  case "$salida" in *'"estado": "hecho"'*) nota "Tu clave ya está puesta."; return ;; esac
  if ! hay_terminal; then
    nota "Saltado: la app te la pedirá al conectar Google."
    return
  fi
  nota "1. Abre https://dashboard.composio.dev/~/project/settings/api-keys y entra o crea tu cuenta."
  nota "2. Pulsa «Create API Key», marca «Write All» y cópiala."
  nota "3. Pégala aquí (no se ve al pegarla). Intro para saltar: la app te la pedirá."
  for intento in 1 2 3; do
    printf '  API key: '
    IFS= read -rs clave </dev/tty || clave=""
    printf '\n'
    [ -n "$clave" ] || { nota "Saltado."; return; }
    if salida="$(printf '%s\n' "$clave" | "$SECRE" setup composio --clave-stdin 2>/dev/null)"; then
      nota "$(printf '%s' "$salida" | detalle)."
      return
    fi
    nota "$(printf '%s' "$salida" | detalle)."
  done
  nota "Sigo sin ella: la app te la pedirá."
}

clave_avisos() {
  paso "Clave de avisos (para que lleguen al iPhone aunque la app esté cerrada)"
  local ruta="${LASECRE_APNS_P8:-}" puestas=("${XDG_CONFIG_HOME:-$HOME/.config}"/lasecre/apns/AuthKey_*.p8)
  if [ -z "$ruta" ] && [ -e "${puestas[0]}" ]; then
    nota "Ya está puesta. Para cambiarla: $SECRE setup apns --p8 <ruta>"
    return
  fi
  if [ -z "$ruta" ] && hay_terminal; then
    nota "Con la invitación te pasaron un fichero AuthKey_XXXXXXXXXX.p8."
    nota "Escribe su ruta en este ordenador. Si lo tienes en otro, escribe «pegar». Intro para saltar."
    printf '  Ruta: '
    IFS= read -r ruta </dev/tty || ruta=""
    if [ "$ruta" = "pegar" ]; then clave_avisos_pegada; return; fi
  fi
  if [ -z "$ruta" ]; then
    nota "Saltado. Ponla cuando quieras: $SECRE setup apns --p8 <ruta>"
    return
  fi
  local salida
  local extra=()
  [ -n "${LASECRE_APNS_EQUIPO:-}" ] && extra=(--equipo "$LASECRE_APNS_EQUIPO")
  # ${extra[@]+…}: con `set -u`, bash 3.2 da por no definido un array vacío.
  if salida="$("$SECRE" setup apns --p8 "$ruta" ${extra[@]+"${extra[@]}"} 2>/dev/null)"; then
    nota "$(printf '%s' "$salida" | detalle)"
  else
    nota "No la he podido poner: $(printf '%s' "$salida" | detalle)"
    nota "Sigue sin ella y ponla luego: $SECRE setup apns --p8 <ruta>"
  fi
}

# El contenido de una .p8 pegado a ciegas. No toca el disco ni argv: va por la entrada de `secre`.
clave_avisos_pegada() {
  local pem="" linea salida n=0
  nota "Abre el fichero con un editor de texto, copia todo su contenido y pégalo aquí (no se ve)."
  # El eco se apaga una vez para todas las líneas: entre dos `read -s` se vería parte de la clave.
  stty -echo </dev/tty
  trap 'stty echo </dev/tty' EXIT
  while [ "$n" -lt 20 ]; do
    IFS= read -r -t 120 linea </dev/tty || break
    pem="$pem$linea
"
    case "$linea" in *"END PRIVATE KEY"*) break ;; esac
    n=$((n + 1))
  done
  stty echo </dev/tty
  trap - EXIT
  if salida="$(printf '%s' "$pem" | "$SECRE" setup apns --p8-stdin 2>/dev/null)"; then
    nota "$(printf '%s' "$salida" | detalle)"
  else
    nota "No la he podido poner: $(printf '%s' "$salida" | detalle)"
    nota "Sigue sin ella y ponla luego: $SECRE setup apns --p8 <ruta>"
  fi
}

configurar() {
  paso "Configuro la instancia"
  "$SECRE" setup dueno >/dev/null || nota "Dueño: pendiente (se fija al entrar en la web)."
  local salida
  salida="$("$SECRE" setup servicios)" \
    || falla "No he podido arrancar los servicios ($(printf '%s' "$salida" | detalle)). Mira: $SECRE doctor"
}

emparejar() {
  paso "Listo. Ahora, en el iPhone"
  nota "1. Instala Tailscale y entra con la misma cuenta que aquí."
  nota "2. Instala La secre: $APP_IPHONE"
  if ! hay_terminal; then   # lo lanza un agente: el código de emparejar no es para él
    nota "3. En tu terminal, lanza '$SECRE emparejar' y escanea su QR desde la app."
    return
  fi
  nota "3. Ábrela, toca «Escanear el QR» y apunta a este:"
  printf '\n'
  "$SECRE" emparejar || nota "No he podido hacer el QR. Vuelve a probar con: $SECRE emparejar"
  nota "Si algo no va: $SECRE doctor"
}

configurar_actualizar() {
  [ -n "$LASECRE_FUENTE" ] || return 0
  paso "Actualizaciones: canal $LASECRE_CANAL, cada noche"
  "$SECRE" actualizar --fuente "$LASECRE_FUENTE" --canal "$LASECRE_CANAL" >/dev/null \
    || nota "No he podido guardar la fuente de versiones; mira: $SECRE actualizar"
  if [ -n "${LASECRE_FIRMANTES:-}" ]; then
    install -d -m 700 "${XDG_CONFIG_HOME:-$HOME/.config}/lasecre"
    install -m 644 "$LASECRE_FIRMANTES" "${XDG_CONFIG_HOME:-$HOME/.config}/lasecre/firmantes"
  fi
}

main() {
  comprobar_sistema
  instalar_uv
  instalar_tailscale
  instalar_codigo
  instalar_orden
  clave_avisos
  configurar_actualizar
  publicar_en_tailnet
  configurar
  clave_composio
  emparejar
}

main "$@"
