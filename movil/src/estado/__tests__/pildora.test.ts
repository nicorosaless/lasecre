import assert from "node:assert/strict";
import { test } from "node:test";

import { estadoInicial, reducir, vista, type AccionChat } from "../../api/chat";
import { etiquetaEstado } from "../adaptar";
import { SOSTENER_MS, sostener } from "../pildora";

const AHORA = Date.parse("2026-12-10T10:00:30Z");
const correr = (acciones: AccionChat[]) => acciones.reduce(reducir, estadoInicial());
const mio: AccionChat = { tipo: "historial", eventos: [{ seq: 1, uid: "u1", tipo: "entrada", autor: "marta", texto: "Hola", payload: {}, creado: "2026-12-10T10:00:00+00:00" }], ultimoSeq: 1 };

test("la píldora: «Pensando», el paso, «Escribiendo» al llegar texto y otra vez el paso si vuelve a una herramienta", () => {
  assert.equal(etiquetaEstado(vista(correr([mio])), AHORA), "Pensando");
  const conPaso = correr([mio, { tipo: "sse", evento: { tipo: "estado", datos: { turno: "t", herramienta: "web_search", paso: "Buscando en internet: «vuelos»" } } }]);
  assert.equal(etiquetaEstado(vista(conPaso), AHORA), "Buscando en internet: «vuelos»");
  const escribe = reducir(conPaso, { tipo: "sse", evento: { tipo: "delta", datos: { turno: "t", n: 1, segmento: "t:1", texto: "Hay", completo: "Hay" } } });
  assert.equal(etiquetaEstado(vista(escribe), AHORA), "Escribiendo");
  const otraVez = reducir(escribe, { tipo: "sse", evento: { tipo: "estado", datos: { turno: "t", herramienta: "read_file", paso: "Leyendo un archivo" } } });
  assert.equal(etiquetaEstado(vista(otraVez), AHORA), "Leyendo un archivo");
});

test("sostener: cada etiqueta se queda al menos 800 ms", () => {
  let s = sostener(null, "Pensando", 0);
  assert.deepEqual(s, { texto: "Pensando", desde: 0, esperar: 0 });
  s = sostener(s, "Buscando en internet", 100);
  assert.equal(s.texto, "Pensando");
  assert.equal(s.esperar, SOSTENER_MS - 100);
  s = sostener(s, "Buscando en internet", SOSTENER_MS);
  assert.deepEqual(s, { texto: "Buscando en internet", desde: SOSTENER_MS, esperar: 0 });
  // la misma etiqueta no reinicia el reloj
  assert.equal(sostener(s, "Buscando en internet", SOSTENER_MS + 50).desde, SOSTENER_MS);
  // irse (null) también espera, para que no parpadee entre dos pasos
  assert.equal(sostener(s, null, SOSTENER_MS + 10).texto, "Buscando en internet");
  assert.equal(sostener(s, null, 2 * SOSTENER_MS).texto, null);
});
