import assert from "node:assert/strict";
import { test } from "node:test";

import type { AvisoApi } from "../../api/tipos";
import { avisosDemo, plazosDemo, respuestaDemo } from "../../datos/bandejaDemo";
import {
  alternarEn,
  elementoDeAviso,
  enFilas,
  esNuevo,
  fechaFila,
  filtrar,
  hojaFiltros,
  leerPastillas,
  marcaDeElemento,
  montonPorClave,
  nombreDeRemitente,
  nombrePastilla,
  nuevaPastilla,
  origenAviso,
  pastillasVisibles,
  porDias,
  resumenSeleccion,
  SIN_FILTRO,
  sinElNombre,
  teToca,
  textoVence,
  vistaBandeja,
  type Seleccion,
} from "../bandejaVista";
import { buscar, esPregunta, marcar, nuevaRespuesta, recordarBusqueda, reducirRespuesta, sugerencias } from "../busqueda";

/** Martes 15 de diciembre de 2026, 18:20 hora local (la de la maqueta). */
const AHORA = new Date(2026, 11, 15, 18, 20);
const iso = (d: number, h: number, m = 0) => new Date(2026, 11, d, h, m).toISOString();

const aviso = (o: Partial<AvisoApi>): AvisoApi =>
  ({
    id: "a1",
    grupo: "correo",
    titulo: "Hola",
    resumen: "",
    detalle: "",
    urgencia: "normal",
    resuelto: false,
    veces: 1,
    primera: iso(15, 9),
    ultima: iso(15, 9),
    fuente: null,
    secre: "",
    respuestas: [],
    ...o,
  }) as AvisoApi;

const demo = () => avisosDemo(AHORA).map((a) => elementoDeAviso(a, AHORA));

test("origenAviso: de `origen`, de la fuente o del grupo", () => {
  // lo de un módulo es `otro`; su nombre sale de la fuente o del propio origen
  assert.equal(origenAviso(aviso({ origen: "Racó" })), "otro");
  assert.equal(elementoDeAviso(aviso({ origen: "campus", fuente: { nombre: "Campus virtual" } }), AHORA).origenNombre, "Campus virtual");
  assert.equal(origenAviso(aviso({ origen: "", fuente: { nombre: "Gmail" } })), "correo");
  assert.equal(origenAviso(aviso({ grupo: "ci" })), "sistema");
  assert.equal(origenAviso(aviso({ origen: "whatsapp" })), "mensajes");
  assert.equal(origenAviso(aviso({ grupo: "raro" })), "otro");
});

test("elementoDeAviso: lo decide la secre; con un enlace viejo, lo urgente es importante y nada sale como nuevo", () => {
  const viejo = elementoDeAviso(aviso({ urgencia: "alta" }), AHORA);
  assert.equal(viejo.importante, true);
  assert.equal(viejo.leido, true);
  const nuevo = elementoDeAviso(aviso({ urgencia: "alta", importante: false, leido: false }), AHORA);
  assert.equal(nuevo.importante, false);
  assert.equal(nuevo.leido, false);
  const pide = elementoDeAviso(aviso({ pide_respuesta: true, de: "Marta Vidal" }), AHORA);
  assert.equal(pide.pideRespuesta, true);
  assert.equal(pide.motivo, "");
  const vence = elementoDeAviso(aviso({ origen: "atenea", vence: iso(15, 23, 59), vence_fuente: "Atenea", plazo_confirmado: true }), AHORA);
  assert.equal(vence.motivo, "Vence hoy a las 23:59 · Atenea");
});

test("filtros: dentro de una sección basta una; entre secciones, todas", () => {
  let sel: Seleccion = SIN_FILTRO;
  sel = alternarEn(sel, "origenes", "correo");
  sel = alternarEn(sel, "origenes", "mensajes");
  sel = alternarEn(sel, "temas", "Trabajo");
  sel = alternarEn(sel, "estados", "piden_respuesta");
  assert.deepEqual(
    filtrar(demo(), sel, AHORA).map((e) => e.id),
    ["d-turnos"],
  );
  assert.equal(resumenSeleccion(sel, 1), "Coincide 1: piden respuesta, de Correo o Mensajes, del tema Trabajo.");
  assert.equal(nombrePastilla(sel), "Trabajo Correo Mensajes piden respuesta");
});

test("lo resuelto solo sale con «Hecho»", () => {
  const es = [aviso({ id: "r", resuelto: true }), aviso({ id: "a" })].map((a) => elementoDeAviso(a, AHORA));
  assert.deepEqual(
    filtrar(es, SIN_FILTRO, AHORA).map((e) => e.id),
    ["a"],
  );
  assert.deepEqual(
    filtrar(es, alternarEn(SIN_FILTRO, "estados", "hecho"), AHORA).map((e) => e.id),
    ["r"],
  );
});

test("pastillas propias: un id nuevo que no choca y lectura tolerante", () => {
  let n = 0;
  const azar = () => [0, 0, 0.5][n++]!;
  const p = nuevaPastilla(alternarEn(SIN_FILTRO, "estados", "sin_leer"), [{ id: "p_000000", nombre: "x", sel: SIN_FILTRO }], azar);
  assert.equal(p.id, "p_7fffff");
  assert.equal(p.nombre, "Sin leer");
  const leidas = leerPastillas(JSON.stringify([p, { id: 3 }, { id: "p_1", nombre: "y", sel: { origenes: ["correo", "fax"], estados: "x" } }]));
  assert.equal(leidas.length, 2);
  assert.deepEqual(leidas[1]!.sel, { origenes: ["correo"], temas: [], estados: [], cuando: [] });
  assert.deepEqual(leerPastillas("{roto"), []);
});

/* ---------- búsqueda ---------- */

test("marcar: sin tildes ni mayúsculas, marcando el texto tal cual", () => {
  assert.deepEqual(marcar("Memoria de Proyecto", "memo"), [
    { t: "Memo", marca: true },
    { t: "ria de Proyecto", marca: false },
  ]);
  assert.deepEqual(marcar("Racó publicó", "raco"), [
    { t: "Racó", marca: true },
    { t: " publicó", marca: false },
  ]);
  assert.deepEqual(marcar("abc", ""), [{ t: "abc", marca: false }]);
});

test("buscar: agrupado en Mensajes, Plazos y Avisos, mientras escribes", () => {
  const g = buscar(demo(), plazosDemo(AHORA), "memo");
  assert.deepEqual(
    g.map((x) => `${x.titulo} ${x.resultados.length}`),
    ["Mensajes 3", "Plazos 1"],
  );
  assert.deepEqual(
    g[0]!.resultados.map((r) => r.id),
    ["d-laura", "d-memo", "d-iker"],
  );
  assert.equal(g[1]!.resultados[0]!.titulo, "Memoria final de Proyecto");
  assert.deepEqual(buscar(demo(), [], "   "), []);
  // todas las palabras tienen que estar
  assert.deepEqual(buscar(demo(), [], "reciclaje lisboa"), []);
  assert.equal(buscar(demo(), [], "campus")[0]!.titulo, "Avisos");
});

test("esPregunta: pregunta o encargo va a la secre; unas palabras, no", () => {
  assert.equal(esPregunta("¿qué me falta entregar esta semana?"), true);
  assert.equal(esPregunta("que me falta entregar"), true);
  assert.equal(esPregunta("Resume lo que no he leído"), true);
  assert.equal(esPregunta("memoria"), false);
  assert.equal(esPregunta("turnos de enero"), false);
  assert.equal(esPregunta(""), false);
});

test("recordarBusqueda: lo nuevo arriba, sin repetir ni pasar de 6", () => {
  assert.deepEqual(recordarBusqueda(["memoria", "turnos"], "Turnos "), ["Turnos", "memoria"]);
  assert.equal(recordarBusqueda(["a", "b", "c", "d", "e", "f"], "g").length, 6);
});

test("sugerencias: según lo que haya", () => {
  assert.deepEqual(sugerencias(demo()), ["¿Qué tengo pendiente hoy?", "Resume lo que no he leído", "¿Qué me ha escrito Laura esta semana?"]);
  assert.deepEqual(sugerencias([]), ["¿Qué tengo pendiente hoy?", "¿Qué vence esta semana?"]);
});

test("respuesta en streaming: trozos, fuentes, fin; parar la deja como está", () => {
  let r = nuevaRespuesta("¿qué me falta entregar esta semana?");
  for (const ev of respuestaDemo(r.pregunta, AHORA)) r = reducirRespuesta(r, ev);
  assert.equal(r.estado, "hecha");
  assert.match(r.texto, /^Te faltan dos entregas esta semana:/);
  assert.match(r.texto, /el viernes 18 de diciembre/);
  assert.deepEqual(r.fuentes, ["p-redes", "p-memoria", "d-laura"]);
  let s = reducirRespuesta(nuevaRespuesta("x"), { tipo: "delta", texto: "Hola" });
  s = reducirRespuesta(s, { tipo: "parar" });
  s = reducirRespuesta(s, { tipo: "delta", texto: " más" });
  assert.equal(s.texto, "Hola");
  assert.equal(s.estado, "parada");
});

test("origen abierto: lo que no conoce es «otro», sin caer al grupo y sin romper filtros ni búsqueda", () => {
  // el núcleo ya no escribe `raco` ni `atenea`; un módulo puede traer cualquier cosa
  const raro = aviso({ id: "n1", origen: "notion", grupo: "correo", titulo: "Página compartida", vence: iso(15, 23, 59), vence_fuente: "Notion" });
  assert.equal(origenAviso(raro), "otro");
  assert.equal(origenAviso(aviso({ origen: "modulo:x/campus" })), "otro");
  assert.equal(elementoDeAviso(aviso({ origen: "modulo:x/campus" }), AHORA).origenNombre, "Campus");
  assert.equal(origenAviso(aviso({ origen: "Gmail" })), "correo");
  // sin `origen` se sigue deduciendo del grupo, como antes
  assert.equal(origenAviso(aviso({ origen: undefined, grupo: "correo" })), "correo");
  const e = elementoDeAviso(raro, AHORA);
  assert.equal(e.origen, "otro");
  assert.equal(e.motivo, "Vence hoy a las 23:59 · Notion · Sin confirmar");
  const hoja = hojaFiltros([e], SIN_FILTRO, AHORA);
  assert.deepEqual(hoja.origenes.map((o) => [o.clave, o.nombre, o.cuenta]), [["otro:Notion", "Notion", 1]]);
  assert.equal(filtrar([e], { ...SIN_FILTRO, origenes: ["otro:Notion"] }, AHORA).length, 1);
  assert.equal(buscar([e], [], "notion").length > 0 || buscar([e], [], "página").length > 0, true);
});

test("vence con fuente: sin `vence_fuente` no se pinta ninguna fecha; sin `plazo_confirmado: true`, «sin confirmar»", () => {
  const sinFuente = elementoDeAviso(aviso({ vence: iso(15, 23, 59), origen: "atenea" }), AHORA);
  assert.equal(sinFuente.vence, null);
  assert.equal(/Vence/.test(sinFuente.motivo), false);
  const conFuente = elementoDeAviso(aviso({ vence: iso(15, 23, 59), vence_fuente: "Atenea", plazo_confirmado: true, origen: "atenea" }), AHORA);
  assert.equal(conFuente.motivo, "Vence hoy a las 23:59 · Atenea");
  const dudosa = elementoDeAviso(aviso({ vence: iso(17, 12), vence_fuente: "correo del profesor", plazo_confirmado: false }), AHORA);
  assert.equal(dudosa.motivo, "Vence el jueves · Correo del profesor · Sin confirmar");
  assert.equal(elementoDeAviso(aviso({ vence: iso(17, 12), vence_fuente: "el correo" }), AHORA).motivo, "Vence el jueves · El correo · Sin confirmar");
  // el backend manda `vence: null` cuando no hay fuente
  assert.equal(elementoDeAviso(aviso({ vence: null, vence_fuente: null }), AHORA).vence, null);
});

/* ---------- Bandeja v4 ---------- */

const el = (o: Partial<AvisoApi>) => elementoDeAviso(aviso(o), AHORA);

test("teToca: lo que vence pronto, lo que pide respuesta y lo urgente reciente; nada muerto ni que espere a otro", () => {
  const vence = (d: number, h = 23) => ({ importante: true, vence: iso(d, h), vence_fuente: "Atenea", plazo_confirmado: true });
  assert.equal(teToca(el(vence(16)), AHORA), true);
  assert.equal(teToca(el(vence(14)), AHORA), false);
  assert.equal(teToca(el(vence(30)), AHORA), false);
  assert.equal(teToca(el({ pide_respuesta: true, ultima: iso(8, 9) }), AHORA), true);
  assert.equal(teToca(el({ pide_respuesta: true, ultima: iso(1, 9) }), AHORA), false);
  assert.equal(teToca(el({ urgencia: "alta", ultima: iso(14, 20) }), AHORA), true);
  assert.equal(teToca(el({ urgencia: "alta", ultima: iso(12, 20) }), AHORA), false);
  assert.equal(teToca(el({ vigilando: true }), AHORA), false);
  assert.equal(teToca(el({ productor: "lazos", importante: true }), AHORA), false);
  assert.equal(teToca(el({ pide_respuesta: true, resuelto: true }), AHORA), false);
  // «hoy» era ese día
  assert.equal(teToca(el({ pide_respuesta: true, titulo: "Confirma hoy tu plaza", ultima: iso(14, 9) }), AHORA), false);
  assert.equal(teToca(el({ pide_respuesta: true, titulo: "Confirma hoy tu plaza" }), AHORA), true);
  assert.equal(teToca(el({ pide_respuesta: true, titulo: "¿Quedamos mañana?", ultima: iso(14, 9) }), AHORA), true);
  assert.equal(teToca(el({ pide_respuesta: true, titulo: "¿Quedamos mañana?", ultima: iso(13, 9) }), AHORA), false);
});

test("un aviso de un plazo que ya pasó no sale en la lista, pero se encuentra", () => {
  const e = el({ id: "v", titulo: "Lab 12 vence en 3 h", cierre: "info", vence: iso(14, 11), vence_fuente: "Atenea", plazo_confirmado: true });
  assert.equal(e.caducado, true);
  assert.equal(e.motivo, "Venció ayer · Atenea");
  assert.deepEqual(filtrar([e], SIN_FILTRO, AHORA), []);
  assert.deepEqual(vistaBandeja([e], AHORA), { teToca: [], secciones: [], antes: 0 });
  assert.equal(buscar([e], [], "lab 12")[0]!.resultados[0]!.id, "v");
});

test("vistaBandeja: «Te toca» arriba, montones a partir de tres y lo demás por días", () => {
  const caja = [1, 2, 3].map((n) => el({ id: `c${n}`, grupo: "caja", origen: "sistema", titulo: `Alerta ${n}`, ultima: iso(12 + n, 9) }));
  const es = [...caja, el({ id: "p", pide_respuesta: true, de: "Marta Vidal <m@x.es>" }), el({ id: "a", de: "Iker <i@x.es>", ultima: iso(14, 9) }), el({ id: "b", de: "Iker <i@x.es>", ultima: iso(10, 9) })];
  const v = vistaBandeja(es, AHORA);
  assert.deepEqual(v.teToca.map((e) => e.id), ["p"]);
  assert.deepEqual(
    v.secciones.map((s) => [s.titulo, s.filas.map((f) => f.clave)]),
    [["Hoy", ["ordenador"]], ["Ayer", ["a"]], ["Últimos 7 días", ["b"]]],
  );
  const m = v.secciones[0]!.filas[0]!;
  assert.ok(m.tipo === "monton" && m.m.nombre === "Tu ordenador" && m.m.elementos[0]!.id === "c3");
  // abierto, sigue ahí aunque ya no llegue a tres; vacío, no
  assert.equal(montonPorClave(es.slice(1), "ordenador", AHORA)!.elementos.length, 2);
  assert.equal(montonPorClave(es.slice(3), "ordenador", AHORA), null);
  // con un filtro, plano
  assert.equal(vistaBandeja(caja, AHORA, { sinAgrupar: true }).secciones.flatMap((s) => s.filas).length, 3);
});

test("vistaBandeja: de «Antes» salen cinco, y el resto al pedirlo", () => {
  const es = Array.from({ length: 8 }, (_, i) => el({ id: `x${i}`, de: `Persona ${"abcdefgh"[i]} <p${i}@x.es>`, ultima: iso(1, 9 + i) }));
  const v = vistaBandeja(es, AHORA);
  assert.equal(v.secciones[0]!.filas.length, 5);
  assert.equal(v.antes, 3);
  assert.equal(vistaBandeja(es, AHORA, { todoAntes: true }).secciones[0]!.filas.length, 8);
  assert.deepEqual(porDias(enFilas([]), AHORA), []);
});

test("la demo enseña de todo: algo que vence, algo que pide respuesta y lo vigilado abajo", () => {
  const v = vistaBandeja(demo(), AHORA);
  assert.deepEqual(v.teToca.map((e) => e.id), ["d-redes", "d-turnos", "d-revision"]);
  assert.equal(v.secciones[0]!.titulo, "Hoy");
});

test("quién: sin la dirección; un no-reply, por su dominio", () => {
  assert.equal(nombreDeRemitente('"Laura Sanz" <laura@x.es>'), "Laura Sanz");
  assert.equal(nombreDeRemitente("No respongueu a aquest missatge <noreply@campus.org>"), "campus.org");
  assert.equal(nombreDeRemitente("laura@x.es"), "laura");
  assert.equal(nombreDeRemitente("Rosa (casera)"), "Rosa (casera)");
  assert.equal(nombreDeRemitente(""), "");
});

test("de qué va: sin repetir el nombre que ya está encima", () => {
  assert.equal(sinElNombre("Laura Sanz te pide la memoria", "Laura Sanz"), "Te pide la memoria");
  assert.equal(sinElNombre("Álvaro da por bueno el vídeo", "Alvaro Prats"), "Da por bueno el vídeo");
  assert.equal(sinElNombre("Laura Sanz: revisar la memoria", "Laura Sanz"), "Revisar la memoria");
  assert.equal(sinElNombre("Google Calendar cambia", "Google"), "Google Calendar cambia");
  assert.equal(sinElNombre("Anabel llega tarde", "Ana"), "Anabel llega tarde");
  assert.equal(el({ asunto: "Baja de la suscripción", titulo: "Sin respuesta: Baja de la suscripción" }).asunto, "Baja de la suscripción");
});

test("fechas: la hora hoy, «Ayer», el día entero esta semana y la fecha después", () => {
  assert.equal(fechaFila(new Date(2026, 11, 15, 9, 52), AHORA), "9:52");
  assert.equal(fechaFila(new Date(2026, 11, 14, 20, 0), AHORA), "Ayer");
  assert.equal(fechaFila(new Date(2026, 11, 14, 20, 0), AHORA, true), "20:00");
  assert.equal(fechaFila(new Date(2026, 11, 12, 10, 0), AHORA), "Sábado");
  assert.equal(fechaFila(new Date(2026, 11, 2, 10, 0), AHORA), "2 de diciembre");
  assert.equal(fechaFila(null, AHORA), "");
  assert.equal(textoVence(new Date(2026, 11, 15, 10, 0), AHORA), "Ha vencido hoy");
  assert.equal(textoVence(new Date(2026, 11, 16, 9, 0), AHORA), "Vence mañana a las 9:00");
  assert.equal(textoVence(new Date(2027, 0, 11, 8, 0), AHORA), "Vence el lunes 11 de enero de 2027");
});

test("marca: el logo de una marca conocida, la inicial de una persona y una ilustración para lo demás", () => {
  assert.deepEqual(marcaDeElemento(el({ origen: "correo", de: "Vercel <notifications@vercel.com>" })), { tipo: "logo", slug: "vercel" });
  assert.deepEqual(marcaDeElemento(el({ origen: "correo", de: "OpenAI (via incident.io) <no-reply@incident.io>" })), { tipo: "logo", slug: "openai" });
  assert.deepEqual(marcaDeElemento(el({ origen: "correo", de: "Iker <notifications@github.com>" })), { tipo: "logo", slug: "github" });
  assert.equal(marcaDeElemento(el({ origen: "correo", de: "Marta Vidal <m@x.es>" })).tipo, "inicial");
  assert.equal(marcaDeElemento(el({ origen: "correo", de: "Marta Vidal <marta@google.com>" })).tipo, "inicial");
  assert.deepEqual(marcaDeElemento(el({ origen: "sistema", grupo: "caja" })), { tipo: "ilus", n: "servidor" });
});

test("pastillas: un origen por pastilla en orden fijo y las tuyas al final; con un solo origen, ninguna", () => {
  const propia = { id: "p_000001", nombre: "Mía", sel: { ...SIN_FILTRO, temas: ["Casa"] }, propia: true };
  assert.deepEqual(
    pastillasVisibles(demo(), [propia], AHORA).map((p) => p.nombre),
    ["Correo", "Mensajes", "Calendario", "Tu ordenador", "Campus virtual", "Mía"],
  );
  assert.deepEqual(pastillasVisibles([el({})], [], AHORA), []);
  // un origen de módulo guardado en un filtro tuyo se conserva
  assert.deepEqual(leerPastillas(JSON.stringify([{ id: "p_1", nombre: "y", sel: { origenes: ["otro:Campus virtual"] } }]))[0]!.sel.origenes, ["otro:Campus virtual"]);
});

test("hojaFiltros: cuenta lo que saldría con lo elegido en las otras secciones y no enseña lo que está a cero", () => {
  const h = hojaFiltros(demo(), alternarEn(SIN_FILTRO, "temas", "Trabajo"), AHORA);
  assert.equal(h.total, 3);
  assert.deepEqual(h.origenes.map((o) => `${o.nombre} ${o.cuenta}`), ["Correo 1", "Mensajes 1", "Calendario 1"]);
  assert.equal(h.temas.find((t) => t.clave === "Casa")!.cuenta, 3);
  assert.equal(h.temas.find((t) => t.clave === "Trabajo")!.on, true);
  assert.equal(h.estados.some((e) => e.clave === "hecho"), false);
});

test("esNuevo: ha llegado desde la última visita y no está abierto", () => {
  const visto = new Date(2026, 11, 15, 8, 0).getTime();
  assert.equal(esNuevo(aviso({ leido: false }), visto), true);
  assert.equal(esNuevo(aviso({ leido: false, ultima: iso(14, 9) }), visto), false);
  assert.equal(esNuevo(aviso({ leido: true }), visto), false);
  assert.equal(esNuevo(aviso({}), visto), false);
});
