import assert from "node:assert/strict";
import { test } from "node:test";

import { botonesCompositor, CAMPO, lineasCampo } from "../compositor";

test("compositor: la caja vacía es 6 pt más alta que antes (36 → 42) y el cristal llega a 48", () => {
  assert.equal(CAMPO.min, 42);
  assert.equal(CAMPO.min + 2 * CAMPO.margen, 48);
  assert.equal(CAMPO.boton, 36);
});

test("compositor: una línea de texto queda centrada en la caja mínima", () => {
  assert.equal(CAMPO.relleno * 2 + CAMPO.linea, CAMPO.min);
  assert.equal(CAMPO.min - CAMPO.boton, 2 * 3, "los botones quedan a 3 pt del borde, como antes");
});

test("compositor: crece hasta 6 líneas y a partir de ahí hace scroll por dentro", () => {
  assert.equal(CAMPO.max, CAMPO.linea * 6 + CAMPO.relleno * 2);
  assert.equal(lineasCampo(CAMPO.min), 1);
  assert.equal(lineasCampo(CAMPO.linea * 3 + CAMPO.relleno * 2), 3);
  assert.equal(lineasCampo(CAMPO.max), 6);
  assert.equal(lineasCampo(CAMPO.max + 400), 6, "más de 6 líneas no crece más");
  assert.equal(lineasCampo(0), 1);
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
