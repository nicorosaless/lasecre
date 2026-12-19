import assert from "node:assert/strict";
import { test } from "node:test";

import { anadirDictado, MINIMO_MS, mensajeDeFallo, nivelDeMetering, onda, reducirDictado, reposo, TEXTO, tiempoGrabado, type EstadoDictado } from "../dictado";

test("dictado: con permiso, el micro graba al momento", () => {
  assert.deepEqual(reducirDictado(reposo, { tipo: "micro", permiso: "concedido", ahora: 10 }), { fase: "grabando", desde: 10 });
});

test("dictado: la primera vez explica antes de que iOS pregunte", () => {
  const e = reducirDictado(reposo, { tipo: "micro", permiso: "sin_preguntar", ahora: 0 });
  assert.equal(e.fase, "explicar");
  assert.deepEqual(reducirDictado(e, { tipo: "permiso", concedido: true, ahora: 5 }), { fase: "grabando", desde: 5 });
  assert.deepEqual(reducirDictado(e, { tipo: "permiso", concedido: false, ahora: 5 }), { fase: "error", mensaje: TEXTO.sinPermiso });
  assert.deepEqual(reducirDictado(e, { tipo: "cancelar" }), reposo);
});

test("dictado: sin permiso lo dice en palabras", () => {
  assert.deepEqual(reducirDictado(reposo, { tipo: "micro", permiso: "denegado", ahora: 0 }), { fase: "error", mensaje: TEXTO.sinPermiso });
});

test("dictado: grabar, parar, transcribir y volver al reposo", () => {
  let e: EstadoDictado = { fase: "grabando", desde: 0 };
  assert.deepEqual(reducirDictado(e, { tipo: "micro", permiso: "concedido", ahora: 9 }), e, "otro toque al micro no reinicia");
  e = reducirDictado(e, { tipo: "parar", ahora: 4000 });
  assert.deepEqual(e, { fase: "transcribiendo" });
  assert.deepEqual(reducirDictado(e, { tipo: "cancelar" }), e, "lo que ya se manda no se cancela");
  assert.deepEqual(reducirDictado(e, { tipo: "transcrito" }), reposo);
});

test("dictado: un toque sin querer (menos de 0,6 s) no se manda", () => {
  assert.deepEqual(reducirDictado({ fase: "grabando", desde: 0 }, { tipo: "parar", ahora: MINIMO_MS - 1 }), reposo);
});

test("dictado: cancelar mientras graba vuelve al reposo", () => {
  assert.deepEqual(reducirDictado({ fase: "grabando", desde: 0 }, { tipo: "cancelar" }), reposo);
});

test("dictado: un fallo se enseña y se cierra", () => {
  const e = reducirDictado({ fase: "transcribiendo" }, { tipo: "fallo", mensaje: TEXTO.sinVoz });
  assert.deepEqual(e, { fase: "error", mensaje: "No se oye voz" });
  assert.deepEqual(reducirDictado(e, { tipo: "cerrar" }), reposo);
  assert.equal(reducirDictado(e, { tipo: "micro", permiso: "concedido", ahora: 1 }).fase, "grabando", "se puede volver a probar");
});

test("dictado: los errores del enlace en palabras", () => {
  assert.equal(mensajeDeFallo(422), "No se oye voz");
  assert.equal(mensajeDeFallo(503), "Tu ordenador no puede transcribir ahora");
  assert.equal(mensajeDeFallo(500), "Tu ordenador no puede transcribir ahora");
  assert.equal(mensajeDeFallo(413), TEXTO.largo);
  assert.equal(mensajeDeFallo(0), TEXTO.sinRed);
});

test("dictado: el texto se añade a lo escrito", () => {
  assert.equal(anadirDictado("", " hola "), "hola");
  assert.equal(anadirDictado("Mira", "el Racó"), "Mira el Racó");
  assert.equal(anadirDictado("Mira ", "el Racó"), "Mira el Racó");
  assert.equal(anadirDictado("Mira", "  "), "Mira");
});

test("dictado: tiempo, nivel y onda", () => {
  assert.equal(tiempoGrabado(7_400), "0:07");
  assert.equal(tiempoGrabado(83_000), "1:23");
  assert.equal(nivelDeMetering(-160), 0);
  assert.equal(nivelDeMetering(0), 1);
  assert.equal(nivelDeMetering(-25), 0.5);
  assert.equal(nivelDeMetering(undefined), 0);
  assert.deepEqual(onda([0.2, 0.4], 4), [0, 0, 0.2, 0.4]);
  assert.deepEqual(onda([1, 2, 3, 4, 5], 3), [3, 4, 5]);
});
