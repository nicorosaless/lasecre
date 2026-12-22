# Funciones del arnés de máquina limpia (se carga con `.`).
#
# Cada pasada arranca un contenedor `lasecre-limpia-<pasada>` con systemd de
# verdad (Dockerfile), 4 GB y 4 CPU, sin puertos publicados, y lo borra al
# salir. La caché de uv vive en el volumen `lasecre-limpia-uv` para no bajar
# Python y las ruedas en cada pasada; `limpiar_todo` lo quita.

LIMPIA_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LIMPIA_REPO="$(cd "$LIMPIA_DIR/../.." && pwd)"
LIMPIA_IMAGEN="lasecre-limpia:latest"
LIMPIA_VOLUMEN="lasecre-limpia-uv"

ok() { printf '  \033[32mok\033[0m   %s\n' "$*"; }
rojo() { printf '  \033[31mROJO\033[0m %s\n' "$*"; FALLOS=$((FALLOS + 1)); }
titulo() { printf '\n== %s\n' "$*"; }
FALLOS=0

# Dos pasadas a la vez no pueden construir (ni podar) a la vez: el prune de una
# borra capas que la otra está escribiendo.
imagen() {
  (
    flock 9
    nice -n 10 docker build -q -t "$LIMPIA_IMAGEN" -f "$LIMPIA_DIR/Dockerfile" "$LIMPIA_DIR" >/dev/null
    docker image prune -f --filter label=lasecre-limpia=1 >/dev/null 2>&1 || true
  ) 9>"${TMPDIR:-/tmp}/lasecre-limpia-imagen.lock"
}

# El worktree tal cual (también lo no commiteado) como bundle de git con una
# sola rama, sin tocar el índice ni las ramas del repo. Sin la capa de la instancia del
# autor (config/instancia), que no sale al repo público; con LIMPIA_CON_CAPA=1, entera.
bundle() { # bundle <destino> → imprime el nombre de la rama
  local destino="$1" indice rama arbol commit
  indice="$(mktemp)"
  rama="limpia-$$"
  GIT_INDEX_FILE="$indice" git -C "$LIMPIA_REPO" read-tree HEAD
  GIT_INDEX_FILE="$indice" git -C "$LIMPIA_REPO" add -A
  [ "${LIMPIA_CON_CAPA:-}" = 1 ] || GIT_INDEX_FILE="$indice" git -C "$LIMPIA_REPO" rm -rq --cached --ignore-unmatch config/instancia
  arbol="$(GIT_INDEX_FILE="$indice" git -C "$LIMPIA_REPO" write-tree)"
  rm -f "$indice"
  commit="$(git -C "$LIMPIA_REPO" commit-tree "$arbol" -p HEAD -m "pasada limpia")"
  git -C "$LIMPIA_REPO" update-ref "refs/heads/$rama" "$commit"
  git -C "$LIMPIA_REPO" bundle create "$destino" "refs/heads/$rama" >/dev/null 2>&1
  git -C "$LIMPIA_REPO" update-ref -d "refs/heads/$rama"
  echo "$rama"
}

# LIMPIA_DOCKER_EXTRA: más argumentos de `docker run` (p. ej. publicar un puerto en 127.0.0.1).
arrancar() { # arrancar <nombre> <carpeta servida en /srv>
  docker volume create --label lasecre-limpia=1 "$LIMPIA_VOLUMEN" >/dev/null
  docker run -d --name "$1" --hostname lasecre-limpia --label lasecre-limpia=1 \
    --memory 4g --cpus 4 --cgroupns=private --cap-add SYS_ADMIN \
    --security-opt apparmor=unconfined --tmpfs /run --tmpfs /run/lock \
    -v "$2:/srv:ro" -v "$LIMPIA_VOLUMEN:/var/cache/uv" ${LIMPIA_DOCKER_EXTRA:-} \
    "$LIMPIA_IMAGEN" >/dev/null
  esperar_systemd "$1"
  docker exec "$1" bash -c 'install -d -o marta -g marta /var/cache/uv/marta && loginctl enable-linger marta'
  esperar_usuario "$1"
}

esperar_systemd() {
  local i s
  for i in $(seq 1 30); do
    s="$(docker exec "$1" systemctl is-system-running 2>/dev/null || true)"
    case "$s" in running|degraded) return 0 ;; esac
    sleep 1
  done
  echo "systemd no arranca en $1 ($s)" >&2
  return 1
}

esperar_usuario() {
  local i
  for i in $(seq 1 15); do
    docker exec "$1" systemctl is-active --quiet user@"$(docker exec "$1" id -u marta)".service && return 0
    sleep 1
  done
  echo "el systemd de marta no arranca en $1" >&2
  return 1
}

# Como marta en una sesión normal (lo que daría entrar por SSH).
marta() { # marta <contenedor> <orden bash>
  local c="$1"; shift
  local uid
  uid="$(docker exec "$c" id -u marta)"
  docker exec -i -u marta -w /home/marta \
    -e HOME=/home/marta -e USER=marta -e LOGNAME=marta \
    -e XDG_RUNTIME_DIR="/run/user/$uid" -e DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$uid/bus" \
    -e UV_CACHE_DIR=/var/cache/uv/marta -e PATH=/home/marta/.local/bin:/usr/local/bin:/usr/bin:/bin \
    "$c" bash -c "$*"
}

reiniciar() { # como apagar y encender la máquina
  docker restart -t 20 "$1" >/dev/null
  esperar_systemd "$1"
  esperar_usuario "$1"
}

borrar() { docker rm -f "$1" >/dev/null 2>&1 || true; }

limpiar_todo() {
  docker ps -aq --filter label=lasecre-limpia=1 | xargs -r docker rm -f >/dev/null
  docker volume rm "$LIMPIA_VOLUMEN" >/dev/null 2>&1 || true
  docker image rm "$LIMPIA_IMAGEN" >/dev/null 2>&1 || true
}
