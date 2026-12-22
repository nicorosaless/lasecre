#!/usr/bin/env bash
# Compila Naru en el Mac (ssh $IOS_MAC, Xcode), sin EAS y SIN FIRMAR: los
# secretos de firma no salen de esta caja (scripts/firmar.sh firma aquí).
#
#   scripts/mac-build.sh dispositivo <build> <dir>
#       Archive Release para iPhone, sin firmar. Trae <dir>/Naru-sin-firmar.ipa.
#   scripts/mac-build.sh simulador <dir>
#       Release para el simulador. Trae <dir>/Naru-simulador.zip (la .app) y
#       deja la .app en el Mac; su ruta sale en la última línea («APP=…»).
#   scripts/mac-build.sh limpiar
#       Borra el directorio de trabajo del Mac (~/build/naru).
#
# El código es el de movil/ tal cual está en el disco (rsync, sin node_modules
# ni ios/). En el Mac: pnpm install (la versión de package.json no está
# instalada: va por npx), expo prebuild --clean, pod install y xcodebuild con
# -jobs 4. Con IOS_MAC_TURNO (una orden que reparte el Mac entre carriles), la
# compilación espera su turno.
#
# IOS_MAC e IOS_MAC_TURNO, si no están, salen de `config/legado-autor.json` de la
# instancia (privado); sin ninguno de los dos, el script pide IOS_MAC.
#
# Salida: 0 bien; 1 la app no compila; 3 entorno (el Mac no responde, sin red).
set -uo pipefail
legado() { python3 -I -c 'import json,sys;print(json.load(open(sys.argv[1])).get(sys.argv[2]) or "")' \
  "$(dirname "$0")/../../config/legado-autor.json" "$1" 2>/dev/null || true; }
TURNO="${IOS_MAC_TURNO-$(legado mac_turno)}"
if [ -n "$TURNO" ] && [ -z "${LASECRE_MAC_EN_TURNO:-}" ] && [ "${1:-}" != limpiar ]; then
  command -v "$TURNO" >/dev/null || { echo "mac-build · falta $TURNO (turno del Mac)" >&2; exit 3; }
  LASECRE_MAC_EN_TURNO=1 exec "$TURNO" "$0" "$@"
fi
cd "$(dirname "$0")/.."
MAC="${IOS_MAC:-$(legado mac_ssh)}"
[ -n "$MAC" ] || { echo "mac-build · pon IOS_MAC=<host ssh del Mac>" >&2; exit 3; }
D="${NARU_DIR_MAC:-build/naru}"   # relativo al $HOME del Mac
SSH=(ssh -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=30 "$MAC")
PNPM="pnpm@$(python3 -I -c 'import json;print(json.load(open("package.json")).get("packageManager","pnpm@11.21.0").split("@")[1])' 2>/dev/null || echo 11.21.0)"

modo="${1:-}"
case "$modo" in
  dispositivo) build="${2:-}"; salida="${3:-}"
    [[ "$build" =~ ^[0-9]{12}$ ]] || { echo "mac-build: dispositivo necesita <build> AAAAMMDDhhmm" >&2; exit 2; }
    [ -n "$salida" ] || { echo "mac-build: dispositivo necesita <dir>" >&2; exit 2; } ;;
  # un solo número de build para toda la compilación: si no, app.config.ts lo saca de la hora en
  # cada evaluación (prebuild y bundle) y «Acerca de» no coincide con el Info.plist
  simulador) build="${NARU_BUILD:-$(date -u +%Y%m%d%H%M)}"; salida="${2:-}"
    [ -n "$salida" ] || { echo "mac-build: simulador necesita <dir>" >&2; exit 2; } ;;
  limpiar) "${SSH[@]}" "rm -rf ~/$D" && echo "mac-build · ~/$D borrado en $MAC"; exit $? ;;
  *) echo "uso: mac-build.sh dispositivo <build> <dir> | simulador <dir> | limpiar" >&2; exit 2 ;;
esac

timeout 20 "${SSH[@]}" true 2>/dev/null || { echo "mac-build · entorno: el Mac ($MAC) no responde"; exit 3; }
echo "mac-build · $modo en $MAC:~/$D"
"${SSH[@]}" "mkdir -p ~/$D/app ~/$D/derived" || { echo "mac-build · entorno: no se pudo preparar ~/$D"; exit 3; }
rsync -a --delete --exclude node_modules --exclude /ios --exclude /build --exclude .expo --exclude capturas \
  --exclude 'scripts/' --exclude .metro-cache ./ "$MAC:$D/app/" ||
  { echo "mac-build · entorno: no se pudo copiar el código al Mac"; exit 3; }

rsync -a --delete --exclude build --exclude '*.xcodeproj' --exclude '*.py' --exclude publicar \
  ../ios/Avisos/ "$MAC:$D/ext/" || exit 3

# El OTA (app.config.ts): el proyecto de EAS o, para probar, una URL local, y el canal de la build
# (estable por defecto). Sin URL, expo-updates va apagado. Entran en la config, y por tanto en la
# huella nativa: se pasan tal cual al Mac.
OTA_ENV="LASECRE_EAS_PROYECTO=${LASECRE_EAS_PROYECTO:-} LASECRE_EAS_URL=${LASECRE_EAS_URL:-} LASECRE_OTA_URL=${LASECRE_OTA_URL:-} LASECRE_CANAL_APP=${LASECRE_CANAL_APP:-estable}"
"${SSH[@]}" "D=~/$D MODO=$modo BUILD=$build PNPM=$PNPM $OTA_ENV bash -s" <<'REMOTO'
set -uo pipefail
export PATH=/opt/homebrew/bin:/usr/local/bin:$PATH LANG=en_US.UTF-8 CI=1 EXPO_NO_TELEMETRY=1
[ -n "$LASECRE_EAS_PROYECTO" ] && export LASECRE_EAS_PROYECTO || unset LASECRE_EAS_PROYECTO
[ -n "$LASECRE_OTA_URL" ] && export LASECRE_OTA_URL || unset LASECRE_OTA_URL
[ -n "$LASECRE_EAS_URL" ] && export LASECRE_EAS_URL || unset LASECRE_EAS_URL
export LASECRE_CANAL_APP
log=$D/build.log; : > "$log"
fase() { echo "FASE_$1" | tee -a "$log"; }
cd "$D/app" || exit 3
huella="$(shasum -a 256 pnpm-lock.yaml | cut -c1-16)"
if [ "$(cat node_modules/.naru-lock 2>/dev/null)" != "$huella" ]; then
  npx --yes "$PNPM" install --frozen-lockfile >>"$log" 2>&1 || { fase PNPM_FALLA; tail -20 "$log"; exit 3; }
  echo "$huella" > node_modules/.naru-lock
fi
[ -n "$BUILD" ] && export NARU_BUILD=$BUILD
cp "$D/ext/Compartido/"{Contrato,Degradado,PendientesNaru}.swift \
  "$D/ext/Widgets/"{EscribirALaSecre,LlamarALaSecre}.swift modules/naru/ios/ || exit 3
npx expo prebuild -p ios --clean --no-install >>"$log" 2>&1 || { fase PREBUILD_FALLA; tail -30 "$log"; exit 1; }
# Los controles de WidgetKit usan iOS 18. El pod y el proyecto deben coincidir.
sed -i '' -E 's/IPHONEOS_DEPLOYMENT_TARGET = [0-9.]+;/IPHONEOS_DEPLOYMENT_TARGET = 18.0;/g' ios/Naru.xcodeproj/project.pbxproj
node -e 'const fs=require("fs"),p="ios/Podfile.properties.json";fs.writeFileSync(p,JSON.stringify({...require("./"+p),"ios.deploymentTarget":"18.0"}))'
(cd ios && pod install >>"$log" 2>&1) || { fase PODS_FALLA; tail -30 "$log"; exit 3; }
fase PODS_OK
if [ "$MODO" = simulador ]; then
  xcodebuild -workspace ios/Naru.xcworkspace -scheme Naru -configuration Release \
    -sdk iphonesimulator -destination 'generic/platform=iOS Simulator' -derivedDataPath "$D/derived" \
    -jobs 4 ARCHS=arm64 ONLY_ACTIVE_ARCH=YES CODE_SIGN_STYLE=Manual CODE_SIGN_IDENTITY=- DEVELOPMENT_TEAM= \
    build >>"$log" 2>&1 || { fase XCODE_FALLA; grep -E "error:|BUILD FAILED" "$log" | tail -20; exit 1; }
  app="$D/derived/Build/Products/Release-iphonesimulator/Naru.app"
  [ -d "$app" ] || { fase SIN_APP; exit 1; }
  rm -f "$D/Naru-simulador.zip"
  (cd "$(dirname "$app")" && /usr/bin/ditto -c -k --sequesterRsrc --keepParent Naru.app "$D/Naru-simulador.zip")
  fase XCODE_OK
  echo "APP=$app"
else
  # Las extensiones no dependen de React Native. Reutilizan las de Avisos con su propio llavero.
  # En el iPhone se llaman «La secre» (hoja de compartir, widgets), como la app.
  (cd "$D/ext" && sed -i '' -e 's/com.nicorosales.secreavisos/com.nicorosales.naru/g' \
     -e 's/INFOPLIST_KEY_CFBundleDisplayName: Secre/INFOPLIST_KEY_CFBundleDisplayName: La secre/g' project.yml &&
   ~/.local/bin/xcodegen generate --quiet &&
   xcodebuild -project Avisos.xcodeproj -target AvisosExtension -target Compartir -target Widgets \
    -configuration Release -sdk iphoneos -jobs 4 SYMROOT="$D/extbuild" OBJROOT="$D/extobj" \
    SWIFT_ACTIVE_COMPILATION_CONDITIONS=NARU CURRENT_PROJECT_VERSION="$BUILD" MARKETING_VERSION="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$D/app/ios/Naru/Info.plist")" \
    CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO build) >>"$log" 2>&1 ||
    { fase EXTENSION_FALLA; grep -E "error:|BUILD FAILED" "$log" | tail -15; exit 1; }
  fase EXTENSION_OK
  rm -rf "$D/Naru.xcarchive" "$D/ipa" "$D/Naru-sin-firmar.ipa"
  xcodebuild archive -jobs 4 -workspace ios/Naru.xcworkspace -scheme Naru -configuration Release \
    -destination generic/platform=iOS -archivePath "$D/Naru.xcarchive" -derivedDataPath "$D/derived" \
    CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO CODE_SIGN_IDENTITY="" CURRENT_PROJECT_VERSION="$BUILD" \
    >>"$log" 2>&1 || { fase XCODE_FALLA; grep -E "error:|ARCHIVE FAILED" "$log" | tail -20; exit 1; }
  a="$D/Naru.xcarchive/Products/Applications/Naru.app"
  [ "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleVersion' "$a/Info.plist")" = "$BUILD" ] || { fase VERSION_MAL; exit 1; }
  mkdir -p "$a/PlugIns" || exit 1
  for ext in AvisosExtension Compartir Widgets; do
    cp -R "$D/extbuild/Release-iphoneos/$ext.appex" "$a/PlugIns/" || exit 1
  done
  cp "$D/ext/Avisos/Sonidos/critica.caf" "$a/" || exit 1
  mkdir -p "$D/ipa/Payload" && cp -R "$a" "$D/ipa/Payload/" &&
    (cd "$D/ipa" && /usr/bin/ditto -c -k --sequesterRsrc --keepParent Payload "$D/Naru-sin-firmar.ipa") || { fase IPA_FALLA; exit 1; }
  rm -rf "$D/Naru.xcarchive" "$D/ipa"
  fase XCODE_OK
  echo "IPA=$D/Naru-sin-firmar.ipa"
fi
REMOTO
codigo=$?
[ "$codigo" = 255 ] && { echo "mac-build · entorno: se cortó la conexión con el Mac"; exit 3; }
[ "$codigo" = 0 ] || { echo "mac-build · falla (log completo en $MAC:~/$D/build.log)"; exit "$codigo"; }
mkdir -p "$salida"
if [ "$modo" = dispositivo ]; then
  scp -q "$MAC:$D/Naru-sin-firmar.ipa" "$salida/Naru-sin-firmar.ipa" &&
    "${SSH[@]}" "rm -f ~/$D/Naru-sin-firmar.ipa" || { echo "mac-build · entorno: no se pudo traer el .ipa"; exit 3; }
  echo "IPA=$salida/Naru-sin-firmar.ipa"
else
  scp -q "$MAC:$D/Naru-simulador.zip" "$salida/Naru-simulador.zip" || { echo "mac-build · entorno: no se pudo traer la .app"; exit 3; }
  echo "ZIP=$salida/Naru-simulador.zip"
fi
