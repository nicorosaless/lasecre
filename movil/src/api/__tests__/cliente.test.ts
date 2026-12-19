import assert from "node:assert/strict";
import { test } from "node:test";

import { crearCliente, emparejar, ErrorEmparejar } from "../cliente";
import { NoAutorizado, Servidor, SinRed } from "../errores";

type Llamada = { url: string; init: { method?: string; headers?: Record<string, string>; body?: string | Blob } };

function respuesta(status: number, cuerpo: unknown) {
  return { ok: status >= 200 && status < 300, status, json: async () => cuerpo, text: async () => JSON.stringify(cuerpo) };
}

function falso(status: number, cuerpo: unknown, llamadas: Llamada[] = []) {
  return Object.assign(
    async (url: string, init: Llamada["init"]) => {
      llamadas.push({ url, init });
      return respuesta(status, cuerpo);
    },
    { llamadas },
  );
}

test("cliente: Bearer, JSON y ruta del mensaje", async () => {
  const f = falso(202, { ok: true, seq: 4, uid: "u1234567", estado: "entregado", duplicado: false });
  const c = crearCliente({ url: "https://caja:8469/", token: "tok", fetch: f });
  const r = await c.enviarMensaje({ uid: "u1234567", texto: "hola" });
  assert.equal(r.seq, 4);
  const l = f.llamadas[0];
  assert.ok(l);
  assert.equal(l.url, "https://caja:8469/api/chat/mensajes");
  assert.equal(l.init.method, "POST");
  assert.equal(l.init.headers?.Authorization, "Bearer tok");
  assert.deepEqual(JSON.parse(String(l.init.body ?? "")), { uid: "u1234567", texto: "hola" });
});

test("cliente: 401 → NoAutorizado revocado y avisa; 403 no revoca", async () => {
  let revocada = 0;
  const c = crearCliente({ url: "https://caja", token: "t", fetch: falso(401, { ok: false }), alRevocar: () => revocada++ });
  await assert.rejects(c.plazos(), (e: unknown) => e instanceof NoAutorizado && e.revocado);
  assert.equal(revocada, 1);
  const c2 = crearCliente({ url: "https://caja", token: "t", fetch: falso(403, { ok: false }), alRevocar: () => revocada++ });
  await assert.rejects(c2.plazos(), (e: unknown) => e instanceof NoAutorizado && !e.revocado);
  assert.equal(revocada, 1);
});

test("cliente: 5xx → Servidor con el error del cuerpo; TypeError → SinRed", async () => {
  const c = crearCliente({ url: "https://caja", token: "t", fetch: falso(409, { ok: false, error: "no hay nada que deshacer" }) });
  await assert.rejects(c.deshacer("s1"), (e: unknown) => e instanceof Servidor && e.estado === 409 && e.message === "no hay nada que deshacer");
  const c2 = crearCliente({
    url: "https://caja",
    token: "t",
    fetch: async () => {
      throw new TypeError("Network request failed");
    },
  });
  await assert.rejects(c2.conexiones(), (e: unknown) => e instanceof SinRed);
});

test("cliente: timeout → SinRed", async () => {
  const c = crearCliente({
    url: "https://caja",
    token: "t",
    timeoutMs: 10,
    fetch: (_u: string, init: { signal?: AbortSignal }) =>
      new Promise((_r, rechazar) => init.signal?.addEventListener("abort", () => rechazar(new Error("AbortError")))),
  });
  await assert.rejects(c.instancia(), (e: unknown) => e instanceof SinRed && e.motivo === "tiempo");
});

test("cliente: aprobar, deshacer, secreto y historial usan sus rutas", async () => {
  const f = falso(200, { ok: true });
  const c = crearCliente({ url: "https://caja", token: "t", fetch: f });
  await c.decidir("s1", "aprobar");
  await c.deshacer("s1");
  await c.enviarSecreto("a/b", { valores: { codigo: "123456" } });
  await c.historial({ antes: 40, limite: 20 });
  await c.eventosUnaVez(3);
  assert.deepEqual(
    f.llamadas.map((l) => `${l.init.method ?? "GET"} ${l.url}`),
    [
      "POST https://caja/api/aprobaciones/s1",
      "POST https://caja/api/aprobaciones/s1/deshacer",
      "POST https://caja/api/secretos/a%2Fb",
      "GET https://caja/api/chat/historial?antes=40&limite=20",
      "GET https://caja/api/chat/eventos?desde=3&once=1",
    ],
  );
  assert.deepEqual(JSON.parse(String(f.llamadas[0]?.init.body ?? "")), { decision: "aprobar" });
});

test("emparejar: sin token, manda código y nombre; errores con motivo", async () => {
  const ok = falso(200, { ok: true, token: "T", dispositivo: { id: "d_1", nombre: "iPhone" }, instancia: { nombre: "Naru", dueno: "Marta", url: "https://caja" } });
  const r = await emparejar({ url: "https://caja/", codigo: "ABCD-EFGH", nombre: "iPhone", fetch: ok });
  assert.equal(r.token, "T");
  const l = ok.llamadas[0];
  assert.ok(l);
  assert.equal(l.url, "https://caja/api/emparejar");
  assert.equal(l.init.headers?.Authorization, undefined);
  assert.deepEqual(JSON.parse(String(l.init.body ?? "")), { codigo: "ABCD-EFGH", nombre: "iPhone", plataforma: "ios" });
  const motivos: string[] = [];
  for (const s of [400, 401, 403, 410, 429, 500]) {
    try {
      await emparejar({ url: "https://caja", codigo: "x", nombre: "n", fetch: falso(s, { ok: false }) });
    } catch (e) {
      assert.ok(e instanceof ErrorEmparejar);
      motivos.push(e.motivo);
    }
  }
  assert.deepEqual(motivos, ["invalido", "codigo", "no_dueno", "caducado", "demasiados", "servidor"]);
});

test("cliente: transcribir manda el audio tal cual con su tipo", async () => {
  const f = falso(200, { ok: true, texto: "hola", ms: 900, modelo: "cohere-transcribe-2.0-nano", via: "cpu" });
  const c = crearCliente({ url: "https://caja", token: "tok", fetch: f });
  const audio = new Blob([new Uint8Array([1, 2, 3])]);
  const r = await c.transcribir(audio);
  assert.equal(r.texto, "hola");
  const l = f.llamadas[0];
  assert.equal(l?.url, "https://caja/api/transcribir");
  assert.equal(l?.init.headers?.["Content-Type"], "audio/m4a");
  assert.equal(l?.init.headers?.Authorization, "Bearer tok");
  assert.equal(l?.init.body, audio);
});

test("cliente: transcribir sin voz es un Servidor 422", async () => {
  const c = crearCliente({ url: "https://caja", token: "tok", fetch: falso(422, { ok: false, error: "No se oye voz" }) });
  await assert.rejects(c.transcribir(new Blob([])), (e: unknown) => e instanceof Servidor && e.estado === 422);
});

test("cliente: subirAdjunto lleva el nombre en la consulta y el tipo del fichero", async () => {
  const f = falso(201, { ok: true, id: "a1b2c3d4e5f6a7b8", nombre: "Práctica 3.pdf", tipo: "application/pdf", bytes: 3 });
  const c = crearCliente({ url: "https://caja", token: "tok", fetch: f });
  const r = await c.subirAdjunto("Práctica 3.pdf", new Blob([new Uint8Array([1, 2, 3])]), "application/pdf");
  assert.equal(r.id, "a1b2c3d4e5f6a7b8");
  const l = f.llamadas[0];
  assert.equal(l?.url, "https://caja/api/chat/adjuntos?nombre=Pr%C3%A1ctica%203.pdf");
  assert.equal(l?.init.headers?.["Content-Type"], "application/pdf");
  await c.subirAdjunto("x", new Blob([]), "");
  assert.equal(f.llamadas[1]?.init.headers?.["Content-Type"], "application/octet-stream");
});

test("cliente: una ruta que la caja aún no tiene (404 sin texto) se dice en palabras", async () => {
  const c = crearCliente({ url: "https://caja", token: "t", fetch: falso(404, null) });
  await assert.rejects(c.deshacer("s1"), (e: unknown) => e instanceof Servidor && e.estado === 404 && e.message === "Tu ordenador tiene una versión de la secre sin esto; actualízala");
  const c2 = crearCliente({ url: "https://caja", token: "t", fetch: falso(500, null) });
  await assert.rejects(c2.deshacer("s1"), (e: unknown) => e instanceof Servidor && e.message === "Tu ordenador ha fallado al responder");
});

test("cliente: los plazos ocultos se piden aparte y borrar devuelve lo borrado", async () => {
  const f = falso(200, { ok: true, plazos: [], borrado: { id: "manual:m_0a0b0c0d" } });
  const c = crearCliente({ url: "https://caja:8469", token: "tok", fetch: f });
  await c.plazosOcultos();
  const r = await c.borrarPlazo("manual:m_0a0b0c0d");
  assert.equal(f.llamadas[0]?.url, "https://caja:8469/api/plazos?ocultos=1");
  assert.equal(r.borrado?.id, "manual:m_0a0b0c0d");
});

test("avisos del iPhone: actualizaciones parciales, prueba y baja", async () => {
  const f = falso(200, { ok: true });
  const c = crearCliente({ url: "https://caja/", token: "tok", fetch: f });
  await c.ajustes();
  await c.guardarAjustes({ niveles: { correo: "silencioso" } });
  await c.probarAviso("correo");
  await c.desactivarAvisos();
  assert.deepEqual(f.llamadas.map(l => l.url), ["ajustes", "ajustes", "prueba", "dispositivo"].map(r => "https://caja/api/" + r));
  assert.deepEqual(JSON.parse(String(f.llamadas[1]?.init.body)), { niveles: { correo: "silencioso" } });
  assert.deepEqual(JSON.parse(String(f.llamadas[3]?.init.body)), { app: "com.nicorosales.naru", desactivar: true });
});

test("una confirmación se vincula a su solicitud y consultar el resultado no repite la acción", async () => {
  const f = falso(200, { ok: true, estado: "pendiente" });
  const c = crearCliente({ url: "https://caja", token: "prueba", fetch: f });
  await c.decidir("s2", "aprobar", "s2");
  await c.estadoAprobacion("s2");
  assert.deepEqual(JSON.parse(String(f.llamadas[0]?.init.body)), { decision: "aprobar", confirmacion: "s2" });
  assert.equal(f.llamadas[1]?.init.method, "GET");
  assert.equal(f.llamadas[1]?.url, "https://caja/api/aprobaciones/s2");
  assert.equal(f.llamadas[1]?.init.body, undefined);
});

test("el control viaja en el cuerpo y cada gesto se envía una sola vez", async () => {
  const f = falso(200, { ok: true, permiso: "efimero" });
  const c = crearCliente({ url: "https://caja", token: "t", fetch: f });
  const { permiso } = await c.tomarControl("nav-a");
  await c.gestoWeb("nav-a", permiso, 1, { tipo: "toque", x: 0.3, y: 0.4 });
  await c.devolverControl("nav-a", permiso);
  assert.deepEqual(f.llamadas.map(l => l.url), ["control", "entrada", "control"].map(x => "https://caja/api/tareas/nav-a/" + x));
  assert.deepEqual(f.llamadas.map(l => JSON.parse(String(l.init.body))), [
    { accion: "tomar", identificado: true, modo: "movil" }, { permiso, seq: 1, tipo: "toque", x: 0.3, y: 0.4 }, { accion: "devolver", permiso },
  ]);
});

test("una confirmación web no reintenta el envío ante una respuesta perdida", async () => {
  const f = falso(503, {});
  const c = crearCliente({ url: "https://caja", token: "t", fetch: f });
  await assert.rejects(c.gestoWeb("nav-a", "permiso", 2, { tipo: "aplicar", edicion: "uso-unico", valor: "Ciudad", confirmado: true }));
  assert.equal(f.llamadas.length, 1);
  assert.equal(f.llamadas[0]?.url, "https://caja/api/tareas/nav-a/entrada");
  assert.equal(JSON.parse(String(f.llamadas[0]?.init.body)).edicion, "uso-unico");
});

test("el archivo de una web solo viaja en el cuerpo binario del gesto", async () => {
  const f = falso(200, {});
  const c = crearCliente({ url: "https://caja", token: "t", fetch: f });
  await c.gestoWeb("nav-a", "permiso", 2, { tipo: "archivo", edicion: "solo-una", nombre: "práctica.txt",
    datos: new Blob(["contenido"], { type: "text/plain" }), confirmado: true });
  assert.equal(f.llamadas.length, 1);
  const l = f.llamadas[0]!;
  assert.equal(l.url, "https://caja/api/tareas/nav-a/entrada");
  assert.ok(l.init.body instanceof Blob);
  const [meta, texto] = (await l.init.body.text()).split("\n");
  assert.equal(JSON.parse(meta!).nombre, "práctica.txt");
  assert.equal(texto, "contenido");
});
