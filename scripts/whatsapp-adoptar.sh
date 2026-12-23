#!/usr/bin/env bash
# mcp-whatsapp 0.9 no abre un archivo con mensajes hasta que se confirma, una
# vez, que es de la cuenta vinculada (README de mcp-whatsapp, «Upgrade a
# populated store»). La confirmación no conecta con WhatsApp. Antes guarda una
# copia de las dos bases, porque la 0.9 migra el esquema y la 0.4 ya no lo abre.
#
# Idempotente: no hace nada si el archivo ya tiene dueño o si no hay sesión.
# Uso: whatsapp-adoptar.sh BINARIO ALMACEN [UNIDAD]. Con UNIDAD, la para antes.
set -euo pipefail

binario="$1"
almacen="$2"
unidad="${3:-}"

[[ -f "$almacen/whatsapp.db" && -f "$almacen/messages.db" ]] || exit 0

if python3 -I - "$almacen/messages.db" <<'PY'
import sqlite3
import sys

db = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
try:
    fila = db.execute("SELECT 1 FROM meta WHERE key = 'cache_owner_jid'").fetchone()
except sqlite3.OperationalError:  # sin tabla meta: esquema de antes de la 0.7
    fila = None
sys.exit(0 if fila else 1)
PY
then
  exit 0
fi

if [[ -n "$unidad" ]]; then
  systemctl --user stop "$unidad"
fi

respaldo="$almacen/respaldo-antes-de-adoptar-$(date +%Y%m%d-%H%M%S)"
install -d -m 700 "$respaldo"
for base in messages.db whatsapp.db; do
  python3 -I - "$almacen/$base" "$respaldo/$base" <<'PY'
import sqlite3
import sys

origen = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
destino = sqlite3.connect(sys.argv[2])
origen.backup(destino)
destino.close()
PY
  chmod 600 "$respaldo/$base"
done

"$binario" -store "$almacen" login -adopt-legacy-store
echo "archivo de WhatsApp confirmado como de la cuenta vinculada (copia previa en $respaldo)"
