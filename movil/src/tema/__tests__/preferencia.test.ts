import assert from "node:assert/strict";
import { test } from "node:test";

import { colorLibre, contraste, hslAHex, posicionLibre } from "../colorSecre";
import { coloresSecre, esquemaNativo, leerPreferencia, ORDEN_MODOS, ORDEN_SECRE, PREFERENCIA_INICIAL, resolverModo } from "../preferencia";

test("modo: claro y oscuro mandan aunque el iPhone diga otra cosa", () => {
  assert.equal(resolverModo("claro", "dark"), "claro");
  assert.equal(resolverModo("oscuro", "light"), "oscuro");
});

test("modo: «Sistema» sigue al iPhone y, si no lo sabe, oscuro", () => {
  assert.equal(resolverModo("sistema", "light"), "claro");
  assert.equal(resolverModo("sistema", "dark"), "oscuro");
  assert.equal(resolverModo("sistema", null), "oscuro");
  assert.equal(resolverModo("sistema", undefined), "oscuro");
});

test("modo: el selector va en orden Claro, Oscuro, Sistema", () => {
  assert.deepEqual(ORDEN_MODOS, ["claro", "oscuro", "sistema"]);
});

test("modo: lo nativo (alertas, teclado, navegador) se fuerza igual; «Sistema» lo suelta", () => {
  assert.equal(esquemaNativo("claro"), "light");
  assert.equal(esquemaNativo("oscuro"), "dark");
  assert.equal(esquemaNativo("sistema"), "unspecified");
});

test("preferencia: lo guardado antes del selector (sin modo) queda en «Sistema»", () => {
  assert.deepEqual(leerPreferencia('{"acento":"verde","fondo":"liso"}'), { acento: "verde", fondo: "liso", modo: "sistema", secre: "tinta" });
});

test("preferencia: se lee el modo guardado", () => {
  assert.deepEqual(leerPreferencia('{"acento":"verde","fondo":"liso","modo":"claro"}'), { acento: "verde", fondo: "liso", modo: "claro", secre: "tinta" });
});

test("preferencia: un modo desconocido no tira lo demás", () => {
  assert.deepEqual(leerPreferencia('{"acento":"verde","fondo":"liso","modo":"sepia"}'), { acento: "verde", fondo: "liso", modo: "sistema", secre: "tinta" });
});

test("preferencia: nada, JSON roto o acento desconocido: null (se quedan los de por defecto)", () => {
  assert.equal(leerPreferencia(null), null);
  assert.equal(leerPreferencia("{roto"), null);
  assert.equal(leerPreferencia('{"acento":"fucsia","fondo":"liso"}'), null);
});

test("por defecto: blanco y negro (acento «mono» y la secre en tinta)", () => {
  assert.equal(PREFERENCIA_INICIAL.acento, "mono");
  assert.equal(PREFERENCIA_INICIAL.secre, "tinta");
});

test("preferencia: lo guardado sin color de la secre queda en tinta", () => {
  assert.equal(leerPreferencia('{"acento":"verde","fondo":"liso","modo":"claro"}')?.secre, "tinta");
});

test("preferencia: se lee el color de la secre; uno desconocido no tira lo demás", () => {
  assert.equal(leerPreferencia('{"acento":"verde","fondo":"liso","secre":"naranja"}')?.secre, "naranja");
  assert.deepEqual(leerPreferencia('{"acento":"azul","fondo":"liso","secre":"fucsia"}'), { acento: "azul", fondo: "liso", modo: "sistema", secre: "tinta" });
});

test("color de la secre: tinta es negra con cara blanca en claro y al revés en oscuro", () => {
  assert.deepEqual(coloresSecre("tinta", "claro"), { cuerpo: "#111112", cara: "#FFFFFF" });
  assert.deepEqual(coloresSecre("tinta", "oscuro"), { cuerpo: "#FFFFFF", cara: "#111112" });
});

test("color de la secre: 16 a mano; los de color, iguales en los dos modos y con la cara que más se lee", () => {
  assert.equal(ORDEN_SECRE.length, 16);
  assert.equal(ORDEN_SECRE[0], "tinta");
  for (const id of ORDEN_SECRE.filter((x) => x !== "tinta")) {
    const c = coloresSecre(id, "claro");
    assert.ok(contraste(c.cuerpo, c.cara) >= 3, `${id}: ${c.cuerpo} sobre ${c.cara}`);
    assert.deepEqual(coloresSecre(id, "oscuro"), c);
  }
  // los de antes conservan su muestra
  assert.equal(coloresSecre("verde", "claro").cuerpo, "#2B7D6F");
  assert.equal(coloresSecre("azul", "claro").cara, "#FFFFFF");
  assert.equal(coloresSecre("mostaza", "claro").cara, "#111112");
});

test("color libre: un #RRGGBB vale, se guarda y lleva su cara", () => {
  assert.equal(leerPreferencia('{"acento":"verde","fondo":"liso","secre":"#7a2e5a"}')?.secre, "#7a2e5a");
  assert.deepEqual(coloresSecre("#7a2e5a", "oscuro"), { cuerpo: "#7A2E5A", cara: "#FFFFFF" });
  assert.deepEqual(coloresSecre("#f5e6a0", "claro"), { cuerpo: "#F5E6A0", cara: "#111112" });
  assert.equal(leerPreferencia('{"acento":"verde","fondo":"liso","secre":"#zzz"}')?.secre, "tinta");
});

test("selector libre: tono y luz a color y vuelta", () => {
  assert.equal(hslAHex(0, 1, 0.5), "#FF0000");
  assert.equal(hslAHex(120, 1, 0.25), "#008000");
  assert.equal(hslAHex(240, 0, 0.5), "#808080");
  const c = colorLibre(0.9 * 360, 0.5);
  const p = posicionLibre(c);
  assert.ok(Math.abs(p.tono - 0.9) < 0.01);
  assert.ok(Math.abs(p.luz - 0.5) < 0.02);
  assert.equal(colorLibre(200, 2), colorLibre(200, 1));
});
