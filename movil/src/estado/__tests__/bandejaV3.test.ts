import assert from "node:assert/strict";
import { test } from "node:test";

import type { AvisoApi } from "../../api/tipos";
import { avisosDemo, plazosDemo, respuestaDemo } from "../../datos/bandejaDemo";
import {
  alternarEn,
  elementoDeAviso,
  fechaFila,
  filtrar,
  hojaFiltros,
  leerPastillas,
  nombrePastilla,
  nuevaPastilla,
  origenAviso,
  pastillasVisibles,
  resumenSeleccion,
  SIN_FILTRO,
  subtituloParaTi,
  subtituloTemas,
  vistaImportancia,
  vistaTemas,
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
  assert.equal(viejo.motivo, "Urgente");
  const nuevo = elementoDeAviso(aviso({ urgencia: "alta", importante: false, leido: false }), AHORA);
  assert.equal(nuevo.importante, false);
  assert.equal(nuevo.leido, false);
  const pide = elementoDeAviso(aviso({ pide_respuesta: true, de: "Marta Vidal" }), AHORA);
  assert.equal(pide.motivo, "Pide respuesta · Marta Vidal");
  const vence = elementoDeAviso(aviso({ origen: "atenea", vence: iso(15, 23, 59), vence_fuente: "Atenea", plazo_confirmado: true }), AHORA);
  assert.equal(vence.motivo, "Vence hoy · Atenea");
});

test("vistaImportancia: lo que vence primero, luego lo que pide respuesta y lo vigilado al final", () => {
  const v = vistaImportancia(demo(), AHORA);
  assert.deepEqual(
    v.paraTi.map((e) => e.id),
    ["d-redes", "d-turnos", "d-revision", "d-rosa"],
  );
  assert.equal(v.resto.length, 11);
  assert.equal(v.resto[0]!.id, "d-raco");
  assert.equal(v.restoSinLeer, 3);
  assert.equal(v.subtitulo, "4 de 15. Una entrega cierra hoy.");
});

test("subtituloParaTi: al día, nada importante y quién pide respuesta", () => {
  assert.equal(subtituloParaTi([], 0, AHORA), "Estás al día.");
  assert.equal(subtituloParaTi([], 3, AHORA), "Nada importante ahora mismo.");
  const dos = [aviso({ id: "x", pide_respuesta: true }), aviso({ id: "y", pide_respuesta: true })].map((a) => elementoDeAviso(a, AHORA));
  assert.equal(subtituloParaTi(dos, 5, AHORA), "2 de 5. 2 piden respuesta.");
});

test("vistaTemas: tres filas por tema, lo que vence hoy arriba, «Ver más» con lo que queda", () => {
  const bloques = vistaTemas(demo(), AHORA);
  assert.deepEqual(
    bloques.map((b) => b.tema),
    ["Universidad", "Trabajo", "Casa", "Viaje a Lisboa", "Otros"],
  );
  const uni = bloques[0]!;
  assert.equal(uni.meta, "Vence hoy");
  assert.equal(uni.caliente, true);
  assert.equal(uni.filas.length, 3);
  assert.equal(uni.mas, 3);
  assert.equal(bloques[1]!.meta, "1 pide respuesta");
  const abierto = vistaTemas(demo(), AHORA, new Set(["Universidad"]))[0]!;
  assert.equal(abierto.filas.length, 6);
  assert.equal(abierto.mas, 0);
});

test("pastillas: Sin leer y Piden respuesta siempre; las demás si tienen algo; las tuyas siempre", () => {
  const ps = pastillasVisibles(demo(), [], AHORA);
  assert.deepEqual(
    ps.map((p) => `${p.nombre} ${p.cuenta}`),
    ["Sin leer 5", "Piden respuesta 2", "Hoy 8", "Universidad 6", "Casa 3", "Vigilando 1"],
  );
  const nada = pastillasVisibles([], [{ id: "p_000001", nombre: "Mía", sel: SIN_FILTRO, propia: true }], AHORA);
  assert.deepEqual(
    nada.map((p) => p.nombre),
    ["Sin leer", "Piden respuesta", "Mía"],
  );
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

test("hojaFiltros: cada pastilla cuenta lo que saldría si la eliges, con lo elegido en las otras secciones", () => {
  const sel = alternarEn(SIN_FILTRO, "temas", "Trabajo");
  const h = hojaFiltros(demo(), sel, AHORA);
  assert.equal(h.total, 3);
  assert.deepEqual(
    h.origenes.map((o) => `${o.nombre} ${o.cuenta}`),
    ["Correo 1", "Mensajes 1", "Calendario 1", "Tu ordenador 0", "Campus virtual 0"],
  );
  // como Tema y Estado: lo que no casa con lo elegido se queda, apagado a 0
  assert.equal(h.origenes.find((o) => o.clave === "otro:Campus virtual")!.cuenta, 0);
  // su propia sección no se cuenta a sí misma: «Casa» dice cuántas hay en Casa
  assert.equal(h.temas.find((t) => t.clave === "Casa")!.cuenta, 3);
  assert.equal(h.temas.find((t) => t.clave === "Trabajo")!.on, true);
  assert.equal(h.estados.find((e) => e.clave === "hecho")!.cuenta, 0);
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

test("con el filtro «Hecho», lo resuelto sale en El resto y en su tema", () => {
  const es = [aviso({ id: "r", resuelto: true, importante: true, tema: "Casa" })].map((a) => elementoDeAviso(a, AHORA));
  const sel = alternarEn(SIN_FILTRO, "estados", "hecho");
  const v = vistaImportancia(filtrar(es, sel, AHORA), AHORA, true);
  assert.deepEqual(v.paraTi, []);
  assert.deepEqual(
    v.resto.map((e) => e.id),
    ["r"],
  );
  assert.equal(vistaTemas(filtrar(es, sel, AHORA), AHORA, new Set(), true)[0]!.tema, "Casa");
  assert.deepEqual(vistaImportancia(es, AHORA).resto, []);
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

test("fechaFila: la hora y «Ayer» van al lado; una fecha entera baja a su propia línea", () => {
  const ahora = new Date(2026, 11, 15, 18, 0);
  assert.deepEqual(fechaFila(new Date(2026, 11, 15, 9, 52), ahora), { lado: "9:52", debajo: "" });
  assert.deepEqual(fechaFila(new Date(2026, 11, 14, 20, 0), ahora), { lado: "Ayer", debajo: "" });
  const vieja = fechaFila(new Date(2026, 11, 12, 10, 0), ahora);
  assert.equal(vieja.lado, "");
  assert.match(vieja.debajo, /^El sábado 12 de diciembre/);
  assert.deepEqual(fechaFila(null, ahora), { lado: "", debajo: "" });
});

test("subtituloTemas: con un filtro puesto no repite la pista de renombrar", () => {
  const b = (tema: string) => ({ tema }) as Parameters<typeof subtituloTemas>[0][number];
  assert.equal(subtituloTemas([b("Universidad"), b("Casa")]), "2 temas con novedades. Para renombrarlos, díselo a la secre.");
  assert.equal(subtituloTemas([b("Universidad")], true), "1 tema con novedades.");
  assert.equal(subtituloTemas([], true), "Nada con este filtro.");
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
  assert.equal(e.motivo, "Vence hoy · Notion · sin confirmar");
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
  assert.equal(conFuente.motivo, "Vence hoy · Atenea");
  const dudosa = elementoDeAviso(aviso({ vence: iso(17, 12), vence_fuente: "correo del profesor", plazo_confirmado: false }), AHORA);
  assert.equal(dudosa.motivo, "Vence el jueves · correo del profesor · sin confirmar");
  assert.equal(elementoDeAviso(aviso({ vence: iso(17, 12), vence_fuente: "el correo" }), AHORA).motivo, "Vence el jueves · el correo · sin confirmar");
  // el backend manda `vence: null` cuando no hay fuente
  assert.equal(elementoDeAviso(aviso({ vence: null, vence_fuente: null }), AHORA).vence, null);
});
