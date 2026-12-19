import assert from "node:assert/strict";
import { test } from "node:test";

import { mismaLista } from "../estable";

test("mismos elementos por identidad: devuelve la lista anterior", () => {
  const a = { id: 1 };
  const b = { id: 2 };
  const previa = [a, b];
  assert.equal(mismaLista(previa, [a, b]), previa);
});

test("un elemento distinto, otro orden u otra longitud: la nueva", () => {
  const a = { id: 1 };
  const b = { id: 2 };
  const previa = [a, b];
  const cambiada = [a, { id: 2 }];
  assert.equal(mismaLista(previa, cambiada), cambiada);
  const otroOrden = [b, a];
  assert.equal(mismaLista(previa, otroOrden), otroOrden);
  const mas = [a, b, { id: 3 }];
  assert.equal(mismaLista(previa, mas), mas);
  const nueva = [a];
  assert.equal(mismaLista(null, nueva), nueva);
});
