#!/usr/bin/env bash
# publicar — compila Naru en el Mac, la firma aquí, la sube y la deja en
# TestFlight para el grupo interno «La persona». Sigue el patrón de
# ios/Avisos/publicar.
#
# Uso (desde la Ubuntu): movil/scripts/publicar.sh [--solo-firmar]
#
#   --solo-firmar  perfil, compilar, firmar y `rcodesign verify`, sin subir.
#                  Deja el .ipa firmado en movil/build/Naru-<build>.ipa.
#
# Pasos:
#   1. Perfil App Store de com.nicorosales.naru por la API (perfil.py).
#   2. Archive Release sin firmar en el Mac (mac-build.sh dispositivo), con el
#      número de build AAAAMMDDhhmm (UTC) en CFBundleVersion.
#   3. Firma aquí con rcodesign y el certificado del equipo (firmar.sh).
#   4. Subida con asc desde Ubuntu. La clave .p8 se queda aquí.
#   5. testflight.py espera a que Apple la procese y la da al grupo «La persona».
#
# Al acabar (bien o mal) borra los temporales de aquí y el directorio de trabajo del Mac (~/build/naru). Con NARU_CONSERVAR_MAC=1
# deja ese directorio (node_modules, Pods, DerivedData) para otra compilación;
# `scripts/mac-build.sh limpiar` lo borra luego.
# Credenciales, en LASECRE_ASC_CONF (por defecto ~/.config/lasecre, o la carpeta
# `asc_conf` de config/legado-autor.json en la instancia): appstore.env (ASC_KEY_ID,
# ASC_ISSUER_ID) y appstore/AuthKey_<id>.p8; el certificado en NARU_CERT (o
# `asc_cert`). Nada se imprime.
set -euo pipefail

solo_firmar=0
case "${1:-}" in
  --solo-firmar) solo_firmar=1 ;;
  "") ;;
  *) echo "uso: publicar.sh [--solo-firmar]" >&2; exit 2 ;;
esac

aqui="$(cd "$(dirname "$0")" && pwd)"
movil="$(dirname "$aqui")"
legado() { python3 -I -c 'import json,os,sys;v=json.load(open(sys.argv[1])).get(sys.argv[2]) or "";print(os.path.expanduser(v))' \
  "$movil/../config/legado-autor.json" "$1" 2>/dev/null || true; }
conf="${LASECRE_ASC_CONF:-$(legado asc_conf)}"; conf="${conf:-$HOME/.config/lasecre}"
# shellcheck disable=SC1090
source "$conf/appstore.env"
clave="$conf/appstore/AuthKey_${ASC_KEY_ID}.p8"
cert="${NARU_CERT:-$(legado asc_cert)}"; cert="${cert:-$conf/appstore/ios}"
for f in "$clave" "$cert/dist.p12" "$cert/p12.pass" "$cert/dist.cer"; do
  [[ -r $f ]] || { echo "publicar: falta $f" >&2; exit 2; }
done
build="$(date -u +%Y%m%d%H%M)"
T="$(mktemp -d "${TMPDIR:-/tmp}/naru-publicar.XXXXXX")"; chmod 700 "$T"
limpiar() {
  rm -rf "$T"
  [ "${NARU_CONSERVAR_MAC:-}" = 1 ] || "$aqui/mac-build.sh" limpiar || true
}
trap limpiar EXIT

echo "· perfil App Store"
python3 "$aqui/perfil.py" "$cert/dist.cer" "$T/naru.mobileprovision"

echo "· compilar en el Mac (build $build, sin firmar)"
"$aqui/mac-build.sh" dispositivo "$build" "$T"

echo "· firmar"
NARU_CERT="$cert" "$aqui/firmar.sh" "$T/Naru-sin-firmar.ipa" "$T/naru.mobileprovision" "$T/Naru-$build.ipa"
# firmar.sh ya pasa `rcodesign verify` por el ejecutable y por cada framework
# (rcodesign solo verifica binarios Mach-O, no el .ipa ni el bundle).

if (( solo_firmar )); then
  mkdir -p "$movil/build"
  cp "$T/Naru-$build.ipa" "$movil/build/"
  echo "· sin subir (--solo-firmar): $movil/build/Naru-$build.ipa"
  exit 0
fi

echo "· subir"
# App Store Connect CLI para Linux amd64, versión y hash fijados.
curl -fsSL https://github.com/rorkai/App-Store-Connect-CLI/releases/download/7.17.0/asc_7.17.0_linux_amd64 -o "$T/asc"
(cd "$T" && echo 'cd7e6eaf83dbcb3b4e92fdd13b31ccbd65c044ed9b8ec9b0379d11cd013d52f9  asc' | sha256sum -c -)
chmod 700 "$T/asc"
export DO_NOT_TRACK=1 ASC_KEY_ID ASC_ISSUER_ID ASC_BYPASS_KEYCHAIN=true ASC_STRICT_AUTH=true
ASC_PRIVATE_KEY_PATH="$(realpath "$clave")"
export ASC_PRIVATE_KEY_PATH
"$T/asc" builds upload --ipa "$T/Naru-$build.ipa" --app 6845054142 --wait --poll-interval 15s \
  >"$T/subida.log" 2>&1 || { echo "Falló la subida. Comprueba el estado de la build $build en Apple." >&2; exit 1; }

echo "· TestFlight"
python3 "$aqui/testflight.py" "$build"
echo "BUILD=$build"
