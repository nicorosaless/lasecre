import assert from "node:assert/strict";
import { test } from "node:test";

import { saludoDe, sugerenciasDe } from "../chatVacio";
import type { Instancia } from "../../api/tipos";

const inst = (o: Partial<Instancia>): Instancia => ({
  nombre: "Naru",
  dueno: "Marta",
  version: "1",
  modulos: [],
  capacidades: { navegador_en_vivo: false },
  ...o,
});

const BASE = ["¿Qué tengo hoy?", "¿Qué me ha llegado?", "Recuérdame algo mañana"];
const UPC = "¿Qué entregas tengo esta semana?";

test("sin módulo de la universidad, las tres de siempre", () => {
  assert.deepEqual(sugerenciasDe(inst({ modulos: ["correo"] })), BASE);
  assert.deepEqual(sugerenciasDe(null), BASE);
});

test("con el módulo upc o en la caja de antes, también las entregas", () => {
  assert.deepEqual(sugerenciasDe(inst({ modulos: ["upc"] })), [...BASE, UPC]);
  assert.deepEqual(sugerenciasDe(inst({ legado: true })), [...BASE, UPC]);
});

test("saluda por el nombre si la instancia lo da", () => {
  assert.equal(saludoDe(inst({ dueno: "Marta" })), "Hola, Marta");
  assert.equal(saludoDe(inst({ dueno: "Marta López" })), "Hola, Marta");
});

test("sin nombre, solo «Hola»", () => {
  assert.equal(saludoDe(inst({ dueno: null })), "Hola");
  assert.equal(saludoDe(inst({ dueno: "  " })), "Hola");
  assert.equal(saludoDe(null), "Hola");
});
