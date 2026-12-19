import assert from "node:assert/strict";
import { test } from "node:test";

import type { AvisoApi, OcurrenciasApi } from "../../api/tipos";
import {
  accionAviso,
  alternarFiltro,
  CONFIG_POR_DEFECTO,
  filtrarBandeja,
  filtrosVisibles,
  leerConfigFiltros,
  listaBandeja,
  moverFiltro,
  recortarTitulo,
  tituloCompleto,
  vistaOcurrencias,
} from "../bandeja";

/** Jueves 10 de diciembre de 2026, 18:30 hora local. */
const AHORA = new Date(2026, 11, 10, 18, 30);
const iso = (d: number, h: number, m = 0) => new Date(2026, 11, d, h, m).toISOString();

let n = 0;
const aviso = (o: Partial<AvisoApi>): AvisoApi =>
  ({
    id: `id${String(n++).padStart(6, "0")}`,
    grupo: "caja",
    titulo: "Proxy de modelos con 503",
    resumen: "",
    detalle: "",
    urgencia: "normal",
    resuelto: false,
    veces: 1,
    primera: iso(10, 9),
    ultima: iso(10, 18),
    fuente: null,
    secre: "",
    respuestas: [],
    ...o,
  }) as AvisoApi;

test("leerConfigFiltros: tolera basura y añade los filtros nuevos al final", () => {
  assert.deepEqual(leerConfigFiltros(null), CONFIG_POR_DEFECTO);
  assert.deepEqual(leerConfigFiltros("{roto"), CONFIG_POR_DEFECTO);
  const c = leerConfigFiltros(JSON.stringify({ orden: ["correo", "inventado", "correo", "sistema"], ocultos: ["sistema", "nada"] }));
  assert.deepEqual(c.orden.slice(0, 2), ["correo", "sistema"]);
  assert.equal(new Set(c.orden).size, CONFIG_POR_DEFECTO.orden.length);
  assert.deepEqual(c.ocultos, ["sistema"]);
  assert.ok(CONFIG_POR_DEFECTO.ocultos.includes("urgente"), "Urgente es opcional: oculto de serie");
});

test("filtrosVisibles: Todo primero, luego el orden de la config, sin ocultos ni vacíos", () => {
  const avisos = [aviso({ grupo: "correo" }), aviso({ grupo: "caja", urgencia: "alta" }), aviso({ grupo: "ci" })];
  const base = filtrosVisibles(CONFIG_POR_DEFECTO, avisos);
  assert.deepEqual(
    base.map((c) => [c.clave, c.cuenta]),
    [
      ["todo", 3],
      ["para_ti", 1],
      ["sistema", 2],
      ["correo", 1],
    ],
  );
  const conUrgente = alternarFiltro(CONFIG_POR_DEFECTO, "urgente");
  const movida = moverFiltro(conUrgente, "urgente", -10);
  assert.deepEqual(
    filtrosVisibles(movida, avisos).map((c) => c.clave),
    ["todo", "urgente", "para_ti", "sistema", "correo"],
  );
  const sinSistema = alternarFiltro(CONFIG_POR_DEFECTO, "sistema");
  assert.deepEqual(filtrosVisibles(sinSistema, avisos).map((c) => c.clave), ["todo", "para_ti", "correo"]);
});

test("moverFiltro: no se sale de la lista", () => {
  const primero = CONFIG_POR_DEFECTO.orden[0]!;
  assert.deepEqual(moverFiltro(CONFIG_POR_DEFECTO, primero, -1), CONFIG_POR_DEFECTO);
  assert.equal(moverFiltro(CONFIG_POR_DEFECTO, primero, 1).orden[1], primero);
});

test("filtrarBandeja: urgente es alta o crítica", () => {
  const a = [aviso({ urgencia: "alta" }), aviso({ urgencia: "critica" }), aviso({ urgencia: "normal" })];
  assert.equal(filtrarBandeja(a, "urgente").length, 2);
});

test("listaBandeja: una lista por tiempo, como mucho 3 urgentes arriba y lo resuelto al final", () => {
  const urgentes = [10, 11, 12, 13].map((m) => aviso({ urgencia: "alta", ultima: iso(10, m) }));
  const otros = [
    aviso({ ultima: iso(10, 17) }),
    aviso({ ultima: iso(9, 20) }),
    aviso({ ultima: iso(7, 8) }),
    aviso({ ultima: iso(1, 8) }),
    aviso({ ultima: iso(10, 9), resuelto: true }),
  ];
  const l = listaBandeja([...urgentes, ...otros], AHORA);
  assert.deepEqual(
    l.secciones.map((s) => [s.titulo, s.avisos.length]),
    [
      ["Urgente", 3],
      ["Hoy", 2],
      ["Ayer", 1],
      ["Esta semana", 1],
      ["Antes", 1],
    ],
  );
  // la urgente que no cabe arriba va en su día, marcada; ninguna sale dos veces
  assert.equal(l.secciones[0]!.avisos[0]!.ultima, iso(10, 13));
  assert.ok(l.secciones[1]!.avisos.some((a) => a.ultima === iso(10, 10)));
  assert.equal(l.resueltos.length, 1);
  assert.equal(l.urgentesFuera, 1);
});

test("listaBandeja: sin urgentes no hay sección de urgente", () => {
  const l = listaBandeja([aviso({ ultima: iso(10, 17) })], AHORA);
  assert.deepEqual(l.secciones.map((s) => s.titulo), ["Hoy"]);
});

test("recortarTitulo: en frontera de palabra; tituloCompleto usa el del enlace si viene", () => {
  const largo = "El servicio de sincronización de calendarios no responde desde esta mañana y reintenta";
  const corto = recortarTitulo(largo);
  assert.ok(corto.length <= 71 && corto.endsWith("…"));
  assert.ok(largo.startsWith(corto.slice(0, -1)));
  assert.equal(recortarTitulo("Corto"), "Corto");
  assert.equal(tituloCompleto(aviso({ titulo: "Corto…", titulo_completo: "Corto pero entero" })), "Corto pero entero");
  assert.equal(tituloCompleto(aviso({ titulo: "Sin **completo**" })), "Sin completo");
});

test("accionAviso: Hecho si lo cierras tú; Ocultar si se cierra solo; nada si ya está", () => {
  assert.deepEqual(accionAviso(aviso({ cierre: "tu" })), { boton: "Hecho", nota: "" });
  assert.deepEqual(accionAviso(aviso({ cierre: "solo" })), { boton: "Ocultar", nota: "Se cierra solo cuando se arregle." });
  assert.deepEqual(accionAviso(aviso({})), { boton: "Hecho", nota: "" }, "un enlace viejo sin cierre: como antes");
  assert.deepEqual(accionAviso(aviso({ resuelto: true, cierre: "tu" })), { boton: null, nota: "" });
});

test("vistaOcurrencias: cada una con su hora; el texto solo si cambia; la verdad de lo viejo", () => {
  const a = aviso({ titulo: "Disco al 91 %", resumen: "", veces: 3 });
  const v: OcurrenciasApi = {
    ok: true,
    id: a.id,
    veces: 9,
    primera: iso(8, 7, 5),
    ultima: iso(10, 18),
    sin_detalle: 6,
    ocurrencias: [
      { cuando: iso(10, 9, 0), titulo: "Disco al 91 %", resumen: "" },
      { cuando: iso(10, 12, 5), titulo: "Disco al 93 %", resumen: "" },
      { cuando: iso(9, 23, 40), titulo: "Disco al 91 %", resumen: "Quedan 4 GB" },
    ],
  };
  const vista = vistaOcurrencias(v, a, AHORA);
  assert.deepEqual(
    vista.filas.map((f) => [f.cuando, f.texto]),
    [
      ["Hoy a las 12:05", "Disco al 93 %"],
      ["Hoy a las 9:00", ""],
      ["Ayer a las 23:40", "Disco al 91 % · Quedan 4 GB"],
    ],
    "la más reciente arriba",
  );
  assert.equal(vista.nota, "Y 6 veces más antes, de las que solo guardé la cuenta. La primera, el martes 8 de diciembre a las 7:05.");
  const vieja = vistaOcurrencias({ ...v, ocurrencias: [], veces: 6, sin_detalle: 6 }, a, AHORA);
  assert.deepEqual(vieja.filas, []);
  assert.equal(vieja.nota, "Antes solo se contaban: 6 veces, la primera el martes 8 de diciembre a las 7:05.");
});
