import assert from "node:assert/strict";
import { test } from "node:test";

import { alCambioApp, alConexion, avisarCambioApp, avisarConexion, DESHACER_MS, leerCambio, msDeshacer, recursosDe } from "../cambiosApp";
import type { Nodo } from "../onboarding";

const T0 = Date.parse("2026-12-15T18:21:00+01:00");

test("leerCambio: lo que manda la caja, con «Deshacer» 10 s por defecto", () => {
  const c = leerCambio({ id: "c_81f2", que: "aviso", texto: " He subido «Turnos de enero» a Para ti. ", deshacer: true }, T0)!;
  assert.equal(c.que, "avisos");
  assert.equal(c.texto, "He subido «Turnos de enero» a Para ti.");
  assert.equal(c.caduca, T0 + DESHACER_MS);
  const con = leerCambio({ id: "c", que: "plazos", texto: "x", deshacer: true, caduca: "2026-12-15T18:21:05+01:00" }, T0)!;
  assert.equal(msDeshacer(con, T0), 5000);
  assert.equal(msDeshacer(con, T0 + 6000), 0);
  assert.equal(msDeshacer({ ...con, deshacer: false }, T0), 0);
  assert.equal(leerCambio({ id: "", texto: "x" }, T0), null);
  assert.equal(leerCambio({ id: "c", texto: "  " }, T0), null);
});

test("recursosDe: solo se vuelve a pedir lo que cambió", () => {
  assert.deepEqual(recursosDe("avisos"), ["avisos"]);
  assert.deepEqual(recursosDe("pastillas"), ["avisos"]);
  assert.deepEqual(recursosDe("plazos"), ["plazos"]);
  assert.deepEqual(recursosDe("silencio"), []);
});

test("canales: quien escucha recibe; al dejar de escuchar, no", () => {
  const vistos: string[] = [];
  const fuera = alCambioApp((c) => vistos.push(c.id));
  avisarCambioApp(leerCambio({ id: "a", texto: "x" }, T0)!);
  fuera();
  avisarCambioApp(leerCambio({ id: "b", texto: "x" }, T0)!);
  assert.deepEqual(vistos, ["a"]);
  const nodos: Nodo[] = [];
  const fuera2 = alConexion((n) => nodos.push(n));
  avisarConexion({ nodo: { id: "correo", estado: "encendido", detalle: "Gmail" } });
  avisarConexion({ nodo: { id: "con espacios", estado: "encendido" } });
  avisarConexion({});
  fuera2();
  assert.deepEqual(nodos, [{ id: "correo", estado: "encendido", detalle: "Gmail", requerido: false }]);
});
