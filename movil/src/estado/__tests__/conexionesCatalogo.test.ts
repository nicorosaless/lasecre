import assert from "node:assert/strict";
import { test } from "node:test";

import type { ConexionApi, DisponibleApi } from "../../api/tipos";
import { esperaCatalogo, esperarConectada, filasConexiones, filasDisponibles, inicial, juntarPaginas, marcaDe, promesasFicha, seccionesCatalogo, trasVolver, type EstadoComposio } from "../conexiones";

const d = (o: Partial<DisponibleApi> & { id: string }): DisponibleApi => ({ nombre: o.id, servicio: o.id, para: "Para algo.", conectada: false, desde_la_app: true, varias: false, como: "", ...o });

/* ---------- la vuelta del permiso (el fallo de Google Calendar) ---------- */

test("tras el permiso manda Composio en vivo: activa es conectada aunque el navegador se cerrase a mano", () => {
  assert.deepEqual(trasVolver("success", "activa"), { fase: "conectada" });
  assert.deepEqual(trasVolver("dismiss", "activa"), { fase: "conectada" });
});

test("tras el permiso, cada estado en palabras y sin «Composio no confirmó»", () => {
  const textos = (["pendiente", "fallida", "ninguna", null] as (EstadoComposio | null)[]).map((e) => trasVolver("success", e));
  for (const f of textos) {
    assert.equal(f.fase, "error");
    if (f.fase === "error") assert.ok(!/Composio|confirm/.test(f.texto), f.texto);
  }
  assert.match((trasVolver("success", "pendiente") as { texto: string }).texto, /guardando/);
  assert.match((trasVolver("cancel", "ninguna") as { texto: string }).texto, /No se completó/);
});

test("esperar conectada: sondea hasta activa y para", async () => {
  const respuestas: EstadoComposio[] = ["pendiente", "pendiente", "activa", "activa"];
  let llamadas = 0;
  const dormidos: number[] = [];
  const r = await esperarConectada(async () => ({ estado: respuestas[llamadas++]! }), { intentos: 5, pausaMs: 10, dormir: async (ms) => void dormidos.push(ms) });
  assert.equal(r, "activa");
  assert.equal(llamadas, 3);
  assert.deepEqual(dormidos, [10, 10]);
});

test("esperar conectada: acotado, y un fallo de red cuenta como intento", async () => {
  let llamadas = 0;
  const r = await esperarConectada(
    async () => {
      llamadas++;
      if (llamadas === 1) throw new Error("sin red");
      return { estado: "pendiente" as const };
    },
    { intentos: 3, dormir: async () => {} },
  );
  assert.equal(r, "pendiente");
  assert.equal(llamadas, 3);
  assert.equal(await esperarConectada(async () => Promise.reject(new Error("x")), { intentos: 2, dormir: async () => {} }), null);
});

test("esperar conectada: fallida para en seco", async () => {
  let llamadas = 0;
  assert.equal(await esperarConectada(async () => (llamadas++, { estado: "fallida" as const }), { intentos: 3, dormir: async () => {} }), "fallida");
  assert.equal(llamadas, 1);
});

/* ---------- el catálogo ---------- */

test("Todoist conectada no va a «en tu ordenador»: sale conectada y sin botón", () => {
  const [todoist] = filasDisponibles([d({ id: "todoist", conectada: true, desde_la_app: true, cuentas: 1 })]);
  assert.equal(todoist!.boton, null);
  assert.equal(todoist!.conectada, true);
  assert.equal(todoist!.linea, "Conectada");
});

test("varias cuentas lo dice en la línea", () => {
  const [cal] = filasDisponibles([d({ id: "googlecalendar", nombre: "Google Calendar", servicio: "google_calendar", conectada: true, cuentas: 2 })]);
  assert.equal(cal!.linea, "Conectada · 2 cuentas");
  assert.deepEqual(cal!.marca, { tipo: "logo", slug: "googlecalendar" });
});

test("sugerida: el motivo va en la línea; si ya está conectada, no se sugiere", () => {
  const [notion, gh] = filasDisponibles([
    d({ id: "notion", nombre: "Notion", categoria: "Productividad", sugerida: { motivo: "Te llegan 5 correos de Notion a la semana." } }),
    d({ id: "github", conectada: true, sugerida: { motivo: "x" } }),
  ]);
  assert.equal(notion!.linea, "Te llegan 5 correos de Notion a la semana.");
  assert.equal(notion!.sugerida, "Te llegan 5 correos de Notion a la semana.");
  assert.equal(gh!.sugerida, null);
});

test("una app con clave o sin OAuth gestionado pide guía y dice cómo", () => {
  const [el] = filasDisponibles([d({ id: "elevenlabs", desde_la_app: false, auth: "clave", como: "Se conecta con una clave de la app." })]);
  assert.equal(el!.boton, "guiar");
  assert.equal(el!.estado, "Se conecta con una clave de la app.");
});

test("secciones: Conectadas, Sugeridas para ti y Todas las apps, sin repetir", () => {
  const filas = filasDisponibles([
    d({ id: "gmail", conectada: true }),
    d({ id: "notion", sugerida: { motivo: "m" } }),
    d({ id: "slack" }),
    d({ id: "raco", conectada: true, desde_la_app: false, propia: true }),
  ]);
  const s = seccionesCatalogo(filas, false);
  assert.deepEqual(s.map((x) => [x.titulo, x.filas.map((f) => f.id)]), [
    ["Conectadas", ["gmail", "raco"]],
    ["Sugeridas para ti", ["notion"]],
    ["Todas las apps", ["slack"]],
  ]);
  assert.deepEqual(seccionesCatalogo(filas, true).map((x) => x.titulo), ["Resultados"]);
  assert.deepEqual(seccionesCatalogo([], true), []);
  assert.deepEqual(seccionesCatalogo(filasDisponibles([d({ id: "slack" })]), false).map((x) => x.titulo), ["Todas las apps"]);
});

test("juntar páginas no repite apps", () => {
  assert.deepEqual(juntarPaginas([d({ id: "a" }), d({ id: "b" })], [d({ id: "b" }), d({ id: "c" })]).map((x) => x.id), ["a", "b", "c"]);
});

/* ---------- logos ---------- */

test("logo: Simple Icons si existe, también con otro nombre en Composio", () => {
  assert.deepEqual(marcaDe("notion", "Notion", "https://logos.composio.dev/api/notion"), { tipo: "logo", slug: "notion" });
  assert.deepEqual(marcaDe("twitter", "Twitter", null), { tipo: "logo", slug: "x" });
});

test("logo: lo propio con su icono", () => {
  // un módulo que la app no conoce: su inicial
  assert.equal(marcaDe("campus", "Campus virtual").tipo, "inicial");
  assert.equal(marcaDe("t3", "T3 Code").tipo, "icono");
});

test("logo: sin Simple Icons, el de Composio con la inicial de respaldo; sin nada, la inicial", () => {
  const m = marcaDe("calendarhero", "CalendarHero", "https://logos.composio.dev/api/calendarhero");
  assert.equal(m.tipo, "remoto");
  if (m.tipo === "remoto") assert.equal(m.letra, "C");
  assert.equal(marcaDe("rara", "rara app", "http://inseguro/logo.png").tipo, "inicial");
  assert.deepEqual(inicial("  ñandú"), inicial("ñandú"));
  const i = inicial("ñandú");
  assert.equal((inicial("El Racó") as { letra: string }).letra, "R");
  assert.equal(i.tipo === "inicial" && i.letra, "Ñ");
  assert.equal(inicial("").tipo === "inicial" && (inicial("") as { letra: string }).letra, "?");
});

test("la inicial tiene un tono estable por app y de la paleta sólida", () => {
  const a = inicial("Calendly");
  const b = inicial("Calendly");
  assert.deepEqual(a, b);
  if (a.tipo === "inicial") assert.match(a.tono, /^#[0-9A-F]{6}$/);
});

/* ---------- la lista y la ficha ---------- */

test("lo conectado en Composio que el inventario no sigue: con su logo y sin «Probar ahora»", () => {
  const c: ConexionApi = { nombre: "calendarhero", nombre_visible: "CalendarHero", servicio: "calendarhero", clase: "app", ok: true, error: "", mensaje: "Conectada", logo: "https://logos.composio.dev/api/calendarhero", se_prueba: false };
  const { apps } = filasConexiones([c], new Date("2026-12-11T09:00:00Z"));
  assert.equal(apps[0]!.marca.tipo, "remoto");
  assert.equal(apps[0]!.sePrueba, false);
  const gh = filasConexiones([{ ...c, nombre: "github", servicio: "github", nombre_visible: "GitHub" }], new Date()).apps[0]!;
  assert.deepEqual(gh.marca, { tipo: "logo", slug: "github" });
  const gmail = filasConexiones([{ nombre: "gmail_upc", ok: true, error: "" }], new Date()).apps[0]!;
  assert.equal(gmail.sePrueba, true);
});

test("la ficha promete lo de Muse en palabras de Naru y sin jerga", () => {
  const p = promesasFicha({ titulo: "Notion", para: "La secre podrá usar Notion por ti cuando se lo pidas." });
  assert.equal(p.length, 3);
  assert.match(p[1]!.texto, /permiso antes de enviar, borrar o cambiar nada en Notion/);
  for (const x of p) assert.ok(!/MCP|toolkit|OAuth|Composio/.test(x.texto), x.texto);
});

test("esperaCatalogo: mientras la caja baja la lista entera, se vuelve a pedir cada vez más espaciado y al final se para", () => {
  assert.equal(esperaCatalogo(false, 0), null);
  assert.equal(esperaCatalogo(true, 0), 2000);
  assert.equal(esperaCatalogo(true, 1), 3000);
  assert.ok((esperaCatalogo(true, 5) ?? 0) <= 10_000);
  assert.equal(esperaCatalogo(true, 12), null);
});
