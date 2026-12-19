#!/usr/bin/env node
/**
 * ¿Ha cambiado la parte nativa de la app desde la última build de TestFlight?
 *
 *   pnpm huella              # compara; sale con 3 si hay cambio nativo
 *   pnpm huella --apuntar    # tras subir una build de TestFlight: guarda su huella
 *   node scripts/huella-nativa.mjs --preparar   # copia lo nativo compartido y dice qué copió
 *                                               # (lasecre-publicar-ota lo quita al acabar)
 *
 * Con `runtimeVersion: fingerprint` (app.config.ts), un JS publicado por EAS Update solo llega a
 * los iPhones cuya build tiene la misma huella. Si la huella de ahora no es la de la última build
 * de TestFlight, un OTA no llegará a nadie: hace falta una build nueva. Es lo que T3 Code marca
 * con la etiqueta «📱 Native Change» (`mobile-fingerprint-check.yml`).
 *
 * La huella de la última build de cada canal está en `huella-nativa.json` (versionado). Se calcula
 * con el mismo entorno con el que se compila y se publica: LASECRE_EAS_PROYECTO y
 * LASECRE_CANAL_APP (estable por defecto) forman parte de la config, y cada canal tiene su huella.
 */
import { execFileSync } from "node:child_process";
import { copyFileSync, existsSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { basename, dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const movil = join(dirname(fileURLToPath(import.meta.url)), "..");
const fichero = join(movil, "huella-nativa.json");

/**
 * Lo que `scripts/mac-build.sh` copia de ios/Avisos a modules/naru/ios antes de compilar (es
 * código nativo de la app, así que cuenta en la huella). La misma lista, en el mismo orden; un
 * test (src/actualizar/__tests__/huella.test.ts) comprueba que no se separan.
 */
export const NATIVO_COMPARTIDO = [
  "Compartido/Contrato.swift",
  "Compartido/Degradado.swift",
  "Compartido/PendientesNaru.swift",
  "Widgets/EscribirALaSecre.swift",
  "Widgets/LlamarALaSecre.swift",
];

/** Copia lo compartido a modules/naru/ios; devuelve cómo dejarlo como estaba. */
export function prepararNativo() {
  const puestos = [];
  const avisar = process.argv.includes("--preparar");
  for (const rel of NATIVO_COMPARTIDO) {
    const destino = join(movil, "modules/naru/ios", basename(rel));
    if (existsSync(destino)) continue;
    copyFileSync(join(movil, "../ios/Avisos", rel), destino);
    puestos.push(destino);
    if (avisar) console.log(destino);
  }
  return () => puestos.forEach((d) => rmSync(d, { force: true }));
}

function calcular() {
  const quitar = prepararNativo();
  try {
    const salida = execFileSync("npx", ["--no-install", "expo-updates", "fingerprint:generate", "--platform", "ios"], {
      cwd: movil,
      encoding: "utf8",
      stdio: ["ignore", "pipe", "ignore"],
    });
    return JSON.parse(salida).hash;
  } finally {
    quitar();
  }
}

function leer() {
  try {
    return JSON.parse(readFileSync(fichero, "utf8"));
  } catch {
    return null;
  }
}

function principal() {
  if (process.argv.includes("--preparar")) {
    prepararNativo();  // sin deshacer: quien llama lo quita
    return;
  }
  const canal = process.env.LASECRE_CANAL_APP === "nightly" ? "nightly" : "estable";
  const ahora = calcular();
  const todas = leer() ?? {};
  if (process.argv.includes("--apuntar")) {
    todas[canal] = { ios: ahora, apuntada: new Date().toISOString().slice(0, 10) };
    writeFileSync(fichero, JSON.stringify(todas, null, 2) + "\n");
    console.log(JSON.stringify({ ok: true, canal, ios: ahora, apuntada: true }));
    return;
  }
  const guardada = todas[canal];
  if (!guardada?.ios) {
    console.log(JSON.stringify({ ok: false, canal, ios: ahora, motivo: "sin huella apuntada: aún no hay build de TestFlight de este canal con expo-updates" }));
    process.exit(3);
  }
  if (guardada.ios !== ahora) {
    console.log(
      JSON.stringify({
        ok: false,
        canal,
        ios: ahora,
        testflight: guardada.ios,
        motivo: "cambio nativo: un OTA no llegará a los iPhones con la build de TestFlight; hace falta una build nueva",
      }),
    );
    process.exit(3);
  }
  console.log(JSON.stringify({ ok: true, canal, ios: ahora }));
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) principal();
