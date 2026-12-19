import assert from "node:assert/strict";
import { test } from "node:test";

import type { EventoRespuesta } from "../../estado/busqueda";
import { eventoDeMensaje, preguntarBandeja, SinPreguntar, type FetchPost } from "../preguntar";

const cuerpo = (trozos: string[]) => {
  const enc = new TextEncoder();
  let i = 0;
  return {
    getReader: () => ({
      read: async () => (i < trozos.length ? { done: false, value: enc.encode(trozos[i++]) } : { done: true }),
      cancel: async () => {},
    }),
  };
};

test("eventoDeMensaje: delta, fuentes, fin y error; lo demás, nada", () => {
  assert.deepEqual(eventoDeMensaje("delta", '{"texto":"Hola"}'), { tipo: "delta", texto: "Hola" });
  assert.deepEqual(eventoDeMensaje("fuentes", '{"ids":["a",3,"b"]}'), { tipo: "fuentes", ids: ["a", "b"] });
  assert.deepEqual(eventoDeMensaje("fin", ""), { tipo: "fin" });
  assert.deepEqual(eventoDeMensaje("error", "{}"), { tipo: "error", mensaje: "La secre no ha podido responder." });
  assert.equal(eventoDeMensaje("raro", "{}"), null);
  assert.equal(eventoDeMensaje("delta", "{roto"), null);
});

test("preguntarBandeja: manda la pregunta y lee el streaming partido por cualquier sitio", async () => {
  let pedido: Parameters<FetchPost>[1] | null = null;
  let url = "";
  const f: FetchPost = async (u, init) => {
    url = u;
    pedido = init;
    return { ok: true, status: 200, body: cuerpo(['event: delta\ndata: {"texto":"Te fal', 'tan"}\n\nevent: fuentes\ndata: {"ids":["p1"]}\n\n', "event: fin\ndata: {}\n\n"]) };
  };
  const evs: EventoRespuesta[] = [];
  await preguntarBandeja({ url: "http://caja:8787/", token: "t", pregunta: "¿qué?", uid: "u1", fetch: f, alEvento: (e) => evs.push(e) });
  assert.equal(url, "http://caja:8787/api/bandeja/preguntar");
  assert.equal(pedido!.headers.Authorization, "Bearer t");
  assert.deepEqual(JSON.parse(pedido!.body), { pregunta: "¿qué?", uid: "u1" });
  assert.deepEqual(evs, [{ tipo: "delta", texto: "Te faltan" }, { tipo: "fuentes", ids: ["p1"] }, { tipo: "fin" }]);
});

test("preguntarBandeja: 404 es un enlace viejo; cortarse sin «fin» es un error", async () => {
  await assert.rejects(
    preguntarBandeja({ url: "u", token: "t", pregunta: "x", uid: "u", fetch: async () => ({ ok: false, status: 404, body: null }), alEvento: () => {} }),
    SinPreguntar,
  );
  const evs: EventoRespuesta[] = [];
  await preguntarBandeja({
    url: "u",
    token: "t",
    pregunta: "x",
    uid: "u",
    fetch: async () => ({ ok: true, status: 200, body: cuerpo(['event: delta\ndata: {"texto":"a"}\n\n']) }),
    alEvento: (e) => evs.push(e),
  });
  assert.equal(evs.at(-1)!.tipo, "error");
});
