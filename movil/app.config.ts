import type { ExpoConfig } from "expo/config";

// app.config.ts lo ejecuta Expo en node, como CommonJS; la app no trae @types/node: lo poco que se usa.
declare const require: (modulo: "node:fs") => { existsSync(ruta: string): boolean };
declare const __dirname: string;

// Número de build: fecha y hora UTC (AAAAMMDDhhmm), como Avisos. scripts/publicar.sh
// lo fija con NARU_BUILD para que el Info.plist y la subida lleven el mismo.
function numeroDeBuild(): string {
  const fijado = process.env.NARU_BUILD;
  if (fijado) {
    if (!/^\d{12}$/.test(fijado)) throw new Error(`NARU_BUILD no válido: ${fijado}`);
    return fijado;
  }
  return new Date().toISOString().replace(/\D/g, "").slice(0, 12);
}

// OTA por EAS Update, como T3 Code (docs/lasecre/plan-instalar.md §1): el proyecto @equnovo/lasecre
// de la cuenta de Expo del autor, con los canales nightly y estable. LASECRE_EAS_PROYECTO y
// LASECRE_EAS_URL lo cambian; LASECRE_OTA_URL es solo para probar contra un servidor local
// (pruebas/ota-local). Todo esto entra en la huella nativa: se compila y se publica con lo mismo.
// El canal (nightly o estable) va fijo en cada build: LASECRE_CANAL_APP al compilar y al publicar
// (estable por defecto; nightly en las builds del autor). TestFlight da a cada grupo la suya. Cada
// canal tiene su huella, y scripts/lasecre-publicar-ota la calcula con el canal que publica.
// No se cambia en tiempo de ejecución: con `setUpdateRequestHeadersOverride` expo-updates dejó de
// encontrar qué arrancar («No launchable updates found in database»), visto en el simulador.
const PROYECTO_EAS = "ae939db9-4136-4dcf-abee-484dba27cc67";
const proyectoEas = process.env.LASECRE_EAS_PROYECTO?.trim() || PROYECTO_EAS;
const urlOta =
  process.env.LASECRE_OTA_URL?.trim() || process.env.LASECRE_EAS_URL?.trim() || `https://u.expo.dev/${proyectoEas}`;
const canalApp = process.env.LASECRE_CANAL_APP === "nightly" ? "nightly" : "estable";
// Firma de los JS (code signing de expo-updates): con el certificado en el repo, la app solo
// arranca JS firmados con su clave (la privada, en `pw`; la usa scripts/lasecre-publicar-ota).
// Se genera con `npx expo-updates codesigning:generate` y el certificado va a certs/ota.pem.
const certificadoOta = require("node:fs").existsSync(`${__dirname}/certs/ota.pem`) ? "./certs/ota.pem" : undefined;

// La cámara la piden dos módulos con la misma clave del Info.plist: un solo texto para los dos.
const PERMISO_CAMARA = "La secre usa la cámara para escanear el QR de tu servidor y para las fotos que adjuntes al chat.";

const config: ExpoConfig = {
  // `name` da nombre al proyecto de Xcode (ios/Naru.xcodeproj, el esquema Naru y Naru.app), del que
  // dependen scripts/mac-build.sh, firmar.sh y las extensiones: se queda en Naru. El nombre que se
  // ve en el iPhone es CFBundleDisplayName, más abajo.
  name: "Naru",
  // El proyecto de EAS (@equnovo/lasecre): `slug` tiene que coincidir con el suyo o EAS lo rechaza.
  owner: "equnovo",
  slug: "lasecre",
  // Emparejar: el QR y el enlace `secre://emparejar?u=…&c=…` abren la app (contrato v1 §3).
  scheme: "secre",
  version: "0.1.0",
  // Un JS solo llega a los binarios con la misma parte nativa (dependencias, plugins, parches).
  // Si cambia, hace falta una build nueva de TestFlight: lo marca `pnpm huella`.
  runtimeVersion: { policy: "fingerprint" },
  updates: {
    enabled: true,
    url: urlOta,
    checkAutomatically: "ON_LOAD",
    fallbackToCacheTimeout: 0,
    requestHeaders: { "expo-channel-name": canalApp },
    ...(certificadoOta
      ? { codeSigningCertificate: certificadoOta, codeSigningMetadata: { keyid: "main", alg: "rsa-v1_5-sha256" } }
      : {}),
  },
  extra: { eas: { projectId: proyectoEas } },
  orientation: "portrait",
  userInterfaceStyle: "automatic",
  icon: "./assets/icono.png",
  backgroundColor: "#000000",
  platforms: ["ios"],
  ios: {
    // Atenta en blanco y negro (La persona, 2026-12-15): negra sobre blanco; blanca en el modo oscuro del iPhone.
    icon: { light: "./assets/icono.png", dark: "./assets/icono-oscuro.png", tinted: "./assets/icono-tintado.png" },
    bundleIdentifier: "com.nicorosales.naru",
    buildNumber: numeroDeBuild(),
    // Solo iPhone (TARGETED_DEVICE_FAMILY = 1).
    supportsTablet: false,
    infoPlist: {
      CFBundleDisplayName: "La secre",
      // El de los avisos del sistema («La secre» quiere usar… para iniciar sesión); sin él, sale el de Xcode.
      CFBundleName: "La secre",
      NSSpeechRecognitionUsageDescription: "Si tu ordenador no responde, la secre puede transcribir el dictado en el iPhone.",
      UIBackgroundModes: ["remote-notification"],
      LSApplicationQueriesSchemes: ["googlegmail", "message"],
      ITSAppUsesNonExemptEncryption: false,
      // «Tú conduces»: Face ID antes de tomar el control del ordenador (expo-local-authentication).
      NSFaceIDUsageDescription: "La secre usa Face ID para confirmar acciones irreversibles y tomar el control de tu ordenador.",
    },
  },
  plugins: [
    // Dictado del chat y llamada: el audio va a tu ordenador (la llamada, a la web de la voz).
    ["expo-audio", { microphonePermission: "La secre usa el micro para dictarte mensajes y para hablar con ella en una llamada. El audio va a tu ordenador." }],
    // Adjuntos del chat (el «+»): fotos, cámara y archivos.
    [
      "expo-image-picker",
      {
        photosPermission: "La secre abre tus fotos para que adjuntes las que elijas al chat.",
        cameraPermission: PERMISO_CAMARA,
        microphonePermission: false,
      },
    ],
    // Emparejar: el QR del servidor se escanea dentro de la app. Sin vídeo, así que sin micro.
    ["expo-camera", { cameraPermission: PERMISO_CAMARA, microphonePermission: false, recordAudioAndroid: false }],
  ],
};

export default config;
