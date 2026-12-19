import assert from "node:assert/strict";
import { test } from "node:test";

import { cambiarActualizacion, EsperaUnPoco, instalarActualizacion, NoHaIdo, NoLoTiene, reconectar, verActualizacion, type FetchJson } from "../ordenador";

type Llamada = { url: string; metodo: string; cuerpo: unknown; auth: string | undefined };
function falso(status: number, cuerpo: unknown, llamadas: Llamada[] = []): FetchJson {
  return async (url, init) => {
    llamadas.push({ url, metodo: init.method, cuerpo: init.body ? JSON.parse(init.body) : undefined, auth: init.headers.Authorization });
    return { ok: status < 400, status, json: async () => cuerpo };
  };
}
const C = { url: "https://mi-ordenador.ts.net/", token: "t" };

test("reconectar: manda el uid; 429 dice cuánto esperar; 404 es que no lo tiene", async () => {
  const ll: Llamada[] = [];
  const r = await reconectar({ ...C, uid: "u1", fetch: falso(200, { ok: true, hecho: ["secre", "conexiones"], servicios: { secre: { estado: "bien" } } }, ll) });
  assert.deepEqual(r.hecho, ["secre", "conexiones"]);
  assert.equal(r.servicios!.secre!.estado, "bien");
  assert.deepEqual(ll[0], { url: "https://mi-ordenador.ts.net/api/reconectar", metodo: "POST", cuerpo: { uid: "u1" }, auth: "Bearer t" });
  await assert.rejects(reconectar({ ...C, uid: "u2", fetch: falso(429, { ok: false, error: "Acabo de intentarlo; espera un poco.", reintentar_en: 25 }) }), (e: unknown) => e instanceof EsperaUnPoco && e.segundos === 25);
  await assert.rejects(reconectar({ ...C, uid: "u3", fetch: falso(404, {}) }), (e: unknown) => e instanceof NoLoTiene);
});

test("actualización: ver, instalar (409 si ya hay una) y cambiar de canal", async () => {
  const cuerpo = { ok: true, actual: { version: "0.9.2", canal: "estable" }, canal: "estable", automatico: true, fuente: true, fase: null, disponible: null };
  assert.equal((await verActualizacion({ ...C, fetch: falso(200, cuerpo) })).version, "0.9.2");
  await assert.rejects(verActualizacion({ ...C, fetch: falso(404, {}) }), (e: unknown) => e instanceof NoLoTiene);
  await assert.rejects(instalarActualizacion({ ...C, uid: "x", fetch: falso(409, { error: "ya hay una actualización en marcha" }) }), (e: unknown) => e instanceof NoHaIdo);
  const ll: Llamada[] = [];
  const c = await cambiarActualizacion({ ...C, canal: "nightly", fetch: falso(200, { ...cuerpo, canal: "nightly" }, ll) });
  assert.equal(c.canal, "nightly");
  assert.deepEqual(ll[0]!.cuerpo, { canal: "nightly" });
  assert.equal(ll[0]!.metodo, "PUT");
});
