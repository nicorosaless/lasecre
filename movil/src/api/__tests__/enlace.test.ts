import assert from "node:assert/strict";
import { test } from "node:test";

import { analizarEnlace, normalizarCodigoCorto, normalizarUrl } from "../enlace";

const LARGO = "q1W2e3R4t5Y6u7I8o9P0a1S2d3F4g5H6j7K8l9Z0x1C"; // 43 = 32 bytes base64url

test("analizarEnlace: secre://emparejar con u codificada", () => {
  const u = encodeURIComponent("https://caja.tail.ts.net:8469");
  assert.deepEqual(analizarEnlace(`secre://emparejar?u=${u}&c=${LARGO}`), {
    url: "https://caja.tail.ts.net:8469",
    codigo: LARGO,
  });
});

test("analizarEnlace: también secre:///emparejar, orden cambiado y barra final", () => {
  const u = encodeURIComponent("https://caja.tail.ts.net:8469/");
  assert.deepEqual(analizarEnlace(`secre:///emparejar/?c=${LARGO}&u=${u}`), {
    url: "https://caja.tail.ts.net:8469",
    codigo: LARGO,
  });
});

test("analizarEnlace: rechaza otro esquema, otra ruta, u no http y c mal", () => {
  const u = encodeURIComponent("https://caja");
  assert.equal(analizarEnlace(`https://emparejar?u=${u}&c=${LARGO}`), null);
  assert.equal(analizarEnlace(`secre://otra?u=${u}&c=${LARGO}`), null);
  assert.equal(analizarEnlace(`secre://emparejar?u=${encodeURIComponent("javascript:alert(1)")}&c=${LARGO}`), null);
  assert.equal(analizarEnlace(`secre://emparejar?u=${u}&c=corto`), null);
  assert.equal(analizarEnlace(`secre://emparejar?u=${u}`), null);
  assert.equal(analizarEnlace("basura %%"), null);
});

test("normalizarCodigoCorto: minúsculas, espacios, sin guion y Crockford", () => {
  assert.equal(normalizarCodigoCorto("abcd-efgh"), "ABCD-EFGH");
  assert.equal(normalizarCodigoCorto(" abcd efgh "), "ABCD-EFGH");
  assert.equal(normalizarCodigoCorto("abcdefgh"), "ABCD-EFGH");
  // O → 0, I y L → 1 (Crockford)
  assert.equal(normalizarCodigoCorto("oilk-mnpq"), "011K-MNPQ");
});

test("normalizarCodigoCorto: null si no son 8 símbolos válidos", () => {
  assert.equal(normalizarCodigoCorto("abcd-efg"), null);
  assert.equal(normalizarCodigoCorto("abcd-efghj"), null);
  assert.equal(normalizarCodigoCorto("abcd-efgu"), null); // U no existe
  assert.equal(normalizarCodigoCorto("abcd*efg"), null);
});

test("normalizarUrl: pone https y quita la barra final", () => {
  assert.equal(normalizarUrl("caja.tail.ts.net:8469/"), "https://caja.tail.ts.net:8469");
  assert.equal(normalizarUrl(" http://100.64.0.1:8649 "), "http://100.64.0.1:8649");
  assert.equal(normalizarUrl(""), null);
  assert.equal(normalizarUrl("ftp://x"), null);
  assert.equal(normalizarUrl("con espacio.net"), null);
});
