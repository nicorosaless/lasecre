import assert from "node:assert/strict";
import { test } from "node:test";

import type { AvisoApi, PlazoApi } from "../../api/tipos";
import {
  aplicarNodo,
  codigoDispositivo,
  textoFalloConexion,
  conectandoAhora,
  ensenarQuiz,
  fichaNodo,
  leerNodo,
  nodosIniciales,
  nombreNodo,
  pieMapa,
  piden,
  plazosSemana,
  posicionNodos,
  puedeSeguir,
  recomendados,
  subNodo,
  tituloPaso,
} from "../onboarding";

/** Martes 15 de diciembre de 2026, 18:20. */
const AHORA = new Date(2026, 11, 15, 18, 20);
const iso = (d: number, h: number, m = 0) => new Date(2026, 11, d, h, m).toISOString();

test("tituloPaso: las cinco preguntas, con el nombre en la segunda", () => {
  assert.deepEqual(
    [1, 2, 3, 4, 5].map((n) => tituloPaso(n, { nombre: " Marta " })),
    ["¿Cómo te llamo?", "¿A qué te dedicas, Marta?", "¿Qué conecto?", "¿En qué te ayudo primero?", "¿Eres de perfil técnico?"],
  );
  assert.equal(tituloPaso(2, {}), "¿A qué te dedicas?");
});

test("puedeSeguir: nombre, dedicación, ordenador y modelo encendidos, primero y técnico", () => {
  const nodos = nodosIniciales();
  assert.equal(puedeSeguir(1, { nombre: "  " }, nodos), false);
  assert.equal(puedeSeguir(1, { nombre: "Marta" }, nodos), true);
  assert.equal(puedeSeguir(2, {}, nodos), false);
  assert.equal(puedeSeguir(2, { dedicacion: "trabajo" }, nodos), true);
  assert.equal(puedeSeguir(3, {}, nodos), false);
  const conModelo = aplicarNodo(nodos, { id: "modelo", estado: "encendido", detalle: "ChatGPT", requerido: true }).nodos;
  assert.equal(puedeSeguir(3, {}, conModelo), true);
  assert.equal(puedeSeguir(4, { primero: "plazos" }, nodos), true);
  assert.equal(puedeSeguir(5, {}, nodos), false);
  assert.equal(puedeSeguir(5, { tecnico: false }, nodos), true);
});

test("pieMapa: qué falta, en palabras", () => {
  const nodos = nodosIniciales();
  assert.equal(pieMapa(nodos), "Me falta el modelo para empezar.");
  const sinNada = nodos.map((n) => ({ ...n, estado: "apagado" as const }));
  assert.equal(pieMapa(sinNada), "Me falta tu ordenador y el modelo para empezar.");
  const listo = aplicarNodo(nodos, { id: "modelo", estado: "encendido", requerido: true }).nodos;
  assert.equal(pieMapa(listo), "Lo justo para empezar. Lo demás, cuando quieras.");
});

test("recomendados: el núcleo según las respuestas; un módulo, si lo marca el ordenador", () => {
  assert.deepEqual([...recomendados({ dedicacion: "trabajo" })].sort(), ["calendario", "correo"]);
  assert.deepEqual([...recomendados({ dedicacion: "estudio" })], ["correo"]);
  assert.equal(recomendados({ tecnico: true }).has("github"), true);
  const campus = { id: "campus", nombre: "Campus", estado: "apagado" as const, requerido: false, modulo: "campus" };
  assert.equal(recomendados({ dedicacion: "estudio" }, [campus]).has("campus"), false);
  assert.equal(recomendados({ dedicacion: "estudio" }, [{ ...campus, recomendado: true }]).has("campus"), true);
});

test("subNodo: encendido con detalle, esperando, luego, hace falta, toca o opcional", () => {
  const [ordenador, modelo, correo, , github] = nodosIniciales();
  const modulo = { id: "campus", nombre: "Campus", estado: "apagado" as const, requerido: false, recomendado: true };
  const p = { dedicacion: "estudio" as const };
  assert.equal(subNodo(ordenador!, p, new Set()), "Emparejado");
  assert.equal(subNodo(modelo!, p, new Set()), "Hace falta");
  assert.equal(subNodo(correo!, p, new Set()), "Toca para conectar");
  assert.equal(subNodo({ ...correo!, estado: "conectando" }, p, new Set()), "Esperando…");
  assert.equal(subNodo(modulo, p, new Set(["campus"]), [modulo]), "Luego");
  assert.equal(subNodo(modulo, p, new Set(), [modulo]), "Toca para conectar");
  assert.equal(subNodo(github!, p, new Set()), "Opcional");
});

test("aplicarNodo: cambia uno, conserva el orden y dice si acaba de encenderse", () => {
  const n0 = nodosIniciales();
  const a = aplicarNodo(n0, { id: "correo", estado: "conectando", requerido: false });
  assert.equal(a.encendido, null);
  assert.equal(conectandoAhora(a.nodos), "correo");
  const b = aplicarNodo(a.nodos, { id: "correo", estado: "encendido", detalle: "Gmail", requerido: false });
  assert.equal(b.encendido, "correo");
  assert.equal(b.nodos[2]!.detalle, "Gmail");
  assert.equal(b.nodos[2]!.conectar?.tipo, "oauth");
  assert.equal(aplicarNodo(b.nodos, { id: "correo", estado: "encendido", requerido: false }).encendido, null);
  assert.deepEqual(
    b.nodos.map((n) => n.id),
    ["ordenador", "modelo", "correo", "calendario", "github"],
  );
  // un nodo nuevo (un módulo recién instalado) se añade al final
  const c = aplicarNodo(b.nodos, { id: "campus", nombre: "Campus", estado: "apagado", requerido: false });
  assert.deepEqual(c.nodos.map((n) => n.id).slice(-1), ["campus"]);
});

test("leerNodo: tolerante con lo que no conoce; un módulo trae su nombre, su icono y su ficha", () => {
  assert.deepEqual(leerNodo({ id: "correo", estado: "encendido", detalle: "Gmail", requerido: false, raro: 1 }), { id: "correo", estado: "encendido", detalle: "Gmail", requerido: false });
  const m = leerNodo({ id: "campus", estado: "apagado", nombre: "Campus virtual", modulo: "campus", icono: "uni", recomendado: true, conectar: { tipo: "web" }, ficha: { lee: "Entregas", raro: 2 } });
  assert.deepEqual(m, { id: "campus", estado: "apagado", requerido: false, nombre: "Campus virtual", modulo: "campus", icono: "uni", recomendado: true, conectar: { tipo: "web" }, ficha: { lee: "Entregas" } });
  assert.equal(leerNodo({ id: "con espacios", estado: "encendido" }), null);
  assert.equal(leerNodo({ id: "correo", estado: "listo" }), null);
  assert.equal(leerNodo(null), null);
});

test("nombreNodo y fichaNodo: lo que mande el ordenador; sin nada, algo neutro", () => {
  assert.equal(nombreNodo({ id: "correo" }), "Correo");
  assert.equal(nombreNodo({ id: "campus", nombre: "Campus virtual" }), "Campus virtual");
  assert.equal(nombreNodo({ id: "notion" }), "Notion");
  const f = fichaNodo({ id: "campus", nombre: "Campus virtual", ficha: { lee: "Asignaturas y entregas." } });
  assert.equal(f.titulo, "Campus virtual");
  assert.equal(f.lee, "Asignaturas y entregas.");
  assert.match(f.guarda, /tu ordenador/);
  assert.equal(fichaNodo({ id: "modelo" }).titulo, "Modelo");
});

test("posicionNodos: el primero arriba y los demás en corro, quepan los que quepan", () => {
  const p = posicionNodos(["ordenador", "a", "b", "c", "d", "e"]);
  assert.deepEqual(p.ordenador, [0, -1]);
  assert.deepEqual(p.c, [0, 1]);
  assert.equal(Object.keys(posicionNodos(["x", "y", "z", "w", "v"])).length, 5);
});

const plazo = (o: Partial<PlazoApi>): PlazoApi => ({
  id: "p",
  origen: "atenea",
  titulo: "Práctica 3",
  asignatura: "BD",
  fecha: iso(17, 23, 59),
  fuente: "correo del profesor",
  estado_entrega: "pendiente",
  plazo_confirmado: true,
  url: "",
  ...o,
});

test("plazosSemana: los próximos 7 días sin entregar, con fecha entera y fuente", () => {
  const filas = plazosSemana(
    [
      plazo({ id: "a", asignatura_nombre: "Bases de Datos" }),
      plazo({ id: "b", titulo: "Parcial", asignatura_nombre: "Estadística", fecha: iso(21, 9), plazo_confirmado: false, fuente: "correo" }),
      plazo({ id: "c", estado_entrega: "entregada" }),
      plazo({ id: "d", fecha: iso(30, 9) }),
      plazo({ id: "e", fecha: iso(14, 9) }),
    ],
    AHORA,
  );
  assert.deepEqual(
    filas.map((f) => [f.titulo, f.fecha, f.fuente, f.cuando]),
    [
      ["Práctica 3 · Bases de Datos", "El jueves 17 de diciembre a las 23:59", "Fuente: correo del profesor", "En 2 días"],
      ["Parcial · Estadística", "El lunes 21 de diciembre a las 9:00", "Fuente: correo · Sin confirmar", "En 6 días"],
    ],
  );
});

test("piden: lo que pide respuesta, el que más espera arriba, con fecha entera", () => {
  const a = (o: Partial<AvisoApi>) => ({ id: "x", grupo: "correo", titulo: "", resumen: "", detalle: "", urgencia: "normal", resuelto: false, veces: 1, primera: iso(13, 9), ultima: iso(13, 9), fuente: null, secre: "", respuestas: [], ...o }) as AvisoApi;
  const filas = piden([a({ id: "l", de: "Laura Pons", titulo: "¿Te va bien el jueves?", pide_respuesta: true }), a({ id: "s", de: "Secretaría", titulo: "Falta un documento", pide_respuesta: true, primera: iso(11, 10) }), a({ id: "n" })], AHORA);
  assert.deepEqual(
    filas.map((f) => [f.quien, f.desde]),
    [
      ["Secretaría", "Desde el viernes 11 de diciembre"],
      ["Laura Pons", "Desde el domingo 13 de diciembre"],
    ],
  );
});

test("ensenarQuiz: solo con un backend que lo conoce y no lo da por hecho", () => {
  assert.equal(ensenarQuiz({ marcaLocal: true, servidor: { hecho: false } }), false);
  assert.equal(ensenarQuiz({ marcaLocal: false, servidor: "cargando" }), null);
  assert.equal(ensenarQuiz({ marcaLocal: false, servidor: "sin" }), false);
  assert.equal(ensenarQuiz({ marcaLocal: false, servidor: { hecho: true } }), false);
  assert.equal(ensenarQuiz({ marcaLocal: false, servidor: { hecho: false } }), true);
});

test("piden: un correo de hoy dice «Desde hoy, martes 15 de diciembre», sin coma colgando", () => {
  const a = { id: "h", grupo: "correo", titulo: "Turnos", resumen: "", detalle: "", urgencia: "normal", resuelto: false, veces: 1, primera: iso(15, 9), ultima: iso(15, 9), fuente: null, secre: "", respuestas: [], de: "Lumen", pide_respuesta: true } as AvisoApi;
  assert.equal(piden([a], AHORA)[0]?.desde, "Desde hoy, martes 15 de diciembre");
});

test("codigoDispositivo: saca el código de GitHub del detalle del ordenador", () => {
  assert.equal(codigoDispositivo("Código ABCD-1234"), "ABCD-1234");
  assert.equal(codigoDispositivo("codigo: wxyz-9a8b"), "WXYZ-9A8B");
  assert.equal(codigoDispositivo("Esperando a Google"), null);
  assert.equal(codigoDispositivo(undefined), null);
});

test("textoFalloConexion: enseña lo que dice el ordenador (409 sin gh)", () => {
  assert.equal(textoFalloConexion(new Error("Falta gh (GitHub CLI) en tu ordenador: instálalo y vuelve a intentarlo")),
    "Falta gh (GitHub CLI) en tu ordenador: instálalo y vuelve a intentarlo");
  assert.equal(textoFalloConexion(new Error("")), "No he podido conectarlo. Prueba otra vez.");
  assert.equal(textoFalloConexion("x"), "No he podido conectarlo. Prueba otra vez.");
});
