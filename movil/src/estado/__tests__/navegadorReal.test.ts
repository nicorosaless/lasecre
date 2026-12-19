import assert from "node:assert/strict";
import { test } from "node:test";

import { estadoWeb, colocarTareas, frescuraReal, NAV_VACIO, reducirNavegador, TEXTO_REINTENTAR } from "../navegadorReal";

const BASE = "https://caja.ts.net";
const AUTH = { Authorization: "Bearer x" };
const ISO = "2026-12-11T10:00:00+00:00";
const MS = Date.parse(ISO);

const tareaApi = (o: Record<string, unknown> = {}) => ({
  id: "nav-1",
  titulo: "Mira el Racó",
  sitio: "raco.fib.upc.edu",
  navegador: "secre",
  estado: "trabajando",
  control: "naru",
  paso_actual: { tarea_id: "nav-1", n: 1, frase: "Miro el Racó", sitio: "raco.fib.upc.edu", empezado: ISO, segundos: 0, resultado: null, agente: "naru" },
  necesidad: null,
  capacidades: { ver_en_directo: false, tomar_control: false },
  cola: null,
  iniciada: ISO,
  actualizada: ISO,
  plazo: null,
  ...o,
});

const ev = (tipo: string, datos: unknown) => ({ tipo, datos, base: BASE, cabeceras: AUTH });

test("una tarea del servidor pasa a la del cliente, con las horas en ms", () => {
  const s = reducirNavegador(NAV_VACIO, ev("tarea", tareaApi()));
  assert.equal(s.tareas.length, 1);
  const t = s.tareas[0]!;
  assert.equal(t.iniciada, MS);
  assert.equal(t.paso_actual?.empezado, MS);
  assert.equal(t.navegador, "secre");
  assert.equal(t.estado, "trabajando");
});

test("la misma tarea se actualiza en su sitio y no se duplica", () => {
  let s = reducirNavegador(NAV_VACIO, ev("tarea", tareaApi()));
  s = reducirNavegador(s, ev("tarea", tareaApi({ id: "nav-2" })));
  s = reducirNavegador(s, ev("tarea", tareaApi({ estado: "parada" })));
  assert.deepEqual(
    s.tareas.map((t) => [t.id, t.estado]),
    [
      ["nav-1", "parada"],
      ["nav-2", "trabajando"],
    ],
  );
});

test("una tarea mal formada o con estado desconocido no entra", () => {
  assert.equal(reducirNavegador(NAV_VACIO, ev("tarea", { id: "nav-1" })), NAV_VACIO);
  assert.equal(reducirNavegador(NAV_VACIO, ev("tarea", tareaApi({ estado: "rara" }))), NAV_VACIO);
  assert.equal(reducirNavegador(NAV_VACIO, ev("tarea", "nada")), NAV_VACIO);
});

test("los pasos se acumulan por número y el cierre sustituye al abierto", () => {
  let s = reducirNavegador(NAV_VACIO, ev("tarea", tareaApi()));
  const paso = { tarea_id: "nav-1", n: 1, frase: "Miro el Racó", sitio: "raco.fib.upc.edu", empezado: ISO, segundos: 0, resultado: null, agente: "naru" };
  s = reducirNavegador(s, ev("paso", paso));
  s = reducirNavegador(s, ev("paso", { ...paso, resultado: "ok", segundos: 3 }));
  s = reducirNavegador(s, ev("paso", { ...paso, n: 2 }));
  assert.deepEqual(
    s.pasos["nav-1"]!.map((p) => [p.n, p.resultado]),
    [
      [1, "ok"],
      [2, null],
    ],
  );
  assert.equal(s.tareas[0]!.paso_actual?.n, 2);
});

test("el fotograma lleva la URL entera y la llave, y el sensible va sin URL", () => {
  let s = reducirNavegador(NAV_VACIO, ev("tarea", tareaApi()));
  s = reducirNavegador(
    s,
    ev("fotograma", { tarea_id: "nav-1", id: "f1", url: "/api/tareas/nav-1/fotograma?f=f1", ancho: 640, alto: 400, tomado: ISO, sensible: false, cursor: null }),
  );
  const f = s.fotogramas["nav-1"];
  assert.ok(f);
  assert.equal(f.url, `${BASE}/api/tareas/nav-1/fotograma?f=f1`);
  assert.deepEqual(f.cabeceras, AUTH);
  assert.equal(f.tomado, MS);
  s = reducirNavegador(s, ev("fotograma", { tarea_id: "nav-1", id: "f2", url: null, ancho: 0, alto: 0, tomado: ISO, sensible: true, cursor: null }));
  assert.equal(s.fotogramas["nav-1"]?.url, null);
  assert.equal(s.fotogramas["nav-1"]?.sensible, true);
});

test("un fotograma con una URL de otro sitio no se acepta", () => {
  const s = reducirNavegador(NAV_VACIO, ev("fotograma", { tarea_id: "nav-1", id: "f1", url: "https://otro.com/x.jpg", tomado: ISO, sensible: false }));
  assert.equal(s.fotogramas["nav-1"], undefined);
});

test("se recuerdan como mucho las últimas tareas", () => {
  let s = NAV_VACIO;
  for (let i = 0; i < 30; i++) s = reducirNavegador(s, ev("tarea", tareaApi({ id: `nav-${i}` })));
  assert.equal(s.tareas.length, 10);
  assert.equal(s.tareas[9]!.id, "nav-29");
});

test("las tarjetas van tras el último mensaje anterior a la tarea y antes de «escribiendo»", () => {
  const items = [
    { id: "a", creado: MS - 5000 },
    { id: "b", creado: MS - 1000 },
    { id: "c", creado: MS + 9000 },
    { id: "escribiendo" },
  ];
  const fuera = colocarTareas(
    items,
    (x) => x.creado ?? null,
    (x) => x.id === "escribiendo",
    [{ id: "nav-1", iniciada: MS }],
    (t) => ({ id: `tarea-${t.id}` }),
  );
  assert.deepEqual(
    fuera.map((x) => x.id),
    ["a", "b", "tarea-nav-1", "c", "escribiendo"],
  );
  const alFinal = colocarTareas(items.slice(0, 2), (x) => x.creado ?? null, () => false, [{ id: "nav-2", iniciada: MS + 99_000 }], (t) => ({ id: t.id, creado: undefined }));
  assert.deepEqual(
    alFinal.map((x) => x.id),
    ["a", "b", "nav-2"],
  );
});

test("sin directo, la frescura nunca dice «En directo»", () => {
  const f = { tomado: MS };
  assert.deepEqual(frescuraReal(f, MS + 2000, false), { directo: false, texto: "Hace 2 s" });
  assert.deepEqual(frescuraReal(f, MS + 12_000, false), { directo: false, texto: "Hace 12 s" });
  assert.deepEqual(frescuraReal(f, MS + 200, false), { directo: false, texto: "Ahora mismo" });
  assert.deepEqual(frescuraReal(f, MS + 2000, true), { directo: true, texto: "En directo" });
  assert.deepEqual(frescuraReal(f, MS + 125_000, false), { directo: false, texto: "Hace 2 min" });
});

test("volver a intentarlo es una frase completa", () => {
  assert.match(TEXTO_REINTENTAR, /^[A-ZÁÉÍÓÚ].+\.$/);
});

test("una verificación limpia la imagen y una tarea cerrada no revive con eventos tardíos", () => {
  const foto = ev("fotograma", { tarea_id: "nav-1", id: "f", url: "/api/tareas/nav-1/fotograma?f=f", sensible: false });
  let s = reducirNavegador(NAV_VACIO, ev("tarea", tareaApi({ fase_web: "consulta" })));
  s = reducirNavegador(s, foto);
  assert.ok(s.fotogramas["nav-1"]);
  s = reducirNavegador(s, ev("tarea", tareaApi({ estado: "esperandote", fase_web: "verificacion", cajita_id: "caja" })));
  assert.equal(s.tareas[0]?.cajitaId, "caja");
  assert.equal(reducirNavegador(s, foto).fotogramas["nav-1"], undefined);
  s = reducirNavegador(s, ev("tarea", tareaApi({ estado: "hecha", fase_web: "cerrada" })));
  assert.equal(s.tareas[0]?.cajitaId, undefined);
  assert.equal(reducirNavegador(s, ev("tarea", tareaApi())), s);
  assert.equal(reducirNavegador(s, foto), s);
});

test("la tarjeta descarta imágenes tardías durante el control y la pausa", () => {
  for (const control of ["tu", "nadie"]) {
    const s = reducirNavegador(NAV_VACIO, ev("tarea", tareaApi({ control })));
    assert.equal(estadoWeb(s.tareas[0]!), control === "tu" ? "Tienes el control" : "Control en pausa");
    const fin = reducirNavegador(s, ev("fotograma", { tarea_id: "nav-1", id: "x", sensible: false, url: "/api/tareas/nav-1/fotograma" }));
    assert.ok(!fin.fotogramas["nav-1"]);
  }
});

test("un backend de antes que dice `upc` es el Chrome de la secre", () => {
  const s = reducirNavegador(NAV_VACIO, ev("tarea", tareaApi({ navegador: "upc" })));
  assert.equal(s.tareas[0]!.navegador, "secre");
});
