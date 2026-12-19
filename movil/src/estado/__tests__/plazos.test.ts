import assert from "node:assert/strict";
import { test } from "node:test";

import type { PlazoApi } from "../../api/tipos";
import { agruparPlazos, filasOcultas, asignaturasDe, categoriaPlazo, chipsCategorias, filtrarPlazos, nombreAsignatura, nombreFuente } from "../plazos";

/** Jueves 10 de diciembre de 2026, 10:00 hora local. */
const AHORA = new Date(2026, 11, 10, 10, 0);
const iso = (d: number, h = 23, m = 59) => new Date(2026, 11, d, h, m).toISOString();

const plazo = (o: Partial<PlazoApi>): PlazoApi => ({
  id: "atenea:1",
  origen: "atenea",
  titulo: "Práctica 3",
  asignatura: "PROP",
  fecha: iso(14),
  fuente: "atenea:mod_assign_get_assignments",
  estado_entrega: "pendiente",
  plazo_confirmado: true,
  url: "https://atenea.example/1",
  ...o,
});

test("nombreAsignatura: usa lo del backend y, si no viene, lo saca sin gritar", () => {
  assert.deepEqual(nombreAsignatura(plazo({ asignatura_corta: "XC", asignatura_nombre: "Xarxes de computadors" })), { clave: "XC", corta: "XC", nombre: "Xarxes de computadors" });
  assert.deepEqual(nombreAsignatura(plazo({ asignatura: "PROP" })), { clave: "PROP", corta: "PROP", nombre: "" });
  assert.deepEqual(nombreAsignatura(plazo({ asignatura: "PROCESSAMENT DEL LLENGUATGE" })), { clave: "Processament del llenguatge", corta: "", nombre: "Processament del llenguatge" });
  assert.deepEqual(nombreAsignatura(plazo({ asignatura: "ESTADÍSTICA II (EST2)" })), { clave: "EST2", corta: "EST2", nombre: "Estadística II" });
  assert.deepEqual(nombreAsignatura(plazo({ asignatura: "" })), { clave: "", corta: "", nombre: "" });
});

test("nombreFuente: la que manda el ordenador; nunca el id crudo ni un nombre puesto a mano", () => {
  assert.equal(nombreFuente(plazo({ fuente_nombre: "Campus virtual" })), "Campus virtual");
  // lo de un módulo trae su nombre; sin él, nada (la app no se lo inventa)
  assert.equal(nombreFuente(plazo({ origen: "raco", fuente: "https://api.example.org/v2/practiques" })), "");
  assert.equal(nombreFuente(plazo({ origen: "atenea" })), "");
  assert.equal(nombreFuente(plazo({ origen: "lazo", fuente: "correo del 1 de diciembre" })), "La secre");
  assert.equal(nombreFuente(plazo({ origen: "otra", fuente: "x:y_z" })), "");
});

test("filtrarPlazos: fuera los vencidos y los entregados; los sin fecha se quedan", () => {
  const lista = [
    plazo({ id: "a", fecha: iso(9) }),
    plazo({ id: "b", fecha: iso(10, 9, 0) }),
    plazo({ id: "c", fecha: iso(10, 12, 0) }),
    plazo({ id: "d", fecha: iso(20), vencido: true }),
    plazo({ id: "e", estado_entrega: "entregada" }),
    plazo({ id: "f", fecha: null, plazo_confirmado: false }),
    plazo({ id: "g", fecha: "2026-12-10" }),
  ];
  assert.deepEqual(filtrarPlazos(lista, AHORA).map((p) => p.id), ["c", "f", "g"]);
});

test("asignaturasDe: una por asignatura con su cuenta, en orden alfabético", () => {
  const lista = [plazo({ id: "1", asignatura: "PROP" }), plazo({ id: "2", asignatura: "XC" }), plazo({ id: "3", asignatura: "PROP" }), plazo({ id: "4", asignatura: "" })];
  assert.deepEqual(asignaturasDe(lista), [
    { clave: "PROP", etiqueta: "PROP", cuenta: 2 },
    { clave: "XC", etiqueta: "XC", cuenta: 1 },
  ]);
});

test("agruparPlazos: Hoy, Esta semana (hasta el domingo), Más adelante y Sin fecha", () => {
  const lista = [
    plazo({ id: "luego", fecha: iso(15), titulo: "Luego" }),
    plazo({ id: "hoy", fecha: iso(10), titulo: "Hoy" }),
    plazo({ id: "dom", fecha: iso(13), titulo: "Domingo", asignatura: "XC", origen: "raco", fuente_nombre: "Intranet", url: "" }),
    plazo({ id: "nada", fecha: null, plazo_confirmado: false, titulo: "Sin fecha" }),
  ];
  const g = agruparPlazos(lista, AHORA, null);
  assert.deepEqual(g.hoy.map((p) => p.id), ["hoy"]);
  assert.deepEqual(g.semana.map((p) => p.id), ["dom"]);
  assert.deepEqual(g.despues.map((p) => p.id), ["luego"]);
  assert.deepEqual(g.sinFecha.map((p) => p.id), ["nada"]);
  assert.deepEqual(g.semana[0], {
    id: "dom",
    titulo: "Domingo",
    sub: "XC · El domingo 13 de diciembre a las 23:59",
    fuente: "Intranet",
    url: "",
    ilus: "entrega",
    urgente: false,
    nota: "",
    cita: "",
    acciones: [],
  });
  assert.equal(g.hoy[0]!.sub, "PROP · Hoy, jueves 10 de diciembre, a las 23:59");
  assert.equal(g.hoy[0]!.urgente, true);
  assert.equal(g.hoy[0]!.nota, "Quedan 13 h");
  assert.equal(g.sinFecha[0]!.sub, "PROP · Sin fecha confirmada");
});

test("agruparPlazos: el filtro por asignatura deja solo las suyas", () => {
  const lista = [plazo({ id: "1", asignatura: "PROP" }), plazo({ id: "2", asignatura: "XC" })];
  const g = agruparPlazos(lista, AHORA, "XC");
  assert.deepEqual([...g.hoy, ...g.semana, ...g.despues, ...g.sinFecha].map((p) => p.id), ["2"]);
});

test("agruparPlazos: la declarada lo dice y espera a la fuente", () => {
  const g = agruparPlazos([plazo({ estado_entrega: "declarada", fecha: iso(12), fuente_nombre: "Campus virtual" })], AHORA, null);
  assert.equal(g.semana[0]!.nota, "La marcaste como entregada. Espero a que Campus virtual lo confirme.");
  const sinNombre = agruparPlazos([plazo({ estado_entrega: "declarada", fecha: iso(12) })], AHORA, null);
  assert.equal(sinNombre.semana[0]!.nota, "La marcaste como entregada. Espero a que la fuente lo confirme.");
});

/* ---------- plazos generales: categorías y tipos ---------- */

test("categoriaPlazo: la del enlace o, si es viejo, la uni por su origen", () => {
  assert.equal(categoriaPlazo(plazo({ categoria: "tareas", origen: "todoist" })), "tareas");
  assert.equal(categoriaPlazo(plazo({ origen: "raco" })), "universidad");
  assert.equal(categoriaPlazo(plazo({ origen: "lazo" })), "otros");
});

test("chipsCategorias: Todo y solo las categorías con algo, en su orden", () => {
  const lista = [
    plazo({ id: "u1" }),
    plazo({ id: "c1", origen: "correo", categoria: "correo", tipo: "plazo_escrito", asignatura: "" }),
    plazo({ id: "t1", origen: "todoist", categoria: "tareas", tipo: "tarea", asignatura: "" }),
    plazo({ id: "t2", origen: "todoist", categoria: "tareas", tipo: "tarea", asignatura: "" }),
  ];
  assert.deepEqual(
    chipsCategorias(lista).map((c) => [c.clave, c.etiqueta, c.cuenta]),
    [
      ["", "Todo", 4],
      ["universidad", "Universidad", 1],
      ["tareas", "Tareas", 2],
      ["correo", "Correo", 1],
    ],
  );
});

test("agruparPlazos: filtra por categoría y, dentro de la uni, por asignatura", () => {
  const lista = [
    plazo({ id: "u1", asignatura: "PROP" }),
    plazo({ id: "u2", asignatura: "XC" }),
    plazo({ id: "t1", origen: "todoist", categoria: "tareas", tipo: "tarea", asignatura: "", fecha: iso(11, 9, 0) }),
  ];
  const ids = (g: ReturnType<typeof agruparPlazos>) => [...g.hoy, ...g.semana, ...g.despues, ...g.sinFecha].map((f) => f.id).sort();
  assert.deepEqual(ids(agruparPlazos(lista, AHORA, null, "tareas")), ["t1"]);
  assert.deepEqual(ids(agruparPlazos(lista, AHORA, "XC", "universidad")), ["u2"]);
  assert.deepEqual(ids(agruparPlazos(lista, AHORA, null, null)), ["t1", "u1", "u2"]);
});

test("fila: ilustración y texto según el tipo; la cita del correo, tal cual", () => {
  const filas = (p: PlazoApi) => {
    const g = agruparPlazos([p], AHORA, null);
    return [...g.hoy, ...g.semana, ...g.despues][0]!;
  };
  const tarea = filas(plazo({ titulo: "Pagar la matrícula", origen: "todoist", categoria: "tareas", tipo: "tarea", asignatura: "", fuente_nombre: "Todoist" }));
  assert.equal(tarea.ilus, "nota");
  assert.equal(tarea.sub, "Tarea · El lunes 14 de diciembre a las 23:59");
  const inv = filas(plazo({ titulo: "Reunión", origen: "calendar", categoria: "agenda", tipo: "invitacion", asignatura: "" }));
  assert.equal(inv.ilus, "agenda");
  assert.ok(inv.sub.startsWith("Invitación · "));
  const correo = filas(plazo({ titulo: "Beca", origen: "correo", categoria: "correo", tipo: "plazo_escrito", asignatura: "", cita: "antes del 15 de diciembre" }));
  assert.equal(correo.cita, "«antes del 15 de diciembre»");
  assert.equal(correo.ilus, "correo");
  const examen = filas(plazo({ titulo: "Parcial", asignatura: "XC", tipo: "examen", categoria: "universidad" }));
  assert.equal(examen.ilus, "examen");
  assert.equal(examen.sub, "XC · Examen · El lunes 14 de diciembre a las 23:59");
  const entrega = filas(plazo({ titulo: "Práctica 3", asignatura: "PROP", tipo: "entrega", categoria: "universidad" }));
  assert.equal(entrega.sub, "PROP · El lunes 14 de diciembre a las 23:59");
  const sinTitulo = filas(plazo({ titulo: "", origen: "todoist", categoria: "tareas", tipo: "tarea", asignatura: "" }));
  assert.equal(sinTitulo.titulo, "Tarea sin título");
});

test("filasOcultas: los ocultos, por fecha y con «mostrar» entre sus acciones", () => {
  const base = { origen: "raco", asignatura: "", fuente: "https://raco.fib.upc.edu/x", estado_entrega: "pendiente", plazo_confirmado: true, url: "https://raco.fib.upc.edu/x", oculto: true } as const;
  const filas = filasOcultas(
    [
      { ...base, id: "raco:b", titulo: "Lab 13", fecha: "2026-12-20T23:59:00+01:00", acciones: ["abrir", "mostrar"] },
      { ...base, id: "raco:a", titulo: "Lab 12", fecha: "2026-12-15T23:59:00+01:00", acciones: ["abrir", "mostrar"] },
    ] as PlazoApi[],
    new Date("2026-12-11T10:00:00+01:00"),
  );
  assert.deepEqual(filas.map((f) => f.id), ["raco:a", "raco:b"]);
  assert.ok(filas.every((f) => f.acciones.includes("mostrar")));
});
