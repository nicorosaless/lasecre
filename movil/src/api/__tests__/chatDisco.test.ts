import assert from "node:assert/strict";
import { test } from "node:test";

import { estadoInicial, reducir, vista, type AccionChat, type EstadoChat } from "../chat";
import { deserializar, MAX_GUARDADOS, reconciliar, serializar, VERSION_CHAT_DISCO } from "../chatDisco";
import type { Registro } from "../tipos";

const URL = "https://caja.tail.ts.net";

function reg(seq: number, tipo: Registro["tipo"], extra: Partial<Registro> = {}): Registro {
  return { seq, uid: null, tipo, autor: tipo === "entrada" ? "marta" : "secre", texto: "", payload: {}, creado: "2026-12-10T10:00:00+00:00", ...extra };
}
const correr = (acciones: AccionChat[], desde: EstadoChat = estadoInicial()) => acciones.reduce(reducir, desde);

function conversacion(n: number): EstadoChat {
  const eventos: Registro[] = [];
  for (let s = 1; s <= n; s++) eventos.push(s % 2 ? reg(s, "entrada", { uid: `u${s}`, texto: `yo ${s}` }) : reg(s, "final", { texto: `naru ${s}`, payload: { texto: `naru ${s}`, turno: `t${s}` } }));
  return correr([{ tipo: "historial", eventos, ultimoSeq: n }]);
}

test("disco: ida y vuelta pinta lo mismo, con su cursor", () => {
  const e = conversacion(6);
  const g = deserializar(serializar(e, URL), URL);
  assert.ok(g);
  assert.equal(g.ultimoSeq, 6);
  assert.equal(g.primerSeq, 1);
  assert.deepEqual(
    vista(g).items.map((i) => [i.clave, i.seq]),
    vista(e).items.map((i) => [i.clave, i.seq]),
  );
  // lo ya visto no se repite si el historial o el SSE lo vuelven a mandar
  const otra = correr([{ tipo: "historial", eventos: [reg(5, "entrada", { uid: "u5", texto: "yo 5" })], ultimoSeq: 6 }], g);
  assert.equal(vista(otra).items.length, 6);
});

test("disco: solo los últimos 50, y el cursor de arriba para «cargar anteriores»", () => {
  const e = conversacion(80);
  const g = deserializar(serializar(e, URL), URL);
  assert.ok(g);
  assert.equal(vista(g).items.length, MAX_GUARDADOS);
  assert.equal(g.primerSeq, 31);
  assert.equal(g.ultimoSeq, 80);
});

test("disco: nunca el token de una cajita de secreto (ni los huérfanos), aunque la tarjeta sí", () => {
  const e = correr([
    { tipo: "historial", eventos: [reg(1, "tarjeta", { payload: { clase: "necesito", solicitud_id: "s9", texto: "Código de 2FA", cajita_id: "c1" } })], ultimoSeq: 1 },
    { tipo: "sse", evento: { tipo: "secreto", datos: { cajita_id: "c1", token: "TOKEN-SECRETO", etiqueta: "Código" } } },
    { tipo: "sse", evento: { tipo: "secreto", datos: { cajita_id: "c9", token: "HUERFANO-SECRETO" } } },
  ]);
  const s = e.items["sec:c1"];
  assert.ok(s && s.clase === "secreto" && s.token === "TOKEN-SECRETO");
  const texto = serializar(e, URL);
  assert.ok(!texto.includes("TOKEN-SECRETO"));
  assert.ok(!texto.includes("HUERFANO-SECRETO"));
  const g = deserializar(texto, URL);
  const r = g?.items["sec:c1"];
  assert.ok(r && r.clase === "secreto" && r.token === null);
  assert.deepEqual(g?.huerfanos, {});
});

test("disco: ni lo que aún se escribe ni lo mío sin enviar (eso vuelve de la cola)", () => {
  const e = correr([
    { tipo: "historial", eventos: [reg(1, "entrada", { uid: "u1", texto: "hola" })], ultimoSeq: 1 },
    { tipo: "sse", evento: { tipo: "delta", datos: { turno: "t", n: 1, segmento: "t:1", texto: "Escri", completo: "Escri" } } },
    { tipo: "local", uid: "u-cola", texto: "pendiente", ahora: 1 },
  ]);
  const g = deserializar(serializar(e, URL), URL);
  assert.ok(g);
  assert.deepEqual(Object.keys(g.items), ["uid:u1"]);
  assert.equal(g.turno, null);
});

test("disco: versión distinta, otra caja o basura → nada (y no revienta)", () => {
  const bueno = serializar(conversacion(2), URL);
  assert.equal(deserializar(bueno.replace(`"v":${VERSION_CHAT_DISCO}`, `"v":${VERSION_CHAT_DISCO + 1}`), URL), null);
  assert.equal(deserializar(bueno, "https://otra.tail.ts.net"), null);
  assert.equal(deserializar("{no es json", URL), null);
  assert.equal(deserializar(null, URL), null);
  assert.equal(deserializar(JSON.stringify({ v: VERSION_CHAT_DISCO, url: URL, ultimoSeq: "x", items: [] }), URL), null);
  assert.equal(deserializar(JSON.stringify({ v: VERSION_CHAT_DISCO, url: URL, ultimoSeq: 3, items: [{ clave: 1 }] }), URL), null);
});

test("restaurar: lo local que ya había (la cola) se queda encima de lo guardado", () => {
  const g = deserializar(serializar(conversacion(2), URL), URL);
  assert.ok(g);
  const e = correr([{ tipo: "local", uid: "u-cola", texto: "pendiente", ahora: 1 }, { tipo: "restaurar", estado: g }]);
  assert.deepEqual(
    vista(e).items.map((i) => i.clave),
    [...vista(g).items.map((i) => i.clave), "uid:u-cola"],
  );
  assert.equal(e.ultimoSeq, 2);
});

test("restaurar: si ya llegó algo del diario, lo guardado no pisa nada", () => {
  const vivo = conversacion(3);
  const g = deserializar(serializar(conversacion(2), URL), URL);
  assert.ok(g);
  assert.equal(reducir(vivo, { tipo: "restaurar", estado: g }), vivo);
});

test("reconciliar: el historial se funde salvo que la caja haya empezado de cero", () => {
  assert.equal(reconciliar(40, 45), "fusionar");
  assert.equal(reconciliar(40, 40), "fusionar");
  assert.equal(reconciliar(40, 12), "descartar");
});

test("disco: los adjuntos se guardan, pero nunca una imagen pegada en base64", () => {
  const e = correr([
    { tipo: "local", uid: "u1", texto: "", ahora: 0, adjuntos: [
      { id: "A", nombre: "f.jpg", tipo: "image/jpeg", bytes: 3, uri: "file:///f.jpg" },
      { id: "B", nombre: "Imagen pegada.jpg", tipo: "image/jpeg", bytes: 3, uri: "data:image/jpeg;base64,AAAA" },
    ] },
    { tipo: "enviado", uid: "u1", seq: 1 },
  ]);
  const texto = serializar(e, URL);
  assert.ok(!texto.includes("base64"));
  const m = vista(deserializar(texto, URL)!).items[0];
  assert.ok(m?.clase === "mensaje");
  assert.deepEqual(m.adjuntos?.map((a) => [a.id, a.uri]), [["A", "file:///f.jpg"], ["B", undefined]]);
});

test("reconciliar: si entre lo guardado y el historial falta un trozo, se descarta lo guardado (no hay huecos para siempre)", () => {
  // guardado hasta 100; el historial trae 151..200: faltarían 101..150
  assert.equal(reconciliar(100, 200, 151), "descartar");
  // trae justo lo siguiente o se solapa: se funde
  assert.equal(reconciliar(100, 200, 101), "fusionar");
  assert.equal(reconciliar(100, 200, 90), "fusionar");
  // nada nuevo
  assert.equal(reconciliar(100, 100, null), "fusionar");
});
