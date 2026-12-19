import assert from "node:assert/strict";
import { test } from "node:test";

import type { ItemMensaje } from "../../api/chat";
import { Servidor, SinRed } from "../../api/errores";
import { accionTrasDeshacerFallido, accionTrasMarcar, debeRecargarFallos, limpiarMotivo, lineaFallo, MAX_MOTIVO, reducirFallos, seqMarcable, sePuedeMarcar, type Fallos } from "../fallos";

const naru = (p: Partial<ItemMensaje> = {}): ItemMensaje => ({
  clase: "mensaje", clave: "msg:t:1", seq: 45, orden: 1, quien: "naru", texto: "hola", uid: null, provisional: false, envio: "hecho", ...p,
});

test("solo se marca una respuesta de la secre cerrada y con seq", () => {
  assert.equal(seqMarcable(naru()), 45);
  assert.equal(seqMarcable(naru({ provisional: true })), null);
  assert.equal(seqMarcable(naru({ seq: null })), null);
  assert.equal(seqMarcable(naru({ quien: "yo" })), null);
  assert.equal(seqMarcable(undefined), null);
});

test("marcar, apuntar, deshacer y volver a marcar", () => {
  let f: Fallos = {};
  f = reducirFallos(f, { tipo: "enviar", seq: 45, uid: "u1" });
  assert.deepEqual(f[45], { st: "enviando", uid: "u1" });
  assert.equal(sePuedeMarcar(f[45]), false);
  /* un segundo toque mientras se envía no cambia nada: no se marca dos veces */
  assert.equal(reducirFallos(f, { tipo: "enviar", seq: 45, uid: "u2" }), f);
  f = reducirFallos(f, { tipo: "apuntado", seq: 45, id: "fb_000000000001" });
  assert.deepEqual(lineaFallo(f[45]), { texto: "Apuntado como fallo", deshacer: true, tono: "normal" });
  f = reducirFallos(f, { tipo: "deshacer", seq: 45 });
  assert.equal(f[45]?.st, "deshaciendo");
  f = reducirFallos(f, { tipo: "deshecho", seq: 45 });
  assert.equal(f[45], undefined);
  assert.equal(sePuedeMarcar(f[45]), true);
});

test("si falla marcar se puede reintentar; si falla deshacer sigue apuntado", () => {
  let f: Fallos = reducirFallos({}, { tipo: "enviar", seq: 7, uid: "u" });
  f = reducirFallos(f, { tipo: "error", seq: 7, texto: "No llego a tu ordenador. Prueba otra vez." });
  assert.equal(lineaFallo(f[7])?.tono, "mal");
  assert.equal(sePuedeMarcar(f[7]), true);
  f = reducirFallos(f, { tipo: "apuntado", seq: 7, id: "fb_a" });
  f = reducirFallos(f, { tipo: "deshacer", seq: 7 });
  f = reducirFallos(f, { tipo: "error", seq: 7, texto: "x" });
  assert.deepEqual(f[7], { st: "activo", id: "fb_a", aviso: "x" });
});

test("lo del servidor manda sobre lo apuntado y respeta lo que está a medias", () => {
  let f: Fallos = { 1: { st: "activo", id: "fb_viejo" }, 2: { st: "enviando", uid: "u" }, 3: { st: "error", texto: "x" } };
  f = reducirFallos(f, { tipo: "servidor", activos: [{ id: "fb_3", seq: 3 }, { id: "fb_9", seq: 9 }] });
  assert.deepEqual(f, { 2: { st: "enviando", uid: "u" }, 3: { st: "activo", id: "fb_3" }, 9: { st: "activo", id: "fb_9" } });
});

test("el motivo es opcional, de una línea y con tope", () => {
  assert.equal(limpiarMotivo("   "), undefined);
  assert.equal(limpiarMotivo(" se\ninventó\tla fecha "), "se inventó la fecha");
  assert.equal(limpiarMotivo("x".repeat(400))?.length, MAX_MOTIVO);
});

test("re-emparejar (otro cliente) borra las marcas de la caja anterior", () => {
  const f: Fallos = { 1: { st: "activo", id: "fb_a" }, 2: { st: "enviando", uid: "u" } };
  assert.deepEqual(reducirFallos(f, { tipo: "reiniciar" }), {});
});

test("se vuelve a pedir lo apuntado al recuperar la conexión o volver a primer plano", () => {
  const v = (conectado: boolean, activa: boolean) => ({ conectado, activa });
  assert.equal(debeRecargarFallos(v(false, true), v(true, true)), true);
  assert.equal(debeRecargarFallos(v(true, false), v(true, true)), true);
  assert.equal(debeRecargarFallos(v(true, true), v(true, true)), false);
  assert.equal(debeRecargarFallos(v(true, true), v(false, true)), false);
  /* de vuelta a primer plano pero aún sin conexión: esperar a que vuelva */
  assert.equal(debeRecargarFallos(v(false, false), v(false, true)), false);
});

test("deshacer con 404: ese reporte ya no existe, se quita la marca", () => {
  let f: Fallos = { 7: { st: "deshaciendo", id: "fb_a" } };
  f = reducirFallos(f, accionTrasDeshacerFallido(7, new Servidor(404, "ese reporte no existe")));
  assert.equal(f[7], undefined);
});

test("deshacer sin red: sigue apuntado, con aviso visible y Deshacer para reintentar", () => {
  let f: Fallos = { 7: { st: "deshaciendo", id: "fb_a" } };
  f = reducirFallos(f, accionTrasDeshacerFallido(7, new SinRed()));
  assert.equal(f[7]?.st, "activo");
  const l = lineaFallo(f[7]);
  assert.equal(l?.tono, "mal");
  assert.equal(l?.deshacer, true);
  assert.ok(l?.texto);
  /* reintentar: vuelve a deshacer y, al lograrlo, el aviso desaparece */
  f = reducirFallos(f, { tipo: "deshacer", seq: 7 });
  assert.deepEqual(f[7], { st: "deshaciendo", id: "fb_a" });
  f = reducirFallos(f, { tipo: "apuntado", seq: 7, id: "fb_a" });
  assert.deepEqual(lineaFallo(f[7]), { texto: "Apuntado como fallo", deshacer: true, tono: "normal" });
});

test("si marcar devuelve un reporte ya deshecho, no queda activo", () => {
  const f: Fallos = { 7: { st: "enviando", uid: "u" } };
  assert.equal(reducirFallos(f, accionTrasMarcar(7, { id: "fb_a", estado: "deshecho" }))[7], undefined);
  assert.deepEqual(reducirFallos(f, accionTrasMarcar(7, { id: "fb_a", estado: "activo" }))[7], { st: "activo", id: "fb_a" });
});
