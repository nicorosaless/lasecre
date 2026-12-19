import assert from "node:assert/strict";
import { test } from "node:test";

import { pegarInicial, reducirPegar, textoAPegar, type AccionPegar, type EstadoPegar } from "../pegar";

const correr = (acciones: AccionPegar[], desde: EstadoPegar = pegarInicial) => acciones.reduce(reducirPegar, desde);
const hayTexto = (compositor = ""): AccionPegar => ({ tipo: "sondeo", hayTexto: true, hayImagen: false, compositor });
const hayImagen: AccionPegar = { tipo: "sondeo", hayTexto: true, hayImagen: true, compositor: "" };
const nada: AccionPegar = { tipo: "sondeo", hayTexto: false, hayImagen: false, compositor: "" };

test("pegar: al enfocar con algo copiado se ofrece; sin nada, no", () => {
  assert.equal(correr([hayTexto()]).oferta, "texto");
  assert.equal(correr([nada]).oferta, null);
});

test("pegar: con imagen (y su enlace en texto) se ofrece la imagen", () => {
  assert.equal(correr([hayImagen]).oferta, "imagen");
});

test("pegar: cerrado, no vuelve al enfocar otra vez; sí tras un cambio del portapapeles", () => {
  const cerrado = correr([hayTexto(), { tipo: "cerrar" }]);
  assert.equal(cerrado.oferta, null);
  assert.equal(correr([hayTexto()], cerrado).oferta, null, "otro enfoque, mismo portapapeles");
  assert.equal(correr([{ tipo: "cambio" }, hayTexto()], cerrado).oferta, "texto");
});

test("pegar: usado, no se repite hasta el siguiente cambio", () => {
  const usado = correr([hayTexto(), { tipo: "usado", texto: "Lab 8" }]);
  assert.equal(usado.oferta, null);
  assert.equal(correr([hayTexto("Lab 8")], usado).oferta, null);
  assert.equal(correr([{ tipo: "cambio" }, hayTexto("Lab 8")], usado).oferta, "texto", "copió otra cosa");
});

test("pegar: al volver a primer plano se ofrece otra vez, salvo si ese texto ya está escrito", () => {
  const usado = correr([hayTexto(), { tipo: "usado", texto: "Lab 8" }]);
  assert.equal(correr([{ tipo: "volver" }, hayTexto("Mira el Lab 8 ")], usado).oferta, null, "lo pegado sigue en el compositor");
  assert.equal(correr([{ tipo: "volver" }, hayTexto("")], usado).oferta, "texto", "lo borró o copió otra cosa fuera");
  const cerrado = correr([hayImagen, { tipo: "cerrar" }]);
  assert.equal(correr([{ tipo: "volver" }, hayImagen], cerrado).oferta, "imagen");
});

test("pegar: el sondeo que ya no encuentra nada quita el chip", () => {
  assert.equal(correr([hayTexto(), nada]).oferta, null);
});

test("pegar: el estado no cambia si el sondeo dice lo mismo (no repinta)", () => {
  const e = correr([hayTexto()]);
  assert.equal(reducirPegar(e, hayTexto()), e);
});

test("texto a pegar: nada si está vacío o ya está en el compositor", () => {
  assert.equal(textoAPegar("", "hola"), "hola");
  assert.equal(textoAPegar("dime hola ya", " hola "), null);
  assert.equal(textoAPegar("", "   "), null);
});
