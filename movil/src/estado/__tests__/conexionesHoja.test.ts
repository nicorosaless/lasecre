import assert from "node:assert/strict";
import { test } from "node:test";

import type { ConexionApi } from "../../api/tipos";
import { filasDisponibles, resultadoProbar, seConecto, urlVolver } from "../conexiones";

const con = (o: Partial<ConexionApi>): ConexionApi => ({ nombre: "gmail_upc", servicio: "gmail", error: "", ok: true, ...o });

test("probar: todo bien dice que funciona, en palabras", () => {
  const r = resultadoProbar([{ ok: true, conexion: con({}) }]);
  assert.deepEqual(r, { ok: true, texto: "Funciona. Comprobada ahora mismo." });
});

test("probar: si falla, el mensaje del backend, nunca el error interno", () => {
  const r = resultadoProbar([{ ok: true, conexion: con({ ok: false, error: "HTTP 401 invalid_grant", mensaje: "Hay que volver a iniciar sesión" }) }]);
  assert.deepEqual(r, { ok: false, texto: "Sigue fallando: hay que volver a iniciar sesión." });
});

test("probar: sin mensaje del backend, un respaldo sin jerga", () => {
  const r = resultadoProbar([{ ok: true, conexion: con({ ok: false, error: "Traceback…" }) }]);
  assert.equal(r.texto, "Sigue fallando.");
});

test("probar: una fila agrupada solo va bien si van bien todas", () => {
  const r = resultadoProbar([
    { ok: true, conexion: con({ nombre: "raco_api" }) },
    { ok: true, conexion: con({ nombre: "raco_web", ok: false, mensaje: "No responde ahora; se reintenta sola" }) },
  ]);
  assert.equal(r.ok, false);
  assert.equal(r.texto, "Sigue fallando: no responde ahora; se reintenta sola.");
});

test("probar: 409 es que solo se comprueba al usarla", () => {
  const r = resultadoProbar([{ ok: false, estado: 409, mensaje: "x" }]);
  assert.deepEqual(r, { ok: true, texto: "Esta se comprueba cuando la secre la usa. No hace falta probarla." });
});

test("probar: sin red o sin respuesta, lo dice y qué hacer", () => {
  assert.equal(resultadoProbar([{ ok: false, estado: null }]).texto, "Tu ordenador no contesta. Prueba cuando vuelva la conexión.");
  assert.equal(resultadoProbar([{ ok: false, estado: 500 }]).texto, "No se pudo probar ahora. Prueba en un rato.");
});

test("probar: sin nada que probar, no se inventa un resultado", () => {
  assert.equal(resultadoProbar([]).texto, "No hay nada que probar aquí.");
});

test("volver: en la app instalada, secre://conexiones; en Expo Go, el exp:// del proyecto", () => {
  assert.equal(urlVolver(false, null), "secre://conexiones");
  assert.equal(urlVolver(true, "exp://100.64.0.26:8085"), "exp://100.64.0.26:8085/--/conexiones");
  assert.equal(urlVolver(true, "exp://100.64.0.26:8085/"), "exp://100.64.0.26:8085/--/conexiones");
  assert.equal(urlVolver(true, null), "secre://conexiones");
});

test("se conectó: volver a conectar, cuando sus ids ya no necesitan nada", () => {
  const antes = [con({ ok: false, necesita_accion: true })];
  assert.equal(seConecto(antes, [con({ ok: true, necesita_accion: false })], { ids: ["gmail_upc"] }), true);
  assert.equal(seConecto(antes, antes, { ids: ["gmail_upc"] }), false);
  // si el id desaparece de la lista, no se da por conectada
  assert.equal(seConecto(antes, [], { ids: ["gmail_upc"] }), false);
});

test("se conectó: una cuenta nueva, cuando hay más cuentas bien de ese servicio que antes", () => {
  const antes = [con({ nombre: "gmail_upc" })];
  const despues = [con({ nombre: "gmail_upc" }), con({ nombre: "gmail_ana", cuenta: "ana@gmail.com" })];
  assert.equal(seConecto(antes, despues, { servicio: "gmail" }), true);
  assert.equal(seConecto(antes, antes, { servicio: "gmail" }), false);
  assert.equal(seConecto([], [con({ nombre: "todoist", servicio: "todoist" })], { servicio: "todoist" }), true);
});

test("catálogo: «Añadir otra cuenta» solo si admite varias; si no, conectada y sin botón", () => {
  const d = { nombre: "Gmail", servicio: "gmail", para: "Leer tu correo", desde_la_app: true, como: "" };
  const [una] = filasDisponibles([{ ...d, id: "gmail", conectada: true, varias: false }]);
  assert.equal(una!.boton, null);
  assert.equal(una!.estado, "Conectada");
  const [otra] = filasDisponibles([{ ...d, id: "gmail", conectada: true, varias: true }]);
  assert.equal(otra!.boton, "otra");
  assert.equal(otra!.servicio, "gmail");
  assert.equal(una!.desdeLaApp, true);
  assert.equal(filasDisponibles([{ ...d, id: "wa", desde_la_app: false, conectada: false, varias: false }])[0]!.desdeLaApp, false);
});
