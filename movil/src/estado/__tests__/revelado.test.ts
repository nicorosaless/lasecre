import assert from "node:assert/strict";
import { test } from "node:test";

import { CIERRE_MS, corteVisible, inicioRevelado, revelar, type Revelado } from "../revelado";

const cero: Revelado = { n: 0, v: 0, para: 0 };

test("revelar: a velocidad proporcional a lo que falta y acaba unos 200 ms después de cada fotograma", () => {
  let r = cero;
  let ms = 0;
  while (r.n < 400 && ms < 2000) {
    r = revelar(r, 400, 16);
    ms += 16;
  }
  assert.equal(r.n, 400);
  assert.ok(ms <= CIERRE_MS + 32, `tardó ${ms} ms`);
  // el primer fotograma no lo suelta todo de golpe
  assert.ok(revelar(cero, 400, 16).n < 100);
  // llega más texto a medias: recalcula y vuelve a acabar ~200 ms después
  r = revelar(revelar(cero, 100, 100), 300, 16);
  ms = 16;
  while (r.n < 300 && ms < 2000) {
    r = revelar(r, 300, 16);
    ms += 16;
  }
  assert.ok(ms <= CIERRE_MS + 32, `tardó ${ms} ms`);
  // con poco pendiente, avanza al menos un carácter
  assert.equal(revelar({ n: 9, v: 0, para: 9 }, 10, 1).n, 10);
});

test("revelar: nunca se pasa ni retrocede por su cuenta", () => {
  assert.equal(revelar({ n: 10, v: 0, para: 10 }, 10, 16).n, 10);
  assert.equal(revelar(cero, 5, 10_000).n, 5);
  assert.equal(revelar({ n: 8, v: 0, para: 8 }, 5, 16).n, 5); // el texto encogió (Hermes lo reescribió)
});

test("inicioRevelado: si el texto se reescribe, se vuelve al prefijo común", () => {
  assert.equal(inicioRevelado("Mañana tienes", "Mañana, tienes", 13), 6);
  assert.equal(inicioRevelado("Hola", "Hola, Marta", 4), 4);
  assert.equal(inicioRevelado("Hola", "Hola, Marta", 2), 2);
});

test("corteVisible: no parte una palabra ni un emoji", () => {
  assert.equal(corteVisible("Hola Inés", 2), 4);
  assert.equal(corteVisible("Hola Inés", 5), 5);
  assert.equal(corteVisible("Hola Inés", 9), 9);
  const e = "Va 👍 ya";
  assert.equal(corteVisible(e, 4), 5);
  // una palabra muy larga (una URL) sí se parte, para que no se quede parada
  const url = "https://" + "x".repeat(200);
  assert.ok(corteVisible(url, 10) < 60);
});
