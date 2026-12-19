import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { test } from "node:test";

/**
 * Contrato entre el motor de la llamada (`modules/naru/ios/VozNaru.swift`) y la web de la voz
 * (`voz/app/static`). VozNaru no toca la lógica de la web: lee lo que pinta y llama a sus funciones.
 * Si la web cambia un id o una función, la llamada se queda muda sin que nada falle; esto lo ve antes.
 */

const raiz = new URL("../../../../", import.meta.url);
const swift = readFileSync(new URL("movil/modules/naru/ios/VozNaru.swift", raiz), "utf8");
// La web de la voz se queda en la instancia del autor: en el repo público estas pruebas se saltan.
const sinVoz = !existsSync(new URL("voz/app/static/index.html", raiz));
const html = sinVoz ? "" : readFileSync(new URL("voz/app/static/index.html", raiz), "utf8");
const app = sinVoz ? "" : readFileSync(new URL("voz/app/static/app.js", raiz), "utf8");

/** Los bloques de JavaScript que Swift manda a la página (`"""…"""`). */
function bloques(): string[] {
  return [...swift.matchAll(/"""\n([\s\S]*?)\n\s*"""/g)].map((m) => (m[1] ?? "").replace(/\\\((si \? "true" : "false")\)/g, "true"));
}

test("voz: el JavaScript que inyecta VozNaru es JavaScript válido", { skip: sinVoz }, () => {
  const js = bloques();
  assert.ok(js.length >= 4, `solo ${js.length} bloques`);
  // `new Function` solo compila: un error de sintaxis salta aquí sin ejecutar nada.
  for (const b of js) {
    try {
      new Function(b);
    } catch (e) {
      assert.fail(`${String(e)} en: ${b.slice(0, 80)}`);
    }
  }
});

test("voz: los ids que lee VozNaru existen en la web de la voz", { skip: sinVoz }, () => {
  const ids = new Set([...swift.matchAll(/(?:\$|getElementById)\("([a-z-]+)"\)/g)].map((m) => m[1]));
  for (const id of ["app", "error", "error-titulo", "error-detalle", "error-accion", "mute", "activar-sonido", "personaje"]) {
    assert.ok(ids.has(id), `VozNaru ya no lee #${id}: quita el id de esta lista`);
  }
  for (const id of ids) assert.ok(html.includes(`id="${id}"`), `#${id} no está en index.html`);
});

test("voz: las funciones y variables de la web que usa VozNaru siguen ahí", { skip: sinVoz }, () => {
  const globales: [string, RegExp][] = [
    ["llamar", /^async function llamar\(/m],
    ["colgar", /^async function colgar\(/m],
    ["reproducirVoz", /^async function reproducirVoz\(/m],
    ["estadoActual", /\bestadoActual = "colgado"/],
    ["silenciado", /\blet silenciado\b/],
    ["miLlamada", /^let miLlamada\b/m],
    ["window.secreVoz.alternarMicro", /window\.secreVoz = \{ alternarMicro \}/],
    ["data-micro", /app\.dataset\.micro = /],
    ["data-estado", /app\.dataset\.estado = /],
    ["nivel del personaje", /personaje\.setAttribute\("nivel"/],
    ["api/colgar", /fetch\("api\/colgar"/],
  ];
  for (const [nombre, patron] of globales) {
    assert.ok(swift.includes(nombre.split(" ")[0]!), `VozNaru ya no usa ${nombre}`);
    assert.ok(patron.test(app), `${nombre} ya no está en app.js`);
  }
});

test("voz: las fases que entiende la app son las de la web", { skip: sinVoz }, async () => {
  const { reducirLlamada, inicio } = await import("../llamada");
  const etiquetas = app.match(/const ETIQUETAS = \{([\s\S]*?)\};/)?.[1] ?? "";
  const fases = [...etiquetas.matchAll(/"?([a-z ]+)"?:/g)].map((m) => (m[1] ?? "").trim());
  assert.ok(fases.includes("hablando"));
  for (const f of fases) {
    if (f === "silenciado") continue; // la web solo lo pinta; su estado sigue siendo escuchando/te oigo
    const e = reducirLlamada(inicio, { tipo: "estado", estado: f, silenciado: false, micro: true, sonido: false, error: null }, 0);
    assert.ok(f === "colgado" ? e === inicio || e.fase === "conectando" : e.fase === f || (f === "error" && e.fase === "error"), `fase ${f}`);
  }
});
