import assert from "node:assert/strict";
import { test } from "node:test";

import {
  aprobacionDeItem,
  avisoAEntrada,
  etiquetaDia,
  etiquetaEstado,
  fechaPlazo,
  fichaDeItem,
  hiloReal,
} from "../../estado/adaptar";
import type { ItemAprobacion, ItemMensaje, VistaChat } from "../chat";
import type { AvisoApi, ConexionApi } from "../tipos";

/* Fechas en hora local: los tests valen en cualquier zona. Hoy es el miércoles 9 de diciembre de 2026. */
const local = (d: number, h = 0, m = 0, mes = 11, y = 2026) => new Date(y, mes, d, h, m);
const AHORA = local(9, 18, 47);
const iso = (d: Date) => d.toISOString();

test("fechaPlazo: fecha entera, sin abreviar, con hoy y mañana", () => {
  assert.equal(fechaPlazo(iso(local(9, 23, 59)), AHORA), "Hoy, miércoles 9 de diciembre, a las 23:59");
  assert.equal(fechaPlazo(iso(local(10, 16, 0)), AHORA), "Mañana, jueves 10 de diciembre, a las 16:00");
  assert.equal(fechaPlazo(iso(local(14, 9, 0)), AHORA), "El lunes 14 de diciembre a las 9:00");
  assert.equal(fechaPlazo(iso(local(11, 9, 5, 0, 2027)), AHORA), "El lunes 11 de enero de 2027 a las 9:05");
});

test("fechaPlazo: una fecha sin hora no se inventa la hora", () => {
  assert.equal(fechaPlazo("2026-12-14", AHORA), "El lunes 14 de diciembre");
  assert.equal(fechaPlazo("2026-12-09", AHORA), "Hoy, miércoles 9 de diciembre");
  assert.equal(fechaPlazo("no es fecha", AHORA), null);
});


function apr(p: Partial<ItemAprobacion>): ItemAprobacion {
  return { clase: "aprobacion", clave: "apr:a1", seq: 5, orden: 1, id: "a1", texto: "Enviar el correo a la profesora\nAsunto: Lab 8", irreversible: true, acciones: ["aprobar", "rechazar"], st: "pend", ...p };
}

test("aprobacionDeItem: la forma que pintan el mazo y las barras, sin datos de demo", () => {
  const a = aprobacionDeItem(apr({}));
  assert.equal(a.titulo, "Enviar el correo a la profesora");
  assert.equal(a.sub, "Asunto: Lab 8");
  assert.equal(a.si, "Aprobar");
  assert.equal(a.no, "Rechazar");
  assert.equal(a.irreversible, true);
  assert.equal(a.cita, undefined);
  assert.equal(a.caduca, undefined);
  const b = aprobacionDeItem(apr({ texto: "Borrar el borrador", irreversible: false }));
  assert.equal(b.sub, "Esperando tu aprobación");
});

test("fichaDeItem: la cuenta atrás lleva `hasta` y el error sale como nota", () => {
  assert.deepEqual(fichaDeItem(apr({ st: "cuenta", hasta: 123 })), { st: "cuenta", texto: "", editada: false, hasta: 123, nota: undefined });
  assert.equal(fichaDeItem(apr({ error: "Sin conexión con tu máquina" })).nota, "Sin conexión con tu máquina");
});

function msg(p: Partial<ItemMensaje>): ItemMensaje {
  return { clase: "mensaje", clave: "k", seq: 1, orden: 1, quien: "naru", texto: "hola", uid: null, provisional: false, envio: "hecho", ...p };
}

function vista(items: VistaChat["items"], extra: Partial<VistaChat> = {}): VistaChat {
  return { items, escribiendo: false, estado: null, esperando: false, barras: [], ultimoSeq: 0, primerSeq: null, hayAnteriores: false, ...extra };
}

test("etiquetaDia: hoy, ayer y fecha entera", () => {
  assert.equal(etiquetaDia(local(9, 18, 31).getTime(), AHORA), "Hoy a las 18:31");
  assert.equal(etiquetaDia(local(8, 9, 5).getTime(), AHORA), "Ayer a las 9:05");
  assert.equal(etiquetaDia(local(7, 21, 14).getTime(), AHORA), "El lunes 7 de diciembre a las 21:14");
});

test("hiloReal: separadores de día, burbujas, envío en cola y piezas", () => {
  const v = vista([
    msg({ clave: "a", quien: "yo", texto: "¿Qué me queda?", creado: iso(local(8, 20, 0)) }),
    msg({ clave: "b", texto: "Dos entregas.", creado: iso(local(8, 20, 1)) }),
    apr({ creado: iso(local(9, 18, 30)) }),
    msg({ clave: "c", quien: "yo", texto: "Vale", creado: iso(local(9, 18, 31)) }),
    msg({ clave: "d", quien: "yo", texto: "¿Y el Lab 9?", seq: null, envio: "en_cola" }),
  ]);
  const h = hiloReal(v, AHORA.getTime());
  assert.deepEqual(
    h.map((p) => (p.k === "b" ? `b:${p.id}` : p.k === "dia" ? `dia:${p.t}` : p.k === "envio" ? `envio:${p.id}:${p.envio}` : p.k === "aprobacion" ? `apr:${p.id}` : p.k)),
    ["dia:Ayer a las 20:00", "b:a", "b:b", "dia:Hoy a las 18:30", "apr:a1", "b:c", "b:d", "envio:d:en_cola"],
  );
});

test("hiloReal y etiquetaEstado: «Pensando» solo si lo último mío es reciente", () => {
  const reciente = vista([msg({ quien: "yo", creado: iso(local(9, 18, 46)) })], { esperando: true });
  assert.equal(hiloReal(reciente, AHORA.getTime()).at(-1)?.k, "escribiendo");
  assert.equal(etiquetaEstado(reciente, AHORA.getTime()), "Pensando");
  const viejo = vista([msg({ quien: "yo", creado: iso(local(9, 10, 0)) })], { esperando: true });
  assert.notEqual(hiloReal(viejo, AHORA.getTime()).at(-1)?.k, "escribiendo");
  assert.equal(etiquetaEstado(viejo, AHORA.getTime()), null);
  assert.equal(etiquetaEstado(vista([], { estado: "Mirando el correo", escribiendo: true }), AHORA.getTime()), "Mirando el correo");
});

function aviso(p: Partial<AvisoApi>): AvisoApi {
  return { id: "v1", grupo: "correo", titulo: "Correo de la profesora", resumen: "Sobre el Lab 8", detalle: "", urgencia: "normal", resuelto: false, veces: 1, primera: iso(local(9, 17, 0)), ultima: iso(local(9, 18, 12)), fuente: null, secre: "", respuestas: [], ...p };
}

test("avisoAEntrada: hora de hoy, «Ayer» o fecha entera; urgente si es alta o crítica", () => {
  assert.deepEqual(avisoAEntrada(aviso({}), AHORA), { id: "v1", ilus: "correo", t: "Correo de la profesora", cuerpo: "Sobre el Lab 8", hora: "18:12", grupo: "correo", urgente: false });
  assert.equal(avisoAEntrada(aviso({ ultima: iso(local(8, 9, 0)) }), AHORA).hora, "Ayer");
  assert.equal(avisoAEntrada(aviso({ ultima: iso(local(7, 9, 0)) }), AHORA).hora, "El lunes 7 de diciembre");
  assert.equal(avisoAEntrada(aviso({ urgencia: "critica" }), AHORA).urgente, true);
});

