import assert from "node:assert/strict";
import { filasDisponibles, trasVolver, textoErrorConectar } from "../conexiones";
import { test } from "node:test";

import type { ConexionApi } from "../../api/tipos";
import { LOGOS } from "../../ui/logos";
import { colorLogo, fichaServicio, filasConexiones, IDS_CONOCIDOS, type FilaConexion } from "../conexiones";

/** Jueves 10 de diciembre de 2026, 18:30 hora local. */
const AHORA = new Date(2026, 11, 10, 18, 30);
const iso = (d: number, h: number, m = 0) => new Date(2026, 11, d, h, m).toISOString();

/** Una fila de un enlace viejo (antes de R8): solo id, `accion` para el modelo y clase del fallo. */
const vieja = (o: Partial<ConexionApi>): ConexionApi => ({ nombre: "x", error: "", ok: true, ...o });

/** Lo que manda el enlace de R8. */
const nueva = (o: Partial<ConexionApi>): ConexionApi =>
  vieja({ nombre_visible: "Gmail", servicio: "gmail", cuenta: null, clase: "app", mensaje: "Conectada", necesita_accion: false, ...o });

const todas = (r: { apps: FilaConexion[]; servicios: FilaConexion[] }) => [...r.apps, ...r.servicios];
const IDS_REALES = ["antigravity", "atenea", "bark", "calendar", "cliproxy", "enlace_t3", "gmail_google", "gmail_upc", "raco_api", "raco_web", "t3_mcp", "telegram", "todoist", "whatsapp"];

test("cada id real conocido tiene nombre humano y clase, también con un enlace viejo", () => {
  for (const id of IDS_REALES) assert.ok(IDS_CONOCIDOS.includes(id), id);
  const r = filasConexiones(IDS_REALES.map((nombre) => vieja({ nombre, ultimo_ok: iso(10, 18) })), AHORA);
  for (const f of todas(r)) {
    assert.ok(f.titulo && !f.titulo.includes("_"), f.titulo);
    assert.ok(["app", "servicio", "mcp"].includes(f.clase), f.titulo);
  }
});

test("ningún id crudo llega a la UI", () => {
  const r = filasConexiones([...IDS_REALES, "algo_nuevo"].map((nombre) => vieja({ nombre })), AHORA);
  const texto = JSON.stringify(todas(r).map((f) => [f.titulo, f.estado, f.lineas]));
  for (const id of [...IDS_REALES, "algo_nuevo"]) assert.ok(!texto.includes(id), id);
  assert.ok(todas(r).some((f) => f.titulo === "Algo nuevo"));
});

test("accion (texto para el modelo) nunca se pinta", () => {
  const r = filasConexiones(
    [
      vieja({ nombre: "calendar", ok: false, clase_error: "nuestro", accion: "arreglo nuestro", error: "410" }),
      vieja({ nombre: "gmail_upc", ok: false, clase_error: "auth_caducada", accion: "Pedir a Marta que vuelva a conectar Gmail" }),
    ],
    AHORA,
  );
  const texto = JSON.stringify(todas(r));
  assert.ok(!texto.includes("arreglo nuestro") && !texto.includes("Pedir a Marta"), texto);
  const cal = r.apps.find((f) => f.titulo === "Google Calendar")!;
  assert.equal(cal.estado, "Tu cuenta está bien; la secre no la está leyendo");
  assert.equal(cal.necesitaAccion, false);
});

test("Aplicaciones con logo; lo de tu ordenador con icono", () => {
  const r = filasConexiones(IDS_REALES.map((nombre) => vieja({ nombre })), AHORA);
  assert.deepEqual(r.apps.map((f) => f.titulo).sort(), ["Gmail", "Gmail · Google", "Google Calendar", "Telegram", "Todoist", "WhatsApp"]);
  // lo de un módulo con un enlace viejo: sin nombre del ordenador, su id en palabras y un enchufe
  assert.deepEqual(r.servicios.map((f) => f.titulo).sort(), ["Antigravity", "Atenea", "Avisos push", "Enlace con el móvil", "Proxy de modelos", "Raco api", "T3 Code"]);
  for (const f of r.servicios) assert.equal(f.marca.tipo, "icono", f.titulo);
  const por = Object.fromEntries(r.apps.map((f) => [f.titulo, f.marca]));
  assert.deepEqual(por["Gmail"], { tipo: "logo", slug: "gmail" });
  assert.deepEqual(por["Google Calendar"], { tipo: "logo", slug: "googlecalendar" });
});

test("lo de un módulo sale con el nombre y la clase que manda el ordenador", () => {
  const [m] = filasConexiones([nueva({ nombre: "campus_web", nombre_visible: "Campus virtual", servicio: "campus", clase: "app" })], AHORA).apps;
  assert.equal(m!.titulo, "Campus virtual");
  assert.equal(m!.clase, "app");
});

test("cada logo del catálogo existe en logos.ts", () => {
  for (const id of IDS_CONOCIDOS) {
    const m = fichaServicio(id).marca;
    if (m.tipo === "logo") assert.ok(m.slug in LOGOS, m.slug);
  }
});

test("raco_api y raco_web son una sola fila: El Racó, con el peor estado", () => {
  const r = filasConexiones(
    [
      nueva({ nombre: "raco_api", nombre_visible: "El Racó", servicio: "raco", ultimo_ok: iso(10, 18) }),
      nueva({ nombre: "raco_web", nombre_visible: "El Racó", servicio: "raco", ok: false, clase_error: "auth_caducada", mensaje: "Hay que volver a iniciar sesión", necesita_accion: true }),
    ],
    AHORA,
  );
  assert.equal(r.apps.length, 1);
  assert.equal(r.apps[0]!.titulo, "El Racó");
  assert.equal(r.apps[0]!.estado, "Hay que volver a iniciar sesión");
  assert.equal(r.apps[0]!.necesitaAccion, true);
});

test("lo que te necesita va primero y en aviso; lo nuestro no te pide nada", () => {
  const r = filasConexiones(
    [
      nueva({ nombre: "todoist", nombre_visible: "Todoist", servicio: "todoist" }),
      nueva({ nombre: "calendar", nombre_visible: "Google Calendar", servicio: "google_calendar", ok: false, clase_error: "nuestro", mensaje: "Fallo nuestro: lo estamos arreglando" }),
      nueva({ nombre: "gmail_upc", cuenta: "UPC", ok: false, clase_error: "auth_caducada", mensaje: "Hay que volver a iniciar sesión", necesita_accion: true }),
    ],
    AHORA,
  );
  assert.deepEqual(r.apps.map((f) => [f.titulo, f.indicador]), [
    ["Gmail · UPC", "accion"],
    ["Google Calendar", "espera"],
    ["Todoist", "ok"],
  ]);
});

test("el backend manda: nombre_visible, cuenta y mensaje tal cual", () => {
  const [f] = filasConexiones([nueva({ nombre: "gmail_google", cuenta: "Google", mensaje: "Sin datos aún", ultimo_ok: null })], AHORA).apps;
  assert.equal(f!.titulo, "Gmail · Google");
  assert.equal(f!.estado, "Sin datos aún");
});

test("la hoja cuenta cuándo se leyó y desde cuándo falla, con fechas enteras", () => {
  const [ok] = filasConexiones([nueva({ nombre: "gmail_upc", ultimo_ok: iso(10, 18, 13) })], AHORA).apps;
  assert.deepEqual(ok!.lineas, ["Última lectura hace 17 min."]);
  const [mal] = filasConexiones([nueva({ nombre: "gmail_upc", ok: false, clase_error: "red", mensaje: "No responde ahora; se reintenta sola", desde: iso(5, 9), ultimo_ok: iso(5, 8) })], AHORA).apps;
  assert.ok(mal!.lineas.some((l) => l.startsWith("Falla desde el sábado 5 de diciembre")), JSON.stringify(mal!.lineas));
  assert.ok(mal!.lineas.includes("No tienes que hacer nada."));
});

test("el enlace de reconexión solo sale si el backend lo da y te toca a ti", () => {
  const [con] = filasConexiones([nueva({ nombre: "gmail", ok: false, necesita_accion: true, mensaje: "Sin conectar", enlace: "https://connect.example/x" })], AHORA).apps;
  assert.equal(con!.enlace, "https://connect.example/x");
  const [sin] = filasConexiones([nueva({ nombre: "gmail", ok: true, enlace: "https://connect.example/x" })], AHORA).apps;
  assert.equal(sin!.enlace, undefined);
});

test("marcas casi negras se pintan con el color del texto", () => {
  assert.equal(colorLogo("#000000", "#FFFFFF"), "#FFFFFF");
  assert.equal(colorLogo("#181717", "#111111"), "#111111");
  assert.equal(colorLogo("#EA4335", "#FFFFFF"), "#EA4335");
});

/* ---------- Naru v2: detalle, sin datos, reconectar y añadir ---------- */

test("el detalle del backend va primero en la hoja y una fila vieja no sale en verde", () => {
  const { apps } = filasConexiones(
    [
      nueva({ nombre: "calendar", servicio: "google_calendar", nombre_visible: "Google Calendar", ok: false, clase_error: "nuestro", mensaje: "Tu cuenta está bien; la secre no lee los cambios desde el martes 8 de diciembre", detalle: "El fallo es de la secre al leer, no de tu cuenta.", conectar: "googlecalendar" }),
      nueva({ nombre: "telegram", servicio: "telegram", nombre_visible: "Telegram", ok: true, mensaje: "Sin datos desde el sábado 5 de diciembre", vieja: true }),
    ],
    AHORA,
  );
  const cal = apps.find((f) => f.ids.includes("calendar"))!;
  assert.equal(cal.lineas[0], "El fallo es de la secre al leer, no de tu cuenta.");
  assert.ok(!cal.lineas.includes("No tienes que hacer nada."));
  assert.equal(cal.reconectar, undefined, "no te toca: no se ofrece volver a conectar");
  assert.deepEqual(cal.ids, ["calendar"]);
  assert.equal(apps.find((f) => f.ids.includes("telegram"))!.indicador, "espera");
});

test("volver a conectar solo si te toca y la app puede", () => {
  const [upc] = filasConexiones([nueva({ nombre: "gmail_upc", cuenta: "UPC", ok: false, necesita_accion: true, conectar: "gmail" })], AHORA).apps;
  assert.equal(upc!.reconectar, "gmail_upc");
  const [wa] = filasConexiones([nueva({ nombre: "whatsapp", ok: false, necesita_accion: true, conectar: null })], AHORA).apps;
  assert.equal(wa!.reconectar, undefined);
});

test("una fila agrupada junta los ids para probarlos todos", () => {
  const { apps } = filasConexiones([nueva({ nombre: "raco_api", ok: true }), nueva({ nombre: "raco_web", ok: true })], AHORA);
  assert.deepEqual(apps[0]!.ids.sort(), ["raco_api", "raco_web"]);
});

test("el catálogo deja el orden del backend y cada fila con su botón", () => {
  const filas = filasDisponibles([
    { id: "whatsapp", nombre: "WhatsApp", servicio: "whatsapp", para: "Lee tus chats.", conectada: false, desde_la_app: false, varias: false, como: "Se vincula con un código QR desde tu ordenador." },
    { id: "gmail", nombre: "Gmail", servicio: "gmail", para: "Lee tu correo.", conectada: true, desde_la_app: true, varias: true, como: "" },
    { id: "todoist", nombre: "Todoist", servicio: "todoist", para: "Tus tareas.", conectada: false, desde_la_app: true, varias: false, como: "" },
    { id: "telegram", nombre: "Telegram", servicio: "telegram", para: "Te escribe.", conectada: true, desde_la_app: false, varias: false, como: "x" },
  ]);
  assert.deepEqual(filas.map((f) => [f.id, f.boton]), [["whatsapp", "guiar"], ["gmail", "otra"], ["todoist", "conectar"], ["telegram", null]]);
  assert.equal(filas[0]!.estado, "Se vincula con un código QR desde tu ordenador.");
  assert.deepEqual(filas[2]!.marca, { tipo: "logo", slug: "todoist" });
});

test("tras volver del navegador, la hoja dice qué pasó en palabras", () => {
  assert.deepEqual(trasVolver("dismiss", "activa"), { fase: "conectada" });
  assert.equal(trasVolver("cancel", "ninguna").fase, "error");
  assert.equal(textoErrorConectar(409, "Composio no está configurado en tu ordenador"), "Composio no está configurado en tu ordenador.");
  assert.equal(textoErrorConectar(null), "Sin conexión con tu ordenador. Prueba cuando vuelva.");
});
