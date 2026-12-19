#!/usr/bin/env bash
# Firma aquí, con rcodesign, el .ipa sin firmar que compila el Mac
# (scripts/mac-build.sh dispositivo).
#
#   scripts/firmar.sh <sin-firmar.ipa> <perfil.mobileprovision> <firmado.ipa>
#
# Certificado de distribución del equipo en NARU_CERT (dist.p12 y p12.pass; lo pasa
# publicar.sh). rcodesign lee el .p12 y su contraseña de ficheros 600;
# nada se imprime. El perfil App Store lo da scripts/perfil.py.
# Entitlements: los del perfil, con el grupo de llavero concreto (el perfil trae
# el comodín «<equipo>.*», que solo vale en el perfil) y sin get-task-allow.
set -euo pipefail
[ $# -eq 3 ] || { echo "uso: firmar.sh <sin-firmar.ipa> <perfil.mobileprovision> <firmado.ipa>" >&2; exit 2; }
ENTRADA="$(realpath "$1")"; PERFIL="$(realpath "$2")"; SALIDA="$(realpath -m "$3")"
C="${NARU_CERT:?pon NARU_CERT=<carpeta con dist.p12 y p12.pass>}"
BUNDLE=com.nicorosales.naru
for f in "$C/dist.p12" "$C/p12.pass" "$PERFIL"; do [ -r "$f" ] || { echo "firmar: falta $f" >&2; exit 2; }; done
command -v rcodesign >/dev/null || { echo "firmar: falta rcodesign (apple-codesign) en el PATH" >&2; exit 2; }
T="$(mktemp -d "${TMPDIR:-/tmp}/naru-firmar.XXXXXX")"; chmod 700 "$T"
trap 'rm -rf "$T"' EXIT

cd "$T" && unzip -q "$ENTRADA"
APP="Payload/Naru.app"
find "$APP" -name _CodeSignature -prune -exec rm -rf {} +
firmar_bundle() {
  local destino="$1" perfil="$2" id="$3"
  shift 3
  openssl cms -inform DER -verify -noverify -in "$perfil" -out "$T/perfil.plist" 2>/dev/null
  python3 -I - "$T/perfil.plist" "$T/ent.plist" "$id" "$destino/Info.plist" "$APP/Info.plist" <<'PYTHON'
import plistlib, sys
def leer(path):
    with open(path,"rb") as f:
        return plistlib.load(f)
e = dict(leer(sys.argv[1])["Entitlements"])
equipo = e["com.apple.developer.team-identifier"]
ident = sys.argv[3]
info, app = leer(sys.argv[4]), leer(sys.argv[5])
assert info["CFBundleIdentifier"] == ident and e["application-identifier"] == f"{equipo}.{ident}"
for clave in ("CFBundleVersion","CFBundleShortVersionString"):
    assert info[clave] == app[clave], (ident, clave, info[clave], app[clave])
if ident == app["CFBundleIdentifier"]:
    assert e.get("aps-environment") == "production"
    assert e.get("com.apple.developer.usernotifications.time-sensitive") is True
e["keychain-access-groups"] = [e["application-identifier"]]
if not ident.endswith(".widgets"):
    e["keychain-access-groups"].append(f"{equipo}.{app['CFBundleIdentifier']}.compartido")
e["get-task-allow"] = False
plistlib.dump(e, open(sys.argv[2],"wb"))
PYTHON
  cp "$perfil" "$destino/embedded.mobileprovision"
  rcodesign sign --p12-file "$C/dist.p12" --p12-password-file "$C/p12.pass" \
    -e "@main:$T/ent.plist" "$@" "$destino" 2>&1 | grep -vi password | tail -2
}
for par in AvisosExtension:extension Compartir:compartir Widgets:widgets; do
  ext="${par%:*}"; sufijo="${par#*:}"
  ruta="$APP/PlugIns/$ext.appex"
  firmar_bundle "$ruta" "$(dirname "$PERFIL")/$sufijo.mobileprovision" "$BUNDLE.$sufijo"
  rcodesign verify "$ruta/$ext" >/dev/null 2>&1 || { echo "firma inválida: $ext"; exit 1; }
done
firmar_bundle "$APP" "$PERFIL" "$BUNDLE" --exclude 'PlugIns/**'
EXE="$(python3 -I -c "import plistlib,sys;print(plistlib.load(open(sys.argv[1],'rb'))['CFBundleExecutable'])" "$APP/Info.plist")"
rcodesign verify "$APP/$EXE" >/dev/null 2>&1 || { echo "firmar: rcodesign verify falla en $EXE" >&2; exit 1; }
for f in "$APP"/Frameworks/*.framework; do
  [ -d "$f" ] || continue
  rcodesign verify "$f/$(basename "$f" .framework)" >/dev/null 2>&1 || { echo "firmar: $f sin firma válida" >&2; exit 1; }
done
python3 -I -c "import plistlib,sys;p=plistlib.load(open(sys.argv[1],'rb'));assert p['CFBundleIdentifier']==sys.argv[2];print('firmar ·',sys.argv[2],p['CFBundleShortVersionString'],p['CFBundleVersion'])" "$APP/Info.plist" "$BUNDLE"
rm -f "$SALIDA"; zip -qry "$SALIDA" Payload
echo "IPA_FIRMADO=$SALIDA"
