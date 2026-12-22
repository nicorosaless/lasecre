import assert from "node:assert/strict";
import { test } from "node:test";

import { normalizarCodigo, estadoInicial, reducir, vista, type AccionChat, type EstadoChat } from "../chat";
import type { Registro } from "../tipos";

function reg(seq: number, tipo: Registro["tipo"], extra: Partial<Registro> = {}): Registro {
  return { seq, uid: null, tipo, autor: tipo === "entrada" ? "marta" : "secre", texto: "", payload: {}, creado: "2026-12-10T10:00:00+00:00", ...extra };
}

function correr(acciones: AccionChat[], desde: EstadoChat = estadoInicial()): EstadoChat {
  return acciones.reduce(reducir, desde);
}

test("historial: mensajes yo/naru en orden de seq y cursor", () => {
  const e = correr([
    {
      tipo: "historial",
      eventos: [reg(2, "final", { texto: "Hola", payload: { texto: "Hola", turno: "t1" } }), reg(1, "entrada", { uid: "u1", texto: "Buenas" })],
      ultimoSeq: 2,
    },
  ]);
  const v = vista(e);
  assert.deepEqual(v.items.map((i) => (i.clase === "mensaje" ? `${i.quien}:${i.texto}` : i.clase)), ["yo:Buenas", "naru:Hola"]);
  assert.equal(e.ultimoSeq, 2);
});

test("delta crece el texto, estado pone la etiqueta y final lo fija", () => {
  const e1 = correr([
    { tipo: "sse", evento: { tipo: "estado", datos: { turno: "t", herramienta: "gmail", paso: "Mirando el correo" } } },
    { tipo: "sse", evento: { tipo: "delta", datos: { turno: "t", texto: "Lo " } } },
    { tipo: "sse", evento: { tipo: "delta", datos: { turno: "t", texto: "miro" } } },
  ]);
  let v = vista(e1);
  assert.equal(v.escribiendo, true);
  assert.equal(v.estado, null); // llegó texto: la herramienta ya acabó («Escribiendo» en la píldora)
  const m = v.items.at(-1);
  assert.ok(m && m.clase === "mensaje");
  assert.equal(m.texto, "Lo miro");
  assert.equal(m.provisional, true);

  const e2 = reducir(e1, { tipo: "sse", evento: { tipo: "final", datos: reg(9, "final", { uid: "final-t-1", texto: "Lo miro y te digo.", payload: { texto: "Lo miro y te digo.", turno: "t" } }) } });
  v = vista(e2);
  assert.equal(v.escribiendo, false);
  assert.equal(v.estado, null);
  assert.equal(v.items.length, 1);
  const f = v.items[0];
  assert.ok(f && f.clase === "mensaje");
  assert.equal(f.texto, "Lo miro y te digo.");
  assert.equal(f.provisional, false);
});

test("snapshot sustituye el texto parcial del turno (reconexión a media respuesta)", () => {
  const e = correr([
    { tipo: "sse", evento: { tipo: "delta", datos: { turno: "t", texto: "Lo" } } },
    { tipo: "sse", evento: { tipo: "snapshot", datos: { turno: "t", texto: "Lo miro ahora" } } },
  ]);
  const m = vista(e).items.at(-1);
  assert.ok(m && m.clase === "mensaje");
  assert.equal(m.texto, "Lo miro ahora");
});

test("deduplica por seq (reconexión repite) y por uid (eco del propio)", () => {
  const fin = reg(5, "final", { uid: "final-t-1", texto: "Hola", payload: { texto: "Hola", turno: "t" } });
  const e = correr([
    { tipo: "local", uid: "abc12345", texto: "Buenas", ahora: 1 },
    { tipo: "enviado", uid: "abc12345", seq: 4 },
    { tipo: "sse", evento: { tipo: "entrada", datos: reg(4, "entrada", { uid: "abc12345", texto: "Buenas" }) } },
    { tipo: "sse", evento: { tipo: "final", datos: fin } },
    { tipo: "sse", evento: { tipo: "final", datos: fin } },
    { tipo: "historial", eventos: [fin], ultimoSeq: 5 },
  ]);
  const v = vista(e);
  assert.deepEqual(v.items.map((i) => (i.clase === "mensaje" ? `${i.quien}:${i.texto}:${i.envio}` : i.clase)), ["yo:Buenas:hecho", "naru:Hola:hecho"]);
});

test("mensajes propios en cola: enviando y luego error, siempre al final", () => {
  const e = correr([
    { tipo: "historial", eventos: [reg(1, "final", { texto: "x", payload: { texto: "x" } })], ultimoSeq: 1 },
    { tipo: "local", uid: "uid00001", texto: "uno", ahora: 1 },
    { tipo: "fallo_envio", uid: "uid00001", descartado: false },
  ]);
  const ultimo = vista(e).items.at(-1);
  assert.ok(ultimo && ultimo.clase === "mensaje");
  assert.equal(ultimo.envio, "en_cola");
  assert.equal(vista(e).esperando, false);
});

test("tarjeta de aprobación: el reloj no da por hecha una acción sin respuesta del servidor", () => {
  const tarjeta = reg(7, "tarjeta", {
    uid: "tarjeta-s1",
    payload: { clase: "aprobacion", solicitud_id: "s1", texto: "Enviar el correo", irreversible: true, acciones: ["aprobar", "rechazar"], turno: "t" },
  });
  const e1 = correr([{ tipo: "sse", evento: { tipo: "tarjeta", datos: tarjeta } }]);
  let a = vista(e1).items[0];
  assert.ok(a && a.clase === "aprobacion");
  assert.equal(a.st, "pend");
  assert.equal(a.irreversible, true);

  const e2 = reducir(e1, { tipo: "aprobacion", id: "s1", respuesta: { ok: true, id: "s1", estado: "pendiente_deshacer", decision: "aprobar", segundos: 10 }, ahora: 1000 });
  a = vista(e2).items[0];
  assert.ok(a && a.clase === "aprobacion");
  assert.equal(a.st, "cuenta");
  assert.equal(a.hasta, 11000);
  assert.deepEqual(vista(e2).barras, ["s1"]);

  const e3 = reducir(e2, { tipo: "reloj", ahora: 11000 });
  a = vista(e3).items[0];
  assert.ok(a && a.clase === "aprobacion");
  assert.equal(a.st, "pend");
  assert.equal(a.hasta, undefined);
  const e4 = reducir(e3, { tipo: "aprobacion", id: "s1", respuesta: { ok: true, id: "s1", estado: "ejecutada", decision: "aprobar" }, ahora: 11500 });
  const final = vista(e4).items[0];
  assert.ok(final?.clase === "aprobacion" && final.st === "hecha");
});

test("aprobación: deshacer vuelve a pend; rechazar → rechazada; ejecutada → hecha", () => {
  const t = reg(7, "tarjeta", { payload: { clase: "aprobacion", solicitud_id: "s1", texto: "x", irreversible: true, acciones: [] } });
  const base = correr([
    { tipo: "sse", evento: { tipo: "tarjeta", datos: t } },
    { tipo: "aprobacion", id: "s1", respuesta: { ok: true, id: "s1", estado: "pendiente_deshacer", decision: "aprobar", segundos: 10 }, ahora: 0 },
  ]);
  const des = reducir(base, { tipo: "aprobacion", id: "s1", respuesta: { ok: true, id: "s1", estado: "cancelada" }, ahora: 500 });
  const a = vista(des).items[0];
  assert.ok(a && a.clase === "aprobacion" && a.st === "pend");
  const rech = reducir(des, { tipo: "aprobacion", id: "s1", respuesta: { ok: true, id: "s1", estado: "ejecutada", decision: "rechazar" }, ahora: 600 });
  const r = vista(rech).items[0];
  assert.ok(r && r.clase === "aprobacion" && r.st === "rechazada");
  const tarde = reducir(base, { tipo: "aprobacion", id: "s1", respuesta: { ok: true, id: "s1", estado: "ya_ejecutada" }, ahora: 700 });
  const h = vista(tarde).items[0];
  assert.ok(h && h.clase === "aprobacion" && h.st === "hecha");
});

test("secreto: la tarjeta pide, el token llega por el bus y secreto_estado la cierra", () => {
  const t = reg(3, "tarjeta", { payload: { clase: "necesito", solicitud_id: "s9", texto: "Código de 2FA", cajita_id: "c1" } });
  const e1 = correr([
    { tipo: "sse", evento: { tipo: "tarjeta", datos: t } },
    { tipo: "sse", evento: { tipo: "secreto", datos: { cajita_id: "c1", token: "TOK", etiqueta: "Código" } } },
  ]);
  let s = vista(e1).items[0];
  assert.ok(s && s.clase === "secreto");
  assert.equal(s.st, "pide");
  assert.equal(s.token, "TOK");
  assert.equal(s.etiqueta, "Código");

  const e2 = reducir(e1, { tipo: "sse", evento: { tipo: "secreto_estado", datos: reg(4, "secreto_estado", { payload: { cajita_id: "c1", estado: "entregada" } }) } });
  s = vista(e2).items[0];
  assert.ok(s && s.clase === "secreto");
  assert.equal(s.st, "guardado");
  assert.equal(s.token, null);
  // ni el token ni ningún valor quedan en el estado una vez cerrada
  assert.ok(!JSON.stringify(e2).includes("TOK"));

  const e3 = reducir(e1, { tipo: "secreto", cajitaId: "c1", respuesta: { ok: true, cajita_id: "c1", estado: "cancelada" } });
  const c = vista(e3).items[0];
  assert.ok(c && c.clase === "secreto" && c.st === "cancelado");
});

test("secreto que llega antes que su tarjeta no se pierde", () => {
  const e = correr([
    { tipo: "sse", evento: { tipo: "secreto", datos: { cajita_id: "c2", token: "T2" } } },
    { tipo: "sse", evento: { tipo: "tarjeta", datos: reg(3, "tarjeta", { payload: { clase: "necesito", solicitud_id: "s", texto: "x", cajita_id: "c2" } }) } },
  ]);
  const s = vista(e).items[0];
  assert.ok(s && s.clase === "secreto" && s.token === "T2");
});

test("tarjeta siguiente: opciones; esperando tras mi mensaje hasta el final", () => {
  const e = correr([
    { tipo: "sse", evento: { tipo: "entrada", datos: reg(1, "entrada", { uid: "u", texto: "hola" }) } },
  ]);
  assert.equal(vista(e).esperando, true);
  const e2 = correr(
    [
      { tipo: "sse", evento: { tipo: "final", datos: reg(2, "final", { texto: "¿Qué hago?", payload: { texto: "¿Qué hago?", turno: "t" } }) } },
      { tipo: "sse", evento: { tipo: "tarjeta", datos: reg(3, "tarjeta", { payload: { clase: "siguiente", opciones: ["Sí", "No"], turno: "t" } }) } },
    ],
    e,
  );
  assert.equal(vista(e2).esperando, false);
  const o = vista(e2).items.at(-1);
  assert.ok(o && o.clase === "opciones");
  assert.deepEqual(o.opciones, ["Sí", "No"]);
});

test("historial antiguo (paginar hacia atrás) se intercala por seq", () => {
  const e = correr([
    { tipo: "historial", eventos: [reg(10, "final", { texto: "b", payload: { texto: "b" } })], ultimoSeq: 10 },
    { tipo: "historial", eventos: [reg(3, "final", { texto: "a", payload: { texto: "a" } })], ultimoSeq: 10 },
  ]);
  assert.deepEqual(vista(e).items.map((i) => (i.clase === "mensaje" ? i.texto : "")), ["a", "b"]);
  assert.equal(e.primerSeq, 3);
});

test("al (re)conectar se tira el parcial: el snapshot que manda el enlace repone el que siga vivo", () => {
  const e = correr([
    { tipo: "sse", evento: { tipo: "estado", datos: { turno: "t", herramienta: "x", paso: "Mirando" } } },
    { tipo: "sse", evento: { tipo: "delta", datos: { turno: "t", texto: "a medias" } } },
    { tipo: "conectado" },
  ]);
  assert.equal(vista(e).escribiendo, false);
  assert.equal(vista(e).estado, null);
  assert.equal(vista(e).items.length, 0);
  const e2 = reducir(e, { tipo: "sse", evento: { tipo: "snapshot", datos: { turno: "u", texto: "sigue" } } });
  const m = vista(e2).items[0];
  assert.ok(m && m.clase === "mensaje" && m.provisional && m.texto === "sigue");
});


test("secreto: el valor va con el nombre del primer campo que da el backend (o «valor»)", () => {
  const t = reg(3, "tarjeta", { payload: { clase: "necesito", solicitud_id: "s9", texto: "Clave", cajita_id: "c1" } });
  const conCampos = correr([
    { tipo: "sse", evento: { tipo: "tarjeta", datos: t } },
    { tipo: "sse", evento: { tipo: "secreto", datos: { cajita_id: "c1", token: "TOK", etiqueta: "Clave", campos: [{ nombre: "c_pass", etiqueta: "Contraseña", secreto: true }] } } },
  ]);
  const a = vista(conCampos).items[0];
  assert.ok(a && a.clase === "secreto");
  assert.equal(a.campo, "c_pass");
  // el token antes que la tarjeta (huérfano) también conserva el campo
  const alReves = correr([
    { tipo: "sse", evento: { tipo: "secreto", datos: { cajita_id: "c1", token: "TOK", campos: [{ nombre: "pin", etiqueta: "PIN", secreto: true }] } } },
    { tipo: "sse", evento: { tipo: "tarjeta", datos: t } },
  ]);
  const b = vista(alReves).items[0];
  assert.ok(b && b.clase === "secreto");
  assert.equal(b.campo, "pin");
  const sinCampos = correr([
    { tipo: "sse", evento: { tipo: "tarjeta", datos: t } },
    { tipo: "sse", evento: { tipo: "secreto", datos: { cajita_id: "c1", token: "TOK" } } },
  ]);
  const c = vista(sinCampos).items[0];
  assert.ok(c && c.clase === "secreto");
  assert.equal(c.campo, "valor");
});

test("un delta solo cambia el mensaje provisional: el resto de items conserva su identidad (para no repintar)", () => {
  const e1 = correr([
    {
      tipo: "historial",
      eventos: [
        reg(1, "entrada", { uid: "u1", texto: "Buenas" }),
        reg(2, "tarjeta", {
          uid: "tarjeta-s1",
          payload: { clase: "aprobacion", solicitud_id: "s1", texto: "Enviar el correo", irreversible: true, acciones: ["aprobar", "rechazar"], turno: "t0" },
        }),
      ],
      ultimoSeq: 2,
    },
    { tipo: "sse", evento: { tipo: "delta", datos: { turno: "t", texto: "Lo " } } },
  ]);
  const e2 = reducir(e1, { tipo: "sse", evento: { tipo: "delta", datos: { turno: "t", texto: "miro" } } });
  const antes = vista(e1).items;
  const despues = vista(e2).items;
  assert.equal(despues.length, antes.length);
  for (let i = 0; i < antes.length - 1; i++) assert.equal(despues[i], antes[i]);
  assert.notEqual(despues.at(-1), antes.at(-1));
});

test("el reloj sin nada que caducar devuelve el mismo estado (no repinta)", () => {
  const e = correr([{ tipo: "historial", eventos: [reg(1, "entrada", { uid: "u1", texto: "Buenas" })], ultimoSeq: 1 }]);
  assert.equal(reducir(e, { tipo: "reloj", ahora: 5_000 }), e);
});

/* ---------- segmentos: texto entero, una sola clave y nada tras el cierre ---------- */

const dSeg = (texto: string, completo: string, n = 1) => ({ tipo: "sse" as const, evento: { tipo: "delta" as const, datos: { turno: "t", n, segmento: `t:${n}`, texto, completo } } });
const fSeg = (seq: number, texto: string, n = 1) => ({
  tipo: "sse" as const,
  evento: { tipo: "final" as const, datos: reg(seq, "final", { uid: `final-t-${n}`, texto, payload: { texto, turno: "t", n } }) },
});

test("delta con `completo` sustituye el texto (Hermes reescribe el borrador) y no suma `texto`", () => {
  const e = correr([dSeg("Mañana", "Mañana"), dSeg(" tienes", "Mañana tienes"), dSeg("", "Mañana, tienes")]);
  const m = vista(e).items.at(-1);
  assert.ok(m && m.clase === "mensaje");
  assert.equal(m.texto, "Mañana, tienes");
});

test("delta repetido (snapshot + cola al reconectar) no duplica con texto entero", () => {
  const e = correr([dSeg("Hola", "Hola"), { tipo: "sse", evento: { tipo: "snapshot", datos: { turno: "t", n: 1, segmento: "t:1", texto: "Hola, Marta" } } }, dSeg(", Marta", "Hola, Marta")]);
  const m = vista(e).items.at(-1);
  assert.ok(m && m.clase === "mensaje");
  assert.equal(m.texto, "Hola, Marta");
});

test("un segmento lleva la misma clave desde el primer delta hasta el final, con su seq y su creado", () => {
  const e1 = reducir(estadoInicial(), { ...dSeg("Lo", "Lo"), ahora: Date.parse("2026-12-10T09:59:58Z") });
  const [p] = vista(e1).items;
  assert.ok(p && p.clase === "mensaje" && p.provisional);
  assert.equal(p.creado, "2026-12-10T09:59:58.000Z");
  const e2 = correr([dSeg(" miro", "Lo miro"), fSeg(7, "Lo miro.")], e1);
  const [f] = vista(e2).items;
  assert.ok(f && f.clase === "mensaje");
  assert.equal(f.clave, p.clave);
  assert.equal(f.clave, "msg:t:1");
  assert.equal(f.seq, 7);
  assert.equal(f.provisional, false);
  assert.equal(f.texto, "Lo miro.");
});

test("tras el final, un delta o snapshot tardío del mismo segmento no reabre la burbuja", () => {
  const e = correr([dSeg("Lo", "Lo"), fSeg(7, "Lo miro."), dSeg("", "Lo miro"), { tipo: "sse", evento: { tipo: "snapshot", datos: { turno: "t", n: 1, segmento: "t:1", texto: "Lo" } } }]);
  const v = vista(e);
  assert.equal(v.escribiendo, false);
  assert.deepEqual(
    v.items.map((i) => (i.clase === "mensaje" ? i.texto : i.clase)),
    ["Lo miro."],
  );
});

test("dos segmentos del mismo turno son dos burbujas", () => {
  const e = correr([dSeg("Miro", "Miro"), fSeg(7, "Miro."), dSeg("Ya", "Ya", 2), fSeg(8, "Ya está.", 2)]);
  assert.deepEqual(
    vista(e).items.map((i) => (i.clase === "mensaje" ? `${i.clave}=${i.texto}` : i.clase)),
    ["msg:t:1=Miro.", "msg:t:2=Ya está."],
  );
});

test("compatibilidad: deltas y final sin segmento (plugin de antes) siguen sumando y cerrando", () => {
  const e = correr([
    { tipo: "sse", evento: { tipo: "delta", datos: { turno: "t", texto: "Lo " } } },
    { tipo: "sse", evento: { tipo: "delta", datos: { turno: "t", texto: "miro" } } },
  ]);
  const m = vista(e).items.at(-1);
  assert.ok(m && m.clase === "mensaje" && m.texto === "Lo miro" && m.provisional);
  const e2 = reducir(e, { tipo: "sse", evento: { tipo: "final", datos: reg(3, "final", { texto: "Lo miro.", payload: { texto: "Lo miro.", turno: "t" } }) } });
  assert.deepEqual(vista(e2).items.map((i) => (i.clase === "mensaje" ? `${i.texto}:${i.provisional}` : "")), ["Lo miro.:false"]);
});

test("adjuntos: lo mío local los lleva; el eco de la caja los confirma y conserva la miniatura", () => {
  const adj = [{ id: "A1", nombre: "f.jpg", tipo: "image/jpeg", bytes: 30, uri: "file:///f.jpg" }];
  let e = correr([{ tipo: "local", uid: "u1", texto: "", ahora: 0, adjuntos: adj }]);
  const m = vista(e).items[0];
  assert.ok(m?.clase === "mensaje");
  assert.deepEqual(m.adjuntos, adj);
  e = correr([{ tipo: "historial", eventos: [reg(4, "entrada", { uid: "u1", adjuntos: [{ id: "A1", nombre: "f.jpg", tipo: "image/jpeg", bytes: 31 }] })], ultimoSeq: 4 }], e);
  const m2 = vista(e).items[0];
  assert.ok(m2?.clase === "mensaje");
  assert.equal(m2.envio, "hecho");
  assert.deepEqual(m2.adjuntos, [{ id: "A1", nombre: "f.jpg", tipo: "image/jpeg", bytes: 31, uri: "file:///f.jpg" }]);
});

test("adjuntos del historial: ficha sin uri; lo que no tiene id se ignora", () => {
  const e = correr([
    { tipo: "historial", eventos: [reg(1, "entrada", { uid: "x", texto: "mira", adjuntos: [{ id: "B", nombre: "a.pdf", tipo: "application/pdf", bytes: 9 }, { nombre: "roto" }] })], ultimoSeq: 1 },
  ]);
  const m = vista(e).items[0];
  assert.ok(m?.clase === "mensaje");
  assert.deepEqual(m.adjuntos, [{ id: "B", nombre: "a.pdf", tipo: "application/pdf", bytes: 9 }]);
  const sin = vista(correr([{ tipo: "historial", eventos: [reg(2, "entrada", { uid: "y", texto: "hola", adjuntos: [] })], ultimoSeq: 2 }])).items[0];
  assert.ok(sin?.clase === "mensaje");
  assert.equal(sin.adjuntos, undefined);
});

test("historial viejo con el doble cierre de Hermes: una sola burbuja y una sola tarjeta", () => {
  const texto = "Lo dispara el próximo reinicio semanal.";
  const sig = { clase: "siguiente", opciones: ["Prepara el cambio"], turno: "t9" };
  const e = correr([
    {
      tipo: "historial",
      eventos: [
        reg(5, "final", { texto, payload: { texto, turno: "t9" } }),
        reg(6, "tarjeta", { payload: sig }),
        reg(7, "final", { texto, payload: { texto, turno: "t9" } }),
        reg(8, "tarjeta", { payload: sig }),
      ],
      ultimoSeq: 8,
    },
  ]);
  const v = vista(e);
  assert.deepEqual(v.items.map((i) => i.clase), ["mensaje", "opciones"]);
  assert.equal(e.ultimoSeq, 8);
});

test("una tarjeta deja de pedir permiso si caduca o se rechaza por el canal de respaldo", () => {
  const ev = reg(7, "tarjeta", { payload: { clase: "aprobacion", solicitud_id: "abc", texto: "Publicar", irreversible: true } });
  const e = correr([{ tipo: "sse", evento: { tipo: "tarjeta", datos: ev } }]);
  for (const [estado, st] of [["caducada", "anulada"], ["ejecutada", "rechazada"]] as const) {
    const final = reducir(e, { tipo: "aprobacion", id: "abc", respuesta: { ok: true, id: "abc", estado, decision: "rechazar" }, ahora: 5000 });
    const tarjeta = vista(final).items[0];
    assert.ok(tarjeta?.clase === "aprobacion" && tarjeta.st === st);
    assert.deepEqual(vista(final).barras, []);
  }
});

test("verificación web conserva formato, sitio y caducidad en ambos órdenes SSE", () => {
  const hasta = "2026-12-10T10:03:00Z";
  const tarjeta: AccionChat = { tipo: "sse", evento: { tipo: "tarjeta", datos: reg(4, "tarjeta",
    { payload: { clase: "necesito", solicitud_id: "s", texto: "Acceso", cajita_id: "c" } }) } };
  for (const numerico of [true, false]) {
    const secreto: AccionChat = { tipo: "sse", evento: { tipo: "secreto", datos: { cajita_id: "c", token: "prueba",
      caduca_en: hasta, host: "naru.test", campos: [{ nombre: "valor", otp: true, numerico, secreto: false }] } } };
    const ordenes: AccionChat[][] = [[tarjeta, secreto], [secreto, tarjeta]];
    for (const orden of ordenes) {
      const dato = vista(correr(orden)).items[0];
      assert.ok(dato?.clase === "secreto");
      assert.equal(dato.codigo, numerico ? "numerico" : "alfanumerico");
      assert.equal(dato.host, "naru.test");
      assert.equal(dato.caduca, Date.parse(hasta));
    }
  }
});

test("los códigos aceptan los mismos formatos que el servidor sin truncar", () => {
  for (let n = 3; n <= 9; n++) assert.equal(!!normalizarCodigo("0".repeat(n), "numerico"), n >= 4 && n <= 8);
  assert.ok(normalizarCodigo("AB-0Z", "alfanumerico"));
  assert.ok(!normalizarCodigo("AB-0Z", "numerico"));
  assert.ok(!normalizarCodigo("ABCD", "alfanumerico"));
});

test("una tarea del navegador sustituye los puntos de espera y no tapa la siguiente pregunta", () => {
  const entrada = reg(1, "entrada", { uid: "u", texto: "Abre la web" });
  const e = correr([{ tipo: "historial", eventos: [entrada], ultimoSeq: 1 },
    { tipo: "sse", evento: { tipo: "estado", datos: { turno: "t", paso: "Abriendo", herramienta: "web_abrir" } } }]);
  const iniciada = Date.parse(entrada.creado);
  for (const control of ["tu", "nadie", "naru"] as const) {
    for (const estado of ["trabajando", "esperandote", "parada", "hecha", "fallida"] as const) {
      const tareas = [{ iniciada, control, estado }];
      const v = vista(e, tareas);
      assert.equal(v.esperando, false);
      if (estado !== "trabajando" || control !== "naru") assert.equal(v.estado, null);
      const nuevo = reducir(e, { tipo: "local", uid: "u2", texto: "Otra pregunta", ahora: iniciada + 3500 });
      assert.equal(vista(nuevo, tareas).esperando, true);
    }
  }
});

test("cargar anteriores: si la caja ya no tiene nada más atrás (podado), no se vuelve a pedir", () => {
  const e = correr([{ tipo: "historial", eventos: [reg(40, "final", { texto: "b", payload: { texto: "b" } })], ultimoSeq: 40 }]);
  assert.equal(vista(e).hayAnteriores, true);
  const vacio = reducir(e, { tipo: "historial", eventos: [], ultimoSeq: 40, antes: 40 });
  assert.equal(vista(vacio).hayAnteriores, false);
  // con algo más atrás, sigue habiendo
  const mas = reducir(e, { tipo: "historial", eventos: [reg(30, "final", { texto: "a", payload: { texto: "a" } })], ultimoSeq: 40, antes: 40 });
  assert.equal(vista(mas).hayAnteriores, true);
  // al seq 1 no hay nada antes
  const uno = correr([{ tipo: "historial", eventos: [reg(1, "entrada", { uid: "u", texto: "hola" })], ultimoSeq: 1 }]);
  assert.equal(vista(uno).hayAnteriores, false);
});

test("un mensaje mío que sale mientras la secre escribe va encima de lo que se escribe y no salta al confirmarse", () => {
  const e = correr([
    { tipo: "historial", eventos: [reg(1, "entrada", { uid: "u1", texto: "uno" })], ultimoSeq: 1 },
    { tipo: "sse", evento: { tipo: "delta", datos: { turno: "t", n: 1, texto: "Respu", completo: "Respu" } } },
    { tipo: "local", uid: "u2", texto: "dos", ahora: Date.parse("2026-12-10T10:00:05Z") },
  ]);
  const orden = (s: EstadoChat) => vista(s).items.map((i) => (i.clase === "mensaje" ? i.texto : i.clase));
  assert.deepEqual(orden(e), ["uno", "dos", "Respu"]);
  const confirmado = reducir(e, { tipo: "enviado", uid: "u2", seq: 2 });
  assert.deepEqual(orden(confirmado), ["uno", "dos", "Respu"]);
  const cerrado = reducir(confirmado, { tipo: "sse", evento: { tipo: "final", datos: reg(3, "final", { texto: "Respuesta", payload: { texto: "Respuesta", turno: "t", n: 1 } }) } });
  assert.deepEqual(orden(cerrado), ["uno", "dos", "Respuesta"]);
});

test("al parar: lo escrito se cierra en su sitio y la nota del sistema va debajo", () => {
  const e = correr([
    { tipo: "historial", eventos: [reg(1, "entrada", { uid: "u1", texto: "lento" })], ultimoSeq: 1 },
    { tipo: "sse", evento: { tipo: "delta", datos: { turno: "t", n: 1, texto: "Primer párrafo", completo: "Primer párrafo" } } },
    { tipo: "sse", evento: { tipo: "final", datos: reg(2, "final", { texto: "Primer párrafo", payload: { texto: "Primer párrafo", turno: "t", n: 1 } }) } },
    { tipo: "sse", evento: { tipo: "sistema", datos: reg(3, "sistema", { payload: { texto: "Has parado la respuesta. Puedes seguir cuando quieras.", turno: "t" } }) } },
  ]);
  const v = vista(e);
  assert.deepEqual(v.items.map((i) => (i.clase === "mensaje" ? `${i.quien}:${i.texto}` : `${i.clase}:${"texto" in i ? i.texto : ""}`)), [
    "yo:lento",
    "naru:Primer párrafo",
    "nota:Has parado la respuesta. Puedes seguir cuando quieras.",
  ]);
  assert.equal(v.escribiendo, false);
});
