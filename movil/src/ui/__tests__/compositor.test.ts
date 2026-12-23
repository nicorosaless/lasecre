import assert from "node:assert/strict";
import { test } from "node:test";

import { botonesCompositor, CAMPO } from "../compositor";

test("compositor: la caja vacía es 6 pt más alta que antes (36 → 42) y el cristal llega a 48", () => {
  assert.equal(CAMPO.min, 42);
  assert.equal(CAMPO.min + 2 * CAMPO.margen, 48);
  assert.equal(CAMPO.boton, 36);
});

test("compositor: una línea de texto queda centrada en la caja mínima", () => {
  assert.equal(CAMPO.relleno * 2 + CAMPO.linea, CAMPO.min);
  assert.equal(CAMPO.min - CAMPO.boton, 2 * 3, "los botones quedan a 3 pt del borde, como antes");
});

test("compositor: mientras la secre contesta, con texto se ve Enviar y Parar sigue al lado", () => {
  assert.deepEqual(botonesCompositor({ ocupado: true, hay: true, dictar: true }), ["parar", "enviar"]);
  assert.deepEqual(botonesCompositor({ ocupado: true, hay: false, dictar: true }), ["parar", "dictar"]);
  assert.deepEqual(botonesCompositor({ ocupado: false, hay: true, dictar: true }), ["enviar"]);
  assert.deepEqual(botonesCompositor({ ocupado: false, hay: false, dictar: true }), ["dictar"]);
  assert.deepEqual(botonesCompositor({ ocupado: false, hay: false, dictar: false }), ["hueco"]);
  assert.deepEqual(botonesCompositor({ ocupado: false, hay: true, dictar: true, pararTarea: true }), ["pararTarea", "enviar"]);
  assert.deepEqual(botonesCompositor({ ocupado: true, hay: true, dictar: true, pararTarea: true }), ["parar", "enviar"]);
});
