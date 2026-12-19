import assert from "node:assert/strict";
import { test } from "node:test";

import { arrastreCajon, cajonQuedaAbierto, deslizamientoFila, posTramo, pulgarSegmentado, resuelveAlSoltar, subidaCompositor } from "../geometria";

test("sin medir aún, no hay pulgar (nunca nace con ancho 0)", () => {
  assert.equal(pulgarSegmentado(0, 3, 0), null);
  assert.equal(pulgarSegmentado(300, 0, 0), null);
});

test("el pulgar mide un hueco entero y se coloca en el elegido", () => {
  assert.deepEqual(pulgarSegmentado(308, 3, 0), { ancho: 100, x: 0 });
  assert.deepEqual(pulgarSegmentado(308, 3, 2), { ancho: 100, x: 200 });
});

test("una selección fuera de rango se queda en los bordes", () => {
  assert.deepEqual(pulgarSegmentado(208, 2, 5), { ancho: 100, x: 100 });
  assert.deepEqual(pulgarSegmentado(208, 2, -1), { ancho: 100, x: 0 });
});

test("el compositor no se mueve si el teclado no llega a él", () => {
  assert.equal(subidaCompositor(0, 96), 0);
  assert.equal(subidaCompositor(80, 96), 0);
});

test("con el teclado, el compositor queda 8 pt por encima", () => {
  assert.equal(subidaCompositor(336, 96), 248);
});

test("un plano partido en filas (lista virtualizada): esquinas solo en los extremos", () => {
  assert.equal(posTramo(0, 1), "sola");
  assert.deepEqual([0, 1, 2].map((i) => posTramo(i, 3)), ["primera", "media", "ultima"]);
  assert.deepEqual([0, 1].map((i) => posTramo(i, 2)), ["primera", "ultima"]);
});

test("cajón: el arrastre se acota a un lado según esté abierto o cerrado", () => {
  assert.equal(arrastreCajon(159, 318, false), 0.5);
  assert.equal(arrastreCajon(-50, 318, false), 0);
  assert.equal(arrastreCajon(999, 318, false), 1);
  assert.equal(arrastreCajon(-159, 318, true), -0.5);
  assert.equal(arrastreCajon(40, 318, true), 0);
  assert.equal(arrastreCajon(-999, 318, true), -1);
});

test("cajón: al soltar, abre pasado un 35 % o con un tirón; cierra pasado un 25 % o con un tirón", () => {
  assert.equal(cajonQuedaAbierto(0.3, 0, false), false);
  assert.equal(cajonQuedaAbierto(0.36, 0, false), true);
  assert.equal(cajonQuedaAbierto(0.1, 600, false), true);
  assert.equal(cajonQuedaAbierto(-0.2, 0, true), true);
  assert.equal(cajonQuedaAbierto(-0.26, 0, true), false);
  assert.equal(cajonQuedaAbierto(-0.05, -600, true), false);
});

test("fila: el deslizamiento se acota a 140 y resuelve pasados 80", () => {
  assert.equal(deslizamientoFila(-200), -140);
  assert.equal(deslizamientoFila(30), 0);
  assert.equal(resuelveAlSoltar(-79), false);
  assert.equal(resuelveAlSoltar(-81), true);
});
